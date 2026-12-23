"""买饭也要时间：食堂排队/出餐，或点外卖等骑手；不能瞬间从空中掉下来。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

_CANTEEN_KINDS = ("dining", "canteen", "restaurant", "cafeteria", "food",
                  "food_street")
_CST = timezone(timedelta(hours=8))


def meal_peak(now: float) -> str:
    dt = datetime.fromtimestamp(now, _CST)
    hour = dt.hour + dt.minute / 60.0
    if 7.0 <= hour < 8.5:
        return "早餐点"
    if 11.25 <= hour < 13.0:
        return "午饭点"
    if 17.0 <= hour < 19.0:
        return "晚饭点"
    return ""


class WorldFoodTimingMixin:
    def food_buy_step(self, def_id: str, qty: int, now: float, via: str) -> dict[str, Any]:
        via = str(via or "").strip().lower()
        if via not in ("canteen", "takeout"):
            raise ValueError("buy 需要 via=canteen（在食堂时）或 via=takeout（等外卖）。")
        definition = self.data.get("food_defs", {}).get(def_id)
        if definition is None:
            raise KeyError(def_id)
        pending = self.data.get("food_purchase")
        if pending:
            if (pending.get("def_id"), int(pending.get("qty", 0)), pending.get("via")) != (
                    def_id, int(qty), via):
                raise ValueError("还有一份饭没取：先按原来的食物/份数/via 再 buy 领取。")
            ready = float(pending.get("ready_at", 0))
            if now < ready:
                return {"state": "waiting", "remaining_minutes": max(
                    1, int((ready - now + 59) // 60)), "purchase": dict(pending),
                    "name": definition.get("name", def_id)}
            foods = self.food_buy(def_id, int(qty), now)
            self.data.pop("food_purchase", None)
            return {"state": "done", "foods": foods, "purchase": dict(pending),
                    "name": definition.get("name", def_id)}
        if via == "canteen":
            lid = str(self.data.get("current_location", {}).get("location_id") or "")
            kind = str(self.data.get("scenes", {}).get(lid, {}).get("kind") or "")
            if kind not in _CANTEEN_KINDS:
                raise ValueError("去食堂才能买食堂的饭；先在 dining 场景（如一食堂）再买。")
        minutes = (6 if via == "canteen" else 25) + int(qty) * 2
        peak = meal_peak(now)
        if peak:
            minutes = round(minutes * 1.5) + (4 if via == "canteen" else 8)
        minutes = max(1, min(120, minutes))
        pending = {"def_id": def_id, "qty": int(qty), "via": via,
                   "name": definition.get("name", def_id),
                   "started_at": now, "ready_at": now + minutes * 60, "minutes": minutes,
                   "peak": peak}
        self.data["food_purchase"] = pending
        return {"state": "started", "purchase": dict(pending), "minutes": minutes,
                "name": pending["name"], "peak": peak}
