"""Touch of the Grave and Hammer of Wrath in model/pull_sim.py."""
import unittest
from dataclasses import replace
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_sim as ps
from test_pull_sim import SPELLS, mobs, one, setup

HAMMER = ps.Spell(cost=295, cooldown=6.0, gcd=1.5, cast_time=1.0)
QUIET = dict(RET=0, SPIKE_DMG=0.0)


def target(hp, **kw):
    """An enemy with tracked health that never swings unless given a swing."""
    return ps.Mob(**dict(dict(level=47, armor=0.0, hp=hp, swing=0.0), **kw))


class TouchOfTheGrave(unittest.TestCase):
    def test_off_by_default_and_the_other_rolls_do_not_move(self):
        enc = ps.Encounter(mobs=mobs(2), max_seconds=60)
        plain = one(setup(), enc, policy=ps.Priority(tuple(SPELLS)), seed=3)
        drained = one(setup(grave_chance=1.0), enc, policy=ps.Priority(tuple(SPELLS)), seed=3)
        self.assertEqual((plain.counts["grave"], plain.damage_by_source["grave"]), (0, 0))
        self.assertGreater(drained.counts["grave"], 0)
        for key in ("white", "seal", "judgement", "holy_strike"):
            self.assertEqual(plain.damage_by_source[key], drained.damage_by_source[key])
        self.assertEqual(plain.taken, drained.taken)

    def test_damage_heal_and_cooldown(self):
        s = setup(char=dict(HP=5000, SPEED=2.0), values=QUIET, grave_chance=1.0)
        r = one(s, ps.Encounter(mobs=mobs(1, swing=0.0, leave=61.0), max_seconds=61), ps.Start(mana=0, seal=None))
        # every landed swing could draw one, so they come 15 s apart on the first swing after each cooldown
        n = r.counts["grave"]
        self.assertEqual(n, 4)        # swings every 2 s: drains at 0, 16, 32 and 48
        self.assertAlmostEqual(r.damage_by_source["grave"], n * 0.04 * 5000)
        self.assertAlmostEqual(r.healing["grave"], n * 0.05 * 5000)
        self.assertAlmostEqual(r.threat_by_source["grave"], r.damage_by_source["grave"] * 1.8)

    def test_damage_share_before_8_december(self):
        s = setup(char=dict(HP=5000, SPEED=2.0), values=QUIET, grave_chance=1.0, grave_damage=0.05)
        r = one(s, ps.Encounter(mobs=mobs(1, swing=0.0, leave=61.0), max_seconds=61), ps.Start(mana=0, seal=None))
        self.assertAlmostEqual(r.damage_by_source["grave"], r.counts["grave"] * 0.05 * 5000)

    def test_chance_per_landed_hit(self):
        s = setup(values=QUIET, grave_chance=ps.GRAVE_CHANCE)
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=14.9), max_seconds=14.9)
        pulls = [one(s, enc, ps.Start(mana=0, seal=None), seed=k) for k in range(600)]
        swings = pulls[0].counts["swings_out"]
        expected = 1 - (1 - ps.GRAVE_CHANCE) ** swings        # one drain at most inside the cooldown
        share = sum(r.counts["grave"] for r in pulls) / len(pulls)
        self.assertEqual(max(r.counts["grave"] for r in pulls), 1)
        self.assertAlmostEqual(share, expected, delta=0.05)

    def test_it_replaces_the_constant_damage_term_and_shortens_the_kill(self):
        base = setup(char=dict(HP=5000), values=QUIET)
        base = replace(base, values=dict(base.values, CONST_DPS=50.0))
        enc = ps.Encounter(mobs=(target(3000.0),), max_seconds=300)
        start = ps.Start(mana=0, seal=None)
        constant = one(base, enc, start)
        rolled = one(replace(base, grave_chance=1.0), enc, start)
        self.assertGreater(constant.damage_by_source["other"], 0)
        self.assertEqual(rolled.damage_by_source["other"], 0)
        slow = one(replace(base, values=dict(base.values, CONST_DPS=0.0)), enc, start)
        self.assertLess(rolled.seconds, slow.seconds)

    def test_heal_fills_tracked_health_and_reports_the_excess(self):
        s = setup(char=dict(HP=5000), values=QUIET, grave_chance=1.0)
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=10.0), max_seconds=10, heal_per_second=0.0)
        r = one(s, enc, ps.Start(mana=0, seal=None))
        self.assertEqual(r.healing, dict(grave=250.0, grave_over=250.0))


