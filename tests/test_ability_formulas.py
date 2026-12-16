"""Tests for model/ability_formulas.py and pipeline/rotation_theory.py (no SavedVariables or logs needed)."""
import unittest
from dataclasses import replace
from types import SimpleNamespace

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import ability_formulas as af

# Tooltips of the level-48 spellbook (snapshot #41, Holy spell power 147).
TIPS = {
    ("Seal of Fury", 5): "Fills the Paladin with divine fury for 30 sec, causing melee attacks to deal an additional 33 "
                         "Holy damage. ... Unleashing this Seal's energy inflicts 143 to 152 Holy damage to an enemy",
    ("Holy Strike", 6): "An instant strike that causes 43% weapon damage plus an additional 49 to 56 as Holy damage.",
    ("Consecration", 1): "Consecrates the land beneath the Paladin, doing 16 Holy damage over 8 sec to enemies who "
                         "enter the area. The first 4 enemies who enter the area will take an additional 81 damage "
                         "over 8 sec.",
    ("Consecration", 3): "Consecrates the land beneath the Paladin, doing 48 Holy damage over 8 sec to enemies who "
                         "enter the area. The first 4 enemies who enter the area will take an additional 137 damage "
                         "over 8 sec.",
    ("Holy Shield", 2): "Increases chance to block by 30% for 10 sec, and deals 99 Holy damage for each attack "
                        "blocked while active.",
    ("Retribution Aura", 4): "Causes 16 Holy damage to any creature that strikes the Paladin.",
}
COSTS = {("Seal of Fury", 5): 126, ("Holy Strike", 6): 15, ("Consecration", 1): 122, ("Consecration", 3): 288,
         ("Holy Shield", 2): 135,
         ("Retribution Aura", 4): 0}


def spellbook():
    return [dict(name=n, rank=r, tooltip=t, mana_cost=COSTS[n, r], spell_id=r) for (n, r), t in TIPS.items()]


class RankBasesTest(unittest.TestCase):
    def test_tooltip_less_coefficient_times_spell_power(self):
        bases = af.rank_bases(spellbook(), 147)
        self.assertAlmostEqual(bases["Seal of Fury"][5]["per_hit"], 33 - 0.0862 * 147)
        self.assertAlmostEqual(bases["Seal of Fury"][5]["judgement"], 147.5 - 0.3513 * 147)
        self.assertAlmostEqual(bases["Holy Strike"][6]["holy"], 52.5 - 0.1875 * 147)
        self.assertEqual(bases["Holy Strike"][6]["weapon"], 0.43)
        self.assertAlmostEqual(bases["Holy Shield"][2]["per_block"], 99 - 0.0625 * 147)
        top, low = bases["Consecration"][3], bases["Consecration"][1]
        self.assertAlmostEqual(top["tick"], (48 + 137) / 8 - 0.0406 * 147)
        self.assertEqual((top["extra_tick"], low["extra_tick"], low["mana"]), (6, 2, 122))
        # No downrank penalty: rank 1 keeps the full coefficient, so its base is its own tooltip less the same amount.
        self.assertAlmostEqual(low["tick"], (16 + 81) / 8 - 0.0406 * 147)

    def test_a_tooltip_read_at_another_spell_power_uses_that_power(self):
        book = [dict(s, tooltip_sp=100) if s["name"] == "Holy Shield" else s for s in spellbook()]
        bases = af.rank_bases(book, 147)
        self.assertAlmostEqual(bases["Holy Shield"][2]["per_block"], 99 - 0.0625 * 100)
        self.assertAlmostEqual(bases["Holy Strike"][6]["holy"], 52.5 - 0.1875 * 147)

    def test_unreadable_tooltip_is_left_out(self):
        bases = af.rank_bases([dict(name="Holy Strike", rank=1, tooltip="no numbers")], 0)
        self.assertEqual(bases, {})

    def test_usable_rank_follows_learning_level(self):
        ranks = {1: {}, 2: {}, 3: {}}
        self.assertEqual(af.usable_rank("Consecration", ranks, 48), 3)
        self.assertEqual(af.usable_rank("Consecration", ranks, 35), 2)
        self.assertIsNone(af.usable_rank("Consecration", ranks, 19))
        self.assertEqual(af.usable_rank("Holy Shield", {1: {}, 2: {}}, 39), 1)


