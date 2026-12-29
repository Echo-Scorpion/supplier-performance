"""Receiving eligibility, separate from supplier dates, bookings and quality approval."""

import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .csvio import day
from .model import checked_id
from .storage import encode, fingerprint


def instant(value, where="timestamp") -> datetime:
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-5][0-9])",
        value,
    ):
        raise ValueError(f"{where} requires an ISO timestamp with a UTC offset")
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{where} invalid timestamp {value!r}") from error


def zone(name):
    checked_id(name, "Plant zone")
    if name in {"UTC", "Z"}:
        return UTC
    if re.fullmatch(r"[+-][0-9]{2}:[0-5][0-9]", name):
        sign = 1 if name[0] == "+" else -1
        return timezone(sign * timedelta(hours=int(name[1:3]), minutes=int(name[4:6])))
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(
            f"Unavailable IANA zone {name!r}. Supply zone data or a documented fixed offset."
        ) from exc


def _windows(values):
    windows = []
    if not isinstance(values, list):
        raise ValueError("Receiving windows must be a list")
    for pair in values:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or any(not isinstance(v, str) or not re.fullmatch("[0-9]{2}:[0-5][0-9]", v) for v in pair)
        ):
            raise ValueError("Use [opening HH:MM, exclusive cutoff HH:MM] pairs")
        start, end = map(time.fromisoformat, pair)
        if end <= start or windows and start < windows[-1][1]:
            raise ValueError("Receiving windows must be increasing, nonempty and disjoint")
        windows.append((start, end))
    return windows


class ReceivingCalendar:
    def __init__(self, config):
        if not isinstance(config, dict):
            raise ValueError("Missing calendar configuration")
        if "revision" in config and "version" in config:
            raise ValueError("Provide a single calendar revision")
        self.revision = checked_id(config.get("revision", config.get("version")), "Calendar revision")
        self.signature = fingerprint(encode(config))
        self.zone_name = config.get("zone")
        self.tz = zone(config.get("zone"))
        self.weekdays = config.get("weekdays", [1, 2, 3, 4, 5])
        if not isinstance(self.weekdays, list) or any(
            type(i) is not int or i not in range(1, 8) for i in self.weekdays
        ):
            raise ValueError("Use ISO weekdays 1 through 7")
        if "weekly" in config:
            weekly = config["weekly"]
            if (
                "windows" in config
                or "weekdays" in config
                or not isinstance(weekly, dict)
                or any(k not in tuple("1234567") for k in weekly)
            ):
                raise ValueError("Weekly receiving pairs need ISO weekday keys 1 through 7")
            self.weekly = {int(k): _windows(v) for k, v in weekly.items()}
        else:
            windows = _windows(config.get("windows"))
            self.weekly = {w: windows for w in self.weekdays}
        if "closed" in config and "closed_dates" in config:
            raise ValueError("Use one set of closed calendar dates")
        self.closed = {day(x) for x in config.get("closed", config.get("closed_dates", []))}
        self.cutoff = None
        if "cutoff" in config:
            cutoff = config["cutoff"]
            if not isinstance(cutoff, str) or not re.fullmatch("[0-9]{2}:[0-5][0-9]", cutoff):
                raise ValueError("Cutoff must use HH:MM")
            self.cutoff = time.fromisoformat(cutoff)
        self.overrides = {day(k): _windows(v) for k, v in config.get("overrides", {}).items()}
        if self.closed.intersection(self.overrides):
            raise ValueError("A closed date cannot also have an override")

    def local(self, when: datetime) -> datetime:
        if when.tzinfo is None:
            raise ValueError("Plant time requires an explicit offset")
        return when.astimezone(self.tz)

    def schedule(self):
        """Portable receiving rules, restricted to the fields used for projections."""

        def pairs(values):
            return [
                [a.isoformat(timespec="minutes"), b.isoformat(timespec="minutes")] for a, b in values
            ]

        rules = {
            "zone": self.zone_name,
            "revision": self.revision,
            "weekly": {str(d): pairs(intervals) for d, intervals in self.weekly.items()},
            "closed": sorted(d.isoformat() for d in self.closed),
            "overrides": {d.isoformat(): pairs(intervals) for d, intervals in self.overrides.items()},
        }
        if self.cutoff is not None:
            rules["cutoff"] = self.cutoff.isoformat(timespec="minutes")
        return rules

    def opening_from_day(self, projected: date, cutoff: datetime):
        """The earliest possible opening when a forecast has day precision only."""
        midnight = datetime.combine(projected, time.min, tzinfo=self.tz).astimezone(UTC)
        return self.next_receiving(max(midnight, cutoff.astimezone(UTC)))

    def on(self, d: date):
        if d in self.closed:
            return ()
        windows = self.overrides.get(d, self.weekly.get(d.isoweekday(), ()))
        if not self.cutoff:
            return windows
        return [(a, min(b, self.cutoff)) for a, b in windows if a < self.cutoff]

    def revision_on(self, d: date):
        return self.revision

    def eligible(self, when: datetime) -> bool:
        local = self.local(when)
        return any(a <= local.time() < b for a, b in self.on(local.date()))

    def next_receiving(self, when: datetime) -> datetime | None:
        local = self.local(when)
        if self.eligible(when):
            return local
        # Look at both repeated occurrences, and skip nonexistent civil minutes.
        # Search is bounded. Unknown availability must never become a clearance.
        utc_now = when.astimezone(UTC)
        # A fall-back may reopen part of a window whose opening itself was unique.
        fold_later = (
            datetime.combine(local.date(), time.max, tzinfo=self.tz).utcoffset() < local.utcoffset()
        )
        for offset in range(367):
            d = local.date() + timedelta(days=offset)
            choices = []
            for start, end in self.on(d):
                opening = datetime.combine(d, start)
                while opening.time() < end:
                    real = set()
                    for fold in (0, 1):
                        utc = opening.replace(tzinfo=self.tz, fold=fold).astimezone(UTC)
                        if self.local(utc).replace(tzinfo=None) == opening:
                            real.add(utc)
                    if real:
                        future = [t for t in real if t >= utc_now]
                        if not future and offset == 0 and fold_later:
                            opening += timedelta(minutes=1)
                            continue
                        choices.extend(future)
                        break
                    opening += timedelta(minutes=1)
            if choices:
                return self.local(min(choices))
        return None


