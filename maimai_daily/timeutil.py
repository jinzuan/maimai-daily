"""v0.27 时间区帮助：把 config.timezone 显式传给课程/收入域，避免依赖宿主 localtime。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_DEFAULT_TZ: Any = None


def set_default_tz(tz: Any) -> None:
    global _DEFAULT_TZ
    _DEFAULT_TZ = tz


_FIXED = {
    "Asia/Shanghai": timezone(timedelta(hours=8), "Asia/Shanghai"),
    "UTC": timezone.utc,
    "Etc/UTC": timezone.utc,
}


@lru_cache(maxsize=32)
def resolve_tz(name: str | None) -> tzinfo | None:
    """Prefer IANA rules. Support modern Shanghai and UTC on bare Windows Python."""
    if not name:
        return None
    try:
        return ZoneInfo(str(name))
    except (ZoneInfoNotFoundError, ValueError):
        return _FIXED.get(name)


def plugin_timezone(name: str) -> tzinfo:
    zone = resolve_tz(name) or resolve_tz("Asia/Shanghai") or _FIXED["Asia/Shanghai"]
    set_default_tz(zone)
    return zone


def owner_tz(owner: Any) -> tzinfo | None:
    getter = getattr(owner, "_timezone", None)
    if not callable(getter):
        return None
    try:
        return getter()
    except (ValueError, KeyError, ZoneInfoNotFoundError):
        return None


def local_dt(now: float, tz: Any = None) -> datetime:
    chosen = _DEFAULT_TZ if tz is None else tz
    return datetime.fromtimestamp(float(now), chosen) if chosen is not None else datetime.fromtimestamp(now)
