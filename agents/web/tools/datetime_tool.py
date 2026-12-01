"""Current date, time, and timezone tool for Nova's browsing agent."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.tools import tool

DEFAULT_TIMEZONE = "Asia/Kolkata"
_IST_FALLBACK = timezone(timedelta(hours=5, minutes=30), "IST")


def _resolve_timezone(tz_name: str | None) -> tzinfo:
    """Resolve a tzinfo from tz_name, NOVA_TIMEZONE, or DEFAULT_TIMEZONE."""
    candidate = (tz_name or os.getenv("NOVA_TIMEZONE") or DEFAULT_TIMEZONE).strip()
    if not candidate:
        candidate = DEFAULT_TIMEZONE

    try:
        return ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError, KeyError, OSError):
        try:
            return ZoneInfo(DEFAULT_TIMEZONE)
        except (ZoneInfoNotFoundError, ValueError, KeyError, OSError):
            return _IST_FALLBACK


def _format_utc_offset(dt: datetime) -> str:
    """Format a datetime's UTC offset as ±HH:MM."""
    offset = dt.utcoffset()
    if offset is None:
        return "+00:00"
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    hours, minutes = divmod(abs(total_minutes), 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


def get_current_datetime_str(tz_name: str | None = None) -> str:
    """Return formatted local date, time, timezone, and ISO 8601 timestamp."""
    tz = _resolve_timezone(tz_name)
    now = datetime.now(tz)
    offset_str = _format_utc_offset(now)
    abbr = (now.tzname() or "").strip() or offset_str
    return (
        f"{now.strftime('%A, %Y-%m-%d %H:%M')} {abbr} "
        f"(UTC{offset_str}) | ISO: {now.isoformat(timespec='seconds')}"
    )


@tool
def get_datetime() -> str:
    """Returns the current date, time, and timezone; use it when a request depends on today's date or time."""
    return get_current_datetime_str()
