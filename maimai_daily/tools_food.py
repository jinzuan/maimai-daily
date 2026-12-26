"""通用食物工具：模型定义食物/配方，买卖、开封、取量、烹饪、吃与味道反馈。"""
from __future__ import annotations

from datetime import datetime
import json
import random
import time
from typing import Any

from maibot_sdk import Tool

from maimai_daily.world import WorldStore
from maimai_daily.world_condition import (add_dirty_ware, consume_disposable, dirty_public,
    disposable_counts, tableware_choice)
from maimai_daily.world_food import food_sensory_text, sanitize_food_for_tool


def _taste_text(info: dict[str, Any]) -> str:
    notes = info.get("flavor_notes") or []
    if notes:
        return "、".join(notes[:6])
    profile = info.get("flavors") or info.get("flavor_profile") or {}
    names = {"sweet": "甜", "salty": "咸", "sour": "酸", "spicy": "辣",
             "bitter": "苦", "umami": "鲜"}
    return "、".join(names.get(k, k) for k, v in profile.items() if float(v) >= 0.25) or "味道淡淡的"


def _food_record_id(store: Any, raw: Any) -> str:
    """接受 food record id、食物名或 def_id，解析到 foods 的记录 id。"""
    raw = str(raw or "").strip()
    foods = store.data.get("foods", {})
    if raw in foods:
        return raw
    if raw:
        for rid, rec in foods.items():
            if raw in (str(rec.get("name") or ""), str(rec.get("def_id") or "")):
                return rid
    return raw


def _food_def_id(store: Any, raw: Any) -> str:
    """即兴配料要 food_defs 的 id；允许食物名、def_id 或 foods 记录 id。"""
    raw = str(raw or "").strip()
    defs = store.data.get("food_defs", {})
    if raw in defs:
        return raw
    for did, definition in defs.items():
        if str(definition.get("name") or "") == raw:
            return did
    rec = (store.data.get("foods") or {}).get(_food_record_id(store, raw)) or {}
    if str(rec.get("def_id") or "") in defs:
        return str(rec["def_id"])
    return raw


def _normalize_ingredients(store: Any, raw: Any) -> Any:
    if not isinstance(raw, list):
        return raw
    out = []
    for item in raw:
        if isinstance(item, str):
            out.append({"food_id": _food_def_id(store, item), "amount": 1})
        elif isinstance(item, dict):
            req = dict(item)
            fid = req.get("food_id") or req.get("def_id") or req.get("id") or req.get("name")
            req["food_id"] = _food_def_id(store, fid)
            if req.get("amount") is None and req.get("qty") is not None:
                req["amount"] = req["qty"]
            out.append(req)
        else:
            out.append(item)
    return out


