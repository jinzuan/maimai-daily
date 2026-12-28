"""Deterministic progress checks without the host, network or real save files."""
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from maimai_daily.core import ACTIVITY_ACCRUAL_FIELDS, ACTIVITY_EFFECTS, LifeEngine, LifeState
from maimai_daily.sleep_system import sleepiness_score


START = 1_800_000_000
HOUR = 3600


def reopen(engine):
    with TemporaryDirectory() as folder:
        path = Path(folder) / "life_state.json"
        engine.save(path)
        return LifeEngine.load(path)


class PublicTimingTests(unittest.TestCase):
    def test_zero_energy_keeps_full_sleep_pressure(self):
        def score(energy):
            state = LifeState(date="2027-01-15", energy=energy, last_wake_at=START)
            return sleepiness_score(state, START + 16 * HOUR)

        self.assertGreaterEqual(score(0.0), score(0.001))
        self.assertGreater(score(0.0), score(0.7))
        self.assertEqual(score(None), score(0.7))

    def test_sleep_recovery_survives_reload_and_polling_frequency(self):
        for doze, expected in ((False, 0.67), (True, 0.55)):
            for interval in (30, 60, 600):
                with self.subTest(doze=doze, interval=interval):
                    engine = LifeEngine(LifeState(date="2027-01-15", energy=0.11))
                    if doze:
                        engine.start_doze(START)
                    else:
                        engine.start_sleep(START, START + 8 * HOUR)
                    rng = random.Random(7)
                    for elapsed in range(interval, 8 * HOUR + 1, interval):
                        engine.sleep_progress(START + elapsed, rng=rng)
                        if elapsed == 4 * HOUR:
                            engine = reopen(engine)
                            self.assertFalse(engine.sleep_progress(START + elapsed, rng=rng))
                    self.assertAlmostEqual(engine.state.energy, expected)
                    self.assertEqual(engine.state.sleep.recovery_credited_seconds, 8 * HOUR)

    def test_sleep_caps_time_and_reports_only_energy_actually_gained(self):
        engine = LifeEngine(LifeState(date="2027-01-15", energy=0.9998))
        engine.start_sleep(START, START + 10 * HOUR)
        self.assertAlmostEqual(engine.sleep_progress(START + 30)["energy_delta"], 0.0002)
        self.assertEqual(engine.state.energy, 1.0)
        self.assertNotIn("energy_delta", engine.sleep_progress(START + 60))
        engine.sleep_progress(START + 10 * HOUR, rng=random.Random(1))
        self.assertEqual(engine.state.sleep.recovery_credited_seconds, 9 * HOUR)
        self.assertEqual(engine.state.energy, 1.0)

    def test_hourly_and_long_activities_match_declared_effects(self):
        for kind, effects in ACTIVITY_EFFECTS.items():
            for hours, interval in ((1, 30), (4, 30), (4, 600)):
                with self.subTest(kind=kind, hours=hours, interval=interval):
                    initial = dict.fromkeys(ACTIVITY_ACCRUAL_FIELDS, 0.5)
                    engine = LifeEngine(LifeState(date="2027-01-15", **initial))
                    engine.start_activity(START, "sample", hours * 60, kind=kind)
                    totals = dict.fromkeys(initial, 0.0)
                    for elapsed in range(interval, hours * HOUR + 1, interval):
                        progress = engine.settle_activity_progress(START + elapsed)
                        for key, delta in progress.items():
                            totals[key] += delta
                    for key, value in initial.items():
                        self.assertAlmostEqual(totals[key], effects.get(key, 0.0))
                        self.assertAlmostEqual(getattr(engine.state, key), value + totals[key])
                    self.assertFalse(engine.settle_activity_progress(START + hours * HOUR + interval))

    def test_early_completion_after_reload_only_applies_remainder(self):
        engine = LifeEngine(LifeState(date="2027-01-15", energy=0.5))
        engine.start_activity(START, "sample", 60, kind="study")
        halfway = START + HOUR // 2
        for now in range(START + 30, halfway + 1, 30):
            engine.settle_activity_progress(now)
        engine = reopen(engine)
        self.assertFalse(engine.settle_activity_progress(halfway))
        self.assertAlmostEqual(engine.state.energy, 0.5 + round(-0.025 / 2, 3))
        result = engine.finish_activity(halfway, rng=random.Random(2))
        self.assertEqual(result["outcome"], "done")
        self.assertAlmostEqual(engine.state.energy, 0.5 - 0.025 - 0.025)