class HitTableTest(unittest.TestCase):
    def test_wailing_caverns_matches_the_log(self):
        # Level 48 against level 20: the 25 pulls had no misses, dodges, parries or glancing blows.
        t = af.hit_table(48, 20, hit=4.5)
        for key in ("MOB_DODGE", "MOB_PARRY", "GLANCE", "HSH_MISS"):
            self.assertEqual(t[key], 0, key)
        for key in ("OWN_MISS", "JUDGE_MISS", "CONS_MISS"):     # below zero by the spare hit
            self.assertLessEqual(t[key], 0, key)
        self.assertNotIn("JUDGE_CRIT", t)    # stays measured

    def test_level_63_boss(self):
        t = af.hit_table(60, 63, hit=0)
        self.assertAlmostEqual(t["OWN_MISS"], 8.0)
        self.assertAlmostEqual(t["CONS_MISS"], 17.0)
        self.assertAlmostEqual(t["GLANCE"], 0.40)
        self.assertAlmostEqual(t["MOB_DODGE"], 0.51 * 8)
        z = af.hit_table(47, 45, hit=4.5)          # Zul'Farrak's log: 2.9% and 4.1% (17 pulls)
        self.assertAlmostEqual(z["MOB_DODGE"], 0.51 * 4.6)
        self.assertAlmostEqual(z["MOB_PARRY"], 0.64 * 4.6)

    def test_spare_hit_survives_a_hit_swap(self):
        # 10% hit against enemies 8 levels below: losing 1% still leaves no misses, so the model must see the spare.
        t = af.hit_table(48, 40, hit=10)
        self.assertLess(t["OWN_MISS"], -1)

    def test_spare_expertise_survives_an_expertise_swap(self):
        t = af.hit_table(48, 48, hit=10, expertise=5)
        self.assertLess(t["MOB_DODGE"], -1)
        self.assertLess(t["MOB_PARRY"], -1)

    def test_level_1_against_level_60(self):
        t = af.hit_table(1, 60, hit=0)
        self.assertAlmostEqual(t["MOB_DODGE"] + t["MOB_PARRY"], 100)
        self.assertLessEqual(t["OWN_MISS"], 0)

    def test_probabilities_stay_in_range_far_above(self):
        t = af.hit_table(30, 48, hit=4.5)
        self.assertLessEqual(t["OWN_MISS"] + t["MOB_DODGE"] + t["MOB_PARRY"], 100)
        self.assertLessEqual(t["CONS_MISS"], 100)
        self.assertLessEqual(t["GLANCE"], 0.40)
        self.assertAlmostEqual(af.hit_table(60, 63, hit=9)["OWN_MISS"], -1.0)   # 1% spare hit
        self.assertAlmostEqual(af.hit_table(47, 45, hit=4.5)["JUDGE_MISS"], 0.1)    # the log: 0 of 84

    def test_judgement_crit_from_the_sheet_with_the_logs_offset(self):
        # Zul'Farrak: sheet 10.83%, mobs 2 levels below: the log had 4.8% (n 84).
        self.assertAlmostEqual(af.hit_table(47, 45, 4.5, crit=10.83)["JUDGE_CRIT"], 10.83 + 0.4 - 6.6)
        self.assertLess(af.hit_table(60, 63, 0, crit=3)["JUDGE_CRIT"], 0)   # the gear model clamps after a change

    def test_holy_strike_keeps_its_tooltip_slope_and_base(self):
        values, _ = af.assumptions(af.rank_bases(spellbook(), 147), 48, 20, 4.5)
        self.assertAlmostEqual(values["C_HSTRIKE"], 0.1875)
        # The tooltip's 49 to 56 at 147 spell power. The Wailing Caverns hits less 43% of the weapon's damage at
        # its own 1.9 s left 61.3; at the normalized 2.4 s (573 attack power) that is 61.3 - 8.8.
        self.assertAlmostEqual(values["HSTRIKE_BASE"] + values["C_HSTRIKE"] * 147, 52.5)
        self.assertAlmostEqual(61.3 - 0.43 * 573 / 14 * (2.4 - 1.9), 52.5, delta=0.1)

    def test_retribution_aura_scales_with_spell_power_its_tooltip_leaves_out(self):
        values, _ = af.assumptions(af.rank_bases(spellbook(), 82), 47, 45, 4.5)
        # Zul'Farrak: 20.9 per non-crit hit at 82 spell power (609 hits); 0.056 averages its fit with 5 Dec's.
        self.assertAlmostEqual(values["RET_BASE"] + values["C_RET"] * 82, 20.9, delta=0.4)

    def test_assumptions_use_the_highest_usable_rank_and_multiply_righteous_fury(self):
        values, picked = af.assumptions(af.rank_bases(spellbook(), 147), 48, 45, 4.5)
        self.assertEqual(values["RF"], "mult")
        self.assertEqual(picked["Consecration"], 3)
        self.assertAlmostEqual(values["CONS_EXTRA_TARGET_TICK"], 6)
        values, picked = af.assumptions(af.rank_bases(spellbook(), 147), 30, 28, 0)
        self.assertEqual(picked["Consecration"], 1)


