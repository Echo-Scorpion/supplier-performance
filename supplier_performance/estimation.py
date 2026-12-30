"""Shadow forecasts for a documented quantity threshold, never a stock release."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from statistics import median, median_low

from .csvio import day
from .model import checked_id, iso, pieces


@dataclass(frozen=True, slots=True)
class Policy:
    minimum: int = 20
    drift_days: int = 2
    recent: int = 12

    def __post_init__(self):
        for v in (self.minimum, self.drift_days, self.recent):
            pieces(v, "Forecast policy")


@dataclass(frozen=True, slots=True)
class Observation:
    line: str
    plant: str
    supplier: str
    part: str
    unit: str
    qty: int
    required_qty: int
    ordered: date
    decision: date
    confirmed: date
    original_due: date
    latest_due: date
    need_by: date
    family: str | None = None
    supplier_group: str | None = None
    inspection: str | None = None
    closed_through: date | None = None
    history_through: date | None = None
    expedited: bool = False
    arrival: date | None = None
    usable: date | None = None
    arrival_recorded: date | None = None
    usable_recorded: date | None = None
    portions: tuple = ()

    @property
    def season(self):
        return (self.decision.month - 1) // 3

    @property
    def moved(self):
        return self.original_due != self.latest_due

    @property
    def quantity_class(self):
        return (
            self.qty.bit_length(),
            self.required_qty == self.qty,
            (4 * self.required_qty - 1) // self.qty,
        )

    def visible(self, cutoff: date):
        """Discard unavailable labels, including subsequent lot detail."""
        arrival = self.arrival if self.arrival_recorded and self.arrival_recorded <= cutoff else None
        usable = self.usable if self.usable_recorded and self.usable_recorded <= cutoff else None
        if self.arrival == arrival and self.usable == usable and not self.portions:
            return self
        return replace(
            self,
            arrival=arrival,
            usable=usable,
            portions=(),
            arrival_recorded=self.arrival_recorded if arrival else None,
            usable_recorded=self.usable_recorded if usable else None,
        )


@dataclass(frozen=True, slots=True)
class Projection:
    """A shadow clearance estimate. Unknown uncertainty remains absent."""

    p50: date
    p90: date | None = None
    probability_by_need: float | None = None


@dataclass(frozen=True, slots=True)
class Strategy:
    """An explicitly supplied, trusted local Python model for the chosen cohort."""

    name: str
    project: Callable[[Observation, tuple[Observation, ...]], Projection | None]

    def __post_init__(self):
        checked_id(self.name, "Strategy")
        if not callable(self.project):
            raise ValueError("Strategy requires a callable")


def _project(strategy, query, cohort, base, arrival):
    result = strategy.project(query, tuple(cohort))
    if result is None:
        return {**base, "status": "insufficient", "reason": "The selected strategy abstained."}
    if not isinstance(result, Projection) or type(result.p50) is not date:
        raise ValueError("Strategy must return a Projection with a median date or None")
    if result.p50 <= (query.closed_through or query.decision) or (arrival and result.p50 < arrival):
        raise ValueError("Strategy median conflicts with elapsed time or arrival")
    if result.p90 is not None and (type(result.p90) is not date or result.p90 < result.p50):
        raise ValueError("Strategy P90 must be a date on or after the median")
    p = result.probability_by_need
    if p is not None:
        if type(p) not in (int, float) or not 0 <= p <= 1:
            raise ValueError("Strategy probability must lie between zero and one")
        if (p >= 0.5) != (query.need_by >= result.p50) or (
            result.p90 is not None and (p >= 0.9) != (query.need_by >= result.p90)
        ):
            raise ValueError("Strategy probability disagrees with its quantiles")
    return {
        **base,
        "status": "forecast",
        "arrival_p50": iso(arrival),
        "p50": iso(result.p50),
        "p90": iso(result.p90),
        "probability_by_need": p,
    }


def observation(row: dict) -> Observation:
    if not isinstance(row, dict):
        raise ValueError("History requires release objects")
    ids = {k: checked_id(row.get(k), k) for k in ("line", "plant", "part", "unit", "supplier")}
    name = ids["line"]
    dates = {
        k: day(row.get(k), f"{name} {k}")
        for k in ("ordered", "decision", "confirmed", "original_due", "latest_due", "need_by")
    }
    if not dates["ordered"] <= dates["confirmed"] <= dates["decision"]:
        raise ValueError(f"{name} order or confirmation unavailable at decision")
    qty = pieces(row.get("qty"), name)
    required = pieces(row.get("required_qty", qty), name)
    if ids["unit"] != "pc" or required > qty:
        raise ValueError(f"{name} requires a threshold within the order in stock pieces")
    expedite = row.get("expedited", False)
    if type(expedite) is not bool:
        raise ValueError(f"{name} expedited must be Boolean")
    for k in ("family", "supplier_group", "inspection"):
        if row.get(k) is not None:
            ids[k] = checked_id(row[k], k)
    for k in ("arrival", "usable"):
        when = day(row[k], name) if row.get(k) is not None else None
        stamp = row.get(k + "_recorded")
        recorded = day(stamp, name) if stamp is not None else when
        if recorded and (not when or recorded < when or when < dates["ordered"]):
            raise ValueError(f"{name} inconsistent {k} or recording date")
        dates[k] = when
        dates[k + "_recorded"] = recorded
    if dates["usable"] and (
        not dates["arrival"]
        or dates["usable"] < dates["arrival"]
        or dates["usable_recorded"] < dates["arrival_recorded"]
    ):
        raise ValueError(f"{name} clearance requires an earlier or equal documented arrival")
    portions = tuple(sorted((day(d, name), pieces(q, name)) for d, q in row.get("portions", [])))
    if portions:
        if sum(q for _, q in portions) > qty or portions[0][0] < dates["ordered"]:
            raise ValueError(f"{name} invalid clearance portions")
        total, threshold = 0, None
        for d, q in portions:
            total += q
            if total >= required and threshold is None:
                threshold = d
        if threshold != dates["usable"]:
            raise ValueError(f"{name} portions do not explain threshold clearance")
    return Observation(
        **ids, **dates, expedited=expedite, qty=qty, required_qty=required, portions=portions
    )


def history_rows(history):
    if not isinstance(history, list):
        raise ValueError("History requires a rows array")
    rows, seen = [], set()
    for row in history:
        item = observation(row)
        if item.line in seen:
            raise ValueError(f"Duplicate history release {item.line!r}")
        seen.add(item.line)
        rows.append(item)
    return sorted(rows, key=lambda o: (o.decision, o.line))


def calibration_period(document):
    """Return the inclusive issue window. Both planner and evaluator freeze before it."""
    if "calibration_start" not in document:
        if "calibration_issue_end" in document:
            raise ValueError("calibration_issue_end requires calibration_start")
        return None
    start = day(document["calibration_start"], "calibration_start")
    split = day(document.get("holdout_start"), "holdout_start")
    if start == date.min or start >= split:
        raise ValueError("calibration_start must leave a training period and precede holdout_start")
    last_issue = day(
        document.get("calibration_issue_end", iso(split - timedelta(days=1))), "calibration_issue_end"
    )
    if not start <= last_issue < split:
        raise ValueError("calibration_issue_end must be within the calibration period")
    return start, last_issue


def prediction_history(history):
    """Keep document cutoffs with the rows. A bare list uses the query's own clock."""
    if isinstance(history, list):
        return history_rows(history), None
    if not isinstance(history, dict) or history.get("schema") != "history-v1":
        raise ValueError("Expected history-v1")
    through = day(history["through"], "through") if "through" in history else None
    period = calibration_period(history)
    if period is not None:
        trained = period[0] - timedelta(days=1)
        through = min(through or trained, trained)
    return history_rows(history.get("rows")), through


