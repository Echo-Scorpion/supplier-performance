"""Rolling or frozen time splits. One prediction per release, with matched denominators."""

from collections import Counter, defaultdict
from dataclasses import asdict, replace
from datetime import timedelta
from statistics import median_low

from .csvio import day
from .estimation import (
    Policy,
    Strategy,
    calibration_period,
    cohort_median,
    comparable,
    estimate,
    history_rows,
)
from .model import iso

CONTROLS = (
    "original",
    "latest",
    "pooled",
    "plant",
    "recent",
    "quarter",
    "revision",
    "lead",
    "season_revision",
    "stage",
    "cohort",
)
MODELS = (*CONTROLS, "challenger")
CALIBRATION_MINIMUM = 50
PAIRED_CONTROLS = (*CONTROLS, *("offset_" + name for name in CONTROLS))


def _calibration(matched):
    pairs = [
        (r["forecast"]["probability_by_need"], r["actual"] <= r["need_by"])
        for r in matched
        if r["forecast"]["probability_by_need"] is not None
    ]
    arrival_errors = [
        (day(r["arrival"]) - day(r["forecast"]["arrival_p50"])).days
        for r in matched
        if r["arrival"] and r["forecast"]["arrival_p50"] and r["forecast"]["basis"] != "inspection"
    ]
    buckets = []
    for k in range(5):
        rows = [(p, y) for p, y in pairs if min(4, int(5 * p)) == k]
        if rows:
            buckets.append(
                {
                    "from": k / 5,
                    "to": (k + 1) / 5,
                    "n": len(rows),
                    "on_time": sum(y for _, y in rows),
                    "mean_forecast": sum(p for p, _ in rows) / len(rows),
                }
            )
    return {
        "probability_n": len(pairs),
        "probability_bands": buckets,
        "brier": sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None,
        "arrival_n": len(arrival_errors),
        "arrival_mae": sum(map(abs, arrival_errors)) / len(arrival_errors) if arrival_errors else None,
        "arrival_bias": sum(arrival_errors) / len(arrival_errors) if arrival_errors else None,
    }


def _controls(query, candidates, cohort):
    done = [r for r in candidates if r.usable and r.part == query.part and r.supplier == query.supplier]
    local = [r for r in done if r.plant == query.plant] or done

    def shifted(rows):
        adjustments = [(r.usable - r.latest_due).days for r in (rows or local)]
        return (
            query.latest_due + timedelta(days=median_low(adjustments))
            if adjustments
            else query.latest_due
        )

    lead = [(r.usable - r.ordered).days for r in local]
    matched = [r for r in local if r.season == query.season and r.moved == query.moved]
    stage = shifted(local)
    if query.arrival and local:
        stage = query.arrival + timedelta(days=median_low((r.usable - r.arrival).days for r in local))
    stage = max(query.decision + timedelta(days=1), stage)
    return {
        "original": query.original_due,
        "latest": query.latest_due,
        "pooled": shifted(done),
        "plant": shifted(local),
        "recent": shifted(local[-20:]),
        "quarter": shifted([r for r in local if r.season == query.season]),
        "revision": shifted([r for r in local if r.moved == query.moved]),
        "season_revision": shifted(matched),
        "stage": stage,
        "cohort": cohort_median(query, candidates, cohort),
        "lead": query.ordered + timedelta(days=median_low(lead)) if lead else query.latest_due,
    }


def _metrics(row, prediction):
    error = (row.usable - prediction).days
    missing = None
    if row.portions:
        missing = max(0, row.required_qty - sum(q for d, q in row.portions if d <= prediction))
    return {
        "prediction": iso(prediction),
        "error": error,
        "late_pieces": missing,
        "false_ready": prediction <= row.need_by < row.usable,
        "false_alarm": row.usable <= row.need_by < prediction,
    }