class HammerOfWrath(unittest.TestCase):
    def sheet(self, **kw):
        s = setup(char=dict(SP=70.0, SPEED=2.0, W_SPEED=2.0), values=QUIET, **kw)
        return replace(s, spells={ps.HAMMER: HAMMER})

    def test_only_at_or_below_a_fifth_of_health(self):
        s = self.sheet()
        policy = ps.Priority((ps.HAMMER,))
        healthy = one(s, ps.Encounter(mobs=(target(1e6),), max_seconds=20), ps.Start(mana=2000, seal=None),
                      policy=policy)
        self.assertEqual(healthy.casts, [])
        low = ps.Pull(s, ps.Encounter(mobs=(target(1e6),), max_seconds=20), ps.Start(mana=2000, seal=None), policy)
        low.hp[0] = 0.2 * 1e6
        r = low.run()
        self.assertEqual(r.casts[0], (0.0, ps.HAMMER))
        self.assertGreater(r.counts["hammers"], 1)
        per_hit = r.damage_by_source["hammer"] / r.counts["hammers"]
        self.assertTrue(286 + 30 <= per_hit <= 314 + 30)          # the tooltip's range plus 3/7 of 70
        self.assertAlmostEqual(r.threat_by_source["hammer"], r.damage_by_source["hammer"] * 1.8 * 1.9)

    def test_a_higher_rank_hits_for_its_own_range(self):
        rank2 = replace(HAMMER, cost=360, holy_range=(369.0, 408.0))
        s = replace(self.sheet(), spells={ps.HAMMER: rank2})
        low = ps.Pull(s, ps.Encounter(mobs=(target(1e6),), max_seconds=20), ps.Start(mana=4000, seal=None),
                      ps.Priority((ps.HAMMER,)))
        low.hp[0] = 0.2 * 1e6
        r = low.run()
        per_hit = r.damage_by_source["hammer"] / r.counts["hammers"]
        self.assertTrue(369 + 30 <= per_hit <= 408 + 30)

    def test_the_learned_rank_range_comes_from_its_tooltip(self):
        from pipeline import pull_replay
        rank2 = dict(tooltip="Hurls a hammer that strikes an enemy for 414 to 453 Holy damage.  Only usable on "
                             "enemies that have 20% or less health.")
        self.assertEqual(pull_replay.hammer_range(rank2, 105), (369.0, 408.0))
        rank1 = dict(tooltip="Hurls a hammer that strikes an enemy for 331 to 360 Holy damage.")
        self.assertEqual(pull_replay.hammer_range(rank1, 105), (286.0, 315.0))
        self.assertIsNone(pull_replay.hammer_range(rank2, None))
        self.assertIsNone(pull_replay.hammer_range(dict(tooltip=""), 105))

    def test_cost_and_cooldown_start_at_the_end_of_the_cast(self):
        s = self.sheet()
        pull = ps.Pull(s, ps.Encounter(mobs=(target(1e6),), max_seconds=7.5), ps.Start(mana=2000, seal=None),
                       ps.Priority((ps.HAMMER,)))
        pull.hp[0] = 1e5
        r = pull.run()
        # casts at 0 and 7: the cooldown runs from the success at 1.0. The second cast is unfinished at 7.5.
        self.assertEqual([round(t, 6) for t, _ in r.casts], [0.0, 7.0])
        self.assertEqual((r.counts["hammers"], r.paid), (1, 295))

    def test_no_white_swing_during_the_cast_and_a_full_swing_time_after(self):
        s = self.sheet()
        pull = ps.Pull(s, ps.Encounter(mobs=(target(1e6),), max_seconds=2.9), ps.Start(mana=295, seal=None),
                       ps.Priority((ps.HAMMER,)))
        pull.hp[0] = 1e5
        r = pull.run()
        # the opening swing lands with the pull; the next is 2.0 s after the success at 1.0, past the end
        self.assertEqual(r.counts["swings_out"], 1)
        free = one(replace(s, spells={}), ps.Encounter(mobs=(target(1e6),), max_seconds=2.9),
                   ps.Start(mana=295, seal=None))
        self.assertEqual(free.counts["swings_out"], 2)

    def test_nothing_is_avoided_or_blocked_during_the_cast(self):
        s = replace(self.sheet(), char=dict(self.sheet().char, DODGE=100.0, PARRY=0.0, BLOCK=0.0))
        # the hit at 0.5 sets the cast back 0.5 s, to an end at 1.5; the swing at 2.0 comes after it
        mob = target(1e6, swing=100.0, swing_times=(0.5, 2.0))
        pull = ps.Pull(s, ps.Encounter(mobs=(mob,), max_seconds=3), ps.Start(mana=295, seal=None),
                       ps.Priority((ps.HAMMER,)))
        pull.hp[0] = 1e5
        r = pull.run()
        self.assertEqual((r.counts["cast_swings"], r.counts["dodge"]), (1, 1))
        self.assertGreater(r.taken["melee"], 0)

    def pushed(self, swing_times, swing=100.0):
        s = replace(self.sheet(), char=dict(self.sheet().char, DODGE=0.0, PARRY=0.0, BLOCK=0.0))
        mob = target(1e6, swing=swing, swing_times=swing_times)
        pull = ps.Pull(s, ps.Encounter(mobs=(mob,), max_seconds=8), ps.Start(mana=295, seal=None),
                       ps.Priority((ps.HAMMER,)))
        pull.hp[0] = 1e5
        pull.run()
        return pull

    def test_a_hit_sets_the_cast_back_by_no_more_than_the_time_cast(self):
        self.assertAlmostEqual(self.pushed((0.3,)).counts["pushback"], 0.3)
        self.assertAlmostEqual(self.pushed(()).counts["pushback"], 0.0)

    def test_later_hits_set_it_back_less(self):
        # 1.0 s Hammer: hits at 0.9 (back 0.9, end 1.9), 1.8 (cast 0.9, back 0.8, end 2.7), 2.6 (cast 0.9, back
        # 0.6, end 3.3), 3.2 (cast 0.9, back 0.4, end 3.7), 3.6 (back 0.2, end 3.9), 3.8 (back 0.2, end 4.1)
        p = self.pushed((0.9, 1.8, 2.6, 3.2, 3.6, 3.8))
        self.assertAlmostEqual(p.counts["pushback"], 0.9 + 0.8 + 0.6 + 0.4 + 0.2 + 0.2)
        self.assertEqual(p.counts["hammers"], 1)

    def test_an_absorbed_or_harmless_hit_does_not(self):
        self.assertAlmostEqual(self.pushed((0.5,), swing=0.0).counts["pushback"], 0.0)

    def test_a_target_that_dies_during_the_cast_costs_nothing(self):
        s = self.sheet()
        party = ps.PartyDamage(times=(0.5,), totals=(100.0,), end=0.5, tail_dps=0.0)
        doomed = target(100.0, armor=1e9, party=party)
        other = target(1e6, arrive=0.0)
        pull = ps.Pull(replace(s, char=dict(s.char, W_MIN=0.0, W_MAX=0.0)),
                       ps.Encounter(mobs=(doomed, other), max_seconds=3), ps.Start(mana=295, seal=None),
                       ps.Priority((ps.HAMMER,)))
        pull.hp[0] = 20.0
        r = pull.run()
        self.assertEqual((r.counts["hammer_lost"], r.counts["hammers"], r.paid), (1, 0, 0))
        self.assertGreaterEqual(r.mana_end, 295)

    def test_a_replayed_cast_is_the_start_and_hits_its_recorded_target(self):
        s = self.sheet()
        r = one(s, ps.Encounter(mobs=(target(1e6),), max_seconds=5), ps.Start(mana=295, seal=None),
                casts=((1.0, ps.HAMMER, 0),))
        self.assertEqual(r.counts["hammers"], 1)
        self.assertEqual([(t, n, why) for t, n, why in r.issues], [])
        self.assertEqual(r.paid, 295)