class LowLevelMobsTest(unittest.TestCase):
    def setUp(self):
        import forever_prot_weights_model as m
        self.m = m
        self.low = dict(MOB_LVL=20, MOB_RAW_HIT=69.5, MOB_SPEED=4.04, N_MOBS=2, MOB_ARMOR=791)

    def test_block_fills_the_rest_of_the_attack_table(self):
        r = self.m.model(only_stamina_weight=True, threat_only=True, **self.low)
        self.assertGreater(r["threat"], 0)

    def test_gear_weights_still_refuse_when_absorbs_cover_all_damage(self):
        with self.assertRaises(self.m.SurvivalRateError):
            self.m.model(**self.low)
        with self.assertRaises(self.m.SurvivalRateError):
            self.m.model(only_stamina_weight=True, **self.low)

    def test_a_damage_floor_scores_the_same_fight(self):
        floor = dict(self.m.ASSUMPTIONS, NET_FLOOR=self.m.FLOOR_SHARE)
        r = self.m.model(a=floor, **self.low)
        survival, threat = r["eff"]["Stamina"][0], r["eff"]["Spell power"][1]
        self.assertGreater(survival, 0)
        self.assertGreater(threat, 0)                           # threat keeps its value
        self.assertGreater(r["eff"]["Dodge (1%)"][0], 0)        # avoidance removes a share of what gets through
        self.assertEqual(self.m.ASSUMPTIONS["NET_FLOOR"], 0.0)  # off unless a script asks


