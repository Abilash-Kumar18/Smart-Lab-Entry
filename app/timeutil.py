"""Timezone and time-parsing helpers. All datetimes are stored as timestamptz."""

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


def combine(date: dt.date, value: str) -> dt.datetime:
    """Combine an Asia/Kolkata date with an HH:MM string into an aware datetime."""
    naive = dt.datetime.combine(date, parse_hhmm(value))
    return naive.replace(tzinfo=tz())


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


def fmt_time(value: dt.datetime) -> str:
    return value.astimezone(tz()).strftime("%H:%M")
