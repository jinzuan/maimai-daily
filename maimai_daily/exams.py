"""v0.26 结课检验：可答题小卷，分数以 mastery；答对只加迁移小分/反馈弱项。"""
from __future__ import annotations

from typing import Any

from maimai_daily.courses import course_metrics, ensure_course_state

TRANSFER_RATIO = 0.12


def _course(state: Any, cid: str) -> dict[str, Any]:
    course = next((c for c in state.courses if c.get("id") == cid), None)
    if not isinstance(course, dict):
        raise ValueError("unknown_course")
    return course


def _main_questions(course: dict[str, Any], metrics: dict[str, Any]) -> list[dict[str, Any]]:
    covered = {n["id"] for n in metrics.get("nodes", []) if n.get("covered")}
    out = []
    for node in course.get("knowledge", []):
        if node.get("id") not in covered:
            continue
        for q in node.get("quiz") or []:
            out.append({**q, "node_id": node.get("id")})
    return out


def _public(q: dict[str, Any]) -> dict[str, Any]:
    return {"id": q["id"], "node_id": q.get("node_id"), "prompt": q["prompt"],
            "options": list(q["options"])}


def exam_blueprint(state: Any, cid: str) -> dict[str, Any]:
    m = course_metrics(state, cid)
    course = _course(state, cid)
    mains = _main_questions(course, m)
    transfer = course.get("transfer_quiz")
    transfer_public = None
    if transfer:
        transfer_public = {"id": transfer["id"], "prompt": transfer["prompt"],
                           "options": list(transfer["options"])}
    return {"course_id": cid, "name": m["name"], "completion": m["completion"],
            "weighted_mastery": m["weighted_mastery"], "covered_ratio": m["covered_ratio"],
            "review_ratio": m["review_ratio"], "transfer_ratio": TRANSFER_RATIO,
            "transfer_questions": 1 if transfer else 0,
            "scope": [{"node_id": n.get("id"), "title": n.get("title", ""),
                       "weight": n.get("weight", 1)} for n in course.get("knowledge", [])],
            "questions": [_public(q) for q in mains], "transfer_question": transfer_public,
            "note": "主体题从已覆盖节点出；另1道迁移题只加小分、发现差距；"
                    "分数主体仍按 mastery 估算，模型会答不等于角色会。"}


def record_exam(state: Any, cid: str, now: float, answers: dict[str, int] | None = None,
                note: str = "") -> dict[str, Any]:
    cp = ensure_course_state(state)
    m = course_metrics(state, cid)
    course = _course(state, cid)
    mains = _main_questions(course, m)
    transfer = course.get("transfer_quiz")
    all_questions = mains + ([transfer] if transfer else [])
    if not all_questions:
        raise ValueError("exam_has_no_questions")
    if not isinstance(answers, dict):
        raise ValueError("answers_required")
    ids = {q["id"] for q in all_questions}
    if set(answers) - ids:
        raise ValueError("unknown_question")
    if ids - set(answers):
        raise ValueError("missing_answers")
    chosen: dict[str, int] = {}
    for q in all_questions:
        answer = answers[q["id"]]
        if type(answer) is not int or not 0 <= answer < len(q["options"]):
            raise ValueError("bad_answer")
        chosen[q["id"]] = answer
    main_correct = 0
    missed = []
    results = []
    for q in mains:
        ok = chosen[q["id"]] == q["answer_index"]
        if ok:
            main_correct += 1
        else:
            missed.append(q["id"])
        results.append({"id": q["id"], "node_id": q.get("node_id"), "correct": ok,
                        "answer_index": q["answer_index"],
                        "explanation": q.get("explanation", "")})
    transfer_correct = bool(transfer and chosen[transfer["id"]] == transfer["answer_index"])
    bonus = 0.0
    if transfer_correct:
        bonus = round(8.0 * max(0.0, min(1.0, (m["weighted_mastery"] - 0.4) / 0.4)), 1)
    score = round(min(100.0, 100.0 * m["weighted_mastery"] + bonus), 1)
    mastery = cp["mastery"].setdefault(cid, {})
    weak = cp["weak_points"].setdefault(cid, [])
    for node in course.get("knowledge", []):
        nid = node.get("id")
        if float(mastery.get(nid, 0.0)) < float(node.get("difficulty", 0.5)) * 0.6:
            if nid not in weak:
                weak.append(nid)
    for q in mains:
        if not chosen[q["id"]] == q["answer_index"] and q.get("node_id") not in weak:
            weak.append(q.get("node_id"))
    rec = {"id": f"exam_{len(cp['exam_results']) + 1}", "ts": now, "course_id": cid,
           "score": score, "weighted_mastery": m["weighted_mastery"],
           "completion": m["completion"], "main_correct": main_correct,
           "main_total": len(mains), "transfer_correct": transfer_correct,
           "transfer_bonus": bonus, "passed": score >= 60.0,
           "missed_question_ids": missed, "question_results": results,
           "note": str(note or "")[:200]}
    cp["exam_results"].append(rec)
    return {"exam": rec, "metrics": m, "weak_points": list(weak)}
