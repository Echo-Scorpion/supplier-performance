"""Physical conservation and job ownership. Quantities are integer stock pieces."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from .calendar import ReceivingCalendar
from .model import Clearance, Receipt, checked_id, pieces


def pack_review(agreement, ordered):
    revision = checked_id(agreement["revision"], "Agreement revision")
    pack = pieces(agreement["pack"], revision)
    multiple = pieces(agreement["multiple"], revision)
    demand = pieces(agreement["demand"], revision)
    grouped = pack * multiple
    whole = (demand + pack - 1) // pack
    packs = ((demand + grouped - 1) // grouped) * multiple
    return {
        **agreement,
        "packs": packs,
        "minimum": packs * pack,
        "excess": ordered - demand,
        "whole_packs": whole,
        "whole_pack_excess": whole * pack - demand,
        "multiple_excess": (packs - whole) * pack,
        "matches_minimum": ordered == packs * pack,
    }


def identity(row):
    return row["plant"], row["part"], row["unit"]


@dataclass
class Lot:
    receipt: str
    line: str
    qty: int
    arrival: datetime
    origin: str
    calendar: ReceivingCalendar
    booked: int = 0
    held: int = 0
    rejected: int = 0
    returned: int = 0
    free: int = 0
    reserved: Counter = field(default_factory=Counter)
    delivered: Counter = field(default_factory=Counter)
    clearances: list = field(default_factory=list)

    def balances(self):
        return {
            "at_gate": self.qty - self.booked,
            "held": self.held,
            "rejected": self.rejected,
            "returned": self.returned,
            "free": self.free,
            "reserved": sum(self.reserved.values()),
            "delivered": sum(self.delivered.values()),
        }

    def as_receipt(self):
        return Receipt(
            self.receipt,
            self.line,
            self.qty,
            self.calendar.local(self.arrival).date(),
            source=self.origin,
            portions=tuple(self.clearances),
        )

    def as_dict(self):
        eligible = self.calendar.next_receiving(self.arrival)
        return {
            "receipt": self.receipt,
            "qty": self.qty,
            "arrived_at": self.calendar.local(self.arrival).isoformat(),
            "eligible_at": eligible.isoformat() if eligible else None,
            "eligible_revision": self.calendar.revision_on(eligible.date()) if eligible else None,
            "booked": self.booked,
            **self.balances(),
            "reservations": dict(+self.reserved),
            "station_deliveries": dict(+self.delivered),
        }

    def apply(self, event, at: datetime):
        action, origin = event["kind"], event["id"]
        qty = pieces(event["qty"], origin)
        job = event.get("job")
        if action == "receive":
            if not self.calendar.eligible(at):
                raise ValueError(f"{origin} receiving outside calendar {self.calendar.revision}")
            self.booked += qty
            self.held += qty
        elif action == "clear":
            self.held -= qty
            self.free += qty
            self.clearances.append(Clearance(qty, self.calendar.local(at).date(), origin))
        elif action == "reject":
            self.held -= qty
            self.rejected += qty
        elif action == "return":
            bucket = event["from"]
            if bucket not in ("held", "free", "rejected"):
                raise ValueError(f"{origin} return must identify held, free or rejected stock")
            setattr(self, bucket, getattr(self, bucket) - qty)
            self.returned += qty
        elif action == "reserve":
            self.free -= qty
            self.reserved[job] += qty
        elif action == "release":
            self.reserved[job] -= qty
            self.free += qty
        elif action == "deliver":
            self.reserved[job] -= qty
            self.delivered[job] += qty
        else:
            raise ValueError(f"{origin} unsupported movement {action!r}")
        counts = self.balances()
        if min(counts.values()) < 0 or min(self.reserved.values(), default=0) < 0:
            raise ValueError(f"{origin} insufficient eligible stock or reservation on {self.receipt}")
        if sum(counts.values()) != self.qty:
            raise ValueError(f"{origin} stock did not reconcile")


def cover(jobs: list, supply: list, *, by_deadline=False) -> list[dict]:
    """Allocate once in need order, respecting named reservations and station deliveries."""
    from .calendar import instant

    pools = {}
    for s in supply:
        pools.setdefault(identity(s), []).append([s["line"], s["free"], instant(s["available_at"])])
    for items in pools.values():
        items.sort(key=lambda supply: (supply[2], supply[0]))
    results = []
    for job in sorted(jobs, key=lambda j: (instant(j["need_by"]), j["job"])):
        protected = job["reserved"] + job["delivered"]
        if protected > job["qty"]:
            raise ValueError(f"Excess reservations for job {job['job']!r}")
        missing = job["qty"] - protected
        late = 0
        deadline = instant(job["need_by"])
        assignments = []
        for lot in pools.get(identity(job), []):
            if not missing:
                break
            take = min(missing, lot[1])
            if take:
                lot[1] -= take
                missing -= take
                delayed = by_deadline and lot[2] > deadline
                if delayed:
                    late += take
                assignments.append(
                    {"line": lot[0], "qty": take, "late": delayed, "available_at": lot[2].isoformat()}
                )
        results.append(
            {
                **job,
                "assignments": assignments,
                "short": missing + late,
                "late": late,
                "unsourced": missing,
                "material_ready": job["delivered"] == job["qty"],
            }
        )
    return results
