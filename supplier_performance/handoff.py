"""A planner can verify conserved quantities and job coverage without the buyer's file."""

import re
from collections import Counter, defaultdict
from copy import deepcopy

from .calendar import instant
from .model import checked_id, pieces
from .stock import cover, identity

BUCKETS = ("at_gate", "held", "rejected", "returned", "free", "reserved", "delivered")
RELEASE = (
    "line",
    "plant",
    "part",
    "unit",
    "state",
    "qty",
    "received",
    "outstanding",
    "cleared",
    "stock",
    "calendar_revision",
    "next_receiving",
    "lots",
)
JOB = (
    "job",
    "plant",
    "part",
    "unit",
    "qty",
    "need_by",
    "reserved",
    "delivered",
    "assignments",
    "short",
    "station_completed_at",
    "station_by_need",
    "material_ready",
)


def planner_handoff(review):
    """For timestamped reviews with a snapshot ID. No actions, prices or stock forecasts."""
    if review.get("schema") != "review-v1" or review.get("basis") != "timestamped evidence":
        raise ValueError("The planner handoff needs a timestamped supply review")
    output = {
        "schema": "availability-v1",
        "advisory_only": True,
        "snapshot": review.get("snapshot"),
        "as_of": review["as_of"],
        "known_at": review["known_at"],
        "releases": [],
        "jobs": [{k: deepcopy(job[k]) for k in JOB} for job in review["jobs"]],
    }
    for row in review["lines"]:
        release = {k: deepcopy(row[k]) for k in RELEASE}
        release["agreement_revision"] = row["agreement"]["revision"] if row["agreement"] else None
        origins = {r["receipt"]: r["source"] for r in row["receipts"]}
        transfers = defaultdict(list)
        for event in row["events"]:
            if (
                event["kind"] == "deliver"
                and not event["replaced_by"]
                and not event.get("outside_cutoff")
            ):
                transfers[event["receipt"]].append(
                    {k: event[k] for k in ("id", "job", "qty", "at", "recorded_at")}
                )
        for lot in release["lots"]:
            lot["arrival_event"] = origins[lot["receipt"]]
            if lot["delivered"]:
                lot["station_events"] = transfers[lot["receipt"]]
        output["releases"].append(release)
    validate_handoff(output)
    return output


def _require(ok, label):
    if not ok:
        raise ValueError(f"Inconsistent availability handoff ({label})")


def _count(qty):
    _require(type(qty) is int and qty >= 0, "stock count")
    return qty


def _index(items, field):
    _require(isinstance(items, list), field)
    result = {}
    for item in items:
        key = checked_id(item[field], field)
        _require(key not in result, field)
        for k in ("plant", "part"):
            checked_id(item[k], k)
        _require(item["unit"] == "pc", "unit")
        pieces(item["qty"], field)
        result[key] = item
    return result


def validate_handoff(document, *, expected_snapshot=None, expected_as_of=None, expected_known_at=None):
    """Check a downstream read. Compare to an independently trusted snapshot before use."""
    try:
        _validate(document, expected_snapshot, expected_as_of, expected_known_at)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError(f"Malformed availability handoff ({exc})") from exc


