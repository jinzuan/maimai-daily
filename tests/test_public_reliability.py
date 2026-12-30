"""Regression checks with synthetic messages, a fake SDK and temporary saves."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from maimai_daily.service import DailyService
from test_public_package import MANIFEST, _plugin


def _message(text="sample", stamp=1600):
    return {"message_id": text, "processed_plain_text": text, "timestamp": stamp}


class PublicReliability(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        p = self.plugin = _plugin()
        p.config.plugin.enabled = True
        p.config.plugin.data_dir = tmp.name
        p.config.targets.stream_ids = ["one"]
        self.share = AsyncMock(return_value={"status": "ok", "retcode": 0, "data": {"message_id": 123}})
        self.trigger = AsyncMock(return_value={"success": True, "queued": True})
        self.query = AsyncMock(return_value=[_message()])
        p.ctx = SimpleNamespace(
            api=SimpleNamespace(call=self.share),
            maisaka=SimpleNamespace(proactive=SimpleNamespace(trigger=self.trigger)),
            message=SimpleNamespace(get_by_time_in_chat=self.query),
        )
        p._with_feelings = lambda text: text
        self.svc = p._service = self.reopen()
        self.state = self.svc.engine.state
        self.state.last_wake_at = 2000.0
        self.state.sleep_log = [{"start": 1000.0, "end": 2000.0}]
        self.state.sleep.stage = "awake"
        self.svc.save()

    def reopen(self):
        return DailyService.open(self.folder, today="2027-01-15", clock=lambda: 1_800_000_000.0)

    def test_package_identity_and_permission(self):
        self.assertEqual(MANIFEST["id"], "github.jinzuan.maimai-daily")
        self.assertEqual(MANIFEST["version"], "0.1.5")
        self.assertIn("message.get_by_time_in_chat", MANIFEST["capabilities"])

    async def test_history_retry_only_commits_success(self):
        self.query.side_effect = [{"success": False, "messages": []}, [_message()]]
        first = await self.plugin.tool_life_sleep_unread()
        self.assertFalse(first["success"])
        self.assertEqual(self.state.sleep_review_resolved_at, 0)
        again = await self.plugin.tool_life_sleep_unread()
        self.assertEqual(again["total"], 1)
        self.assertEqual(self.query.await_count, 2)
        self.assertEqual(self.reopen().engine.state.sleep_review_resolved_at, 2000.0)

    async def test_incomplete_page_is_never_cached(self):
        self.query.side_effect = [[_message()], None, [_message()], [_message("tie")], []]
        tool = self.plugin.tool_life_sleep_unread
        with patch.dict(tool.__globals__, PAGE_SIZE=1):
            self.assertFalse((await tool())["success"])
            self.assertEqual(self.state.sleep_review_resolved_at, 0)
            self.assertEqual((await tool())["total"], 2)
        self.assertEqual(self.query.await_count, 5)

    async def test_history_stays_in_requesting_stream(self):
        self.plugin.config.targets.stream_ids = ["one", "two"]
        tool = self.plugin.tool_life_sleep_unread
        self.assertFalse((await tool())["success"])
        self.assertFalse((await tool(stream_id="other"))["success"])
        self.query.assert_not_awaited()
        self.query.side_effect = [[_message("first")], [_message("second")]]
        for stream, text in (("one", "first"), ("two", "second")):
            response = await tool(stream_id=stream)
            self.assertIn(text, response["content"])
        self.assertNotIn("first", response["content"])
        self.assertEqual([c.args[0] for c in self.query.await_args_list], ["one", "two"])

    async def test_discard_history_when_service_changes(self):
        async def switch(*args, **kwargs):
            self.plugin._service = self.reopen()
            return [_message("old")]

        self.query.side_effect = switch
        result = await self.plugin.tool_life_sleep_unread()
        self.assertFalse(result["success"])
        self.assertIsNone(getattr(self.plugin, "_sleep_unread_cache", None))
        self.assertEqual(self.plugin._service.engine.state.sleep_review_resolved_at, 0)

    async def test_bad_range_does_not_stop_wake_prompts(self):
        result = await self.plugin.tool_life_sleep_unread(action="read", start=100)
        self.assertFalse(result["success"])
        self.assertEqual(self.state.sleep_review_resolved_at, 0)

    async def test_repeat_prompt_survives_restart_and_stops_after_read(self):
        await self.plugin._maybe_sleep_catchup(self.svc, 2000.0, self.state)
        p = self.plugin
        svc = p._service = self.reopen()
        st = svc.engine.state
        await p._maybe_sleep_catchup(svc, 5599.0, st)
        self.assertEqual(self.trigger.await_count, 1)
        await p._maybe_sleep_catchup(svc, 5600.0, st)
        self.assertEqual(self.trigger.await_count, 2)
        self.query.return_value = []
        self.assertTrue((await p.tool_life_sleep_unread())["success"])
        await p._maybe_sleep_catchup(svc, 9200.0, st)
        self.assertEqual(self.trigger.await_count, 2)

    async def test_rejected_nudge_does_not_spend_urge(self):
        self.state.energy = self.state.social_battery = 1.0
        self.state.share_urge = 0.378
        self.state.last_share_event = {"text": "demo", "ts": 1_800_000_000.0}
        for rejected in (False, {"success": False}, {"success": True, "queued": False}, {"error": "denied"}, {}):
            self.trigger.return_value = rejected
            await self.plugin._maybe_share_nudge(self.svc, 1_800_000_000.0, 13, self.state)
            self.assertEqual(self.state.share_urge, 0.378)
            self.assertNotIn("nudged_at", self.state.last_share_event)
        self.assertEqual(self.trigger.await_count, 5)
        self.trigger.return_value = {"success": True}
        await self.plugin._maybe_share_nudge(self.svc, 1_800_000_000.0, 13, self.state)
        self.assertEqual(self.state.share_urge, 0.358)

    async def test_group_limit_holds_while_waiting_for_reply(self):
        p = self.plugin
        p.config.autonomy.share_group_id = "10001"
        p.config.autonomy.group_share_daily_max = 1
        started, release = asyncio.Event(), asyncio.Event()

        async def blocked(*args, **kwargs):
            started.set()
            await release.wait()
            return {"status": "ok", "retcode": 0}

        self.share.side_effect = blocked
        sending = asyncio.create_task(p.tool_life_group_share(text="one"))
        try:
            await asyncio.wait_for(started.wait(), 1)
            second = await asyncio.wait_for(p.tool_life_group_share(text="two"), 1)
            self.assertFalse(second["success"])
        finally:
            release.set()
            done = await sending
        self.assertTrue(done["success"])
        self.assertFalse((await p.tool_life_group_share(text="three"))["success"])
        self.share.assert_awaited_once()
        state = json.loads((self.folder / "life_state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["group_share_count"], 1)

    async def test_bad_group_receipt_leaves_budget_intact(self):
        self.plugin.config.autonomy.share_group_id = "10001"
        for reply in ({"status": "async", "retcode": 0}, {"result": "false"}, {"success": True, "retcode": 1}):
            self.share.return_value = reply
            result = await self.plugin.tool_life_group_share(text="test")
            self.assertFalse(result["success"])
        self.assertEqual(self.state.group_share_count, 0)


    async def test_history_permissions_rechecked_during_fetch(self):
        async def reconfigure(*args, **kwargs):
            self.plugin.config.targets.stream_ids = ["other"]
            return [_message("discard")]

        self.query.side_effect = reconfigure
        result = await self.plugin.tool_life_sleep_unread(stream_id="one")
        self.assertFalse(result["success"])
        self.assertIsNone(getattr(self.plugin, "_sleep_unread_cache", None))

    async def test_previous_save_still_opens_without_review_markers(self):
        path = self.folder / "life_state.json"
        old = json.loads(path.read_text(encoding="utf-8"))
        for key in ("sleep_review_prompt_at", "sleep_review_resolved_at"):
            old.pop(key, None)
        old["sleep_review_wake_at"] = 2000.0
        path.write_text(json.dumps(old), encoding="utf-8")
        svc = self.plugin._service = self.reopen()
        self.assertEqual(svc.engine.state.sleep_review_resolved_at, 0)
        await self.plugin._maybe_sleep_catchup(svc, 2300.0, svc.engine.state)
        self.trigger.assert_not_awaited()
        await self.plugin._maybe_sleep_catchup(svc, 5600.0, svc.engine.state)
        self.trigger.assert_awaited_once()

    async def test_group_success_after_reload_updates_current_save(self):
        self.plugin.config.autonomy.share_group_id = "10001"

        async def reload(*args, **kwargs):
            self.plugin._service = self.reopen()
            self.plugin._service.engine.state.money = 420
            self.plugin._service.save()
            return {"status": "ok", "retcode": 0}

        self.share.side_effect = reload
        result = await self.plugin.tool_life_group_share(text="test")
        self.assertTrue(result["success"])
        latest = self.reopen().engine.state
        self.assertEqual((latest.money, latest.group_share_count), (420, 1))

    async def test_world_disabled_does_not_read_bathroom(self):
        self.plugin.config.world.enabled = False
        with patch("maimai_daily.watcher.WorldStore") as world:
            self.assertFalse(self.plugin._in_bathroom(6000))
            await self.plugin._maybe_bathroom_stay_nudge(self.svc, 6000, self.state)
            world.assert_not_called()
