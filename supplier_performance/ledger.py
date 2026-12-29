"""Replay timestamped evidence. Event time and knowledge time are separate."""

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta

from .calendar import instant, select_calendar
from .csvio import day
from .evidence import evidence, group_releases
from .model import InvalidPacket, Line, Packet, Promise, analyze, checked_id, pieces
from .stock import Lot, cover, identity, pack_review

KINDS = (
    "promise",
    "arrive",
    "receive",
    "clear",
    "reject",
    "release",
    "return",
    "reserve",
    "deliver",
    "expedite",
    "cancel",
    "void",
)


def _visible(records, key, known, cutoff):
    visible = {}
    for row in records:
        name = checked_id(row[key], key)
        recorded = instant(row.get("recorded_at", row.get("at")), name)
        if recorded > known:
            continue
        effective = instant(row["at"], name) if "at" in row else recorded
        if recorded < effective:
            raise ValueError(f"{name} recorded before {key}")
        if effective > cutoff:
            continue
        if name in visible:
            raise ValueError(f"Duplicate {key} {name!r}")
        visible[name] = row
    return visible


def _events(events, cutoff, known):
    """Resolve one linear correction history per fact before effective-time filtering."""
    available = {}
    for e in events:
        eid = checked_id(e["id"], "Event")
        recorded = instant(e.get("recorded_at", e["at"]), eid)
        if recorded > known:
            continue
        if eid in available:
            raise ValueError(f"Duplicate event ID {eid!r}")
        at = instant(e["at"], eid)
        if recorded < at:
            raise ValueError(f"{eid} recorded before occurrence")
        if e["kind"] not in KINDS:
            raise ValueError(f"{eid} unknown event kind")
        available[eid] = (at, recorded, e)
    superseded = {}
    for eid, (at, recorded, event) in available.items():
        if "supersedes" not in event:
            if event["kind"] == "void":
                raise ValueError(f"{eid} void needs a predecessor")
            continue
        prior = event["supersedes"]
        if prior not in available or prior in superseded:
            raise ValueError(f"{eid} missing or branched correction {prior!r}")
        _, before, old = available[prior]
        if recorded <= before or not isinstance(event.get("reason"), str) or not event["reason"].strip():
            raise ValueError(f"{eid} requires a later recording time and correction reason")
        if event["line"] != old["line"] or (
            event["kind"] != "void"
            and any(event.get(k) != old.get(k) for k in ("kind", "job", "receipt"))
        ):
            raise ValueError(f"{eid} cannot change correction identity")
        superseded[prior] = eid
    # Restatement can move a receipt across the effective cutoff in either
    # direction. Include the known correction chain as evidence, without
    # admitting that later receipt or unrelated later events into the balance.
    relevant = {eid for eid, (at, _, _) in available.items() if at <= cutoff}
    todo = list(relevant)
    while todo:
        eid = todo.pop()
        for linked in (superseded.get(eid), available[eid][2].get("supersedes")):
            if linked is not None and linked not in relevant:
                relevant.add(linked)
                todo.append(linked)
    current, audit = [], []
    for eid, (at, recorded, e) in sorted(available.items(), key=lambda x: (x[1][1], x[0])):
        if eid not in relevant:
            continue
        entry = {**e, "recorded_at": recorded.isoformat(), "replaced_by": superseded.get(eid)}
        if at > cutoff:
            entry["outside_cutoff"] = True
        else:
            entry.pop("outside_cutoff", None)
        audit.append(entry)
        if at <= cutoff and eid not in superseded and e["kind"] != "void":
            current.append((at, e))
    current.sort(key=lambda pair: (pair[0], KINDS.index(pair[1]["kind"]), pair[1]["id"]))
    return current, audit


def _job_rows(jobs, lots, handoffs, cutoff):
    reserved, handed = Counter(), Counter()
    for lot in lots.values():
        reserved.update(lot.reserved)
        handed.update(lot.delivered)
    results = []
    for key, job in jobs.items():
        deadline = instant(job["need_by"])
        complete = handoffs.get(key) if handed[key] == job["qty"] else None
        results.append(
            {
                **job,
                "reserved": reserved[key],
                "delivered": handed[key],
                "station_completed_at": complete.isoformat() if complete else None,
                "station_by_need": complete <= deadline
                if complete
                else False
                if cutoff >= deadline
                else None,
            }
        )
    return results