def _validate(doc, expected_snapshot, expected_as_of, expected_known_at):
    _require(doc["schema"] == "availability-v1" and doc["advisory_only"] is True, "version")
    _require(re.fullmatch("[a-f0-9]{64}", doc["snapshot"]) is not None, "snapshot ID")
    if expected_snapshot is not None:
        _require(doc["snapshot"] == expected_snapshot, "snapshot mismatch")
    cutoff = instant(doc["as_of"])
    known = instant(doc["known_at"])
    if expected_as_of is not None:
        _require(cutoff == instant(expected_as_of), "effective cutoff")
    if expected_known_at is not None:
        _require(known == instant(expected_known_at), "knowledge cutoff")
    releases = _index(doc["releases"], "line")
    jobs = _index(doc["jobs"], "job")
    receipts, origins = set(), set()
    latest_delivery, supply = {}, []
    reserved, delivered, available = Counter(), Counter(), Counter()
    for key, row in releases.items():
        _require(row["state"] in ("active", "cancelled"), "release state")
        checked_id(row["calendar_revision"], "calendar revision")
        total = Counter()
        for lot in row["lots"]:
            rid = checked_id(lot["receipt"], "receipt")
            origin = checked_id(lot["arrival_event"], "arrival event")
            _require(origin not in origins, "duplicate arrival event")
            origins.add(origin)
            _require(rid not in receipts and instant(lot["arrived_at"]) <= min(cutoff, known), "receipt")
            receipts.add(rid)
            qty = pieces(lot["qty"], rid)
            counts = {k: _count(lot[k]) for k in BUCKETS}
            _require(sum(counts.values()) == qty and _count(lot["booked"]) + lot["at_gate"] == qty, rid)
            total.update(counts)
            eligible = instant(lot["eligible_at"]) if lot["eligible_at"] is not None else None
            if eligible is not None:
                checked_id(lot["eligible_revision"], "eligibility revision")
                _require(eligible >= instant(lot["arrived_at"]), "eligibility before arrival")
            if lot["booked"]:
                _require(eligible is not None and eligible <= min(cutoff, known), "booking")
            for by_job, field, counter in (
                ("reservations", "reserved", reserved),
                ("station_deliveries", "delivered", delivered),
            ):
                amount = 0
                for name, n in lot[by_job].items():
                    _require(name in jobs and identity(jobs[name]) == identity(row), "job identity")
                    amount += pieces(n, name)
                    counter[name] += n
                _require(amount == lot[field], field)
            details = Counter()
            for event in lot.get("station_events", []):
                source = checked_id(event["id"], "station event")
                _require(source not in origins, "duplicate station event")
                origins.add(source)
                at, stamp = instant(event["at"]), instant(event["recorded_at"])
                _require(
                    eligible is not None and eligible <= at <= cutoff and at <= stamp <= known,
                    "station chronology",
                )
                job = checked_id(event["job"], "station job")
                details[job] += pieces(event["qty"], source)
                latest_delivery[job] = max(latest_delivery.get(job, at), at)
            _require(dict(details) == lot["station_deliveries"], "station evidence")
        _require(all(total[k] == _count(row["stock"][k]) for k in BUCKETS), key)
        received = _count(row["received"])
        _require(
            sum(total.values()) == received and received + _count(row["outstanding"]) == row["qty"], key
        )
        net = total["free"] + total["reserved"] + total["delivered"]
        _require(net <= _count(row["cleared"]) <= net + total["returned"], "gross clearance")
        if row["state"] == "active":
            available[key] = total["free"]
            supply.append(
                {
                    "line": key,
                    **{k: row[k] for k in ("plant", "part", "unit")},
                    "free": total["free"],
                    "available_at": doc["as_of"],
                }
            )
        else:
            _require(not total["reserved"], "cancelled reservation")
    for name, job in jobs.items():
        _require(
            _count(job["reserved"]) == reserved[name] and _count(job["delivered"]) == delivered[name],
            name,
        )
        assigned = 0
        for portion in job["assignments"]:
            key = portion["line"]
            _require(key in releases and identity(releases[key]) == identity(job), "assignment identity")
            qty = pieces(portion["qty"], key)
            available[key] -= qty
            assigned += qty
            _require(
                available[key] >= 0
                and instant(portion["available_at"]) == cutoff
                and portion["late"] is False,
                "overdrawn or hypothetical assignment",
            )
        _require(
            assigned + _count(job["short"]) + reserved[name] + delivered[name] == job["qty"], "coverage"
        )
        complete = delivered[name] == job["qty"]
        _require(job["material_ready"] is complete, "station status")
        due = instant(job["need_by"])
        stamp = job["station_completed_at"]
        _require((stamp is not None) == complete, "station completion")
        if complete:
            _require(instant(stamp) == latest_delivery[name], "station time")
        expected = instant(stamp) <= due if complete else False if min(cutoff, known) >= due else None
        _require(job["station_by_need"] is expected, "station deadline")

    def allocation(job):
        # Time and eligibility were already checked as instants, so equivalent
        # timestamp offsets and list ordering do not affect identity.
        return sorted((a["line"], a["qty"]) for a in job["assignments"])

    for expected in cover(list(jobs.values()), supply):
        actual = jobs[expected["job"]]
        _require(
            allocation(actual) == allocation(expected) and actual["short"] == expected["short"],
            "allocation differs from need order",
        )