def comparable(query: Observation, history):
    """A release never supplies its own outcome, even at a different decision date."""
    qty_class = query.quantity_class
    through = query.history_through or query.decision
    for row in history:
        if row.decision >= query.decision or row.decision > through or row.line == query.line:
            continue
        if (
            (
                row.supplier == query.supplier
                or (query.supplier_group and row.supplier_group == query.supplier_group)
            )
            and row.unit == query.unit
            and row.inspection == query.inspection
            and row.expedited == query.expedited
            and row.quantity_class == qty_class
            and (row.part == query.part or (query.family and row.family == query.family))
        ):
            yield row.visible(through)


def _distribution(pairs, minimum, need):
    """Product-limit estimate on days of residual delay, ties process events first."""
    n = len(pairs)
    events = Counter(t for t, done in pairs if done)
    if events.total() < minimum:
        return None
    censored = Counter(t for t, done in pairs if not done)
    p50 = p90 = planning = planning_probability = None
    survival, by_need = 1.0, 0.0
    for t in sorted(events.keys() | censored.keys()):
        previous = 1 - survival
        survival *= (n - events[t]) / n
        if p50 is None and survival <= 0.5 + 1e-12:
            p50 = t
        if p90 is None and survival <= 0.1 + 1e-12:
            p90 = t
            planning, planning_probability = t, 1 - survival
            # An optional nearest-day target, distinct from the quantile.
            # Never round down by more than one day or when equally close.
            if previous >= 0.80 and 0.9 - previous < planning_probability - 0.9 - 1e-12:
                planning, planning_probability = t - 1, previous
        if t <= need:
            by_need = 1 - survival
        n -= events[t] + censored[t]
    if survival > 1e-12 and need > max(t for t, _ in pairs):
        by_need = None
    return p50, p90, by_need, planning, planning_probability


