"""通用健康指标工具 helper（从 tools_world.py 拆出；不是医疗诊断）。"""
from __future__ import annotations

import json
from typing import Any

from maimai_daily.world import WorldStore
from maimai_daily.tools_medical import MedicalToolsMixin


def cycle_gate_error(config: Any) -> dict[str, Any] | None:
    health = getattr(config, "health", None)
    if not bool(getattr(health, "cycle_enabled", False)):
        return {"success": False, "description": "cycle_disabled",
                "error": "周期记录未在配置 [health].cycle_enabled 开启。"}
    sex = str(getattr(health, "profile_sex", "")).strip().lower()
    if sex not in ("female", "f", "woman", "女"):
        return {"success": False, "description": "cycle_not_female",
                "error": "周期记录只对女性档案开启。"}
    age = int(getattr(health, "profile_age", 0) or 0)
    min_age = int(getattr(health, "cycle_min_age", 15) or 15)
    if age < min_age:
        return {"success": False, "description": "cycle_age_not_met",
                "error": f"周期记录需年龄达到 {min_age}。"}
    return None


class HealthToolsMixin(MedicalToolsMixin):
    def _world_health(self, store: WorldStore, a: str, payload: str,
                      now: float) -> dict[str, Any]:
        data = json.loads(payload or "{}")
        if a == "health_define":
            info = store.health_define(data)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已定义健康指标：{info['name']}（{info['unit']}）。",
                    "metric": info}
        if a == "health_observe":
            if data.get("value") is None:
                raise ValueError("missing_value")
            info = store.health_observe(str(data.get("metric_id") or ""), data.get("value"),
                                        data.get("at", now),
                                        str(data.get("source") or "self_report"),
                                        str(data.get("note") or ""))
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已记录 {info['metric']}：{info['value']}（{info['flag']}）。",
                    **info}
        if a == "health_effect_define":
            info = store.health_effect_define(data)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已定义健康影响：{info['id']}。", "effect": info}
        if a == "health_effect_list":
            return {"success": True, "description": "ok",
                    "content": "已返回健康影响规则。", "effects": store.health_effect_list()}
        if a == "health_effect_delete":
            ok = store.health_effect_delete(str(data.get("id") or ""))
            store.save()
            return {"success": ok, "description": "ok" if ok else "not_found",
                    "content": "已删除健康影响规则。" if ok else "没有这条规则。"}
        if a == "health_apply":
            context = data.get("context") or {}
            if not isinstance(context, dict):
                raise ValueError("bad_context")
            applied = store.health_apply(context, float(data.get("hours", 1.0)), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"应用了 {len(applied)} 条健康影响。", "applied": applied}
        if a in ("health_cycle_log", "health_cycle_summary", "health_cycle_delete"):
            gate = cycle_gate_error(self.config)
            if gate:
                return gate
            if a == "health_cycle_log":
                info = store.cycle_log(data, now)
                store.save()
                return {"success": True, "description": "ok",
                        "content": f"已记录 {info['date']} 的周期情况。", "cycle": info}
            if a == "health_cycle_delete":
                ok = store.cycle_delete(str(data.get("date") or ""))
                store.save()
                return {"success": ok, "description": "ok" if ok else "not_found",
                        "content": "已删除该日周期记录。" if ok else "没有那天的周期记录。"}
            summary = store.cycle_summary(str(data.get("today") or "") or None)
            return {"success": True, "description": "ok",
                    "content": "已返回周期摘要（仅生活记录）。", **summary}
        if a == "health_series":
            rows = store.health_series(str(data.get("metric_id") or ""),
                                       int(data.get("limit") or 100))
            return {"success": True, "description": "ok",
                    "content": f"共 {len(rows)} 个观察点。", "series": rows}
        info = store.health_summary()
        summary = "、".join(f"{x['name']}={x.get('latest', '-')}" for x in info["metrics"])
        return {"success": True, "description": "ok", "content": summary or "还没有健康指标。",
                **info}
