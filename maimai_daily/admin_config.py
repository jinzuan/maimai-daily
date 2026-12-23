"""配置中心：路径校验、预览、应用、持久化 override、撤销与审计（不执行代码）。"""
from __future__ import annotations

import copy
import json
import hashlib
import math
from pathlib import Path
import time
from typing import Any, Callable

SECRET_KEYS = {"api_key", "token", "ai_token"}


def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        try:
            return _plain(value.model_dump())
        except TypeError:
            pass
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if hasattr(value, "__dict__"):
        return {k: _plain(v) for k, v in vars(value).items() if not k.startswith("_")}
    return value


def _mask(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("***" if k in SECRET_KEYS else _mask(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return value


def _is_secret(path: str) -> bool:
    return path.rsplit(".", 1)[-1] in SECRET_KEYS


class ConfigCenter:
    def __init__(self, config: Any, data_dir: str | Path,
                 on_change: Callable[[list[dict[str, Any]]], None] | None = None,
                 now_fn: Callable[[], float] = time.time):
        self.config = config
        self.dir = Path(data_dir)
        self.overrides_path = self.dir / "admin_overrides.json"
        self.audit_path = self.dir / "admin_audit.json"
        self.on_change = on_change
        self.now_fn = now_fn
        self.overrides = self._read_json(self.overrides_path, {})
        self.audit = self._read_json(self.audit_path, [])
        if not isinstance(self.overrides, dict):
            self.overrides = {}
        if not isinstance(self.audit, list):
            self.audit = []
        self._scrub_audit()

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default

    def _write(self, path: Path, payload: Any) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def _scrub_audit(self) -> None:
        """旧版 audit 曾把 secret 改动 raw 落盘；加载时脱敏并回写。"""
        changed = False
        for entry in self.audit:
            if not isinstance(entry, dict) or not isinstance(entry.get("changes"), list):
                continue
            safe = self._public(entry["changes"])
            if safe != entry["changes"]:
                entry["changes"] = safe
                changed = True
        if changed:
            self._write(self.audit_path, self.audit)

    def snapshot(self) -> dict[str, Any]:
        return {"config": _mask(_plain(self.config)),
                "overrides": sorted(self.overrides.keys()),
                "audit_count": len(self.audit)}

    def _leaf(self, path: str) -> tuple[Any, str]:
        if not isinstance(path, str) or path.count(".") != 1:
            raise ValueError("bad_config_path")
        section, field = path.split(".", 1)
        if section == "admin":
            raise ValueError("admin_section_read_only")
        if path == "plugin.data_dir":
            raise ValueError("plugin_data_dir_read_only")
        container = getattr(self.config, section, None)
        if container is None or not hasattr(container, field):
            raise ValueError("unknown_config_path")
        return container, field

    @staticmethod
    def _coerce(old: Any, new: Any, path: str = "") -> Any:
        if isinstance(old, bool):
            if type(new) is not bool:
                raise ValueError("bad_config_type")
            return new
        if isinstance(old, int):
            if type(new) is not int or new < 0:
                raise ValueError("bad_config_type")
            return new
        if isinstance(old, float):
            if type(new) not in (int, float) or not math.isfinite(float(new)):
                raise ValueError("bad_config_type")
            if new < 0 and path not in ("world.weather_latitude", "world.weather_longitude"):
                raise ValueError("bad_config_type")
            return float(new)
        if isinstance(old, str):
            if not isinstance(new, str) or len(new) > 4000:
                raise ValueError("bad_config_type")
            return new
        if isinstance(old, list):
            if not isinstance(new, list) or not all(isinstance(x, str) for x in new):
                raise ValueError("bad_config_type")
            return list(new)
        return copy.deepcopy(new)

    def _validated(self, changes: dict[str, Any]) -> list[dict[str, Any]]:
        if not isinstance(changes, dict) or not changes:
            raise ValueError("empty_changes")
        rows = []
        for path, raw in changes.items():
            container, field = self._leaf(path)
            before = getattr(container, field)
            after = self._coerce(before, raw, path)
            rows.append({"path": path, "before": before, "after": after})
        return rows

    @staticmethod
    def _public(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"path": r["path"],
                 "before": "***" if _is_secret(r["path"]) else r["before"],
                 "after": "***" if _is_secret(r["path"]) else r["after"]} for r in rows]

    def preview(self, changes: dict[str, Any]) -> dict[str, Any]:
        rows = self._validated(changes)
        return {"changes": self._public(rows), "valid": True}

    def apply(self, changes: dict[str, Any], reason: str = "",
              request_id: str = "") -> dict[str, Any]:
        idem_key = ""
        change_hash = ""
        if str(request_id or "").strip():
            raw_id = str(request_id).strip()[:120]
            idem_key = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:40]
            change_hash = hashlib.sha256(
                json.dumps(changes, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()[:40]
            for old in reversed(self.audit):
                if old.get("idem_key") != idem_key:
                    continue
                if old.get("change_hash") != change_hash:
                    raise ValueError("idempotency_conflict")
                return {"seq": old.get("seq"), "changes": old.get("changes", []),
                        "replayed": True}
        rows = self._validated(changes)
        for row in rows:
            container, field = self._leaf(row["path"])
            setattr(container, field, row["after"])
            self.overrides[row["path"]] = row["after"]
        self._write(self.overrides_path, self.overrides)
        seq = max([int(x.get("seq", 0)) for x in self.audit] or [0]) + 1
        safe_rows = self._public(rows)
        entry = {"seq": seq, "ts": self.now_fn(), "kind": "apply",
                 "reason": str(reason)[:200], "changes": safe_rows}
        if idem_key:
            entry["idem_key"] = idem_key
            entry["change_hash"] = change_hash
        self.audit.append(entry)
        self.audit = self.audit[-200:]
        self._write(self.audit_path, self.audit)
        if self.on_change is not None:
            self.on_change(rows)
        return {"seq": seq, "changes": safe_rows}

    def audit_tail(self, limit: int = 50) -> list[dict[str, Any]]:
        out = []
        for entry in self.audit[-max(1, min(int(limit), 50)):]:
            out.append({"seq": entry.get("seq"), "ts": entry.get("ts"),
                        "kind": entry.get("kind"), "reason": entry.get("reason"),
                        "changes": self._public(entry.get("changes", []))})
        return out

    def undo(self, seq: int | None = None) -> dict[str, Any]:
        if not self.audit:
            raise ValueError("nothing_to_undo")
        entry = None
        if seq is None:
            entry = self.audit[-1]
        else:
            entry = next((x for x in reversed(self.audit) if int(x.get("seq", 0)) == int(seq)), None)
        if entry is None or entry.get("kind") != "apply":
            raise ValueError("bad_undo_seq")
        rows = entry.get("changes", [])
        if any(_is_secret(str(row.get("path", ""))) for row in rows):
            raise ValueError("secret_undo_unsupported")
        for row in rows:
            container, field = self._leaf(row["path"])
            setattr(container, field, row["before"])
            self.overrides[row["path"]] = row["before"]
        self._write(self.overrides_path, self.overrides)
        new_seq = max([int(x.get("seq", 0)) for x in self.audit] or [0]) + 1
        undo_entry = {"seq": new_seq, "ts": self.now_fn(), "kind": "undo",
                      "reason": f"undo {entry.get('seq')}", "changes": rows}
        self.audit.append(undo_entry)
        self.audit = self.audit[-200:]
        self._write(self.audit_path, self.audit)
        if self.on_change is not None:
            self.on_change(rows)
        return {"seq": new_seq, "undone": entry.get("seq"), "changes": self._public(rows)}

    def apply_overrides(self) -> None:
        for path, raw in self.overrides.items():
            try:
                container, field = self._leaf(path)
                old = getattr(container, field)
                setattr(container, field, self._coerce(old, raw, path))
            except ValueError:
                continue
