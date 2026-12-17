import os
import tempfile
import unittest
from collections import Counter

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import recorded_encounters as lsr

GUID = "Player-1-0000000A"
LINE = (f"11/7/2026 21:40:28.784-5  COMBATANT_INFO,{GUID},0,55,31,84,37,52,0,0,5,0,0,0,0,0,0,0,0,0,0,0,0,0,"
        "1338,1486,[(105706,130435,5),(105705,130434,2),(105703,130432,3)],(0,0,0,0),"
        "[(0,0,(),(),()),(281265,20,(),(),()),(3480,22,(),(),()),(6125,1,(),(),()),(250491,20,(8481,0,0),(),())],"
        "[],1,0,0,0")


def native(attackers, melee, white, landed=(), ret=None, refund=None, mana_max=1000):
    """A parse_combatlog pull with only what measure() reads. melee: {state: Counter} of swings from the front."""
    return dict(attackers={str(i): a for i, a in enumerate(attackers)},
                incoming_melee={k: dict(v) for k, v in melee.items()},
                incoming_arc=dict(front={k: dict(v) for k, v in melee.items()}, behind={}),
                outgoing_white=dict(outcomes=white), incoming_landed=list(landed),
                abilities={"Retribution Aura": dict(by_sp=ret)} if ret else {},
                mana_gains={"Shield Specialization": refund} if refund else {}, mana=dict(max=mana_max))


class CombatantInfo(unittest.TestCase):
    def test_fields(self):
        r = lsr.combatant_info(LINE)
        self.assertEqual(r["guid"], GUID)
        self.assertEqual(r["stats"], [55, 31, 84, 37, 52])
        self.assertEqual(r["ratings"][2], 5)
        self.assertEqual(r["armor"], 1338)
        self.assertEqual(r["talents"], [(105706, 130435, 5), (105705, 130434, 2), (105703, 130432, 3)])
        self.assertEqual(r["items"], [0, 281265, 3480, 6125, 250491])
        self.assertEqual(r["enchants"], [0, 0, 0, 0, 8481])

    def test_level_is_talent_points_plus_nine(self):
        self.assertEqual(lsr.character_level(lsr.combatant_info(LINE)), 19)

    def test_records_of_one_character_and_the_one_in_effect(self):
        other = LINE.replace(GUID, "Player-1-0000000B").replace("21:40:28", "21:30:00")
        later = LINE.replace("21:40:28", "21:50:00")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "log.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join([other, LINE, later]) + "\n")
            records = lsr.combatant_records(path, GUID)
        self.assertEqual(len(records), 2)
        first, second = records
        self.assertIs(lsr.record_at(records, first["time"] - 600), first)      # before any: the first
        self.assertIs(lsr.record_at(records, first["time"] + 60), first)
        self.assertIs(lsr.record_at(records, second["time"] + 60), second)
        self.assertIsNone(lsr.record_at([], 0))


class Measure(unittest.TestCase):
    def pulls(self):
        mob = dict(level=30, swings=100, npc_id=1)
        melee = dict(none=Counter(hit=70, miss=6, dodge=8, parry=6, block_partial=10))
        white = dict(hit=80, crit=20)
        landed = [[40, 70, 30, 0, "none", "block_partial"]] * 3 + [[50, 75, 25, 0, "none", "block_partial"]]
        return [native([mob], melee, white, landed, ret={"40|-": [50, 1000, 0]},
                       refund=dict(n=2, amount=80)) for _ in range(2)]

    def test_chances_on_the_sheet_scale(self):
        m = lsr.measure(self.pulls(), 32)
        shift = 0.2 * (32 - 30)
        self.assertAlmostEqual(m["DODGE"], 8 - shift)
        self.assertAlmostEqual(m["PARRY"], 6 - shift)
        self.assertAlmostEqual(m["BLOCK"], 10 - shift)
        self.assertEqual(m["block_value"], 30)
        self.assertAlmostEqual(m["ss_refund"], 0.04)
        self.assertEqual(m["ret"], (20.0, 40.0, 100))
        self.assertAlmostEqual(m["CRIT"], 20 - lsr.LEVEL_CRIT_PER_POINT * 5 * 2)

    def test_defense_never_below_five_per_level_and_fits_the_misses(self):
        m = lsr.measure(self.pulls(), 32)
        # 6% misses: 5 + 0.04 x (DEF - 150) = 6 at DEF 175, your 160 plus 15
        self.assertEqual(m["DEF"], 175)
        few = self.pulls()
        for lp in few:
            lp["incoming_melee"]["none"]["miss"] = 0
        self.assertEqual(lsr.measure(few, 32)["DEF"], 160)

    def test_crits_enter_the_defense_fit_from_level_40(self):
        def with_crits(level_mob):
            out = []
            for lp in self.pulls():
                lp["attackers"]["0"]["level"] = level_mob
                lp["incoming_melee"]["none"]["hit"] -= 5          # same swings, 5 of the hits crit
                lp["incoming_melee"]["none"]["crit"] = 5
                out.append(lp)
            return out
        # Below level 40 enemies do not crit, so turning 5 hits into crits leaves the misses' fit.
        self.assertEqual(lsr.measure(with_crits(30), 32)["DEF"], lsr.measure(self.pulls(), 32)["DEF"])
        plain = self.pulls()
        for lp in plain:
            lp["attackers"]["0"]["level"] = 40
        # At 42 the same 5 crits a pull lower the defense the misses alone give.
        self.assertLess(lsr.measure(with_crits(40), 42)["DEF"], lsr.measure(plain, 42)["DEF"])

    def test_dual_wielders_explain_part_of_the_misses(self):
        plain = lsr.measure(self.pulls(), 32)["DEF"]
        self.assertLess(lsr.measure(self.pulls(), 32, dual=frozenset({1}))["DEF"], plain)

    def test_hit_is_the_least_that_explains_no_misses(self):
        hit = lsr.measure(self.pulls(), 32)["HIT"]
        self.assertLessEqual(lsr.af.hit_table(32, 30, hit)["OWN_MISS"], 0)
        self.assertGreater(lsr.af.hit_table(32, 30, hit - 0.5)["OWN_MISS"], 0)


