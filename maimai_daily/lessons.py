"""v0.25 课堂循环：上课行为 → 掌握度/弱项/出勤 + 既有 needs/hormones 小耦合。"""
from __future__ import annotations

from datetime import datetime
import math
import random
from typing import Any, Callable

from maimai_daily.cognition import cognitive_status
from maimai_daily.courses import (due_obligations, ensure_course_state, study_queue,
                                   trim_progress_logs)
from maimai_daily.hormones import bump_hormones
from maimai_daily.schedule import parse_clock
from maimai_daily.timeutil import local_dt

ATTENTION = {"focus": 1.0, "daydream": 0.25, "phone": 0.12, "sleep": 0.05}
PREREQ_MASTERY = 0.35
REVIEW_DAILY_MINUTES = 120.0
REVIEW_DAILY_COUNT = 8


def _bounded(state: Any, attr: str, delta: float) -> None:
    value = float(getattr(state, attr, 0.0)) + float(delta)
    setattr(state, attr, round(max(0.0, min(1.0, value)), 3))


def lesson_readiness(state: Any) -> float:
    cognition = float(cognitive_status(state).get("efficiency", 1.0) or 0.0)
    value = 0.5 + 0.3 * float(state.energy) + 0.15 * cognition - 0.25 * float(state.stress)
    if float(getattr(state, "satiety", 1.0)) < 0.3:
        value -= 0.08
    return round(max(0.15, min(1.0, value)), 3)


def _due_slot(state: Any, obligation_id: str, now: float,
              tz: Any = None) -> tuple[dict[str, Any], dict[str, Any]]:
    due = due_obligations(state, now, tz=tz)
    if obligation_id:
        due = [d for d in due if d.get("obligation_id") == obligation_id]
    if not due:
        raise ValueError("not_due")
    if len(due) > 1 and not obligation_id:
        raise ValueError("ambiguous_obligation")
    hit = due[0]
    ob = next((o for o in state.obligations if o.get("id") == hit.get("obligation_id")), None)
    if not isinstance(ob, dict):
        raise ValueError("missing_obligation")
    return hit, ob


def _day(now: float, tz: Any = None) -> str:
    return local_dt(now, tz).strftime("%Y-%m-%d")


def _course_of(state: Any, cid: str) -> dict[str, Any]:
    course = next((c for c in state.courses if c.get("id") == cid), None)
    if not isinstance(course, dict):
        raise ValueError("unknown_course")
    return course


def _track_key(ob: dict[str, Any]) -> str:
    if ob.get("kind") == "shift":
        return f"shift:{ob.get('id')}"
    return str(ob.get("course_id") or "")


