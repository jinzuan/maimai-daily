"""DailyService：把生活线状态机与分层记忆账本编排在一个持久化目录。"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Callable

from .core import (EXCRETION_MAX, LifeEngine, LifeState, SATIETY_MAX, dehydration_band,
                   excretion_band, excretion_buff, hydration_band, hydration_buff,
                   satiety_band, satiety_buff)
from .memory_log import MemoryLedger
from .hormones import bump_hormones, hormone_summary
from .fitness import fitness_summary
from .nutrition import nutrition_report
from .vitals import digestion_summary, vitals_summary
from .cognition import cognitive_status
from .schedule import due_hints, schedule_for_date, sleep_regularity, sleep_debt_hours
from .guardian import is_dead, settle_if_fatal
from .injury import heal_injuries, injury_summary
from .metric_history import HISTORY_NAME, append_sample
from .data_guard import backup_data_files, load_state_with_recovery
from .sync_lock import STATE_LOCK
from .sleep_system import (choose_wake_style, sleepiness_label, sleepiness_percent,
                           sleepiness_score, sleepiness_state_for_score, cold_wake_chance)


class DailyService:
    """无 MaiBot 依赖的领域服务；插件层只调用这里，不直接摸状态文件。"""

    def __init__(self, data_dir: str | Path, engine: LifeEngine, memory: MemoryLedger,
                 clock: Callable[[], float]):
        self.dir = Path(data_dir)
        self.engine = engine
        self.memory = memory
        self.clock = clock

    @classmethod
    def open(cls, data_dir: str | Path, *, today: str,
             clock: Callable[[], float]) -> "DailyService":
        d = Path(data_dir)
        d.mkdir(parents=True, exist_ok=True)
        for stale in ("life_state.json.tmp", "memory.json.tmp"):
            stale_path = d / stale
            try:
                if stale_path.exists():
                    stale_path.unlink()
            except OSError:
                pass
        state_path = d / "life_state.json"
        memory_path = d / "memory.json"
        engine, recovery = load_state_with_recovery(d, today, clock())
        memory = MemoryLedger.load(memory_path) if memory_path.exists() else MemoryLedger(now_date=today)
        memory.today = today
        service = cls(d, engine, memory, clock)
        service.recovery = recovery
        if not (d / HISTORY_NAME).exists():
            try:
                append_sample(d / HISTORY_NAME, engine.state, clock())
            except (OSError, ValueError, TypeError):
                pass
        try:
            backup_data_files(d, now=clock())
        except OSError:
            pass
        return service

    def save(self) -> None:
        with STATE_LOCK:
            self.engine.save(self.dir / "life_state.json")
            self.memory.save(self.dir / "memory.json")

    def public_summary(self, day: str | None = None) -> str:
        entry = self.memory.data["public_days"].get(day or self.memory.today) or {}
        return str(entry.get("text") or "")

    def export_public_report(self) -> dict[str, Any]:
        """给日报只读的公开版快照：只含她明确愿意公开的 public_days。"""
        payload = {"date": self.memory.today,
                   "days": {d: str(e.get("text") or "") for d, e in self.memory.data["public_days"].items()}}
        path = self.dir / "public_report.json"
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return payload

    def add_day_note(self, text: str, kind: str = "note") -> None:
        """写当天小记并落盘（生活圈/维护动作共用）。"""
        self.engine.add_note(self.clock(), text, kind)
        self.save()

    def ensure_date(self, today: str) -> bool:
        """跨日翻篇：只在日期变化时更新日期并清掉旧日计划；保留睡觉状态和未整理小记。"""
        old = self.engine.state.date
        if not today or today == old:
            return False
        now = self.clock()
        self.engine.state.date = today
        self.memory.today = today
        self.engine.state.plans = []
        self.engine.state.pending_next_thought = False
        event = {"ts": now, "kind": "day_rollover", "text": f"从 {old} 翻到 {today}，新的一天"}
        self.engine.state.events.append(event)
        self.engine.state.day_buffer.append({"ts": now, "text": event["text"]})
        self.save()
        return True

    def start_day(self, plans: list[str], energy: float | None = None) -> dict[str, Any]:
        now = self.clock()
        self.engine.start_day(now, self.memory.today, plans, energy=energy)
        self.save()
        return {"plans": plans, "energy": self.engine.state.energy}

    def start_activity(self, text: str, expected_minutes: int, interruptibility: float = 0.5,
                       kind: str = "general", intensity: float = 0.5) -> None:
        self.engine.start_activity(self.clock(), text, expected_minutes, interruptibility, kind,
                                   intensity)
        self.save()

    def finish_activity(self, outcome: str = "done") -> dict[str, Any] | None:
        act = self.engine.state.activity
        kind = str(getattr(act, "kind", "") or "")
        now = self.clock()
        minutes = int((now - float(getattr(act, "started_at", 0) or now)) / 60) if act else 0
        r = self.engine.finish_activity(now, outcome)
        if r is not None:
            self.save()
            if outcome == "done" and kind == "exercise" and minutes > 0:
                try:
                    from maimai_daily.world import WorldStore
                    path = self.dir / "world_state.json"
                    if path.exists():
                        store = WorldStore(path, now)
                        sweat = store.apply_sweat(minutes, kind, now)
                        store.save()
                        r["hygiene"] = sweat.get("hygiene")
                except (OSError, ValueError, TypeError):
                    pass
        return r

    def accept_request(self, text: str, source: str, estimated_minutes: int) -> dict[str, Any]:
        r = self.engine.accept_request(self.clock(), text, source, estimated_minutes)
        self.save()
        return r

    def decline_request(self, text: str, source: str) -> None:
        self.engine.decline_request(self.clock(), text, source)
        self.save()

    def eat(self, text: str = "吃了点东西", satiety_gain: float = 0.25, cost: float = 0.0,
            mood_gain: float = 0.02) -> dict[str, Any]:
        r = self.engine.eat(self.clock(), text, satiety_gain, cost, mood_gain)
        self.save()
        return r

    def use_toilet(self, kind: str = "both") -> dict[str, Any]:
        r = self.engine.use_toilet(self.clock(), kind)
        self.save()
        return r

    def drink(self, amount_ml: int = 250) -> dict[str, Any]:
        r = self.engine.drink(self.clock(), amount_ml)
        self.save()
        return r

    def record_food_nutrition(self, nutrition: dict[str, float],
                              glycemic_load: float | None = None,
                              satiety_hours: float | None = None) -> None:
        if not nutrition and glycemic_load is None and satiety_hours is None:
            return
        self.engine.add_nutrition(nutrition or {}, glycemic_load, satiety_hours)
        st = self.engine.state
        carb = float((nutrition or {}).get("carb_g", 0.0))
        sugar = float((nutrition or {}).get("sugar_g", 0.0))
        salt = float((nutrition or {}).get("salt_mg", 0.0))
        bump_hormones(st, {"insulin": min(0.20, (sugar + carb * 0.4) / 50.0 * 0.08)})
        if salt > 0:
            st.hydration = round(max(0.0, min(1.2, st.hydration - min(0.15, salt * 0.00002))), 3)
        self.save()

    def start_sleep(self, expected_wake_at: float, stage: str = "light_sleep",
                    onset_minutes: float = 0.0) -> None:
        self.engine.start_sleep(self.clock(), expected_wake_at, stage,
                                onset_minutes=onset_minutes)
        self.save()

    def start_doze(self) -> bool:
        did = self.engine.start_doze(self.clock())
        if did:
            self.save()
        return did

    def sleep_progress(self, allow_auto_doze: bool = True) -> dict[str, Any]:
        """由 watcher 每 30s 调用：推进睡眠周期 / 打盹 / 偶发梦。"""
        r = self.engine.sleep_progress(self.clock(), rng=random,
                                       allow_auto_doze=allow_auto_doze)
        auto = self.engine.maybe_auto_wake(self.clock())
        if auto:
            r = {**r, **auto}
            self.engine.state.pending_next_thought = True
        if r:
            self.save()
        return r

    def settle_activity_progress(self) -> dict[str, float]:
        """进行中活动按已过时间逐步结算；返回本次入账的增量。"""
        r = self.engine.settle_activity_progress(self.clock())
        if r:
            self.save()
        return r

    def wake_up(self, continue_sleep_until: float | None = None,
                wake_style: str | None = None) -> dict[str, Any]:
        if wake_style is None and continue_sleep_until is None:
            wake_style = choose_wake_style(random)
        r = self.engine.wake_up(self.clock(), continue_sleep_until,
                                wake_style=wake_style or "slow")
        if r.get("woke") and self.engine.state.sleep_log:
            last = self.engine.state.sleep_log[-1]
            r["sleep_quality"] = last.get("quality")
            r["sleep_hours"] = round(float(last.get("slept_minutes", 0)) / 60.0, 2)
            r["sleep_regularity"] = sleep_regularity(self.engine.state.sleep_log)
        self.save()
        return r

    def tick(self) -> dict[str, bool]:
        info = due_hints(self.engine.state, self.clock())
        self.save()
        return info

    def advance_needs(self, scene_effects: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """时间漂移（≥10 分钟才结算一次，通知/展示由调用方决定）。"""
        if is_dead(self.dir):
            return None
        self._maybe_living_allowance(self.clock())
        from .needs import apply_time_drift
        changed = apply_time_drift(self.engine.state, self.clock(), scene_effects)
        if changed is not None and self.engine.state.urge_wake:
            self.engine.state.urge_wake = False
            woke = self.engine.wake_up(self.clock())
            if woke.get("woke"):
                self.engine.add_note(self.clock(), "半夜被尿意或便意憋醒了", "urge_wake")
                changed["urge_woke"] = True
        if changed is not None:
            env = self._apply_room_environment(float(changed.get("dt_hours") or 0.0))
            self._maybe_cold_wake(changed)
            self._charge_facility_fee(float(changed.get("dt_hours") or 0.0))
            heal_injuries(self.engine.state, self.clock())
            settle_if_fatal(self, self.clock())
            self.save()
            try:
                append_sample(self.dir / HISTORY_NAME, self.engine.state, self.clock(), env=env)
            except (OSError, ValueError, TypeError):
                pass
        return changed

    def _maybe_living_allowance(self, now: float) -> None:
        path = self.dir / "world_state.json"
        if not path.exists():
            return
        try:
            from .living_allowance import ensure_monthly_allowance
            from .world import WorldStore
            store = WorldStore(path, now)
            result = ensure_monthly_allowance(store, self.engine.state, now)
            if result.get("success"):
                from .living_allowance import ALLOWANCE_EVENT
                self.engine.add_note(now, ALLOWANCE_EVENT, "allowance")
            if result.get("success") or result.get("labels_updated"):
                store.save()
                self.save()
        except (OSError, ValueError, TypeError, KeyError):
            return

    def _maybe_cold_wake(self, changed: dict[str, Any]) -> None:
        """睡着时核心体温低到一定程度 → 按概率被冻醒；是否继续睡由她决定。"""
        st = self.engine.state
        stage = str(getattr(getattr(st, "sleep", None), "stage", "awake"))
        if stage not in ("light_sleep", "deep_sleep", "rem_sleep"):
            return
        core = float((getattr(st, "env_adaptation", None) or {}).get("core_temp_c") or 0.0)
        chance = cold_wake_chance(core, stage)
        if chance <= 0.0 or random.random() >= chance:
            return
        woke = self.engine.wake_up(self.clock(), wake_style="startled")
        if woke.get("woke"):
            self.engine.add_note(self.clock(), "冷得发抖，夜里被冻醒了", "cold_wake")
            changed["cold_woke"] = True

    def _apply_room_environment(self, dt_hours: float) -> dict[str, Any] | None:
        """当前场景有 environment 时，把温湿度/空气接到 needs/cognition/sleep。"""
        path = self.dir / "world_state.json"
        if dt_hours <= 0 or not path.exists():
            return None
        try:
            from .world import WorldStore
            from .world_environment import apply_environment_effects
            store = WorldStore(path, self.clock())
            sid = (store.data.get("current_location") or {}).get("location_id") or ""
            env = ((store.data.get("scenes") or {}).get(sid) or {}).get("environment")
            if isinstance(env, dict):
                asleep = str(getattr(self.engine.state.sleep, "stage", "awake")) != "awake"
                avatar = store.avatar_status()
                apply_environment_effects(
                    self.engine.state, env, dt_hours, asleep=asleep,
                    core_temp_c=avatar.get("body_temp_c"))
                return env
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _charge_facility_fee(self, dt_hours: float) -> None:
        """按当前场景通电设施的粗估功率扣电费（0.6元/kWh，非电表）。"""
        if dt_hours <= 0:
            return
        path = self.dir / "world_state.json"
        if not path.exists():
            return
        try:
            from .world import WorldStore
            from .world_facilities import facility_burden, tick_facility_consumables
            from .timeutil import local_dt
            now = self.clock()
            store = WorldStore(path, now)
            sid = (store.data.get("current_location") or {}).get("location_id") or ""
            scene = (store.data.get("scenes") or {}).get(sid) or {}
            burden = facility_burden(scene, local_dt(now).month)
            hours = min(12.0, float(dt_hours))
            cost = round(float(burden.get("yuan_per_hour") or 0.0) * hours, 2)
            if not getattr(self, "facility_fee_enabled", True):
                cost = 0.0
            consum = tick_facility_consumables(scene, hours, now)
            used_l = float(consum.get("water_l") or 0.0)
            if used_l > 0:
                store.data["facility_water_used_l"] = round(
                    float(store.data.get("facility_water_used_l") or 0.0) + used_l, 2)
            for text in consum.get("events") or []:
                store.add_ledger("facility_consumable", "facility", 1, 0.0, now, text)
            if cost <= 0:
                if used_l > 0 or consum.get("events"):
                    store.save()
                return
            self.engine.state.money = round(
                max(0.0, float(self.engine.state.money) - cost), 2)
            store.add_ledger("facility_fee", "electricity", 1, cost, now,
                             f"设施电费粗估 {burden.get('total_w')}W×{hours:.2f}h")
            store.save()
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def consume_next_thought(self) -> bool:
        due = self.engine.consume_next_thought()
        if due:
            self.save()
        return due

    def record_daily_summary(self, text: str, tags: list[str] | None = None, importance: float = 0.5,
                             mood: str = "", public_text: str = "") -> dict[str, Any]:
        entry = self.memory.add_daily_summary(self.memory.today, text, tags, importance, mood)
        if public_text.strip():
            self.memory.add_public_summary(self.memory.today, public_text.strip())
        self.memory.prune(self.memory.today)
        self.memory.prune_public(self.memory.today)
        self.save()
        self.export_public_report()
        return entry

    def day_review_material(self, limit: int = 30) -> list[str]:
        """给模型压每日小结用的今日小记文本（已是摘要事件，不含聊天原文）。"""
        items = self.engine.state.day_buffer[-max(1, min(int(limit), 80)):]
        return [str(x.get("text") or "").strip() for x in items if str(x.get("text") or "").strip()]

    def day_review_entries(self, limit: int = 30) -> list[dict[str, Any]]:
        """带全局序号的当天小记，供 life_daynote_edit 精确定位。"""
        buf = self.engine.state.day_buffer
        entries = [{"index": i, "text": str(x.get("text") or "").strip()}
                   for i, x in enumerate(buf) if str(x.get("text") or "").strip()]
        return entries[-max(1, min(int(limit), 80)):]

    def edit_day_buffer(self, index: int, text: str | None = None) -> dict[str, Any]:
        r = self.engine.edit_day_buffer(index, text)
        self.save()
        return r

    def edit_memory(self, kind: str, key: str, text: str = "", *, title: str = "",
                    delete: bool = False) -> dict[str, Any]:
        r = self.memory.edit_memory(kind, key, text, title=title, delete=delete)
        self.save()
        if (kind or "").strip().lower() == "public_day":
            self.export_public_report()
        return r

    def search_memory(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        """检索并持久化 access_count（被想起的次数要真的记下）。"""
        clarity = cognitive_status(self.engine.state).get("recall_clarity", 1.0)
        hits = self.memory.search(query, limit, clarity=clarity)
        if hits:
            self.save()
        return hits

    def status(self) -> dict[str, Any]:
        st = self.engine.state
        act = st.activity
        now = self.clock()
        nutrition = st.nutrition_today if st.nutrition_date == st.date else {}
        nutrient_info = nutrition_report(nutrition, getattr(st, "nutrition_reserves", None))
        injury = injury_summary(st, self.clock())
        sleep_score = sleepiness_score(st, now)
        allowance_note = next((str(e.get("text") or "") for e in reversed(st.events)
                               if e.get("kind") == "allowance"), "")
        return {
            "date": st.date, "phase": st.phase, "sleep_stage": st.sleep.stage,
            "longterm_health": {"day": st.longterm_day,
                                "age_years": st.longterm_age_years,
                                "chronic_risk": dict(st.chronic_risk)},
            "sleep_kind": st.sleep.kind if st.sleep.stage != "awake" else "",
            "sleep_cycle": st.sleep.cycle,
            "sleep_settlement": {
                "credited_seconds": round(float(st.sleep.recovery_credited_seconds or 0), 1),
                "cap_seconds": 9 * 3600, "last_recovery_at": st.sleep.last_recovery_at},
            "sleepiness": sleep_score,
            "sleepiness_state": sleepiness_state_for_score(sleep_score),
            "last_dream": st.last_dream,
            "energy": st.energy, "mood": st.mood, "social_battery": st.social_battery,
            "share_urge": st.share_urge, "last_share_event": st.last_share_event,
            "last_share_qzone_at": st.last_share_qzone_at,
            "share_qzone_day": st.share_qzone_day, "share_qzone_count": st.share_qzone_count,
            "group_share_day": st.group_share_day, "group_share_count": st.group_share_count,
            "last_group_share_at": st.last_group_share_at,
            "last_group_share_message_id": st.last_group_share_message_id,
            "outreach_day": st.outreach_day, "outreach_counts": dict(st.outreach_counts),
            "last_outreach_at": st.last_outreach_at,
            "last_outreach_nudge_at": st.last_outreach_nudge_at,
            "outreach_nudge_day": st.outreach_nudge_day,
            "outreach_nudge_count": st.outreach_nudge_count,
            "outreach_log": list(st.outreach_log[-30:]),
            "mood_reasons": list(st.mood_reasons[-10:]),
            "satiety": st.satiety, "satiety_percent": round(st.satiety * 100),
            "satiety_state": satiety_band(st.satiety),
            "activity_blocked": bool(satiety_buff(st.satiety).get("activity_blocked")),
            "satiety_max": SATIETY_MAX, "satiety_buff": satiety_buff(st.satiety),
            "bladder": st.bladder, "bladder_percent": round(st.bladder * 100),
            "bowel": st.bowel, "bowel_percent": round(st.bowel * 100),
            "bladder_state": excretion_band(st.bladder),
            "bowel_state": excretion_band(st.bowel),
            "bowel_irritation": st.bowel_irritation,
            "excretion_max": EXCRETION_MAX,
            "excretion_buff": excretion_buff(max(st.bladder, st.bowel)),
            "hydration": st.hydration, "hydration_percent": round(st.hydration * 100),
            "hydration_state": hydration_band(st.hydration),
            "hydration_buff": hydration_buff(st.hydration),
            "dehydration": st.dehydration,
            "dehydration_percent": round(st.dehydration * 100),
            "dehydration_state": dehydration_band(st.dehydration),
            "diarrhea_count": st.diarrhea_count,
            "hormones": hormone_summary(st),
            "fitness": fitness_summary(st, self.clock()),
            "last_exercise": st.exercise_log[-1] if st.exercise_log else None,
            "nutrition": nutrient_info,
            "nutrition_feelings": nutrient_info.get("feelings", []),
            "glycemic_load_today": st.glycemic_load_today if st.nutrition_date == st.date else 0.0,
            "blood_glucose": st.blood_glucose,
            "satiety_decay_hours": st.satiety_decay_hours,
            "vitals": vitals_summary(st, self.clock()), "cognition": cognitive_status(st),
            "digestion": digestion_summary(st),
            "money": st.money, "allowance_note": allowance_note, "health": st.health,
            "stress": st.stress, "weight": st.weight, "height_cm": st.height_cm,
            "activity": act.text if act else None,
            "activity_settlement": ({
                "kind": act.kind, "expected_minutes": act.expected_minutes,
                "elapsed_minutes": round(max(0.0, now - float(
                    act.started_at if act.started_at is not None else now)) / 60, 1),
                "settled_ratio": round(float(act.settled_ratio or 0), 3)} if act else None),
            "plans": [p.text for p in st.plans if not p.done],
            "open_commitments": sum(1 for c in st.commitments if c.status == "accepted"),
            "due_followups": sum(1 for c in st.commitments if c.status == "accepted"
                                 and c.follow_up_at is not None and c.follow_up_at <= self.clock()),
            "pending_next_thought": st.pending_next_thought,
            "schedule_today": schedule_for_date(st.schedule, st.date),
            "schedule_count": len(st.schedule),
            "sleep_log_count": len(st.sleep_log),
            "sleep_regularity": sleep_regularity(st.sleep_log),
            "sleep_debt_hours": sleep_debt_hours(st.sleep_log, now),
            "last_sleep": st.sleep_log[-1] if st.sleep_log else None,
            "pain": injury["pain"], "pain_band": injury["pain_band"],
            "injuries": injury["injuries"],
        }
