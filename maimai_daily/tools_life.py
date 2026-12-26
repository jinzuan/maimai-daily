"""生活线基础工具 mixin（从 plugin.py 抽出，SDK 通过 @Tool 动态注册）。"""
from __future__ import annotations

import asyncio
from datetime import datetime
import json
import logging
import time
from typing import Any

from maibot_sdk import Tool

from maimai_daily.host_adapter import list_host_models, resolve_display_name
from maimai_daily.schedule import (parse_clock, parse_weekday, schedule_conflicts,
                                   schedule_for_date, outreach_eligible)
from maimai_daily.lifeprivacy import visible_life_status
from maimai_daily.world import WorldStore
from maimai_daily.feelings import describe_feelings
from maimai_daily.income_sources import claim_income, list_income_sources
from maimai_daily.timeutil import owner_tz, local_dt
from maimai_daily.sleep_system import default_sleep_minutes
from maimai_daily.injury import add_injury, injury_summary, treat_injury

from maimai_daily.tools_autonomy import ShareAutonomyToolsMixin, _group_send_result

logger = logging.getLogger(__name__)


def _append_state_sense_bits(bits: list[str], status: dict[str, Any]) -> None:
    cognition = status.get("cognition") or {}
    for key, label in (("note", "脑子："), ("speech_style", "语气：")):
        if cognition.get(key):
            bits.append(label + str(cognition[key]))
    nutrient_feelings = status.get("nutrition_feelings") or []
    if nutrient_feelings:
        bits.append("营养感觉：" + "；".join(str(x) for x in nutrient_feelings[:4]))
    reasons = status.get("mood_reasons") or []
    if isinstance(reasons, list) and reasons:
        last = reasons[-1]
        if isinstance(last, dict):
            d = float(last.get("delta") or 0.0)
            bits.append(f"最近心情变化：{str(last.get('reason') or '')[:100]}"
                        f"（{'+' if d >= 0 else ''}{d}）")


def _sleep_status_bits(status: dict[str, Any]) -> list[str]:
    bits: list[str] = []
    if float(status.get("sleep_debt_hours") or 0) >= 0.5:
        bits.append(f"最近7天睡眠债约 {status.get('sleep_debt_hours')} 小时")
    if status.get("sleepiness_state"):
        bits.append(f"困意 {status.get('sleepiness', 0)}/100（{status['sleepiness_state']}）")
    dream = status.get("last_dream")
    if isinstance(dream, dict) and dream.get("text"):
        bits.append("最近做的梦：" + str(dream["text"]) +
                    "（只是梦，不会自动进记忆；想留就用 life_daynote_add(source='dream')，"
                    "想分享就在群里自然说，也可以不记）")
    return bits


def _append_share_bits(bits: list[str], status: dict[str, Any]) -> None:
    if "share_urge" in status:
        bits.append(f"分享欲 {round(float(status.get('share_urge', 0)) * 100)}/100")
    event = status.get("last_share_event")
    if isinstance(event, dict) and event.get("text"):
        bits.append(f"最近可分享的事：{str(event['text'])[:120]}"
                    "（是否分享、发群还是发说说由你决定）")
    if (status.get("share_qzone_day") == status.get("date")
            and status.get("share_qzone_count")):
        bits.append(f"今天已发说说 {status.get('share_qzone_count', 0)} 条")
    if status.get("group_share_day") == status.get("date"):
        bits.append(f"今天群分享 {status.get('group_share_count', 0)} 条（每日2–5）")