class _DatedCalendar(ReceivingCalendar):
    """One zone, with complete schedule replacements selected by knowledge and effective dates."""

    def __init__(self, config, cutoff, known):
        self.zone_name = config["zone"]
        self.tz = zone(config["zone"])
        history = config["revisions"]
        if not isinstance(history, list) or set(config) != {"zone", "revisions"}:
            raise ValueError("Provide a plant zone and an array of calendar revisions")
        self.schedules = {}
        visible = []
        ids = set()
        for row in history:
            recorded = instant(row["recorded_at"], "Calendar recording")
            if recorded > known:
                continue
            effective = day(row["effective_from"], "Calendar effective date")
            if row.get("zone", config["zone"]) != config["zone"]:
                raise ValueError("A schedule revision cannot silently change the plant zone")
            schedule = ReceivingCalendar({**row, "zone": config["zone"]})
            if schedule.revision in ids or (effective, recorded) in self.schedules:
                raise ValueError("Ambiguous calendar revision")
            ids.add(schedule.revision)
            self.schedules[effective, recorded] = schedule
            visible.append(schedule.signature)
        self.signature = fingerprint(encode(sorted(visible)))
        self.revision = self.revision_on(self.local(cutoff).date())

    def _at(self, d):
        selected = max((k for k in self.schedules if k[0] <= d), default=None)
        if selected is None:
            raise ValueError(f"No effective receiving calendar for {d}")
        return self.schedules[selected]

    def schedule(self):
        revisions = []
        for (effective, recorded), schedule in sorted(self.schedules.items()):
            revisions.append(
                {
                    **schedule.schedule(),
                    "effective_from": effective.isoformat(),
                    "recorded_at": recorded.isoformat(),
                }
            )
        return {"zone": self.zone_name, "revisions": revisions}

    def revision_on(self, d):
        return self._at(d).revision

    def on(self, d):
        return self._at(d).on(d)


def select_calendar(config, cutoff, known):
    if not isinstance(config, dict):
        raise ValueError("Expected a receiving calendar")
    if "revisions" in config:
        return _DatedCalendar(config, cutoff, known)
    if "recorded_at" in config or "effective_from" in config:
        return _DatedCalendar({"zone": config["zone"], "revisions": [config]}, cutoff, known)
    return ReceivingCalendar(config)
