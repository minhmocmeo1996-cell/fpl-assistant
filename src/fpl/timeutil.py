"""Múi giờ Việt Nam, giờ yên lặng, định dạng thời gian."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def to_local(dt: datetime, tz: str = "Asia/Ho_Chi_Minh") -> datetime:
    return dt.astimezone(ZoneInfo(tz))


def fmt_local(dt: datetime, tz: str = "Asia/Ho_Chi_Minh") -> str:
    d = to_local(dt, tz)
    return f"{WEEKDAYS[d.weekday()]} {d:%d/%m %H:%M}"


def is_quiet(now: datetime, quiet: list[int] | tuple[int, int], tz: str = "Asia/Ho_Chi_Minh") -> bool:
    start, end = quiet
    h = to_local(now, tz).hour
    return h >= start or h < end if start > end else start <= h < end


def hours_until(target: datetime, now: datetime) -> float:
    return (target - now).total_seconds() / 3600
