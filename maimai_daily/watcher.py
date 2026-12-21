"""生活线 watcher：纯代码计时与到期提醒（从 plugin.py 抽出，便于测试与维护）。"""
from __future__ import annotations

import asyncio
from datetime import datetime
import json
import logging
from pathlib import Path
import time

from maimai_daily.schedule import (activity_auto_close_due, due_hints, idle_nudge_due,
    summary_nudge_due, memory_cleanup_due, share_nudge_due, is_quiet_hour)
from maimai_daily.courses import due_obligations
from maimai_daily.world import WorldStore
from maimai_daily.feelings import describe_feelings
from maimai_daily.world_due import due_events
from maimai_daily.timeutil import owner_tz
from maimai_daily.mc_activity import read_mc_session_signal, sync_minecraft_activity

logger = logging.getLogger(__name__)

HINT_KEYS = ("wake_due", "activity_overrun", "next_thought_due")


def load_watcher_dedupe(path: str | Path) -> dict:
    """Persisted hint/world dedupe state so a plugin runtime reload does not re-remind."""
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return obj if isinstance(obj, dict) else {}


def save_watcher_dedupe(path: str | Path, payload: dict) -> bool:
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
        return True
    except (OSError, ValueError, TypeError):
        return False


class DailyWatcherMixin:
    def _current_scene_effects(self, state=None, now=None) -> dict[str, float]:
        if not getattr(self.config.world, "enabled", False):
            return {}
        try:
            now = time.time() if now is None else float(now)
            store = WorldStore(self._data_dir() / "world_state.json", now)
            effects = dict(store.scene_effects())
            if state is not None:
                hour = datetime.now(self._timezone()).hour
                for key, value in store.current_sensory_effects(now, hour, state).items():
                    effects[key] = round(effects.get(key, 0.0) + value, 4)
            return effects
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return {}

    def _advance_world_if_due(self, svc, now: float) -> None:
        """每 300s 最多一次低开销世界推进：天气/植物/租赁/avatar 衣物体温/hygiene。"""
        if not getattr(self.config.world, "enabled", False):
            return
        last = float(getattr(self, "_last_world_advance_at", 0.0) or 0.0)
        if now - last < 300.0:
            return
        self._last_world_advance_at = now
        try:
            store = WorldStore(self._data_dir() / "world_state.json", now)
            dt_now = datetime.now(self._timezone())
            store.advance_world(now, dt_now.month, dt_now.hour)
            store.save()
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            logger.debug("world tick skipped", exc_info=True)

    def _current_feeling_line(self, svc, now: float | None = None) -> str:
        try:
            status = svc.status()
            extras = {}
            sensory = None
            if getattr(self.config.world, "enabled", False):
                now = time.time() if now is None else float(now)
                store = WorldStore(self._data_dir() / "world_state.json", now)
                avatar = store.avatar_status()
                dt_now = datetime.now(self._timezone())
                snap = store.snapshot(now, dt_now.month, dt_now.hour, svc.engine.state)
                extras = {"hygiene": avatar.get("hygiene"), "comfort": avatar.get("comfort"),
                          "body_temp_c": avatar.get("body_temp_c"),
                          "ambient_temp_c": snap.get("ambient_temp_c"), "now": now,
                          "environment": snap.get("environment")}
                sensory = snap.get("sensory")
            result = describe_feelings(status, extras)
            bits = [str(result.get("summary") or "")]
            if sensory and sensory.get("items"):
                bits.append("周围：" + "；".join(
                    str(x.get("text") or "") for x in sensory["items"][:2]))
            return " ".join(x for x in bits if x)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError):
            return ""

    def _with_feelings(self, intent: str) -> str:
        try:
            svc, err = self._service_or_error()
            if svc is not None and not err and "此刻的感觉" not in intent:
                feeling = self._current_feeling_line(svc)
                if feeling:
                    return intent.rstrip() + "\n此刻的感觉：" + feeling
        except (AttributeError, TypeError, ValueError):
            pass
        return intent

    def _due_world_events(self, now: float) -> list[dict]:
        if not getattr(self.config.world, "enabled", False):
            return []
        try:
            store = WorldStore(self._data_dir() / "world_state.json", now)
            return due_events(store, now)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return []

    async def _nudge_due_world_timers(self, svc, now: float, hour: int, st) -> None:
        try:
            if str(getattr(getattr(st, "sleep", None), "stage", "awake")) != "awake":
                return
            if is_quiet_hour(hour, int(self.config.autonomy.quiet_start_hour),
                             int(self.config.autonomy.quiet_end_hour)):
                return
            events = self._due_world_events(now)
            seen = set(getattr(self, "_last_world_due_keys", set()) or set())
            fresh = [e for e in events if e["key"] not in seen][:5]
            if not fresh:
                self._last_world_due_keys = {e["key"] for e in events}
                return
            lines = "\n".join("· " + e["text"] for e in fresh)
            delivered = await self._proactive_due(
                "到点的内部提醒（不是群聊消息）：\n" + lines +
                "\n按自己的状态处理，不用向群里解释内部流程。", "daily life due_timers")
            if delivered:
                self._last_world_due_keys = seen | {e["key"] for e in fresh}
        except (AttributeError, TypeError, ValueError):
            logger.debug("due timer reminder skipped", exc_info=True)

    async def _handle_due_obligations(self, svc, now: float) -> None:
        state = svc.engine.state
        due_obs = due_obligations(state, now, tz=owner_tz(self))
        due_keys = {o["key"] for o in due_obs}
        seen_obs = set(getattr(self, "_last_obligation_due_keys", set()) or set())
        fresh_obs = [o for o in due_obs if o["key"] not in seen_obs]
        if fresh_obs:
            rows = "；".join(
                f"{'必修' if o.get('required', True) else '可选'}{o['name']}"
                f"（{o['start']}-{o['end']}，{o['location_id'] or '地点待定'}）"
                for o in fresh_obs[:3])
            delivered = await self._proactive_due(
                f"外部日程到点了：{rows}。要不要去、认真听、走神、玩手机还是请假，你自己决定"
                "（life_lesson：mode=focus/daydream/phone/sleep 或 action=skip/missed）。",
                "daily life obligation_due")
            if delivered:
                self._last_obligation_due_keys = seen_obs | due_keys
        elif not due_obs:
            self._last_obligation_due_keys = set()

    def _watch_dedupe_load(self) -> tuple[Path, dict[str, bool], dict]:
        dedupe_path = self._data_dir() / "watcher_dedupe.json"
        saved = load_watcher_dedupe(dedupe_path)
        raw_hints = saved.get("hints") if isinstance(saved.get("hints"), dict) else {}
        last: dict[str, bool] = {k: bool(raw_hints.get(k)) for k in HINT_KEYS}
        raw_world = saved.get("world_due_keys") if isinstance(saved.get("world_due_keys"), list) else []
        raw_ob = (saved.get("obligation_due_keys")
                  if isinstance(saved.get("obligation_due_keys"), list) else [])
        self._last_world_due_keys = {str(x) for x in raw_world}
        self._last_obligation_due_keys = {str(x) for x in raw_ob}
        return dedupe_path, last, self._watch_dedupe_snapshot(last)

    def _watch_dedupe_snapshot(self, last: dict[str, bool]) -> dict:
        return {
            "hints": {k: bool(last.get(k)) for k in HINT_KEYS},
            "world_due_keys": sorted(str(x) for x in
                                      (getattr(self, "_last_world_due_keys", set()) or set())),
            "obligation_due_keys": sorted(str(x) for x in
                                           (getattr(self, "_last_obligation_due_keys", set()) or set())),
        }

    def _watch_dedupe_save(self, dedupe_path: Path, last: dict[str, bool], persisted: dict) -> dict:
        snapshot = self._watch_dedupe_snapshot(last)
        if snapshot != persisted:
            save_watcher_dedupe(dedupe_path, snapshot)
            persisted = snapshot
        return persisted

    def _sync_mc_activity(self, svc, now: float) -> bool:
        out = sync_minecraft_activity(svc.engine, now, read_mc_session_signal(self._data_dir()))
        if out:
            logger.info("minecraft activity sync: %s %s", out.get("action"), out.get("text"))
        return bool(out)

    @staticmethod
    def _log_sleep_progress(changes: dict) -> None:
        if changes:
            logger.info("sleep progress: %s", changes)

    @staticmethod
    def _apply_hint_dedupe(last: dict[str, bool], hints: dict, delivered_hints: set[str]) -> None:
        for key in HINT_KEYS:
            if not hints.get(key):
                last[key] = False
        for key in delivered_hints:
            last[key] = True

    async def _watch_loop(self) -> None:
        """纯代码计时器；只在到期且状态发生跳变时投递一次主动唤醒。"""
        dedupe_path, last, persisted = self._watch_dedupe_load()
        while True:
            try:
                await asyncio.sleep(30)
                svc, err = self._service_or_error()
                if err or svc is None:
                    continue
                now = time.time()
                self._advance_world_if_due(svc, now)
                need_changes = svc.advance_needs(self._current_scene_effects(svc.engine.state, now))
                if need_changes and need_changes.get("urge_woke"):
                    await self._proactive_due(
                        "半夜被尿意或便意憋醒了。先上厕所（life_toilet），再看看要不要继续睡；"
                        "别把这种细节发群消息。", "daily life urge_wake")
                self._log_sleep_progress(svc.sleep_progress())
                if activity_auto_close_due(svc.engine.state, now):
                    closed = svc.engine.abandon_activity(now)
                    if closed:
                        svc.save()
                        logger.info("auto-closed overdue activity: %s", closed.get("text"))
                # v0.32: life.activity follows the live Minecraft session signal.
                if self._sync_mc_activity(svc, now):
                    svc.save()
                # 只读算到期提示；不在这里每 30 秒重复写状态文件
                today = self._today()
                if today != svc.engine.state.date:
                    if svc.ensure_date(today) and svc.engine.state.sleep.stage == "awake":
                        await self._proactive_due(
                            "新的一天到了。如果醒着，可以想想今天想做什么并用 life_set_plan 定个大概计划；"
                            "不用向群里报告内部流程。", "daily life date_rollover")
                hints = due_hints(svc.engine.state, time.time())
                delivered_hints: set[str] = set()
                await self._handle_due_obligations(svc, now)
                if hints.get("wake_due") and not last.get("wake_due"):
                    delivered = await self._proactive_due(
                        "现在是睡眠醒来时刻。先判断：醒来还是再睡一会？"
                        "若还没醒就别发群消息；需要继续睡用 life_sleep(action='snooze')，醒来用 life_sleep(action='wake')。"
                        "醒来后再看精力，决定今天要做什么。", "daily life wake_due")
                    if delivered:
                        delivered_hints.add("wake_due")
                if hints.get("activity_overrun") and not last.get("activity_overrun"):
                    delivered = await self._proactive_due(
                        "你原定刚才该结束手头的事，现在超时了。看状态决定继续、收尾、换别的事还是休息；"
                        "可以自然吐槽一句，不必报告内部流程。", "daily life activity_overrun")
                    if delivered:
                        delivered_hints.add("activity_overrun")
                if hints.get("next_thought_due") and not last.get("next_thought_due"):
                    st_now = svc.engine.state
                    next_intent = ("刚才那件事已经结束。现在可以想想接下来干什么：继续计划、试新兴趣、处理答应的事、分享或休息；"
                                   "用 life_activity(action='next') 领取这次待办后再决定。")
                    if (st_now.share_urge >= 0.5 and float(st_now.energy) >= 0.35
                            and float(st_now.social_battery) >= 0.35):
                        next_intent += " 你现在分享欲挺高，想说的话可以顺口在群里说一句。"
                    if st_now.satiety < 0.35:
                        next_intent += " 有点饿了，可以考虑吃点东西（life_eat）。"
                    if st_now.stress >= 0.65:
                        next_intent += " 压力有点大，也可以歇一会。"
                    delivered = await self._proactive_due(
                        next_intent, "daily life next_thought_due")
                    if delivered:
                        delivered_hints.add("next_thought_due")
                st = svc.engine.state
                hour = datetime.now(self._timezone()).hour
                await self._nudge_due_world_timers(svc, now, hour, st)
                if share_nudge_due(st, now, hour,
                                   quiet_start_hour=int(self.config.autonomy.quiet_start_hour),
                                   quiet_end_hour=int(self.config.autonomy.quiet_end_hour)):
                    delivered = await self._proactive_due(
                        "这是内部节拍，不是群聊消息。你心里那点分享欲憋了一阵了——想分享就直接用 reply 在群里自然说一句"
                        "（别编造、别泄露私事）；如果其实不想说，直接结束这轮也行，别只调 wait 等人来问。",
                        "daily life share_nudge")
                    if delivered:
                        st.last_share_nudge_at = now
                        st.share_urge = max(0.0, round(float(st.share_urge) - 0.15, 3))
                        svc.save()
                if st.life_nudge_day != today:
                    st.life_nudge_day = today
                    st.life_nudge_count = 0
                if idle_nudge_due(
                        st, now, hour, today,
                        interval_minutes=int(self.config.autonomy.idle_nudge_minutes),
                        max_per_day=int(self.config.autonomy.max_idle_nudges_per_day),
                        quiet_start_hour=int(self.config.autonomy.quiet_start_hour),
                        quiet_end_hour=int(self.config.autonomy.quiet_end_hour)):
                    delivered = await self._proactive_due(
                        "这是你自己的内部生活节拍，不是有人在群里找你，也不用回群解释。你现在醒着、手头没有在做事。"
                        "按自己的状态做选择：想做事就用 life_activity(action='start') 记下一件（哪怕很短）；想歇着就用 life_sleep(action='start')；"
                        "如果就是想发呆/什么都不做，直接安静结束这轮也行。别只调 wait 等新消息——现在没人找你，等待不会变成行动。",
                        "daily life idle_self_drive")
                    if delivered:
                        st.last_life_nudge_at = now
                        st.life_nudge_count += 1
                        svc.save()
                # 晚间小结提醒：22 点后今天还没写每日小结、且醒着 → 提醒一次（不强制）。
                if summary_nudge_due(st, today, hour, today in (svc.memory.data.get("days") or {})):
                    delivered = await self._proactive_due(
                        "今天快结束了，翻翻 life_day_review 看看今天的小记，按自己的感觉写一条简短的每日小结（life_record_summary）；"
                        "需要草稿可先用 life_summary_draft 起草，自己看过再保存；"
                        "不想写或太累就直说，明天再说也行。不用向群里解释。", "daily life summary_reminder")
                    if delivered:
                        st.last_summary_nudge_day = today
                        svc.save()
                report = svc.memory.budget_report()
                if memory_cleanup_due(st, today, float(report.get("max_ratio", 0.0))):
                    near = "、".join(report.get("near_limit") or ["记忆"]) or "记忆"
                    delivered = await self._proactive_due(
                        f"你的[{near}]记忆空间快满了（记忆空间只提醒、不自动改内容）。请用 life_memory_status 看各层用量，"
                        "用 life_memory_search 翻旧小结/索引，再用 life_memory_edit 自己改写、合并或删掉不重要的；"
                        "用你自己的话整理，不用向群里解释。", "daily life memory_cleanup")
                    if delivered:
                        st.last_memory_nudge_day = today
                        svc.save()
                self._apply_hint_dedupe(last, hints, delivered_hints)
                persisted = self._watch_dedupe_save(dedupe_path, last, persisted)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("麦麦琐事 watcher 异常", exc_info=True)
