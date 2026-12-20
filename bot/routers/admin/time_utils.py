from __future__ import annotations

from datetime import UTC, datetime, timedelta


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


def parse_close_time(arg: str, *, now_utc: datetime) -> datetime | None:
    raw = (arg or "").strip()
    if not raw:
        return None

    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except ValueError:
        pass

    try:
        return datetime.strptime(raw, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    except ValueError:
        pass

    try:
        time_value = datetime.strptime(raw, "%H:%M").time()
        candidate = datetime(
            now_utc.year,
            now_utc.month,
            now_utc.day,
            time_value.hour,
            time_value.minute,
            tzinfo=UTC,
        )
        if candidate <= now_utc:
            candidate = candidate + timedelta(days=1)
        return candidate
    except ValueError:
        return None


_fmt_delta = fmt_delta
_parse_close_time = parse_close_time
