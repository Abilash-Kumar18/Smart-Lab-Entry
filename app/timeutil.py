"""Timezone, time-parsing, slot-default, and closing-cutoff helpers."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from app.config import settings
from app.errors import ApiError


def tz() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def now() -> dt.datetime:
    return dt.datetime.now(tz())


def today() -> dt.date:
    return now().date()


def parse_hhmm(value: str) -> dt.time:
    try:
        hour, minute = value.strip().split(":")
        return dt.time(int(hour), int(minute))
    except (ValueError, AttributeError) as exc:
        raise ApiError(422, "bad_time", "Time must be HH:MM in 24-hour format") from exc


def combine(date: dt.date, value: str | dt.time) -> dt.datetime:
    """Combine a local date with an HH:MM string or time into a tz-aware datetime."""
    t = value if isinstance(value, dt.time) else parse_hhmm(value)
    return dt.datetime.combine(date, t).replace(tzinfo=tz())


def parse_date(value: str | None, default: dt.date | None = None) -> dt.date | None:
    if not value:
        return default
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ApiError(422, "bad_date", "Date must be YYYY-MM-DD") from exc


def day_bounds(date: dt.date) -> tuple[dt.datetime, dt.datetime]:
    start = dt.datetime.combine(date, dt.time.min).replace(tzinfo=tz())
    return start, start + dt.timedelta(days=1)


def fmt_time(value: dt.datetime | dt.time) -> str:
    if isinstance(value, dt.time):
        return value.strftime("%H:%M")
    return value.astimezone(tz()).strftime("%H:%M")


def slot_defaults_and_open(moment: dt.datetime | None = None) -> tuple[list[str], bool]:
    """Return (default_slot_codes, accepting_entries) for the given moment.

    Rules (in configured TIMEZONE, default Asia/Kolkata):
    - Before MORNING_CUTOFF (12:35)          -> ["slot_1", "slot_2"], True
    - MORNING_CUTOFF..AFTERNOON_START-1s     -> [], True  (lunch break)
    - AFTERNOON_START (13:30)..CLOSES_AT-1s  -> ["slot_3"], True
    - At/after ENTRY_CLOSES_AT (16:00)       -> [], False (closed)
    """
    current = (moment or now()).astimezone(tz()).time()
    morning = parse_hhmm(settings.morning_cutoff)
    afternoon = parse_hhmm(settings.afternoon_start)
    closes = parse_hhmm(settings.entry_closes_at)

    if current >= closes:
        return [], False
    if current < morning:
        return ["slot_1", "slot_2"], True
    if current < afternoon:
        return [], True
    return ["slot_3"], True


def is_accepting_entries(moment: dt.datetime | None = None) -> bool:
    _, accepting = slot_defaults_and_open(moment)
    return accepting
