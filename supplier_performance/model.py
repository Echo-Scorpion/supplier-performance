"""Purchase releases and calendar-day decisions. No files, clocks or persistence."""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache


class InvalidPacket(ValueError):
    """A documented business error with a stable wire representation."""

    def __init__(self, code: str, receipt: str, *sources: str):
        self.code, self.receipt, self.sources = code, receipt, sources
        super().__init__(f"{code} for {receipt!r} at {', '.join(sources)}")

    def as_dict(self):
        return {"status": "invalid", "code": self.code, "receipt": self.receipt}


@lru_cache(maxsize=2048)
def iso(day: date | None) -> str | None:
    return day.isoformat() if day is not None else None


def checked_id(value, context: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{context} needs a nonblank text ID")
    return value


def pieces(value, context: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{context} needs a positive integer quantity")
    return value


@dataclass(frozen=True, slots=True)
class Line:
    line: str
    ordered: date
    qty: int
    state: str = "active"
    source: str = "line"


@dataclass(frozen=True, slots=True)
class Promise:
    line: str
    confirmed: date
    due: date
    source: str = "promise"


@dataclass(frozen=True, slots=True)
class Clearance:
    qty: int
    day: date
    source: str = "clearance"


@dataclass(frozen=True, slots=True)
class Receipt:
    receipt: str
    line: str
    qty: int
    arrived: date
    usable: date | None = None
    source: str = "receipt"
    portions: tuple[Clearance, ...] = ()
    clearances: tuple[Clearance, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        if not isinstance(self.portions, tuple):
            object.__setattr__(self, "portions", tuple(self.portions))
        rows = (
            (Clearance(self.qty, self.usable, self.source),)
            if self.usable is not None
            else self.portions
        )
        object.__setattr__(self, "clearances", tuple(rows))


@dataclass(frozen=True, slots=True)
class Packet:
    lines: tuple[Line, ...]
    promises: tuple[Promise, ...]
    receipts: tuple[Receipt, ...]

    def __post_init__(self):
        for field_name in ("lines", "promises", "receipts"):
            object.__setattr__(self, field_name, tuple(getattr(self, field_name)))


@dataclass(frozen=True, slots=True)
class Decision:
    order: Line
    promises: tuple[Promise, ...]
    receipts: tuple[Receipt, ...]
    original_due: date | None
    frozen_due: date | None
    first_usable: date | None
    complete_receipt: date | None
    complete_usable: date | None
    received: int
    cleared: int
    excluded: str | None

    @property
    def line(self):
        return self.order.line

    @property
    def first_arrival(self) -> date | None:
        return self.receipts[0].arrived if self.receipts else None

    @property
    def outstanding(self) -> int:
        return self.order.qty - self.received

    @property
    def waiting(self) -> int:
        return self.received - self.cleared

    def met(self, due: date | None) -> bool | None:
        if self.excluded or due is None or self.complete_receipt is None:
            return None
        return self.complete_receipt <= due

    @property
    def met_original(self):
        return self.met(self.original_due)

    @property
    def met_frozen(self):
        return self.met(self.frozen_due)

    def missing_on(self, day: date) -> int:
        if self.complete_receipt is not None and self.complete_receipt <= day:
            return 0
        return self.order.qty - sum(r.qty for r in self.receipts if r.arrived <= day)

    def cleared_on(self, day: date) -> int:
        return sum(c.qty for r in self.receipts for c in r.clearances if c.day <= day)

    def clearance_day(self, required_qty: int) -> date | None:
        pieces(required_qty, "Required pieces")
        total = 0
        for c in sorted((c for r in self.receipts for c in r.clearances), key=lambda c: c.day):
            total += c.qty
            if total >= required_qty:
                return c.day
        return None

    def as_dict(self) -> dict:
        def elapsed(day):
            return (day - self.order.ordered).days if day is not None else None

        return {
            "line": self.line,
            "first_usable_days": elapsed(self.first_usable),
            "complete_receipt_days": elapsed(self.complete_receipt),
            "complete_usable_days": elapsed(self.complete_usable),
            "original_due": iso(self.original_due),
            "frozen_due": iso(self.frozen_due),
            "met_original": self.met_original,
            "met_frozen": self.met_frozen,
            "excluded": self.excluded,
        }


@dataclass(frozen=True, slots=True)
class Review:
    lines: tuple[Decision, ...]
    as_of: date | None = None

    def explain(self, line: str) -> Decision:
        for decision in self.lines:
            if decision.line == line:
                return decision
        raise KeyError(line)

    def counts(self) -> dict:
        return {
            "met_original": sum(d.met_original is True for d in self.lines),
            "met_frozen": sum(d.met_frozen is True for d in self.lines),
            "scored_lines": sum(d.excluded is None for d in self.lines),
        }

    def as_dict(self) -> dict:
        return {"status": "ok", **self.counts(), "lines": [d.as_dict() for d in self.lines]}


def _check_day(day, source):
    if type(day) is not date:
        raise ValueError(f"{source} needs a plant-local date")


def _decide(order, promises, receipts):
    receipts = tuple(sorted(receipts, key=lambda r: (r.arrived, r.receipt)))
    promises = tuple(sorted(promises, key=lambda p: (p.confirmed, p.due, p.source)))
    eligible = [p for p in promises if not receipts or p.confirmed < receipts[0].arrived]
    received = usable = 0
    first_clearance = last_clearance = None
    for receipt in receipts:
        received += receipt.qty
        # Inspection can clear a later arrival first, even within a split lot.
        for c in receipt.clearances:
            usable += c.qty
            if first_clearance is None or c.day < first_clearance:
                first_clearance = c.day
            if last_clearance is None or c.day > last_clearance:
                last_clearance = c.day
    exclusion = None
    if order.state == "cancelled":
        exclusion = "cancelled"
    elif received != order.qty:
        exclusion = "open"
    elif not eligible:
        exclusion = "no_promise"
    return Decision(
        order,
        promises,
        receipts,
        eligible[0].due if eligible else None,
        eligible[-1].due if eligible else None,
        first_clearance,
        receipts[-1].arrived if received == order.qty else None,
        last_clearance if usable == order.qty else None,
        received,
        usable,
        exclusion,
    )


def analyze(packet: Packet, *, policy: str = "promise-v1", as_of: date | None = None) -> Review:
    """Use the supplied state. A date filter cannot reconstruct missing recording times."""
    if policy != "promise-v1":
        raise ValueError(f"Unsupported scoring policy {policy!r}")
    if as_of is not None:
        _check_day(as_of, "As-of")
    orders = {}
    for o in packet.lines:
        checked_id(o.line, o.source)
        if o.line in orders:
            raise ValueError(f"Duplicate line {o.line!r} at {orders[o.line].source} and {o.source}")
        pieces(o.qty, o.source)
        _check_day(o.ordered, o.source)
        if o.state not in ("active", "cancelled"):
            raise ValueError(f"{o.source} needs active or cancelled state")
        orders[o.line] = o

    origins = {}
    for r in packet.receipts:
        checked_id(r.receipt, r.source)
        if r.receipt in origins:
            raise InvalidPacket("duplicate_receipt", r.receipt, origins[r.receipt], r.source)
        origins[r.receipt] = r.source

    # Validate the entire supplied packet. Only the decision is date-filtered.
    promises, receipts = defaultdict(list), defaultdict(list)
    confirmations, totals = {}, defaultdict(int)
    for p in packet.promises:
        if p.line not in orders:
            raise ValueError(f"Unknown line {p.line!r} at {p.source}")
        _check_day(p.confirmed, p.source)
        _check_day(p.due, p.source)
        prior = confirmations.setdefault((p.line, p.confirmed), p)
        if prior.due != p.due:
            raise ValueError(
                f"Review conflicting confirmations for {p.line!r} at {prior.source} and {p.source}"
            )
        if as_of is None or p.confirmed <= as_of:
            promises[p.line].append(p)

    for r in packet.receipts:
        if r.line not in orders:
            raise ValueError(f"Unknown line {r.line!r} at {r.source}")
        pieces(r.qty, r.source)
        _check_day(r.arrived, r.source)
        if r.arrived < orders[r.line].ordered:
            raise ValueError(f"Arrival before order at {r.source}")
        if r.usable is not None and r.portions:
            raise ValueError(f"Duplicate clearance representations at {r.source}")
        released = 0
        future_clearance = False
        for c in r.clearances:
            pieces(c.qty, c.source)
            _check_day(c.day, c.source)
            if c.day < r.arrived:
                raise InvalidPacket("before_arrival", r.receipt, r.source)
            released += c.qty
            if as_of is not None and c.day > as_of:
                future_clearance = True
        if released > r.qty:
            raise ValueError(f"Clearance exceeds receipt at {r.source}")
        totals[r.line] += r.qty
        order = orders[r.line]
        if totals[r.line] > order.qty:
            raise ValueError(
                f"Over-receipt on {r.line!r} ({totals[r.line]} > {order.qty}) at {r.source} against {order.source}"
            )
        if as_of is not None:
            if r.arrived > as_of:
                continue
            if future_clearance:
                r = replace(r, usable=None, portions=tuple(c for c in r.clearances if c.day <= as_of))
        receipts[r.line].append(r)
    return Review(
        tuple(
            _decide(orders[k], promises[k], receipts[k])
            for k in sorted(orders)
            if as_of is None or orders[k].ordered <= as_of
        ),
        as_of,
    )
