"""v0.23 搞钱底座：收入源 schema、周期领取与防重复（LLM 生成后由后端校验）。

数据放在 world_state：`income_sources`（dict id→source）、`income_claims`（id→已领周期）。
不新开账本：发钱写 world.ledger 的 income_* 行。
"""
from __future__ import annotations

import math
import re
import time
from typing import Any

from maimai_daily.timeutil import local_dt

INCOME_KINDS = ("allowance", "part_time", "job", "scholarship", "contest")
FREQUENCIES = ("once", "daily", "weekly", "monthly", "semester")
COURSE_REQUIREMENT_KEYS = ("min_completion", "min_mastery", "min_attendance")
REQUIREMENT_KEYS = ("min_energy", "max_stress", "min_health", "min_satiety",
                    *COURSE_REQUIREMENT_KEYS)
MAX_AMOUNT = 5000.0
MAX_DURATION_MINUTES = 480
MAX_ENERGY_COST = 0.5
MAX_COOLDOWN_HOURS = 720.0
_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")


def _num(value: Any, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("bad_" + name)
    value = float(value)
    if value != value or value < low or value > high:
        raise ValueError("bad_" + name)
    return value


def normalize_income_source(raw: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """校验 LLM 草稿的边界；超限直接拒绝（留空由调用方给默认），不静默乱改。"""
    if not isinstance(raw, dict):
        raise ValueError("bad_income_source")
    sid = str(raw.get("id") or "").strip()
    if not _ID_RE.fullmatch(sid):
        raise ValueError("bad_income_id")
    name = str(raw.get("name") or "").strip()[:40]
    if not name:
        raise ValueError("empty_income_name")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in INCOME_KINDS:
        raise ValueError("bad_income_kind")
    freq = str(raw.get("frequency") or "").strip().lower()
    if freq not in FREQUENCIES:
        raise ValueError("bad_income_frequency")
    if "amount_min" in raw or "amount_max" in raw:
        low = _num(raw.get("amount_min", 0), "amount_min", 0, MAX_AMOUNT)
        high = _num(raw.get("amount_max", low), "amount_max", 0, MAX_AMOUNT)
    else:
        low = _num(raw.get("amount", 0), "amount", 0, MAX_AMOUNT)
        high = low
    if high < low:
        raise ValueError("bad_amount_range")
    if low == 0 and kind in ("allowance", "part_time", "job", "scholarship"):
        raise ValueError("zero_income_amount")
    duration = int(_num(raw.get("duration_minutes", 0), "duration_minutes", 0, MAX_DURATION_MINUTES))
    energy_cost = _num(raw.get("energy_cost", 0), "energy_cost", 0, MAX_ENERGY_COST)
    chance = _num(raw.get("success_chance", 1.0), "success_chance", 0, 1)
    cooldown = _num(raw.get("cooldown_hours", 0), "cooldown_hours", 0, MAX_COOLDOWN_HOURS)
    requirements: dict[str, float] = {}
    raw_req = raw.get("requirements") or {}
    if not isinstance(raw_req, dict):
        raise ValueError("bad_requirements")
    for key, value in raw_req.items():
        if key not in REQUIREMENT_KEYS:
            raise ValueError("bad_requirement_key")
        requirements[key] = _num(value, "requirement", 0, 1)
    course_id = str(raw.get("course_id") or "").strip()[:32]
    if course_id and not _ID_RE.fullmatch(course_id):
        raise ValueError("bad_course_id")
    if any(k in requirements for k in COURSE_REQUIREMENT_KEYS) and not course_id:
        raise ValueError("course_id_required")
    for key in ("starts_at", "deadline_at"):
        if raw.get(key) is not None:
            _num(raw[key], key, -10 ** 12, 10 ** 12)
    source = str(raw.get("source") or "persona_fit").strip()[:40] or "persona_fit"
    return {"id": sid, "name": name, "kind": kind, "frequency": freq,
            "amount_min": round(low, 2), "amount_max": round(high, 2),
            "duration_minutes": duration, "energy_cost": round(energy_cost, 3),
            "success_chance": round(chance, 3), "cooldown_hours": round(cooldown, 2),
            "requirements": requirements, "course_id": course_id or None,
            "starts_at": raw.get("starts_at"),
            "deadline_at": raw.get("deadline_at"), "enabled": bool(raw.get("enabled", True)),
            "note": str(raw.get("note") or "")[:200], "source": source}


def period_key(frequency: str, now: float, tz: Any = None) -> str:
    dt = local_dt(now, tz)
    if frequency == "once":
        return "once"
    if frequency == "daily":
        return dt.strftime("%Y-%m-%d")
    if frequency == "weekly":
        return dt.strftime("%G-W%V")
    if frequency == "monthly":
        return dt.strftime("%Y-%m")
    if frequency == "semester":
        if 2 <= dt.month <= 7:
            return "%d-spring" % dt.year
        return "%d-fall" % (dt.year if dt.month >= 8 else dt.year - 1)
    raise ValueError("bad_income_frequency")


def course_term_key(state: Any, course_id: str) -> str:
    starts, ends = [], []
    for ob in getattr(state, "obligations", []) or []:
        if ob.get("course_id") != course_id:
            continue
        if ob.get("term_start"):
            starts.append(str(ob["term_start"]))
        if ob.get("term_end"):
            ends.append(str(ob["term_end"]))
    if not starts and not ends:
        return ""
    return f"{min(starts) if starts else ''}..{max(ends) if ends else ''}"


def income_period_key(state: Any, src: dict[str, Any], now: float, tz: Any = None) -> str:
    cid = str(src.get("course_id") or "")
    if cid and str(src.get("kind") or "") == "scholarship":
        term = course_term_key(state, cid)
        if term:
            return f"course:{cid}:{term}"
    return period_key(str(src.get("frequency") or "once"), now, tz=tz)


def requirements_met(state: Any, requirements: dict[str, float],
                     course_id: str = "") -> tuple[bool, list[str]]:
    failed: list[str] = []
    checks = {"min_energy": ("energy", ">="), "max_stress": ("stress", "<="),
              "min_health": ("health", ">="), "min_satiety": ("satiety", ">=")}
    for key, need in requirements.items():
        if key in COURSE_REQUIREMENT_KEYS:
            continue
        attr, op = checks[key]
        have = float(getattr(state, attr, 0.0) or 0.0)
        if not math.isfinite(have):
            failed.append(key)
            continue
        if (op == ">=" and have < float(need)) or (op == "<=" and have > float(need)):
            failed.append(key)
    if any(k in requirements for k in COURSE_REQUIREMENT_KEYS):
        cm = None
        if course_id:
            try:
                from maimai_daily.courses import course_metrics
                cm = course_metrics(state, course_id)
            except (ValueError, KeyError):
                cm = None
        values = {"min_completion": "completion", "min_mastery": "weighted_mastery",
                  "min_attendance": "attendance"}
        for key, field in values.items():
            if key in requirements and (cm is None or not cm[field] >= float(requirements[key])):
                failed.append(key)
    return not failed, failed


def _source_map(store: Any) -> dict[str, dict[str, Any]]:
    raw = store.data.get("income_sources")
    if not isinstance(raw, dict):
        raw = {}
        store.data["income_sources"] = raw
    return raw


def list_income_sources(store: Any, state: Any, now: float, tz: Any = None) -> list[dict[str, Any]]:
    """给用户/模型看的候选列表；本函数不修改档案（除缺失空 dict 初始化）。"""
    out = []
    claims = store.data.get("income_claims") or {}
    for sid, src in _source_map(store).items():
        key = income_period_key(state, src, now, tz=tz)
        rec = claims.get(sid) or {}
        used = list(rec.get("periods") or [])
        ok, failed = requirements_met(state, src.get("requirements") or {},
                                      str(src.get("course_id") or ""))
        if src.get("starts_at") and now < float(src["starts_at"]):
            ok = False
            failed.append("not_started")
        if src.get("deadline_at") and now > float(src["deadline_at"]):
            ok = False
            failed.append("deadline_passed")
        out.append({"id": sid, "name": src.get("name"), "kind": src.get("kind"),
                    "frequency": src.get("frequency"), "amount_min": src.get("amount_min"),
                    "amount_max": src.get("amount_max"),
                    "duration_minutes": src.get("duration_minutes"),
                    "energy_cost": src.get("energy_cost"),
                    "success_chance": src.get("success_chance"),
                    "period": key, "claimed_this_period": key in used,
                    "course_id": src.get("course_id"),
                    "eligible": bool(src.get("enabled", True) and key not in used and ok),
                    "failed_requirements": failed, "note": src.get("note") or ""})
    return out


def claim_income(store: Any, state: Any, source_id: str, now: float,
                 rng: Any = None, tz: Any = None) -> dict[str, Any]:
    """领取一次：校验条件/期限/冷却/周期；成功后 state.money += amount 并写同 ledger。"""
    src = _source_map(store).get(source_id)
    if not isinstance(src, dict):
        return {"success": False, "error": "no_such_income_source"}
    if not src.get("enabled", True):
        return {"success": False, "error": "income_disabled"}
    key = income_period_key(state, src, now, tz=tz)
    claims = store.data.setdefault("income_claims", {})
    rec = claims.setdefault(source_id, {"periods": [], "last_at": 0})
    used = list(rec.get("periods") or [])
    if key in used:
        return {"success": False, "error": "already_claimed_this_period"}
    if src.get("starts_at") and now < float(src["starts_at"]):
        return {"success": False, "error": "income_not_started"}
    if src.get("deadline_at") and now > float(src["deadline_at"]):
        return {"success": False, "error": "income_deadline_passed"}
    ok, failed = requirements_met(state, src.get("requirements") or {},
                                  str(src.get("course_id") or ""))
    if not ok:
        return {"success": False, "error": "requirements_not_met", "failed": failed}
    last = float(rec.get("last_at") or 0)
    if last and now - last < float(src.get("cooldown_hours") or 0) * 3600.0:
        return {"success": False, "error": "income_cooldown"}
    chance = float(src.get("success_chance", 1.0))
    if chance < 1.0:
        roll = rng.random() if rng is not None else _stable_roll(source_id, key)
        if roll >= chance:
            rec["periods"] = (used + [key])[-60:]
            rec["last_at"] = float(now)
            rec["last_success"] = False
            rec["last_error"] = "not_selected"
            return {"success": False, "error": "not_selected", "period": key}
    low = float(src.get("amount_min") or 0)
    high = float(src.get("amount_max") or low)
    amount = round(low if high <= low else (rng.uniform(low, high) if rng is not None
                                             else low + (high - low) * _stable_roll(source_id, key + ":amt")), 2)
    state.money = round(min(999999.0, float(getattr(state, "money", 0.0)) + amount), 2)
    if float(src.get("energy_cost") or 0) > 0:
        state.energy = max(0.0, round(float(getattr(state, "energy", 0.0)) - float(src["energy_cost"]), 3))
    rec["periods"] = (used + [key])[-60:]
    rec["last_at"] = float(now)
    rec["last_success"] = True
    rec["last_amount"] = amount
    rec.pop("last_error", None)
    ledger = store.add_ledger("income_" + str(src.get("kind") or "other"), source_id, 1,
                              amount, now, str(src.get("name") or ""), direction="income")
    return {"success": True, "amount": amount, "money": state.money, "period": key,
            "ledger": ledger, "source_id": source_id}


def _stable_roll(*parts: str) -> float:
    import hashlib
    h = hashlib.sha256(":".join(parts).encode("utf-8")).hexdigest()
    return int(h[:8], 16) / 0xFFFFFFFF
