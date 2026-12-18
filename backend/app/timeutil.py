from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

APP_TZ = ZoneInfo("Asia/Shanghai")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat(timespec="seconds").replace("+00:00", "Z")


def to_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def to_cn_datetime_text(value: str | None) -> str | None:
    parsed = parse_iso(value)
    if parsed is None:
        return None
    return parsed.astimezone(APP_TZ).strftime("%Y-%m-%d %H:%M:%S")


def now_cn_text() -> str:
    return utc_now().astimezone(APP_TZ).strftime("%Y-%m-%d %H:%M:%S")


def parse_filter_datetime(value: str | None, *, end_of_day: bool = False) -> str | None:
    """Parse a date or ISO datetime from the UI and return a UTC ISO string."""
    if not value:
        return None
    text = value.strip()
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            year, month, day = (int(part) for part in text.split("-"))
            base = datetime(year, month, day, tzinfo=APP_TZ)
        except ValueError:
            return None
        if end_of_day:
            base = base.replace(hour=23, minute=59, second=59, microsecond=999999)
        return to_iso(base)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=APP_TZ)
    return to_iso(parsed)