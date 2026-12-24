"""观测站运行状态：只读 MaiBot 日志尾，检查 QQ 心跳、API 余额错误、近期 warn/error。"""
from __future__ import annotations

from datetime import datetime, timezone
import glob
import json
import os
from pathlib import Path
import re
import time
from typing import Any

_HEARTBEAT_RE = re.compile(r"NapCat 心跳事件:.*?online=(True|False).*?good=(True|False)")
_BALANCE_RE = re.compile(r"账号余额不足|余额不足|insufficient balance|402 Payment Required", re.I)
_LOG_GLOB = "app_*.jsonl"
_TAIL_BYTES = 600_000
_WINDOW_SECONDS = 30 * 60
_STALE_SECONDS = 90


def _epoch(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _tail_rows(path: Path) -> list[dict[str, Any]]:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > _TAIL_BYTES:
                fh.seek(size - _TAIL_BYTES)
                fh.readline()
            raw = fh.read().decode("utf-8", "ignore")
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
        try:
            row = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def resolve_log_dir(data_dir: str | Path) -> Path:
    env = os.environ.get("MAIBOT_LOG_DIR")
    if env:
        return Path(env)
    try:
        return Path(data_dir).resolve().parents[1] / "logs"
    except (IndexError, OSError):
        return Path("logs")


def runtime_health_report(data_dir: str | Path, now: float | None = None,
                          *, stale_seconds: int = _STALE_SECONDS,
                          window_seconds: int = _WINDOW_SECONDS) -> dict[str, Any]:
    now = float(now if now is not None else time.time())
    log_dir = resolve_log_dir(data_dir)
    files = sorted(glob.glob(str(log_dir / _LOG_GLOB)), key=os.path.getmtime, reverse=True)[:2]
    rows: list[dict[str, Any]] = []
    for name in files:
        rows.extend(_tail_rows(Path(name)))
    if not rows:
        return {"checked_at": now, "state": "unknown", "alerts": [],
                "qq": {"state": "unknown"}, "balance": {"error": False, "count": 0},
                "warnings": 0, "errors": 0, "window_minutes": window_seconds // 60,
                "notices": ["未找到可读的 MaiBot 日志（app_*.jsonl）；运行状态未知。"]}

    heartbeat_at = None
    heartbeat_online = None
    heartbeat_good = None
    balance_last = 0.0
    balance_count = 0
    warnings = 0
    errors = 0
    for row in rows:
        text = str(row.get("event") or "")
        ts = _epoch(row.get("timestamp")) or 0.0
        hb = _HEARTBEAT_RE.search(text)
        if hb and (heartbeat_at is None or ts >= heartbeat_at):
            heartbeat_at = ts
            heartbeat_online = hb.group(1) == "True"
            heartbeat_good = hb.group(2) == "True"
        if now - _WINDOW_SECONDS <= ts <= now + 60:
            level = str(row.get("level") or "").lower()
            if level in ("warning", "warn"):
                warnings += 1
            elif level in ("error", "critical"):
                errors += 1
            if _BALANCE_RE.search(text):
                balance_last = max(balance_last, ts)
                balance_count += 1

    alerts: list[dict[str, Any]] = []
    qq_state = "unknown"
    qq_age = None
    if heartbeat_at is not None:
        qq_age = round(max(0.0, now - heartbeat_at), 1)
        if heartbeat_online is False or heartbeat_good is False:
            qq_state = "offline"
            alerts.append({"severity": "critical", "code": "qq_offline",
                           "title": "QQ 可能掉线",
                           "detail": "NapCat 心跳显示 online=False 或 good=False，请检查登录状态。"})
        elif qq_age > stale_seconds:
            qq_state = "stale"
            alerts.append({"severity": "warning", "code": "qq_heartbeat_stale",
                           "title": "QQ 心跳超时",
                           "detail": f"最近一次 NapCat 心跳在 {qq_age:.0f} 秒前，QQ 可能掉线。"})
        else:
            qq_state = "online"
    if balance_count:
        alerts.append({"severity": "critical", "code": "api_balance",
                       "title": "模型 API 余额不足",
                       "detail": f"近 {window_seconds // 60} 分钟有 {balance_count} 条余额/402 报错，请检查账号余额。"})

    state = "alert" if alerts else ("ok" if qq_state == "online" else "unknown")
    return {
        "checked_at": now, "state": state, "alerts": alerts,
        "qq": {"state": qq_state, "age_seconds": qq_age, "last_seen_at": heartbeat_at,
               "online": heartbeat_online, "good": heartbeat_good},
        "balance": {"error": bool(balance_count), "last_at": balance_last or None,
                    "count": balance_count},
        "warnings": warnings, "errors": errors, "window_minutes": window_seconds // 60,
    }
