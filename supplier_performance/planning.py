"""Quantity-specific observations and shadow forecasts from a reviewed release."""

from dataclasses import asdict, replace

from .calendar import instant, select_calendar
from .csvio import day
from .estimation import Policy, Strategy, comparable, estimate, history_rows, observation
from .model import checked_id, iso, pieces

CONTEXT = ("plant", "supplier", "part", "unit", "family", "supplier_group", "inspection", "expedited")


def _threshold(events, required):
    total = 0
    for when, qty in sorted(events):
        total += qty
        if total >= required:
            return when
    return None


def _answer(review, item, req, rows, policy, through, strategy=None):
    required = pieces(req["required_qty"], "Required quantity")
    if required > item["qty"]:
        raise ValueError(f"Required quantity exceeds order on {item['line']}")
    need = day(req["need_by"], "need_by")
    context = {k: item[k] for k in CONTEXT if k in item}
    for k in req:
        if k not in CONTEXT and k not in ("line", "required_qty", "need_by"):
            raise ValueError(f"Unknown request field {k!r}")
        if k in CONTEXT:
            if k in context and context[k] != req[k]:
                raise ValueError(f"Request {k} conflicts with release {item['line']}")
            if k == "expedited":
                if type(req[k]) is not bool:
                    raise ValueError("expedited requires a Boolean")
            else:
                checked_id(req[k], k)
            context[k] = req[k]
    if context.get("unit", "pc") != "pc":
        raise ValueError("Requests require stock pieces (pc)")
    arrival = _threshold(((r["arrived"], r["qty"]) for r in item["receipts"]), required)
    clearance = _threshold(
        ((c["day"], c["qty"]) for r in item["receipts"] for c in r["clearances"]), required
    )
    stock = item.get("stock")
    pending = max(min(required, item["received"]) - item["cleared"], 0)
    if stock is not None:
        pending = min(pending, stock["held"] + stock["at_gate"])
    needs_booking = stock is not None and required > item["received"] - stock["at_gate"]
    earliest = item.get("next_receiving") if needs_booking else None
    active = item["state"] == "active"
    free = stock["free"] if stock and active else None
    decision = item.get("local_cutoff", review["as_of"])
    when = decision[:10] if decision else None
    answer = {
        "schema": "forecast-v1",
        **({"strategy": strategy.name} if strategy is not None else {}),
        "line": item["line"],
        "required_qty": required,
        "need_by": iso(need),
        "cleared": item["cleared"],
        "arrival": arrival,
        "cleared_on": clearance,
        "awaiting_arrival": max(required - item["received"], 0),
        "pending_clearance": pending,
        "free": free,
        "short_free": max(0, required - free) if free is not None else None,
        "earliest_receiving": earliest,
        "decision": when,
        "original_due": item["original_due"],
        "latest_due": item["latest_due"],
        "status": "insufficient",
        "basis": "release evidence",
        "context": context,
        "arrival_p50": arrival,
        "p50": None,
        "p90": None,
        "planning_date": None,
        "planning_probability": None,
        "probability_by_need": None,
        "completed": 0,
        "censored": 0,
    }
    if not active:
        return {**answer, "reason": "Cancelled release. Reconcile remaining material."}
    if clearance:
        return {
            **answer,
            "status": "observed",
            "reason": "Gross clearance documented. Check reservations and station delivery.",
        }
    if stock and (stock["rejected"] or stock["returned"]):
        return {**answer, "reason": "Reconcile returns and rejected quantities before forecasting."}
    if needs_booking and (not earliest or earliest[:10] > iso(need)):
        return {**answer, "reason": "No receiving window for the required pieces by the need date."}
    if not when:
        return {**answer, "reason": "Provide the decision cutoff."}
    if review.get("known_at") and instant(review["known_at"]) != instant(review["as_of"]):
        return {**answer, "reason": "A restated review cannot support an original prediction."}
    if need < day(when):
        return {**answer, "reason": "Need date has passed. Review the recorded quantities."}
    if not item["original_due"]:
        return {**answer, "reason": "An eligible commitment is missing."}
    if any(k not in context for k in ("plant", "supplier", "part", "unit")):
        return {
            **answer,
            "reason": "Add plant, supplier, part and stock unit to compare historical releases.",
        }
    query = observation(
        {
            "line": item["line"],
            "ordered": item["ordered"],
            "decision": when,
            "qty": item["qty"],
            "confirmed": item["promises"][-1]["confirmed"],
            "required_qty": required,
            "need_by": iso(need),
            "arrival": arrival,
            "original_due": item["original_due"],
            "latest_due": item["latest_due"],
            **context,
        }
    )
    # A timestamp within a day cannot establish that the whole day passed.
    closed = day(item.get("due_through", when))
    observed = min(closed, through or closed)
    query = replace(query, closed_through=closed, history_through=observed)
    result = estimate(query, list(comparable(query, rows)), policy=policy, strategy=strategy)
    if needs_booking and not arrival and result.get("p50"):
        # An opening today cannot cover a truck that is still several days away.
        projected = result["arrival_p50"]
        schedule = review.get("receiving_schedules", {}).get(item["plant"])
        opening = None
        if projected and schedule:
            cutoff = instant(review["as_of"])
            calendar = select_calendar(schedule, cutoff, instant(review["known_at"]))
            opening = calendar.opening_from_day(day(projected), cutoff)
        earliest = opening.isoformat() if opening else None
        answer.update(arrival_p50=projected, projected_receiving=earliest)
    if (
        needs_booking
        and result.get("p50")
        and (not earliest or earliest[:10] > min(iso(need), result["p50"]))
    ):
        reason = (
            "Projected receiving is after the need date. Withhold the historical probability."
            if earliest and earliest[:10] > iso(need)
            else "The estimate has no confirmed receiving window between arrival and predicted clearance."
        )
        return {
            **answer,
            "reason": reason,
            "completed": result["completed"],
            "censored": result["censored"],
            "cohort": result["cohort"],
        }
    return {**answer, **result, "history_through": iso(observed), "policy": asdict(policy)}


