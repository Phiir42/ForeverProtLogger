"""Tests for the talent effects the event simulator takes (Sacred Arbiter, Shieldsworn, Sanctified Judgement in
model/pull_sim.py) and pipeline/talent_events.py's order toggle and band scores."""
import math
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import pull_sim as ps
import talent_events as te
from test_pull_sim import SPELLS, mobs, one, setup


def strikes_only(s, seconds=30.0, **mob):
    enc = ps.Encounter(mobs=mobs(armor=0, swing_times=(), **mob), max_seconds=seconds)
    return one(s, enc, ps.Start(mana=s.char["MANA"], seal=None),
               policy=ps.Priority((ps.STRIKE,)))


class SimulatorTalents(unittest.TestCase):
    def test_sacred_arbiter_scales_holy_strike_damage_only(self):
        plain = strikes_only(setup(char=dict(CRIT=0)))
        arbiter = strikes_only(setup(char=dict(CRIT=0), strike_damage=1.2))
        self.assertEqual(plain.counts["strikes"], arbiter.counts["strikes"])
        self.assertAlmostEqual(arbiter.damage_by_source["holy_strike"], 1.2 * plain.damage_by_source["holy_strike"],
                               delta=1e-6 * plain.damage_by_source["holy_strike"])
        self.assertAlmostEqual(arbiter.damage_by_source.get("white", 0), plain.damage_by_source.get("white", 0))

    def test_shieldsworn_adds_a_shield_hit_and_mana_without_using_a_charge(self):
        spells = dict(SPELLS)
        s = setup(char=dict(CRIT=0, BLOCK=0, DODGE=0, PARRY=0), shieldsworn=True)
        s = replace(s, spells=spells)
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=12.0)
        start = ps.Start(mana=1000, seal=None)
        policy = ps.Priority((ps.SHIELD, ps.STRIKE))
        sworn = one(s, enc, start, policy=policy)
        plain = one(replace(s, shieldsworn=False), enc, start, policy=policy)
        self.assertGreater(sworn.counts["strikes"], 0)
        self.assertGreater(sworn.damage_by_source.get("holy_shield", 0), plain.damage_by_source.get("holy_shield", 0))
        self.assertEqual(sworn.counts["shield_blocks"], plain.counts["shield_blocks"])
        self.assertGreater(sworn.mana_gained["talent"], 0)
        self.assertEqual(plain.mana_gained["talent"], 0)

    def test_sanctified_judgement_returns_the_judged_seal_share(self):
        s = setup(char=dict(CRIT=0), judgement_return=(1.0, 0.6))
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=20.0)
        start = ps.Start(mana=300, seal=ps.FURY, seal_left=30)
        r = one(s, enc, start, policy=ps.Priority((ps.JUDGE,)))
        self.assertGreater(r.counts["judgements"], 0)
        self.assertAlmostEqual(r.mana_gained["talent"], r.counts["judgements"] * 0.6 * SPELLS[ps.FURY].cost)
        none = one(replace(s, judgement_return=(0.0, 0.0)), enc, start, policy=ps.Priority((ps.JUDGE,)))
        self.assertEqual(none.mana_gained["talent"], 0)
        # the talent's roll has its own stream: the other rolls stay as they were
        self.assertEqual(none.damage_by_source, r.damage_by_source)


class SavedTalents(unittest.TestCase):
    def test_saved_ranks_set_the_simulator_fields(self):
        import pull_sim_report as report
        snap = {"talents": {"nodes": [
            dict(name="Shieldsworn", rank=1, desc_rank="Reduces the cooldown of your Holy Strike ability by 4 sec."),
            dict(name="Sacred Arbiter", rank=1, desc_rank="Increases the damage of your Holy Strike ability by 20%"),
            dict(name="Sanctified Judgement", rank=2,
                 desc_rank="Gives your Judgement ability a 66% chance to return 40% of the Mana cost"),
            dict(name="Deflection", rank=0, desc_rank="")]}}
        ranks = report.saved_ranks(snap)
        self.assertNotIn("Deflection", ranks)
        s = report.with_saved_talents(setup(), ranks)
        self.assertTrue(s.shieldsworn)
        self.assertEqual(s.spells[ps.STRIKE].cooldown, SPELLS[ps.STRIKE].cooldown - 4)
        self.assertAlmostEqual(s.strike_damage, 1.2)
        self.assertEqual(s.judgement_return, (0.66, 0.4))
        self.assertIs(report.with_saved_talents(setup(), {}).shieldsworn, False)


class Search(unittest.TestCase):
    def test_toggle_puts_holy_strike_after_holy_shield_or_takes_it_out(self):
        order = (ps.JUDGE, ps.SHIELD, ps.FURY, ps.GROUND)
        self.assertEqual(te.toggled(order), (ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND))
        self.assertEqual(te.toggled(te.toggled(order)), order)
        self.assertEqual(te.toggled((ps.JUDGE,)), (ps.STRIKE, ps.JUDGE))

    def test_mana_value_is_read_from_the_comparison(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "rotation-comparison.md"
            p.write_text("x. Unspent mana is valued at 2.33 threat per mana: y", encoding="utf-8")
            self.assertEqual(te.mana_value(p), 2.33)
            self.assertEqual(te.mana_value(Path(d) / "missing.md"), 0.0)

    def test_score_is_stamina_equivalents_and_takes_the_better_order(self):
        def rows(cost, threat, raw=50.0):
            return [dict(weight=1.0, cost=[cost] * 2, threat=[threat] * 2, spend=[0.0] * 2, seconds=[10.0] * 2,
                         dealt=[100.0] * 2, taken=[cost * 100] * 2, raw=raw, hp=1000.0)]
        band = "2-4 attackers"
        events = type("E", (), {})()
        events.mana_value = 0.0
        events.bands = {band: dict(orders=[("a",), ("b",)])}
        base = {band: [rows(1.0, 100.0), rows(1.0, 90.0)]}
        stamina = {band: [rows(math.exp(-0.01 * te.STAMINA_STEP), 100.0), rows(1.0, 90.0)]}
        scorer = te.Scorer(events, stamina, lam=1.0)
        # 1% survival per Stamina point; a build 2% safer on the second order and 0.5% more threat on the first
        build = {band: [rows(1.0, 100.5), rows(math.exp(-0.02), 100.0)]}
        per = scorer.bands(build, base)[band]
        self.assertEqual(per["order"], ("b",))
        self.assertAlmostEqual(per["survival"], 2.0, places=6)
        self.assertAlmostEqual(scorer(build, base), (0.5 * 2.0 + 0.0) / (0.5 * 1.0), places=6)


if __name__ == "__main__":
    unittest.main()