def replay(document: dict, *, as_of: str | None = None, known_at: str | None = None) -> dict:
    """Produce a deterministic read-only view as originally known or deliberately restated."""
    try:
        return _replay(deepcopy(document), as_of, known_at)
    except (TypeError, KeyError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError(f"Invalid supply-v1 input ({exc})") from exc


def _replay(doc, as_of, known_at):
    if doc.get("schema") != "supply-v1":
        raise ValueError("Expected supply-v1")
    cutoff = instant(as_of if as_of is not None else doc["as_of"], "as_of")
    known = instant(known_at, "known_at") if known_at is not None else cutoff
    # An earlier knowledge horizon cannot establish that a later deadline was missed.
    observed_until = min(cutoff, known)
    calendars = {
        checked_id(k, "Plant"): select_calendar(v, cutoff, known) for k, v in doc["plants"].items()
    }
    orders = _visible(doc["orders"], "line", known, cutoff)
    jobs = _visible(doc.get("jobs", []), "job", known, cutoff)
    through, lines, agreements = {}, {}, {}
    for record in [*orders.values(), *jobs.values()]:
        for k in ("plant", "part", "unit"):
            checked_id(record[k], k)
        if record["plant"] not in calendars:
            raise ValueError(f"Missing calendar for {record['plant']!r}")
        if record["unit"] != "pc":
            raise ValueError("supply-v1 needs normalized integer stock pieces (pc)")
        pieces(record["qty"], record.get("line", record.get("job")))
    for name, job in jobs.items():
        instant(job["need_by"], name)
        instant(job["recorded_at"], name)
    for k, order in orders.items():
        cal = calendars[order["plant"]]
        checked_id(order["supplier"], k)
        at = instant(order["at"], k)
        if instant(order.get("recorded_at", order["at"]), k) < at:
            raise ValueError(f"{k} recorded before order")
        lines[k] = Line(k, cal.local(at).date(), order["qty"], source=f"orders/{k}")
        through[k] = cal.local(observed_until).date() - timedelta(days=1)
        if "agreement" in order:
            agreement = order["agreement"]
            if day(agreement["effective"]) > lines[k].ordered:
                raise ValueError(f"{k} future agreement")
            agreements[k] = pack_review(agreement, order["qty"])

    current, audit = _events(doc["events"], cutoff, known)
    lots, promises, allocations = {}, [], Counter()
    lots_by_line = defaultdict(list)
    handoffs = {}
    expedited = defaultdict(list)
    for at, e in current:
        k, eid, kind = e["line"], e["id"], e["kind"]
        if k not in orders or at < instant(orders[k]["at"]):
            raise ValueError(f"{eid} unknown or not yet ordered release {k!r}")
        order = orders[k]
        cal = calendars[order["plant"]]
        if kind == "cancel":
            if any(any(lot.reserved.values()) for lot in lots_by_line[k]):
                raise ValueError(f"{eid} reconcile existing reservations on {k} before cancelling")
            lines[k] = replace(lines[k], state="cancelled")
            continue
        if kind == "promise":
            promises.append(Promise(k, cal.local(at).date(), day(e["due"], eid), eid))
            continue
        if kind == "expedite":
            cost = e.get("cost_cents")
            if "cost_cents" not in e or (cost is not None and (type(cost) is not int or cost < 0)):
                raise ValueError(f"{eid} requires nonnegative cost_cents or an explicit null")
            expedited[k].append(cost)
            continue
        rid = checked_id(e["receipt"], eid)
        if kind == "arrive":
            if rid in lots:
                raise InvalidPacket("duplicate_receipt", rid, lots[rid].origin, eid)
            lots[rid] = Lot(rid, k, pieces(e["qty"], eid), at, eid, cal)
            lots_by_line[k].append(lots[rid])
            continue
        if rid not in lots or lots[rid].line != k:
            raise ValueError(f"{eid} missing prior arrival on {k!r} for {rid!r}")
        if kind in {"reserve", "release", "deliver"}:
            job = e["job"]
            if job not in jobs or identity(jobs[job]) != identity(order):
                raise ValueError(f"{eid} incompatible job, plant, item or unit")
            if instant(jobs[job]["recorded_at"]) > at:
                raise ValueError(f"{eid} job not yet recorded")
            if kind == "reserve":
                allocations[job] += pieces(e["qty"], eid)
            elif kind == "release":
                allocations[job] -= pieces(e["qty"], eid)
            elif kind == "deliver":
                handoffs[job] = at
            if allocations[job] > jobs[job]["qty"]:
                raise ValueError(f"{eid} excess reservations for job {job!r}")
            if lines[k].state == "cancelled":
                raise ValueError(f"{eid} cancelled stock requires review")
        lots[rid].apply(e, at)

    packet = Packet(
        tuple(lines.values()), tuple(promises), tuple(lot.as_receipt() for lot in lots.values())
    )
    review = analyze(packet)
    result = evidence(review, through_by_line=through)
    events = defaultdict(list)
    for e in audit:
        events[e["line"]].append(e)
    pools = []
    next_windows = {}
    for item in result["lines"]:
        k = item["line"]
        order = orders[k]
        line_lots = [lot.as_dict() for lot in lots_by_line[k]]
        balances = {
            key: sum(lot[key] for lot in line_lots)
            for key in ("at_gate", "held", "rejected", "returned", "free", "reserved", "delivered")
        }
        cal = calendars[order["plant"]]
        if order["plant"] not in next_windows:
            opening = cal.next_receiving(cutoff)
            next_windows[order["plant"]] = opening.isoformat() if opening else None
        item.update({key: order[key] for key in ("plant", "part", "unit", "supplier")})
        for key in ("family", "supplier_group", "inspection"):
            if key in order:
                item[key] = checked_id(order[key], key)
        costs = expedited.get(k, [])
        item.update(
            {
                "lots": line_lots,
                "stock": balances,
                "events": events[k],
                "next_receiving": next_windows[order["plant"]],
                "expedite_cost_cents": sum(costs) if None not in costs else None,
                "agreement": agreements.get(k),
                "expedited": k in expedited,
                "calendar_revision": cal.revision,
                "local_cutoff": cal.local(cutoff).isoformat(),
                "due_through": through[k].isoformat(),
            }
        )
        if item["state"] == "cancelled":
            continue
        pools.append(
            {
                **{key: order[key] for key in ("plant", "part", "unit")},
                "line": k,
                "free": balances["free"],
                "available_at": cutoff.isoformat(),
            }
        )
        if item["route"] == "buyer" and (item["outstanding"] or item["original_due"] is None):
            if balances["at_gate"]:
                item["reason"] += " Check separate receiving and booking evidence."
            if balances["held"]:
                item["reason"] += " Ask inspection about the held pieces separately."
        elif balances["at_gate"]:
            item.update(
                route="receiving", reason="Arrival recorded. Check receiving eligibility and booking."
            )
        elif balances["held"]:
            item.update(route="inspection", reason="Confirm the held quantity with quality.")
        elif balances["rejected"] or balances["returned"]:
            item.update(
                route="buyer", reason="Reconcile rejected or returned stock before assuming coverage."
            )
        elif item["route"] == "inspection":
            item.update(
                route="planning", reason="Reconcile stock movements with the production requirement."
            )
    planned = cover(_job_rows(jobs, lots, handoffs, observed_until), pools)
    result.update(
        {
            "as_of": cutoff.isoformat(),
            "known_at": known.isoformat(),
            "basis": "timestamped evidence",
            "jobs": planned,
            "pools": pools,
            "calendar_revisions": {k: v.revision for k, v in calendars.items()},
            "calendar_signatures": {k: v.signature for k, v in calendars.items()},
            "receiving_schedules": {k: v.schedule() for k, v in calendars.items()},
            "groups": group_releases(result["lines"]),
        }
    )
    return result
