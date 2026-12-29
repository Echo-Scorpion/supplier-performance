"""Compare advisory interventions using identical eligible stock and demand."""

from collections import Counter
from copy import deepcopy
from fractions import Fraction

from .calendar import instant, select_calendar
from .model import checked_id, pieces
from .stock import cover


def _amount(value, label):
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def _outcome(jobs, pools):
    assignments = cover(list(jobs.values()), list(pools.values()), by_deadline=True)
    return {
        "jobs": assignments,
        **{k: sum(j[k] for j in assignments) for k in ("short", "late", "unsourced")},
    }


def compare_options(snapshot, plants, assumptions):
    """No commits or reservations. A location change consumes supply at its origin."""
    if assumptions.get("schema") != "options-v1":
        raise ValueError("Expected options-v1")
    assumptions = deepcopy(assumptions)
    cost = _amount(assumptions["short_piece_cost_cents"], "short_piece_cost_cents")
    now = instant(snapshot["as_of"])
    jobs = {j["job"]: j for j in snapshot["jobs"]}
    if any(instant(j["need_by"]) < now for j in jobs.values()):
        raise ValueError("Compare future needs from a snapshot before the first deadline")
    pools = {s["line"]: dict(s) for s in snapshot["pools"]}
    on_hand = frozenset(pools)
    lines = {row["line"]: row for row in snapshot["lines"]}
    calendars = {k: select_calendar(v, now, instant(snapshot["known_at"])) for k, v in plants.items()}
    if {k: v.signature for k, v in calendars.items()} != snapshot["calendar_signatures"]:
        raise ValueError("Receiving calendar revision differs from the reviewed snapshot")
    slots = {}
    for slot in assumptions.get("quality_slots", []):
        key = checked_id(slot["id"], "Inspection slot")
        if key in slots or slot["plant"] not in calendars or instant(slot["at"]) < now:
            raise ValueError(f"Invalid or duplicate inspection slot {key!r}")
        pieces(slot["qty"], key)
        slots[key] = slot
    future, used = {}, Counter()

    def allocation(demand, supply):
        consumed = Counter()
        for pool in supply.values():
            if pool.get("slot") is None or not pool["free"]:
                continue
            key = pool["slot"]
            consumed[key] += pool["free"]
            if consumed[key] > slots[key]["qty"]:
                raise ValueError(f"Exceeded inspection capacity for slot {key!r}")
        return {**_outcome(demand, supply), "slot_use": dict(consumed)}

    def projected(source, name, qty, entry, *, gated=True):
        usable = instant(entry["available_at"])
        if usable < now:
            raise ValueError("Scenario availability cannot precede the snapshot")
        if gated:
            arrival = instant(entry["arrive_at"])
            window = calendars[source["plant"]].next_receiving(arrival)
            if arrival < now or window is None or window > usable:
                raise ValueError(f"{name} availability precedes receiving eligibility")
        slot = entry.get("slot")
        if "quality_slots" in assumptions or slot is not None:
            if (
                slot not in slots
                or source["plant"] != slots[slot]["plant"]
                or instant(slots[slot]["at"]) != usable
            ):
                raise ValueError(f"{name} must identify a matching inspection slot, plant and time")
        return {**source, "line": name, "free": qty, "available_at": usable.isoformat(), "slot": slot}

    for supply in assumptions["supplies"]:
        key = checked_id(supply["id"], "Supply")
        line, stage = supply["line"], supply["stage"]
        if (
            key in lines
            or key in pools
            or line not in on_hand
            or stage not in ("outstanding", "held", "at_gate")
        ):
            raise ValueError(f"Invalid, cancelled or duplicate supply {key!r}")
        qty = pieces(supply["qty"], key)
        row = lines[line]
        limit = row["outstanding"] if stage == "outstanding" else row["stock"][stage]
        used[line, stage] += qty
        if used[line, stage] > limit:
            raise ValueError(f"{key} exceeds {stage} stock on {line}")
        if stage == "at_gate":
            window = calendars[row["plant"]].next_receiving(now)
            if window is None or window > instant(supply["available_at"]):
                raise ValueError(f"{key} availability precedes receiving eligibility")
        pools[key] = projected(pools[line], key, qty, supply, gated=stage == "outstanding")
        future[key] = stage
    baseline = allocation(jobs, pools)
    original = {j["job"]: j["short"] for j in baseline["jobs"]}
    choices = []
    names = set()
    for spec in assumptions["options"]:
        name = checked_id(spec["name"], "Option")
        if name in names:
            raise ValueError(f"Duplicate option {name}")
        names.add(name)
        price = _amount(spec["cost_cents"], name)
        probability = _amount(spec["success_bp"], name)
        if probability > 10000:
            raise ValueError("Success basis points must be between 0 and 10000")
        current = {k: dict(v) for k, v in pools.items()}
        demand = {k: dict(v) for k, v in jobs.items()}
        for i, action in enumerate(spec["actions"]):
            kind = action["kind"]
            if kind == "reschedule":
                revised = instant(action["need_by"])
                if revised < now:
                    raise ValueError("A revised need cannot precede the snapshot")
                demand[action["job"]]["need_by"] = revised.isoformat()
                continue
            qty = pieces(action["qty"], name)
            key = f"{name} / {i + 1}"
            if key in current or key in lines:
                raise ValueError(f"Duplicate supply identity {key}")
            if kind == "transfer":
                origin = action["line"]
                if origin not in on_hand or current[origin]["free"] < qty:
                    raise ValueError(f"{name} exceeds free stock")
                pool = current[origin]
                if action["to"] == pool["plant"] or action["to"] not in calendars:
                    raise ValueError(f"{name} needs another known plant")
                pool["free"] -= qty
                target = {**pool, "plant": action["to"]}
                current[key] = projected(target, key, qty, action)
                continue
            if kind not in {"expedite", "alternate", "inspection"}:
                raise ValueError(f"Unsupported intervention {kind!r}")
            origin = action["supply"]
            stage = "held" if kind == "inspection" else "outstanding"
            if future.get(origin) != stage or current[origin]["free"] < qty:
                raise ValueError(f"{name} needs enough {stage} supply")
            if kind == "alternate":
                checked_id(action["supplier"], name)
            pool = current[origin]
            pool["free"] -= qty
            if instant(action["available_at"]) >= instant(pool["available_at"]):
                raise ValueError(f"{name} must bring the usable supply forward")
            current[key] = projected(
                pool, origin if not pool["free"] else key, qty, action, gated=stage == "outstanding"
            )
        result = allocation(demand, current)
        # Restore the original deadlines without changing the revised assignment order.
        # This measures actual impact on the initial promises, including displaced jobs.
        for job in result["jobs"]:
            deadline = jobs[job["job"]]["need_by"]
            job["original_need_by"] = deadline
            job["short_original"] = job["unsourced"] + sum(
                a["qty"] for a in job["assignments"] if instant(a["available_at"]) > instant(deadline)
            )
        original_short = sum(j["short_original"] for j in result["jobs"])
        delta = baseline["short"] - original_short
        benefit = round(Fraction(delta * cost * probability, 10000))
        new_shortages = [j["job"] for j in result["jobs"] if j["short_original"] > original[j["job"]]]
        choices.append(
            {
                **result,
                "name": name,
                "cost_cents": price,
                "success_bp": probability,
                "short_original": original_short,
                "expected_benefit_cents": benefit,
                "net_cents": benefit - price,
                "new_shortages": new_shortages,
                "actions": spec["actions"],
            }
        )
    candidates = [c for c in choices if c["net_cents"] > 0 and not c["new_shortages"]]
    candidate = max(candidates, key=lambda c: c["net_cents"], default=None)
    return {
        "baseline": baseline,
        "options": choices,
        "assumptions": assumptions,
        "review_first": candidate["name"] if candidate else None,
    }