class LeftOutOfGroupOrders(unittest.TestCase):
    """No group order gets Hammer of Wrath or Hammer of Justice (live_encounters.LEFT_OUT)."""

    def test_the_tables_play_the_chosen_order_as_it_is(self):
        from pipeline import rotation_data
        order = [ps.JUDGE, ps.SHIELD]
        choice = dict(priority=order, reserve=False)
        bands = {"1 attacker": dict(choice=choice, event=dict(choice=choice, faults=[]), seconds=12.0, mobs=1)}
        profiles: dict = {}
        character = mock.Mock(spells={ps.HAMMER: HAMMER, ps.JUSTICE: HAMMER})
        with mock.patch.object(rotation_data, "event_opening", return_value=dict(seal=ps.FURY)):
            rotation_data._apply_band_orders(dict(zone="Test"), character, None, dict(mana_value=1.0), bands, profiles)
        self.assertEqual(profiles["1 attacker"]["priority"], order)

    def test_an_order_installed_with_them_is_compared_without_them(self):
        from pipeline import live_encounters as le
        installed = ((ps.JUSTICE, ps.JUDGE, ps.SHIELD, ps.HAMMER), False)
        spells = dict.fromkeys((ps.JUDGE, ps.SHIELD, ps.JUSTICE, ps.HAMMER))
        for started in (le.incumbent({}, installed, spells), le.held_start({}, installed, spells)):
            self.assertEqual(started["priority"], [ps.JUDGE, ps.SHIELD])

    def test_a_replay_of_the_advice_casts_only_what_its_order_lists(self):
        from pipeline import switch_trials
        sheet = setup()
        sheet = replace(sheet, spells={**sheet.spells, ps.HAMMER: HAMMER})
        policy = switch_trials.priority((ps.JUDGE,), False, sheet.spells)
        low = ps.Pull(sheet, ps.Encounter(mobs=(target(1e6),), max_seconds=5), ps.Start(mana=1000, seal=None), policy)
        low.hp[0] = 0.2 * 1e6
        r = low.run()
        self.assertEqual(r.counts["hammers"], 0)


