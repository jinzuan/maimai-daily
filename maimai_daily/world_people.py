"""NPC/人物基础：网上/现实分层，模型自建人物；不复制真实群友私密资料。"""
from __future__ import annotations

import copy
import math
from typing import Any

from maimai_daily.world_utils import ID_RE, _text

MAX_PEOPLE = 50
PERSON_LAYERS = ("online", "real", "both")
PERSON_GENDERS = ("male", "female", "other", "")
PERSON_AGE_BANDS = ("young", "adult", "middle", "elder", "child", "")
SENSITIVE_PERSON_KEYS = {
    "phone", "email", "address", "id_card", "id_number", "real_name", "school",
    "workplace", "qq", "wechat", "open_id", "bank", "手机号", "住址", "真实姓名",
    "身份证", "邮箱", "电话",
}


def _person_num(value: Any, code: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise ValueError(code)
    return float(value)


def person_address(person: dict[str, Any]) -> str:
    """称呼优先call_name；否则职业+性别/年龄档（如食堂阿姨、保安叔叔）."""
    explicit = str(person.get("call_name") or "").strip()
    if explicit:
        return explicit[:40]
    gender = str(person.get("gender") or "").lower()
    band = str(person.get("age_band") or "").lower()
    suffix = ""
    if gender == "male":
        suffix = {"young": "哥哥", "child": "弟弟", "elder": "爷爷"}.get(band, "叔叔")
    elif gender == "female":
        suffix = {"young": "姐姐", "child": "妹妹", "elder": "奶奶"}.get(band, "阿姨")
    elif gender == "other":
        suffix = "师傅"
    occ = str(person.get("occupation") or "").strip()
    if suffix:
        return (occ + suffix)[:40] if occ else suffix
    return (occ or str(person.get("name") or ""))[:40]


def apply_social_effect(state: Any, closeness_delta: float,
                        rules: dict[str, Any], now: float | None = None) -> dict[str, float]:
    """有界的模拟社交：按互动 delta 符号缩放，更新生活线 social_battery/mood。"""
    cfg = (rules or {}).get("social", {})
    scale = max(-1.0, min(1.0, float(closeness_delta) / 0.02))
    battery = float(cfg.get("social_battery_per_interact", 0.01)) * scale
    mood = float(cfg.get("mood_per_interact", 0.005)) * scale
    old_b = float(getattr(state, "social_battery", 0.5))
    old_m = float(getattr(state, "mood", 0.5))
    state.social_battery = round(max(0.0, min(1.0, old_b + battery)), 3)
    state.mood = round(max(0.0, min(1.0, old_m + mood)), 3)
    from maimai_daily.mood_reasons import record_mood_delta
    record_mood_delta(state, float(now if now is not None else
                                   (getattr(state, "last_needs_update", 0.0) or 0.0)),
                      old_m, "social", f"和人互动（亲近度{closeness_delta:+.2f}）")
    return {"social_battery": round(state.social_battery - old_b, 3),
            "mood": round(state.mood - old_m, 3)}


class WorldPeopleMixin:
    def person_define(self, payload: dict[str, Any], now: float) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("bad_payload")
        for key in SENSITIVE_PERSON_KEYS:
            if key in payload:
                raise ValueError("sensitive_person_field")
        people = self.data.setdefault("people", {})
        pid = _text(payload.get("id"), 32)
        if not ID_RE.match(pid) or (pid not in people and len(people) >= MAX_PEOPLE):
            raise ValueError("bad_person_id")
        name = _text(payload.get("name"), 40)
        if not name:
            raise ValueError("empty_person_name")
        layer = _text(payload.get("layer"), 16) or "online"
        if layer not in PERSON_LAYERS:
            raise ValueError("bad_person_layer")
        old = people.get(pid, {})
        closeness = _person_num(payload.get("closeness", old.get("closeness", 0.2)), "bad_closeness")
        if not 0.0 <= closeness <= 1.0:
            raise ValueError("bad_closeness")
        tags = payload.get("tags", old.get("tags") or [])
        if not isinstance(tags, list) or len(tags) > 10:
            raise ValueError("bad_person_tags")
        gender = _text(payload.get("gender", old.get("gender", "")), 16).lower()
        if gender not in PERSON_GENDERS:
            raise ValueError("bad_person_gender")
        band = _text(payload.get("age_band", old.get("age_band", "")), 16).lower()
        if band not in PERSON_AGE_BANDS:
            raise ValueError("bad_person_age_band")
        entry = {"id": pid, "name": name, "layer": layer,
                 "relation": _text(payload.get("relation", old.get("relation", "")), 40),
                 "note": _text(payload.get("note", old.get("note", "")), 200),
                 "source": _text(payload.get("source"), 30) or _text(old.get("source"), 30) or "model_made",
                 "tags": [_text(x, 24) for x in tags if _text(x, 24)],
                 "gender": gender, "occupation": _text(payload.get("occupation", old.get("occupation", "")), 30),
                 "age_band": band,
                 "call_name": _text(payload.get("call_name", old.get("call_name", "")), 40),
                 "closeness": round(closeness, 3),
                 "contact_count": int(old.get("contact_count", 0)),
                 "last_contact_at": old.get("last_contact_at"),
                 "encounters": list(old.get("encounters") or [])[-30:],
                 "life_log": list(old.get("life_log") or [])[-30:],
                 "created_at": old.get("created_at", now)}
        people[pid] = entry
        return copy.deepcopy(entry)

    def person_list(self, layer: str | None = None) -> list[dict[str, Any]]:
        people = self.data.get("people", {}).values()
        if layer:
            if layer not in PERSON_LAYERS:
                raise ValueError("bad_person_layer")
            people = [p for p in people if p.get("layer") == layer]
        return copy.deepcopy(sorted(people, key=lambda p: (p.get("layer", ""), p.get("name", ""))))

    def person_delete(self, person_id: str) -> bool:
        return self.data.setdefault("people", {}).pop(person_id, None) is not None

    def person_interact(self, person_id: str, now: float, delta: float = 0.02,
                        note: str = "") -> dict[str, Any]:
        person = self.data.get("people", {}).get(person_id)
        if person is None:
            raise KeyError(person_id)
        delta = _person_num(delta, "bad_closeness_delta")
        if abs(delta) > 0.2:
            raise ValueError("closeness_delta_too_large")
        person["closeness"] = round(max(0.0, min(1.0, float(person.get("closeness", 0.2)) + delta)), 3)
        person["contact_count"] = int(person.get("contact_count", 0)) + 1
        person["last_contact_at"] = now
        if note:
            person["last_note"] = _text(note, 100)
        return copy.deepcopy(person)

    def person_encounter(self, person_id: str, now: float, activity: str,
                         note: str = "", delta: float = 0.02) -> dict[str, Any]:
        """相遇：记录一起做过什么（activity）+ 亲近度变化；不调模型。"""
        if person_id not in self.data.get("people", {}):
            raise KeyError(person_id)
        activity = _text(activity, 120)
        if not activity:
            raise ValueError("empty_activity")
        note = _text(note, 120)
        self.person_interact(person_id, now, delta, note or activity)
        person = self.data["people"][person_id]
        rec = {"ts": now, "activity": activity, "note": note, "source": "encounter"}
        enc = person.setdefault("encounters", [])
        enc.append(rec)
        del enc[:-30]
        log = person.setdefault("life_log", [])
        log.append({"ts": now, "text": (activity + ("；" + note if note else ""))[:200],
                    "source": "encounter"})
        del log[:-30]
        person["last_life_at"] = now
        return copy.deepcopy(person)

    def person_life_add(self, person_id: str, now: float, text: str,
                        source: str = "auto") -> dict[str, Any]:
        """写一条 NPC 自己的背景人生（高级档自动模拟用）."""
        if person_id not in self.data.get("people", {}):
            raise KeyError(person_id)
        text = _text(text, 240)
        if not text:
            raise ValueError("empty_life_text")
        person = self.data["people"][person_id]
        log = person.setdefault("life_log", [])
        log.append({"ts": now, "text": text, "source": _text(source, 16) or "auto"})
        del log[:-30]
        person["last_life_at"] = now
        return copy.deepcopy(person)