def _cohorts(query, candidates):
    plant = [h for h in candidates if h.plant == query.plant]
    same = [h for h in plant if h.supplier == query.supplier]
    lane = [h for h in same if h.part == query.part]
    revision = [h for h in lane if h.moved == query.moved]
    yield "part, plant, quarter and revision", [h for h in revision if h.season == query.season]
    yield "part, plant and revision", revision
    yield "part, plant and quarter", [h for h in lane if h.season == query.season]
    yield "part and plant", lane
    if query.family and len(same) > len(lane):
        yield "part family and plant", same
    if query.supplier_group and len(plant) > len(same):
        yield "approved supplier group and plant", [h for h in plant if h.part == query.part]


def _samples(query, cohort, field):
    anchor = query.arrival or query.latest_due
    age = ((query.closed_through or query.decision) - anchor).days
    observations = []
    for h in cohort:
        origin = h.arrival if query.arrival else h.latest_due
        if not origin:
            continue
        if not query.arrival and h.arrival and (h.arrival - origin).days <= age:
            # Waiting for a truck and waiting on quality are different risks.
            continue
        event = getattr(h, field)
        delta = ((event or query.history_through or query.decision) - origin).days
        if delta > age:
            observations.append((delta, event is not None))
    return observations


def cohort_median(query, candidates, label):
    """Simple comparison on exactly the selected history, ignoring censored durations."""
    cohort = next(rows for name, rows in _cohorts(query, candidates) if name == label)
    days = median_low(d for d, complete in _samples(query, cohort, "usable") if complete)
    return (query.arrival or query.latest_due) + timedelta(days=days)


def estimate(query, candidates, *, policy=Policy(), strategy: Strategy | None = None):
    """Candidates must be selected with comparable(). Use predict() for raw dictionaries."""
    base = {
        "line": query.line,
        "required_qty": query.required_qty,
        "decision": iso(query.decision),
        "need_by": iso(query.need_by),
        "basis": "inspection" if query.arrival else "joint arrival and clearance",
        "p50": None,
        "p90": None,
        "arrival_p50": iso(query.arrival),
        "planning_date": None,
        "planning_probability": None,
        "probability_by_need": None,
        "completed": 0,
        "censored": 0,
    }
    if strategy is not None:
        base["strategy"] = strategy.name
    if query.usable:
        return {**base, "status": "observed", "cleared_on": iso(query.usable)}
    if query.need_by < query.decision:
        return {
            **base,
            "status": "insufficient",
            "reason": "Need date has passed. Review observed quantities.",
        }
    anchor = query.arrival or query.latest_due
    need = (query.need_by - anchor).days
    for label, cohort in _cohorts(query, candidates):
        pairs = _samples(query, cohort, "usable")
        residuals = [v for v, done in pairs if done]
        stats = {"cohort": label, "completed": len(residuals), "censored": len(pairs) - len(residuals)}
        if len(residuals) > base["completed"] or not base["completed"]:
            base.update(stats)
        distribution = _distribution(pairs, policy.minimum, need)
        if distribution is None or distribution[0] is None:
            continue
        base.update(stats)
        r = policy.recent
        if len(residuals) >= r * 3:
            change = median(residuals[-r:]) - median(residuals[-3 * r : -r])
            if abs(change) >= policy.drift_days:
                return {
                    **base,
                    "status": "changed",
                    "change_days": change,
                    "reason": "Recent delays shifted. Recheck the process before relying on this history.",
                }
        half, high, probability, planning, service = distribution
        arrival = query.arrival
        if arrival is None:
            dock = _distribution(_samples(query, cohort, "arrival"), policy.minimum, need)
            if dock and dock[0] is not None:
                arrival = anchor + timedelta(days=dock[0])
        p50 = anchor + timedelta(days=half)
        p90 = anchor + timedelta(days=high) if high is not None else None
        if arrival and p50 < arrival:
            return {
                **base,
                "status": "insufficient",
                "reason": "Conflicting arrival and clearance estimates.",
            }
        if strategy is not None:
            return _project(strategy, query, cohort, base, arrival)
        return {
            **base,
            "status": "forecast",
            "arrival_p50": iso(arrival),
            "p50": iso(p50),
            "planning_date": iso(anchor + timedelta(days=planning)) if planning is not None else None,
            "planning_probability": service,
            "p90": iso(p90),
            "probability_by_need": probability,
        }
    return {
        **base,
        "status": "insufficient",
        "reason": f"Need at least {policy.minimum} comparable outcomes beyond the current wait.",
    }


def predict(
    request: dict, history: list[dict] | dict, *, policy=Policy(), strategy: Strategy | None = None
):
    """Estimate a requested usable quantity from earlier, compatible releases."""
    query = observation(request)
    query = query.visible(query.decision)
    rows, through = prediction_history(history)
    if through is not None:
        query = replace(query, history_through=min(through, query.decision))
    return estimate(query, list(comparable(query, rows)), policy=policy, strategy=strategy)