def _summary(records, costs, controls=CONTROLS):
    matched = [r for r in records if r.get("scores")]
    n = len(matched)
    shortages = [r["short_by_need"] for r in matched if r["short_by_need"] is not None]
    results = {
        "matched": n,
        "holdout": len(records),
        "models": {},
        **_calibration(matched),
        "known_shortage_n": len(shortages),
        "actual_short_by_need": sum(shortages) if shortages else None,
        "p90_n": 0,
        "p90_covered": 0,
        "coverage": None,
        "planning_covered": 0,
        "planning_coverage": None,
        "best_control": None,
        "improvement": None,
        "no_extra_false_ready": None,
    }
    if not n:
        return results
    absolute = {}
    for model in (*controls, "challenger"):
        rows = [r["scores"][model] for r in matched]
        errors = [r["error"] for r in rows]
        absolute[model] = sum(map(abs, errors))
        ready = sum(r["false_ready"] for r in rows)
        alarms = sum(r["false_alarm"] for r in rows)
        priced = ready * costs[0] + alarms * costs[1] if None not in costs else None
        late = [r["late_pieces"] for r in rows if r["late_pieces"] is not None]
        results["models"][model] = {
            "mae": absolute[model] / n,
            "bias": sum(errors) / n,
            "late_pieces": sum(late) if late else None,
            "quantity_n": len(late),
            "false_ready": ready,
            "false_alarm": alarms,
            "cost_cents": priced,
        }
    bands = [r for r in matched if r["forecast"]["p90"]]
    hit = sum(r["actual"] <= r["forecast"]["p90"] for r in bands)
    service = [r for r in bands if r["forecast"]["planning_date"]]
    near = sum(r["actual"] <= r["forecast"]["planning_date"] for r in service)
    scores = results["models"]
    control = min(controls, key=lambda k: (absolute[k], scores[k]["false_ready"]))
    candidate, best = scores["challenger"], scores[control]
    results.update(
        {
            "p90_n": len(bands),
            "p90_covered": hit,
            "coverage": hit / len(bands) if bands else None,
            "planning_covered": near,
            "planning_coverage": near / len(service) if service else None,
            "best_control": control,
            "improvement": (absolute[control] - absolute["challenger"]) / absolute[control]
            if absolute[control]
            else None,
            "no_extra_false_ready": candidate["false_ready"] <= best["false_ready"],
        }
    )
    return results


def _issue(row, history, policy, strategy, history_through, observed_through, *, save_controls=False):
    query = row.visible(row.decision)
    if history_through is not None:
        query = replace(query, history_through=history_through)
    candidates = list(comparable(query, history))
    forecast = estimate(query, candidates, policy=policy, strategy=strategy)
    dates = {}
    if forecast["status"] == "forecast":
        # A frozen test can archive every control before the outcome arrives.
        # Rolling and calibration summaries only need controls for paired scores.
        scored = row.usable_recorded and row.usable_recorded <= observed_through
        if save_controls or scored:
            try:
                dates = _controls(query, candidates, forecast["cohort"])
            except OverflowError as exc:
                if scored:
                    raise ValueError(f"{row.line} control date outside the supported range") from exc
                # An open estimate remains visible, but cannot pass an issue check.
                dates = {}
        dates["challenger"] = day(forecast["p50"])
    return query, forecast, dates


def _score(row, forecast, dates, through):
    outcome = row.visible(through)
    record = {
        "line": row.line,
        "plant": row.plant,
        "need_by": iso(row.need_by),
        "quarter": row.season + 1,
        "expedited": row.expedited,
        "full_line": row.required_qty == row.qty,
        "actual": iso(outcome.usable),
        "arrival": iso(outcome.arrival),
        "required_qty": row.required_qty,
        "short_by_need": None,
        "forecast": forecast,
    }
    if dates and outcome.usable:
        if row.portions:
            record["short_by_need"] = max(
                0, row.required_qty - sum(q for d, q in row.portions if d <= row.need_by)
            )
        record["scores"] = {name: _metrics(row, value) for name, value in dates.items()}
    return record


