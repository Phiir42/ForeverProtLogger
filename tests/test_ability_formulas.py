"""Tests for model/ability_formulas.py and pipeline/rotation_theory.py (no SavedVariables or logs needed)."""
import math
import unittest
from types import SimpleNamespace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import ability_formulas as af

# Tooltips of the level-48 spellbook (snapshot #41, Holy spell power 147).
TIPS = {
    ("Seal of Fury",
     5): "Fills the Paladin with divine fury for 30 sec, causing melee attacks to deal an additional 33 "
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

    def test_sacred_arbiter_makes_the_weapon_share_a_decimal(self):
        text = "An instant strike that causes 55.2% weapon damage plus an additional 82 to 92 as Holy damage."
        rows = af.rank_bases([dict(name="Holy Strike", rank=7, tooltip=text)], 0)["Holy Strike"]
        self.assertEqual((rows[7]["weapon"], rows[7]["holy"]), (0.552, 87))
        self.assertIsNone(af.weapon_share("An instant strike."))

    def test_unreadable_tooltip_is_left_out(self):
        bases = af.rank_bases([dict(name="Holy Strike", rank=1, tooltip="no numbers")], 0)
        self.assertEqual(bases, {})

    def test_usable_rank_follows_learning_level(self):
        ranks = {1: {}, 2: {}, 3: {}}
        self.assertEqual(af.usable_rank("Consecration", ranks, 48), 3)
        self.assertEqual(af.usable_rank("Consecration", ranks, 35), 2)
        self.assertIsNone(af.usable_rank("Consecration", ranks, 19))
        self.assertEqual(af.usable_rank("Holy Shield", {1: {}, 2: {}}, 39), 1)


class EnemyArmorTest(unittest.TestCase):
    # The armor most creatures of a level show in the logs (docs/parser-validation.md, "Enemy armor by level").
    COMMON = {20: 861, 25: 1037, 30: 1212, 35: 1387, 38: 1724, 40: 1980, 42: 2262, 45: 2742, 48: 2907, 50: 3018,
              52: 3128, 55: 3292, 58: 3457, 60: 3566}

    def test_armor_follows_the_logged_values(self):
        for level, armor in self.COMMON.items():
            with self.subTest(level=level):
                self.assertAlmostEqual(af.mob_armor(level) / (af.ARMOR_MIX * armor), 1, delta=0.015)

    def test_armor_between_and_outside_the_logged_levels(self):
        self.assertAlmostEqual(af.mob_armor(50.5), (af.mob_armor(50) + af.mob_armor(51)) / 2)
        self.assertAlmostEqual(af.mob_armor(63) / af.ARMOR_MIX, 3731, delta=5)    # Classic's raid boss
        self.assertGreaterEqual(af.mob_armor(1), 0)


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
        self.assertAlmostEqual(t["JUDGE_MISS"], 17.0)
        self.assertAlmostEqual(t["GLANCE"], 0.465)
        self.assertAlmostEqual(t["MOB_DODGE"], 6.5)
        self.assertAlmostEqual(t["MOB_PARRY"], 14.0)

    # White swings of 9 to 22 December at levels 48 to 54, by enemy level less yours:
    # swings, dodged, parried, glancing (docs/parser-validation.md, "Your attacks by enemy level").
    WHITE = {-7: (303, 3, 7, 0), -6: (440, 7, 11, 0), -5: (754, 16, 17, 0), -4: (1581, 53, 45, 0),
             -3: (1325, 48, 44, 0), -2: (986, 29, 27, 1), 0: (577, 39, 25, 72), 1: (408, 24, 18, 96),
             2: (210, 13, 15, 74), 3: (134, 5, 13, 65), 4: (103, 4, 16, 55), 7: (98, 7, 30, 50), 9: (76, 10, 26, 34)}

    def test_dodge_parry_and_glancing_match_the_logged_swings(self):
        for diff, (n, *seen) in self.WHITE.items():
            t = af.hit_table(50, 50 + diff, hit=4.5)
            for key, count, scale in zip(("MOB_DODGE", "MOB_PARRY", "GLANCE"), seen, (100, 100, 1)):
                p = t[key] / scale
                with self.subTest(diff=diff, key=key):
                    self.assertLess(abs(count - n * p), 3 * math.sqrt(n * p * (1 - p)) + 1e-9 + (diff < 0))

    def test_judgement_misses_as_a_spell(self):
        # 11 of 64 Judgements missed enemies 3 and 4 levels above: 17%, where the melee table gives 4%.
        self.assertAlmostEqual(af.hit_table(50, 53, hit=4.5)["JUDGE_MISS"], 12.5)
        self.assertAlmostEqual(af.hit_table(50, 54, hit=4.5)["JUDGE_MISS"], 23.5)

    def test_a_glancing_blow_loses_more_on_a_higher_enemy(self):
        shares = [af.hit_table(50, 50 + diff, hit=4.5)["GLANCE_DMG"] for diff in range(5)]
        for share, logged in zip(shares, (0.955, 0.915, 0.733, 0.590, 0.374)):
            self.assertAlmostEqual(share, logged, delta=0.05)

    def test_spare_hit_survives_a_hit_swap(self):
        # 10% hit against enemies 8 levels below: losing 1% still leaves no misses, so the model must see the spare.
        t = af.hit_table(48, 40, hit=10)
        self.assertLess(t["OWN_MISS"], -1)

    def test_spare_expertise_survives_an_expertise_swap(self):
        t = af.hit_table(48, 48, hit=10, expertise=7)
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
        self.assertGreaterEqual(t["GLANCE"], 0)
        self.assertLessEqual(100 * t["GLANCE"] + t["OWN_MISS"] + t["MOB_DODGE"] + t["MOB_PARRY"], 100 + 1e-9)
        self.assertAlmostEqual(af.hit_table(60, 63, hit=9)["OWN_MISS"], -1.0)   # 1% spare hit
        self.assertLess(af.hit_table(47, 45, hit=4.5)["JUDGE_MISS"], 0)    # the log: 0 of 84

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
        from model import forever_prot_weights_model as m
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
        from model import forever_prot_weights_model as m
        from pipeline import rotation_character as rt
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

    def test_search_tries_each_rank_and_honors_the_prevention_floor(self):
        from test_rank_limits import example, LOW, GROUND
        from pipeline import rotation_theory as cli
        sheet = example()[0]
        _, rows, pick = cli.event_choices(sheet, self.fight, 3, 18, 1, floor=1.)
        self.assertTrue(any(LOW in r["priority"] and GROUND not in r["priority"] for r in rows))
        self.assertAlmostEqual(pick["taken"], min(r["taken"] for r in rows))

    def test_only_boss_trials_can_open_with_crusader(self):
        from pipeline import rotation_theory as cli
        from test_pull_sim import setup, ps
        for boss in (False, True):
            _, rows, _ = cli.event_choices(setup(), self.fight, 1, 15, 1, boss=boss)
            options = [r["priority"] for r in rows if ps.CRUSADER in r["priority"]]
            self.assertEqual(bool(options), boss)
            self.assertTrue(all(o[:3] == (ps.CRUSADER, ps.JUDGE, ps.FURY) for o in options))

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

    def test_shieldsworn_applies_once_and_only_echoes_while_shielded(self):
        from pipeline import rotation_theory as cli
        from test_pull_sim import setup, mobs, one, ps
        sheet = cli.sworn(setup())
        self.assertIs(cli.sworn(sheet), sheet)
        self.assertEqual(sheet.spells[ps.STRIKE].cooldown, 6)
        enc = ps.Encounter(mobs=mobs(swing_times=()), max_seconds=7)
        for shield in (0, 4):
            start = ps.Start(mana=500, shield_left=shield)
            result = one(sheet, enc, start, policy=ps.Priority((ps.STRIKE,)))
            self.assertEqual(result.counts["strikes"], 2)
            self.assertEqual(result.damage_by_source["holy_shield"] > 0, bool(shield))


if __name__ == "__main__":
    unittest.main()
