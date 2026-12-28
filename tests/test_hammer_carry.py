"""Hammer of Wrath timing across pull boundaries."""
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest

import checkout_paths  # noqa: F401
import log_clock
from pipeline import rotation_observations as ro
from test_rotation_observations import LOG, ME, MOB, NULL, adv, row

setUpModule = log_clock.read_as_local


class HammerCarry(unittest.TestCase):
    def test_pull_haste_replaces_only_recognized_tooltip_times(self):
        for tooltip in (1, .87):
            self.assertEqual(ro.hammer_duration(tooltip, 1), 1)
            self.assertEqual(ro.hammer_duration(tooltip, 1.15), .87)
            self.assertEqual(ro.hammer_duration(tooltip, None), tooltip)
            self.assertEqual(ro.hammer_duration(tooltip, 1.2), tooltip)
        self.assertIsNone(ro.hammer_duration(None, 1))
        self.assertEqual(ro.hammer_duration(1.5, 1.15), 1.5)

    def test_unpaired_cast_uses_pull_haste_without_moving_payment(self):
        start = datetime(2026, 12, 10)
        casts = [(start - timedelta(seconds=.08), dict(name=ro.HAMMER, native_cost=295))]
        for tooltip, haste, expected in [(.87, 1, 0), (1, 1.15, .05)]:
            rules = {ro.HAMMER: dict(gcd=1, cooldown=6, cast_time=tooltip)}
            carry = ro._carry_in(start, casts, {}, {}, rules, haste)
            self.assertAlmostEqual(carry["gcd"], expected)
            self.assertAlmostEqual(carry["cooldowns"][ro.HAMMER], 5.92)
            self.assertAlmostEqual(carry["last_spend"], -.08)

    def test_measured_start_sets_gcd_and_success_sets_cooldown_and_spend(self):
        hammer = (24275, ro.HAMMER, "0x2")
        snapshot = {"spellbook": {"spells": [
            dict(name=ro.HAMMER, spell_id=hammer[0], base_cd=[6000, 1000], desc="1 sec cast")]}}
        lines = [row(2.05, "SPELL_CAST_START", ME, NULL, hammer),
                 row(2.92, "SPELL_CAST_SUCCESS", ME, MOB, hammer, adv(ME, cost=295)),
                 row(3, "SWING_MISSED", ME, MOB, suffix=("DODGE", 0))]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:03.000", zone="Dungeon", haste=1.15)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf-8")
            traces = ro.extract_timelines([(saved, dict(duration_s=2))], {"character": {"guid": ME}},
                                          [path], spellbook_snapshots=[snapshot])
        trace = traces[LOG, 1]
        self.assertEqual(trace["before"][0]["cast_elapsed"], .87)
        carry = trace["carry_in"]
        self.assertAlmostEqual(carry["gcd"], .05)
        self.assertAlmostEqual(carry["cooldowns"][ro.HAMMER], 5.92)
        self.assertAlmostEqual(carry["last_casts"][ro.HAMMER], -.08)
        self.assertAlmostEqual(carry["last_spend"], -.08)

    def test_unpaired_success_uses_spellbook_duration_when_known(self):
        start = datetime(2026, 12, 10)
        casts = [(start - timedelta(seconds=.08), dict(name=ro.HAMMER, native_cost=295))]
        for duration, expected in [(.87, .05), (1, 0), (None, .92)]:
            with self.subTest(duration=duration):
                rules = {ro.HAMMER: dict(gcd=1, cast_time=duration)}
                carry = ro._carry_in(start, casts, {}, {}, rules)
                self.assertAlmostEqual(carry["gcd"], expected)

    def test_pushback_expires_hammer_gcd_without_clearing_another_gcd(self):
        start = datetime(2026, 12, 10)
        hammer = (start - timedelta(seconds=.08), dict(name=ro.HAMMER, native_cost=295, cast_elapsed=1.279))
        shield = (start - timedelta(seconds=1.4), dict(name="Holy Shield", native_cost=135))
        rules = {ro.HAMMER: dict(gcd=1, cast_time=.87), "Holy Shield": dict(gcd=1.5)}
        self.assertEqual(ro._carry_in(start, [hammer], {}, {}, rules)["gcd"], 0)
        self.assertAlmostEqual(ro._carry_in(start, [shield, hammer], {}, {}, rules)["gcd"], .1)