def _lane(query):
    """Keep inspection waits apart from pre-arrival decisions, even on one release type."""
    return (
        query.plant,
        query.supplier,
        query.part,
        query.unit,
        query.quantity_class,
        query.inspection,
        query.expedited,
        query.arrival is not None,
    )


def _offsets(records):
    scores = [r["scores"] for r in records if "scores" in r]
    n = len(scores)
    result = {"matched": n, "unresolved": len(records) - n}
    if n < CALIBRATION_MINIMUM or result["unresolved"]:
        return result
    # A positive error means the observed clearance came after the estimate.
    # Use the same signed median error correction for every simple control.
    result["offset_days"] = {name: median_low(row[name]["error"] for row in scores) for name in MODELS}
    rank = (9 * (n + 1) + 9) // 10
    result["upper_offset_days"] = sorted(row["challenger"]["error"] for row in scores)[rank - 1]
    return result


def _adjust(query, forecast, dates, offsets):
    """Fit is already locked. Only issue-time facts can constrain the shadow dates."""
    evidence = {**offsets, "p50": None, "p90": None}
    if "offset_days" not in offsets:
        return evidence, {}
    floor = query.decision + timedelta(days=1)
    if forecast["arrival_p50"]:
        floor = max(floor, day(forecast["arrival_p50"]))
    predicted = {
        name: max(floor, prediction + timedelta(days=offsets["offset_days"][name]))
        for name, prediction in dates.items()
    }
    median = predicted["challenger"]
    evidence.update(p50=iso(median), median_floor=iso(floor), offset_days=dict(offsets["offset_days"]))
    if forecast["p90"] is not None:
        tail = dates["challenger"] + timedelta(days=offsets["upper_offset_days"])
        evidence["p90"] = iso(max(median, tail))
    # Keep all raw controls in the race. A constant bias correction alone
    # cannot win by denying the comparator the very same adjustment.
    both = {k: dates[k] for k in CONTROLS if k in dates}
    both.update({"offset_" + k: predicted[k] for k in CONTROLS if k in predicted})
    both["challenger"] = median
    return evidence, both


def _paired_summary(pairs, costs):
    result = {}
    for i, (name, controls) in enumerate((("raw", CONTROLS), ("adjusted", PAIRED_CONTROLS))):
        rows = [pair[i] for pair in pairs]
        summary = _summary(rows, costs, controls)
        summary["covered_before_p90"] = sum(
            r["actual"] < r["forecast"]["p90"] for r in rows if r.get("scores") and r["forecast"]["p90"]
        )
        result[name] = summary
    return result


def _freeze(period, rows, split, costs, policy, strategy):
    start, last_issue = period
    trained = start - timedelta(days=1)
    locked = split - timedelta(days=1)
    history = [row.visible(trained) for row in rows if row.decision <= trained]
    calibration = []
    groups = defaultdict(list)
    for row in rows:
        if start <= row.decision <= last_issue:
            query, forecast, dates = _issue(row, history, policy, strategy, trained, locked)
            record = _score(row, forecast, dates, locked)
            calibration.append(record)
            if dates and record["full_line"]:
                groups[_lane(query)].append(record)
    full = [r for r in calibration if r["full_line"]]
    selection = _summary(full, costs)
    pending = sum(r["forecast"]["status"] == "forecast" and not r["actual"] for r in full)
    supported = selection["matched"] >= CALIBRATION_MINIMUM and not pending
    study = {
        "advisory_only": True,
        "training_rows": len(history),
        "history_through": iso(trained),
        "calibration_start": iso(start),
        "calibration_issue_end": iso(last_issue),
        "calibration_through": iso(locked),
        "follow_up_rows": sum(last_issue < row.decision <= locked for row in rows),
        "minimum": CALIBRATION_MINIMUM,
        "selection": selection,
        "partial": _summary([r for r in calibration if not r["full_line"]], costs),
        "unresolved_issued": pending,
        "locked_control": selection["best_control"] if supported else None,
    }
    offsets = {}
    for number, (lane, group) in enumerate(groups.items(), 1):
        for record in group:
            record["calibration_group"] = number
        offsets[lane] = {"group": number, **_offsets(group)}
    return history, trained, study, offsets, calibration


