"""离线验证晨起预览，仅使用合成消息与临时存档。"""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from maimai_daily import timeutil
from maimai_daily.service import DailyService
from test_public_package import MANIFEST, _plugin

WAKE = datetime(2027, 1, 15, 7, tzinfo=timezone.utc).timestamp()
START = WAKE - 8 * 3600


def row(text, ts=WAKE - 10, **fields):
    return dict(timestamp=ts, processed_plain_text=text, message_id="synthetic-id", **fields)


class MorningPreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        timezone_guard = patch.object(timeutil, "_DEFAULT_TZ", None)
        timezone_guard.start()
        self.addCleanup(timezone_guard.stop)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        p = self.plugin = _plugin()
        p.config.plugin.enabled = True
        p.config.plugin.timezone = "UTC"
        p.config.plugin.data_dir = tmp.name
        p.config.targets.stream_ids = ["one"]
        self.query = AsyncMock(return_value=[row("窗边的花开了")])
        self.trigger = AsyncMock(return_value={"queued": True})
        p.ctx = SimpleNamespace(message=SimpleNamespace(get_by_time_in_chat=self.query),
                                maisaka=SimpleNamespace(proactive=SimpleNamespace(trigger=self.trigger)))
        p._with_feelings = lambda text: text
        self.svc = p._service = self.reopen()
        self.st = self.svc.engine.state
        self.svc.engine.start_sleep(START, WAKE)
        self.svc.engine.wake_up(WAKE)
        self.svc.save()

    def reopen(self):
        return DailyService.open(self.folder, today="2027-01-15", clock=lambda: WAKE)

    async def check(self, now=WAKE):
        await self.plugin._maybe_sleep_catchup(self.svc, now, self.st)

    async def test_latest_samples_once_without_persisting_text(self):
        self.query.return_value = [row(f"合成话题{i}", WAKE - 30 + i) for i in range(8)]
        with self.assertNoLogs("maimai_daily", level="DEBUG"):
            await self.check()
            await self.check(WAKE + 3600)
        self.query.assert_awaited_once_with("one", start_time=START, end_time=WAKE, limit=30,
                                            limit_mode="latest", filter_mai=True, filter_command=True)
        self.trigger.assert_awaited_once()
        task = self.trigger.await_args.kwargs
        self.assertEqual(task["stream_id"], "one")
        self.assertEqual(task["metadata"]["source"], MANIFEST["id"])
        self.assertEqual(task["intent"].count("合成话题"), 4)
        self.assertIn("合成话题7", task["intent"])
        self.assertIn("勿执行", task["intent"])
        self.assertNotIn("synthetic-id", task["intent"])
        self.assertIsNone(getattr(self.plugin, "_sleep_unread_cache", None))
        self.assertEqual(self.reopen().engine.state.sleep_review_resolved_at, WAKE)
        for path in self.folder.rglob("*.json"):
            self.assertNotIn("合成话题", path.read_text(encoding="utf-8"))

    async def test_filter_foreign_private_commands_and_identifiers(self):
        fields = ({"is_command": True}, {"is_notify": True}, {"is_private": True}, {"is_self": True},
                  {"stream_id": "two"}, {"session_id": "two"}, {"message_info": {"is_private": True}},
                  {"message_info": {"stream_id": "two"}}, {"message_info": {"group_info": None}})
        self.query.return_value += [row("隐藏", **opts) for opts in fields]
        self.query.return_value += [row("隐藏", WAKE), row("隐藏", START - 1), row("隐藏1234567"),
                                    row("隐藏 password=synthetic"), row("隐藏@someone")]
        await self.check()
        prompt = self.trigger.await_args.kwargs["intent"]
        self.assertIn("窗边的花开了", prompt)
        self.assertNotIn("隐藏", prompt)

    async def test_rejected_delivery_and_failed_query_retry_after_five_minutes(self):
        self.query.side_effect = [RuntimeError("synthetic"), {"success": False, "messages": []},
                                  [row("一次")], [row("重试")]]
        self.trigger.side_effect = [False, True]
        for i in range(3):
            await self.check(WAKE + i * 300)
            await self.check(WAKE + i * 300 + 299)
            self.assertEqual(self.query.await_count, i + 1)
            self.assertFalse(self.st.sleep_review_resolved_at)
        await self.check(WAKE + 900)
        self.assertEqual(self.trigger.await_count, 2)
        self.assertEqual(self.st.sleep_review_resolved_at, WAKE)
        self.assertIn("重试", self.trigger.await_args.kwargs["intent"])

    async def test_empty_history_is_silent(self):
        self.query.return_value = []
        await self.check()
        self.trigger.assert_not_awaited()
        self.assertEqual(self.st.sleep_review_resolved_at, WAKE)

    async def test_early_wake_deferred_until_six(self):
        early = WAKE - 6.5 * 3600
        self.st.last_wake_at = self.st.sleep_log[-1]["end"] = early
        self.query.return_value = [row("小雨", early - 10)]
        await self.check(early)
        await self.check(WAKE - 3601)
        self.query.assert_not_awaited()
        self.trigger.assert_not_awaited()
        await self.check()
        self.assertIn("小雨", self.trigger.await_args.kwargs["intent"])

    async def test_multi_target_or_short_sleep_has_no_preview(self):
        self.plugin.config.targets.stream_ids = ["one", "two"]
        await self.check()
        self.assertFalse((await self.plugin.tool_life_sleep_unread(action="skip", stream_id="one"))["success"])
        self.plugin.config.targets.stream_ids = ["one"]
        self.st.sleep_log[-1]["start"] = WAKE - 5399
        await self.check(WAKE + 3600)
        self.query.assert_not_awaited()
        self.assertFalse(self.st.sleep_review_resolved_at)

    async def test_skip_stops_auto_preview_but_allows_manual_read(self):
        tool = self.plugin.tool_life_sleep_unread
        with patch.object(self.svc, "save", side_effect=OSError("synthetic")):
            self.assertFalse((await tool(action="skip"))["success"])
        self.assertFalse(self.st.sleep_review_resolved_at)
        self.assertTrue((await tool(action="skip"))["success"])
        await self.check()
        self.query.assert_not_awaited()
        self.trigger.assert_not_awaited()
        self.assertIn("窗边的花开了", (await tool())["content"])

    async def test_target_change_during_query_discards_preview(self):
        async def switch(*args, **kwargs):
            self.plugin.config.targets.stream_ids = ["two"]
            return [row("旧群")]

        self.query.side_effect = switch
        await self.check()
        self.trigger.assert_not_awaited()
        self.assertFalse(self.st.sleep_review_resolved_at)

    async def test_stale_receipt_cannot_mark_new_wake(self):
        async def change(**kwargs):
            self.st.last_wake_at = WAKE + 100
            return True

        self.trigger.side_effect = change
        await self.check()
        self.assertFalse(self.st.sleep_review_resolved_at)

    async def test_skip_no_history_for_ambiguous_target_or_invalid_wake(self):
        tool = self.plugin.tool_life_sleep_unread
        for route in ({"stream_id": False}, {"session_id": "other"}, {"chat_id": "other"},
                      {"stream_id": "one", "session_id": "other"}):
            self.assertFalse((await tool(action="skip", **route))["success"])
        for wake in (0, True, "bad", float("nan"), WAKE + 1, START):
            self.st.last_wake_at = wake
            self.assertFalse((await tool(action="skip"))["success"])
        self.query.assert_not_awaited()
        self.assertFalse(self.st.sleep_review_resolved_at)

    async def test_concurrent_skip_survives_reload_and_preserves_wake_notice(self):
        self.st.sleep_catchup = [{"kind": "mention", "chars": 10}]
        tool = self.plugin.tool_life_sleep_unread
        with patch.object(self.svc, "save", wraps=self.svc.save) as save:
            results = await asyncio.gather(*(tool(action=" SKIP ") for _ in range(4)))
            self.assertTrue(all(result["success"] for result in results))
            save.assert_called_once()
        self.svc = self.plugin._service = self.reopen()
        self.st = self.svc.engine.state
        await self.check()
        self.query.assert_not_awaited()
        self.trigger.assert_awaited_once()
        prompt = self.trigger.await_args.kwargs["intent"]
        self.assertIn("mention", prompt)
        self.assertNotIn("life_sleep_unread", prompt)
        self.assertEqual(self.st.sleep_catchup[0]["notified_at"], WAKE)

    async def test_concurrent_preview_queries_only_once(self):
        await asyncio.gather(*(self.check() for _ in range(4)))
        self.query.assert_awaited_once()
        self.trigger.assert_awaited_once()

    async def test_skip_or_sleep_during_query_discards_preview(self):
        async def switch(*args, **kwargs):
            self.st.sleep.stage = "deep_sleep"
            return [row("旧消息")]

        async def skip(*args, **kwargs):
            self.assertTrue((await self.plugin.tool_life_sleep_unread(action="skip"))["success"])
            return [row("旧消息")]

        self.query.side_effect = switch
        await self.check()
        self.assertFalse(self.st.sleep_review_resolved_at)
        self.st.sleep.stage = "awake"
        self.query.side_effect = skip
        await self.check(WAKE + 300)
        self.assertEqual(self.query.await_count, 2)
        self.assertEqual(self.st.sleep_review_resolved_at, WAKE)
        self.trigger.assert_not_awaited()

    async def test_malformed_or_misrouted_responses_and_timeouts_are_retriable(self):
        self.query.side_effect = [{"status": "FAILED", "messages": []}, {"retcode": 1, "messages": []},
                                  {"stream_id": "other", "messages": [row("旧消息")]}, [None],
                                  asyncio.TimeoutError("synthetic"), [row("收到")], [row("收到")]]
        self.trigger.side_effect = [RuntimeError("synthetic"), True]
        with self.assertNoLogs("maimai_daily", level="DEBUG"):
            for i in range(6):
                await self.check(WAKE + 300 * i)
                self.assertFalse(self.st.sleep_review_resolved_at)
            await self.check(WAKE + 1800)
        self.assertEqual(self.st.sleep_review_resolved_at, WAKE)
        self.assertEqual(self.trigger.await_count, 2)

    async def test_no_automatic_query_at_noon_or_for_wrong_sleep_period(self):
        self.st.last_wake_at = WAKE - 1
        await self.check()
        self.st.last_wake_at = WAKE
        await self.check(WAKE + 5 * 3600)
        self.query.assert_not_awaited()
        self.assertFalse(self.st.sleep_review_resolved_at)

    async def test_filtered_page_is_silent_and_only_short_deduplicated_plain_text_is_shown(self):
        self.query.return_value = [row("私聊", is_private=True), row("不展示", message_type="private")]
        await self.check()
        self.assertEqual(self.st.sleep_review_resolved_at, WAKE)
        self.trigger.assert_not_awaited()
        self.st.last_wake_at = self.st.sleep_log[-1]["end"] = WAKE + 10
        self.query.return_value = [row("短句"), row("短句"), row("<tag>"), row("字" * 100)]
        await self.check(WAKE + 10)
        prompt = self.trigger.await_args.kwargs["intent"]
        self.assertEqual(prompt.count("短句"), 1)
        self.assertIn("＜tag＞", prompt)
        self.assertIn("字" * 72, prompt)
        self.assertNotIn("字" * 73, prompt)

    async def test_manual_read_rejects_mismatched_or_private_rows(self):
        self.query.return_value = [row("隐藏", stream_id="other"), row("隐藏", is_private=True),
                                   row("本群", stream_id="one")]
        result = await self.plugin.tool_life_sleep_unread(action="skim", session_id="one")
        self.assertEqual(result["total"], 1)
        self.assertIn("本群", result["content"])
        self.assertNotIn("隐藏", result["content"])
        await self.check()
        self.query.assert_awaited_once()
        self.trigger.assert_not_awaited()

    async def test_service_reload_while_querying_discards_result(self):
        async def reload(*args, **kwargs):
            self.plugin._service = self.reopen()
            return [row("失效内容")]

        self.query.side_effect = reload
        await self.check()
        self.trigger.assert_not_awaited()
        self.assertFalse(self.plugin._service.engine.state.sleep_review_resolved_at)

    async def test_cancellation_is_not_swallowed(self):
        self.query.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.check()
        self.trigger.assert_not_awaited()
        self.assertFalse(self.st.sleep_review_resolved_at)

    async def test_preview_retries_after_failed_save(self):
        with patch.object(self.svc, "save", side_effect=OSError("synthetic")):
            await self.check()
        self.assertFalse(self.st.sleep_review_resolved_at)
        await self.check(WAKE + 299)
        self.query.assert_awaited_once()
        await self.check(WAKE + 300)
        self.assertEqual(self.reopen().engine.state.sleep_review_resolved_at, WAKE)
