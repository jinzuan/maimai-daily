"""低开销到期扫描：只读世界状态，把到点的做饭/出行/外卖/订单列成提醒。不替她做决定。"""
from __future__ import annotations

from typing import Any


def due_events(store: Any, now: float) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    data = store.data
    scenes = data.get("scenes") or {}

    travel = data.get("travel")
    if isinstance(travel, dict) and now >= float(travel.get("ready_at", 0) or 0):
        to_id = str(travel.get("to_id") or "")
        name = (scenes.get(to_id) or {}).get("name", to_id)
        events.append({"kind": "travel", "key": f"travel:{to_id}:{int(travel.get('ready_at', 0))}",
                       "text": f"去{name}的{travel.get('mode_name', '路')}已经到点；"
                               f"用 life_world action=enter scene_id={to_id} 确认到达。"})

    for rid, job in (data.get("cook_jobs") or {}).items():
        if not isinstance(job, dict):
            continue
        ready = float(job.get("ready_at", 0) or 0)
        if now < ready:
            continue
        name = (data.get("recipes", {}).get(rid) or {}).get("name", rid)
        events.append({"kind": "cook", "key": f"cook:{rid}:{int(ready)}",
                       "text": f"你做的「{name}」到点了；用 life_food action=cook recipe_id={rid} 收菜。"})

    for rid, job in (data.get("craft_jobs") or {}).items():
        if not isinstance(job, dict) or now < float(job.get("ready_at", 0) or 0):
            continue
        name = (data.get("craft_recipes", {}).get(rid) or {}).get("name", rid)
        events.append({"kind": "craft", "key": f"craft:{rid}:{int(job.get('ready_at', 0))}",
                       "text": f"你正在做的「{name}」到点了；用 life_world action=craft_step "
                               f"payload={{\"recipe_id\":\"{rid}\"}} 收成品。"})

    improv = data.get("improv_job")
    if isinstance(improv, dict) and now >= float(improv.get("ready_at", 0) or 0):
        name = improv.get("name", "即兴菜")
        analysis = "带着之前的分析" if improv.get("analysis") else "先尝/分析再收"
        events.append({"kind": "improvise",
                       "key": f"improv:{improv.get('started_at', 0)}:{int(improv.get('ready_at', 0))}",
                       "text": f"你即兴做的「{name}」到点了；用 life_food action=improvise {analysis}。"})

    purchase = data.get("food_purchase")
    if isinstance(purchase, dict) and now >= float(purchase.get("ready_at", 0) or 0):
        key = (f"buy:{purchase.get('def_id')}:{purchase.get('via')}:"
               f"{int(purchase.get('started_at', 0))}")
        events.append({"kind": "food_purchase",
                       "key": key,
                       "text": f"你买的{purchase.get('name', '饭')}（{purchase.get('qty', 1)}份，"
                               f"via={purchase.get('via')}）到时间了；用 life_food action=buy 同样的 "
                               f"def_id/qty/via 再领一次。"})

    for oid, order in (data.get("orders") or {}).items():
        if not isinstance(order, dict):
            continue
        if order.get("status") not in ("pending", "in_transit"):
            continue
        if now < float(order.get("eta_at", 0) or 0):
            continue
        loc = order.get("arrival_location_id", "")
        events.append({"kind": "order", "key": f"order:{oid}",
                       "text": f"你的订单「{order.get('name', oid)}」到点了；"
                               f"可以先 life_world action=order_list 看一下，再到 {loc} 用 order_pick 取。"})

    for jid, job in (data.get("chores") or {}).items():
        if not isinstance(job, dict) or job.get("handled"):
            continue
        if job.get("status") not in ("running", "done"):
            continue
        if now < float(job.get("ready_at", 0) or 0):
            continue
        label = job.get("label") or "家务"
        if job.get("status") == "running":
            text = f"「{label}」时间到了；用 life_world action=chore_list 看结果（会到点自动完成）。"
        else:
            text = (f"「{label}」已经好了；用 life_world action=chore_list 看，"
                    "可以用 chore_collect 收尾（衣物可 outcome=hang 晾起来）或不管它。")
        events.append({"kind": "chore", "key": f"chore:{jid}:{int(job.get('ready_at', 0))}",
                       "text": text})
    return events
