"""v0.25 课程/课堂工具 mixin（从 tools_life.py 拆出，控制文件行数）。"""
from __future__ import annotations

import json
import time
from typing import Any

from maibot_sdk import Tool

from maimai_daily.courses import (course_metrics, due_obligations, ensure_course_state,
                                  remove_course, remove_obligation, today_obligations,
                                  upsert_course, upsert_obligation)
from maimai_daily.exams import exam_blueprint, record_exam
from maimai_daily.lessons import attend_lesson, review_lesson, skip_lesson
from maimai_daily.semester import semester_overview
from maimai_daily.timeutil import owner_tz


class CourseToolsMixin:
    @Tool(
        "life_course",
        brief_description="外部日程与课程底座：查看/录入课程和课表（不覆盖自由计划）",
        detailed_description=(
            "外部日程是学校/别人给的课表，不是自己的自由 life_schedule。"
            "action=list 看课程、obligations、今日课、即将到期和完课率/掌握度 metrics。"
            "action=semester 看整学期：当前周/phase、逐周课表、学分、全部课程进度和 next_class。"
            "add_course 的 payload JSON: {id,name,credits,difficulty,teacher,"
            "knowledge:[{id,title,weight,difficulty,prereq}]}。"
            "add_obligation: {id?,kind:course|shift,course_id,name?,term_start?,term_end?,"
            "slots:[{weekday:0-6,start,end,location_id}],attendance_min,required}；weekday 0=周一。"
            "remove_course/remove_obligation 用 payload {id}。"
            "overview 同 list；exam_blueprint{id?} 出结课蓝图与题面（无答案）；"
            "exam_record{course_id,answers:{qid:选项下标},note?} 后端判分，按既有 mastery 记分，不改 mastery。"
        ),
        parameters={
            "action": {"type": "string", "required": True,
                       "description": "list / overview / add_course / add_obligation / remove_course / "
                                      "remove_obligation / exam_blueprint / exam_record / semester"},
            "payload": {"type": "string", "description": "JSON object；add/remove 需要"},
        },
    )
    async def tool_life_course(self, action: str = "list", payload: str = "",
                               **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        st = svc.engine.state
        a = (action or "list").strip().lower()
        try:
            data = json.loads(payload or "{}")
        except (ValueError, TypeError):
            return {"success": False, "description": "bad_payload",
                    "error": "payload 要 JSON object。"}
        if a == "semester":
            ensure_course_state(st)
            out = semester_overview(st, time.time(), tz=owner_tz(self))
            if out.get("current_week"):
                head = f"第 {out['current_week']}/{out['total_weeks']} 周"
            else:
                head = {"before": "学期未开始", "after": "学期已结束"}.get(out["phase"], "暂无排课")
            return {"success": True, "description": "ok",
                    "content": f"{head}，{out['course_count']} 门课，{out['credits_total']} 学分。",
                    **out}
        if not isinstance(data, dict):
            return {"success": False, "description": "bad_payload",
                    "error": "payload 要 JSON object。"}
        if a in ("list", "overview"):
            ensure_course_state(st)
            now = time.time()
            tz = owner_tz(self)
            metrics = [course_metrics(st, c.get("id")) for c in st.courses]
            return {"success": True, "description": "ok",
                    "content": f"课程 {len(st.courses)} 门，外部日程 {len(st.obligations)} 条。",
                    "courses": st.courses, "obligations": st.obligations,
                    "course_progress": st.course_progress,
                    "metrics": metrics,
                    "today": today_obligations(st, now, tz=tz),
                    "due": due_obligations(st, now, tz=tz)}
        try:
            if a == "add_course":
                info = upsert_course(st, data)
                svc.save()
                return {"success": True, "description": "ok",
                        "content": f"已录入课程：{info['name']}（{len(info['knowledge'])} 个知识点）。",
                        "course": info}
            if a == "add_obligation":
                info = upsert_obligation(st, data)
                svc.save()
                return {"success": True, "description": "ok",
                        "content": f"已录入外部日程：{info['name']}。", "obligation": info}
            if a == "exam_blueprint":
                info = exam_blueprint(st, str(data.get("course_id") or data.get("id") or ""))
                return {"success": True, "description": "ok",
                        "content": "结课检验蓝图（按 mastery 估分，迁移题只加小分）。", **info}
            if a == "exam_record":
                out = record_exam(st, str(data.get("course_id") or data.get("id") or ""),
                                  time.time(), data.get("answers"), str(data.get("note") or ""))
                svc.save()
                return {"success": True, "description": "ok",
                        "content": f"结课检验 {out['exam']['score']} 分，"
                                   f"完课率 {out['exam']['completion']:.0%}。", **out}
            if a == "remove_course":
                ok = remove_course(st, str(data.get("id") or ""))
            elif a == "remove_obligation":
                ok = remove_obligation(st, str(data.get("id") or ""))
            else:
                return {"success": False, "description": "bad_action",
                        "error": "action 只支持 list/semester/add_course/add_obligation/"
                                 "remove_course/remove_obligation。"}
            if not ok:
                return {"success": False, "description": "not_found", "error": "没有这个 id。"}
            svc.save()
            return {"success": True, "description": "ok", "content": "已移除。"}
        except (ValueError, KeyError) as exc:
            return {"success": False, "description": "bad_course_data", "error": str(exc)}

    @Tool(
        "life_lesson",
        brief_description="到点上课：认真听/走神/玩手机/打瞌睡/缺勤，或课下补课复习",
        detailed_description=(
            "外部日程到点后：action=attend + obligation_id + mode=focus/daydream/phone/sleep；"
            "action=skip（翘课）/missed（错过）/review（补课：course_id,minutes,node_id?,attention?）。"
            "同一 slot 一天只记一次。focus 掌握度↑但耗 energy；phone mood 当下↑、多巴胺小脉冲、"
            "attention低；daydream 小概率灵感；sleep 回一点 energy。review 只涨 mastery，不补 attendance。"
            "kind=shift 的班表也用同一套 attend/skip/missed，只记出勤/精力，不涨课程 mastery。"
        ),
        parameters={
            "action": {"type": "string", "required": True,
                       "description": "attend / skip / missed / review"},
            "obligation_id": {"type": "string",
                              "description": "attend/skip/missed 的 obligation id；略则唯一到期"},
            "course_id": {"type": "string", "description": "review 的课程 id"},
            "node_id": {"type": "string", "description": "review 指定知识点，可略"},
            "mode": {"type": "string", "description": "focus / daydream / phone / sleep，默认 focus"},
            "minutes": {"type": "number", "description": "分钟；attend 默认整节课，review 默认30"},
            "attention": {"type": "number", "description": "review 注意力 0.1–1，默认0.8"},
            "note": {"type": "string", "description": "备注/走神想法"},
        },
    )
    async def tool_life_lesson(self, action: str = "attend", obligation_id: str = "",
                               course_id: str = "", node_id: str = "", mode: str = "focus",
                               minutes: float = 0, attention: float = 0.8, note: str = "",
                               **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        st = svc.engine.state
        a = (action or "attend").strip().lower()
        now = time.time()
        tz = owner_tz(self)
        try:
            if a == "attend":
                out = attend_lesson(st, obligation_id, mode, now,
                                    float(minutes) if float(minutes or 0) > 0 else None,
                                    note, tz=tz)
                svc.save()
                gain = sum(out["gains"].values())
                extra = out.get("extra") or {}
                if out["session"].get("kind") == "shift":
                    text = f"班表（{mode}）记下了；出勤已记录。"
                else:
                    text = f"这节课（{mode}）记下了；掌握度总增益 {gain:.3f}。"
                if extra.get("inspiration"):
                    text += " 走神时闪过一个灵感。"
                return {"success": True, "description": "ok", "content": text, **out}
            if a in ("skip", "missed"):
                out = skip_lesson(st, obligation_id, now, missed=(a == "missed"),
                                  note=note, tz=tz)
                svc.save()
                return {"success": True, "description": "ok",
                        "content": f"已记下{'缺勤' if a == 'skip' else '错过'}；"
                                   f"出勤 {out['attendance_ratio']:.0%}。", **out}
            if a == "review":
                if not course_id:
                    raise ValueError("course_id_required")
                out = review_lesson(st, course_id, float(minutes or 30), now, node_id,
                                    attention, tz=tz)
                svc.save()
                return {"success": True, "description": "ok",
                        "content": f"补课复习了 {out['reviewed']} 个知识点。", **out}
            return {"success": False, "description": "bad_action",
                    "error": "action 只支持 attend/skip/missed/review。"}
        except (ValueError, KeyError, TypeError) as exc:
            return {"success": False, "description": "lesson_error", "error": str(exc)}
