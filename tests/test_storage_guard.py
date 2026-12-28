"""Offline public-package regressions for interrupted reads and unsafe recovery."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from maimai_daily.core import LifeEngine, LifeState
from maimai_daily.data_guard import backup_file, list_backups, StateSchemaNewer
from maimai_daily.metric_history import prune_history
from maimai_daily.service import DailyService
from maimai_daily.world import WorldStore

DAY, NOW = "2026-12-27", 1_798_331_200


class StorageGuardTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.life = self.root / "life_state.json"
        self.world = self.root / "world_state.json"
        self.memory = self.root / "memory.json"

    def open(self):
        return DailyService.open(self.root, today=DAY, clock=lambda: NOW)

    def backup(self, amount=42):
        LifeEngine(LifeState(date=DAY, money=amount)).save(self.life)
        return backup_file(self.life, now=NOW)

    def deny_read(self, file, error=PermissionError):
        read = Path.read_text

        def fail(path, *args, **kwargs):
            if path == file:
                raise error("temporary read failure")
            return read(path, *args, **kwargs)

        return patch.object(Path, "read_text", fail)

    def test_new_install_can_enable_world_later(self):
        self.open().save()
        self.assertFalse(self.world.exists())
        WorldStore(self.world, NOW).save()
        self.assertEqual(self.open().recovery["source"], "state")

    def test_transient_read_failure_never_resets_a_valid_file(self):
        self.open().save()
        WorldStore(self.world, NOW).save()
        for file in (self.life, self.memory, self.world):
            original = file.read_bytes()
            for exc in (PermissionError, FileNotFoundError):
                with self.subTest(file=file.name, error=exc), self.deny_read(file, exc), self.assertRaises(exc):
                    if file == self.world:
                        WorldStore(file, NOW).save()
                    else:
                        self.open().save()
                self.assertEqual(file.read_bytes(), original)
        self.assertFalse(list(self.root.glob("*.corrupt-*")))

    def test_bad_files_without_backups_are_left_in_place(self):
        self.life.write_bytes(b"{broken")
        with self.assertRaises(ValueError):
            self.open()
        self.world.write_bytes(b"[]")
        with self.assertRaises(ValueError):
            WorldStore(self.world, NOW)
        self.assertEqual(self.life.read_bytes(), b"{broken")
        self.assertEqual(self.world.read_bytes(), b"[]")

    def test_world_or_world_backup_blocks_unpaired_life_recovery(self):
        self.backup()
        self.world.write_bytes(b"{}")
        for has_world in (True, False):
            if not has_world:
                backup_file(self.world, now=NOW)
                self.world.unlink()
            self.life.write_bytes(b"{broken")
            with self.assertRaises(ValueError):
                self.open()
            self.assertEqual(self.life.read_bytes(), b"{broken")
            self.life.unlink()
            with self.assertRaises(ValueError):
                self.open()
            self.assertFalse(self.life.exists())

    def test_world_alone_blocks_initializing_life(self):
        self.world.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.open()
        self.assertFalse(self.life.exists())

    def test_missing_world_with_existing_backup_is_not_a_new_world(self):
        self.world.write_bytes(b"{}")
        backup_file(self.world, now=NOW)
        self.world.unlink()
        with self.assertRaises(ValueError):
            WorldStore(self.world, NOW)
        self.assertFalse(self.world.exists())

    def test_bad_or_missing_world_blocks_reopening_and_backing_up_partial_state(self):
        self.open().save()
        before = self.life.read_bytes()
        self.world.write_bytes(b"{broken")
        with self.assertRaises(ValueError):
            self.open()
        self.assertFalse(list_backups(self.root, self.world.name))
        self.world.write_bytes(b"{}")
        backup_file(self.world, now=NOW)
        self.world.unlink()
        with self.assertRaises(ValueError):
            self.open()
        self.assertEqual(self.life.read_bytes(), before)

    def test_memory_error_prevents_life_restore(self):
        self.backup()
        self.life.write_bytes(b"{broken")
        self.memory.write_bytes(b"{}")
        with self.deny_read(self.memory), self.assertRaises(PermissionError):
            self.open()
        self.assertEqual(self.life.read_bytes(), b"{broken")

    def test_backup_failure_or_newer_schema_never_falls_back_to_older_state(self):
        self.backup(41)
        latest = self.backup(42)
        self.life.write_bytes(b"{broken")
        with self.deny_read(latest), self.assertRaises(PermissionError):
            self.open()
        self.assertEqual(self.life.read_bytes(), b"{broken")
        latest.write_bytes(b'{"schema_version":99}')
        with self.assertRaises(StateSchemaNewer):
            self.open()
        self.assertEqual(self.life.read_bytes(), b"{broken")

    def test_archive_and_restore_failures_preserve_primary_for_retry(self):
        backup = self.backup()
        self.life.write_bytes(b"{broken")
        replace = Path.replace
        for fail_archive in (True, False):
            def fail(path, target):
                if (".corrupt-" in target.name) == fail_archive:
                    raise PermissionError("cannot replace")
                return replace(path, target)

            with patch.object(Path, "replace", fail), self.assertRaises(PermissionError):
                self.open()
            self.assertEqual(self.life.read_bytes(), b"{broken")
        service = self.open()
        self.assertEqual(service.engine.state.money, 42)
        self.assertEqual(self.life.read_bytes(), backup.read_bytes())
        self.assertEqual(Path(service.recovery["quarantined"]).read_bytes(), b"{broken")

    def test_rotation_keeps_latest_without_touching_unmanaged_files(self):
        manual = self.backup().parent / "life_state-manual.json"
        manual.write_bytes(b"keep")
        for amount in range(12):
            self.backup(amount)
        self.assertTrue(manual.is_file())
        self.assertEqual([LifeEngine.load(p).state.money for p in list_backups(self.root, self.life.name)],
                         [7, 8, 9, 10, 11])

    def test_history_read_error_cannot_truncate_history(self):
        path = self.root / "metrics_history.jsonl"
        original = b'{"ts":1798331200}\n'
        path.write_bytes(original)
        with self.deny_read(path), self.assertRaises(PermissionError):
            prune_history(path, NOW)
        self.assertEqual(path.read_bytes(), original)
