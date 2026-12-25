"""Timezone helpers strictly pinned to UTC and SGT (UTC+8)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict

UTC = timezone.utc
SGT = timezone(timedelta(hours=8))


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


def fmt_dual_ts(dt: datetime) -> str:
    """Format strictly in UTC and SGT (UTC+8)."""
    dt_utc = dt.astimezone(UTC)
    dt_sgt = dt.astimezone(SGT)
    return f"{dt_utc.strftime('%Y-%m-%d %H:%M UTC')} | {dt_sgt.strftime('%Y-%m-%d %H:%M SGT')}"


def fmt_dual_date_ts(dt: datetime) -> Dict[str, str]:
    """Return structured UTC and SGT timestamp fields."""
    dt_utc = dt.astimezone(UTC)
    dt_sgt = dt.astimezone(SGT)
    return {
        "utc": dt_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "sgt": dt_sgt.strftime("%Y-%m-%d %H:%M SGT"),
        "dual": fmt_dual_ts(dt_utc),
        "iso_utc": dt_utc.isoformat().replace("+00:00", "Z"),
    }


def next_scheduled_run(dt_utc: datetime, hour: int = 0, minute: int = 10) -> datetime:
    """Return the next daily HH:MM UTC scheduled run strictly after dt_utc."""
    cur = dt_utc.astimezone(UTC)
    candidate = cur.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= cur:
        candidate = candidate + timedelta(days=1)
    return candidate