class Sheet(unittest.TestCase):
    def template(self):
        def spell(name, rank, sid, cost=10):
            return dict(name=name, rank=f"Rank {rank}", spell_id=sid, mana_cost=cost)
        spells = [spell("Seal of Fury", r, 100 + r) for r in (1, 2, 3, 4)]
        spells += [spell("Holy Shield", 1, 200), dict(name="Judgement", rank="", spell_id=300, mana_cost=60)]
        return dict(spellbook=dict(spells=spells), stats={})

    def test_ranks_learned_by_the_level_or_cast(self):
        snap = lsr.sheet_snapshot(self.template(), 25, set(), 10.0, 1.0)
        names = Counter(s["name"] for s in snap["spellbook"]["spells"])
        self.assertEqual(names, Counter({"Seal of Fury": 2, "Judgement": 1}))  # ranks at 10 and 18; Holy Shield at 30
        cast = lsr.sheet_snapshot(self.template(), 25, {101}, 10.0, 1.0)
        self.assertEqual(Counter(s["name"] for s in cast["spellbook"]["spells"])["Seal of Fury"], 1)
        self.assertEqual(snap["stats"]["GetManaRegen"], [11.0, 1.0])

    def test_spirit_regen(self):
        self.assertAlmostEqual(lsr.spirit_regen(124), 21.75)
        self.assertAlmostEqual(lsr.spirit_regen(33), 8.25)

    def test_costs_from_the_log(self):
        pulls = [dict(casts={"Judgement": dict(n=2, cost=100), "Hammer of Wrath": dict(n=1, cost=300)}),
                 dict(casts={"Judgement": dict(n=1, cost=60)})]
        self.assertEqual(lsr.native_costs(pulls), {"Judgement": 50, "Hammer of Wrath": 300})

    def test_talent_values_per_rank(self):
        v = lsr.talent_values(Counter({"Redoubt": 3, "Reckoning": 2, "Shield Specialization": 1,
                                       "Improved Righteous Fury": 2, "Iron Creed": 0}), 0.4)
        self.assertAlmostEqual(v["REDOUBT"], 0.18)
        self.assertAlmostEqual(v["RECK_CRIT"], 0.4)
        self.assertAlmostEqual(v["RECK_BLOCK"], 0.16)
        self.assertAlmostEqual(v["SHIELD_SPEC"], 1.15)
        self.assertAlmostEqual(v["IMP_RF"], 0.08)
        self.assertAlmostEqual(v["HSTRIKE_THREAT"], 1.0)