class TheoryTest(unittest.TestCase):
    def setUp(self):
        import forever_prot_weights_model as m
        import rotation_theory as rt
        self.rt = rt
        spells = {
            "Judgement": dict(mana_cost=65, cooldown=8.0, gcd=0.0),
            "Swift Judgement": dict(mana_cost=0, cooldown=60.0, gcd=0.0),
            "Seal of Fury": dict(mana_cost=126, cooldown=0, gcd=1.5, duration=30.0),
            "Holy Strike": dict(mana_cost=15, cooldown=10.0, gcd=1.5),
            "Holy Shield": dict(mana_cost=135, cooldown=10.0, gcd=1.5, duration=10.0, charges=4),
            "Consecration": dict(mana_cost=288, cooldown=8.0, gcd=1.5, duration=8.0),
        }
        char = dict(m.CHAR, LEVEL=48, SP=67)
        self.data = dict(CHAR=dict(buff_independent={k: dict(value=v) for k, v in char.items()}), FIGHT={},
                         TALENTS={}, ASSUMPTIONS=dict(RF=dict(value="mult")))
        self.ch = SimpleNamespace(model=m, spells=spells, char=char, bases=af.rank_bases(spellbook(), 147))
        self.fight = dict(MOB_LVL=45, N_MOBS=3, MOB_ARMOR=2050, MOB_SPEED=2.0, MOB_RAW_HIT=250, PHYS_SHARE=0.9)

    def test_formula_wisdom_uses_weapon_base_speed_and_gear_opportunities(self):
        self.ch.spells["Seal of Wisdom"] = dict(spell_id=20356, mana_cost=153, melee_mana=71, judgement_mana=46)
        self.ch.weapon = dict(item_id=9, weapon=dict(speed=1.9))
        self.ch.proc_rows = []
        fight = dict(self.fight, N_MOBS=1)
        base, _ = self.rt.rules_for(self.ch, self.data, fight)
        changed, _ = self.rt.rules_for(self.ch, self.data, dict(fight, rotation_delta={
            "Intellect": 10, "Extra attack chance": .15, "Spell power": 10}))
        self.assertGreater(changed.max_mana, base.max_mana)
        self.assertGreater(changed.wisdom.swings, base.wisdom.swings)
        self.assertGreater(changed.actions["Holy Strike"].threat, base.actions["Holy Strike"].threat)
        self.assertAlmostEqual(base.wisdom.seal["Melee"], .475)
        self.ch.weapon = dict(item_id=10, weapon=dict(speed=2.4))
        self.ch.char["SPEED"] = 2.4
        self.data["CHAR"]["buff_independent"]["SPEED"]["value"] = 2.4
        slower, _ = self.rt.rules_for(self.ch, self.data, fight)
        self.assertAlmostEqual(slower.wisdom.seal["Melee"], .6)
        self.assertLess(slower.wisdom.swings, base.wisdom.swings)

    def test_lower_rank_keeps_its_own_base_and_the_full_coefficient(self):
        rules, _ = self.rt.rules_for(self.ch, self.data, self.fight)
        low = rules.actions["Consecration (Rank 1)"]
        b = self.ch.bases["Consecration"]
        ratio = (b[1]["tick"] + 0.0406 * 67) / (b[3]["tick"] + 0.0406 * 67)
        self.assertAlmostEqual(low.ground_primary_threat_per_tick, rules.consecration_primary_threat_per_tick * ratio)
        self.assertEqual((low.cost, low.family), (122, "Consecration"))

    def test_search_tries_each_rank_in_place_of_the_highest(self):
        rules, _ = self.rt.rules_for(self.ch, self.data, self.fight)
        orders = [names for names, _ in self.rt.rank_choices(rules)]
        self.assertTrue(any("Consecration (Rank 1)" in n and "Consecration" not in n for n in orders))
        tried, best, timed = self.rt.search(rules, 30, rules.max_mana, 3, width=8)
        self.assertTrue(tried)
        self.assertIs(best, tried[0])
        self.assertGreaterEqual(timed.threat, tried[0][0] - 1e-6)
        _, safe, _ = self.rt.search(rules, 30, rules.max_mana, 3, width=8, floor=1.0)
        self.assertAlmostEqual(safe[3].prevented, max(t[3].prevented for t in tried))
        self.assertEqual(tried[0][3].issues, ())

    def test_a_spellbook_entry_without_cost_or_cooldown_takes_the_models(self):
        # What rotation_observations.spell_rules reads from a slimmed entry: cost 0, no cooldowns.
        self.ch.spells = dict(self.ch.spells, **{"Holy Strike": dict(mana_cost=0, cooldown=None, gcd=None)})
        self.ch.bases = {k: v for k, v in self.ch.bases.items() if k != "Holy Strike"}
        rules, _ = self.rt.rules_for(self.ch, self.data, self.fight)
        strike = rules.actions["Holy Strike"]
        self.assertEqual(strike.cooldown, self.ch.model.ASSUMPTIONS["HSTRIKE_CD_TRUE"])
        self.assertEqual(strike.cost, self.ch.model.ASSUMPTIONS["COST_HSTRIKE"])
        self.assertEqual(strike.gcd_seconds(1.5), 1.5)
        self.ch.spells = dict(self.ch.spells, **{"Swift Judgement": dict(mana_cost=0, cooldown=None, gcd=None)})
        rules, _ = self.rt.rules_for(self.ch, self.data, self.fight)
        self.assertEqual(rules.actions["Swift Judgement"].cost, 0)     # free, also from a slimmed entry

    def test_swings_keep_crusader_up_and_holy_shield_blocks_carry_the_seal(self):
        rules, _ = self.rt.rules_for(self.ch, self.data, self.fight)
        self.assertEqual(rules.melee_swing_seconds, self.ch.char["SPEED"])
        self.assertGreater(rules.shield_fury_threat_per_proc, 0)

    def test_a_higher_level_names_the_ranks_the_spellbook_lacks(self):
        self.assertIn("Seal of Fury rank 6", self.rt.missing_ranks(self.ch.bases, 50))
        self.assertEqual(self.rt.missing_ranks(self.ch.bases, 30), [])

    def test_a_lower_level_drops_unlearned_abilities_and_ranks(self):
        self.ch.char = dict(self.ch.char, LEVEL=30)
        rules, _ = self.rt.rules_for(self.ch, self.data, dict(self.fight, MOB_LVL=30))
        # This spellbook saves only Holy Strike rank 6 (level 36), Holy Shield rank 2 (40) and Seal of Fury rank 5 (42).
        for name in ("Holy Strike", "Holy Shield", "Seal of Fury"):
            self.assertNotIn(name, rules.actions)
        self.assertIn("Swift Judgement", rules.actions)
        self.assertEqual(rules.actions["Consecration"].cost, 122)  # rank 1; rank 3 comes at 40
        self.assertNotIn("Consecration (Rank 1)", rules.actions)
        self.ch.char = dict(self.ch.char, LEVEL=24)
        rules, _ = self.rt.rules_for(self.ch, self.data, dict(self.fight, MOB_LVL=24))
        self.assertNotIn("Swift Judgement", rules.actions)  # talent row 4: 15 points, level 25

    def test_shieldsworn_strikes_sooner_and_echo_holy_shield_only_while_it_is_up(self):
        from rotation_search import run_priority
        rules, evidence = self.rt.rules_for(self.ch, self.data, self.fight)
        sw = self.rt.with_shieldsworn(rules, evidence, self.data, self.ch.model)
        strike = sw.actions["Holy Strike"]
        self.assertEqual(strike.cooldown, 6.0)
        self.assertGreater(strike.shield_echo_threat, 0)
        self.assertGreaterEqual(strike.mana_gain, 0)
        fight = dict(target_counts=[(0, 3)])
        alone = run_priority(sw, 7, sw.max_mana, ["Holy Strike"], **fight)
        plain = run_priority(replace(sw, actions=dict(sw.actions, **{"Holy Strike": replace(
            strike, shield_echo_threat=0)})), 7, sw.max_mana, ["Holy Strike"], **fight)
        self.assertAlmostEqual(alone.threat, plain.threat)  # no Holy Shield up: no echo
        shielded = run_priority(sw, 7, sw.max_mana, ["Holy Shield", "Holy Strike"], **fight)
        unechoed = run_priority(replace(sw, actions=dict(sw.actions, **{"Holy Strike": replace(
            strike, shield_echo_threat=0)})), 7, sw.max_mana, ["Holy Shield", "Holy Strike"], **fight)
        self.assertAlmostEqual(shielded.threat - unechoed.threat, strike.shield_echo_threat)



