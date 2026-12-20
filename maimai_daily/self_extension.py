"""自助扩展的最小安全边界：只存提案/审计，不执行模型代码，不改生产（默认关）。"""
from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any

MAX_REQUESTS = 30
MAX_AUDIT = 200
ALLOWED_ACTIONS = {"propose", "withdraw", "list", "status"}


def _clamp_text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


class SelfServiceBoundary:
    """管理员开关 + 资源上限声明 + 提案/审计；不提供任何代码执行或提权路径。"""

    def __init__(self, data_dir: str | Path, config: Any, now_fn=time.time):
        self.path = Path(data_dir) / "self_service.json"
        self.config = config
        self.now_fn = now_fn

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("requests", [])
                data.setdefault("audit", [])
                return data
        except (OSError, ValueError):
            pass
        return {"requests": [], "audit": []}

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def _enabled(self) -> bool:
        return bool(getattr(getattr(self.config, "self_service", None), "enabled", False))

    def status(self) -> dict[str, Any]:
        cfg = getattr(self.config, "self_service", None)
        data = self._load()
        return {"enabled": self._enabled(), "runner_available": False,
                "max_disk_mb": int(getattr(cfg, "max_disk_mb", 128)),
                "max_runtime_seconds": int(getattr(cfg, "max_runtime_seconds", 300)),
                "allow_network": bool(getattr(cfg, "allow_network", False)),
                "request_count": len(data.get("requests", [])),
                "pending_count": sum(1 for x in data.get("requests", [])
                                     if x.get("status") == "pending_admin_review")}

    def list(self) -> list[dict[str, Any]]:
        return self._load().get("requests", [])

    def propose(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._enabled():
            raise PermissionError("self_service_disabled")
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        title = _clamp_text(payload.get("title"), 80)
        summary = _clamp_text(payload.get("summary"), 500)
        if not title:
            raise ValueError("empty_title")
        caps = payload.get("requested_caps") or []
        if not isinstance(caps, list) or len(caps) > 10:
            raise ValueError("bad_requested_caps")
        now = float(self.now_fn())
        data = self._load()
        if len(data["requests"]) >= MAX_REQUESTS:
            raise ValueError("too_many_requests")
        req = {"id": "ext_%d" % (len(data["requests"]) + 1), "title": title,
               "summary": summary, "requested_caps": [_clamp_text(x, 30) for x in caps],
               "status": "pending_admin_review", "created_at": now,
               "note": _clamp_text(payload.get("note"), 200)}
        data["requests"].append(req)
        data["audit"].append({"ts": now, "action": "propose", "id": req["id"], "ok": True})
        data["audit"] = data["audit"][-MAX_AUDIT:]
        self._save(data)
        return req

    def withdraw(self, request_id: str) -> bool:
        if not self._enabled():
            raise PermissionError("self_service_disabled")
        data = self._load()
        now = float(self.now_fn())
        for req in data["requests"]:
            if req.get("id") == request_id and req.get("status") == "pending_admin_review":
                req["status"] = "withdrawn"
                data["audit"].append({"ts": now, "action": "withdraw",
                                      "id": request_id, "ok": True})
                data["audit"] = data["audit"][-MAX_AUDIT:]
                self._save(data)
                return True
        return False