class ManaWell(unittest.TestCase):
    def test_continuous_income_omits_ticks_logged_gains_caps_and_spirit(self):
        def reading(t, mana, cost=None, cap=100):
            return dict(t=t, mana=mana, mana_max=cap, player_cast=cost is not None, native_cost=cost)
        readings = [reading(0, 80, 50), reading(.1, 30), reading(.5, 30), reading(1, 32),
                    reading(1.5, 52), reading(2, 54), reading(2.5, 55), reading(3, 57),
                    reading(3.5, 100), reading(4, 101, cap=110), reading(4.5, 106, cap=110)]
        trace = dict(carry_in=dict(last_spend=None), mana_readings=readings, mana_changes=[dict(t=2)])
        self.assertEqual(lsr.passive_sample(trace, 5), (4, 1.4))

    def test_passive_rate_excludes_the_tested_pull_and_distant_buffs(self):
        samples = [(400, 5), (0, 0), (5, 2), (0, 0), (200, 2), (0, 0), (5, 3)]
        self.assertEqual(lsr.passive_mp5(samples, 4), 10)
        self.assertEqual(lsr.passive_mp5(samples, 0), 0)

    def cond(self, steps):
        return dict(regen=dict(inside=dict(positive_steps=Counter(steps))))

    def test_recurring_tick(self):
        conds = [self.cond({1: 50, 20: 5, 21: 3}), self.cond({20: 2, 3: 4})]
        self.assertAlmostEqual(lsr.mana_well(conds), (20 * 7 + 21 * 3) / 10)

    def test_none_when_rare(self):
        self.assertIsNone(lsr.mana_well([self.cond({5: 50, 6: 23, 20: 4})]))
        self.assertIsNone(lsr.mana_well([self.cond({1: 50, 20: 4})]))
        self.assertIsNone(lsr.mana_well([]))


class RecordedPrices(unittest.TestCase):
    def test_recorded_rank_and_cast_time_override_the_session_estimate(self):
        from dataclasses import replace
        from test_pull_sim import setup
        spells = [("Seal of Fury", 20163, 90, 81), ("Holy Light", 1042, 275, 275),
                  ("Exorcism", 879, 85, 76), ("Hammer of Justice", 5589, 75, 68),
                  ("Cleanse", 4987, 101, 82), ("Blessing of Wisdom", 19850, 45, 33),
                  ("Unknown", 1, 50, 17)]
        sheet = replace(setup(), spells={n: lsr.ps.Spell(cost=17, cooldown=8) for n, *_ in spells})
        trace = dict(casts=[dict(name=n, spell_id=i, native_cost=c) for n, i, c, _ in spells])
        result = lsr.recorded_prices(sheet, trace, [(0, n, None) for n, *_ in spells])
        for name, _, _, price in spells:
            self.assertEqual(result.spells[name].cost, price)
            self.assertEqual(result.spells[name].cooldown, 8)
            self.assertEqual(sheet.spells[name].cost, 17)

    def test_distinct_rank_names_and_ambiguous_costs(self):
        from dataclasses import replace
        from test_pull_sim import setup
        spells = ["Consecration", "Consecration (Rank 1)", "Judgement", "Judgement"]
        sheet = replace(setup(), spells={key: lsr.ps.Spell(cost=65) for key in spells})
        trace = dict(casts=[dict(name=n.split(" (")[0], native_cost=c)
                            for n, c in zip(spells, (320, 135, 74, 75))])
        result = lsr.recorded_prices(sheet, trace, [(0, n, None) for n in spells])
        self.assertEqual([result.spells[n].cost for n in spells], [288, 122, 65, 65])


class WeaponAndSwings(unittest.TestCase):
    def test_native_weapon_slot_preserves_empty_earlier_slots(self):
        self.assertEqual(lsr.main_hand(dict(items=[0] * 15 + [279886, 275051])), 279886)
        self.assertIsNone(lsr.main_hand(dict(items=[123])))
        self.assertIsNone(lsr.main_hand({}))

    def test_haste_needs_a_matching_weapon_period(self):
        fast = 1.9 / 1.15
        self.assertEqual(lsr.weapon_timing(279886, 1.903), (1.9, 1.9))
        self.assertEqual(lsr.weapon_timing(279886, 1.658), (1.9, fast))
        self.assertEqual(lsr.weapon_timing(279886, 1.903, [1.65]), (1.9, 1.9))
        self.assertEqual(lsr.weapon_timing(279886, 1.903, [1.65, 1.66, 1.9]), (1.9, fast))
        self.assertEqual(lsr.weapon_timing(279886, 1.658, [1.90, 1.91]), (1.9, 1.9))
        self.assertEqual(lsr.weapon_timing(17719, None), (2.2, 2.2))
        self.assertEqual(lsr.weapon_timing(1, 1.65), (1.65, 1.65))

    def test_white_range(self):
        pulls = [dict(outgoing_white=dict(bases=list(range(100, 110))))]
        self.assertEqual(lsr.white_range(pulls), (99.0, 110.0))
        self.assertIsNone(lsr.white_range([dict(outgoing_white=dict(bases=[1, 2]))]))

    def test_swing_seconds(self):
        trace = dict(melee=[dict(event="SWING_DAMAGE", t=2.0 * k) for k in range(12)])
        self.assertEqual(lsr.swing_seconds([trace]), 2.0)


if __name__ == "__main__":
    unittest.main()