def evaluate(document: dict, *, policy=Policy(), strategy: Strategy | None = None) -> dict:
    if document.get("schema") != "history-v1":
        raise ValueError("Expected history-v1")
    split = day(document["holdout_start"], "holdout_start")
    through = day(document["through"], "through")
    if through < split:
        raise ValueError("through must include holdout_start")
    costs = document.get("false_ready_cents"), document.get("false_alarm_cents")
    if any(v is not None and (type(v) is not int or v < 0) for v in costs):
        raise ValueError("Provide nonnegative integer costs in cents")
    rows = history_rows(document["rows"])
    previous = []
    trained = study = None
    offsets = {}
    calibration = []
    pairs = []
    period = calibration_period(document)
    if period is not None:
        previous, trained, study, offsets, calibration = _freeze(
            period, rows, split, costs, policy, strategy
        )
    records = []
    for row in rows:
        if row.decision > through:
            break
        if row.decision >= split:
            query, forecast, dates = _issue(
                row, previous, policy, strategy, trained, through, save_controls=study is not None
            )
            record = _score(row, forecast, dates, through)
            if study is not None and dates and "scores" not in record:
                record["control_dates"] = {k: iso(dates[k]) for k in CONTROLS if k in dates}
                if not record["control_dates"]:
                    record["control_reason"] = "A control date is outside the supported range."
            if study is not None and dates and record["full_line"]:
                prior = offsets.get(_lane(query), {"matched": 0, "unresolved": 0})
                extra, corrected = _adjust(query, forecast, dates, prior)
                record["adjustment"] = extra
                if corrected:
                    shadow = {
                        **forecast,
                        "p50": extra["p50"],
                        "p90": extra["p90"],
                        "planning_date": None,
                        "planning_probability": None,
                        "probability_by_need": None,
                    }
                    paired = _score(row, shadow, corrected, through)
                    pairs.append((record, paired))
            records.append(record)
        if trained is None:
            previous.append(replace(row, portions=()))

    # Partial-quantity decisions are reported, but cannot satisfy the full-line target.
    full = [r for r in records if r["full_line"]]
    combined = _summary(full, costs)
    if study is not None:
        study["locked_result"] = combined["models"].get(study["locked_control"])
        study["comparison"] = _paired_summary(pairs, costs)
        study["plants"] = {
            plant: _paired_summary([pair for pair in pairs if pair[0]["plant"] == plant], costs)
            for plant in sorted({r["plant"] for r in full})
        }
    plants = {
        plant: _summary([r for r in full if r["plant"] == plant], costs)
        for plant in sorted({r["plant"] for r in full})
    }
    regimes = {
        str(k): _summary([r for r in full if r["quarter"] == k], costs)
        for k in sorted({r["quarter"] for r in full})
    }
    depth = {
        label: _summary([r for r in full if low <= r["forecast"]["completed"] < high], costs)
        for label, low, high in (
            ("0–19", 0, 20),
            ("20–49", 20, 50),
            ("50–99", 50, 100),
            ("100+", 100, float("inf")),
        )
    }
    expedited = {
        name: _summary([r for r in full if r["expedited"] == flag], costs)
        for name, flag in (("ordinary", False), ("expedited", True))
    }
    supported = [p for p in plants.values() if p["matched"] >= 50]
    controls = {
        "full_samples": combined["matched"] >= 200,
        "two_plants": len(supported) >= 2,
        "mae": combined["improvement"] is not None and combined["improvement"] >= 0.20,
        "false_ready": combined["no_extra_false_ready"] is True,
        "supported_p90": combined["p90_n"] >= 200 and 0.85 <= combined["coverage"] <= 0.95,
        "plant_p90": len(supported) >= 2
        and all(p["p90_n"] >= 50 and 0.85 <= p["coverage"] <= 0.95 for p in supported),
    }
    return {
        "schema": "evaluation-v1",
        **({"frozen": study, "calibration_records": calibration} if study is not None else {}),
        **({"strategy": strategy.name} if strategy is not None else {}),
        "source": document.get("source", "unspecified"),
        "holdout_start": iso(split),
        "through": iso(through),
        "holdout": len(records),
        "unresolved": sum(not r["actual"] for r in records),
        "abstained": sum(r["forecast"]["status"] in {"changed", "insufficient"} for r in records),
        "statuses": dict(Counter(r["forecast"]["status"] for r in records)),
        "combined": combined,
        "plants": plants,
        "quarters": regimes,
        "depth": depth,
        "expedite": expedited,
        "policy": asdict(policy),
        "partial": _summary([r for r in records if not r["full_line"]], costs),
        "full_line_checks": controls,
        "target_pass": all(controls.values()),
        "false_ready_cents": costs[0],
        "false_alarm_cents": costs[1],
        "records": records,
    }


