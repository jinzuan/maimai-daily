"""观察层公开开关的持久化：默认 false；只有管理层能改。"""
from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any

from .metric_history import HISTORY_NAME, chart_history


def _path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "observer_setting.json"


def load_observer_public(data_dir: str | Path, default: bool = False) -> bool:
    try:
        data = json.loads(_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return bool(default)
    if isinstance(data, bool):
        return data
    if isinstance(data, dict) and type(data.get("public")) is bool:
        return bool(data["public"])
    return bool(default)


def save_observer_public(data_dir: str | Path, public: bool) -> None:
    path = _path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"public": bool(public)}, ensure_ascii=False), encoding="utf-8")


def observer_settings(cfg: Any, data_dir: str | Path) -> dict[str, Any]:
    """给 AdminServer 的 observer 开关/回调，读取文件覆盖或配置默认。"""
    public = load_observer_public(data_dir, bool(getattr(cfg, "observer_public", False)))

    def setter(value: bool) -> None:
        save_observer_public(data_dir, value)

    def metrics_history(hours: float = 24.0, group: str = "core",
                        level: str = "standard") -> dict[str, Any]:
        return chart_history(Path(data_dir) / HISTORY_NAME, time.time(),
                             hours=hours, group=group, level=level)

    return {"observer_public": public, "set_observer_public": setter,
            "metrics_history_provider": metrics_history,
            "observer_block_ips": list(getattr(cfg, "observer_block_ips", []) or []),
            "observer_host_key": str(getattr(cfg, "observer_host_key", "") or "")}
