"""world 服务声明校验 + service_list/service_use（从 tools_world 抽出，控文件行数）。"""
from __future__ import annotations

import json
import math
from typing import Any

from maimai_daily.world_utils import finite_price

SERVICE_EFFECT_LIMITS = {"satiety": 0.2, "energy": 0.2, "mood": 0.2,
                         "social_battery": 0.2, "stress": 0.2, "health": 0.1}


def normalize_service_effects(raw: Any) -> dict[str, float]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("bad_service_effects")
    out: dict[str, float] = {}
    for key, value in raw.items():
        if key not in SERVICE_EFFECT_LIMITS:
            raise ValueError("unknown_service_effect")
        if type(value) not in (int, float) or not math.isfinite(float(value)):
            raise ValueError("bad_service_effect_value")
        if abs(float(value)) > SERVICE_EFFECT_LIMITS[key]:
            raise ValueError("service_effect_out_of_bounds")
        out[key] = float(value)
    return out


def world_service(store: Any, svc: Any, action: str, payload: str,
                  object_id: str, now: float) -> dict[str, Any]:
    data = json.loads(payload or "{}")
    services = store.scene_services()
    if action == "service_list":
        names = "、".join(f"{x['name']}({x['price']})" for x in services) or "没有服务"
        return {"success": True, "description": "ok", "content": names, "services": services}
    service_id = str(data.get("service_id") or object_id or "").strip()
    entry = next((x for x in services if x["id"] == service_id), None)
    if entry is None:
        raise KeyError(service_id)
    price = finite_price(entry.get("price", 0))
    money = float(svc.engine.state.money)
    if money < price:
        raise ValueError("insufficient_money")
    svc.engine.state.money = round(money - price, 2)
    store.add_ledger("service_paid", service_id, 1, price, now, entry.get("note", ""))
    store.save()
    applied: dict[str, float] = {}
    for key, delta in (entry.get("effects") or {}).items():
        if key not in SERVICE_EFFECT_LIMITS:
            continue
        old = float(getattr(svc.engine.state, key, 0.0))
        high = 1.2 if key == "satiety" else 1.0
        new = max(0.0, min(high, old + float(delta)))
        setattr(svc.engine.state, key, round(new, 4))
        applied[key] = round(new - old, 4)
    svc.save()
    note = "；体感已应用" if applied else ""
    return {"success": True, "description": "ok",
            "content": f"已使用服务：{entry['name']}，花 {price}{note}。",
            "service": entry, "applied_effects": applied}
