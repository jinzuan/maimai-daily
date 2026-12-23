"""World hygiene consumables: toilet paper, tissues, hand soap and facial cleanser."""
from __future__ import annotations
from typing import Any

_DEFAULTS = {
    "toilet_paper": 20, "tissues": 20, "hand_soap": 20, "facial_cleanser": 20,
    "hands_dirty": False, "mouth_dirty": False, "face_dirty": False,
    "last_toilet_paper_at": 0.0, "last_wash_hands_at": 0.0,
    "last_wipe_mouth_at": 0.0, "last_wash_face_at": 0.0, "last_wipe_method": "",
}


def ensure(store: Any) -> dict[str, Any]:
    h = store.data.get("hygiene")
    if not isinstance(h, dict):
        h = {}
        store.data["hygiene"] = h
    for key, value in _DEFAULTS.items():
        h.setdefault(key, value)
    return h


def _left(h: dict[str, Any], key: str) -> str:
    return f"{int(h.get(key) or 0)}"


def status_text(store: Any) -> str:
    h = ensure(store)
    hand = "脏（上完厕所还没洗）" if h.get("hands_dirty") else "干净"
    mouth = "刚吃完还没擦" if h.get("mouth_dirty") else "干净"
    face = "还没洗" if h.get("face_dirty") else "干净"
    return (f"手：{hand}；嘴：{mouth}；脸：{face}。用品：厕纸{_left(h, 'toilet_paper')}张、"
            f"抽纸{_left(h, 'tissues')}张、洗手液{_left(h, 'hand_soap')}次、"
            f"洗面奶{_left(h, 'facial_cleanser')}次。")


def after_toilet(store: Any, now: float) -> dict[str, Any]:
    h = ensure(store)
    used = int(h.get("toilet_paper") or 0) > 0
    if used:
        h["toilet_paper"] = int(h["toilet_paper"]) - 1
    h["hands_dirty"] = True
    h["last_toilet_paper_at"] = now
    left = int(h.get("toilet_paper") or 0)
    text = f"用了一张厕纸（还剩{left}张）。" if used else "厕纸用完了，只能先提裤子——记得补厕纸。"
    return {"used_toilet_paper": used, "toilet_paper_left": left, "text": text}


def mark_mouth_dirty(store: Any, now: float) -> None:
    h = ensure(store)
    h["mouth_dirty"] = True
    h["last_eat_at"] = now


def wash_hands(store: Any, now: float) -> dict[str, Any]:
    h = ensure(store)
    used = int(h.get("hand_soap") or 0) > 0
    if used:
        h["hand_soap"] = int(h["hand_soap"]) - 1
    h["hands_dirty"] = False
    h["last_wash_hands_at"] = now
    text = "用洗手液洗干净了手。" if used else "用清水冲了冲手（洗手液用完了）。"
    return {"success": True, "used_hand_soap": used, "hands_dirty": False,
            "hand_soap_left": int(h.get("hand_soap") or 0), "text": text}


def wipe_mouth(store: Any, now: float, method: str) -> dict[str, Any]:
    h = ensure(store)
    method = str(method or "").strip().lower()
    if method == "tissue":
        if int(h.get("tissues") or 0) <= 0:
            return {"success": False, "description": "no_tissues",
                    "error": "抽纸用完了。可以先用 method=hand 抹一下，或去补货。"}
        h["tissues"] = int(h["tissues"]) - 1
        text = f"抽了张纸巾把嘴擦了擦（剩{int(h['tissues'])}张）。"
    elif method == "hand":
        text = "直接用手背抹了一下嘴，没拿纸（抽纸还剩%s张）。" % int(h.get("tissues") or 0)
    else:
        return {"success": False, "description": "bad_method",
                "error": "method 只能是 tissue（拿抽纸擦）或 hand（用手抹一下）。"}
    h["mouth_dirty"] = False
    h["last_wipe_mouth_at"] = now
    h["last_wipe_method"] = method
    return {"success": True, "description": "ok", "text": text, "method": method,
            "mouth_dirty": False, "tissues_left": int(h.get("tissues") or 0)}


def wash_face(store: Any, now: float) -> dict[str, Any]:
    h = ensure(store)
    if int(h.get("facial_cleanser") or 0) <= 0:
        return {"success": False, "description": "no_facial_cleanser",
                "error": "洗面奶用完了。"}
    h["facial_cleanser"] = int(h["facial_cleanser"]) - 1
    h["face_dirty"] = False
    h["last_wash_face_at"] = now
    return {"success": True, "description": "ok",
            "text": f"用洗面奶洗了脸（剩{int(h['facial_cleanser'])}次）。",
            "face_dirty": False, "facial_cleanser_left": int(h["facial_cleanser"])}
