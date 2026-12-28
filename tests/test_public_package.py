"""Offline checks for a standalone public checkout or an extracted release ZIP."""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfoNotFoundError

from maimai_daily import PLUGIN_ID, timeutil, watcher
from maimai_daily.config import DailyConfig, load_config
from maimai_daily.persona_profile import validate_profile
from maimai_daily.service import DailyService
from maimai_daily.sleep_catchup import _mask_sleep_default_items
from maimai_daily.world import WorldStore

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "_manifest.json").read_text(encoding="utf-8"))


def _plugin():
    # Stand in only for SDK registration. No account, server or external API.
    sdk = SimpleNamespace(
        Field=lambda default=None, default_factory=None, **kw: default_factory() if default_factory else default,
        Tool=lambda *a, **kw: lambda fn: fn,
        HookHandler=lambda *a, **kw: lambda fn: fn,
        MaiBotPlugin=object,
        PluginConfigBase=object,
    )
    with patch.dict(sys.modules, {"maibot_sdk": sdk}):
        import plugin
        instance = plugin.create_plugin()
    instance.config = DailyConfig()
    return instance


class PublicPackageTests(unittest.TestCase):
    def test_example_contains_every_default(self):
        path = ROOT / "config.example.toml"
        self.assertEqual(tomllib.loads(path.read_text(encoding="utf-8")), asdict(DailyConfig()))
        load_config(path).validate()

    def test_existing_world_allows_ten_minute_settlement(self):
        now = 1_800_000_000.0
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            svc = DailyService.open(folder, today="2027-01-15", clock=lambda: now)
            WorldStore(folder / "world_state.json", now).save()
            svc.engine.state.last_needs_update = now - 601
            amount = svc.engine.state.money
            self.assertIsNotNone(svc.advance_needs())
            self.assertEqual(svc.engine.state.last_needs_update, now)
            self.assertEqual(svc.engine.state.money, amount)
            reopened = DailyService.open(folder, today="2027-01-15", clock=lambda: now)
            self.assertEqual(reopened.engine.state.last_needs_update, now)
            self.assertIsNone(reopened.advance_needs())

    def test_mask_only_keeps_current_public_wake_task(self):
        self.assertEqual(PLUGIN_ID, MANIFEST["id"])

        def task(source, when):
            text = f'<plugin_proactive_task plugin_id="{source}">wake</plugin_proactive_task>'
            return {"meta": {"timestamp": datetime.fromtimestamp(when).isoformat()},
                    "parts": [{"type": "text", "text": text}]}

        current = task(MANIFEST["id"], 1_800_000_001)
        items = [task("example.other", 1_800_000_001), task(MANIFEST["id"], 1_799_999_999), current]
        rows, allowed = _mask_sleep_default_items(items, 1_800_000_000)
        self.assertTrue(allowed)
        self.assertEqual(rows[1:], [current])
        self.assertFalse(_mask_sleep_default_items(items[:-1], 1_800_000_000)[1])

    def test_default_timezone_without_iana_data(self):
        timeutil.resolve_tz.cache_clear()
        self.addCleanup(timeutil.resolve_tz.cache_clear)
        with patch.object(timeutil, "ZoneInfo", side_effect=ZoneInfoNotFoundError("missing")):
            self.assertEqual(timeutil.resolve_tz("Asia/Shanghai").utcoffset(None), timedelta(hours=8))
            self.assertEqual(timeutil.resolve_tz("UTC").utcoffset(None), timedelta())
            profile = {"profile_version": 1, "name": "test", "settings": {"plugin.timezone": "Asia/Shanghai"}}
            validate_profile(profile)
            profile["settings"]["plugin.timezone"] = "example/unknown"
            with self.assertRaisesRegex(ValueError, "bad_profile_timezone"):
                validate_profile(profile)


class PublicPluginTests(unittest.IsolatedAsyncioTestCase):
    async def test_world_watcher_runs_a_complete_iteration(self):
        plugin = _plugin()
        plugin.config.plugin.enabled = True
        plugin.config.world.enabled = True
        with TemporaryDirectory() as tmp, patch.object(timeutil, "_DEFAULT_TZ", None):
            plugin.config.plugin.data_dir = tmp
            with patch.object(plugin, "_ensure_watch_task"):
                await plugin.on_load()
            try:
                self.assertIsNotNone(plugin._service)
                before = time.time() - 601
                plugin._service.engine.state.last_needs_update = before
                clock = SimpleNamespace(sleep=AsyncMock(side_effect=[None, asyncio.CancelledError]),
                                        CancelledError=asyncio.CancelledError)
                with patch.object(watcher, "asyncio", clock), \
                        patch.object(watcher.logger, "warning") as warning, \
                        patch.object(plugin, "_watch_dedupe_save", wraps=plugin._watch_dedupe_save) as end:
                    with self.assertRaises(asyncio.CancelledError):
                        await plugin._watch_loop()
                    warning.assert_not_called()
                    end.assert_called_once()
                self.assertTrue((Path(tmp) / "world_state.json").is_file())
                self.assertGreater(plugin._service.engine.state.last_needs_update, before)
            finally:
                await plugin.on_unload()

    async def test_proactive_metadata_matches_manifest(self):
        plugin = _plugin()
        plugin.config.targets.stream_ids = ["example"]
        trigger = AsyncMock(return_value={"success": True, "queued": True})
        plugin.ctx = SimpleNamespace(maisaka=SimpleNamespace(proactive=SimpleNamespace(trigger=trigger)))
        with patch.object(plugin, "_with_feelings", side_effect=lambda text: text):
            self.assertTrue(await plugin._proactive_due("wake", "test"))
        self.assertEqual(trigger.await_args.kwargs["metadata"]["source"], MANIFEST["id"])