def _normalize_food_call(store: Any, a: str, data: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    data = dict(data)
    if a == "cook":
        recipes = store.data.get("recipes", {})
        rid = str(data.get("recipe_id") or data.get("recipe") or "").strip()
        if rid and rid not in recipes:
            rid = next((k for k, r in recipes.items() if str(r.get("name") or "") == rid), rid)
        if data.get("improvise") or (data.get("ingredients") and rid not in recipes):
            a = "improvise"
            data["ingredients"] = _normalize_ingredients(store, data.get("ingredients"))
        elif rid:
            data["recipe_id"] = rid
    elif a == "improvise":
        data["ingredients"] = _normalize_ingredients(store, data.get("ingredients"))
    elif a == "buy":
        raw = data.get("def_id") or data.get("food_id") or data.get("id") or data.get("name")
        if raw:
            data["def_id"] = _food_def_id(store, raw)
    elif a in ("inspect", "sign", "taste", "open", "seal", "desiccant", "store",
               "unstore", "take", "discard", "eat"):
        raw = data.get("id") or data.get("food_id") or data.get("item_id")
        if raw:
            data["id"] = _food_record_id(store, raw)
    return a, data


def _raw_food_risk(definition: dict[str, Any], cook_quality: Any) -> str:
    """Uncooked egg/meat warnings; ordinary raw vegetables are not flagged."""
    if cook_quality is not None:
        return ""
    name = str(definition.get("name") or "")
    def_id = str(definition.get("id") or "")
    if ("蛋" in name or "egg" in def_id.lower()) and "蛋糕" not in name:
        return "egg"
    meat_words = ("肉", "鸡", "鸭", "鹅", "牛", "猪", "羊", "鱼", "虾", "蟹", "meat",
                  "chicken", "beef", "pork", "fish", "shrimp")
    if any(w in name or w in def_id.lower() for w in meat_words):
        return "meat"
    return ""


def _missing_tools_hint(store: Any, missing: list[str], now: float) -> str:
    from maimai_daily.world_equipment import available_tools
    wanted = {str(x).casefold() for x in missing if str(x)}
    cur = str((store.data.get("current_location") or {}).get("location_id") or "")
    current = str(((store.data.get("scenes") or {}).get(cur) or {}).get("name") or cur or "这里")
    here_names = "、".join(str(x.get("name") or x.get("id") or "") for x in available_tools(store, cur))
    here_text = here_names or "没有可用的厨具/设施"
    takeout = (' 不想走也可以 life_food action=buy payload={"def_id":"…","qty":1,'
               '"via":"takeout"} 点现成的外卖。')
    for sid, scene in (store.data.get("scenes") or {}).items():
        if sid == cur:
            continue
        have = set()
        for row in available_tools(store, sid):
            have.update(str(t).casefold() for t in row.get("tool_types") or [])
        if not wanted <= have:
            continue
        try:
            mins = int(store.travel_estimate(sid, now).get("minutes") or 0)
        except (KeyError, ValueError, TypeError):
            mins = -1
        trip = f"步行约{mins}分钟，" if mins >= 0 else ""
        return (f"你现在在「{current}」，这里的厨具/设施：{here_text}；没有{'、'.join(missing)}。"
                f"「{scene.get('name', sid)}」有这些厨具（scene_id={sid}）：用 life_world "
                f"action=enter scene_id={sid} 出发（{trip}到点再enter到达），到了再 cook。"
                + takeout)
    return (f"你现在在「{current}」，这里的厨具/设施：{here_text}；缺{'、'.join(missing)}。"
            "附近没有齐这些厨具的地方；先买或找同类型物件再做。" + takeout)


def _pending_food_purchase_view(store: Any, now: float) -> dict[str, Any] | None:
    """待取外卖/食堂订单：list 也要看见（到点没提醒时更容易漏）。"""
    p = store.data.get("food_purchase")
    if not isinstance(p, dict):
        return None
    ready_at = float(p.get("ready_at", 0) or 0)
    ready = now >= ready_at
    remaining = 0 if ready else max(1, int((ready_at - now + 59) // 60))
    claim = {"def_id": p.get("def_id"), "qty": int(p.get("qty", 1) or 1),
             "via": p.get("via", "")}
    return {"def_id": p.get("def_id"), "qty": claim["qty"], "via": claim["via"],
            "name": p.get("name", p.get("def_id", "食物")), "ready_at": ready_at,
            "ready": ready, "remaining_minutes": remaining, "claim_payload": claim}


def _food_list_result(store: Any, now: float, temp: float, humidity: float) -> dict[str, Any]:
    rows = store.food_list(now, temp, humidity)
    text = ("、".join(f"{x['id']} {x['name']} {x['remaining']}{x['unit']}" for x in rows)
            or "食物柜是空的。")
    bad = [x for x in rows if x.get("edible") is False or x.get("spoiled")]
    if bad:
        text += "；⚠️变质不可吃：" + "、".join(
            f"{x['id']} {x['name']}（{'；'.join(str(s.get('text', '')) for s in x.get('visible_signs', [])[-2:])}）"
            for x in bad)
    pending = _pending_food_purchase_view(store, now)
    if pending:
        via = "外卖" if pending["via"] == "takeout" else "食堂"
        if pending["ready"]:
            payload = json.dumps(pending["claim_payload"], ensure_ascii=False)
            tip = f"待取{via}：{pending['name']} {pending['qty']}份已到点，用 action=buy payload={payload} 领取。"
        else:
            tip = f"在途{via}：{pending['name']} {pending['qty']}份，约{pending['remaining_minutes']}分钟后到。"
        text = ((text + "；") if rows else "") + tip
    return {"success": True, "description": "ok", "content": text, "foods": rows,
            "pending_purchase": pending}


class FoodToolsMixin:
    def _food_env(self, store: WorldStore, now: float) -> tuple[float, float]:
        try:
            dt = datetime.now(self._timezone())
            lid = store.data.get("current_location", {}).get("location_id") or ""
            weather = store.data.get("weather") or {}
            fresh = now - float(weather.get("fetched_at", 0)) < 3600
            wt = weather.get("temp_c") if weather.get("temp_c") is not None and fresh else None
            wh = weather.get("humidity") if weather.get("humidity") is not None and fresh else None
            return (float(store.ambient_temp(lid, dt.month, dt.hour, wt)),
                    float(store.effective_humidity(lid, wh)))
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return 20.0, 50.0

    def _food_action(self, store: WorldStore, svc: Any, a: str, data: dict[str, Any],
                     now: float, temp: float, humidity: float) -> dict[str, Any]:
        a, data = _normalize_food_call(store, a, data)
        if a == "define_food":
            info = store.food_define(data, now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已定义食物：{info['name']}（{info['pack_size']}{info['unit']}）。",
                    "definition": info}
        if a == "define_recipe":
            info = store.food_recipe_define(data)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已定义配方：{info['name']}。", "recipe": info}
        if a == "defs":
            defs = list(store.data.get("food_defs", {}).values())
            recipes = list(store.data.get("recipes", {}).values())
            return {"success": True, "description": "ok",
                    "content": f"食物定义 {len(defs)} 个，配方 {len(recipes)} 个。",
                    "food_defs": defs, "recipes": recipes}
        if a == "nutrition":
            state = getattr(getattr(svc, "engine", None), "state", None)
            info = store.food_nutrition_summary(now, getattr(state, "nutrition_reserves", None))
            text = "、".join(f"{x['name']} {x['value']}{x['unit']}" for x in info.get("items", []))
            if info.get("feelings"):
                text += "。营养感觉：" + "；".join(str(x) for x in info["feelings"][:4])
            return {"success": True, "description": "ok",
                    "content": text or "今天还没有营养记录。", **info}
        if a == "list":
            return _food_list_result(store, now, temp, humidity)
        if a == "inspect":
            info = store.food_inspect(str(data.get("id") or ""), now, temp, humidity)
            notes = food_sensory_text(info)
            content = notes
            if info.get("expired"):
                content += "；包装上印的日期已经过了（那只是保质期/赏味期，不代表已经腐烂）"
            return {"success": True, "description": "ok", "content": content,
                    "warning": notes, "food": info}
        if a == "sign":
            store.food_advance(now, temp, humidity)
            info = store.food_add_sign(str(data.get("id") or ""), data, now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": "已记下这种变质表现。", "food": info}
        if a == "taste":
            info = store.food_taste(str(data.get("id") or ""), now, temp, humidity)
            store.save()
            bad = info["bad_taste"]
            return {"success": True, "description": "ok",
                    "content": "一尝就不对劲，可以吐掉或涮嘴。" if bad else "尝了一下，没发现不对劲。",
                    "bad_taste": bad, "food": info["food"]}
        if a == "spit":
            info = store.food_spit()
            store.save()
            return {"success": True, "description": "ok",
                    "content": "吐掉了。" if info["spat"] else "嘴里没有要吐的东西。", **info}
        if a == "rinse":
            info = store.food_rinse()
            store.save()
            return {"success": True, "description": "ok",
                    "content": "涮了涮嘴，感觉清爽些。", **info}
        if a == "open":
            store.food_advance(now, temp, humidity)
            info = store.food_open(str(data.get("id") or ""), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"打开了{info['name']}；开封后按环境会变质。", "food": info}
        if a == "seal":
            store.food_advance(now, temp, humidity)
            info = store.food_seal(str(data.get("id") or ""), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"把{info['name']}重新封好了（可延后变质）。", "food": info}
        if a == "desiccant":
            store.food_advance(now, temp, humidity)
            info = store.food_add_desiccant(str(data.get("id") or ""), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"给{info['name']}塞了食品干燥剂（变质速度变慢）。", "food": info}
        if a == "store":
            store.food_advance(now, temp, humidity)
            info = store.food_store(str(data.get("id") or ""), str(data.get("storage_id") or ""), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"把{info['name']}放进了冷藏/冷冻（保鲜更久）。", "food": info}
        if a == "unstore":
            info = store.food_unstore(str(data.get("id") or ""), now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"把{info['name']}从冷藏里取出来了。", "food": info}
        if a == "take":
            info = store.food_take(str(data.get("id") or ""), data.get("amount"), now, temp, humidity)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"取出了 {info['remaining']}{info['unit']} {info['name']}。", "food": info}
        if a == "discard":
            ok = store.food_discard(str(data.get("id") or ""))
            store.save()
            return {"success": ok, "description": "ok" if ok else "not_found",
                    "content": "已丢弃。" if ok else "没有这个食物。"}
        if a == "improvise":
            return self._food_improvise_action(store, data, now, temp, humidity)
        if a == "cook":
            return self._food_cook_action(store, data, now, temp, humidity)
        if a == "cook_taste":
            return self._food_cook_taste_action(store, now)
        if a == "cook_add":
            return self._food_cook_add_action(store, data, now, temp, humidity)
        if a == "buy":
            return self._food_buy_action(store, svc, data, now)
        if a == "eat":
            return self._food_eat_action(store, svc, data, now, temp, humidity)
        raise ValueError("unknown_food_action")

    def _food_buy_action(self, store: WorldStore, svc: Any,
                         data: dict[str, Any], now: float) -> dict[str, Any]:
        def_id = str(data.get("def_id") or "")
        definition = store.data.get("food_defs", {}).get(def_id)
        if definition is None:
            return {"success": False, "description": "not_found",
                    "error": f"没有这个食物定义：{def_id}",
                    "hint": "先 life_food action=defs 看菜单；buy 的 def_id 要用菜单里的 id"
                            "（如 beef_noodle / tomato_egg / rice），不是库存 id（food_16）。"}
        qty = int(data.get("qty") or 1)
        if not 1 <= qty <= 10:
            raise ValueError("bad_qty")
        via = str(data.get("via") or "").strip().lower()
        total = float(definition.get("price", 0.0)) * qty
        if not store.data.get("food_purchase") and total > float(svc.engine.state.money):
            raise ValueError("insufficient_money")
        info = store.food_buy_step(def_id, qty, now, via)
        if info["state"] == "started":
            money = float(svc.engine.state.money)
            svc.engine.state.money = round(money - total, 2)
            svc.save()
            store.add_ledger("food_bought", def_id, qty, total, now, definition["name"])
            store.save()
            via_text = "食堂" if via == "canteen" else "外卖"
            content = (f"在{via_text}下了 {qty} 份{definition['name']}的单，花 {total:g} 元；"
                       f"约 {info['minutes']} 分钟后好。")
            if info.get("peak"):
                content += f" {info['peak']}人多，出餐会久一点。"
            content += "到点后再用相同的 buy 领取。"
            return {"success": True, "description": "food_order_started", "content": content,
                    "purchase": info["purchase"], "minutes": info["minutes"],
                    "peak": info.get("peak", "")}
        if info["state"] == "waiting":
            return {"success": False, "description": "food_order_waiting",
                    "error": f"{info['name']}还没好，大约还要 {info['remaining_minutes']} 分钟。",
                    **info}
        store.save()
        return {"success": True, "description": "ok",
                "content": f"取到了 {qty} 份{definition['name']}。",
                "foods": info["foods"], "purchase": info["purchase"]}

    def _food_improvise_action(self, store: Any, data: dict[str, Any], now: float,
                               temp: float, humidity: float) -> dict[str, Any]:
        info = store.food_improvise_step(data, now, temp, humidity)
        state = info.get("state")
        if state in ("started", "cooking", "done"):
            store.save()
        if state == "busy":
            return {"success": False, "description": "cooking_busy",
                    "error": "手上还有一道在忙，等好了再即兴。", **info}
        if state == "missing_tools":
            missing = "、".join(info.get("missing_tools", []))
            return {"success": False, "description": "missing_tools",
                    "error": f"缺少厨具/设施类型：{missing}。先买或找到同类型的物件再做。",
                    "hint": _missing_tools_hint(store, info.get("missing_tools") or [], now),
                    **info}
        if state == "started":
            items = "、".join(info.get("ingredient_names", []))
            content = (f"开始即兴创作「{info['name']}」：{items}，需要 {info['minutes']} 分钟。"
                       "趁等出菜，先根据这些食材分析它可能是什么味道/口感；带 flavor_notes、"
                       "flavor_profile 等再调 improvise 把预判记下，到点后按你的分析收菜。")
            if info.get("analysis_saved"):
                content += "（你的预判已记下。）"
            return {"success": True, "description": "improvise_started",
                    "content": content, **info}
        if state == "cooking":
            if info.get("analysis_saved"):
                content = (f"预判记下了。{info.get('name','新菜')}还在锅里，还要约 "
                           f"{info['remaining_minutes']} 分钟；到点再来 improvise 收菜。")
                desc = "improvise_analyzed"
            else:
                content = (f"{info.get('name','新菜')}还在做，还要约 {info['remaining_minutes']} 分钟。"
                           "趁等出菜，先根据你放的食材想想它的味道，带 flavor_notes、flavor_profile "
                           "再调 improvise 把预判记下。")
                desc = "improvise_cooking"
            return {"success": True, "description": desc, "content": content, **info}
        if state == "needs_analysis":
            return {"success": False, "description": "needs_analysis",
                    "error": info.get("prompt", "请根据食材分析它的味道。"),
                    "content": info.get("prompt", ""), **info}
        notes = "、".join(info.get("food", {}).get("flavor_notes", [])[:6]) or "味道已成形"
        content = (f"原创菜「{info['food']['name']}」出锅：{notes}。已记成菜谱 {info['recipe_id']}，"
                   f"下次可直接 cook。这道菜熟练度 {info['recipe_skill']}（总菜数加成 "
                   f"+{info['global_bonus']}），合计 {info['skill']}；总菜数 {info['total_cooking_count']}。")
        return {"success": True, "description": "improvise_done", "content": content, **info}

    def _food_cook_taste_action(self, store: Any, now: float) -> dict[str, Any]:
        info = store.cooking_taste(now)
        if info.get("state") == "ready":
            return {"success": True, "description": "cooking_ready",
                    "content": f"{info.get('name', '菜')}已经到点了，先收菜再做别的。", **info}
        content = (f"尝了一口「{info.get('name', '菜')}」：火候 {info.get('heat', '')}；"
                   f"气味：{info.get('smell', '')}；味觉：{info.get('taste', '')}；"
                   f"口感：{info.get('texture', '')}；还要约 {info.get('remaining_minutes')} 分钟。"
                   "要补料或调料就用 cook_add（ingredients 列表）；改了料之前的分析会作废。")
        return {"success": True, "description": "cook_tasted", "content": content, **info}

    def _food_cook_add_action(self, store: Any, data: dict[str, Any], now: float,
                              temp: float, humidity: float) -> dict[str, Any]:
        info = store.cooking_add(data, now, temp, humidity)
        store.save()
        content = (f"往「{info.get('name', '菜')}」锅里加了："
                   f"{'、'.join(info.get('added_names', []))}；还要约 "
                   f"{info.get('remaining_minutes')} 分钟。现在火候：{info.get('heat', '')}；"
                   f"气味：{info.get('smell', '')}；味觉：{info.get('taste', '')}。")
        if info.get("analysis_reset"):
            content += " 之前的预判已作废，记得按新食材重新尝/分析。"
        return {"success": True, "description": "cook_added", "content": content, **info}

    def _food_cook_action(self, store: Any, data: dict[str, Any], now: float,
                           temp: float, humidity: float) -> dict[str, Any]:
        info = store.food_cook_step(str(data.get("recipe_id") or ""), now, temp, humidity)
        if info.get("state") == "cooking":
            return {"success": False, "description": "still_cooking",
                    "error": f"{info['recipe']['name']}还在做，还要大约 "
                             f"{info['remaining_minutes']} 分钟。", **info}
        if info.get("state") == "busy":
            return {"success": False, "description": "cooking_busy",
                    "error": "手上还有一道菜在做，等它好了再说。", **info}
        if info.get("state") == "missing_tools":
            missing = "、".join(info.get("missing_tools", []))
            return {"success": False, "description": "missing_tools",
                    "error": f"缺少厨具/设施类型：{missing}。先买或找到同类型的物件再做。",
                    "hint": _missing_tools_hint(store, info.get("missing_tools") or [], now),
                    **info}
        store.save()
        if info.get("state") == "started":
            content = (f"开始做{info['recipe']['name']}，原料已下锅，需要 "
                       f"{info['job']['minutes']} 分钟；到点后再点一次 cook 收菜。")
            return {"success": True, "description": "ok", "content": content, **info}
        content = (f"做好了：{info['food']['name']}。火候质量 {info['quality']}；"
                   f"这道菜熟练度 {info['recipe_skill']}（总菜数加成 +{info['global_bonus']}），"
                   f"合计 {info['skill']}，这道菜已做 {info['cooking_count']} 次 / 总菜数 "
                   f"{info['total_cooking_count']}。")
        return {"success": True, "description": "ok", "content": content, **info}
    def _food_eat_action(self, store: WorldStore, svc: Any, data: dict[str, Any],
                         now: float, temp: float, humidity: float) -> dict[str, Any]:
        if svc.engine.state.sleep.stage != "awake":
            return {"success": False, "description": "sleeping", "error": "睡着时不能吃东西。"}
        fid = str(data.get("id") or "")
        rec = store.data.get("foods", {}).get(fid) or {}
        definition = store.data.get("food_defs", {}).get(str(rec.get("def_id") or ""), {})
        mode, table_label = tableware_choice(definition, str(data.get("tableware") or ""))
        if mode == "disposable" and not definition.get("self_heating"):
            counts = disposable_counts(store)
            if counts["disposable_bowl"] < 1 or counts["disposable_chopsticks"] < 1:
                return {"success": False, "description": "missing_disposable_tableware",
                        "error": "没有成套的一次性碗筷；先去校园超市货架买。"}
        info = store.food_eat(fid, data.get("amount"), now, temp, humidity)
        gain = float(info["satiety_gain"])
        bad = bool(info.get("bad"))
        quality = info.get("food", {}).get("cook_quality")
        raw_risk = _raw_food_risk(definition, quality)
        mood_gain = 0.02
        if quality is not None and not bad:
            mood_gain = round(0.02 + max(0.0, float(quality) - 0.5) * 0.06, 3)
        if raw_risk:
            mood_gain = 0.0
        r = svc.eat(info["food"]["name"], gain, 0.0,
                    mood_gain=0.0 if bad else mood_gain)
        svc.record_food_nutrition(info.get("nutrition") or {},
                                  info.get("glycemic_load"),
                                  info.get("satiety_hours"))
        risk = float(info.get("sickness_risk", 0.0))
        sick = bad and random.random() < risk
        if sick:
            st = svc.engine.state
            st.health = max(0.0, round(float(st.health) - 0.1, 3))
            st.stress = min(1.0, round(float(st.stress) + 0.05, 3))
            st.bowel_irritation = min(1.0, round(float(st.bowel_irritation) + 0.6, 3))
            st.bowel = min(1.2, round(float(st.bowel) + 0.15, 3))
            svc.engine.add_note(now, f"吃了{info['food']['name']}后肚子不舒服", "food_sickness")
            svc.save()
        tableware = {"mode": mode}
        if mode == "disposable":
            used = (["自热食品自带盒"] if definition.get("self_heating")
                    else consume_disposable(store))
            tableware.update({"used": used, "needs_wash": False})
        elif mode == "reusable":
            rec = add_dirty_ware(store, "用过的" + (table_label or "碗筷"), "tableware", now)
            tableware.update({"dirty_ware": dirty_public(rec), "needs_wash": True})
        from maimai_daily.world_hygiene import mark_mouth_dirty
        mark_mouth_dirty(store, now)
        store.save()
        taste = _taste_text(info)
        if raw_risk == "egg":
            taste = "蛋清滑溜溜的，蛋液带一股生腥味，没有熟蛋的香味"
        elif raw_risk == "meat":
            taste = "生肉发黏，有股生腥味，难以下咽"
        content = (f"吃了{info['food']['name']}（{info['amount']}{info['food'].get('unit', '份')}）："
                   f"{taste}；偏好 {info['preference']}；饱腹感 +{gain}。")
        if quality is not None:
            content += f" 这是自己做的，火候质量 {quality}。"
        if info.get("package_text"):
            content += f" 包装：{info['package_text']}"
        tasting = info.get("tasting_now") or {}
        if tasting.get("smell"):
            content += f" 闻起来：{tasting['smell']}。"
        if tasting.get("taste"):
            content += f" 吃起来：{tasting['taste']}。"
        if tasting.get("temperature_c") is not None:
            content += f" 现在约 {tasting['temperature_c']:g}℃。"
        if bad:
            content += f" 不对劲（风险 {risk:.0%}）" + ("，吃坏了肚子。" if sick else "。")
        if mode == "disposable":
            if definition.get("self_heating"):
                content += " 自热食品自带一次性盒，吃完丢掉，不用洗。"
            else:
                content += " 用一次性碗筷盛着吃的，吃完碗筷丢掉了，不用洗。"
        elif mode == "reusable":
            content += f" 吃完的{table_label or '碗筷'}还脏着，要记得洗。"
        if raw_risk == "egg":
            content += " ⚠️这是生鸡蛋：能吃，但有沙门氏菌风险，不建议生吃，最好做熟。"
        elif raw_risk == "meat":
            content += " ⚠️这是生肉/生禽：风险比生蛋更高，不建议生吃，要彻底煮熟。"
        content += " 嘴吃脏了，可以 life_hygiene action=wipe_mouth（method=tissue 抽纸擦 / hand 手抹）。"
        return {"success": True, "description": "ok", "content": content,
                "taste": taste, "preference": info["preference"],
                "flavors": info["flavors"], "package_text": info["package_text"],
                "satiety_gain": gain, "satiety": r["satiety"],
                "bad": bad, "sickness_risk": risk, "sick": sick,
                "raw_risk": raw_risk, "tableware": tableware, **info}

    @Tool(
        "life_food",
        brief_description="食物柜/做菜：定义食物配方、买、开封、取量、煮、吃",
        detailed_description=("【payload必看】list/defs 看 id 和单位。eat payload={'id':'food_1'}（不填 amount 按一份；"
                              "青菜单位是g，写 amount:1 只吃1克！）；"
                              "cook payload={'recipe_id':'tomato_egg_stirfry'}；即兴新菜必须 action='improvise'，"
                              "payload={'name':'番茄炒蛋','ingredients':[{'food_id':'tomato','amount':2},"
                              "{'food_id':'egg','amount':2}],'minutes':10}。"
                              "不要自编recipe_id，也不要把菜名当id；list结果每行会显示id；"
                              "pending_purchase 显示待取外卖/食堂单的到点/剩余分钟和 claim_payload"
                              "（同 payload 用 action=buy 领取）。"
                              "模型先 define_food 定义食物（口味/偏好/包装/保质期/开封后变质小时/单位包装量）；"
                              "define_recipe 定义配料→成品的配方；buy 需 via=canteen（在食堂 dining 场景）"
                              "或 via=takeout（外卖有等待）；到点后再用同 payload 领。cook 需 "
                              "recipe.minutes 时间（原料先扣），做完收菜，熟练度影响口味。"
                              "仅 improvise 等待中可用 cook_taste 尝味（火候/气味/味觉/口感/进度）、cook_add 补料；"
                               "improvise 可脱离菜谱即兴创作：name+ingredients 开火；带 based_on=原菜谱id 可做改版，"
                              "省略 ingredients 沿用原配方，新版记 based_on/version、原菜谱不变。趁等待把 "
                              "flavor_notes/flavor_profile 等分析再调一次记下，到点按预判收菜并"
                              "自动生成新菜谱，下次可 cook。熟练度按每道菜单独累积，总菜数只给每道菜"
                              "一点点加成。"
                              "recipe/improvise 可带 steps 多步工艺（≤8）："
                              "[{technique:'煎', food_id:'egg', minutes:3, note:'...'}, "
                              "{technique:'蒸', food_ids:['x'], minutes:5}, ...]；"
                              "technique 是自由文本不设枚举（蒸煮焖炸卤炖等，或世界观自创），"
                              "可多步、不同步做不同食材；techniques:['蒸','煮'] 也可作简写。"
                              "世界背景的「神器菜谱」同样只是 recipe+steps+tasting 数据，不写死。"
                              "然后 open/take（取部分）→eat。"
                              "麦麦看不到变质数字：inspect 只听看/闻/摸线索，taste 可先尝；包装保质期/赏味期不等于腐烂。"
                              "硬吃变质食物有 sickness_risk（可能生病）；eat 返回味道/偏好/包装/饱腹感；"
                              "eat payload 可带 tableware（默认按餐食记碗筷；可指定碗/盘子/锅/饭盒等，吃完要洗那个；"
                              "disposable 消耗一次性碗筷，none 免洗）；food_define 可带 self_heating:true 的自热食品"
                              "（自带一次性盒，默认 disposable、吃完丢掉）。"
                              "nutrition 可选：calories_kcal、protein_g、fat_g、saturated_fat_g、carb_g、sugar_g、"
                              "fiber_g、salt_mg、sodium_mg、potassium_mg、caffeine_mg、water_ml、omega3_g；"
                              "维生素 vitamin_a_ug/vitamin_c_mg/vitamin_d_ug/vitamin_e_mg/vitamin_k_ug/"
                              "vitamin_b1_mg/vitamin_b2_mg/niacin_mg/vitamin_b6_mg/folate_ug/vitamin_b12_ug；"
                              "矿物质 calcium_mg/iron_mg/zinc_mg/magnesium_mg/iodine_ug/selenium_ug/phosphorus_mg。"
                              "按食物常识/包装/查询估算，拿不准就留空，别硬编；glycemic_index、satiety_hours 也可选。"
                              "不依赖 world.enabled。payload 用 JSON 字符串。"),
        parameters={
            "action": {"type": "string", "required": True,
                       "description": "define_food / define_recipe / defs / list / inspect / open / "
                                      "seal / desiccant / store / unstore / sign / taste / spit / rinse / take / "
                                      "cook / improvise / eat / buy / discard / nutrition /（仅即兴）cook_taste / cook_add"},
            "payload": {"type": "string", "description": "JSON object，字段随 action"},
        },
    )
    async def tool_life_food(self, action: str = "list", payload: str = "",
                             **kwargs: Any) -> dict[str, Any]:
        del kwargs
        if not self.config.plugin.enabled:
            return {"success": False, "description": "disabled", "error": "麦麦琐事插件已停用。"}
        svc, err = self._service_or_error()
        if err:
            return err
        try:
            data = json.loads(payload or "{}")
            if not isinstance(data, dict):
                raise ValueError("bad_payload")
        except (ValueError, TypeError):
            return {"success": False, "description": "bad_payload", "error": "payload 要 JSON object。"}
        now = time.time()
        store = WorldStore(self._data_dir() / "world_state.json", now)
        temp, humidity = self._food_env(store, now)
        try:
            result = self._food_action(store, svc, (action or "list").strip().lower(), data,
                                       now, temp, humidity)
            return sanitize_food_for_tool(result)
        except KeyError as exc:
            return {"success": False, "description": "not_found", "error": f"没有：{exc}",
                    "hint": "list 的 foods[].id（如 food_1）给 eat；cook 用 recipe_id（recipes的id），"
                            "即兴新菜要用 action=improvise，ingredients的food_id用 food_defs id（tomato/egg）。"}
        except (ValueError, TypeError) as exc:
            msg = str(exc)
            if msg == "missing_ingredient":
                return {"success": False, "description": "food_error", "error": msg,
                        "hint": "食材不够或没买到：先 life_food action=list 看库存/待取外卖；"
                                "缺的用 action=buy payload={\"def_id\":\"…\",\"qty\":1,\"via\":\"takeout\"} 买，"
                                "或换一道现有食材能做的 recipe。"}
            if msg == "not_enough_food":
                return {"success": False, "description": "food_error", "error": msg,
                        "hint": "要吃的量超过剩余：先 life_food action=list 看 remaining，"
                                "把 payload.amount 改小或不填 amount 按一份吃。"}
            return {"success": False, "description": "food_error", "error": msg}
