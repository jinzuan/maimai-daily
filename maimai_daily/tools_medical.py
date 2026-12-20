"""医疗工具：就诊→医生计划→选检查→缴费/医保→结果→治疗/住院→复诊/出院。"""
from __future__ import annotations

import json
import time
from typing import Any

try:
    from maibot_sdk import Tool
except ImportError:  # 离线测试环境没有宿主 SDK；只保证纯逻辑可导入。
    def Tool(*_args: Any, **_kwargs: Any):
        def deco(fn: Any) -> Any:
            return fn
        return deco

from maimai_daily.core import PlanItem
from maimai_daily.world import WorldStore


class MedicalToolsMixin:
    def _medical_action(self, store: WorldStore, svc: Any, a: str, data: dict[str, Any],
                        now: float) -> dict[str, Any]:
        if a in ("summary", "list"):
            info = store.medical_summary(now)
            return {"success": True, "description": "ok",
                    "content": f"就诊记录 {len(info.get('cases', []))} 条。", **info}
        if a == "insurance_get":
            return {"success": True, "description": "ok",
                    "content": "医保信息", "insurance": store.medical_insurance_get()}
        if a == "insurance_set":
            info = store.medical_insurance_set(data, now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"医保设定：{info.get('name') or '未命名'}，报销比例 "
                               f"{round(float(info.get('reimbursement_rate', 0))*100)}%。",
                    "insurance": info}
        if a == "visit_start":
            case = store.medical_visit_start(data, now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": "已登记。接着由医生给出 plan_set（病情判断、检查范围与费用）。",
                    "visit": case}
        if a == "plan_set":
            case = store.medical_plan_set(str(data.get("visit_id") or ""), data, now)
            store.save()
            exams = case.get("exams") or []
            return {"success": True, "description": "ok",
                    "content": "医生方案已记录。检查项：" + "、".join(
                        f"{x['name']}({x['price']:g}元)" for x in exams) +
                               "。可选择其中几项（choose_exams），未选的视为不查。",
                    "visit": case, "research_required": not case.get("fiction")}
        if a == "choose_exams":
            info = store.medical_choose_exams(str(data.get("visit_id") or ""),
                                              data.get("exam_ids") or [], now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已选检查 {len(info['selected'])} 项；未选 {len(info['declined'])} 项。",
                    **info}
        if a == "pay_exams":
            payment = store.medical_pay_exams(str(data.get("visit_id") or ""), now,
                                              float(svc.engine.state.money))
            svc.engine.state.money = round(float(svc.engine.state.money) - payment["out_of_pocket"], 2)
            if payment["out_of_pocket"] > 0:
                store.add_ledger("medical_exam", str(data.get("visit_id") or ""), 1,
                                 payment["out_of_pocket"], now, "检查")
            store.save()
            svc.save()
            return {"success": True, "description": "ok",
                    "content": f"检查共 {payment['total']:g} 元，医保报销 {payment['reimbursement']:g}，"
                               f"自付 {payment['out_of_pocket']:g} 元。", "payment": payment}
        if a == "exam_result":
            rows = store.medical_exam_result(str(data.get("visit_id") or ""),
                                             data.get("results") or [], now)
            store.save()
            return {"success": True, "description": "ok",
                    "content": "已录入检查结果（只含这次检查项目与时间窗）。", "results": rows}
        if a == "treatment_add":
            visit_id = str(data.get("visit_id") or "")
            tx = store.medical_add_treatment(visit_id, data, now)
            store.save()
            case = store.medical_case_view(visit_id)
            warning = ""
            if not data.get("research_sources") and not case.get("fiction"):
                warning = ("未提供检索来源：用药/饮食建议应先联网搜索核实，别编造；"
                           "架空世界观可设 fiction=true。")
            return {"success": True, "description": "ok",
                    "content": f"已记录治疗：{tx['name']}（{tx['kind']}）。{warning}",
                    "treatment": tx, "research_warning": warning}
        if a == "admit":
            visit_id = str(data.get("visit_id") or "")
            adm = store.medical_admit(visit_id, data, now)
            plans = svc.engine.state.plans
            text = str(adm.get("plan_text") or "").strip()
            if text and not any(getattr(p, "text", None) == text for p in plans):
                plans.append(PlanItem(text=text, priority=3, optional=False))
            svc.save()
            store.save()
            return {"success": True, "description": "ok",
                    "content": f"已住院，并写入未来规划：{text}", "admission": adm}
        if a == "discharge":
            adm = store.medical_discharge(str(data.get("visit_id") or ""), now)
            for p in svc.engine.state.plans:
                if getattr(p, "text", None) == adm.get("plan_text"):
                    p.done = True
            svc.save()
            store.save()
            return {"success": True, "description": "ok", "content": "已出院。", "admission": adm}
        if a == "show":
            return {"success": True, "description": "ok",
                    "content": "这次就诊的记录；结果只对已出的检查项目开放。",
                    "visit": store.medical_case_view(str(data.get("visit_id") or ""))}
        raise ValueError("unknown_medical_action")

    @Tool(
        "life_medical",
        brief_description="看病/体检：医生计划、选检查、医保缴费、结果、用药、住院",
        detailed_description=(
            "小病可去校医务室/校医院；流程 visit_start(symptoms/facility)→plan_set(评估/检查范围/价格/"
            "insurance_covered)→choose_exams→pay_exams→exam_result→treatment_add→admit/discharge。"
            " 只有实际做的检查项目有结果，且必须带那次检查的 window；内部身体是黑盒，不暴露全身指标。"
            " 医生检查项可选，不选即不查。医保 insurance_set(name/rate/annual_cap) 后 pay 自动报销。"
            " 住院 admit 必须 plan_text，会写入未来规划。"
            " 吃药/输液/中药(TCM)/饮食建议先联网搜索权威信息并填 research_sources，不确定就别编；"
            " 架空世界 visit_start fiction=true 可按设定。payload 用 JSON 字符串。"),
        parameters={
            "action": {"type": "string", "required": True,
                       "description": "summary/insurance_set/insurance_get/visit_start/plan_set/"
                                      "choose_exams/pay_exams/exam_result/treatment_add/admit/discharge/show"},
            "payload": {"type": "string", "description": "JSON object，字段随 action"},
        },
    )
    async def tool_life_medical(self, action: str = "summary", payload: str = "",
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
        try:
            return self._medical_action(store, svc, (action or "summary").strip().lower(),
                                        data, now)
        except KeyError as exc:
            return {"success": False, "description": "not_found", "error": f"没有：{exc}"}
        except (ValueError, TypeError) as exc:
            return {"success": False, "description": "medical_error", "error": str(exc)}
