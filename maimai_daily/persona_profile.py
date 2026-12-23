"""v0.60 PersonaProfile Pack v0 minimal: versioned data, preview, apply, audit, undo."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PROFILE_VERSION = 1
PROFILE_STATE_FILE = "persona_profile_state.json"

# flat ConfigCenter paths: default < Profile < explicit deployment override
ALLOWED_SETTINGS: dict[str, tuple[str, Any, Any]] = {
    "plugin.display_name": ("text", 1, 40),
    "plugin.timezone": ("tz", 1, 64),
    "world.weather_place": ("text", 1, 40),
    "world.weather_latitude": ("number", -90.0, 90.0),
    "world.weather_longitude": ("number", -180.0, 180.0),
    "world.social_enabled": ("bool", None, None),
    "world.npc_mode": ("npc_mode", None, None),
    "world.npc_daily_auto_simulations": ("int", 0, 24),
    "autonomy.quiet_start_hour": ("int", 0, 23),
    "autonomy.quiet_end_hour": ("int", 0, 23),
    "health.profile_age": ("int", 0, 120),
    "health.profile_sex": ("sex", None, None),
}


def _clean_setting(path: str, value: Any) -> Any:
    kind, low, high = ALLOWED_SETTINGS[path]
    if kind == "bool":
        if type(value) is not bool:
            raise ValueError("bad_profile_bool:" + path)
        return value
    if kind in ("int", "number"):
        if kind == "int":
            if type(value) is not int:
                raise ValueError("bad_profile_int:" + path)
        elif type(value) not in (int, float):
            raise ValueError("bad_profile_number:" + path)
        if not low <= float(value) <= high:
            raise ValueError("bad_profile_range:" + path)
        return value
    if not isinstance(value, str):
        raise ValueError("bad_profile_text:" + path)
    value = value.strip()
    if kind == "text":
        if not low <= len(value) <= high:
            raise ValueError("bad_profile_text:" + path)
    elif kind == "tz":
        if not 1 <= len(value) <= 64 or not re.fullmatch(r"[A-Za-z0-9_+\-/.]{1,64}", value):
            raise ValueError("bad_profile_timezone")
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("bad_profile_timezone") from exc
    elif kind == "npc_mode":
        if value not in ("off", "encounter", "advanced"):
            raise ValueError("bad_profile_npc_mode")
    elif kind == "sex":
        if value not in ("female", "male", "other", "unspecified", ""):
            raise ValueError("bad_profile_sex")
    return value


def validate_profile(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("bad_profile")
    unknown = set(raw) - {"profile_version", "name", "description", "settings"}
    if unknown:
        raise ValueError("unknown_profile_keys")
    if type(raw.get("profile_version")) is not int or raw["profile_version"] != PROFILE_VERSION:
        raise ValueError("bad_profile_version")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
        raise ValueError("bad_profile_name")
    settings = raw.get("settings")
    if not isinstance(settings, dict) or not settings:
        raise ValueError("empty_profile_settings")
    clean: dict[str, Any] = {}
    for path, value in settings.items():
        if path not in ALLOWED_SETTINGS:
            raise ValueError("unknown_profile_setting:" + str(path))
        clean[path] = _clean_setting(path, value)
    return {"profile_version": PROFILE_VERSION, "name": name.strip(),
            "description": str(raw.get("description") or "").strip()[:200],
            "settings": clean}


def load_profile_file(path: str | Path) -> dict[str, Any]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("bad_profile_json") from exc
    return validate_profile(raw)


def _state_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / PROFILE_STATE_FILE


def read_profile_state(data_dir: str | Path) -> dict[str, Any]:
    try:
        raw = json.loads(_state_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"active": None, "last_seq": None}
    if not isinstance(raw, dict):
        return {"active": None, "last_seq": None}
    return raw


def _write_state(data_dir: str | Path, state: dict[str, Any]) -> None:
    path = _state_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def preview_profile(center: Any, raw: Any, allow_override: bool = False) -> dict[str, Any]:
    profile = validate_profile(raw)
    conflicts = sorted(p for p in profile["settings"]
                       if p in center.overrides and not allow_override)
    changes = {p: v for p, v in profile["settings"].items() if p not in conflicts}
    rows = center.preview(changes)["changes"] if changes else []
    return {"valid": True, "name": profile["name"],
            "profile_version": PROFILE_VERSION, "changes": rows,
            "skipped_conflicts": conflicts, "profile": profile}


def apply_profile(center: Any, raw: Any, data_dir: str | Path | None = None,
                  now: float = 0.0, allow_override: bool = False) -> dict[str, Any]:
    if data_dir is not None:
        state = read_profile_state(data_dir)
        if state.get("active") is not None or state.get("last_seq") is not None:
            raise ValueError("profile_active_undo_first")
    view = preview_profile(center, raw, allow_override=allow_override)
    if not view["changes"]:
        raise ValueError("no_profile_changes")
    changes = {row["path"]: row["after"] for row in view["changes"]}
    added_overrides = [p for p in changes if p not in center.overrides]
    result = center.apply(changes, reason=f"persona_profile:{view['name']}:v1")
    if data_dir is not None:
        _write_state(data_dir, {"active": {"name": view["name"],
                                           "profile_version": PROFILE_VERSION,
                                           "settings": {r["path"]: r["after"] for r in view["changes"]},
                                           "applied_at": now},
                                "last_seq": result["seq"]})
        state = read_profile_state(data_dir)
        state["added_override_paths"] = added_overrides
        state["applied_paths"] = sorted(changes)
        _write_state(data_dir, state)
    result.update({"name": view["name"], "skipped_conflicts": view["skipped_conflicts"],
                   "changes": view["changes"]})
    return result


def undo_profile(center: Any, data_dir: str | Path, seq: int | None = None) -> dict[str, Any]:
    state = read_profile_state(data_dir)
    target = state.get("last_seq")
    if state.get("active") is None or target is None:
        raise ValueError("nothing_to_undo")
    if seq is not None and int(seq) != int(target):
        raise ValueError("bad_undo_seq")
    if not center.audit:
        raise ValueError("nothing_to_undo")
    latest = center.audit[-1]
    if (int(latest.get("seq", 0)) != int(target) or latest.get("kind") != "apply"
            or not str(latest.get("reason") or "").startswith("persona_profile:")):
        raise ValueError("profile_undo_stale")
    result = center.undo(int(target))
    for path in state.get("added_override_paths") or []:
        center.overrides.pop(path, None)
    if state.get("added_override_paths"):
        center._write(center.overrides_path, center.overrides)
    state.update({"active": None, "last_seq": None, "last_undo_seq": result.get("seq")})
    _write_state(data_dir, state)
    return result


def profile_status(center: Any, data_dir: str | Path) -> dict[str, Any]:
    state = read_profile_state(data_dir)
    last = center.audit[-1] if center.audit else None
    active_valid = bool(state.get("active") and state.get("last_seq") is not None
                        and last and int(last.get("seq", 0)) == int(state["last_seq"])
                        and last.get("kind") == "apply"
                        and str(last.get("reason") or "").startswith("persona_profile:"))
    return {"active": state.get("active"), "last_seq": state.get("last_seq"),
            "active_valid": active_valid,
            "stale": bool(state.get("active") and not active_valid),
            "allowed_settings": sorted(ALLOWED_SETTINGS),
            "note": "PersonaProfile 只定义可覆盖的起始配置/参数，不改已发生历史；"
                    "显式部署 override 优先于 Profile。"}
