"""出行：走到/跑到/骑到别的场景需要时间；技能随着实际路程慢慢长。"""
from __future__ import annotations

from typing import Any

from maimai_daily.world_map import distance_m, travel_minutes

TRAVEL_MODES = {
    "walk": {"name": "步行", "factor": 1.0, "energy_per_min": 0.0012, "skill": "walking"},
    "run": {"name": "跑步", "factor": 0.55, "energy_per_min": 0.006, "skill": "running"},
    "cycle": {"name": "骑行", "factor": 0.4, "energy_per_min": 0.0006, "skill": "cycling"},
}
_DEFAULT_SKILL = {"walking": 0.15, "running": 0.1, "cycling": 0.1}


class WorldTravelMixin:
    def travel_skill(self, mode: str) -> float:
        spec = TRAVEL_MODES.get(str(mode))
        if spec is None:
            spec = next((v for v in TRAVEL_MODES.values() if v["skill"] == str(mode)), None)
        if spec is None:
            raise ValueError("bad_travel_mode")
        skills = self.data.setdefault("skills", {})
        key = spec["skill"]
        try:
            value = float(skills.get(key, _DEFAULT_SKILL[key]))
        except (TypeError, ValueError):
            value = _DEFAULT_SKILL[key]
        value = round(max(0.0, min(1.0, value)), 3)
        skills[key] = value
        return value

    def _scene_ancestors(self, scene_id: str) -> list[str]:
        out = []
        seen = set()
        cur = scene_id
        while cur and cur in self.data["scenes"] and cur not in seen:
            out.append(cur)
            seen.add(cur)
            cur = str(self.data["scenes"][cur].get("parent_id") or "")
        return out

    def travel_steps(self, from_id: str, to_id: str) -> int:
        a = self._scene_ancestors(from_id)
        b = self._scene_ancestors(to_id)
        common = 0
        while common < min(len(a), len(b)) and a[-1 - common] == b[-1 - common]:
            common += 1
        return (len(a) - common) + (len(b) - common)

    def travel_estimate(self, to_id: str, now: float, mode: str = "walk") -> dict[str, Any]:
        del now
        spec = TRAVEL_MODES.get(str(mode))
        if spec is None:
            raise ValueError("bad_travel_mode")
        if to_id not in self.data["scenes"]:
            raise KeyError(to_id)
        from_id = str(self.data["current_location"].get("location_id") or "")
        steps = self.travel_steps(from_id, to_id) if from_id else 1
        skill = self.travel_skill(mode)
        dist = distance_m(from_id, to_id) if from_id else None
        if dist is not None:
            minutes = 0 if dist <= 0 else travel_minutes(dist, mode, skill)
        else:
            factor = 1.0 - 0.25 * skill
            minutes = 0 if steps == 0 else max(1, round(steps * 3.0 * spec["factor"] * factor))
        energy = round(minutes * spec["energy_per_min"] * (1.0 - 0.2 * skill), 3)
        return {"from_id": from_id, "to_id": to_id, "mode": mode,
                "mode_name": spec["name"], "steps": steps, "minutes": minutes,
                "energy_cost": energy, "skill": skill, "skill_key": spec["skill"],
                "distance_m": round(dist, 1) if dist is not None else None,
                "distance_source": "map" if dist is not None else "hierarchy"}

    def travel_request(self, to_id: str, now: float, mode: str = "walk") -> dict[str, Any]:
        """第一次 enter=出发；到点后再 enter=到达。返回 state: started/traveling/arrived/here/busy。"""
        to_id = str(to_id or "").strip()
        if to_id not in self.data["scenes"]:
            raise KeyError(to_id)
        pending = self.data.get("travel")
        if pending:
            if pending.get("to_id") != to_id:
                if now >= float(pending.get("ready_at", 0)):
                    return {"state": "busy", "to_id": pending.get("to_id"),
                            "remaining_minutes": 0,
                            "message": f"上一段路快到了，先 enter {pending.get('to_id')}。"}
                return {"state": "busy", "to_id": pending.get("to_id"),
                        "remaining_minutes": max(1, int((float(pending.get("ready_at", now))
                                                       - now + 59) // 60))}
            ready = float(pending.get("ready_at", 0))
            if now < ready:
                return {"state": "traveling", "to_id": to_id,
                        "mode": pending.get("mode"), "mode_name": pending.get("mode_name"),
                        "remaining_minutes": max(1, int((ready - now + 59) // 60)),
                        "minutes": pending.get("minutes"), "steps": pending.get("steps")}
            skill_key = pending.get("skill_key") or TRAVEL_MODES.get(
                str(pending.get("mode")), {}).get("skill", "walking")
            before = self.travel_skill(skill_key)
            gain = round(min(0.08, 0.008 + float(pending.get("minutes", 0)) * 0.0012), 3)
            after = round(min(1.0, before + gain), 3)
            self.data.setdefault("skills", {})[skill_key] = after
            plan = dict(pending)
            plan["skill_before"] = before
            plan["skill_after"] = after
            plan["state"] = "arrived"
            return plan
        from_id = str(self.data["current_location"].get("location_id") or "")
        if from_id == to_id:
            return {"state": "here"}
        plan = self.travel_estimate(to_id, now, mode)
        if plan["steps"] <= 0:
            return {"state": "here"}
        self.data["travel"] = {"to_id": to_id, "from_id": from_id, "mode": mode,
                               "mode_name": plan["mode_name"], "steps": plan["steps"],
                               "minutes": plan["minutes"], "energy_cost": plan["energy_cost"],
                               "skill_key": plan["skill_key"],
                               "distance_m": plan.get("distance_m"),
                               "distance_source": plan.get("distance_source"),
                               "started_at": now, "ready_at": now + plan["minutes"] * 60}
        return {**plan, "state": "started"}

    def travel_ready(self, now: float) -> bool:
        pending = self.data.get("travel")
        return bool(pending) and now >= float(pending.get("ready_at", 0))