class ShieldswornRespecTest(unittest.TestCase):
    def test_every_respec_moves_four_points_and_respects_caps(self):
        import shieldsworn_respec as sr
        rows = list(sr.builds())
        self.assertEqual(rows[0][2], False)
        total = sum(sr.CURRENT.values())
        for name, ranks, shieldsworn in rows[1:]:
            self.assertTrue(shieldsworn)
            # 2 Retribution points out (plus Pursuit of Justice's 2), 3 Protection points in (plus Shieldsworn).
            self.assertEqual(sum(ranks.values()), total + 1, name)
            self.assertTrue(all(ranks[k] <= sr.CAPS[k] for k in sr.CAPS))
        self.assertEqual(len({tuple(sorted(r.items())) for _, r, _ in rows}), len(rows))

    def test_respec_build_switches_shieldsworn_at_level_52(self):
        import shieldsworn_respec as sr
        from test_talent_path import Base
        base = Base()
        rows = sr.report(base, [1], 20, .8, .5, 8, keep_pursuit=True)
        self.assertIn("Level 52", rows)
        self.assertIn("Current (no Shieldsworn)", rows)
        self.assertIn("Holy Strike", rows)

    def test_keeping_pursuit_spends_new_points_only(self):
        import shieldsworn_respec as sr
        for name, ranks, shieldsworn in sr.path_builds():
            level = 48 if name.startswith("Current") else int(name.split(":")[0].split()[1])
            moved = {k: ranks[k] - sr.CURRENT[k] for k in sr.CURRENT}
            self.assertTrue(all(v >= 0 for v in moved.values()), name)  # nothing leaves Retribution
            self.assertEqual(sum(moved.values()) + shieldsworn, level - 48, name)
            self.assertEqual(shieldsworn, level == 52, name)

if __name__ == "__main__":
    unittest.main()