def _issue_facts(document, *, blind):
    split = day(document["holdout_start"])
    through = day(document["through"])
    prior, orders = {}, {}
    for row in history_rows(document["rows"]):
        if row.decision < split:
            prior[row.line] = row
            continue
        if row.decision > through:
            raise ValueError("A comparison cannot include a release outside its decision period")
        facts = row.visible(row.decision)
        if blind and (row.usable or row.portions or facts.arrival != row.arrival):
            raise ValueError(f"{row.line} issue snapshot already contains outcome evidence")
        orders[row.line] = facts
    return prior, orders


def _issued_dates(record):
    if "scores" in record:
        return {k: v["prediction"] for k, v in record["scores"].items()}
    dates = record.get("control_dates", {})
    if dates.keys() != set(CONTROLS):
        raise ValueError(f"{record['line']} missing issued control predictions")
    return {**dates, "challenger": record["forecast"]["p50"]}


def check_issue(original, issued, followup, scored):
    """Compare two frozen evaluations. The caller supplies each input and its verified report."""
    if "frozen" not in issued or "frozen" not in scored:
        raise ValueError("Compare two frozen evaluations with calibration_start")

    def settings(document, report):
        fields = {k: v for k, v in document.items() if k not in ("rows", "through")}
        return fields, report["policy"], report.get("strategy")

    if settings(original, issued) != settings(followup, scored):
        raise ValueError("The evaluation settings changed after issue")
    if day(followup["through"]) < day(original["through"]):
        raise ValueError("The observation cutoff cannot move backwards")
    prior, orders = _issue_facts(original, blind=True)
    history, current = _issue_facts(followup, blind=False)
    if prior != history or issued["calibration_records"] != scored["calibration_records"]:
        raise ValueError("Training or calibration history changed after issue")
    if issued["frozen"]["locked_control"] != scored["frozen"]["locked_control"]:
        raise ValueError("The locked control changed after issue")
    before = {r["line"]: r for r in issued["records"]}
    after = {r["line"]: r for r in scored["records"]}
    if not orders or not (orders.keys() == current.keys() == before.keys() == after.keys()):
        raise ValueError("The release set must be nonempty and unchanged after issue")
    forecasts = resolved = 0
    for line, facts in orders.items():
        if facts != current[line]:
            raise ValueError(f"{line} decision facts changed after issue")
        first, last = before[line], after[line]
        if first["forecast"] != last["forecast"] or first.get("adjustment") != last.get("adjustment"):
            raise ValueError(f"{line} shadow prediction changed after issue")
        if first["forecast"]["status"] == "forecast":
            if _issued_dates(first) != _issued_dates(last):
                raise ValueError(f"{line} scored prediction differs from issue")
            forecasts += 1
            resolved += int("scores" in last)
    return {
        "issued_through": original["through"],
        "decisions": len(orders),
        "forecasts": forecasts,
        "resolved": resolved,
    }
