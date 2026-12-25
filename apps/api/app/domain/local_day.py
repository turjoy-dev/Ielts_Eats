"""The learner's calendar day.

Timestamps are stored in UTC. The API runs on the learner's own computer, so "today" and the day a
practice belongs to follow that computer's time zone.
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone, tzinfo


def _zone() -> tzinfo | None:
    return None  # None makes astimezone() use the system time zone, including daylight saving.


def _now() -> datetime:
    return datetime.now(timezone.utc)


def local_date(moment: datetime) -> date:
    """Calendar day of a stored timestamp. A value without a zone is UTC (SQLite drops the zone)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_zone()).date()


def local_today() -> date:
    return local_date(_now())


def utc_start_of(day: date) -> datetime:
    """The UTC moment (without a zone, as stored) at which a local day begins."""
    midnight = datetime.combine(day, time.min)
    zone = _zone()
    aware = midnight.astimezone() if zone is None else midnight.replace(tzinfo=zone)
    return aware.astimezone(timezone.utc).replace(tzinfo=None)