class ExorcismPlace(unittest.TestCase):
    ORDER = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.GROUND, ps.STRIKE)

    def test_early_is_before_the_first_optional_damage_spell(self):
        from pipeline import live_encounters as le
        self.assertEqual(le.with_exorcism(self.ORDER, "early"),
                         (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.EXORCISM, ps.GROUND, ps.STRIKE))
        self.assertEqual(le.with_exorcism(self.ORDER, "last"), self.ORDER + (ps.EXORCISM,))

    def check(self, rows):
        from pipeline import live_encounters as le
        seen = []

        def measure(full, key, *rest):
            seen.append((key[0], {m.creature_type for _, (_, enc, _) in full for m in enc.mobs},
                         ps.EXORCISM in full[0][1][0].spells))
            label = "early" if key[0] == le.with_exorcism(self.ORDER, "early") else (
                "last" if ps.EXORCISM in key[0] else "skip")
            return dict(rows[label], priority=key[0], reserve=key[1], lowest=None, lowest_se=None)
        sheet = setup()
        full = [(1.0, (sheet, ps.Encounter(mobs=mobs(2)), None))]
        with mock.patch.object(le, "measure", measure):
            tested = le.exorcism_check(full, (self.ORDER, False), 2.0, 0, ps.Spell(cost=212, cooldown=15, gcd=1.5,
                                                                                   holy_range=(294, 329)))
        self.assertEqual([s[1] for s in seen], [{"Undead"}] * 3)
        self.assertTrue(all(s[2] for s in seen))
        return tested["place"]

    def test_it_takes_the_place_with_more_net_threat_inside_the_survival_tolerance(self):
        base = dict(taken=100.0, seconds=30.0, spend=1000.0, threat=450.0, dps=150.0)
        rows = dict(skip=dict(base, value=400.0), early=dict(base, taken=101.0, value=470.0),
                    last=dict(base, taken=100.5, value=440.0))
        self.assertEqual(self.check(rows), "early")
        rows["early"]["taken"] = 103.0
        self.assertEqual(self.check(rows), "last")
        rows["last"]["value"] = rows["early"]["value"] = 401.0
        self.assertIsNone(self.check(rows))

    def test_less_damage_taken_alone_must_clear_the_replay_error(self):
        base = dict(seconds=30.0, spend=1000.0, threat=450.0, dps=150.0, value=400.0)
        rows = dict(skip=dict(base, taken=104.0), early=dict(base, taken=100.0), last=dict(base, taken=103.0))
        self.assertIsNone(self.check(rows))
        rows["skip"]["taken"] = 110.0
        self.assertEqual(self.check(rows), "early")

    def test_the_build_never_places_it_with_2_to_4_enemies(self):
        from pipeline import live_encounters as le
        row = dict(choice=dict(priority=[ps.JUDGE, ps.SHIELD], reserve=False, crusader=False), faults=[])
        cumulative = dict(bands={band: dict(row) for band in ("2-4 attackers", "1 attacker")}, mana_value=2.0)
        checked = dict(choice=dict(priority=(ps.JUDGE, ps.SHIELD), reserve=False), faults=[])
        summary = dict(pulls=5, sessions=3, weight=2.0, shapes=[])
        with mock.patch.multiple(le, finite_setup=lambda *a: (summary, {}, setup()), late_checks=mock.DEFAULT,
                                 qualifying_cases=mock.DEFAULT, compare=lambda *a, **k: dict(checked),
                                 exorcism_check=lambda *a: dict(place="early"), exorcism_spell=mock.DEFAULT,
                                 turn_spell=mock.DEFAULT,
                                 holy_wrath_spell=lambda ch: None, devotion_armor=lambda ch: None), \
                mock.patch.object(le.history, "weigh", return_value=[]):
            le.refine(mock.Mock(char=dict(LEVEL=54)), {}, cumulative)
        self.assertEqual({band: row["event"].get("exorcism") for band, row in cumulative["bands"].items()},
                         {"2-4 attackers": None, "1 attacker": dict(place="early")})


