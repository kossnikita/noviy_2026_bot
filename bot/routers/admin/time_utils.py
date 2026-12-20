from __future__ import annotations

from datetime import UTC, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def fmt_delta(seconds: int) -> str:
    seconds = max(0, int(seconds))
    minutes = seconds // 60
    hours = minutes // 60
    days = hours // 24
    minutes %= 60
    hours %= 24
    parts: list[str] = []
    if days:
        parts.append(f"{days}д")
    if hours:
        parts.append(f"{hours}ч")
    parts.append(f"{minutes}м")
    return " ".join(parts)


def get_timezone(tz_name: str | None) -> tzinfo:
    name = (tz_name or "UTC").strip() or "UTC"
    if name.upper() in {"UTC", "ETC/UTC", "Z"}:
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return UTC


def parse_close_time(
    arg: str,
    *,
    now_utc: datetime,
    tz_name: str = "UTC",
) -> datetime | None:
    raw = (arg or "").strip()
    if not raw:
        return None
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=UTC)
    tz = get_timezone(tz_name)

    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.astimezone(UTC)
    except ValueError:
        pass

    try:
        dt = datetime.strptime(raw, "%Y-%m-%d %H:%M")
        return dt.replace(tzinfo=tz).astimezone(UTC)
    except ValueError:
        pass

    try:
        time_value = datetime.strptime(raw, "%H:%M").time()
        local_now = now_utc.astimezone(tz)
        candidate = datetime(
            local_now.year,
            local_now.month,
            local_now.day,
            time_value.hour,
            time_value.minute,
            tzinfo=tz,
        )
        if candidate.astimezone(UTC) <= now_utc:
            candidate = candidate + timedelta(days=1)
        return candidate.astimezone(UTC)
    except ValueError:
        return None


_fmt_delta = fmt_delta
_parse_close_time = parse_close_time
