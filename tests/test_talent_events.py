"""Tests for the talent effects the event simulator takes (Sacred Arbiter, Shieldsworn, Sanctified Judgement in
model/pull_sim.py) and pipeline/talent_events.py's order toggle and band scores."""
import math
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_sim as ps
from pipeline import talent_history as te
from pipeline import talent_effects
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

    def test_only_shieldsworns_own_shield_hit_can_crit(self):
        # 73 of the 370 hits of spell 456544 crit at 1.5 times; 0 of 4,727 Holy Shield hits from blocks did.
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=12.0)
        start, policy = ps.Start(mana=1000, seal=None), ps.Priority((ps.SHIELD, ps.STRIKE))

        def shield_damage(crit, block=0, sworn=True):
            sheet = setup(char=dict(CRIT=0, BLOCK=block, DODGE=0, PARRY=0), shieldsworn=sworn)
            sheet = replace(sheet, char=dict(sheet.char, HOLY_CRIT=crit))
            return one(sheet, enc, start, policy=policy).damage_by_source["holy_shield"]
        self.assertAlmostEqual(shield_damage(100), 1.5 * shield_damage(0))
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=(1.0, 2.0, 3.0)), max_seconds=12.0)
        policy = ps.Priority((ps.SHIELD,))
        blocks = [shield_damage(crit, block=100, sworn=False) for crit in (0, 100)]
        self.assertGreater(blocks[0], 0)
        self.assertAlmostEqual(*blocks)

    def test_shared_cooldown_is_only_applied_in_the_optional_sensitivity_run(self):
        sheet = setup(char=dict(CRIT=0), shieldsworn=True)
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=2)
        start = ps.Start(mana=300, refund_left=3)
        normal = one(sheet, enc, start, policy=ps.Priority((ps.STRIKE,)))
        shared = one(replace(sheet, shared_strike_refund=True), enc, start, policy=ps.Priority((ps.STRIKE,)))
        self.assertGreater(normal.mana_gained["talent"], 0)
        self.assertEqual(shared.mana_gained["talent"], 0)
        self.assertEqual(normal.counts["refunds"], 1)
        self.assertEqual(normal.counts["strike_refunds"], 1)
        self.assertEqual(shared.counts["refunds"], 0)
        self.assertEqual(normal.mana_gained["refund"], 0)
        self.assertAlmostEqual(normal.mana_gained["talent"], sheet.values["SS_REFUND"] * sheet.char["MANA"])
        fixed = one(replace(sheet, values=dict(sheet.values, SS_REFUND=0)), enc, start,
                    policy=ps.Priority((ps.STRIKE,)))
        self.assertEqual(fixed.counts["refunds"], 0)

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


    def test_a_swift_judgement_also_returns_the_seal_share(self):
        """In the Sunken Temple log the 101 rank-2 returns came from 120 Judgements and 26 Swift Judgements: 69% of
        both (the talent's 66%), against 84% of the Judgements alone, and 16 returns followed a Swift Judgement in
        the same millisecond (mana_error.py, 21 December 2026)."""
        s = setup(char=dict(CRIT=0), judgement_return=(1.0, 0.4))
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=5.0)
        start = ps.Start(mana=300, seal=ps.FURY, seal_left=30)
        r = one(s, enc, start, casts=[(1.0, ps.SWIFT, None)])
        self.assertEqual(r.counts["judgements"], 1)
        self.assertAlmostEqual(r.mana_gained["talent"], 0.4 * SPELLS[ps.FURY].cost)


class SavedTalents(unittest.TestCase):
    def test_saved_ranks_set_the_simulator_fields(self):
        from pipeline import pull_replay as report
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
        # the tooltip of a character with the talent includes its 20% already
        self.assertEqual(report.with_saved_talents(setup(), ranks, shown=1.2).strike_damage, 1.0)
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