class LifeToolsMixin(ShareAutonomyToolsMixin):
    @Tool(
        "life_status",
        brief_description="查看麦麦今天的生活线状态",
        detailed_description="返回当前日期、精力/心情、正在做什么、计划、待办和是否该考虑下一步；不修改状态，不调用模型。",
        parameters={},
    )
    async def tool_life_status(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        if not self.config.plugin.enabled:
            return {"success": False, "description": "disabled", "error": "麦麦琐事插件已停用。"}
        if self._service is None:
            await self._open_service()
        if self._service is None:
            return {"success": False, "description": "state_error", "error": "生活线状态暂时打不开。"}
        try:
            status = self._service.status()
        except Exception:
            logger.exception("life_status failed")
            return {"success": False, "description": "status_error", "error": "读不到生活线状态。"}
        health_info = None
        feelings = None
        sensory = None
        avatar = None
        if getattr(self.config.world, "enabled", False):
            try:
                now = time.time()
                now_dt = datetime.now(self._timezone())
                store = WorldStore(self._data_dir() / "world_state.json", now)
                health_info = store.health_summary()
                avatar = store.avatar_status()
                snap = store.snapshot(now, now_dt.month, now_dt.hour, self._service.engine.state)
                feelings = describe_feelings(status, {
                    "hygiene": avatar.get("hygiene"), "comfort": avatar.get("comfort"),
                    "body_temp_c": avatar.get("body_temp_c"),
                    "ambient_temp_c": snap.get("ambient_temp_c"), "now": now, "environment": snap.get("environment")})
                sensory = snap.get("sensory")
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                health_info = None
        if getattr(self, "ctx", None):
            name = await resolve_display_name(self.ctx, self.config.plugin.display_name)
        else:
            name = self.config.plugin.display_name
        phase_text = "醒着"
        if status.get("phase") == "sleeping":
            phase_text = {"light_sleep": "浅睡中", "deep_sleep": "深睡中",
                          "rem_sleep": "快速眼动（REM）中", "dozing": "打盹中"}.get(
                status.get("sleep_stage"), "睡着")
        elif status.get("phase") == "busy":
            phase_text = "在忙"
        bits = [f"{name} · {status.get('date')} · {phase_text}",
                f"精力 {round(float(status.get('energy', 0)) * 100)}/100",
                f"心情 {round(float(status.get('mood', 0)) * 100)}/100",
                f"社交电量 {round(float(status.get('social_battery', 0)) * 100)}/100"]
        _append_share_bits(bits, status); bits += _sleep_status_bits(status)
        if self.config.stats.enabled:
            satiety_note = {"full": "（有点撑）",
                            "uncomfortable": "（撑得难受，行动受阻）",
                            "hungry": "（有点饿）",
                            "very_hungry": "（很饿，行动受阻）",
                            "comfortable": "（舒适：精力消耗×0.85，心情目标+0.03）"}.get(
                                str(status.get("satiety_state") or ""), "")
            hydration_note = {"very_low": "（干巴得难受）", "low": "（缺水）",
                              "thirsty": "（口渴）", "full": "（喝饱了）",
                              "over": "（喝多了）"}.get(
                                  str(status.get("hydration_state") or ""), "")
            bits += [f"饱腹感 {round(float(status.get('satiety', 0)) * 100)}%{satiety_note}",
                     f"尿意 {status.get('bladder_percent', 0)}%"
                     f"（{status.get('bladder_state', 'normal')}）",
                     f"便意 {status.get('bowel_percent', 0)}%"
                     f"（{status.get('bowel_state', 'normal')}）",
                     f"水分 {status.get('hydration_percent', 0)}%{hydration_note}",
                     f"压力 {round(float(status.get('stress', 0)) * 100)}/100",
                     f"健康 {round(float(status.get('health', 0)) * 100)}/100",
                     f"资金 {status.get('money', 0):.0f}",
                     f"体重 {status.get('weight', 0):.1f}kg"]
            if float(status.get("bowel_irritation", 0)) >= 0.3:
                bits.append("肚子有点闹（便意来得更急）")
            if int(status.get("dehydration_percent", 0)) > 0:
                bits.append(f"脱水 {status.get('dehydration_percent')}%")
            if int(status.get("diarrhea_count", 0)) > 0:
                bits.append(f"腹泻 {status.get('diarrhea_count')} 次")
        bits.append(f"正在：{status['activity']}" if status.get("activity") else "手头没在做")
        plans = status.get("plans") or []
        bits.append("计划：" + "、".join(plans[:6]) if plans else "今天还没定计划")
        today_schedule = status.get("schedule_today") or []
        if today_schedule:
            bits.append("今天安排：" + "、".join(
                f"{x.get('start', '')} {x.get('title', '')}" for x in today_schedule[:6]))
        if status.get("sleep_regularity") is not None:
            bits.append(f"作息规律度 {round(float(status['sleep_regularity']) * 100)}/100")
        if status.get("open_commitments"):
            bits.append(f"还欠着 {status['open_commitments']} 件答应的事")
        if status.get("pending_next_thought"):
            bits.append("刚做完一件事，等你想想下一步")
        if health_info and health_info.get("metrics"):
            flagged = []
            for metric in health_info["metrics"]:
                latest = metric.get("latest")
                if latest is None:
                    continue
                label = f"{metric.get('name')} {latest}{metric.get('unit', '')}"
                if metric.get("flag") == "high":
                    label += "(偏高)"
                elif metric.get("flag") == "low":
                    label += "(偏低)"
                flagged.append(label)
            if flagged:
                bits.append("健康记录（非诊断）：" + "、".join(flagged[:5]))
        if feelings is not None:
            bits.append("此刻感觉：" + feelings.get("summary", ""))
        _append_state_sense_bits(bits, status)
        if sensory and sensory.get("items"):
            bits.append("附近的五感：" + "；".join(x.get("text", "")
                                                   for x in sensory["items"][:3]))
        result = {"success": True, "description": "ok", "content": "；".join(bits) + "。",
                  "status": visible_life_status(status)}
        if status.get("allowance_note"): result["content"] += "钱账：" + str(status["allowance_note"])
        if health_info is not None: result["health"] = health_info
        if feelings is not None: result["feelings"] = feelings
        if sensory is not None:
            result["sensory"] = sensory
        if avatar is not None:
            result["hygiene"] = avatar.get("hygiene")
            result["comfort"] = avatar.get("comfort")
        return result


    def _service_or_error(self) -> tuple[DailyService | None, dict[str, Any] | None]:
        if not self.config.plugin.enabled:
            return None, {"success": False, "description": "disabled", "error": "麦麦琐事插件已停用。"}
        if self._service is None:
            return None, {"success": False, "description": "state_error", "error": "生活线状态暂时打不开。"}
        return self._service, None

    def _apply_sleep_health(self, result: dict[str, Any]) -> dict[str, Any]:
        if not getattr(self.config.world, "enabled", False) or not result.get("woke"):
            return {"applied": []}
        try:
            store = WorldStore(self._data_dir() / "world_state.json", time.time())
            context = {"sleep_hours": result.get("sleep_hours", 0),
                       "sleep_quality": result.get("sleep_quality", 0.7),
                       "sleep_regularity": result.get("sleep_regularity"),
                       "sleep_overtime": result.get("overtime_minutes", 0)}
            applied = store.health_apply(context, 1.0, time.time())
            if applied:
                store.save()
            return {"applied": applied}
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            logger.warning("sleep health apply failed")
            return {"applied": []}

    @Tool(
        "life_set_plan",
        brief_description="开始新的一天，定下今天想做什么",
        detailed_description="只在醒着时用；plans 用换行或顿号分隔今日意向，不是必须完成的任务。会重置当日计划并记事件。",
        parameters={"plans": {"type": "string", "required": True, "description": "今日想做的事，用换行/顿号分隔"}},
    )
    async def tool_life_set_plan(self, plans: str = "", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        items = [x.strip() for x in plans.replace("、", "\n").splitlines() if x.strip()]
        if not items:
            return {"success": False, "description": "empty_plans", "error": "计划不能为空。"}
        try:
            r = svc.start_day(items)
            return {"success": True, "description": "ok", "content": f"今天的计划：{'；'.join(items)}", **r}
        except Exception as exc:
            return {"success": False, "description": "state_error", "error": f"现在不能开始新的一天：{type(exc).__name__}"}

    @Tool(
        "life_schedule",
        brief_description="查看/添加/移除每周课表安排并检查时间冲突",
        detailed_description=("每周循环安排（课程/社团/约好的事）。action=add/list/remove/check；"
                              "weekday 0-6(Mon=0)或mon..sun；start/end 用HH:MM。"
                              "add 默认遇冲突拒绝，force=true 可强插。check 只查冲突，不改。"),
        parameters={
            "action": {"type": "string", "required": True,
                       "description": "add / list / remove / check"},
            "id": {"type": "string", "description": "安排id；add 可选，remove 必填"},
            "title": {"type": "string", "description": "标题，add 必填"},
            "weekday": {"type": "string", "description": "0-6 或 mon..sun/周一..周日"},
            "start": {"type": "string", "description": "开始 HH:MM"},
            "end": {"type": "string", "description": "结束 HH:MM"},
            "place": {"type": "string", "description": "地点"},
            "note": {"type": "string", "description": "备注"},
            "force": {"type": "boolean", "description": "add 时冲突也写入，默认 false"},
        },
    )
    async def tool_life_schedule(self, action: str = "list", id: str = "", title: str = "",
                                 weekday: str = "", start: str = "", end: str = "",
                                 place: str = "", note: str = "", force: bool = False,
                                 **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        action = (action or "list").strip().lower()
        rows = svc.engine.state.schedule
        if action == "list":
            return {"success": True, "description": "ok", "content": f"共 {len(rows)} 条安排。",
                    "schedule": rows, "today": schedule_for_date(rows, svc.engine.state.date)}
        if action == "remove":
            sid = (id or "").strip()
            kept = [r for r in rows if r.get("id") != sid]
            if len(kept) == len(rows):
                return {"success": False, "description": "not_found", "error": "没有这个安排。"}
            svc.engine.state.schedule = kept
            svc.save()
            return {"success": True, "description": "ok", "content": f"移除了安排 {sid}。"}
        if action not in ("add", "check"):
            return {"success": False, "description": "bad_action",
                    "error": "action 只支持 add/list/remove/check。"}
        try:
            wd = parse_weekday(weekday)
            begin = parse_clock(start)
            finish = parse_clock(end)
        except ValueError:
            return {"success": False, "description": "bad_schedule_time",
                    "error": "weekday 要 0-6/mon..sun，时间要 HH:MM。"}
        if begin >= finish:
            return {"success": False, "description": "bad_schedule_time",
                    "error": "end 必须晚于 start。"}
        sid = (id or "").strip()
        if not sid:
            used = {str(r.get("id") or "") for r in rows}
            n = len(rows) + 1
            while f"sch_{n}" in used:
                n += 1
            sid = f"sch_{n}"
        conflicts = schedule_conflicts(rows, wd, begin, finish, exclude_id=sid)
        if action == "check":
            return {"success": True, "description": "ok",
                    "content": f"冲突 {len(conflicts)} 条。", "conflicts": conflicts}
        if conflicts and not force:
            return {"success": False, "description": "schedule_conflict",
                    "error": f"与 {len(conflicts)} 条安排冲突。", "conflicts": conflicts}
        if not (title or "").strip():
            return {"success": False, "description": "empty_title", "error": "title 必填。"}
        row = {"id": sid, "title": (title or "").strip()[:60], "weekday": wd,
               "start": f"{begin // 60:02d}:{begin % 60:02d}",
               "end": f"{finish // 60:02d}:{finish % 60:02d}",
               "place": (place or "").strip()[:60], "note": (note or "").strip()[:200]}
        merged = [r for r in rows if r.get("id") != sid] + [row]
        merged.sort(key=lambda r: (int(r.get("weekday", 0)), str(r.get("start", ""))))
        svc.engine.state.schedule = merged
        svc.save()
        return {"success": True, "description": "ok", "content": f"已加入安排：{row['title']}。",
                "entry": row, "conflicts": conflicts}

    def _record_life_cash(self, kind: str, amount: float, ref: str, note: str) -> None:
        """把钱流记进同一本 world.ledger；state.money 本身已由调用方改完。"""
        if not amount or not getattr(self.config.world, "enabled", False):
            return
        try:
            now = time.time()
            store = WorldStore(self._data_dir() / "world_state.json", now)
            store.add_ledger(kind, ref, 1, abs(float(amount)), now, note,
                             direction="income" if amount > 0 else "expense")
            store.save()
        except (OSError, ValueError, KeyError, TypeError):
            logger.exception("life cash ledger failed")

    @Tool(
        "life_income",
        brief_description="查看/领取生活费、兼职、奖学金、大赛等收入来源",
        detailed_description=(
            "收入来源是数据化的：action=list 看自己现在有哪些来源、本期是否已领、"
            "金额区间、频率、耗时/精力、成功概率和条件。action=claim + source_id 领取一次；"
            "后端按周期/期限/条件/冷却防重复，成功才记到同一本账。条件不足会如实说。"
        ),
        parameters={
            "action": {"type": "string", "description": "list / claim"},
            "source_id": {"type": "string", "description": "claim 时的收入来源 id"},
        },
    )
    async def tool_life_income(self, action: str = "list", source_id: str = "",
                               **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        if not getattr(self.config.world, "enabled", False):
            return {"success": False, "description": "world_disabled", "error": "世界模块未启用。"}
        act = (action or "list").strip().lower()
        try:
            now = time.time()
            tz = owner_tz(self)
            store = WorldStore(self._data_dir() / "world_state.json", now)
            if act == "list":
                rows = list_income_sources(store, svc.engine.state, now, tz=tz)
                text = "；".join("%s（%s，%s，%s~%s）%s" % (
                    x["name"], x["kind"], x["frequency"], x["amount_min"], x["amount_max"],
                    "可领" if x["eligible"] else ("本期已领" if x["claimed_this_period"] else "不可领"))
                    for x in rows) or "现在没有已知的收入来源。"
                return {"success": True, "description": "ok", "content": text, "sources": rows}
            if act != "claim":
                return {"success": False, "description": "bad_action", "error": "action 只能是 list / claim。"}
            r = claim_income(store, svc.engine.state, (source_id or "").strip(), now, tz=tz)
            if not r.get("success"):
                return {"success": False, "description": r.get("error") or "income_failed",
                        "error": r.get("error") or "这次没领到。", **r}
            svc.save()
            store.save()
            return {"success": True, "description": "income_claimed",
                    "content": "收入到账 %.2f，余额 %.2f。" % (r["amount"], r["money"]), **r}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.exception("life_income failed")
            return {"success": False, "description": "income_error", "error": type(exc).__name__}

    @Tool(
        "life_injury",
        brief_description="记录实际发生的受伤与疼痛，或查看/处理伤势",
        detailed_description=(
            "只报告真实发生过的伤（摔倒 fall、擦伤 scrape、挨打 hit、被车撞 traffic），不是体验清单："
            "action=report 填 kind/body_part/severity(0.01-1)/pain_coefficient(0.2-2.5)/"
            "recovery_hours(0.25-720)/treatment/risk；action=list 看疼痛与伤；action=treat id=... 处理。"
            "严重度扣 health，疼痛由伤害与系数决定，会随时间恢复。"
        ),
        parameters={
            "action": {"type": "string", "description": "report / list / treat"},
            "kind": {"type": "string", "description": "fall / scrape / hit / traffic / 自定义"},
            "body_part": {"type": "string", "description": "受伤部位"},
            "severity": {"type": "number", "description": "严重度 0.01-1（不填用预设）"},
            "pain_coefficient": {"type": "number", "description": "疼痛系数 0.2-2.5"},
            "recovery_hours": {"type": "number", "description": "恢复小时（0.25-720）"},
            "treatment": {"type": "string", "description": "治疗/处置"},
            "risk": {"type": "string", "description": "风险提示"},
            "injury_id": {"type": "string", "description": "treat 时要处理的伤 id"},
        },
    )
    async def tool_life_injury(self, action: str = "list", kind: str = "fall",
                               body_part: str = "", severity: float = 0.0,
                               pain_coefficient: float = 0.0, recovery_hours: float = 0.0,
                               treatment: str = "", risk: str = "", injury_id: str = "",
                               **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        now = time.time()
        act = (action or "list").strip().lower()
        try:
            state = svc.engine.state
            if act == "list":
                s = injury_summary(state, now)
                text = "疼痛 %.2f（%s）；%s" % (s["pain"], s["pain_band"],
                                              "、".join("%s %s" % (x["label"], x["body_part"])
                                                        for x in s["injuries"]) or "没有在恢复的伤")
                return {"success": True, "description": "ok", "content": text, **s}
            if act == "report":
                payload = {"kind": kind, "body_part": body_part}
                if severity > 0:
                    payload["severity"] = severity
                if pain_coefficient > 0:
                    payload["pain_coefficient"] = pain_coefficient
                if recovery_hours > 0:
                    payload["recovery_hours"] = recovery_hours
                if treatment:
                    payload["treatment"] = treatment
                if risk:
                    payload["risk"] = risk
                rec = add_injury(state, payload, now)
                from maimai_daily.guardian import settle_if_fatal
                settle_if_fatal(svc, now)
                svc.save()
                return {"success": True, "description": "injury_reported",
                        "content": "记录了%s（%s，严重度 %.2f，疼痛系数 %.2f）。"
                                   % (rec["label"], rec["body_part"], rec["severity"],
                                      rec["pain_coefficient"]), "injury": rec}
            if act == "treat":
                rec = treat_injury(state, injury_id, now)
                svc.save()
                return {"success": True, "description": "injury_treated",
                        "content": "处理了%s，恢复会快一些。" % rec["label"], "injury": rec}
            return {"success": False, "description": "bad_action",
                    "error": "action 只能是 report / list / treat。"}
        except (ValueError, KeyError, TypeError) as exc:
            return {"success": False, "description": "bad_injury_request", "error": str(exc)}

    @Tool(
        "life_activity",
        brief_description="开始/结束一件事，或在某事结束后继续想下一步",
        detailed_description=("action=start 开始活动（text/expected_minutes/kind）；action=finish 结束当前活动"
                              "（outcome=done 或 failed）；action=next 取出“接下来想干嘛”的一次性待办。"
                              "kind: general/exercise/work/study/create/chill，会影响完成后的精力、压力、健康/体重、资金、心情。"),
        parameters={
            "action": {"type": "string", "required": True, "description": "start / finish / next"},
            "text": {"type": "string", "description": "活动名称，start 时必填"},
            "expected_minutes": {"type": "integer", "description": "预计分钟数，默认 30"},
            "interruptibility": {"type": "number", "description": "可打断程度 0-1，默认 0.5"},
            "outcome": {"type": "string", "description": "finish 时填 done 或 failed"},
            "kind": {"type": "string", "description": "活动类型：general/exercise/work/study/create/chill"},
        },
    )
    async def tool_life_activity(self, action: str = "", text: str = "", expected_minutes: int = 30,
                                 interruptibility: float = 0.5, outcome: str = "done",
                                 kind: str = "general", intensity: float = 0.5,
                                 **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        action = (action or "").strip().lower()
        try:
            if action == "start":
                if not text.strip(): return {"success": False, "description": "missing_text", "error": "做事总得有个名字。"}
                kind = (kind or "general").strip().lower()
                if kind not in ("general", "exercise", "work", "study", "create", "chill"):
                    return {"success": False, "description": "bad_kind",
                            "error": "kind 只能是 general/exercise/work/study/create/chill。"}
                svc.start_activity(text.strip(), int(expected_minutes), float(interruptibility),
                                   kind, float(intensity))
                content = (f"开始：{text.strip()}（{kind}，烈度 {float(intensity):.0%}），"
                           f"预计 {expected_minutes} 分钟。")
                return {"success": True, "description": "ok", "content": content, "kind": kind}
            if action == "finish":
                r = svc.finish_activity(outcome if outcome in ("done", "failed") else "done")
                if r is None: return {"success": False, "description": "no_activity", "error": "现在没在做什么活动。"}
                if r.get("money"):
                    self._record_life_cash("income_activity", float(r["money"]), "activity",
                                           str(r.get("text") or ""))
                content = f"结束了：{r['text']}（{r['outcome']}）。下一步可以做点别的，或者歇着。"
                return {"success": True, "description": "ok", "content": content, **r}
            if action == "next":
                due = svc.consume_next_thought()
                return {"success": True, "description": "ok", "next_thought_due": due,
                        "content": "做完那件事了，想想接下来干嘛。" if due else "现在没有等着你决定的下一步。"}
            return {"success": False, "description": "bad_action", "error": "action 只能是 start / finish / next。"}
        except ValueError as exc:
            if str(exc) == "too_full":
                return {"success": False, "description": "too_full",
                        "error": "现在撑得难受（饱腹感>110%），行动受阻；先歇一会儿或消化一下。"}
            if str(exc) == "too_hungry":
                return {"success": False, "description": "too_hungry",
                        "error": "现在很饿（饱腹感<15%），行动受阻；先吃点东西。"}
            return {"success": False, "description": "state_error",
                    "error": f"活动状态更新失败：{type(exc).__name__}"}
        except Exception as exc:
            return {"success": False, "description": "state_error", "error": f"活动状态更新失败：{type(exc).__name__}"}

    @Tool(
        "life_request",
        brief_description="回应群友的临时请求：答应或拒绝",
        detailed_description="action=accept 接受（记录耗时与可能的计划冲突）；action=decline 拒绝。答应前想想自己正在做的事和精力，可以拒绝。",
        parameters={
            "action": {"type": "string", "required": True, "description": "accept / decline"},
            "text": {"type": "string", "required": True, "description": "请求内容"},
            "source": {"type": "string", "description": "来自谁/在哪，默认群友"},
            "estimated_minutes": {"type": "integer", "description": "估计占用分钟数，默认 15"},
        },
    )
    async def tool_life_request(self, action: str = "", text: str = "", source: str = "群友",
                                estimated_minutes: int = 15, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        try:
            if action == "accept":
                r = svc.accept_request(text.strip(), source.strip() or "群友", int(estimated_minutes))
                msg = f"答应了：{text.strip()}。"
                if r.get("conflict_minutes"):
                    msg += f"会挤占原计划约 {r['conflict_minutes']} 分钟。"
                return {"success": True, "description": "ok", "content": msg, **r}
            if action == "decline":
                svc.decline_request(text.strip(), source.strip() or "群友")
                return {"success": True, "description": "ok", "content": f"拒绝了：{text.strip()}。"}
            return {"success": False, "description": "bad_action", "error": "action 只能是 accept / decline。"}
        except Exception as exc:
            return {"success": False, "description": "state_error", "error": f"请求状态更新失败：{type(exc).__name__}"}


    @Tool(
        "life_eat",
        brief_description="已停用：请用 life_food 吃有库存的食物",
        detailed_description=("life_eat旧快捷入口已停用：不能凭文字直接补饱食/扣钱。"
                              "请 life_food action=list 看真实库存，再用 action=eat item_id=... 吃；"
                              "没得吃就用 life_food buy/cook，或去店里买。"),
        parameters={
            "text": {"type": "string", "description": "吃了什么，默认“吃了点东西”"},
            "satiety_gain": {"type": "number", "description": "饱腹感增量 0-1，默认 0.25"},
            "cost": {"type": "number", "description": "花费，默认 0"},
        },
    )
    async def tool_life_eat(self, text: str = "吃了点东西", satiety_gain: float = 0.25,
                            cost: float = 0.0, **kwargs: Any) -> dict[str, Any]:
        del kwargs, text, satiety_gain, cost
        return {"success": False, "description": "legacy_eat_disabled",
                "error": "life_eat已停用：食物都有数量，不能凭文字空吃。"
                         "先用 life_food action=list 看库存，再 action=eat item_id=...；"
                         "没有就去买/做。"}

    @Tool(
        "life_sleep",
        brief_description="睡觉、打盹、醒来或再眯一会儿",
        detailed_description=("action=start 睡（午休建议 20–40 分钟，白天不填分钟默认 30；夜里默认 480）；"
                              "action=doze 打个盹（没人管 10 分钟后会睡着）；卫生间不能睡，先回home；"
                              "action=wake 醒来（可能是缓慢醒来或惊醒）；action=snooze 再眯（分钟数默认 30）。睡着时不要主动发消息。"),
        parameters={
            "action": {"type": "string", "required": True, "description": "start / doze / wake / snooze"},
            "minutes": {"type": "integer", "description": "睡多久或再眯多少分钟"},
        },
    )
    async def tool_life_sleep(self, action: str = "", minutes: int = 0, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        try:
            if action in ("start", "doze"):
                try:
                    wst = WorldStore(self._data_dir() / "world_state.json", time.time())
                    if str((wst.data.get("current_location") or {}).get("location_id") or "") == "bathroom":
                        return {"success": False, "description": "not_a_bedroom",
                                "error": "卫生间不是睡觉的地方。先用 life_world action=enter scene_id=home "
                                         "回家，到家再 life_sleep；别在厕所睡。"}
                except (OSError, ValueError, TypeError, KeyError):
                    pass
            if action == "start":
                now = time.time()
                mins = int(minutes) if minutes and minutes > 0 else default_sleep_minutes(now)
                from maimai_daily.sleep_system import sleep_latency_minutes
                latency = sleep_latency_minutes(svc.engine.state, now)
                svc.start_sleep(now + mins * 60, onset_minutes=float(latency))
                kind = svc.engine.state.sleep.kind
                label = "午休" if kind == "nap" else "睡觉"
                content = f"准备{label}了，大概 {mins} 分钟后再叫你。"
                if latency:
                    content = (f"准备{label}了，但现在不算太困，先闭眼慢慢睡，可能 "
                               f"{latency} 分钟后才睡着；约 {mins} 分钟后叫你。")
                content += " 睡不着也可以 life_sleep(action='wake') 起来，照常清醒活动。"
                return {"success": True, "description": "ok",
                        "content": content, "sleep_kind": kind,
                        "sleep_onset_minutes": latency}
            if action == "doze":
                if svc.engine.state.sleep.stage != "awake":
                    return {"success": False, "description": "already_sleeping", "error": "现在已经困得迷糊了。"}
                if not svc.start_doze():
                    return {"success": False, "description": "not_awake", "error": "现在没在醒着。"}
                return {"success": True, "description": "ok",
                        "content": "困得直打盹……没人管的话 10 分钟后会真的睡着。"}
            if action == "wake":
                r = svc.wake_up()
                if r.get("woke"):
                    extra = self._apply_sleep_health(r)
                    if extra["applied"]:
                        r["health_applied"] = extra["applied"]
                if not r.get("woke"):
                    text = "本来就是醒着的。"
                elif r.get("wake_style") == "startled":
                    text = "突然惊醒了。"
                else:
                    text = "慢慢醒来了。"
                return {"success": True, "description": "ok", "content": text, **r}
            if action == "snooze":
                if self._service is None or self._service.engine.state.sleep.stage == "awake":
                    return {"success": False, "description": "not_sleeping", "error": "现在没在睡，没法再眯。"}
                mins = int(minutes) if minutes and minutes > 0 else 30
                r = svc.wake_up(time.time() + mins * 60)
                return {"success": True, "description": "ok", "content": f"醒了但还不想起，再眯 {mins} 分钟。", **r}
            return {"success": False, "description": "bad_action", "error": "action 只能是 start / doze / wake / snooze。"}
        except Exception as exc:
            return {"success": False, "description": "state_error", "error": f"睡眠状态更新失败：{type(exc).__name__}"}

    @Tool(
        "life_record_summary",
        brief_description="写下今天的每日小结",
        detailed_description="把今天发生的事压成简短的小结存入记忆账本（不要写聊天原文或私密内容）；7 天后会自动压成索引。",
        parameters={
            "text": {"type": "string", "required": True, "description": "今天的每日小结"},
            "tags": {"type": "string", "description": "逗号/顿号分隔的标签"},
            "importance": {"type": "number", "description": "重要度 0-1"},
            "mood": {"type": "string", "description": "今日心情词"},
            "public_text": {"type": "string", "description": "可选：愿意公开的日报版本，必须自己脱敏；不填就没有公开版"},
        },
    )
    async def tool_life_record_summary(self, text: str = "", tags: str = "", importance: float = 0.5,
                                       mood: str = "", public_text: str = "", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err: return err
        if not text.strip():
            return {"success": False, "description": "empty_summary", "error": "小结是空的。"}
        tag_list = [x.strip() for x in tags.replace("、", ",").split(",") if x.strip()]
        svc.record_daily_summary(text.strip(), tag_list, float(importance), mood.strip(), public_text.strip())
        content = "今天的每日小结记下了。"
        if public_text.strip():
            content += "公开版也单独存好了（与私域小结分开）。"
        return {"success": True, "description": "ok", "content": content}

    @Tool(
        "life_models",
        brief_description="查看 MaiBot 当前可用的模型任务名与生活线模型配置",
        detailed_description="只读：列出宿主 llm.get_available_models() 返回的模型任务名，以及当前是继承宿主模型还是独立配置；不读取、不显示任何密钥。",
        parameters={},
    )
    async def tool_life_models(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        models = await list_host_models(self.ctx) if getattr(self, "ctx", None) else []
        mode = self.config.llm.mode
        task = self.config.llm.task_name
        info = f"当前生活线模型模式：{mode}；宿主模型任务：{task or '（默认）'}；宿主可见模型 {len(models)} 个。"
        if models:
            info += "：" + "、".join(models[:20])
        return {"success": True, "description": "ok", "content": info,
                "models": models, "mode": mode, "task_name": task}

    @Tool(
        "life_use_model",
        brief_description="一键套用 MaiBot 当前可用的某个宿主模型任务",
        detailed_description=("校验 task_name 是否在宿主 llm.get_available_models() 返回的列表里；"
                              "是则把插件生活线模型切到 inherit_host 并持久化任务名（不复制任何密钥）。"),
        parameters={"task_name": {"type": "string", "required": True,
                                  "description": "要套用的宿主模型任务名，如 planner/replyer 等"}},
    )
    async def tool_life_use_model(self, task_name: str = "", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        name = (task_name or "").strip()
        models = await list_host_models(self.ctx) if getattr(self, "ctx", None) else []
        if not name or name not in models:
            return {"success": False, "description": "unknown_model", "error": "这个任务名不在 MaiBot 当前可用模型列表里。"}
        try:
            self.config.llm.mode = "inherit_host"
            self.config.llm.task_name = name
            path = self._data_dir() / "llm_choice.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"mode": "inherit_host", "task_name": name, "updated_at": time.time()}
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            return {"success": True, "description": "ok", "content": f"已套用 MaiBot 的模型任务：{name}（inherit_host，重启后仍生效）。"}
        except Exception as exc:
            return {"success": False, "description": "model_choice_save_failed", "error": f"保存失败：{type(exc).__name__}"}

    @Tool(
        "life_toilet",
        brief_description="尿意/便意：看状态，上厕所解决",
        detailed_description=("尿意/便意 0–120%：随时间、吃喝上涨，睡眠和活动更慢，压力大/健康差/闹肚子更快。"
                              "action=status 看状态、urinate 小便、defecate 排便、both 都解决。醒着才能用；"
                              "如果尿意已达30%以上，action=defecate 上大厕时会顺带把尿也排掉；"
                              "尿意低就只排便。"
                              "如果便意已达90%以上，action=urinate 小便时会顺带把大便也排掉；"
                              "便意低就只小便。"
                              "超过100%很难受，上课/会议时要结合情节先请假（老师可能同意也可能不批）。"
                              "必须先到 bathroom（共用卫生间；life_world action=enter scene_id=bathroom），"
                              "不能在卧室就地解决。成功后自动用1张厕纸，手会变脏；去洗手台 "
                              "life_hygiene action=wash_hands 洗手。"),
        parameters={"action": {"type": "string", "required": True,
                               "description": "status / urinate / defecate / both"}},
    )
    async def tool_life_toilet(self, action: str = "status", **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        a = (action or "status").strip().lower()
        if a == "status":
            s = svc.status()
            return {"success": True, "description": "ok",
                    "content": f"尿意 {s.get('bladder_percent', 0)}%，便意 "
                               f"{s.get('bowel_percent', 0)}%，{s.get('excretion_buff', {}).get('label', '正常')}。",
                    "bladder_percent": s.get("bladder_percent"),
                    "bowel_percent": s.get("bowel_percent"),
                    "bladder_state": s.get("bladder_state"),
                    "bowel_state": s.get("bowel_state"),
                    "bowel_irritation": s.get("bowel_irritation")}
        if a not in ("urinate", "defecate", "both"):
            return {"success": False, "description": "bad_action",
                    "error": "action 只能是 status / urinate / defecate / both。"}
        now = time.time()
        try:
            store = WorldStore(self._data_dir() / "world_state.json", now)
            loc = str((store.data.get("current_location") or {}).get("location_id") or "")
            scene = (store.data.get("scenes") or {}).get(loc) or {}
            if scene.get("kind") != "bathroom":
                return {"success": False, "description": "need_bathroom",
                        "error": "现在不在厕所，不能就地解决。先用 life_world action=enter "
                                 "scene_id=bathroom 去共用卫生间（会算路程，到点再enter到达），"
                                 "到了再用 life_toilet。"}
        except (OSError, ValueError, KeyError, TypeError):
            store = None
        try:
            r = svc.use_toilet(a)
        except RuntimeError:
            return {"success": False, "description": "sleeping", "error": "睡着时不能上厕所。"}
        except ValueError:
            return {"success": False, "description": "bad_action", "error": "只能 urinate / defecate / both。"}
        before = r.get("before", {})
        content = (f"去厕所解决了。尿意 {round(before.get('bladder', 0)*100)}%→"
                   f"{round(r.get('bladder', 0)*100)}%，便意 {round(before.get('bowel', 0)*100)}%→"
                   f"{round(r.get('bowel', 0)*100)}%。")
        if r.get("diarrhea"):
            content += f" 拉肚子了（第 {r.get('diarrhea_count')} 次），脱水会更重。"
        if r.get("auto_urinated"):
            content += " 上大厕时膀胱本来也有尿意，顺带一块排了。"
        if r.get("auto_defecated"):
            content += " 小便时便意也到了，顺带把大便一块排了。"
        if store is not None:
            try:
                from maimai_daily.world_hygiene import after_toilet
                h = after_toilet(store, now)
                store.save()
                content += " " + h.get("text", "")
                r["hygiene"] = h
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return {"success": True, "description": "ok", "content": content, **r}

    @Tool(
        "life_hygiene",
        brief_description="洗手、擦嘴、洗脸，查看厕纸/抽纸/洗手液/洗面奶",
        detailed_description=("卫生：action=status 看手/嘴/脸和用品；wash_hands / wash_face "
                              "要在有洗手台的 bathroom 才能做（先 life_world action=enter "
                              "scene_id=bathroom，到点再 enter 到达）。wipe_mouth 必带 method："
                              "tissue=抽纸擦（耗1张），hand=用手背抹一下（不耗纸）。上完厕所手会变脏、"
                              "吃完嘴会脏；做不了就如实说，别假装洗过/擦过。用品用完要补。"),
        parameters={
            "action": {"type": "string", "required": True,
                       "description": "status / wash_hands / wipe_mouth / wash_face"},
            "method": {"type": "string",
                       "description": "wipe_mouth 时用：tissue（抽纸）或 hand（手抹）"},
        },
    )
    async def tool_life_hygiene(self, action: str = "status", method: str = "",
                                **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        a = (action or "status").strip().lower()
        now = time.time()
        try:
            store = WorldStore(self._data_dir() / "world_state.json", now)
            from maimai_daily.world_hygiene import (ensure, status_text, wash_hands,
                                                     wipe_mouth, wash_face)
            h = ensure(store)
            if a == "status":
                store.save()
                return {"success": True, "description": "ok",
                        "content": status_text(store), "hygiene": h}
            if svc.engine.state.sleep.stage != "awake":
                return {"success": False, "description": "sleeping", "error": "睡着时先别做卫生。"}
            if a in ("wash_hands", "wash_face"):
                loc = str((store.data.get("current_location") or {}).get("location_id") or "")
                scene = (store.data.get("scenes") or {}).get(loc) or {}
                if scene.get("kind") != "bathroom":
                    return {"success": False, "description": "need_bathroom",
                            "error": "洗手台在共用卫生间：先 life_world action=enter "
                                     "scene_id=bathroom，到点再 enter 到达，再来洗手/洗脸。"}
            if a == "wash_hands":
                r = wash_hands(store, now)
            elif a == "wipe_mouth":
                r = wipe_mouth(store, now, method)
            elif a == "wash_face":
                r = wash_face(store, now)
            else:
                return {"success": False, "description": "bad_action",
                        "error": "action 只能是 status / wash_hands / wipe_mouth / wash_face。"}
            if not r.get("success"):
                return r
            store.save()
            return {"success": True, "description": "ok", "content": r.get("text", ""), **r}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"success": False, "description": "hygiene_failed", "error": str(exc)[:160]}

    @Tool(
        "life_drink",
        brief_description="喝水：缓解口渴/脱水，同时会加一点尿意",
        detailed_description=("醒着时喝水。amount_ml 50–1000，默认 250；会补水分、降低脱水、增加膀胱尿意，"
                              "并记一条 drink 事件。闹肚子/脱水时更需要喝，但别一次喝太多。"),
        parameters={"amount_ml": {"type": "integer", "description": "喝多少毫升，默认 250"}},
    )
    async def tool_life_drink(self, amount_ml: int = 250, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        svc, err = self._service_or_error()
        if err:
            return err
        before = svc.status()
        try:
            r = svc.drink(int(amount_ml))
        except RuntimeError:
            return {"success": False, "description": "sleeping", "error": "睡着时不能喝水。"}
        except (TypeError, ValueError):
            return {"success": False, "description": "bad_argument", "error": "amount_ml 要是 50–1000 的整数。"}
        return {"success": True, "description": "ok",
                "content": f"喝了 {r['amount_ml']}ml 水：水分 "
                           f"{before.get('hydration_percent', 0)}%→"
                           f"{round(r.get('hydration', 0)*100)}%，"
                           f"尿意 {before.get('bladder_percent', 0)}%→"
                           f"{round(r.get('bladder', 0)*100)}%。",
                "before": {"hydration_percent": before.get("hydration_percent"),
                           "dehydration_percent": before.get("dehydration_percent")}, **r}


    @Tool(
        "life_profile",
        brief_description="PersonaProfile Pack 管理：status / preview / apply / undo（管理员配置用）",
        detailed_description=(
            "这是配置管理，不是角色扮演；除非用户明确要求预览/切换 Profile，不要自己调用。"
            "action=status 看当前 profile；preview/apply 的 payload 是 JSON 字符串，profile 可放 payload 或 payload.profile。"
            "profile: {profile_version:1,name,description?,settings:{plugin.display_name,plugin.timezone,"
            "world.weather_place/weather_latitude/weather_longitude,world.social_enabled,world.npc_mode,"
            "world.npc_daily_auto_simulations,autonomy.quiet_start_hour/quiet_end_hour,"
            "health.profile_age/profile_sex}}。"
            "显式部署 override 优先于 Profile（默认会被跳过并报告 conflicts）；apply 走 ConfigCenter 审计、可 undo。"
            "Profile 只改起始配置，不改已发生的历史。"
        ),
        parameters={
            "action": {"type": "string", "description": "status / preview / apply / undo"},
            "payload": {"type": "string", "description": "JSON 字符串：profile 或 {profile:...}；undo 可带 seq"},
        },
        timeout_ms=30000,
    )
    async def tool_life_profile(self, action: str = "status", payload: str = "",
                                **kwargs: Any) -> dict[str, Any]:
        del kwargs
        center = getattr(self, "_config_center", None)
        if center is None:
            return {"success": False, "description": "no_config_center",
                    "error": "配置中心不可用，不能管理 PersonaProfile。"}
        from maimai_daily.persona_profile import (apply_profile, preview_profile,
                                                   profile_status, undo_profile)
        a = str(action or "status").strip().lower()
        if a == "status":
            return {"success": True, "description": "ok", **profile_status(center, self._data_dir())}
        try:
            data = json.loads(payload or "{}")
        except (TypeError, ValueError):
            return {"success": False, "description": "bad_payload",
                    "error": "payload 要是 JSON 字符串。"}
        if not isinstance(data, dict):
            return {"success": False, "description": "bad_payload",
                    "error": "payload 要是 JSON 对象。"}
        if a in ("apply", "undo"):
            import hmac
            admin_cfg = getattr(self.config, "admin", None)
            expected = str(getattr(admin_cfg, "token", "") or "")
            given = str(data.get("admin_token") or "")
            if not expected or not hmac.compare_digest(given.encode("utf-8"),
                                                        expected.encode("utf-8")):
                return {"success": False, "description": "admin_token_required",
                        "error": "apply/undo 需要 admin_token（config.admin.token）。"}
        try:
            if a == "preview":
                out = preview_profile(center, data.get("profile", data))
                return {"success": True, "description": "profile_preview",
                        "changes": out["changes"], "skipped_conflicts": out["skipped_conflicts"]}
            if a == "apply":
                out = apply_profile(center, data.get("profile", data),
                                    data_dir=self._data_dir(), now=time.time())
                return {"success": True, "description": "profile_applied", **out}
            if a == "undo":
                out = undo_profile(center, self._data_dir(), data.get("seq"))
                return {"success": True, "description": "profile_undone", **out}
        except ValueError as exc:
            return {"success": False, "description": "profile_error",
                    "error": str(exc)[:200]}
        return {"success": False, "description": "bad_action",
                "error": "action 只支持 status/preview/apply/undo。"}
