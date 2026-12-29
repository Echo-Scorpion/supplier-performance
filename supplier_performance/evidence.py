"""Explain scoring and operational follow-up without changing the v1 wire contract."""

from collections import Counter, defaultdict
from datetime import date

from .model import Decision, Review, iso

ROUTES = {
    "buyer": "Purchasing",
    "inspection": "Inspection",
    "monitor": "Monitor",
    "done": "No action",
    "excluded": "Cancelled",
    "receiving": "Receiving",
    "planning": "Planning",
}


def route(d: Decision, through: date | None) -> tuple[str, str]:
    if d.excluded == "cancelled":
        return "excluded", "Cancelled release. Keep the evidence and exclude the score."
    if d.original_due is None:
        return "buyer", "Confirm the commitment. No eligible promise is documented."
    if d.outstanding and through and min(d.original_due, d.frozen_due) <= through:
        return "buyer", "Check the outstanding balance. A commitment date has passed."
    if d.waiting:
        return "inspection", "Check clearance evidence before using the pending pieces."
    if d.outstanding:
        if not through:
            return "monitor", "Open balance. Supply a cutoff to assess lateness."
        return "monitor", "Monitor the outstanding pieces against future commitments."
    if not d.met_original or not d.met_frozen:
        return "buyer", "Review the physical delivery and its accepted promise history."
    return "done", "Physical promises met and all ordered pieces have cleared."


def _promise_use(first_arrival, p, eligible):
    if first_arrival is not None and p.confirmed >= first_arrival:
        return "same day" if p.confirmed == first_arrival else "after arrival"
    first = p.confirmed == eligible[0].confirmed
    last = p.confirmed == eligible[-1].confirmed
    if first and last:
        return "original and frozen"
    return "original" if first else "frozen" if last else "superseded"


def detail(d: Decision, through: date | None) -> dict:
    owner, reason = route(d, through)
    first_arrival = d.first_arrival
    eligible = [x for x in d.promises if first_arrival is None or x.confirmed < first_arrival]
    result = {
        **d.as_dict(),
        "source": d.order.source,
        "ordered": iso(d.order.ordered),
        "qty": d.order.qty,
        "state": d.order.state,
        "route": owner,
        "reason": reason,
        "received": d.received,
        "outstanding": d.outstanding,
        "cleared": d.cleared,
        "waiting": d.waiting,
        "first_arrival": iso(first_arrival),
        "first_usable": iso(d.first_usable),
        "complete_receipt": iso(d.complete_receipt),
        "complete_usable": iso(d.complete_usable),
        "latest_due": iso(d.promises[-1].due) if d.promises else None,
        "promises": [
            {
                "confirmed": iso(p.confirmed),
                "due": iso(p.due),
                "source": p.source,
                "use": _promise_use(first_arrival, p, eligible),
            }
            for p in d.promises
        ],
        "receipts": [
            {
                "receipt": r.receipt,
                "arrived": iso(r.arrived),
                "qty": r.qty,
                "cleared": r.qty if r.usable is not None else sum(c.qty for c in r.clearances),
                "source": r.source,
                "clearances": [
                    {"qty": c.qty, "day": iso(c.day), "source": c.source} for c in r.clearances
                ],
            }
            for r in d.receipts
        ],
    }
    for name, due in (("original", d.original_due), ("frozen", d.frozen_due)):
        known = due is not None and (d.complete_receipt is not None or (through and due <= through))
        result[name + "_late_qty"] = d.missing_on(due) if known and d.order.state == "active" else None
        result[name + "_bias_days"] = (d.complete_receipt - due).days if d.excluded is None else None
    return result


def evidence(review: Review, *, through_by_line: dict[str, date] | None = None) -> dict:
    """Compare commitments maturing through a closed day, including open balances."""
    due = None
    if review.as_of is not None or through_by_line is not None:
        due = {
            k: dict(releases=0, misses=0, pieces_late=0, still_outstanding=0)
            for k in ("original", "frozen")
        }
    lines = []
    for d in review.lines:
        through = through_by_line[d.line] if through_by_line is not None else review.as_of
        entry = detail(d, through)
        lines.append(entry)
        if due is None or d.order.state == "cancelled":
            continue
        for name, deadline in (("original", d.original_due), ("frozen", d.frozen_due)):
            if deadline is not None and deadline <= through:
                row = due[name]
                row["releases"] += 1
                row["misses"] += int(entry[name + "_late_qty"] > 0)
                row["pieces_late"] += entry[name + "_late_qty"]
                row["still_outstanding"] += d.outstanding
    return {
        "schema": "review-v1",
        "policy": "promise-v1",
        "as_of": iso(review.as_of),
        **review.counts(),
        "exclusions": dict(Counter(d.excluded for d in review.lines if d.excluded)),
        "due": due,
        "lines": lines,
    }


def group_releases(lines):
    """Summarize like releases within a plant. Duration samples are separate from scoring."""
    from statistics import median

    dimensions = ("supplier", "part", "unit", "qty", "plant", "inspection", "expedited")
    groups = defaultdict(list)
    for row in lines:
        groups[tuple(row.get(k) for k in dimensions)].append(row)
    result = []
    for key, rows in groups.items():
        active = [row for row in rows if row["state"] == "active"]
        physical = [r["complete_receipt_days"] for r in active if r["complete_receipt_days"] is not None]
        usable = [r["complete_usable_days"] for r in active if r["complete_usable_days"] is not None]
        result.append(
            {
                **dict(zip(dimensions, key, strict=True)),
                "releases": len(rows),
                "cancelled": len(rows) - len(active),
                "met_original": sum(r["met_original"] is True for r in active),
                "met_frozen": sum(r["met_frozen"] is True for r in active),
                "scored_lines": sum(r["excluded"] is None for r in active),
                "open": sum(r["excluded"] == "open" for r in active),
                "no_promise": sum(r["excluded"] == "no_promise" for r in active),
                "receipt_n": len(physical),
                "median_receipt_days": median(physical) if physical else None,
                "usable_n": len(usable),
                "median_days": median(usable) if usable else None,
                "min_days": min(usable, default=None),
                "max_days": max(usable, default=None),
            }
        )
    return result