class BossOrder(unittest.TestCase):
    def test_variants_try_the_order_without_the_crusader_opener(self):
        from pipeline import live_encounters as le
        order = (ps.CRUSADER, ps.JUDGE, ps.FURY, ps.SHIELD)
        found = [o for o, _ in le.variants(order, False, {})]
        self.assertIn((ps.JUDGE, ps.FURY, ps.SHIELD), found)

    def test_the_build_leaves_the_stun_out_of_every_order(self):
        from pipeline import live_encounters as le
        from pipeline import rotation_data
        choice = dict(priority=(ps.JUDGE, ps.SHIELD), reserve=False)
        cumulative = dict(bands={band: dict(choice=dict(choice, crusader=False), faults=[], seconds=12.0, mobs=1)
                                 for band in ("1 attacker", "5+ attackers", le.BOSS_BAND)}, mana_value=2.0)
        summary = dict(pulls=5, sessions=3, weight=2.0, shapes=[])
        stun = ps.Spell(cost=68, cooldown=60, stun_seconds=5)
        with mock.patch.multiple(le, finite_setup=lambda *a: (summary, {}, setup()), late_checks=mock.DEFAULT,
                                 qualifying_cases=lambda *a: [(1., (setup(), None, None))],
                                 compare=lambda *a, **k: dict(choice=dict(choice), faults=[]),
                                 justice_check=lambda *a: dict(place="first", rows=[]), justice_spell=lambda ch: stun,
                                 exorcism_spell=lambda ch: None, turn_spell=mock.DEFAULT,
                                 holy_wrath_spell=lambda ch: None, devotion_armor=lambda ch: None), \
                mock.patch.object(le.history, "weigh", return_value=[]):
            le.refine(mock.Mock(char=dict(LEVEL=54)), {}, cumulative)
        profiles: dict = {"Boss": {}}
        with mock.patch.object(rotation_data, "event_opening", return_value=dict(seal=ps.FURY)):
            rotation_data._apply_band_orders(dict(zone="Test"), mock.Mock(spells={ps.JUSTICE: stun}), None, cumulative,
                                             cumulative["bands"], profiles)
        self.assertEqual({name: tuple(p["priority"]) for name, p in profiles.items()},
                         dict.fromkeys(("Boss", "1 attacker", "5+ attackers"), (ps.JUDGE, ps.SHIELD)))

    def test_the_boss_band_is_compared_from_its_order_with_the_opener(self):
        from pipeline import live_encounters as le
        sheet = setup()
        row = dict(choice=dict(priority=[ps.CRUSADER, ps.JUDGE, ps.SHIELD], reserve=False, crusader=True), faults=[])
        cumulative = dict(bands={le.BOSS_BAND: row}, mana_value=2.0)
        summary = dict(pulls=5, sessions=3, weight=2.0, shapes=[{}])
        starts = []

        def compare(cases, start, *a, **k):
            starts.append(start)
            return dict(faults=["stop"])

        ch = mock.Mock(char=dict(LEVEL=50))
        with mock.patch.object(le, "finite_setup", return_value=(summary, {}, sheet)), \
                mock.patch.object(le.enemy_lifetimes, "dynamic_case", return_value=None), \
                mock.patch.object(le, "healed", lambda case: case), \
                mock.patch.object(le, "compare", compare), \
                mock.patch.object(le.history, "weigh", return_value=[]), \
                mock.patch.multiple(le, exorcism_spell=mock.DEFAULT, justice_spell=mock.DEFAULT,
                                    turn_spell=mock.DEFAULT,
                                    holy_wrath_spell=mock.DEFAULT, devotion_armor=mock.DEFAULT):
            le.refine(ch, {}, cumulative)
        self.assertEqual(starts[0]["priority"], [ps.CRUSADER, ps.JUDGE, ps.SHIELD])
        self.assertFalse(starts[0]["crusader"])
        self.assertEqual(row["event"]["faults"], ["stop"])

    def test_prepull_pick_pools_bands_by_weight_and_needs_two_standard_errors(self):
        from pipeline import live_encounters as le
        def check(gains, costs, weight):
            return dict(gains=gains, costs=costs, weight=weight, pulls=3)
        clear = check([300., 320., 310., 290.], [0., -0.01, 0.01, 0.], 2.)
        loses = check([-200., -220., -210., -190.], [0., 0., 0., 0.], 1.)
        pick = le.prepull_pick([clear, loses])
        self.assertEqual(pick["pick"], ps.CRUSADER)
        self.assertAlmostEqual(pick["gain"], (2 * 305. - 205.) / 3)
        self.assertEqual(le.prepull_pick([loses])["pick"], ps.FURY)
        noisy = check([900., -800., 700., -600.], [0., 0., 0., 0.], 1.)
        self.assertEqual(le.prepull_pick([noisy])["pick"], ps.FURY)
        riskier = check([300., 320., 310., 290.], [0.10, 0.11, 0.10, 0.12], 1.)
        self.assertEqual(le.prepull_pick([riskier])["pick"], ps.FURY)
        self.assertIsNone(le.prepull_pick([None]))

    def test_the_boss_opener_is_crusader_when_sealing_it_before_the_pull_wins(self):
        from pipeline import rotation_data as rd
        wins = dict(gains=[1300., 1400., 1350., 1450.], costs=[-0.05, -0.04, -0.06, -0.05], weight=1., pulls=13)
        checks = dict(hammer=None, prepull=wins)
        self.assertEqual(rd.event_opening("Single boss", checks, [ps.JUDGE, ps.FURY, ps.SHIELD]),
                         dict(seal=ps.CRUSADER))
        loses = dict(wins, gains=[-1300., -1400., -1350., -1450.])
        self.assertEqual(rd.event_opening("Single boss", dict(checks, prepull=loses), [ps.JUDGE, ps.FURY]),
                         dict(seal=ps.FURY))

    def test_rotation_data_names_the_dungeon_prepull_seal_only_when_it_is_not_fury(self):
        from pipeline import rotation_table as rtab
        self.assertEqual(rtab.prepull_entry(dict(cumulative=dict(prepull=dict(pick=ps.CRUSADER)))),
                         dict(prepull_seal=ps.CRUSADER))
        self.assertEqual(rtab.prepull_entry(dict(cumulative=dict(prepull=dict(pick=ps.FURY)))), {})
        self.assertEqual(rtab.prepull_entry(dict(cumulative=dict(prepull=None))), {})
        self.assertEqual(rtab.prepull_entry({}), {})
        # Pull sizes that disagree are named, so the addon can show both seals labelled by size.
        split = {"1 attacker": ps.CRUSADER, "2-4 attackers": ps.CRUSADER, "5+ attackers": ps.FURY}
        self.assertEqual(rtab.prepull_entry(dict(cumulative=dict(prepull=dict(pick=ps.CRUSADER), prepull_bands=split))),
                         dict(prepull_seal=ps.CRUSADER, prepull_bands=split))
        same = dict.fromkeys(split, ps.CRUSADER)
        self.assertEqual(rtab.prepull_entry(dict(cumulative=dict(prepull=dict(pick=ps.CRUSADER), prepull_bands=same))),
                         dict(prepull_seal=ps.CRUSADER))

    def test_the_boss_opener_is_fury_once_the_event_order_drops_the_crusader(self):
        from pipeline import rotation_data as rd
        checks = dict(hammer=None)
        self.assertEqual(rd.event_opening("Single boss", checks, [ps.JUDGE, ps.FURY, ps.SHIELD]), dict(seal=ps.FURY))
        self.assertIsNone(rd.event_opening("Single boss", checks, [ps.CRUSADER, ps.JUDGE, ps.FURY]))
        self.assertIsNone(rd.event_opening("Single boss", {}, [ps.JUDGE, ps.FURY]))
        self.assertIsNone(rd.event_opening("1 attacker", checks, [ps.JUDGE, ps.FURY]))


if __name__ == "__main__":
    unittest.main()
