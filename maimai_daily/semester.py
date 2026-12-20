"""v0.27 多课程/整学期只读模型：当前周、逐周课表、学分与课程摘要（不新存状态）。"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from maimai_daily.courses import course_metrics, ensure_course_state, next_obligations
from maimai_daily.timeutil import local_dt

MAX_WEEKS = 30


def _as_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def _terms(state: Any) -> tuple[date, date] | None:
    starts, ends = [], []
    for ob in getattr(state, "obligations", []) or []:
        if not isinstance(ob, dict):
            continue
        start, end = _as_date(ob.get("term_start")), _as_date(ob.get("term_end"))
        if start and end and start <= end:
            starts.append(start)
            ends.append(end)
    if not starts:
        return None
    return min(starts), max(ends)


def _class_row(ob: dict[str, Any], slot: dict[str, Any], day: date) -> dict[str, Any]:
    return {"date": day.isoformat(), "weekday": day.weekday(),
            "start": slot.get("start"), "end": slot.get("end"),
            "name": ob.get("name", ""), "obligation_id": ob.get("id"),
            "course_id": ob.get("course_id", ""), "kind": ob.get("kind", "course"),
            "location_id": slot.get("location_id", ""),
            "required": bool(ob.get("required", True))}


def semester_overview(state: Any, now: float, tz: Any = None) -> dict[str, Any]:
    ensure_course_state(state)
    dt = local_dt(now, tz)
    today = dt.date()
    term = _terms(state)
    courses = []
    upcoming = next_obligations(state, now, days=14, limit=20, tz=tz)
    for c in getattr(state, "courses", []) or []:
        cid = c.get("id")
        m = course_metrics(state, cid)
        exams = [e for e in state.course_progress["exam_results"] if e.get("course_id") == cid]
        courses.append({"id": cid, "name": c.get("name", ""), "credits": c.get("credits", 0),
                        "teacher": c.get("teacher", ""), "completion": m["completion"],
                        "weighted_mastery": m["weighted_mastery"],
                        "attendance": m["attendance"], "covered_ratio": m["covered_ratio"],
                        "review_ratio": m["review_ratio"], "weak_count": len(m["weak_points"]),
                        "exam_count": len(exams),
                        "next_class": next((u for u in upcoming
                                            if u.get("course_id") == cid), None)})
    credits = round(sum(float(c.get("credits") or 0) for c in getattr(state, "courses", [])), 1)
    if term is None:
        return {"date": today.isoformat(), "weekday": today.weekday(), "phase": "no_term",
                "current_week": None, "total_weeks": 0, "credits_total": credits,
                "course_count": len(courses), "courses": courses, "weeks": [],
                "upcoming": upcoming}
    start, end = term
    total_days = (end - start).days
    total_weeks = max(1, min(MAX_WEEKS, total_days // 7 + 1))
    weeks = [{"week": i + 1, "start": (start + timedelta(days=7 * i)).isoformat(),
              "end": (start + timedelta(days=min(total_days, 7 * i + 6))).isoformat(),
              "current": False, "classes": []} for i in range(total_weeks)]
    for ob in getattr(state, "obligations", []) or []:
        if not isinstance(ob, dict) or not ob.get("enabled", True):
            continue
        ob_start = _as_date(ob.get("term_start")) or start
        ob_end = _as_date(ob.get("term_end")) or end
        for slot in ob.get("slots") or []:
            try:
                weekday = int(slot.get("weekday", -1))
            except (TypeError, ValueError):
                continue
            day = start + timedelta(days=(weekday - start.weekday()) % 7)
            while day <= end:
                if ob_start <= day <= ob_end:
                    idx = (day - start).days // 7
                    if 0 <= idx < total_weeks:
                        weeks[idx]["classes"].append(_class_row(ob, slot, day))
                day += timedelta(days=7)
    for row in weeks:
        row["classes"].sort(key=lambda x: (x["date"], str(x.get("start") or ""), x["name"]))
    current_week = None
    if today < start:
        phase = "before"
    elif today > end:
        phase = "after"
    else:
        phase = "during"
        current_week = min(total_weeks, (today - start).days // 7 + 1)
        weeks[current_week - 1]["current"] = True
    return {"date": today.isoformat(), "weekday": today.weekday(), "phase": phase,
            "term_start": start.isoformat(), "term_end": end.isoformat(),
            "current_week": current_week, "total_weeks": total_weeks,
            "credits_total": credits, "course_count": len(courses), "courses": courses,
            "weeks": weeks, "upcoming": upcoming}