def forecast(
    snapshot,
    *,
    line,
    required_qty,
    need_by,
    history=None,
    policy=Policy(),
    strategy: Strategy | None = None,
    **context,
):
    """Assess a single threshold. Absence of stock evidence never means free inventory."""
    request = dict(line=line, required_qty=required_qty, need_by=need_by, **context)
    item = next((r for r in snapshot["lines"] if r["line"] == line), None)
    if item is None:
        raise ValueError(f"Request names unknown release {line!r}")
    return _answer(
        snapshot, item, request, history_rows([] if history is None else history), policy, None, strategy
    )


def attach_requests(review, requests, history=None):
    """Return a new review. Results do not enter allocation, scores or any system of record."""
    if requests.get("schema") != "requests-v1" or not isinstance(requests.get("requests"), list):
        raise ValueError("Expected requests-v1 with a requests array")
    policy = Policy(**requests.get("policy", {}))
    rows, through = [], None
    if history is not None:
        if history.get("schema") != "history-v1":
            raise ValueError("Expected history-v1")
        rows = history_rows(history["rows"])
        through = day(history["through"]) if "through" in history else None
    lines = {row["line"]: {k: v for k, v in row.items() if k != "forecasts"} for row in review["lines"]}
    seen = set()
    for req in requests["requests"]:
        line = checked_id(req["line"], "Request")
        if line not in lines:
            raise ValueError(f"Request names unknown release {line!r}")
        key = line, req["required_qty"], req["need_by"]
        if key in seen:
            raise ValueError(f"Duplicate threshold request on {line!r}")
        seen.add(key)
        item = lines[line]
        item.setdefault("forecasts", []).append(_answer(review, item, req, rows, policy, through))
    return {**review, "lines": list(lines.values())}
