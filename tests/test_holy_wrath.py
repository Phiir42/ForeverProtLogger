"""Holy Wrath in pull_sim and its place check: a 2 s cast that hits and stuns every engaged Undead and Demon enemy."""
from dataclasses import replace
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from pipeline import live_encounters as le
from model import pull_sim as ps
from test_pull_sim import mobs, one, setup

TOOLTIP = ("Sends bolts of holy power in all directions, causing 400 to 466 Holy damage to all Undead and Demon "
           "targets within 20 yds and stunning them for 2 sec.")


class HolyWrath(unittest.TestCase):
    def setUp(self):
        self.spell = ps.Spell(cost=387, cooldown=60, cast_time=2.0, holy_range=(400, 400), stun_seconds=2.0)
        sheet = setup(char=dict(SP=100))
        self.sheet = replace(sheet, spells={**sheet.spells, ps.HOLY_WRATH: self.spell})
        self.policy = ps.Priority([ps.HOLY_WRATH])
        self.hit = 400.0 + ps.HOLY_WRATH_COEFFICIENT * 100

    def test_hits_every_undead_or_demon_at_the_end_of_the_cast(self):
        enemies = mobs(2, creature_type="Undead") + mobs(1, creature_type="Demon") + mobs(1, creature_type="Beast")
        r = one(self.sheet, ps.Encounter(mobs=enemies, max_seconds=5), policy=self.policy)
        self.assertEqual(r.casts, [(0, ps.HOLY_WRATH)])
        self.assertAlmostEqual(r.damage_by_source["holy_wrath"], 3 * self.hit)
        self.assertAlmostEqual(r.threat_by_source["holy_wrath"],
                               3 * self.hit * ps.threat_multipliers(self.sheet, True)["judgement"])
        self.assertEqual(r.paid, 387)
        self.assertEqual(r.counts["stuns"], 3)

    def test_needs_an_undead_or_demon_target(self):
        for kind in ("Beast", "Humanoid", None):
            r = one(self.sheet, ps.Encounter(mobs=mobs(creature_type=kind), max_seconds=5), policy=self.policy)
            self.assertEqual((r.casts, r.paid), ([], 0))

    def test_cast_time_cooldown_and_crit(self):
        crit = replace(self.sheet, char=dict(self.sheet.char, HOLY_CRIT=100))
        r = one(crit, ps.Encounter(mobs=mobs(creature_type="Undead", leave=70.0, swing=0.0), max_seconds=70),
                policy=self.policy)
        # The cooldown starts at the end of the 2 s cast (no hits, so no pushback).
        self.assertEqual([t for t, n in r.casts], [0, 2.0 * ps.gcd_scale(crit.char) + 60])
        self.assertAlmostEqual(r.damage_by_source["holy_wrath"], 2 * 1.5 * self.hit)

    def test_stun_delays_the_enemy_swings(self):
        enc = ps.Encounter(mobs=mobs(creature_type="Undead", swing_times=(2.5, 3.5, 5.0)), max_seconds=6)
        with_stun = one(self.sheet, enc, policy=self.policy)
        no_stun = replace(self.sheet, spells={**self.sheet.spells, ps.HOLY_WRATH: replace(self.spell,
            stun_seconds=None)})
        without = one(no_stun, enc, policy=self.policy)
        self.assertEqual(without.counts["stuns"], 0)
        self.assertLess(with_stun.counts["swings_in"], without.counts["swings_in"])

    def test_swings_during_the_cast_are_never_avoided(self):
        enemies = mobs(creature_type="Undead", swing_times=(0.5, 1.0))
        sheet = replace(self.sheet, values=dict(self.sheet.values, MOB_MISS=0.0))
        r = one(sheet, ps.Encounter(mobs=enemies, max_seconds=1.8), policy=self.policy)
        self.assertEqual(r.counts["cast_swings"], 2)

    def test_no_target_left_costs_nothing(self):
        enc = ps.Encounter(mobs=mobs(creature_type="Undead", leave=1.0), max_seconds=3)
        r = one(self.sheet, enc, policy=self.policy)
        self.assertEqual((r.paid, r.damage_by_source["holy_wrath"]), (0, 0))

    def test_rule_reads_the_tooltip_without_spell_power(self):
        rule = dict(mana_cost=387, gcd=1.5, cooldown=60, cast_time=1.7, tooltip=TOOLTIP)   # hasted tooltip
        ch = SimpleNamespace(spells={ps.HOLY_WRATH: rule}, char=dict(LEVEL=51),
                             snap=dict(header=dict(level=51), stats=dict(GetSpellBonusDamage=[0, 100])))
        spell = le.holy_wrath_rule(ch)
        self.assertAlmostEqual(spell.holy_range[0] + ps.HOLY_WRATH_COEFFICIENT * 100, 400)
        self.assertEqual((spell.cast_time, spell.stun_seconds, spell.cost), (ps.HOLY_WRATH_CAST, 2.0, 387))
        self.assertIsNone(le.holy_wrath_rule(ch, stun=False).stun_seconds)
        for key in rule:
            ch.spells[ps.HOLY_WRATH] = {k: v for k, v in rule.items() if k != key}
            self.assertIsNone(le.holy_wrath_spell(ch))
        self.assertIsNone(le.holy_wrath_spell(SimpleNamespace(spells={})))

    def test_places(self):
        order = (ps.JUDGE, ps.SHIELD, ps.EXORCISM, ps.STRIKE, ps.GROUND)
        self.assertEqual(le.with_holy_wrath(order, "first")[0], ps.HOLY_WRATH)
        self.assertEqual(le.with_holy_wrath(order, "early"),
                         (ps.JUDGE, ps.SHIELD, ps.HOLY_WRATH, ps.EXORCISM, ps.STRIKE, ps.GROUND))
        self.assertEqual(le.with_holy_wrath(order, "last")[-1], ps.HOLY_WRATH)

    def test_check_types_every_enemy_and_keeps_exorcism_in_both_orders(self):
        exorcism = ps.Spell(cost=212, cooldown=15, holy_range=(300, 300))
        enc = ps.Encounter(mobs=mobs(3, creature_type="Beast", leave=None, hp=4000), max_seconds=120,
                           heal_per_second=0)
        cases = [(1.0, (self.sheet, enc, ps.Start(self.sheet.char["MANA"])))]
        res = le.holy_wrath_check(cases, ((ps.JUDGE, ps.STRIKE), False), 0.0, 0, self.spell, (exorcism, "early"))
        self.assertEqual(len(res["rows"]), 2 + len(le.HOLY_WRATH_PLACES))
        self.assertIn(res["place"], (None, *le.HOLY_WRATH_PLACES))
        self.assertIsInstance(res["before"], bool)
        self.assertTrue(all(ps.EXORCISM in r["priority"] for r in res["rows"]))
        self.assertNotIn(ps.HOLY_WRATH, res["rows"][0]["priority"])
        self.assertLess(res["rows"][1]["seconds"], res["rows"][0]["seconds"])
        before, first = res["rows"][-1], res["rows"][1]
        # Cast before the pull, and in the order only at the order's own best place.
        self.assertEqual(ps.HOLY_WRATH in before["priority"], res["place"] is not None)
        self.assertLess(before["seconds"], res["rows"][0]["seconds"])
        self.assertLessEqual(before["taken"], first["taken"])    # no swing lands during a cast made before the pull

    def test_place_stays_an_order_place_when_the_cast_before_the_pull_wins(self):
        # The in-combat place is kept as the fallback when the cast before the pull is not made; "before" is its own
        # flag, so a band that picks it still shows Holy Wrath in combat (review of PR 438, failure 1).
        enc = ps.Encounter(mobs=mobs(5, creature_type="Undead", leave=None, hp=4000), max_seconds=120,
                           heal_per_second=0)
        cases = [(1.0, (self.sheet, enc, ps.Start(self.sheet.char["MANA"])))]
        strong = replace(self.spell, holy_range=(3000, 3000))     # strong enough that every place beats none
        res = le.holy_wrath_check(cases, ((ps.JUDGE, ps.STRIKE), False), 0.0, 0, strong)
        self.assertTrue(res["before"])
        self.assertIs(le.exorcism_choice(res["rows"]), res["rows"][-1])
        in_order = le.exorcism_choice(res["rows"][:-1])
        self.assertEqual(res["place"], le.HOLY_WRATH_PLACES[res["rows"].index(in_order) - 1])
        self.assertEqual(res["rows"][-1]["priority"], in_order["priority"])     # the place stays after the cast

    def test_boss_band_has_no_cast_before_the_pull(self):
        # The addon offers the cast before the pull on packs only (review of PR 438, failure 2).
        enc = ps.Encounter(mobs=mobs(3, creature_type="Undead", leave=None, hp=4000), max_seconds=120,
                           heal_per_second=0)
        cases = [(1.0, (self.sheet, enc, ps.Start(self.sheet.char["MANA"])))]
        res = le.holy_wrath_check(cases, ((ps.JUDGE, ps.STRIKE), False), 0.0, 0, self.spell, before=False)
        self.assertEqual(len(res["rows"]), 1 + len(le.HOLY_WRATH_PLACES))
        self.assertFalse(res["before"])

    def test_cast_before_the_pull_needs_its_mana_and_cooldown(self):
        enc = ps.Encounter(mobs=mobs(2, creature_type="Undead"), max_seconds=5)
        self.assertEqual(self.before(enc, mana=100).damage_by_source["holy_wrath"], 0)
        start = ps.Start(self.sheet.char["MANA"], holy_wrath_before=True, cooldowns={ps.HOLY_WRATH: 30.0})
        self.assertEqual(one(self.sheet, enc, start=start).damage_by_source["holy_wrath"], 0)

    def test_checks_type_enemies_by_creature_id_on_pulls_with_an_eligible_enemy(self):
        # A pack's size is not its number of Undead and Demon enemies: only the logged ones are typed, and pulls
        # with none are left out while any recorded pull has one.
        mixed = ps.Encounter(mobs=mobs(1, creature_id=5271, leave=None, hp=4000) + mobs(2, creature_id=1, leave=None,
                                                                                         hp=4000),
                             max_seconds=120, heal_per_second=0)
        none = ps.Encounter(mobs=mobs(3, creature_id=1, leave=None, hp=4000), max_seconds=120, heal_per_second=0)
        start = ps.Start(self.sheet.char["MANA"])
        cases, typed = le.typed_cases([(1.0, (self.sheet, mixed, start)), (1.0, (self.sheet, none, start))],
                                      le.UNDEAD_OR_DEMON)
        self.assertEqual((len(cases), typed), (1, "logged"))
        self.assertEqual([m.creature_type for m in cases[0][1][1].mobs], ["Undead", None, None])
        res = le.holy_wrath_check([(1.0, (self.sheet, mixed, start))], ((ps.JUDGE, ps.STRIKE), False), 0.0, 0,
                                  self.spell)
        self.assertEqual((res["typed"], res["pulls"]), ("logged", 1))
        self.assertAlmostEqual(res["eligible"], 1 / 3)
        r = self.before(le.typed_cases([(1.0, (self.sheet, mixed, start))], le.UNDEAD_OR_DEMON)[0][0][1][1])
        self.assertAlmostEqual(r.damage_by_source["holy_wrath"], self.hit)        # one eligible enemy of three

    def test_an_immune_undead_is_not_an_eligible_enemy(self):
        # Atal'ai Deathwalker's Spirit (8317) is Undead and immune to these spells.
        enc = ps.Encounter(mobs=mobs(1, creature_id=5271, leave=None, hp=4000) + mobs(1, creature_id=8317, leave=None,
                                                                                       hp=4000),
                           max_seconds=120, heal_per_second=0)
        for kinds in (le.UNDEAD_OR_DEMON, le.UNDEAD):
            cases, typed = le.typed_cases([(1.0, (self.sheet, enc, ps.Start(self.sheet.char["MANA"])))], kinds)
            self.assertEqual(typed, "logged")
            self.assertEqual([m.creature_type for m in cases[0][1][1].mobs], ["Undead", None])

    def test_a_kill_by_the_cast_before_the_pull_counts_the_cast_time(self):
        # The cast before the pull spends its cast time; a pull it ends at once still has elapsed time (third review
        # of PR 438: a zero-second kill aborted the comparison).
        weak = ps.Encounter(mobs=mobs(1, creature_id=5271, leave=None, hp=350), max_seconds=120, heal_per_second=0)
        other = ps.Encounter(mobs=mobs(1, creature_id=1, leave=None, hp=4000), max_seconds=120, heal_per_second=0)
        start = ps.Start(self.sheet.char["MANA"])
        res = le.holy_wrath_check([(1.0, (self.sheet, weak, start)), (1.0, (self.sheet, other, start))],
                                  ((ps.JUDGE, ps.STRIKE), False), 0.0, 0, self.spell)
        self.assertAlmostEqual(res["rows"][-1]["seconds"], self.spell.cast_time)
        undead = replace(weak, mobs=mobs(1, creature_type="Undead", leave=None, hp=350))
        self.assertEqual(self.before(undead).counts["before_cast"], self.spell.cast_time)
        self.assertNotIn("before_cast", one(self.sheet, undead).counts)

    def test_the_cast_before_the_pull_takes_its_hasted_time(self):
        # Sixth review of PR 438: the cast in combat is hasted (pull_sim cast_length), so the one before the pull is
        # too; Sunken Temple's casts took 1.75 s of a 2 s cast.
        hasted = replace(self.sheet, char=dict(self.sheet.char, SPEED=1.75, W_SPEED=2.0))
        enc = ps.Encounter(mobs=mobs(1, creature_type="Undead"), max_seconds=5)
        r = one(hasted, enc, start=ps.Start(hasted.char["MANA"], holy_wrath_before=True))
        self.assertAlmostEqual(r.counts["before_cast"], self.spell.cast_time * 1.75 / 2.0)

    def test_a_zero_second_kill_by_any_opening_cast_still_compares(self):
        # Fifth review of PR 438: an opening Exorcism that kills the only kept pull at once left no elapsed time.
        weak = ps.Encounter(mobs=mobs(1, creature_id=5271, leave=None, hp=350), max_seconds=120, heal_per_second=0)
        other = ps.Encounter(mobs=mobs(1, creature_id=1, leave=None, hp=4000), max_seconds=120, heal_per_second=0)
        start = ps.Start(self.sheet.char["MANA"])
        res = le.exorcism_check([(1.0, (self.sheet, weak, start)), (1.0, (self.sheet, other, start))],
                                ((ps.JUDGE, ps.STRIKE), False), 0.0, 0,
                                ps.Spell(cost=212, cooldown=15, gcd=1.5, holy_range=(400, 400)))
        self.assertTrue(all(r["seconds"] >= le.MIN_PULL_SECONDS for r in res["rows"]))

    def test_report_says_how_the_check_typed_its_enemies(self):
        from pipeline import event_report
        self.assertIn("33% of their enemies eligible", event_report.typed_note(dict(typed="logged", eligible=1 / 3)))
        self.assertIn("upper bound", event_report.typed_note(dict(typed="assumed", eligible=1.0)))
        self.assertIn("your target taken as eligible", event_report.typed_note(dict(typed="target", eligible=0.5)))
        self.assertEqual(event_report.typed_note({}), "")

    def test_exorcism_and_turn_undead_checks_type_the_same_way(self):
        enc = ps.Encounter(mobs=mobs(1, creature_id=5271, leave=None, hp=4000) + mobs(1, creature_id=1, leave=None,
                                                                                       hp=4000),
                           max_seconds=120, heal_per_second=0)
        cases = [(1.0, (self.sheet, enc, ps.Start(self.sheet.char["MANA"])))]
        exorcism = le.exorcism_check(cases, ((ps.JUDGE, ps.STRIKE), False), 0.0, 0,
                                     ps.Spell(cost=212, cooldown=15, holy_range=(300, 300)))
        # Exorcism goes on your target, which the addon requires eligible: the kept pull types every enemy.
        self.assertEqual((exorcism["typed"], exorcism["eligible"], exorcism["pulls"]), ("target", 0.5, 1))
        kept, how = le.typed_cases(cases, le.UNDEAD_OR_DEMON, target_only=True)
        self.assertEqual([m.creature_type for m in kept[0][1][1].mobs], ["Undead", "Undead"])
        turn = le.turn_check(cases, ((ps.JUDGE, ps.STRIKE), False), 0.0, 0, ps.Spell(cost=100, cooldown=30))
        self.assertEqual((turn["typed"], turn["pulls"]), ("logged", 1))

    def test_checks_assume_every_enemy_eligible_without_a_logged_one(self):
        enc = ps.Encounter(mobs=mobs(3, leave=None, hp=4000), max_seconds=120, heal_per_second=0)
        cases, typed = le.typed_cases([(1.0, (self.sheet, enc, ps.Start(self.sheet.char["MANA"])))],
                                      le.UNDEAD_OR_DEMON)
        self.assertEqual(typed, "assumed")
        self.assertEqual([m.creature_type for m in cases[0][1][1].mobs], ["Undead"] * 3)
        turn, _ = le.typed_cases([(1.0, (self.sheet, replace(enc, mobs=mobs(1, creature_id=5271)), None))],
                                 le.UNDEAD)
        self.assertEqual(turn[0][1][1].mobs[0].creature_type, "Undead")
        demon = le.creature_types().get(next(i for i, t in le.creature_types().items() if t == "Demon"))
        self.assertEqual(demon, "Demon")

    def before(self, enc, policy=None, mana=None):
        start = ps.Start(self.sheet.char["MANA"] if mana is None else mana, holy_wrath_before=True)
        return one(self.sheet, enc, start=start, policy=policy)

    def test_cast_before_the_pull_lands_as_the_pack_arrives_without_pushback(self):
        enemies = mobs(2, creature_type="Undead", swing_times=(0.1, 0.4, 0.8)) + mobs(1, creature_type="Beast")
        r = self.before(ps.Encounter(mobs=enemies, max_seconds=5))
        self.assertAlmostEqual(r.damage_by_source["holy_wrath"], 2 * self.hit)
        self.assertEqual(r.paid, 387)
        self.assertEqual(r.counts["stuns"], 2)
        self.assertEqual(r.counts["pushback"], 0.0)
        self.assertEqual(r.counts["cast_swings"], 0)
        self.assertNotIn(ps.HOLY_WRATH, [n for _, n in r.casts])

    def test_cast_before_the_pull_misses_enemies_that_join_later(self):
        enemies = mobs(1, creature_type="Undead") + mobs(1, creature_type="Undead", arrive=3.0)
        r = self.before(ps.Encounter(mobs=enemies, max_seconds=5))
        self.assertAlmostEqual(r.damage_by_source["holy_wrath"], self.hit)
        late = self.before(ps.Encounter(mobs=mobs(2, creature_type="Undead", arrive=1.5), max_seconds=5))
        self.assertAlmostEqual(late.damage_by_source["holy_wrath"], 2 * self.hit)    # the pack opens late

    def test_cast_before_the_pull_starts_the_cooldown_and_costs_its_mana_once(self):
        enc = ps.Encounter(mobs=mobs(creature_type="Undead", leave=70.0, swing=0.0, hp=10 ** 6), max_seconds=70)
        r = self.before(enc, policy=self.policy)
        self.assertEqual([t for t, n in r.casts if n == ps.HOLY_WRATH], [60.0])
        self.assertAlmostEqual(r.damage_by_source["holy_wrath"], 2 * self.hit)
        plain = one(self.sheet, enc, policy=self.policy)
        self.assertAlmostEqual(r.paid, plain.paid)          # two casts either way within 70 s

    def test_cast_before_the_pull_needs_an_undead_or_demon_and_the_spell(self):
        enc = ps.Encounter(mobs=mobs(creature_type="Beast"), max_seconds=5)
        self.assertEqual(self.before(enc).damage_by_source["holy_wrath"], 0)
        no_spell = replace(self.sheet, spells={k: v for k, v in self.sheet.spells.items() if k != ps.HOLY_WRATH})
        start = ps.Start(self.sheet.char["MANA"], holy_wrath_before=True)
        r = one(no_spell, ps.Encounter(mobs=mobs(creature_type="Undead"), max_seconds=5), start=start)
        self.assertEqual(r.damage_by_source["holy_wrath"], 0)

    def test_without_the_flag_nothing_changes(self):
        enc = ps.Encounter(mobs=mobs(2, creature_type="Undead"), max_seconds=8)
        a = one(self.sheet, enc, start=ps.Start(self.sheet.char["MANA"]), policy=self.policy)
        b = one(self.sheet, enc, start=ps.Start(self.sheet.char["MANA"], holy_wrath_before=False), policy=self.policy)
        self.assertEqual((a.threat, a.taken, a.paid), (b.threat, b.taken, b.paid))

    def test_stun_before_the_pull_delays_the_first_swings(self):
        enc = ps.Encounter(mobs=mobs(creature_type="Undead", swing_times=(0.5, 1.5, 3.0)), max_seconds=4)
        with_wrath = self.before(enc)
        without = one(self.sheet, enc)
        self.assertLess(with_wrath.counts["swings_in"], without.counts["swings_in"])


if __name__ == "__main__":
    unittest.main()
