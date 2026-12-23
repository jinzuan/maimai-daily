"""把生活线数值 + 环境/洁净/感官翻译成第一人称的「感觉」，不给模型念数字。"""
from __future__ import annotations

from typing import Any


def _get(source: Any, key: str, default: Any = None) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _num(source: Any, key: str, default: float = 0.0) -> float:
    try:
        value = _get(source, key, default)
        return float(default if value is None else value)
    except (TypeError, ValueError):
        return float(default)


def _vital(source: Any, key: str, default: float = 0.0) -> float:
    vitals = _get(source, "vitals", None)
    if isinstance(vitals, dict):
        try:
            return float(vitals.get(key, default) or default)
        except (TypeError, ValueError):
            pass
    return _num(source, key, default)


def _last_sleep_minutes(source: Any) -> float | None:
    last = _get(source, "last_sleep", None)
    if isinstance(last, dict):
        try:
            return float(last.get("slept_minutes", 0) or 0)
        except (TypeError, ValueError):
            return None
    if not isinstance(source, dict):
        log = getattr(source, "sleep_log", None)
        if isinstance(log, list) and log:
            try:
                return float(log[-1].get("slept_minutes", 0) or 0)
            except (TypeError, ValueError):
                return None
    return None


def _add_exercise_feelings(source, extras, add):
    _add_cognitive_feelings(source, extras, add)
    exercise = extras.get("last_exercise")
    if not isinstance(exercise, dict):
        exercise = _get(source, "last_exercise")
    if not isinstance(exercise, dict):
        log = _get(source, "exercise_log")
        exercise = log[-1] if isinstance(log, list) and log else None
    now = extras.get("now")
    if isinstance(exercise, dict) and now is not None:
        try:
            age_h = max(0.0, (float(now) - float(exercise.get("at", 0))) / 3600.0)
            minutes = float(exercise.get("minutes", 0) or 0)
            intensity = float(exercise.get("intensity", 0.5) or 0.5)
            weekly = 0.0
            fitness = _get(source, "fitness")
            if isinstance(fitness, dict):
                weekly = float(fitness.get("weekly_exercise_minutes", 0) or 0)
                habit = min(1.0, max(weekly / 150.0,
                                     float(fitness.get("endurance", 0) or 0)))
            else:
                habit = min(1.0, max(weekly / 150.0, _num(source, "endurance", 0.0)))
            severity = ((minutes / 35.0) * (0.45 + 0.55 * intensity)
                        * (1.0 - 0.45 * habit) * max(0.0, 1.0 - age_h / 48.0))
            if 0.0 <= age_h <= 2.0 and severity >= 0.35:
                add(66, "exercise_glow", "刚动完，喘着气却有点痛快，身上热乎乎的", "good")
            if age_h >= 0.3 and severity >= 0.24:
                kind = str(exercise.get("kind", "mixed"))
                if severity >= 0.55:
                    text = ("胳膊和腿有点酸，动一下就知道刚才练得不轻"
                            if kind in ("strength", "mixed")
                            else "小腿又酸又沉，走路像还没缓过劲")
                    add(78, "sore_strong", text, "low")
                elif kind in ("strength", "mixed"):
                    add(54, "sore", "胳膊和腿有点酸，但已经比刚练完轻多了", "low")
                else:
                    add(54, "sore", "腿还有一点点酸，身体像是慢慢习惯了", "low")
        except (TypeError, ValueError, AttributeError):
            pass



def _add_cognitive_feelings(source, extras, add):
    cog = extras.get("cognition")
    if not isinstance(cog, dict):
        cog = _get(source, "cognition")
    if not isinstance(cog, dict):
        try:
            from .cognition import cognitive_status
            cog = cognitive_status(source)
        except (TypeError, ValueError, AttributeError):
            return
    fatigue = float(cog.get("fatigue", 0.0) or 0.0)
    speech = float(cog.get("speech_clarity", 1.0) or 1.0)
    recall = float(cog.get("recall_clarity", 1.0) or 1.0)
    if fatigue >= 0.72:
        add(79, "brain_fog", "脑子沉得转不动，话到嘴边容易串，做事也老走神", "low")
    elif fatigue >= 0.55:
        add(60, "brain_tired", "脑子有点发木，复杂的话要缓一缓才捋得顺", "low")
    elif fatigue >= 0.4:
        add(42, "brain_scattered", "注意力有点散，做一阵就想放空", "low")
    if speech < 0.55:
        add(64, "word_fog", "话到嘴边容易打结、串词，得慢一点说", "low")
    if recall < 0.55:
        add(58, "recall_fog", "刚才还记得的事，这会儿一时调不出来（不是忘了，是现在想不起来）", "low")
    irritability = float(cog.get("irritability", 0.0) or 0.0)
    dejection = float(cog.get("dejection", 0.0) or 0.0)
    if irritability >= 0.3:
        add(72, "irritable", "心里烦躁，耐心很低，说话容易冲、容易带刺", "low")
    elif irritability >= 0.2:
        add(48, "edgy", "耐心快用完了，有点容易被惹到", "low")
    if dejection >= 0.25:
        add(68, "dejected", "有点沮丧，提不起劲，说话也短了、发沉", "low")
    elif dejection >= 0.15:
        add(44, "low_spirits", "心里有点闷，做什么都提不起多大兴趣", "low")


