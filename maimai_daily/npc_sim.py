"""v0.56 NPC 三档：默认相遇记录；advanced 自动并行 NPC 人生（有界次数）."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from maimai_daily.host_adapter import host_generate
from maimai_daily.summary import model_response_text
from maimai_daily.timeutil import local_dt, owner_tz
from maimai_daily.world import WorldStore
from maimai_daily.world_people import person_address

NPC_MODES = ("off", "encounter", "advanced")


def _day(now: float, plugin: Any) -> str:
    return local_dt(now, owner_tz(plugin)).strftime("%Y-%m-%d")


def _pick_person(people: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if not people:
        return None
    return sorted(people.values(),
                  key=lambda p: (float(p.get("last_life_at") or 0.0), str(p.get("id") or "")))[0]


def _life_prompt(person: dict[str, Any]) -> str:
    recent = "；".join(str(x.get("text") or "")[:100]
                       for x in (person.get("life_log") or [])[-3:])
    return (
        "这是后台的 NPC 生活模拟，不是给麦麦的聊天消息。"
        "请给下面这个普通人写今天的一小段他自己的生活动态。"
        "第三人称、自然口语、50–120字；只写普通日常（工作、吃饭、休息、邻里等）；"
        "不要提到麦麦或用户；不要写真实姓名、地址、电话、账号或任何隐私；"
        "不要做医疗诊断。只输出那一句，不要JSON。\n"
        f"人物：{person_address(person)}（{person.get('name') or ''}），"
        f"职业 {person.get('occupation') or '不详'}，关系 {person.get('relation') or '相识'}。"
        + (f"最近：{recent}" if recent else "")
    )


async def maybe_auto_npc_life(plugin: Any, svc: Any, now: float) -> dict[str, Any] | None:
    """advanced 档才会调用；auto 次数按成功生成的次数计，主动相遇不经过这里."""
    cfg = plugin.config.world
    if str(getattr(cfg, "npc_mode", "encounter") or "encounter").lower() != "advanced":
        return None
    try:
        limit = max(0, min(24, int(getattr(cfg, "npc_daily_auto_simulations", 2) or 0)))
    except (TypeError, ValueError):
        return None
    if limit <= 0:
        return None
    st = svc.engine.state
    day = _day(now, plugin)
    count = int(st.npc_auto_count or 0) if st.npc_auto_day == day else 0
    if count >= limit:
        return None
    gap = max(600, int(24 * 3600 / limit))
    last = float(st.last_npc_auto_at or 0.0) if st.npc_auto_day == day else 0.0
    if last and now - last < gap:
        return None
    try:
        store = WorldStore(Path(plugin._data_dir()) / "world_state.json", now)
    except (OSError, ValueError, TypeError):
        return None
    people = store.data.get("people") or {}
    person = _pick_person(people if isinstance(people, dict) else {})
    if person is None:
        return None
    try:
        result = await host_generate(plugin.ctx, plugin.config, _life_prompt(person),
                                     temperature=0.8, max_tokens=220)
    except (TimeoutError, OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        return None
    text = " ".join(model_response_text(result).split()).strip()[:240]
    if not text:
        return None
    try:
        store.person_life_add(str(person.get("id") or ""), now, text, source="auto")
        store.save()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    st.npc_auto_day = day
    st.npc_auto_count = count + 1
    st.last_npc_auto_at = now
    svc.save()
    return {"person_id": person.get("id"), "text": text, "count": count + 1}