def _nodes_for(course: dict[str, Any], slot: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    nodes = list(course.get("knowledge") or [])
    wanted = (slot or {}).get("node_ids") or []
    if wanted:
        chosen = [n for n in nodes if n.get("id") in wanted]
        if len(chosen) != len(set(wanted)):
            raise ValueError("unknown_node_ids")
        return chosen
    return nodes


def _mastery(cp: dict[str, Any], cid: str) -> dict[str, float]:
    row = cp["mastery"].setdefault(cid, {})
    return row


def _add_or_clear_weak(cp: dict[str, Any], cid: str, node: dict[str, Any], value: float) -> None:
    weak = cp["weak_points"].setdefault(cid, [])
    nid = node.get("id")
    if value < float(node.get("difficulty", 0.5)) * 0.6:
        if nid not in weak:
            weak.append(nid)
    elif nid in weak:
        weak.remove(nid)


def _phone_dopamine(state: Any, cp: dict[str, Any], cid: str, day: str) -> float:
    used = sum(1 for s in cp["sessions"] if s.get("date") == day and s.get("mode") == "phone"
               and s.get("status") == "attended")
    if used >= 3:
        return 0.0
    delta = (0.026, 0.015, 0.007)[used]
    bump_hormones(state, {"dopamine": delta})
    return delta


def _couple(state: Any, cp: dict[str, Any], cid: str, mode: str, minutes: float,
            readiness: float, understanding: float, now: float, day: str,
            rng: Callable[[], float], note: str) -> dict[str, Any]:
    hours = minutes / 60.0
    extra: dict[str, Any] = {}
    if mode == "focus":
        cost = min(0.10, 0.04 * hours)
        _bounded(state, "energy", -cost)
        _bounded(state, "stress", 0.008 * hours + (0.01 if understanding < 0.35 else 0.0))
        _bounded(state, "mood", 0.015 if understanding >= 0.5 else (-0.01 if understanding < 0.3 else 0.0))
        extra["energy_cost"] = round(cost, 4)
    elif mode == "phone":
        cost = 0.005 * hours
        _bounded(state, "energy", -cost)
        _bounded(state, "mood", 0.035)
        _bounded(state, "stress", 0.002 * hours)
        extra["energy_cost"] = round(cost, 4)
        extra["dopamine_delta"] = _phone_dopamine(state, cp, cid, day)
    elif mode == "daydream":
        cost = 0.005 * hours
        _bounded(state, "energy", -cost)
        _bounded(state, "mood", 0.005)
        _bounded(state, "stress", -0.002 * hours)
        extra["energy_cost"] = round(cost, 4)
        chance = max(0.05, min(0.18, 0.05 + 0.13 * (1.0 - readiness)))
        if rng() < chance:
            text = (note or "走神时忽然冒出一个和课业有关的小点子").strip()[:200]
            cp["inspirations"].append({"ts": now, "course_id": cid, "text": text})
            extra["inspiration"] = text
        extra["inspiration_chance"] = round(chance, 3)
    else:
        _bounded(state, "energy", min(0.03, 0.015 * hours))
        _bounded(state, "stress", -0.006 * hours)
        extra["energy_cost"] = round(-min(0.03, 0.015 * hours), 4)
    return extra


def _attend_shift(state: Any, cp: dict[str, Any], hit: dict[str, Any], ob: dict[str, Any],
                  mode: str, now: float, minutes: float, note: str,
                  rng: Callable[[], float] | None, tz: Any = None) -> dict[str, Any]:
    track = _track_key(ob)
    slot = ob["slots"][int(hit.get("slot_index", 0))]
    readiness = lesson_readiness(state)
    attention = ATTENTION[mode]
    understanding = round(attention * readiness, 3)
    extra = _couple(state, cp, track, mode, minutes, readiness, understanding, now,
                    _day(now, tz), rng or random.random, note)
    att = cp["attendance"].setdefault(track, {"attended": 0, "missed": 0, "skipped": 0})
    att["attended"] = int(att.get("attended", 0)) + 1
    session = {"id": f"ses_{len(cp['sessions']) + 1}",
               "slot_key": f"{ob['id']}:{_day(now, tz)}:{hit.get('slot_index', 0)}",
               "date": _day(now, tz), "course_id": "", "kind": "shift", "obligation_id": ob["id"],
               "slot_index": int(hit.get("slot_index", 0)),
               "slot": f"{slot.get('start')}-{slot.get('end')}", "status": "attended",
               "mode": mode, "minutes": round(minutes, 1), "readiness": readiness,
               "understanding": understanding, "note": str(note or "")[:200],
               "ts": now, **extra}
    cp["sessions"].append(session)
    return {"session": session, "gains": {}, "readiness": readiness,
            "weak_points": [], "extra": extra}


def attend_lesson(state: Any, obligation_id: str, mode: str, now: float,
                  minutes: float | None = None, note: str = "",
                  rng: Callable[[], float] | None = None, tz: Any = None) -> dict[str, Any]:
    """上一节课/班表：mode=focus/daydream/phone/sleep；同一 slot 同一天只记一次。"""
    cp = ensure_course_state(state)
    mode = str(mode or "").strip().lower()
    if mode not in ATTENTION:
        raise ValueError("bad_lesson_mode")
    hit, ob = _due_slot(state, obligation_id, now, tz=tz)
    idx = int(hit.get("slot_index", 0))
    slot = ob["slots"][idx]
    cid = str(ob.get("course_id") or "")
    begin, finish = parse_clock(slot.get("start")), parse_clock(slot.get("end"))
    duration = float(finish - begin)
    day_dt = local_dt(now, tz)
    cur_min = day_dt.hour * 60 + day_dt.minute
    remain = duration if cur_min < begin else max(1.0, float(finish - cur_min))
    if minutes is None:
        minutes = duration
    minutes = max(1.0, min(duration, remain, float(minutes)))
    slot_key = f"{ob['id']}:{_day(now, tz)}:{idx}"
    if any(s.get("slot_key") == slot_key for s in cp["sessions"]):
        raise ValueError("already_recorded")
    if ob.get("kind") == "shift":
        return _attend_shift(state, cp, hit, ob, mode, now, minutes, note, rng, tz=tz)
    course = _course_of(state, cid)
    readiness = lesson_readiness(state)
    attention = ATTENTION[mode]
    understanding = round(attention * readiness, 3)
    mastery = _mastery(cp, cid)
    nodes = _nodes_for(course, slot)
    prior = {n.get("id"): float(mastery.get(n.get("id"), 0.0))
             for n in course.get("knowledge", [])}
    gains = {}
    for node in nodes:
        nid = node.get("id")
        if any(prior.get(p, 0.0) < PREREQ_MASTERY for p in node.get("prereq") or []):
            gains[nid] = 0.0
            continue
        before = float(mastery.get(nid, 0.0))
        gain = 0.30 * (minutes / 60.0) * attention * readiness * (1.0 - before)
        after = round(min(1.0, before + gain), 4)
        mastery[nid] = after
        gains[nid] = round(after - before, 4)
        _add_or_clear_weak(cp, cid, node, after)
    extra = _couple(state, cp, cid, mode, minutes, readiness, understanding, now,
                    _day(now, tz), rng or random.random, note)
    att = cp["attendance"].setdefault(cid, {"attended": 0, "missed": 0, "skipped": 0})
    att["attended"] = int(att.get("attended", 0)) + 1
    session = {"id": f"ses_{len(cp['sessions']) + 1}", "slot_key": slot_key,
               "date": _day(now, tz), "course_id": cid, "obligation_id": ob["id"],
               "slot_index": idx, "slot": f"{slot.get('start')}-{slot.get('end')}",
               "status": "attended", "mode": mode, "minutes": round(minutes, 1),
               "readiness": readiness, "understanding": understanding,
               "mastery_gain": gains, "note": str(note or "")[:200], "ts": now, **extra}
    cp["sessions"].append(session)
    trim_progress_logs(cp)
    return {"session": session, "gains": gains, "readiness": readiness,
            "weak_points": list(cp["weak_points"].get(cid, [])), "extra": extra}


def skip_lesson(state: Any, obligation_id: str, now: float, missed: bool = False,
                note: str = "", tz: Any = None) -> dict[str, Any]:
    cp = ensure_course_state(state)
    hit, ob = _due_slot(state, obligation_id, now, tz=tz)
    idx = int(hit.get("slot_index", 0))
    slot = ob["slots"][idx]
    cid = str(ob.get("course_id") or "")
    track = _track_key(ob)
    minutes = float(parse_clock(slot.get("end")) - parse_clock(slot.get("start")))
    _bounded(state, "energy", min(0.02, 0.01 * minutes / 60.0))
    slot_key = f"{ob['id']}:{_day(now, tz)}:{idx}"
    if any(s.get("slot_key") == slot_key for s in cp["sessions"]):
        raise ValueError("already_recorded")
    att = cp["attendance"].setdefault(track, {"attended": 0, "missed": 0, "skipped": 0})
    status = "missed" if missed else "skipped"
    att[status] = int(att.get(status, 0)) + 1
    session = {"id": f"ses_{len(cp['sessions']) + 1}", "slot_key": slot_key,
               "date": _day(now, tz), "course_id": cid, "obligation_id": ob["id"],
               "slot_index": idx, "slot": f"{slot.get('start')}-{slot.get('end')}",
               "status": status, "mode": "skip",
               "minutes": minutes,
               "note": str(note or "")[:200], "ts": now}
    cp["sessions"].append(session)
    trim_progress_logs(cp)
    return {"session": session, "attendance": dict(att),
            "attendance_ratio": attendance_ratio(state, track)}


def attendance_ratio(state: Any, cid: str) -> float:
    cp = ensure_course_state(state)
    att = cp["attendance"].get(cid) or {}
    total = sum(int(att.get(k, 0)) for k in ("attended", "missed", "skipped"))
    return round(float(att.get("attended", 0)) / total, 3) if total else 0.0


def mark_missing_attendance(state: Any, now: float, tz: Any = None,
                            window_minutes: int = 240) -> list[dict[str, Any]]:
    """过点0–4h且无session的今日slot自动记missed；已attend/skip的slot不覆盖。"""
    cp = ensure_course_state(state)
    dt = local_dt(now, tz)
    day, weekday = dt.strftime("%Y-%m-%d"), dt.weekday()
    minute = dt.hour * 60 + dt.minute
    seen = {str(s.get("slot_key")) for s in cp["sessions"] if isinstance(s, dict)}
    out: list[dict[str, Any]] = []
    for ob in getattr(state, "obligations", []) or []:
        if not isinstance(ob, dict) or not ob.get("enabled", True):
            continue
        start, end = str(ob.get("term_start") or ""), str(ob.get("term_end") or "")
        if (start and day < start) or (end and day > end):
            continue
        for idx, slot in enumerate(ob.get("slots") or []):
            if int(slot.get("weekday", -1)) != weekday:
                continue
            try:
                begin, finish = parse_clock(slot.get("start")), parse_clock(slot.get("end"))
            except (TypeError, ValueError):
                continue
            if not (finish <= minute < finish + max(1, int(window_minutes))):
                continue
            key = f"{ob.get('id')}:{day}:{idx}"
            if key in seen:
                continue
            track = _track_key(ob)
            att = cp["attendance"].setdefault(track, {"attended": 0, "missed": 0, "skipped": 0})
            att["missed"] = int(att.get("missed", 0)) + 1
            session = {"id": f"ses_{len(cp['sessions']) + 1}", "slot_key": key,
                       "date": day, "course_id": str(ob.get("course_id") or ""),
                       "obligation_id": ob.get("id"), "slot_index": idx,
                       "slot": f"{slot.get('start')}-{slot.get('end')}",
                       "status": "missed", "mode": "auto_miss",
                       "minutes": float(finish - begin), "note": "过点未记录，自动记缺勤",
                       "ts": now}
            cp["sessions"].append(session)
            seen.add(key)
            out.append({"slot_key": key, "name": ob.get("name", ""),
                        "slot": session["slot"], "attendance": dict(att)})
    if out:
        trim_progress_logs(cp)
        for row in out:
            state.events.append({"ts": now, "kind": "attendance_auto_miss",
                                 "text": f"过点未记录，自动记缺勤：{row['name']} {row['slot']}"})
    return out


def review_lesson(state: Any, course_id: str, minutes: float, now: float,
                  node_id: str = "", attention: float = 0.8, tz: Any = None) -> dict[str, Any]:
    """补课/复习：只涨 mastery，不補 attendance；只取弱项队列首项，带预算。"""
    cp = ensure_course_state(state)
    course = _course_of(state, course_id)
    minutes = float(minutes)
    attention = float(attention)
    if not math.isfinite(minutes) or not math.isfinite(attention):
        raise ValueError("bad_review_number")
    minutes = max(5.0, min(180.0, minutes))
    attention = max(0.1, min(1.0, attention))
    nodes = _nodes_for(course)
    if node_id:
        nodes = [n for n in nodes if n.get("id") == node_id]
        if not nodes:
            raise ValueError("unknown_node")
    else:
        queue = study_queue(state, course_id, now, limit=1)
        if not queue:
            raise ValueError("nothing_to_review")
        nodes = [n for n in nodes if n.get("id") == queue[0]["node_id"]]
    today = _day(now, tz)
    today_rows = [r for r in cp["review_log"]
                  if r.get("course_id") == course_id and r.get("date") == today]
    used_today = sum(float(r.get("minutes", 0) or 0) for r in today_rows)
    if used_today + minutes > REVIEW_DAILY_MINUTES or len(today_rows) >= REVIEW_DAILY_COUNT:
        raise ValueError("review_daily_limit")
    mastery = _mastery(cp, course_id)
    node = nodes[0]
    if any(float(mastery.get(p, 0.0)) < PREREQ_MASTERY for p in node.get("prereq") or []):
        raise ValueError("prereq_not_met")
    gains = {}
    nid = node.get("id")
    before = float(mastery.get(nid, 0.0))
    same_day = sum(1 for r in today_rows if r.get("node_id") == nid)
    last = max((float(r.get("ts", 0)) for r in cp["review_log"]
                if r.get("course_id") == course_id and r.get("node_id") == nid), default=0.0)
    if same_day:
        factor = max(0.05, 0.4 ** same_day)
    elif last:
        factor = 0.7 if now - last < 24 * 3600 else 0.85
    else:
        factor = 1.0
    gain = 0.12 * (minutes / 30.0) * attention * (1.0 - before) * factor
    after = round(min(1.0, before + gain), 4)
    mastery[nid] = after
    gains[nid] = round(after - before, 4)
    _add_or_clear_weak(cp, course_id, node, after)
    cost = min(0.05, 0.01 * minutes / 30.0)
    _bounded(state, "energy", -cost)
    cp["review_log"].append({"ts": now, "date": today, "course_id": course_id,
                             "node_id": nid, "minutes": round(minutes, 1),
                             "attention": round(attention, 2), "before": before,
                             "after": after, "gain": gains[nid], "energy_cost": round(cost, 4),
                             "spacing_factor": factor})
    trim_progress_logs(cp)
    return {"course_id": course_id, "gains": gains, "weak_points":
            list(cp["weak_points"].get(course_id, [])), "reviewed": 1}
