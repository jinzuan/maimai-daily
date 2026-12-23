"""v0.23 观察层四张表：天气、食谱、物件、商店（全部只读；同一 WorldStore 数据源）。"""
from __future__ import annotations

from typing import Any

from maimai_daily.world_pricing import dynamic_enabled, quote_price
from maimai_daily.timeutil import resolve_tz
from maimai_daily.world_condition import durability_text, dirty_public


def _weather_table(store: Any, world: dict[str, Any], now: float) -> dict[str, Any]:
    weather = store.data.get("weather") or {}
    fetched = float(weather.get("fetched_at") or 0) or 0.0
    fresh = bool(weather) and now - fetched < 3600
    return {
        "available": fresh,
        "stale": bool(weather) and not fresh,
        "kind": weather.get("kind") if fresh else None,
        "text": weather.get("text") if fresh else None,
        "temp_c": weather.get("temp_c") if fresh else None,
        "humidity": weather.get("humidity") if fresh else None,
        "source": weather.get("source") if fresh else world.get("temp_source"),
        "fetched_at": fetched if fresh else None,
        "ambient_temp_c": world.get("ambient_temp_c"),
        "temp_source": world.get("temp_source"),
    }


def _recipes_table(store: Any) -> dict[str, Any]:
    foods = store.data.get("foods") or {}
    rows: list[dict[str, Any]] = []
    for rid, recipe in (store.data.get("recipes") or {}).items():
        out_id = recipe.get("output_food_id")
        name = "" if not isinstance(foods.get(out_id), dict) else str(foods[out_id].get("name") or "")
        rows.append({"id": rid, "kind": "food", "name": recipe.get("name") or rid,
                     "minutes": recipe.get("minutes"), "tools": recipe.get("tool_types") or [],
                     "inputs": recipe.get("inputs") or [], "output": out_id,
                     "output_name": name})
    for rid, recipe in (store.data.get("craft_recipes") or {}).items():
        rows.append({"id": rid, "kind": "craft", "name": recipe.get("name") or rid,
                     "minutes": recipe.get("minutes"), "tools": recipe.get("tool_types") or [],
                     "inputs": recipe.get("inputs") or [], "output": recipe.get("output") or {}})
    return {"count": len(rows), "rows": rows}


def _objects_table(store: Any) -> dict[str, Any]:
    groups: list[dict[str, Any]] = []
    count = 0
    for sid, scene in (store.data.get("scenes") or {}).items():
        rows = []
        for oid, obj in (scene.get("objects") or {}).items():
            attrs = obj.get("attrs") or {}
            rows.append({"id": oid, "name": obj.get("name") or oid, "type": obj.get("type") or "",
                         "hint": obj.get("hint") or "",
                         "durability": attrs.get("durability"),
                         "contents": len(obj.get("contents") or [])})
            count += 1
        groups.append({"scene_id": sid, "scene": scene.get("name") or sid,
                       "path": store.location_path(sid), "objects": rows})
    return {"count": count, "scenes": groups}


def _condition_table(store: Any) -> dict[str, Any]:
    """只读耐久/脏污摘要（不调用会advance_dirty的dirty_ware_summary）。"""
    low = []
    total = 0
    for sid, scene in (store.data.get("scenes") or {}).items():
        for oid, obj in (scene.get("objects") or {}).items():
            try:
                dur = float((obj.get("attrs") or {}).get("durability", 1.0))
            except (TypeError, ValueError):
                dur = 1.0
            dur = max(0.0, min(1.0, dur))
            total += 1
            if dur < 0.65:
                low.append({"scene": scene.get("name") or sid, "id": oid,
                            "name": obj.get("name") or oid,
                            "durability": round(dur, 3),
                            "text": durability_text(dur)})
    dirty = []
    for rec in (store.data.get("dirty_ware") or {}).values():
        try:
            level = float(rec.get("dirt_level", 0.0))
        except (TypeError, ValueError):
            continue
        if level > 0.06:
            view = dirty_public(rec)
            view["dirt_level"] = round(level, 3)
            dirty.append(view)
    dirty.sort(key=lambda r: (0 if r.get("moldy") else 1, str(r.get("id") or "")))
    low.sort(key=lambda r: r["durability"])
    return {"object_count": total, "low_durability_count": len(low),
            "low_durability": low[:20], "dirty_ware_count": len(dirty),
            "dirty_ware": dirty[:20]}