class FullTree(unittest.TestCase):
    """Talents the saved build lacks (pull_sim fields set by talent_events.Events.full_tree)."""

    def test_vindication_lowers_enemy_swings_and_spread_reaches_the_second_enemy(self):
        enc = ps.Encounter(mobs=mobs(2, armor=0), max_seconds=40.0)
        start = ps.Start(mana=1000, seal=None)
        base = setup(char=dict(CRIT=0, BLOCK=0, DODGE=0, PARRY=0))
        plain = one(base, enc, start, policy=ps.Priority(()))
        vind = one(replace(base, vindication=(1.0, 280.0, 30.0, False)), enc, start, policy=ps.Priority(()))
        spread = one(replace(base, vindication=(1.0, 280.0, 30.0, True)), enc, start, policy=ps.Priority(()))
        self.assertLess(vind.taken["melee"], plain.taken["melee"])
        self.assertLess(spread.taken["melee"], vind.taken["melee"])

    def test_vengeance_raises_damage_after_a_crit(self):
        s = setup(char=dict(CRIT=100))
        on = strikes_only(replace(s, vengeance=(0.03, 5, 30.0)))
        off = strikes_only(s)
        self.assertGreater(on.damage_by_source["holy_strike"], off.damage_by_source["holy_strike"])

    def test_seal_of_command_procs_holy_damage_on_white_swings(self):
        s = setup(char=dict(CRIT=0), command=(60.0, 0.7, 85.0, 90.0))
        s = replace(s, spells={**SPELLS, ps.COMMAND: ps.Spell(cost=80)})
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=20.0)
        r = one(s, enc, ps.Start(mana=1000, seal=ps.COMMAND, seal_left=30), policy=ps.Priority((ps.JUDGE,)))
        self.assertGreater(r.damage_by_source["command"], 0)
        self.assertGreater(r.counts["command_hits"], 0)

    def test_holy_shock_is_cast_on_its_cooldown(self):
        s = setup(char=dict(CRIT=0))
        s = replace(s, spells={**SPELLS, ps.HOLY_SHOCK: ps.Spell(cost=225, cooldown=10.0, holy_range=(161, 172))})
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=25.0)
        r = one(s, enc, ps.Start(mana=2000, seal=None), policy=ps.Priority((ps.HOLY_SHOCK,)))
        self.assertGreaterEqual(r.damage_by_source["holy_shock"], 3 * 161)

    def test_eye_for_an_eye_returns_damage_from_crits_taken(self):
        enc = ps.Encounter(mobs=mobs(armor=0), max_seconds=30.0)
        s = setup(char=dict(BLOCK=0, DODGE=0, PARRY=0, DEF=0))
        r = one(replace(s, crit_reflect=0.1), enc, ps.Start(mana=0, seal=None), policy=ps.Priority(()))
        self.assertGreater(r.damage_by_source["eye"], 0)

    def test_orders_add_the_new_spells_and_drop_missing_ones(self):
        ev = te.Events.__new__(te.Events)
        b = dict(orders=[(ps.JUDGE, ps.SHIELD, ps.FURY)])
        spells = {ps.JUDGE: 0, ps.FURY: 0, ps.COMMAND: 0, ps.HOLY_SHOCK: 0}
        got = ev.orders_for(b, spells)
        self.assertEqual(got, [(ps.JUDGE, ps.FURY), (ps.JUDGE, ps.COMMAND),
                               (ps.JUDGE, ps.HOLY_SHOCK, ps.FURY), (ps.JUDGE, ps.HOLY_SHOCK, ps.COMMAND)])

    def test_shifted_table_lowers_misses(self):
        table = talent_effects.shifted(lambda level: dict(own_miss=0.05, judge_miss=0.05, cons_miss=0.1, hsh_miss=0.1,
                                              ret_miss=0.1), 0.01, 0.04)
        row = table(50)
        self.assertAlmostEqual(row["own_miss"], 0.04)
        self.assertAlmostEqual(row["judge_miss"], 0.0)
        self.assertAlmostEqual(row["cons_miss"], 0.05)


if __name__ == "__main__":
    unittest.main()
