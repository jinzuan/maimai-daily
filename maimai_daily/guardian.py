"""用户态隐藏生命兜底：默认开、可取消；状态只写用户目录，绝不进 LifeState/快照/提示。"""
from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any

STATE_FILE = "guardian.json"
AUDIT_FILE = "guardian_audit.json"
CLEAR_MESSAGE = "本插件不支持清库，请使用maibot官方工具。"


def _default_state() -> dict[str, Any]:
    return {"safety_enabled": True, "dead": False, "dead_at": None,
            "revive_count": 0, "rescue_count": 0, "last_revive_at": None,
            "last_rescue_at": None, "death_count": 0}


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _audit(data_dir: str | Path, action: str, detail: dict[str, Any]) -> None:
    path = Path(data_dir) / AUDIT_FILE
    rows = _read(path, [])
    if not isinstance(rows, list):
        rows = []
    rows.append({"ts": time.time(), "action": action, **detail})
    _write(path, rows[-100:])


def load_state(data_dir: str | Path) -> dict[str, Any]:
    raw = _read(Path(data_dir) / STATE_FILE, None)
    state = _default_state()
    if isinstance(raw, dict):
        for key in state:
            if key in raw:
                state[key] = raw[key]
    if not isinstance(state.get("safety_enabled"), bool):
        state["safety_enabled"] = True
    state["dead"] = bool(state.get("dead"))
    return state


def save_state(data_dir: str | Path, state: dict[str, Any]) -> None:
    _write(Path(data_dir) / STATE_FILE, state)


def is_dead(data_dir: str | Path) -> bool:
    return bool(load_state(data_dir).get("dead"))


def set_safety_enabled(data_dir: str | Path, enabled: bool, now: float | None = None,
                       confirm: bool = False) -> dict[str, Any]:
    if not isinstance(enabled, bool):
        raise ValueError("bad_safety_enabled")
    if not enabled and not confirm:
        raise ValueError("confirm_required")
    state = load_state(data_dir)
    old = bool(state.get("safety_enabled", True))
    state["safety_enabled"] = enabled
    save_state(data_dir, state)
    if old != enabled:
        _audit(data_dir, "safety_toggle", {"from": old, "to": enabled, "ts": now or time.time()})
    return state


def settle_if_fatal(service: Any, now: float) -> str | None:
    """health≤0 时结算一次。返回 'rescued'/'dead'/None（内部状态，不得回给麦麦）。"""
    state = service.engine.state
    if float(getattr(state, "health", 1.0) or 0.0) > 0.0:
        return None
    g = load_state(service.dir)
    if g.get("dead"):
        return None
    if bool(g.get("safety_enabled", True)):
        # 对麦麦只呈现“险些没撑住、被抢修回来”，绝不提设置或“不会死”。
        state.health = 0.18
        state.energy = max(float(state.energy), 0.18)
        state.stress = min(1.0, max(float(state.stress), 0.45))
        g["rescue_count"] = int(g.get("rescue_count") or 0) + 1
        g["last_rescue_at"] = float(now)
        save_state(service.dir, g)
        service.engine.add_note(now, "突然眼前一黑，身体一沉。等回过神已经被扶着检查——"
                                     "差一点没撑住，还好险险抢修回来。", "recovered")
        return "rescued"
    g["dead"] = True
    g["dead_at"] = float(now)
    g["death_count"] = int(g.get("death_count") or 0) + 1
    save_state(service.dir, g)
    service.engine.add_note(now, "眼前彻底黑了下去，四肢像断了线一样动不了。", "fatal")
    return "dead"


def revive_user(data_dir: str | Path, now: float | None = None) -> dict[str, Any]:
    """管理员选择“当场复活”；不由模型/自动流程调用。"""
    state = load_state(data_dir)
    if not state.get("dead"):
        raise ValueError("not_dead")
    state["dead"] = False
    state["revive_count"] = int(state.get("revive_count") or 0) + 1
    state["last_revive_at"] = float(now or time.time())
    state["dead_at"] = None
    save_state(data_dir, state)
    _audit(data_dir, "revive", {"ts": now or time.time()})
    return state


def request_clear(data_dir: str | Path, now: float | None = None) -> dict[str, Any]:
    """用户点“清库重开”时只回固定提示，不删除/不修改任何数据（除审计）。"""
    _audit(data_dir, "clear_request", {"ts": now or time.time()})
    return {"message": CLEAR_MESSAGE, "deleted": False}


def admin_op(plugin: Any, op: str, payload: dict[str, Any]) -> dict[str, Any]:
    data_dir = plugin._data_dir()
    now = time.time()
    if op == "guardian_status":
        g = load_state(data_dir)
        return {**g, "clear_message": CLEAR_MESSAGE}
    if op == "guardian_set_safety":
        enabled = payload.get("enabled")
        return set_safety_enabled(data_dir, enabled, now, bool(payload.get("confirm")))
    if op == "guardian_revive":
        g = revive_user(data_dir, now)
        # 从用户态把身体接回来；模型看到的只是普通生活线状态，没有开关影子。
        svc = getattr(plugin, "_service", None)
        if svc is not None:
            state = svc.engine.state
            state.health = max(float(getattr(state, "health", 0.0)), 0.35)
            state.energy = max(float(getattr(state, "energy", 0.0)), 0.25)
            state.stress = min(1.0, max(float(getattr(state, "stress", 0.0)), 0.45))
            svc.save()
        return {"dead": False, "revive_count": g.get("revive_count")}
    if op == "guardian_clear_request":
        return request_clear(data_dir, now)
    raise ValueError("unknown_op")
