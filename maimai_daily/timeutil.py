"""v0.27 时间区帮助：把 config.timezone 显式传给课程/收入域，避免依赖宿主 localtime。"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_DEFAULT_TZ: Any = None


def set_default_tz(tz: Any) -> None:
    global _DEFAULT_TZ
    _DEFAULT_TZ = tz


def resolve_tz(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(str(name))
    except (ZoneInfoNotFoundError, ValueError):
        return None


def owner_tz(owner: Any) -> ZoneInfo | None:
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