def _shops_table(store: Any, now: float) -> dict[str, Any]:
    catalog = store.data.get("catalog") or {}
    shops: list[dict[str, Any]] = []
    count = 0
    for sid, scene in (store.data.get("scenes") or {}).items():
        if scene.get("kind") != "shop":
            continue
        items = []
        for cid, obj in (scene.get("objects") or {}).items():
            for item in obj.get("contents") or []:
                qty = int(item.get("qty", 1) or 0)
                if qty <= 0:
                    continue
                attrs = item.get("attrs") or {}
                price = attrs.get("price")
                source = "item"
                if price is None:
                    price = (catalog.get(item.get("type")) or {}).get("price_estimate", 0)
                    source = "catalog"
                key = str(item.get("type") or item.get("id") or "item")
                row = {"id": item.get("id"), "name": item.get("name") or item.get("id"),
                       "type": item.get("type") or "item", "price": float(price or 0),
                       "stock": qty, "container": cid, "price_source": source}
                quote = quote_price(store, key, float(price or 0), now, stock=qty)
                if quote.get("dynamic"):
                    row.update({"price": quote["price"], "base_price": quote["base_price"],
                                "price_factor": quote["price_factor"],
                                "price_reason": quote["price_reason"]})
                items.append(row)
        count += len(items)
        shops.append({"scene_id": sid, "name": scene.get("name") or sid,
                      "path": store.location_path(sid), "items": items,
                      "services": list((scene.get("services") or {}).values())})
    return {"count": len(shops), "item_count": count, "shops": shops}


def _courses_table(store: Any, state: Any, now: float, tz: Any = None) -> dict[str, Any]:
    if state is None:
        return {"available": False, "count": 0, "courses": [], "upcoming": [], "scholarships": []}
    from maimai_daily.courses import course_metrics, ensure_course_state, next_obligations
    from maimai_daily.income_sources import list_income_sources
    ensure_course_state(state)
    upcoming = next_obligations(state, now, tz=tz)
    rows = []
    for c in state.courses:
        cid = c.get("id")
        m = course_metrics(state, cid)
        weak_ids = set(m["weak_points"])
        weak = [{"id": n["id"], "title": n["title"]} for n in m["nodes"] if n["id"] in weak_ids]
        exams = [e for e in state.course_progress["exam_results"] if e.get("course_id") == cid]
        rows.append({"id": cid, "name": c.get("name", ""), "credits": c.get("credits"),
                     "teacher": c.get("teacher", ""), "completion": m["completion"],
                     "weighted_mastery": m["weighted_mastery"],
                     "covered_ratio": m["covered_ratio"], "review_ratio": m["review_ratio"],
                     "attendance": m["attendance"], "weak_points": weak,
                     "next_class": next((u for u in upcoming if u.get("course_id") == cid), None),
                     "exam_count": len(exams), "last_exam": exams[-1] if exams else None})
    try:
        income = list_income_sources(store, state, now, tz=tz)
    except (ValueError, TypeError, KeyError):
        income = []
    scholarships = [{"id": x.get("id"), "name": x.get("name"), "course_id": x.get("course_id"),
                     "eligible": x.get("eligible"), "claimed_this_period": x.get("claimed_this_period"),
                     "failed_requirements": x.get("failed_requirements", []),
                     "amount_min": x.get("amount_min"), "amount_max": x.get("amount_max"),
                     "success_chance": x.get("success_chance"), "period": x.get("period")}
                    for x in income if x.get("kind") == "scholarship" and x.get("course_id")]
    from maimai_daily.semester import semester_overview
    try:
        sem = semester_overview(state, now, tz=tz)
        semester_brief = {k: sem.get(k) for k in
                          ("phase", "current_week", "total_weeks", "credits_total")}
    except (ValueError, KeyError, TypeError):
        semester_brief = None
    return {"available": True, "count": len(rows), "courses": rows,
            "upcoming": upcoming[:12], "scholarships": scholarships,
            "semester": semester_brief}


def build_observation_tables(store: Any, world: dict[str, Any], now: float,
                             money: float | None = None,
                             state: Any = None, timezone: str = "") -> dict[str, Any]:
    """构建观察层四表；全部来自调用方已有的 WorldStore/snapshot（不读另源）。"""
    price_state = store.data.get("price_state") or {}
    history = list(price_state.get("history") or [])
    return {"generated_at": now,
            "weather": _weather_table(store, world, now),
            "recipes": _recipes_table(store),
            "objects": _objects_table(store),
            "condition": _condition_table(store),
            "shops": _shops_table(store, now),
            "pricing": {"enabled": dynamic_enabled(store), "history_count": len(history),
                        "history": history[-20:]},
             "economy": store.ledger_summary(now=now, days=30, money=money),
             "environment": world.get("environment"),
             "courses": _courses_table(store, state, now, tz=resolve_tz(timezone))}
