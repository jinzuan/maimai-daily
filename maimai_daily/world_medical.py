"""医疗流程：描述→医生计划→选检查→付费/医保→结果→治疗/住院；不是真实医疗建议。"""
from __future__ import annotations

import copy
import math
from datetime import datetime
from typing import Any

from maimai_daily.world_utils import _text

MAX_MEDICAL_CASES = 80
MAX_EXAMS = 20
MAX_TREATMENTS = 30
TREATMENT_KINDS = ("oral", "iv", "topical", "tcm", "procedure", "observation", "other")
EXAM_FLAGS = ("normal", "attention", "abnormal", "unknown")


def _medical_num(value: Any, code: str, low: float, high: float) -> float:
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise ValueError(code)
    if not low <= float(value) <= high:
        raise ValueError(code)
    return float(value)


class WorldMedicalMixin:
    def medical_insurance_set(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        old = self.data.setdefault("medical_insurance", {
            "enabled": False, "name": "", "reimbursement_rate": 0.0, "annual_cap": 0.0, "used": 0.0})
        enabled = bool(payload.get("enabled", old.get("enabled", False)))
        rate = _medical_num(payload.get("reimbursement_rate",
                                       old.get("reimbursement_rate", 0.0)),
                            "bad_insurance_rate", 0.0, 1.0)
        cap = _medical_num(payload.get("annual_cap", old.get("annual_cap", 0.0)),
                           "bad_insurance_cap", 0.0, 1000000.0)
        used = float(old.get("used", 0.0) or 0.0)
        insurance = {"enabled": enabled,
                     "name": _text(payload.get("name"), 40) or old.get("name", ""),
                     "reimbursement_rate": rate, "annual_cap": cap, "used": round(used, 2),
                     "updated_at": now}
        self.data["medical_insurance"] = insurance
        return copy.deepcopy(insurance)

    def medical_insurance_get(self) -> dict[str, Any]:
        return copy.deepcopy(self.data.get("medical_insurance") or {
            "enabled": False, "name": "", "reimbursement_rate": 0.0,
            "annual_cap": 0.0, "used": 0.0})

    def _medical_case(self, visit_id: str) -> dict[str, Any]:
        case = self.data.get("medical_cases", {}).get(visit_id)
        if case is None:
            raise KeyError(visit_id)
        return case

    def medical_visit_start(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        facility = _text(payload.get("facility"), 60)
        if not facility:
            raise ValueError("empty_facility")
        symptoms = _text(payload.get("symptoms"), 500)
        if not symptoms:
            raise ValueError("empty_symptoms")
        cases = self.data.setdefault("medical_cases", {})
        if len(cases) >= MAX_MEDICAL_CASES:
            raise ValueError("too_many_medical_cases")
        self.data["medical_seq"] = int(self.data.get("medical_seq", 0)) + 1
        vid = "visit_%d" % self.data["medical_seq"]
        case = {"id": vid, "created_at": now, "updated_at": now, "status": "awaiting_plan",
                "facility": facility, "department": _text(payload.get("department"), 40),
                "doctor": _text(payload.get("doctor"), 40), "symptoms": symptoms,
                "history": _text(payload.get("history"), 500),
                "fiction": bool(payload.get("fiction", False)),
                "assessment": "", "plan_summary": "", "exams": [], "treatments": [],
                "payments": [], "admission": None, "research_sources": [],
                "plan_set_at": None}
        cases[vid] = case
        return copy.deepcopy(case)

    def medical_plan_set(self, visit_id: str, payload: dict[str, Any], now: float) -> dict[str, Any]:
        case = self._medical_case(visit_id)
        if case.get("status") == "closed":
            raise ValueError("visit_closed")
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        plan = _text(payload.get("plan_summary"), 500)
        if not plan:
            raise ValueError("empty_plan")
        raw_exams = payload.get("exams") or []
        if not isinstance(raw_exams, list) or len(raw_exams) > MAX_EXAMS:
            raise ValueError("bad_exams")
        exams = []
        seen = set()
        for index, raw in enumerate(raw_exams):
            if not isinstance(raw, dict):
                raise ValueError("bad_exam")
            eid = _text(raw.get("id"), 32) or "exam_%d" % (index + 1)
            if eid in seen:
                raise ValueError("duplicate_exam_id")
            seen.add(eid)
            name = _text(raw.get("name"), 60)
            if not name:
                raise ValueError("empty_exam_name")
            exams.append({"id": eid, "name": name,
                          "price": _medical_num(raw.get("price", 0.0),
                                                "bad_exam_price", 0.0, 100000.0),
                          "insurance_covered": bool(raw.get("insurance_covered", True)),
                          "note": _text(raw.get("note"), 100), "status": "offered",
                          "result": None})
        sources = payload.get("research_sources") or []
        if not isinstance(sources, list) or len(sources) > 5:
            raise ValueError("bad_research_sources")
        case.update({"updated_at": now, "assessment": _text(payload.get("assessment"), 500),
                     "plan_summary": plan, "exams": exams, "plan_set_at": now,
                     "status": "plan_proposed",
                     "research_sources": [_text(x, 200) for x in sources if _text(x, 200)]})
        return copy.deepcopy(case)

    def medical_choose_exams(self, visit_id: str, selected_ids: list[str], now: float) -> dict[str, Any]:
        case = self._medical_case(visit_id)
        if not isinstance(selected_ids, list) or len(selected_ids) > MAX_EXAMS:
            raise ValueError("bad_selected_exams")
        exams = case.get("exams", [])
        if not exams:
            raise ValueError("no_plan_exams")
        if any(e.get("status") in ("paid", "resulted") for e in exams):
            raise ValueError("exams_already_paid")
        wanted = {_text(x, 32) for x in selected_ids}
        known = {e.get("id") for e in exams}
        if not wanted <= known:
            raise ValueError("unknown_exam")
        for exam in exams:
            exam["status"] = "selected" if exam.get("id") in wanted else "declined"
        case["updated_at"] = now
        case["status"] = "exams_chosen"
        return {"visit_id": visit_id, "selected": sorted(wanted),
                "declined": sorted(str(e.get("id")) for e in exams if e.get("id") not in wanted)}

    def medical_pay_exams(self, visit_id: str, now: float, money: float) -> dict[str, Any]:
        case = self._medical_case(visit_id)
        chosen = [e for e in case.get("exams", []) if e.get("status") == "selected"]
        if not chosen:
            raise ValueError("no_exams_selected")
        total = round(sum(float(e.get("price", 0.0)) for e in chosen), 2)
        insurance = self.medical_insurance_get()
        eligible = sum(float(e.get("price", 0.0)) for e in chosen
                       if e.get("insurance_covered", True))
        if insurance.get("enabled"):
            remaining = max(0.0, float(insurance.get("annual_cap", 0.0)) - float(insurance.get("used", 0.0)))
            reimb = min(round(eligible * float(insurance.get("reimbursement_rate", 0.0)), 2), remaining)
        else:
            reimb = 0.0
        reimb = round(max(0.0, reimb), 2)
        out_of_pocket = round(max(0.0, total - reimb), 2)
        if float(money) + 1e-9 < out_of_pocket:
            raise ValueError("insufficient_money")
        for exam in chosen:
            exam["status"] = "paid"
        payment = {"at": now, "kind": "exams", "exam_ids": [e["id"] for e in chosen],
                   "total": total, "reimbursement": reimb,
                   "out_of_pocket": out_of_pocket,
                   "insurance_name": insurance.get("name", ""),
                   "insurance_used": round(float(insurance.get("used", 0.0)) + reimb, 2)}
        case.setdefault("payments", []).append(payment)
        case["status"] = "exams_paid"
        case["updated_at"] = now
        if reimb > 0:
            self.data.setdefault("medical_insurance", insurance)["used"] = payment["insurance_used"]
        return payment

    def medical_exam_result(self, visit_id: str, results: list[dict[str, Any]],
                            now: float) -> list[dict[str, Any]]:
        case = self._medical_case(visit_id)
        if not isinstance(results, list) or len(results) > MAX_EXAMS:
            raise ValueError("bad_exam_results")
        by_id = {e.get("id"): e for e in case.get("exams", [])}
        out = []
        for row in results:
            if not isinstance(row, dict):
                raise ValueError("bad_exam_result")
            exam = by_id.get(_text(row.get("exam_id"), 32))
            if exam is None:
                raise ValueError("unknown_exam")
            if exam.get("status") != "paid":
                raise ValueError("exam_not_paid")
            window = _text(row.get("window"), 80)
            if not window:
                raise ValueError("missing_result_window")
            findings = row.get("findings") or []
            if not isinstance(findings, list) or len(findings) > 20:
                raise ValueError("bad_result_findings")
            flag = _text(row.get("flag"), 20) or "unknown"
            if flag not in EXAM_FLAGS:
                flag = "unknown"
            exam["result"] = {"summary": _text(row.get("summary"), 500),
                              "findings": [_text(x, 200) for x in findings if _text(x, 200)],
                              "flag": flag, "window": window, "at": now}
            exam["status"] = "resulted"
            out.append({"exam_id": exam["id"], "name": exam.get("name"),
                        **copy.deepcopy(exam["result"])})
            if row.get("metric_id") and row.get("value") is not None:
                try:
                    self.health_observe(str(row["metric_id"]), row["value"], now,
                                        "exam", window)
                except (KeyError, ValueError, TypeError):
                    pass
        case["status"] = "results_ready" if all(
            e.get("status") == "resulted" for e in case.get("exams", []) if e.get("status") == "paid"
        ) else case.get("status", "results_ready")
        case["updated_at"] = now
        return out

    def medical_add_treatment(self, visit_id: str, payload: dict[str, Any], now: float) -> dict[str, Any]:
        case = self._medical_case(visit_id)
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        kind = _text(payload.get("kind"), 20) or "oral"
        if kind not in TREATMENT_KINDS:
            raise ValueError("bad_treatment_kind")
        name = _text(payload.get("name"), 80)
        if not name:
            raise ValueError("empty_treatment_name")
        treatments = case.setdefault("treatments", [])
        if len(treatments) >= MAX_TREATMENTS:
            raise ValueError("too_many_treatments")
        treatments.append({"id": "tx_%d" % (len(treatments) + 1), "kind": kind, "name": name,
                           "dose": _text(payload.get("dose"), 80),
                           "frequency": _text(payload.get("frequency"), 80),
                           "days": _medical_num(payload.get("days", 0), "bad_days", 0.0, 90.0),
                           "note": _text(payload.get("note"), 200), "status": "planned",
                           "research_sources": [_text(x, 200) for x in
                                                (payload.get("research_sources") or [])[:5]
                                                if _text(x, 200)],
                           "added_at": now})
        case["updated_at"] = now
        case["status"] = "treatment_planned"
        return copy.deepcopy(treatments[-1])

    def medical_admit(self, visit_id: str, payload: dict[str, Any], now: float) -> dict[str, Any]:
        case = self._medical_case(visit_id)
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        plan_text = _text(payload.get("plan_text"), 300)
        if not plan_text:
            raise ValueError("admission_requires_future_plan")
        days = _medical_num(payload.get("days", 1), "bad_admission_days", 1.0, 60.0)
        admission = {"ward": _text(payload.get("ward"), 60), "days": int(days),
                     "plan_text": plan_text, "reason": _text(payload.get("reason"), 200),
                     "diet_note": _text(payload.get("diet_note"), 200),
                     "since": now, "status": "admitted"}
        case["admission"] = admission
        case["status"] = "admitted"
        case["updated_at"] = now
        return copy.deepcopy(admission)

    def medical_discharge(self, visit_id: str, now: float) -> dict[str, Any]:
        case = self._medical_case(visit_id)
        adm = case.get("admission")
        if not isinstance(adm, dict):
            raise ValueError("not_admitted")
        adm["status"] = "discharged"
        adm["discharged_at"] = now
        case["status"] = "closed"
        case["updated_at"] = now
        return copy.deepcopy(adm)

    def medical_case_view(self, visit_id: str) -> dict[str, Any]:
        """给麦麦看：只返回这次就诊的记录；检查结果仅已出的项目，且带检查时间窗。"""
        return copy.deepcopy(self._medical_case(visit_id))

    def medical_summary(self, now: float) -> dict[str, Any]:
        cases = []
        for case in self.data.get("medical_cases", {}).values():
            exams = case.get("exams", [])
            cases.append({"id": case.get("id"), "status": case.get("status"),
                          "facility": case.get("facility"), "created_at": case.get("created_at"),
                          "exams": [{"id": e.get("id"), "name": e.get("name"),
                                     "status": e.get("status")} for e in exams],
                          "results_ready": sum(1 for e in exams if e.get("status") == "resulted"),
                          "admission": (case.get("admission") or {}).get("status")})
        return {"cases": cases, "insurance": self.medical_insurance_get(),
                "at": now, "note": "仅有检查结果能看了；其余只是就诊记录。"}
