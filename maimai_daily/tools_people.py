"""NPC/人物工具 helper：person_define/list/delete/interact。"""
from __future__ import annotations

import json
from typing import Any

from maimai_daily.world import WorldStore
from maimai_daily.world_people import apply_social_effect, person_address


class PeopleToolsMixin:
    def _world_people(self, store: WorldStore, svc: Any, a: str, payload: str,
                      now: float) -> dict[str, Any]:
        data = json.loads(payload or "{}")
        if a == "person_define":
            info = store.person_define(data, now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已登记人物：{person_address(info)}（{info['name']}，{info['layer']}）。",
                    "person": info}
        if a == "person_list":
            rows = store.person_list(str(data.get("layer") or "") or None)
            names = "、".join(f"{person_address(x)}({x['layer']})" for x in rows) or "还没有人物"
            return {"success": True, "description": "ok", "content": names, "people": rows}
        if a == "person_delete":
            ok = store.person_delete(str(data.get("id") or ""))
            store.save()
            return {"success": ok, "description": "ok" if ok else "not_found",
                    "content": "已删除人物。" if ok else "没有这个人物。"}
        if a == "person_interact":
            delta = float(data.get("delta", 0.02))
            info = store.person_interact(str(data.get("id") or ""), now, delta,
                                         str(data.get("note") or ""))
            store.save()
            result = {"success": True, "description": "ok",
                      "content": f"和{info['name']}互动了，亲近度 {info['closeness']}。",
                      "person": info}
            if getattr(self.config.world, "social_enabled", False):
                change = apply_social_effect(svc.engine.state, delta, store.get_rules(), now)
                svc.save()
                result.update({"simulated": True, "social_effect": change})
                result["content"] += "（模拟社交影响已应用）"
            return result
        if a == "person_encounter":
            delta = float(data.get("delta", 0.02))
            info = store.person_encounter(str(data.get("id") or ""), now,
                                          str(data.get("activity") or ""),
                                          str(data.get("note") or ""), delta)
            store.save()
            result = {"success": True, "description": "ok",
                      "content": f"和{person_address(info)}一起做过的事记下了：{info['encounters'][-1]['activity']}。",
                      "person": info}
            if getattr(self.config.world, "social_enabled", False):
                change = apply_social_effect(svc.engine.state, delta, store.get_rules(), now)
                svc.save()
                result.update({"simulated": True, "social_effect": change})
            return result
        raise ValueError("unknown_person_action")