def _add_environment_feelings(extras: dict[str, Any], add: Any) -> None:
    env = extras.get("environment") if isinstance(extras, dict) else None
    if not isinstance(env, dict):
        return
    indoor = env.get("indoor") if isinstance(env.get("indoor"), dict) else env
    try:
        co2 = float(indoor.get("co2_ppm") or 0)
        pm = float(indoor.get("pm25_ug_m3") or 0)
        hum = float(indoor.get("humidity") or 50)
        odor = float(env.get("odor") or 0.0)
        raw_fresh = env.get("freshness")
        fresh = float(raw_fresh) if raw_fresh is not None else None
    except (TypeError, ValueError):
        return
    if co2 >= 1500:
        add(58, "stuffy", "屋里有点闷，头也发沉，想开窗透口气", "low")
    elif co2 >= 900:
        add(35, "stuffy_light", "屋里空气有点闷，想通通风", "neutral")
    if pm >= 75:
        add(55, "hazy", "空气灰蒙蒙的，鼻子不太舒服", "low")
    elif pm >= 40:
        add(30, "hazy_light", "空气有点浑浊，嗓子不太清爽", "neutral")
    if hum < 30:
        add(34, "dry_air", "空气干干的，喉咙有点发紧", "low")
    elif hum > 75:
        add(30, "damp_air", "空气潮乎乎的，身上有点黏", "low")
    if odor >= 0.55:
        note = str(env.get("odor_note") or "冲鼻的异味")
        add(56, "odor", f"空气里有股{note}，有点冲", "low")
    elif odor >= 0.25:
        note = str(env.get("odor_note") or "异味")
        add(36, "odor_light", f"空气里似乎有点{note}", "neutral")
    if fresh is not None:
        if fresh < 0.45:
            add(32, "air_stale", "空气不太清新，有点闷沉", "neutral")
        elif fresh >= 0.8 and odor < 0.25:
            add(16, "air_fresh", "空气挺清新的，呼吸很顺", "good")


def _add_pain(pain: float, add: Any, extras: dict[str, Any] | None = None) -> None:
    if pain >= 0.75:
        add(120, "agony", "疼得眼前发白，每动一下都难熬", "low")
    elif pain >= 0.4:
        add(105, "pain", "伤口一跳一跳地疼，很难忽略", "low")
    elif pain >= 0.12:
        add(70, "sore", "身上某处隐隐作痛，动起来有点别扭", "low")
    if extras:
        _add_environment_feelings(extras, add)


def _add_ambient_feelings(ambient: float | None, add: Any) -> None:
    if ambient is None:
        return
    if ambient <= 5:
        add(76, "frozen_air", "空气冻得人发僵，手指发麻，忍不住发抖", "low")
    elif ambient <= 10:
        add(64, "very_cold_air", "冷得直打颤，指尖发僵，不太想动", "low")
    elif ambient <= 12:
        add(46, "cold_air", "空气凉飕飕的，指尖有点冷", "neutral")
    elif ambient <= 20:
        add(26, "cool_air", "屋里微微有点凉，手脚还暖和", "neutral")
    elif ambient >= 30:
        add(42, "hot_air", "空气热烘烘的，身上开始出汗", "neutral")


def _add_body_temp_feelings(body_temp: float | None, add: Any) -> None:
    if body_temp is None:
        return
    if body_temp < 32:
        add(100, "hypothermia_severe", "冷到发抖都停了，脑子发木，说话也不利索", "low")
    elif body_temp < 35:
        add(92, "hypothermia", "冷得直打颤，手指发僵，说话有点含糊", "low")
    elif body_temp < 36:
        add(72, "cold_body", "冷得有点打颤，手脚冰凉，想赶紧裹紧暖和起来", "low")
    elif body_temp < 36.2:
        add(55, "cold_body", "身上有点发凉，想把自己裹紧一点", "low")
    elif body_temp >= 40:
        add(100, "hyperthermia_severe", "浑身烫得发晕，心慌没力气，得赶紧降温", "low")
    elif body_temp >= 38:
        add(88, "hyperthermia", "身上烫得厉害，头晕心慌，不太想动", "low")
    elif body_temp > 37.3:
        add(66, "warm_body", "身上有点发烫，人也有点蔫", "low")


