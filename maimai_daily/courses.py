"""v0.25 外部日程/课程底座：obligations/courses 校验、upsert、到期查询（纯函数）。"""
from __future__ import annotations

from datetime import datetime, time as dt_time, timedelta
import math
import re
from typing import Any

from .schedule import parse_clock, parse_weekday
from .timeutil import local_dt

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,31}$")
MAX_COURSES = 12
MAX_KNOWLEDGE = 24
MAX_OBLIGATIONS = 24
MAX_SLOTS = 12
LOG_LIMITS = {"sessions": 1000, "review_log": 1000, "exam_results": 200, "inspirations": 300}
PROGRESS_KEYS = ("mastery", "sessions", "weak_points", "review_log", "inspirations",
                 "exam_results", "attendance")


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _clamp(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    if not math.isfinite(number):
        number = default
    return round(max(low, min(high, number)), 3)


def _date_text(value: Any) -> str:
    if value in (None, ""):
        return ""
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ValueError("bad_date")


def ensure_course_state(state: Any) -> dict[str, Any]:
    if not isinstance(getattr(state, "obligations", None), list):
        state.obligations = []
    if not isinstance(getattr(state, "courses", None), list):
        state.courses = []
    progress = getattr(state, "course_progress", None)
    if not isinstance(progress, dict):
        progress = {}
    defaults = {"mastery": {}, "sessions": [], "weak_points": {}, "review_log": [],
                "inspirations": [], "exam_results": [], "attendance": {}}
    for key in PROGRESS_KEYS:
        if not isinstance(progress.get(key), type(defaults[key])):
            progress[key] = defaults[key]
    state.course_progress = progress
    trim_progress_logs(progress)
    return progress


def trim_progress_logs(progress: dict[str, Any]) -> None:
    for key, limit in LOG_LIMITS.items():
        value = progress.get(key)
        if isinstance(value, list) and len(value) > limit:
            del value[:-limit]


def _check_acyclic(knowledge: list[dict[str, Any]]) -> None:
    graph = {n["id"]: list(n.get("prereq") or []) for n in knowledge}
    mark: dict[str, int] = {}

    def visit(node_id: str) -> None:
        if mark.get(node_id) == 1:
            raise ValueError("knowledge_cycle")
        if mark.get(node_id) == 2:
            return
        mark[node_id] = 1
        for need in graph.get(node_id, []):
            visit(need)
        mark[node_id] = 2

    for nid in graph:
        visit(nid)


def _normalize_question(raw: Any, default_id: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("bad_quiz_question")
    qid = _text(raw.get("id") or default_id, 32)
    prompt = _text(raw.get("prompt"), 300)
    options = raw.get("options")
    if not ID_RE.fullmatch(qid) or not prompt:
        raise ValueError("bad_quiz_question")
    if not isinstance(options, list) or not 2 <= len(options) <= 6:
        raise ValueError("bad_quiz_options")
    cleaned = [_text(x, 200) for x in options]
    if all(cleaned) and len(set(cleaned)) == len(cleaned):
        pass
    else:
        raise ValueError("bad_quiz_options")
    answer = raw.get("answer_index")
    if type(answer) is not int or not 0 <= answer < len(cleaned):
        raise ValueError("bad_quiz_answer")
    return {"id": qid, "prompt": prompt, "options": cleaned, "answer_index": answer,
            "explanation": _text(raw.get("explanation"), 300)}


def normalize_course(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("bad_course")
    cid = _text(raw.get("id"), 32)
    if not ID_RE.fullmatch(cid):
        raise ValueError("bad_course_id")
    name = _text(raw.get("name"), 60)
    if not name:
        raise ValueError("course_name_required")
    nodes = raw.get("knowledge") or []
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= MAX_KNOWLEDGE:
        raise ValueError("bad_knowledge")
    knowledge: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            raise ValueError("bad_knowledge_node")
        kid = _text(node.get("id") or f"k{i + 1}", 32)
        if not ID_RE.fullmatch(kid) or kid in seen:
            raise ValueError("bad_knowledge_id")
        seen.add(kid)
        try:
            weight = float(node.get("weight", 1.0))
        except (TypeError, ValueError):
            raise ValueError("bad_knowledge_weight")
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError("bad_knowledge_weight")
        prereq = node.get("prereq") or []
        if not isinstance(prereq, list):
            raise ValueError("bad_prereq")
        quiz_raw = node.get("quiz") or []
        if not isinstance(quiz_raw, list) or len(quiz_raw) > 4:
            raise ValueError("bad_quiz")
        quiz = [_normalize_question(q, f"{kid}_q{i + 1}") for i, q in enumerate(quiz_raw)]
        knowledge.append({
            "id": kid, "title": _text(node.get("title") or kid, 60),
            "weight": weight, "difficulty": _clamp(node.get("difficulty", 0.5), 0.1, 1.0, 0.5),
            "prereq": [str(p) for p in prereq], "quiz": quiz})
    total_weight = sum(k["weight"] for k in knowledge)
    for node in knowledge:
        node["weight"] = round(node["weight"] / total_weight, 4)
    for node in knowledge:
        if node["id"] in node["prereq"]:
            raise ValueError("bad_prereq")
        for need in node["prereq"]:
            if need not in seen:
                raise ValueError("bad_prereq")
    _check_acyclic(knowledge)
    quiz_ids = [q["id"] for n in knowledge for q in n.get("quiz") or []]
    if len(quiz_ids) != len(set(quiz_ids)):
        raise ValueError("duplicate_quiz_id")
    transfer = raw.get("transfer_quiz")
    transfer_quiz = _normalize_question(transfer, f"{cid}_x1") if transfer else None
    if transfer_quiz and transfer_quiz["id"] in quiz_ids:
        raise ValueError("duplicate_quiz_id")
    return {"id": cid, "name": name, "credits": _clamp(raw.get("credits", 2.0), 0.5, 6.0, 2.0),
            "difficulty": _clamp(raw.get("difficulty", 0.5), 0.1, 1.0, 0.5),
            "teacher": _text(raw.get("teacher"), 40), "knowledge": knowledge,
            "transfer_quiz": transfer_quiz}


def upsert_course(state: Any, raw: dict[str, Any]) -> dict[str, Any]:
    progress = ensure_course_state(state)
    course = normalize_course(raw)
    cid = course["id"]
    new_ids = {n["id"] for n in course["knowledge"]}
    existing = next((i for i, c in enumerate(state.courses) if c.get("id") == cid), None)
    if existing is None and len(state.courses) >= MAX_COURSES:
        raise ValueError("too_many_courses")
    if existing is None:
        state.courses.append(course)
    else:
        for ob in state.obligations:
            if ob.get("course_id") != cid:
                continue
            for slot in ob.get("slots") or []:
                if any(x not in new_ids for x in slot.get("node_ids") or []):
                    raise ValueError("obligation_uses_removed_node")
        state.courses[existing] = course
    nodes = progress["mastery"].setdefault(cid, {})
    for old in list(nodes):
        if old not in new_ids:
            nodes.pop(old, None)
    for nid in new_ids:
        nodes.setdefault(nid, 0.0)
    progress["weak_points"][cid] = [x for x in progress["weak_points"].get(cid, []) if x in new_ids]
    progress["review_log"] = [r for r in progress["review_log"]
                              if not (r.get("course_id") == cid
                                      and r.get("node_id") not in new_ids)]
    return course


def normalize_obligation(raw: dict[str, Any], state: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("bad_obligation")
    oid = _text(raw.get("id"), 32)
    if not ID_RE.fullmatch(oid):
        raise ValueError("bad_obligation_id")
    kind = str(raw.get("kind") or "course").strip().lower()
    if kind not in ("course", "shift"):
        raise ValueError("bad_obligation_kind")
    course_id = _text(raw.get("course_id"), 32)
    course = next((c for c in getattr(state, "courses", []) if c.get("id") == course_id), None)
    if kind == "course" and course is None:
        raise ValueError("unknown_course")
    name = _text(raw.get("name") or (course or {}).get("name"), 60)
    if not name:
        raise ValueError("obligation_name_required")
    slots = raw.get("slots") or []
    if not isinstance(slots, list) or not 1 <= len(slots) <= MAX_SLOTS:
        raise ValueError("bad_obligation_slots")
    clean_slots = []
    for slot in slots:
        if not isinstance(slot, dict):
            raise ValueError("bad_slot")
        wd = parse_weekday(slot.get("weekday"))
        begin = parse_clock(slot.get("start"))
        finish = parse_clock(slot.get("end"))
        if begin >= finish:
            raise ValueError("bad_slot_time")
        node_ids = slot.get("node_ids") or []
        if not isinstance(node_ids, list):
            raise ValueError("bad_node_ids")
        clean_slots.append({"weekday": wd, "start": f"{begin // 60:02d}:{begin % 60:02d}",
                            "end": f"{finish // 60:02d}:{finish % 60:02d}",
                            "location_id": _text(slot.get("location_id"), 40),
                            "node_ids": [str(x) for x in node_ids]})
    if kind == "course":
        known = {n.get("id") for n in (course or {}).get("knowledge", [])}
        for slot in clean_slots:
            ids = slot["node_ids"]
            if any(x not in known for x in ids):
                raise ValueError("unknown_node_ids")
            slot["node_ids"] = list(dict.fromkeys(ids))
    else:
        for slot in clean_slots:
            slot["node_ids"] = []
    term_start = _date_text(raw.get("term_start"))
    term_end = _date_text(raw.get("term_end"))
    if term_start and term_end and term_start > term_end:
        raise ValueError("bad_term")
    if kind == "shift":
        course_id = ""
    return {"id": oid, "kind": kind, "name": name, "course_id": course_id,
            "source": _text(raw.get("source") or "persona_fit", 32),
            "enabled": bool(raw.get("enabled", True)), "term_start": term_start,
            "term_end": term_end, "slots": clean_slots,
            "required": bool(raw.get("required", True)),
            "attendance_min": _clamp(raw.get("attendance_min", 0.75), 0.5, 0.95, 0.75)}


def upsert_obligation(state: Any, raw: dict[str, Any]) -> dict[str, Any]:
    ensure_course_state(state)
    if not isinstance(raw, dict):
        raise ValueError("bad_obligation")
    if not _text(raw.get("id"), 32):
        used = {str(o.get("id") or "") for o in state.obligations}
        n = len(state.obligations) + 1
        while f"ob_{n}" in used:
            n += 1
        raw = {**raw, "id": f"ob_{n}"}
    existing = next((i for i, o in enumerate(state.obligations) if o.get("id") == raw.get("id")),
                    None)
    if existing is None and len(state.obligations) >= MAX_OBLIGATIONS:
        raise ValueError("too_many_obligations")
    obligation = normalize_obligation(raw, state)
    if existing is None:
        state.obligations.append(obligation)
    else:
        state.obligations[existing] = obligation
    state.obligations.sort(key=lambda o: (int(o["slots"][0]["weekday"]), o["slots"][0]["start"]))
    return obligation


def _applies(ob: dict[str, Any], day: str) -> bool:
    if not ob.get("enabled", True):
        return False
    start = ob.get("term_start") or ""
    end = ob.get("term_end") or ""
    return (not start or day >= start) and (not end or day <= end)


def due_obligations(state: Any, now: float, lead_minutes: int = 10,
                    tz: Any = None) -> list[dict[str, Any]]:
    """提前 lead 分钟到课/班窗口内的 obligations；只读，不选行为不扣分。"""
    dt = local_dt(now, tz)
    day = dt.strftime("%Y-%m-%d")
    weekday = dt.weekday()
    minute = dt.hour * 60 + dt.minute
    out = []
    for ob in getattr(state, "obligations", []) or []:
        if not isinstance(ob, dict) or not _applies(ob, day):
            continue
        for idx, slot in enumerate(ob.get("slots") or []):
            if int(slot.get("weekday", -1)) != weekday:
                continue
            try:
                begin = parse_clock(slot.get("start"))
                finish = parse_clock(slot.get("end"))
            except (ValueError, TypeError):
                continue
            if begin - lead_minutes <= minute < finish:
                out.append({"key": f"{ob.get('id')}:{day}:{idx}", "slot_index": idx,
                            "obligation_id": ob.get("id"), "course_id": ob.get("course_id", ""),
                            "name": ob.get("name", ""), "start": slot.get("start"),
                            "end": slot.get("end"), "location_id": slot.get("location_id", ""),
                            "required": bool(ob.get("required", True)),
                            "status": "in_session" if minute >= begin else "starting",
                            "minutes_to_start": max(0, begin - minute),
                            "minutes_left": max(0, finish - minute)})
    return out


def today_obligations(state: Any, now: float, tz: Any = None) -> list[dict[str, Any]]:
    """今天的全部外部日程槽位（排序，只读）。"""
    dt = local_dt(now, tz)
    day = dt.strftime("%Y-%m-%d")
    weekday = dt.weekday()
    rows = []
    for ob in getattr(state, "obligations", []) or []:
        if not isinstance(ob, dict) or not _applies(ob, day):
            continue
        for slot in ob.get("slots") or []:
            if int(slot.get("weekday", -1)) == weekday:
                rows.append({"id": ob.get("id"), "name": ob.get("name", ""),
                             "course_id": ob.get("course_id", ""), **slot})
    return sorted(rows, key=lambda r: r.get("start", ""))


def next_obligations(state: Any, now: float, days: int = 14,
                     limit: int = 20, tz: Any = None) -> list[dict[str, Any]]:
    base = local_dt(now, tz)
    out = []
    for ob in getattr(state, "obligations", []) or []:
        if not isinstance(ob, dict):
            continue
        for slot in ob.get("slots") or []:
            try:
                begin, finish = parse_clock(slot.get("start")), parse_clock(slot.get("end"))
                weekday = int(slot.get("weekday", -1))
            except (ValueError, TypeError):
                continue
            for offset in range(max(0, min(int(days), 35)) + 1):
                day = base.date() + timedelta(days=offset)
                if day.weekday() != weekday or not _applies(ob, day.isoformat()):
                    continue
                at = datetime.combine(day, dt_time(begin // 60, begin % 60),
                                      tzinfo=base.tzinfo).timestamp()
                if at <= now:
                    continue
                out.append({"at": at, "date": day.isoformat(), "obligation_id": ob.get("id"),
                            "course_id": ob.get("course_id", ""), "name": ob.get("name", ""),
                            "start": slot.get("start"), "end": slot.get("end"),
                            "location_id": slot.get("location_id", ""),
                            "required": bool(ob.get("required", True))})
                break
    return sorted(out, key=lambda r: r["at"])[:max(1, int(limit))]


def remove_obligation(state: Any, oid: str) -> bool:
    before = len(getattr(state, "obligations", []) or [])
    state.obligations = [o for o in (getattr(state, "obligations", []) or [])
                         if o.get("id") != oid]
    return len(state.obligations) != before


def remove_course(state: Any, cid: str) -> bool:
    ensure_course_state(state)
    before = len(state.courses)
    state.courses = [c for c in state.courses if c.get("id") != cid]
    state.obligations = [o for o in state.obligations if o.get("course_id") != cid]
    progress = state.course_progress
    for key in ("mastery", "weak_points", "attendance"):
        progress[key].pop(cid, None)
    for key in ("review_log", "exam_results", "sessions", "inspirations"):
        progress[key] = [r for r in progress[key] if r.get("course_id") != cid]
    return len(state.courses) != before


def course_metrics(state: Any, cid: str) -> dict[str, Any]:
    """实质完课率：.55*加权mastery + .25*covered权重 + .20*review权重（均 0..1）。"""
    progress = ensure_course_state(state)
    course = next((c for c in state.courses if c.get("id") == cid), None)
    if not isinstance(course, dict):
        raise ValueError("unknown_course")
    nodes = list(course.get("knowledge") or [])
    mastery = progress["mastery"].get(cid) or {}
    total_weight = sum(float(n.get("weight") or 0.0) for n in nodes) or 1.0
    covered = sum(float(n.get("weight") or 0.0) for n in nodes
                  if float(mastery.get(n.get("id"), 0.0)) >= 0.6)
    reviewed_ids = {r.get("node_id") for r in progress["review_log"]
                    if r.get("course_id") == cid}
    reviewed = sum(float(n.get("weight") or 0.0) for n in nodes if n.get("id") in reviewed_ids)
    weighted = sum(float(n.get("weight") or 0.0) * float(mastery.get(n.get("id"), 0.0))
                   for n in nodes) / total_weight
    covered_ratio = covered / total_weight
    review_ratio = reviewed / total_weight
    completion = max(0.0, min(1.0, 0.55 * weighted + 0.25 * covered_ratio
                                + 0.20 * review_ratio))
    att = progress["attendance"].get(cid) or {}
    total_att = sum(int(att.get(k, 0)) for k in ("attended", "missed", "skipped"))
    attendance = (float(att.get("attended", 0)) / total_att) if total_att else 0.0
    mins = [float(o.get("attendance_min", 0.75))
            for o in getattr(state, "obligations", [])
            if o.get("course_id") == cid and o.get("enabled", True)]
    attendance_min = min(mins) if mins else 0.75
    node_rows = [{"id": n.get("id"), "title": n.get("title", ""),
                  "weight": round(float(n.get("weight") or 0.0), 4),
                  "difficulty": float(n.get("difficulty", 0.5)),
                  "mastery": round(float(mastery.get(n.get("id"), 0.0)), 4),
                  "covered": float(mastery.get(n.get("id"), 0.0)) >= 0.6,
                  "reviewed": n.get("id") in reviewed_ids} for n in nodes]
    return {"course_id": cid, "name": course.get("name", ""), "credits": course.get("credits"),
            "weighted_mastery": round(weighted, 4), "completion": round(completion, 4),
            "covered_ratio": round(covered_ratio, 4), "review_ratio": round(review_ratio, 4),
            "attendance": round(attendance, 4), "attendance_min": round(attendance_min, 3),
            "attendance_ok": attendance >= attendance_min, "weak_points":
            list(progress["weak_points"].get(cid, [])), "nodes": node_rows}


def study_queue(state: Any, course_id: str = "", now: float | None = None,
                limit: int = 5) -> list[dict[str, Any]]:
    """只读学习队列：weak→未覆盖→review，前置未满足的节点不排。"""
    progress = ensure_course_state(state)
    courses = list(state.courses)
    if course_id:
        courses = [c for c in courses if c.get("id") == course_id]
        if not courses:
            raise ValueError("unknown_course")
    rows = []
    for course in courses:
        cid = course.get("id")
        mastery = progress["mastery"].get(cid) or {}
        weak = set(progress["weak_points"].get(cid, []))
        last_by: dict[str, float] = {}
        for r in progress["review_log"]:
            if r.get("course_id") != cid:
                continue
            nid = r.get("node_id")
            last_by[nid] = max(last_by.get(nid, 0.0), float(r.get("ts", 0) or 0))
        for node in course.get("knowledge", []):
            nid = node.get("id")
            try:
                m = float(mastery.get(nid, 0.0))
            except (TypeError, ValueError):
                m = 0.0
            m = max(0.0, min(1.0, m))
            if m >= 1.0:
                continue
            if any(float(mastery.get(p, 0.0)) < 0.35 for p in node.get("prereq") or []):
                continue
            reason = "weak" if nid in weak else ("uncovered" if m < 0.6 else "review")
            last = float(last_by.get(nid, 0.0))
            recent = bool(now is not None and last and now - last < 12 * 3600)
            base = {"weak": 3.0, "uncovered": 1.5, "review": 0.8}[reason]
            score = base * float(node.get("weight", 0.0)) * (1.0 - m) * (0.5 if recent else 1.0)
            rows.append({"course_id": cid, "node_id": nid, "title": node.get("title", ""),
                         "weight": node.get("weight", 0), "mastery": round(m, 4),
                         "difficulty": node.get("difficulty", 0.5), "reason": reason,
                         "priority": round(score, 4), "last_reviewed_at": last or None,
                         "recently_reviewed": recent})
    rows.sort(key=lambda r: (-r["priority"], r["mastery"], str(r["node_id"])))
    return rows[:max(1, min(20, int(limit)))]
