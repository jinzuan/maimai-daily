"""v0.56 可选：老化与慢病风险发展（默认关；软模拟，不是医学诊断）."""
from __future__ import annotations

from datetime import date
from typing import Any

from maimai_daily.timeutil import local_dt, owner_tz

CHRONIC_KEYS = ("hypertension", "diabetes", "arthritis")
CHRONIC_NAMES = {"hypertension": "血压偏高趋势", "diabetes": "血糖偏高趋势",
                 "arthritis": "关节不适趋势"}


def _day_delta(prev: str, day: str) -> int:
    try:
        return max(1, min(30, (date.fromisoformat(day) - date.fromisoformat(prev)).days))
    except (TypeError, ValueError):
        return 1


def chronic_stage(risk: float) -> str:
    if risk >= 0.6:
        return "advanced"
    if risk >= 0.3:
        return "early"
    return ""


def advance_longterm(state: Any, day: str, now: float, age_start: float = 0.0,
                     aging_enabled: bool = False, chronic_enabled: bool = False) -> dict[str, Any]:
    """每个自然日至多推进一次；两者都关时不做任何改动。"""
    if (not aging_enabled and not chronic_enabled) or not day:
        return {}
    if str(getattr(state, "longterm_day", "") or "") == day:
        return {}
    prev = str(getattr(state, "longterm_day", "") or "")
    dd = _day_delta(prev, day) if prev else 1
    age = float(getattr(state, "longterm_age_years", 0.0) or 0.0)
    if age <= 0:
        age = float(age_start or 20.0)
    if aging_enabled:
        age += dd / 365.0
    state.longterm_age_years = round(age, 3)
    state.longterm_day = day
    out: dict[str, Any] = {"day": day, "days": dd, "age_years": round(age, 2)}
    if chronic_enabled:
        old_risk = state.chronic_risk if isinstance(getattr(state, "chronic_risk", None), dict) else {}
        risk = {k: max(0.0, min(1.0, float(old_risk.get(k, 0.0) or 0.0))) for k in CHRONIC_KEYS}
        agef = max(0.0, min(1.0, (age - 30.0) / 60.0)) ** 2
        stress = max(0.0, min(1.0, float(getattr(state, "stress", 0.0)) - 0.35))
        low_health = max(0.0, min(1.0, 1.0 - float(getattr(state, "health", 1.0))))
        inc = {"hypertension": 0.00004 + 0.00025 * agef + 0.0003 * stress,
               "diabetes": 0.00003 + 0.00022 * agef + 0.0002 * low_health,
               "arthritis": 0.000025 + 0.0002 * agef}
        for key in CHRONIC_KEYS:
            before = risk[key]
            after = max(0.0, min(1.0, before + inc[key] * dd))
            risk[key] = after
            if chronic_stage(after) and chronic_stage(after) != chronic_stage(before):
                state.events.append({"ts": now, "kind": "longterm_health",
                                     "text": f"长期健康记录：{CHRONIC_NAMES[key]}进入"
                                             f"{'持续关注' if chronic_stage(after) == 'advanced' else '早期关注'}阶段（软模拟）"})
        state.chronic_risk = {k: round(v, 6) for k, v in risk.items()}
        severity = sum(risk.values()) / len(CHRONIC_KEYS)
        if severity:
            state.health = round(max(0.05, min(1.0, float(getattr(state, "health", 1.0))
                                              - 0.00015 * severity * dd)), 6)
        out["chronic_risk"] = state.chronic_risk
    return out


def maybe_advance_longterm(plugin: Any, svc: Any, now: float) -> dict[str, Any]:
    cfg = plugin.config.health
    aging = bool(getattr(cfg, "aging_enabled", False))
    chronic = bool(getattr(cfg, "chronic_enabled", False))
    if not aging and not chronic:
        return {}
    now = float(now)
    day = local_dt(now, owner_tz(plugin)).strftime("%Y-%m-%d")
    return advance_longterm(svc.engine.state, day, now,
                            age_start=float(getattr(cfg, "profile_age", 0) or 0),
                            aging_enabled=aging, chronic_enabled=chronic)