def describe_feelings(source: Any, extras: dict[str, Any] | None = None) -> dict[str, Any]:
    """source 可为 LifeState / service.status() dict；extras 可含 hygiene、comfort、
    body_temp_c、ambient_temp_c、sensory。返回 items + summary，不泄露原始数值。"""
    extras = extras or {}
    items: list[tuple[int, str, dict[str, Any]]] = []
    def add(priority: int, key: str, text: str, tone: str) -> None:
        items.append((int(priority), key, {"id": key, "text": text, "tone": tone}))

    _add_pain(_num(source, "pain", 0.0), add, extras)
    energy = _num(source, "energy", 0.7)
    if energy <= 0.10:
        add(100, "drained", "困得眼皮发沉，整个人像被抽走了电", "low")
    elif energy < 0.25:
        add(80, "sleepy", "眼皮有点沉，身上也有点没劲", "low")
    elif energy < 0.42:
        add(55, "tired", "有点累，做什么都提不起劲", "low")
    elif energy >= 0.78:
        add(20, "bright", "精神还不错，脑子转得动", "good")

    slept = _last_sleep_minutes(source)
    if slept is not None:
        if slept < 300:
            add(85, "sleep_debt", "昨晚睡得太少，脑袋有点昏沉", "low")
        elif slept < 420:
            add(62, "sleep_short", "昨晚没太睡够，还有点像没开机", "low")
        elif slept >= 480 and energy >= 0.5:
            add(18, "rested", "昨晚睡得够，身上是松的", "good")

    satiety = _num(source, "satiety", 1.0)
    if satiety < 0.15:
        add(92, "very_hungry", "饿得有点发慌，肚子空空的", "low")
    elif satiety < 0.30:
        add(74, "hungry", "肚子有点空，想吃点东西", "low")
    elif satiety > 1.10:
        add(70, "stuffed", "吃得太撑了，胃里胀胀的", "low")
    elif satiety > 1.0:
        add(48, "full", "有点撑，想慢慢缓一会儿", "neutral")

    hydration = _num(source, "hydration", 1.0)
    if hydration < 0.20:
        add(78, "parched", "嘴巴干得厉害，身体叫我去找水", "low")
    elif hydration < 0.40:
        add(58, "thirsty", "嘴里有点干，想喝口水", "low")

    stress = _num(source, "stress", 0.2)
    if stress > 0.75:
        add(82, "tense", "心里有点发紧，像有什么事情放不下", "low")
    elif stress > 0.55:
        add(56, "uneasy", "有点心神不宁，静不太下来", "low")
    elif stress < 0.22 and energy >= 0.45:
        add(16, "calm", "心里挺平静，身上也松快", "good")

    bladder = _num(source, "bladder", 0.0)
    bowel = _num(source, "bowel", 0.0)
    if max(bladder, bowel) > 0.85:
        add(76, "toilet", "有点憋，想先去趟洗手间", "alert")
    elif max(bladder, bowel) > 0.65:
        add(44, "urge", "有点想上厕所，不过还能再缓一会儿", "neutral")
    if _num(source, "bowel_irritation", 0.0) > 0.3:
        add(60, "belly", "肚子有点闹，得留意别跑太快", "low")

    eye = _vital(source, "eye_strain", 0.0)
    if eye > 0.68:
        add(70, "eyes", "眼睛又酸又涩，想闭一会儿", "low")
    elif eye > 0.42:
        add(42, "eyes_light", "眼睛有点累，看东西没那么舒服", "low")
    _add_exercise_feelings(source, extras, add)
    mood = _num(source, "mood", 0.6)
    if mood < 0.30:
        add(58, "down", "心里有点低落，不太想说话", "low")
    elif mood > 0.78 and stress < 0.4:
        add(22, "light", "心里挺轻快，想说点什么", "good")

    hygiene = extras.get("hygiene")
    if hygiene is not None:
        try:
            hygiene = float(hygiene)
        except (TypeError, ValueError):
            hygiene = None
    if hygiene is not None:
        if hygiene < 0.25:
            add(77, "sticky", "身上黏黏的，很想冲个澡", "low")
        elif hygiene < 0.45:
            add(52, "not_fresh", "身上不太清爽，想洗个澡换身衣服", "low")
        elif hygiene >= 0.85:
            add(18, "fresh", "身上清清爽爽的，挺舒服", "good")

    comfort = extras.get("comfort")
    if comfort is not None:
        try:
            comfort = float(comfort)
        except (TypeError, ValueError):
            comfort = None
    if comfort is not None and comfort < 0.32:
        add(48, "uncomfortable", "衣服贴着皮肤不太舒服，身上有点闷", "low")

    body_temp = extras.get("body_temp_c")
    ambient = extras.get("ambient_temp_c")
    try:
        body_temp = float(body_temp) if body_temp is not None else None
    except (TypeError, ValueError):
        body_temp = None
    try:
        ambient = float(ambient) if ambient is not None else None
    except (TypeError, ValueError):
        ambient = None
    _add_body_temp_feelings(body_temp, add)
    _add_ambient_feelings(ambient, add)

    items.sort(key=lambda row: (-row[0], row[1]))
    top = [row[2] for row in items[:4]]
    summary = "；".join(x["text"] for x in top) + "。" if top else "状态平稳，没什么特别的感觉。"
    return {"items": top, "summary": summary,
            "positive": bool(top) and all(x.get("tone") == "good" for x in top)}
