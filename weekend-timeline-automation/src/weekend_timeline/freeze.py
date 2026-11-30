from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def parse_servicenow_datetime(
    value: str,
    timezone_name: str = "America/New_York",
    *,
    naive_timezone: str | None = None,
) -> datetime:
    text = (value or "").strip()
    if not text:
        raise ValueError("Release planned start is missing.")

    # API database values are UTC; user-entered/local display values retain the
    # business timezone. The caller specifies UTC only at the API boundary.
    normalized = text.replace("Z", "+00:00")
    explicit_zone = None
    for suffix in (" EDT", " EST", " UTC", " GMT"):
        if normalized.upper().endswith(suffix):
            explicit_zone = {
                " EDT": timezone(timedelta(hours=-4)),
                " EST": timezone(timedelta(hours=-5)),
                " UTC": timezone.utc,
                " GMT": timezone.utc,
            }[suffix]
            normalized = normalized[: -len(suffix)].strip()
            break

    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        formats = [
            "%Y-%m-%d %H:%M:%S.%f",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d %I:%M:%S %p",
            "%Y-%m-%d %I:%M %p",
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
            "%m/%d/%Y %I:%M:%S %p",
            "%m/%d/%Y %I:%M %p",
            "%m/%d/%Y",
            "%Y-%m-%d",
        ]
        for fmt in formats:
            try:
                parsed = datetime.strptime(normalized, fmt)
                break
            except ValueError:
                continue

    if parsed is None:
        raise ValueError(f"Unsupported ServiceNow date/time: {value}")

    zone = ZoneInfo(timezone_name)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=explicit_zone or ZoneInfo(naive_timezone or timezone_name))
    return parsed.astimezone(zone)


def compute_freeze_deadline(
    release_start: str | datetime,
    *,
    timezone_name: str = "America/New_York",
    weekday: int = 2,
    hour: int = 14,
    minute: int = 0,
) -> datetime:
    start = (
        parse_servicenow_datetime(release_start, timezone_name)
        if isinstance(release_start, str)
        else release_start.astimezone(ZoneInfo(timezone_name))
    )
    days_back = (start.weekday() - weekday) % 7 or 7
    freeze_day = start - timedelta(days=days_back)
    return freeze_day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def weekend_date_from_release(release_start: str, timezone_name: str = "America/New_York") -> str:
    return parse_servicenow_datetime(release_start, timezone_name).date().isoformat()
