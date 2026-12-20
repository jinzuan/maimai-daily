"""Timed world enter: trip time, skills, sweat and arrived info."""
from __future__ import annotations

import json
from typing import Any


def world_enter(plugin, store, svc, scene_id, payload, now_dt, now, hour):
    mode = "walk"
    if payload and payload.strip():
        opts = json.loads(payload or "{}")
        if not isinstance(opts, dict):
            raise ValueError("bad_payload")
        mode = str(opts.get("mode") or "walk").strip().lower()
    if mode not in ("walk", "run", "cycle"):
        raise ValueError("bad_travel_mode")
    sid = scene_id.strip()
    tr = store.travel_request(sid, now, mode)
    state = str(tr.get("state") or "")
    if state == "started":
        store.save()
        name = store.data["scenes"].get(sid, {}).get("name", sid)
        dist = tr.get("distance_m")
        dist_text = f"，约 {dist:.0f} 米" if dist is not None else ""
        content = (f"出发去{name}：{tr['mode_name']}约 {tr['minutes']} 分钟"
                   f"{dist_text}；到点后再 enter {sid} 到达。")
        return {"success": True, "description": "travel_started",
                "content": content, "travel": tr}
    if state == "traveling":
        return {"success": True, "description": "traveling",
                "content": f"还在路上，约 {tr['remaining_minutes']} 分钟后到；到了再 enter。",
                "travel": tr}
    if state == "busy":
        return {"success": False, "description": "travel_busy",
                "error": "还有一段路没走完，先到达那边再换目的地。", "travel": tr}
    sweat = None
    if state == "arrived":
        st = svc.engine.state
        cost = float(tr.get("energy_cost", 0.0) or 0.0)
        st.energy = max(0.0, min(1.0, round(float(st.energy) - cost, 3)))
        mode = str(tr.get("mode") or mode)
        mode_text = {"walk": "步行", "run": "跑步", "cycle": "骑行"}[mode]
        from maimai_daily.fitness import record_workout
        record_workout(st, mode_text, max(1, int(tr.get("minutes", 0) or 0)), now,
                       0.65 if mode == "run" else 0.45 if mode == "cycle" else 0.3)
        sweat = store.apply_sweat(max(1, int(tr.get("minutes", 0) or 0)),
                                  "exercise" if mode == "run" else "travel", now)
        svc.add_day_note(f"{mode_text}去了{store.data['scenes'][sid]['name']}，"
                         f"用了 {tr.get('minutes')} 分钟。", "world_travel")
    info = store.enter(sid, now, hour, now_dt.month, now_dt.day)
    store.save()
    svc.add_day_note(
        f"去了{info['scene']}（{info['time']}，{info['cleanliness_text']}，"
        f"在场{info['people']}人）。", "world_enter")
    names = "、".join(f"{o['name']}({o['id']})" for o in info["objects"])
    fest = f" 今天是{info['festival']}。" if info.get("festival") else ""
    path_text = " > ".join(info.get("path") or [info["scene"]])
    content = (f"{path_text} · {info['time']} · {info['cleanliness_text']} · "
               f"在场{info['people']}人 · {info['season']}季{fest} · {info['ambient']}；"
               f"物件：{names or '无'}")
    sensory = store.current_sensory(now, hour, svc.engine.state)
    if sensory.get("items"):
        content += "；此刻的感官：" + "；".join(
            x.get("text", "") for x in sensory["items"][:3])
    out = {"success": True, "description": "ok", "content": content,
           "sensory": sensory, **info}
    if state == "arrived":
        mt = {"walk": "走了", "run": "跑着", "cycle": "骑行"}[mode]
        out["content"] += f"；这一段{mt} {tr.get('minutes')} 分钟，身上有点热。"
        out["travel"] = tr
        out["sweat"] = sweat
    return out
