"""Tests of model/pull_sim.py and pipeline/pull_sim_report.py: the simulator's rules one at a time, its long-run
rates against the rate model, the replay of a hand-made recorded pull, and the Zul'Farrak validation when the local
exports and logs exist."""
import json
import types
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import local_data

ROOT = Path(__file__).resolve().parents[1]
import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import ability_formulas as af
from model import forever_prot_weights_model as m
from model import pull_init
from model import pull_sim as ps
from pipeline import locations, recorded_sheet
from pipeline import pull_replay as report
from pipeline import fpl_common
from pipeline import priority_comparison
from pipeline import replay_validation
from pipeline import gear_trials
from test_ability_formulas import spellbook

SPELLS = {
    ps.JUDGE: ps.Spell(cost=65, cooldown=8.0, gcd=0.0),
    ps.SWIFT: ps.Spell(cost=0, cooldown=60.0, gcd=0.0),
    ps.FURY: ps.Spell(cost=126),
    ps.CRUSADER: ps.Spell(cost=126),
    ps.STRIKE: ps.Spell(cost=15, cooldown=10.0),
    ps.SHIELD: ps.Spell(cost=135, cooldown=10.0),
    ps.GROUND: ps.Spell(cost=288, cooldown=8.0),
}
ALL = (ps.JUDGE, ps.SWIFT, ps.FURY, ps.SHIELD, ps.GROUND, ps.STRIKE)


def setup(char=None, talents=None, values=None, **kw):
    """A Setup from the model's default character, with every miss chance at 0 unless given."""
    a = dict(m.ASSUMPTIONS, OWN_MISS=0.0, MOB_DODGE=0.0, MOB_PARRY=0.0, GLANCE=0.0, JUDGE_MISS=0.0, CONS_MISS=0.0,
             HSH_MISS=0.0, RET_MISS=0.0, CONST_DPS=0.0, **(values or {}))
    c = dict(m.CHAR, HOLY_CRIT=0.0, **(char or {}))
    return ps.Setup(char=c, talents=dict(m.TALENTS, **(talents or {})), values=a, spells=SPELLS,
                    table=ps.fixed_table(a), **kw)


def mobs(n=1, **kw):
    kw = dict(dict(level=m.FIGHT["MOB_LVL"], armor=m.FIGHT["MOB_ARMOR"], swing=m.FIGHT["MOB_RAW_HIT"], speed=2.0,
                   leave=60.0), **kw)
    return tuple(ps.Mob(**kw) for _ in range(n))


def one(setup_, encounter, start=None, **kw):
    return ps.Pull(setup_, encounter, start or ps.Start(mana=setup_.char["MANA"]), **kw).run()


class Rules(unittest.TestCase):
    def test_lowest_health_compares_each_trial_to_the_others(self):
        stats = replay_validation.lowest_stats([0.25, 0.5, 0.75])
        self.assertAlmostEqual(stats["trial_error"], (0.375 + 0 + 0.375) / 3)
        self.assertNotIn("trial_error", replay_validation.lowest_stats([0.5]))
        rows = [dict(index=i, log="example", health=dict(log_min=x, simulated_min=stats,
                                                        exclusion=None if x is not None else "no opening"))
                for i, x in enumerate((0.125, 0.25, None, 0.875))]
        text = "\n".join(replay_validation._ogre_and_health_lines(rows))
        self.assertIn("25.00 points", text)
        self.assertIn("+8.33 points", text)
        self.assertIn("example pull 0 reached 12.5%", text)
        self.assertIn("example pull 3 reached 87.5%", text)
        self.assertNotIn("example pull 1", text)
        self.assertNotIn("example pull 2", text)

    def test_flight_uses_current_health_and_only_suppresses_generated_swings(self):
        enemy = mobs(name="Scarlet Soldier", hp=1000, leave=None)
        sheet = setup()
        enc = ps.Encounter(mobs=enemy, group_dps=100)
        pull = ps.Pull(sheet, enc, ps.Start(mana=1000))
        pull.runners = {0}
        pull.swing_waiting = False
        pull._arrive(0)
        pull.now = 9
        pull._on_mob_swing(pull.now, (0, pull.swing_no[0]))
        self.assertEqual(pull.counts["swings_in"], 0)
        self.assertTrue(pull.fleeing_at_low_health(0))
        pull.hp[0] += 1
        pull._on_mob_swing(pull.now, (0, pull.swing_no[0]))
        self.assertEqual(pull.counts["swings_in"], 1)
        pull.hp[0] = 50
        pull.mobs = (replace(enemy[0], swing_times=(9,)),)
        pull._on_mob_swing(pull.now, (0, -1))
        self.assertEqual(pull.counts["swings_in"], 2)

    def test_flight_is_paired_and_excludes_bosses_and_unmeasured_kinds(self):
        mob = mobs(name="Redridge Prisoner", hp=1000, leave=None)[0]
        enc = ps.Encounter(mobs=(mob, replace(mob, boss=True), replace(mob, name="Unknown"),
                                 replace(mob, leave=10)))
        sheet = setup()
        start = ps.Start(mana=1000)
        draws = [ps.Pull(sheet, enc, start, seed=i).runners for i in range(40)]
        self.assertIn({0}, draws)
        self.assertIn(set(), draws)
        self.assertEqual(draws, [ps.Pull(sheet, enc, start, seed=i).runners for i in range(40)])
        self.assertTrue(all(s <= {0} for s in draws))

    def test_judgement_uses_focus_unless_replay_names_another_enemy(self):
        enc = ps.Encounter(mobs=mobs(2, swing_times=()), max_seconds=2, no_melee=((0, 2),))
        start = ps.Start(mana=1000, seal=ps.FURY)
        def pair(target):
            return one(setup(), enc, start, casts=[(.1, ps.JUDGE, 0), (.25, ps.SWIFT, target)]).threat_by_mob
        focus, other = pair(None)
        first, second = pair(1)
        self.assertGreater(focus, first)
        self.assertGreater(second, 0)
        self.assertEqual(other, 0)

    def test_weapon_check_withholds_fitted_white_sizes_and_preserves_the_original_sheet(self):
        s = setup(char=dict(CRIT=0, AP=140, W_MIN=200, W_MAX=200, W_SPEED=2, SPEED=2))
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=1)
        bounds = report.weapon_range(dict(s.char, W_MIN=100, W_MAX=100), 210, 14)
        result = report.weapon_check(s, bounds, enc, ps.Start(0, seal=None), (), 3, 0)
        self.assertEqual(result["means"]["White swings"], 110)
        self.assertEqual(s.char["W_MIN"], 200)
        self.assertIn("No matched", " ".join(replay_validation.weapon_lines([{}])))
        rows = {name: dict(log=120, mean=200) for name in result["means"]}
        lines = replay_validation.weapon_lines([dict(weapon_check=result, rows=rows), {}])
        self.assertIn("1 of 2 pulls", " ".join(lines))
        self.assertIn("| White swings | 120.00 | 200.00 | 110.00 | 80.00 | 10.00 |", lines)

    def test_crusader_opens_once_on_the_boss(self):
        # The owner's rule: on a boss pull, Seal of the Crusader goes on the boss once; adds get Seal of Fury.
        def sim(boss_target, seal=ps.FURY, cast=False, judged=False):
            return types.SimpleNamespace(now=1.0, spells=SPELLS, mana=2000, engaged=2, health=None, seal=seal,
                                         seal_end=30.0, seal_lock=False, crusader_cast=cast, shield_charges=0,
                                         shield_end=0.0, ground_ticks=0, crusader_on_target=lambda: judged,
                                         crusader_target=lambda: boss_target, light_on_target=lambda: False,
                                         wisdom_on_target=lambda: False)
        policy = ps.Priority((ps.CRUSADER, ps.JUDGE, ps.FURY))
        self.assertTrue(policy.wants(sim(True), ps.CRUSADER))
        self.assertFalse(policy.wants(sim(True, cast=True), ps.CRUSADER))
        self.assertFalse(policy.wants(sim(False), ps.CRUSADER))
        # With the Crusader seal up: judge the boss before Fury; on an add, change to Fury without judging.
        self.assertTrue(policy.wants(sim(True, seal=ps.CRUSADER, cast=True), ps.JUDGE))
        self.assertFalse(policy.wants(sim(True, seal=ps.CRUSADER, cast=True), ps.FURY))
        self.assertFalse(policy.wants(sim(False, seal=ps.CRUSADER, cast=True), ps.JUDGE))
        self.assertTrue(policy.wants(sim(False, seal=ps.CRUSADER, cast=True), ps.FURY))

    def test_crusader_target_is_the_boss_when_the_pull_has_one(self):
        s = setup()
        boss_pull = ps.Pull(s, ps.Encounter(mobs=mobs(1) + mobs(1, boss=True)), ps.Start(mana=s.char["MANA"]))
        boss_pull.focus = 0
        self.assertFalse(boss_pull.crusader_target())
        boss_pull.focus = 1
        self.assertTrue(boss_pull.crusader_target())
        pack = ps.Pull(s, ps.Encounter(mobs=mobs(2)), ps.Start(mana=s.char["MANA"]))
        pack.focus = 0
        self.assertTrue(pack.crusader_target())

    def test_crusader_uses_base_speed_for_power_and_hasted_speed_for_the_timer(self):
        s = setup(char=dict(CRIT=0, SPEED=2.1, W_SPEED=2.8, W_MIN=110, W_MAX=110), crusader_ap=140)
        enc = ps.Encounter(mobs=mobs(armor=0, swing_times=()), max_seconds=1.6)
        active = one(s, enc, ps.Start(2000, seal=ps.CRUSADER))
        self.assertEqual(active.counts["swings_out"], 2)
        self.assertAlmostEqual(active.damage_by_source["white"], 2 * (110 + 28) / 1.4)
        expired = one(s, enc, ps.Start(2000, seal=ps.CRUSADER, seal_left=1))
        self.assertEqual(expired.counts["swings_out"], 2)
        self.assertAlmostEqual(expired.damage_by_source["white"], (110 + 28) / 1.4 + 110)
        later = one(s, enc, ps.Start(2000, seal=None), casts=[(0.5, ps.CRUSADER, None)])
        self.assertEqual(later.counts["swings_out"], 1)

    def test_crusader_power_is_read_by_spell_id(self):
        spells = [dict(name=ps.CRUSADER, spell_id=20307, tooltip=[dict(l="granting 238 melee attack power")]),
                  dict(name=ps.CRUSADER, spell_id=20306, tooltip=[dict(l="granting 161 melee attack power")])]
        self.assertEqual(dict(report.crusader_ranks(dict(spellbook=dict(spells=spells)))), {20307: 238, 20306: 161})

    def test_physical_immunity_does_not_stop_elemental_swings(self):
        sheet = setup()
        sheet = replace(sheet, spells={**sheet.spells, ps.PROTECTION: ps.Spell(cost=20),
                                       ps.DIVINE_SHIELD: ps.Spell(cost=20)})
        enemy = mobs(swing_times=(2,), swing_outcomes=("hit",))[0]
        enc = ps.Encounter(mobs=(enemy, replace(enemy, swing_school=8)), max_seconds=3)
        partial = one(sheet, enc, casts=[(0, ps.PROTECTION, None)])
        full = one(sheet, enc, casts=[(0, ps.DIVINE_SHIELD, None)])
        self.assertEqual((partial.counts["immune"], full.counts["immune"]), (1, 2))
        self.assertGreater(partial.by_mob[1]["taken"], 0)

    def test_elemental_swings_keep_avoidance_but_ignore_armor_and_block(self):
        sheet = setup(char=dict(BLOCK=100, ARMOR=3000), righteous_fury=False)
        start = ps.Start(mana=1000, seal=None, shield_left=10)
        enemy = mobs(swing_times=tuple(t / 20 for t in range(1, 201)), swing=10, spread=0,
                     defender_armor=(5000,) * 200, behind=(False,) * 200)[0]
        physical = one(sheet, ps.Encounter(mobs=(enemy,), max_seconds=10), start)
        elemental = one(sheet, ps.Encounter(mobs=(replace(enemy, swing_school=64),), max_seconds=10), start)
        for key in ("dodge", "parry", "miss"):
            self.assertGreater(physical.counts[key], 0)
            self.assertEqual(physical.counts[key], elemental.counts[key])
        self.assertGreater(physical.counts["shield_blocks"], 0)
        self.assertEqual((elemental.counts["block"], elemental.counts["refunds"]), (0, 0))
        self.assertAlmostEqual(elemental.taken["melee"], elemental.taken["raw"] + 10 * elemental.counts["crit"])

    def test_item_procs_roll_on_hits_and_struck_swings_without_moving_other_rolls(self):
        from model import item_effects
        effects = (item_effects.parse("Chance on hit: Deal 112 Fire damage. Deals 3 times as much damage to "
                                      "Undead.")
                   + item_effects.parse("Equip: When struck in combat has a 5% chance of restoring 30 mana.")
                   + item_effects.parse("Equip: Chance on block to heal yourself for 40."))
        procs = ps.item_procs(effects, 2.0)
        self.assertEqual([p.triggers for p in procs], [("hit",), ("hurt",), ("block",)])
        self.assertAlmostEqual(procs[0].chance, item_effects.DEFAULTS["hit_ppm"] * 2.0 / 60)   # the default rate
        enc = ps.Encounter(mobs=mobs(creature_type="Undead"), max_seconds=600)
        base = one(setup(), enc, ps.Start(mana=100), seed=3)
        sure = tuple(replace(p, chance=1.0) for p in procs)
        got = one(setup(item_procs=sure), enc, ps.Start(mana=100), seed=3)
        self.assertEqual(base.counts["swings_in"], got.counts["swings_in"])
        self.assertGreater(got.damage_by_source["item"], 0)
        hits = got.counts["swings_out"] - got.counts["out_miss"] - got.counts["out_dodge"] - got.counts["out_parry"]
        self.assertGreater(got.damage_by_source["item"], 336 * hits * 0.5)
        self.assertGreater(got.healing["item"], 0)
        self.assertGreater(got.mana_gained["item"], 0)
        self.assertGreater(got.threat, base.threat)

    def test_a_struck_proc_rolls_only_on_a_swing_that_does_damage(self):
        # Mark of the Chosen, 15 to 19 December 2026: none alone on 568 full blocks and 562 full absorbs.
        from model import item_effects
        effects = item_effects.parse("Equip: When struck in combat has a 5% chance of restoring 30 mana.")
        proc, = ps.item_procs(effects, 2.0)
        for outcome, block_value, wanted in (("hit", 5, 1), ("block", 5, 1), ("block", 9999, 0)):
            sheet = setup(item_procs=(replace(proc, chance=1.0),), recorded_block_value=block_value)
            enc = ps.Encounter(mobs=mobs(leave=2, swing_times=(1,), swing_outcomes=(outcome,)), max_seconds=2)
            got = one(sheet, enc, ps.Start(mana=100))
            self.assertEqual(got.counts["item_procs"], wanted, (outcome, block_value))

    def test_enemies_do_not_crit_below_level_40(self):
        self.assertAlmostEqual(m.enemy_crit(150, 30, 30), m.LOW_LEVEL_ENEMY_CRIT)
        self.assertAlmostEqual(m.enemy_crit(200, 40, 40), 5.0)
        self.assertEqual(m.enemy_crit(270, 25, 48), 0.0)          # far below you: Classic's term reaches 0
        low = dict(LEVEL=30, DEF=150)
        enc = ps.Encounter(mobs=mobs(3, level=30, leave=1500.0), max_seconds=1500.0)
        r = one(setup(char=low), enc)
        self.assertGreater(r.counts["swings_in"], 2000)
        self.assertLessEqual(r.counts["crit"], 5)          # 0.07% of the swings: under 2 expected

    def test_validation_keeps_poison_and_recovery_after_the_last_death(self):
        sheet = setup(ogre=ps.Ogre(3))
        enc = ps.Encounter(mobs=mobs(leave=2, swing_times=(1,), swing_outcomes=("hit",)),
                           other_hits=((3, 45), (8, 38)), max_seconds=8)
        start = ps.Start(0, seal=None)
        normal = one(sheet, enc, start)
        replay = one(sheet, replace(enc, replay_to_end=True), start)
        self.assertEqual((normal.seconds, normal.taken["other"]), (2, 0))
        self.assertEqual((replay.seconds, replay.taken["other"]), (8, 83))
        self.assertEqual(replay.counts["ogre_seconds"], 7)
        self.assertGreater(replay.mana_end, normal.mana_end)
        self.assertEqual(replay.deaths, normal.deaths)
        self.assertEqual(replay.damage_by_source, normal.damage_by_source)

    def test_ogre_contact_cooldown_cap_refresh_and_expiry(self):
        state = ps.OgreState(ps.Ogre(3, stacks=19, age=2))
        state.contact(.999)
        state.contact(1)
        state.contact(4)
        self.assertEqual(state.gains, 1)
        self.assertEqual(state.stack_seconds(35), 19 + 33 * 20)
        state.contact(35)
        self.assertEqual((state.stacks, state.gains), (1, 2))
        self.assertEqual(state.stack_seconds(36), 19 + 33 * 20 + 1)

    def ogre_run(self, health, *, ogre_health=15, swing_times=(1,), other_hits=(), seconds=8, healer=None):
        enc = ps.Encounter(mobs=mobs(swing=0, leave=seconds, swing_times=swing_times,
                                     swing_outcomes=("hit",) * len(swing_times)),
                           max_seconds=seconds, heal_per_second=0, other_hits=other_hits)
        ogre = ps.Ogre(3, health=ogre_health) if ogre_health is not None else None
        return one(setup(char=dict(HP=1000), ogre=ogre), enc, ps.Start(mana=0, seal=None, health=health))

    def test_ogre_stack_at_full_health_costs_no_lowest_share(self):
        r = self.ogre_run(1000)
        self.assertEqual(r.counts["ogre_gains"], 1)
        self.assertAlmostEqual(r.lowest_share, 1.0)

    def test_ogre_stack_keeps_the_health_fraction(self):
        # 500/1000 -> 507.5/1015 after the stack at 1 s; the 100 damage at 2 s leaves 407.5.
        r = self.ogre_run(500, other_hits=((2, 100),))
        self.assertAlmostEqual(r.health_min, 407.5)
        # Replays (health 0 per stack) keep their recorded maximum.
        self.assertAlmostEqual(self.ogre_run(500, ogre_health=0, other_hits=((2, 100),)).health_min, 400)

    def test_expired_ogre_stack_no_longer_protects_against_later_damage(self):
        # The stack from 1 s expires at 31 s, before the 1,005 damage at 33 s with no melee contact between.
        r = self.ogre_run(1000, other_hits=((33, 1005),), seconds=40)
        self.assertEqual(r.died_at, 33)

    def test_ogre_refreshed_at_the_cap_expires_thirty_seconds_after_the_last_contact(self):
        # 21 contacts 3 s apart from 1 s: 20 stacks, the last one refreshes them to expire at 91 s.
        r = self.ogre_run(1000, swing_times=tuple(range(1, 64, 3)), other_hits=((93, 1005),), seconds=100)
        self.assertEqual(r.counts["ogre_gains"], 20)
        self.assertEqual(r.died_at, 93)

    def test_enemy_special_contacts_give_stacks_in_a_priced_trial(self):
        enc = ps.Encounter(mobs=mobs(swing=0, swing_times=(), contacts=(1,)), max_seconds=4, heal_per_second=0,
                           other_hits=((3, 1005),))
        start = ps.Start(mana=0, seal=None, health=1000)
        with_bonus = one(setup(char=dict(HP=1000), ogre=ps.Ogre(3, health=15)), enc, start)
        self.assertEqual(with_bonus.counts["ogre_gains"], 1)
        self.assertIsNone(with_bonus.died_at)
        self.assertEqual(one(setup(char=dict(HP=1000)), enc, start).died_at, 3)

    def test_ogre_stack_from_a_contact_at_zero_seconds_counts(self):
        r = self.ogre_run(1000, swing_times=(0,), other_hits=((2, 1005),))
        self.assertIsNone(r.died_at)

    def test_ogre_stack_expiring_at_the_second_of_a_hit_no_longer_protects(self):
        # The stack from 1 s expires at 31 s; damage at that second meets the base maximum.
        self.assertEqual(self.ogre_run(1000, other_hits=((31, 1005),), seconds=40).died_at, 31)

    def test_dead_enemy_special_contacts_give_no_stack(self):
        alive, dead = mobs(swing=0, swing_times=(), leave=4), mobs(swing=0, swing_times=(), leave=1, contacts=(2,))
        enc = ps.Encounter(mobs=alive + dead, max_seconds=4, heal_per_second=0, other_hits=((3, 1005),))
        r = one(setup(char=dict(HP=1000), ogre=ps.Ogre(3, health=15)), enc, ps.Start(mana=0, seal=None, health=1000))
        self.assertEqual((r.counts["ogre_gains"], r.died_at), (0, 3))

    def test_group_risk_does_not_depend_on_unrelated_events(self):
        # Contacts and an expiry add events at 1.1, 4.1 and 34.1 s to the run with Ogre Dominance only.
        party = ps.PartyDamage((1.2, 31.2), (400.0, 800.0), 31.2, 0.0)
        enc = ps.Encounter(mobs=mobs(swing=0, swing_times=(), contacts=(1.1, 4.1), party=party, leave=None, hp=10 ** 6),
                           max_seconds=40, heal_per_second=0, top_threat_share=1.0)
        start = ps.Start(mana=0, seal=None, health=1000)
        runs = [one(setup(char=dict(HP=1000), ogre=ogre), enc, start) for ogre in (None, ps.Ogre(3, health=15))]
        self.assertEqual(runs[1].counts["ogre_gains"], 2)
        self.assertGreater(runs[0].at_risk, 0)
        self.assertAlmostEqual(runs[0].at_risk, runs[1].at_risk)

    def test_ogre_expiry_comes_before_a_heal_at_the_same_second(self):
        # The stack from 1 s ends at 31 s, before the heal at 31 s takes 500 health to 900; 3 is left after 897.
        enc = ps.Encounter(mobs=mobs(swing=0, leave=34, swing_times=(1,), swing_outcomes=("hit",)), max_seconds=34,
                           heal_per_second=0, other_hits=((32, 897),), party_heals=((31, 400),))
        r = one(setup(char=dict(HP=1000), ogre=ps.Ogre(3, health=15)), enc, ps.Start(mana=0, seal=None, health=500))
        self.assertIsNone(r.died_at)
        self.assertAlmostEqual(r.health_min, 3)

    def test_group_seconds_above_match_a_fine_sampling(self):
        from types import SimpleNamespace
        party = ps.PartyDamage((2.0, 5.5, 7.0), (300.0, 900.0, 1000.0), 8.0, 40.0)
        rival = ps.PartyDamage((1.0, 4.0, 6.5), (100.0, 600.0, 800.0), 9.0, 120.0)
        share, now, to = 0.6, 0.5, 14.0
        # Your own threat grows only with steady item damage (here 0 or 300 a second), which can make the excess fall.
        for threat, mine in ((t, y) for t in (0.0, 600.0, 1200.0, 2500.0) for y in (0.0, 300.0)):
            sim = SimpleNamespace(mobs=[SimpleNamespace(party=party, rival=rival)], group_threat=[150.0],
                                  threat=[threat], rate=[20.0], enc=SimpleNamespace(rival_tps=5.0),
                                  item_rate=[1.0 if mine else 0.0], _item_rates=lambda i, m=mine: (1.0, m))
            exact = ps.Pull._seconds_above(sim, 0, now, to, share)
            step, n = 1e-4, int((to - now) / 1e-4)

            def excess(t, threat=threat, mine=mine):
                return (150.0 + share * (party.delivered(t) - party.delivered(now)) + rival.delivered(t)
                        + (5.0 + 20.0 * share) * (t - now) - 1.1 * (threat + mine * (t - now)))
            sampled = sum(step for k in range(n) if excess(now + (k + 0.5) * step) > 0)
            self.assertAlmostEqual(exact, sampled, delta=1e-3, msg=(threat, mine))

    def test_ogre_stacks_move_the_healers_maximum(self):
        from types import SimpleNamespace
        from model.pull_incoming import EnemyActions
        healer = SimpleNamespace(max_hp=1000)
        sim = SimpleNamespace(ogre=ps.OgreState(ps.Ogre(3, health=15)), max_hp=1000, health=1000, died_at=None,
                              healer=healer, schedule=lambda *a: None)
        for name in ("_ogre_health", "_set_max_health"):
            setattr(sim, name, getattr(EnemyActions, name).__get__(sim))
        EnemyActions._ogre_contact(sim, 1)
        self.assertEqual((sim.max_hp, healer.max_hp), (1015, 1015))
        self.assertAlmostEqual(sim.health, 1015)
        EnemyActions._ogre_health(sim, 31)
        self.assertEqual((sim.max_hp, healer.max_hp), (1000, 1000))

    def test_ogre_counts_a_full_block_and_physical_special_but_not_a_parry(self):
        s = setup(ogre=ps.Ogre(3))
        enc = ps.Encounter(mobs=mobs(swing=0, swing_times=(1, 4, 7), swing_outcomes=("block", "parry", "hit")),
                           special_contacts=(4.5,), max_seconds=8)
        r = one(s, enc)
        self.assertEqual(r.counts["ogre_gains"], 2)
        self.assertEqual(r.counts["ogre_seconds"], 10.5)

    def test_resolve_shares_one_second_cooldown_with_special_blocks(self):
        s = setup(char=dict(HP=1000), resolve=ps.Resolve(44, 44, 1))
        enemy = mobs(swing_times=(1, 1.999, 2, 3.5), swing_outcomes=("block",) * 4, swing=0)
        enc = ps.Encounter(mobs=enemy, max_seconds=4, special_blocks=(.5, 3.0), heal_per_second=0)
        start = ps.Start(mana=0, seal=None, health=900)
        r = one(s, enc, start)
        self.assertEqual(r.healing["resolve_procs"], 3)
        self.assertEqual((r.healing["resolve"], r.healing["resolve_over"]), (132, 32))
        baseline = one(replace(s, resolve=None), enc, start)
        self.assertNotIn("resolve", baseline.healing)
        self.assertEqual(baseline.damage_by_source, r.damage_by_source)
        crit = one(replace(s, char=dict(s.char, HOLY_CRIT=100)), enc, start)
        self.assertEqual(crit.healing["resolve"], 198)
        wounded = replace(s, resolve=replace(s.resolve, mortal_strike=((.5, 1.999),)))
        self.assertEqual(one(wounded, enc, start).healing["resolve"], 110)

    def test_resolve_exact_cooldown_and_overheal(self):
        s = setup(char=dict(HP=1000), resolve=ps.Resolve(14, 22, 1))
        enc = ps.Encounter(mobs=mobs(swing=0, swing_times=(1, 1.999, 2), swing_outcomes=("block",) * 3),
                           max_seconds=3)
        r = one(s, enc, ps.Start(mana=0, seal=None))
        self.assertEqual(r.healing["resolve_procs"], 2)
        self.assertTrue(28 <= r.healing["resolve"] <= 44)
        self.assertEqual(r.healing["resolve"], r.healing["resolve_over"])

    def test_last_recorded_attacks_count_at_the_pull_boundary(self):
        enemies = mobs(arrive=1, swing_times=(2, 3, 3.001), other_hits=((3, 15), (3.001, 150)))
        result = one(setup(), ps.Encounter(mobs=enemies, max_seconds=3), ps.Start(mana=0, seal=None))
        self.assertEqual(result.counts["swings_in"], 2)
        self.assertEqual(result.taken["other"], 15)

    def test_recorded_self_healing_uses_the_simulated_deficit_and_cannot_revive(self):
        s = setup(char=dict(HP=1000))
        enc = ps.Encounter(mobs=mobs(swing=0), max_seconds=4, other_hits=((1, 300), (3, 500)),
                           self_heals=((2, 700),))
        start = ps.Start(mana=0, seal=None)
        result = one(s, enc, start)
        self.assertEqual(result.health_min, 500)
        self.assertEqual((result.healing["self"], result.healing["self_over"]), (700, 400))
        dead = one(s, replace(enc, other_hits=((1, 1100),)), start)
        self.assertEqual(dead.died_at, 1)
        self.assertEqual(dead.healing["self"], 0)

    def test_low_mana_time_is_independent_of_event_spacing(self):
        # Holy Strike costs 15. At 5 s Spirit first gives 4 mana, then 10 per second.
        enc = ps.Encounter(mobs=mobs())
        for mana, mp5, spirit, expected in (
                (11, 10, 10, 2), (2, 10, 10, 5), (0, 10, 10, 5 + 1 / 12),
                (0, 0, 10, 6.1), (0, 0, 0, 9), (15, 0, 0, 0)):
            s = setup(char=dict(MP5=mp5), values=dict(MANA_SPRING=0), spirit_mps=spirit)
            for times in ([9], [1, 3, 4.9, 5, 5.05, 6, 9]):
                with self.subTest(mana=mana, mp5=mp5, spirit=spirit, times=times):
                    sim = ps.Pull(s, enc, ps.Start(mana=mana, since_spend=0))
                    for t in times:
                        sim._advance(t)
                    self.assertAlmostEqual(sim.low_mana, expected)

    def test_block_response_reuses_swings_and_counts_absorption_once(self):
        response = m.block_response([(40, 0), (80, 20)], 60, 50)
        self.assertEqual(response(60, 50), (15, 0.5))
        self.assertEqual(response(60, 60), (10, 0))
        self.assertEqual(response(60, 90), (10, 0))
        self.assertEqual(response(30, 50), (10, 0))

    def test_comparison_converts_defense_and_block_value_once(self):
        base = setup()
        changed = gear_trials.changed(base, {"DEF": 1, "BV": 1.3}, 5)
        enc = ps.Encounter(mobs=mobs())
        before, after = [ps.Pull(s, enc, ps.Start(mana=0)) for s in (base, changed)]
        self.assertAlmostEqual(after.block_value - before.block_value, 6.5)
        for i, expected in enumerate((.002, .002, .002, .002, -.002)):
            self.assertAlmostEqual(after.incoming[0][i] - before.incoming[0][i], expected)

    def test_sampling_blocks_does_not_change_the_simulation(self):
        base = setup(char={"BLOCK": 100})
        enc = ps.Encounter(mobs=mobs())
        start = ps.Start(mana=0)
        samples = []
        run = ps.Pull(base, enc, start, block_samples=samples).run()
        self.assertEqual(run, ps.Pull(base, enc, start).run())
        self.assertGreater(len(samples), 0)
        self.assertEqual(len(samples), run.counts["block"])

    def test_dropping_one_spell_leaves_the_rolls_of_your_other_attacks_as_they_were(self):
        """All your attacks drew from one stream, so an order without Consecration met other white swings as well, and
        chance no longer cancelled between the two orders."""
        sheet = setup(char=dict(CRIT=20.0))
        sheet.char.update(HOLY_CRIT=20.0, MANA=100000)
        sheet.values.update(CONS_MISS=0.1, OWN_MISS=0.1, JUDGE_MISS=0.1)
        enc = ps.Encounter(mobs=mobs(4), max_seconds=60)
        start = ps.Start(mana=100000)
        full, without = (one(sheet, enc, start, policy=ps.Priority(order), seed=3)
                         for order in ((ps.JUDGE, ps.GROUND), (ps.JUDGE,)))
        self.assertGreater(full.damage_by_source["consecration"], 0)
        for source in ("white", "judgement"):
            self.assertGreater(without.damage_by_source[source], 0)
            self.assertEqual(full.damage_by_source[source], without.damage_by_source[source], source)

    def test_a_seed_fixes_the_pull_and_another_seed_changes_it(self):
        enc = ps.Encounter(mobs=mobs(3), max_seconds=60)
        a, b, c = (one(setup(), enc, policy=ps.Priority(ALL), seed=s) for s in (4, 4, 5))
        self.assertEqual((a.threat, a.taken, a.casts), (b.threat, b.taken, b.casts))
        self.assertNotEqual(a.threat, c.threat)

    def test_two_ways_of_playing_meet_the_same_enemy_rolls(self):
        enc = ps.Encounter(mobs=mobs(3, swing_times=tuple(i * 2.0 for i in range(1, 30))), max_seconds=60)
        for seed in range(5):
            idle = one(setup(), enc, seed=seed)
            busy = one(setup(), enc, policy=ps.Priority(ALL), seed=seed)
            for key in ("swings_in", "miss", "dodge", "parry"):
                self.assertEqual(idle.counts[key], busy.counts[key])
            self.assertGreater(busy.counts["block"], idle.counts["block"])

    def test_a_swing_from_behind_is_never_dodged_parried_or_blocked(self):
        times = tuple(i * 2.0 for i in range(1, 30))
        pulls = {share: one(setup(), ps.Encounter(mobs=mobs(3, swing_times=times), max_seconds=60, behind_share=share),
                            policy=ps.Priority(ALL), seed=2) for share in (0.0, 0.3, 1.0)}
        front, some, behind = (pulls[share].counts for share in (0.0, 0.3, 1.0))
        self.assertEqual((front["behind"], behind["behind"]), (0, behind["swings_in"]))
        self.assertEqual((behind["dodge"], behind["parry"], behind["block"]), (0, 0, 0))
        self.assertGreater(behind["miss"], 0)
        self.assertGreater(front["dodge"] + front["parry"], 0)
        # the same seed meets the same swings and the same misses wherever the enemies stand
        self.assertEqual({c["swings_in"] for c in (front, some, behind)}, {front["swings_in"]})
        self.assertEqual({c["miss"] for c in (front, some, behind)}, {front["miss"]})
        self.assertTrue(0 < some["behind"] < some["swings_in"])
        self.assertTrue(behind["block"] < some["block"] < front["block"])
        self.assertTrue(pulls[0.0].taken["melee"] < pulls[0.3].taken["melee"] < pulls[1.0].taken["melee"])

    def test_mana_costs_refunds_and_the_five_second_rule(self):
        s = setup(char=dict(MP5=10.0, SPI=100), values=dict(MANA_SPRING=0.0, REGEN_BASE=5.0, SPI_REGEN=0.1))
        enc = ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=20)
        r = one(s, enc, ps.Start(mana=1000, seal=None), casts=[(2.0, ps.GROUND, None)])
        # 2 s of MP5 and Spirit (15 a second) before the cast, then 5 s of MP5 alone, SPIRIT_LEAD seconds of
        # Spirit when the rule ends, then both for 13 s
        self.assertAlmostEqual(r.mana_end, 1000 - 288 + 20 * 2 + 15 * (2 + 13 + ps.SPIRIT_LEAD), places=6)
        self.assertAlmostEqual(r.mana_min, 1000 + 2 * 17 - 288, places=6)
        full = one(s, enc, ps.Start(mana=s.char["MANA"], seal=None))
        self.assertEqual(full.mana_end, s.char["MANA"])

    def test_priority_reads_its_order_again_for_another_spellbook(self):
        policy = ps.Priority((ps.GROUND, ps.STRIKE))
        enc = ps.Encounter(mobs=mobs(2), max_seconds=3)
        start = ps.Start(mana=1000, seal=None)
        full = setup()
        fewer = replace(full, spells={ps.STRIKE: SPELLS[ps.STRIKE]})
        for sheet, first in ((full, ps.GROUND), (fewer, ps.STRIKE), (full, ps.GROUND)):
            self.assertEqual(one(sheet, enc, start, policy=policy).casts[0][1], first)
        policy.order = (ps.STRIKE,)
        self.assertEqual({name for _, name in one(full, enc, start, policy=policy).casts}, {ps.STRIKE})

    def test_recorded_party_damage_before_an_arrival_is_paid_at_the_arrivals_second(self):
        party = ps.PartyDamage((1.0, 2.0), (30.0, 50.0), 2.0, 0.0)
        sim = ps.Pull(setup(), ps.Encounter(mobs=mobs(1, hp=100, arrive=1.0, leave=None, party=party, swing=0.0)),
                      ps.Start(mana=0, seal=None))
        sim.moving = True           # no swing of yours as it arrives
        sim._advance(1.0)
        sim._arrive(0)
        for _ in range(2):          # a second look at the same second changes nothing
            sim._group(0, 1.0)
            self.assertEqual(sim.hp[0], 70)
        sim._group(0, 2.0)
        self.assertEqual(sim.hp[0], 50)

    def test_priority_skips_blocked_checks_but_keeps_off_gcd_choices(self):
        class CountingPull(ps.Pull):
            def usable(self, name, *, check_mana=True):
                if not check_mana:
                    checked.append(name)
                return super().usable(name, check_mana=check_mana)

        order = ("unknown", "lower", ps.SHIELD, ps.STRIKE, ps.GROUND, ps.JUDGE)
        sheet = replace(setup(), spells=dict(SPELLS, lower=replace(SPELLS[ps.GROUND], family=ps.GROUND)))
        enc = ps.Encounter(mobs=mobs(2))
        for left, expected in ((0, [ps.SHIELD, ps.JUDGE]), (ps.EPS, [ps.SHIELD, ps.JUDGE]),
                               (2 * ps.EPS, [ps.JUDGE]), (1.5, [ps.JUDGE])):
            with self.subTest(left=left):
                checked = []
                start = ps.Start(mana=1000, seal=ps.FURY, gcd_left=left, cooldowns={ps.GROUND: 1.0, ps.JUDGE: ps.EPS})
                sim = CountingPull(sheet, enc, start)
                sim._arrive(0)
                choices = []
                ps.Priority(order)(sim, on_choice=lambda s, used, name: choices.append((set(used), name)))
                self.assertEqual(sim.casts, [(0, name) for name in expected])
                self.assertEqual(choices, [(set(expected[:i]), name) for i, name in enumerate(expected)])
                self.assertEqual(checked, expected)

    def test_priority_rechecks_shared_cooldowns_and_off_gcd_mana(self):
        lower = replace(SPELLS[ps.GROUND], family=ps.GROUND, cost=10)
        sheet = replace(setup(char=dict(MP5=50), spirit_mps=0), spells=dict(SPELLS, lower=lower))
        enc = ps.Encounter(mobs=mobs(swing=0), max_seconds=3, no_melee=((0, 3),))
        policy = ps.Priority(("lower", ps.GROUND, ps.JUDGE), reserve={ps.JUDGE: 5})
        start = ps.Start(mana=65, seal=ps.FURY, gcd_left=1, cooldowns={ps.GROUND: 2})
        result = one(sheet, enc, start, policy=policy)
        self.assertEqual(result.casts, [(0.5, ps.JUDGE), (2, "lower")])

    def test_a_priority_respects_cooldowns_the_global_cooldown_and_mana(self):
        enc = ps.Encounter(mobs=mobs(2), max_seconds=60)
        r = one(setup(), enc, policy=ps.Priority(ALL), seed=1)
        self.assertEqual(r.issues, [])
        on_gcd = [t for t, n in r.casts if SPELLS[n].gcd]
        self.assertTrue(all(b - a >= 1.5 - 1e-9 for a, b in zip(on_gcd, on_gcd[1:])))
        for name in (ps.GROUND, ps.STRIKE, ps.JUDGE):
            times = [t for t, n in r.casts if n == name]
            self.assertGreater(len(times), 2)
            self.assertTrue(all(b - a >= SPELLS[name].cooldown - 1e-9 for a, b in zip(times, times[1:])))
        self.assertGreaterEqual(r.mana_min, 0)
        poor = one(setup(), enc, ps.Start(mana=100), policy=ps.Priority(ALL, reserve={ps.JUDGE: 50}), seed=1)
        self.assertNotIn(ps.GROUND, [n for t, n in poor.casts if t == 0])
        self.assertNotIn(ps.JUDGE, [n for t, n in poor.casts if t == 0])    # 100 - 65 would leave less than 50

    def test_haste_shortens_the_global_cooldown_and_a_slower_swing_does_not_lengthen_it(self):
        enc = ps.Encounter(mobs=mobs(2), max_seconds=60)

        def shortest(**char):
            r = one(setup(char=char), enc, policy=ps.Priority(ALL), seed=1)
            self.assertEqual(r.issues, [])
            on_gcd = [t for t, n in r.casts if SPELLS[n].gcd]
            return min(b - a for a, b in zip(on_gcd, on_gcd[1:]))

        self.assertAlmostEqual(shortest(SPEED=1.9, W_SPEED=1.9), 1.5, places=6)
        self.assertAlmostEqual(shortest(SPEED=1.9 / 1.15, W_SPEED=1.9), 1.5 / 1.15, places=6)   # 1.30 s at 15% haste
        self.assertAlmostEqual(shortest(SPEED=2.5, W_SPEED=1.9), 1.5, places=6)
        # A replayed cast 1.31 s after another one breaks nothing at 15% haste
        fast = one(setup(char=dict(SPEED=1.9 / 1.15, W_SPEED=1.9)), enc,
                   casts=[(1.0, ps.FURY, None), (2.31, ps.SHIELD, None)])
        slow = one(setup(), enc, casts=[(1.0, ps.FURY, None), (2.31, ps.SHIELD, None)])
        self.assertEqual(fast.issues, [])
        self.assertEqual([(n, what) for _, n, what in slow.issues], [(ps.SHIELD, "global cooldown")])

    def test_holy_strike_starts_an_unhasted_global_cooldown(self):
        s = setup(char=dict(SPEED=2.2 / 1.15, W_SPEED=2.2))
        enc = ps.Encounter(mobs=mobs(), max_seconds=4)
        r = one(s, enc, policy=ps.Priority((ps.STRIKE, ps.SHIELD, ps.GROUND)))
        self.assertEqual(r.casts[:2], [(0, ps.STRIKE), (1.5, ps.SHIELD)])
        self.assertAlmostEqual(r.casts[2][0], 1.5 + 1.5 / 1.15)

    def test_a_replayed_cast_goes_through_and_names_what_it_broke(self):
        enc = ps.Encounter(mobs=mobs(1), max_seconds=10)
        r = one(setup(), enc, ps.Start(mana=300), casts=[(1.0, ps.GROUND, None), (1.5, ps.SHIELD, None),
                                                          (3.0, ps.GROUND, None), (4.0, "Cleanse", None)])
        self.assertEqual([n for _, n in r.casts], [ps.GROUND, ps.SHIELD, ps.GROUND, "Cleanse"])
        self.assertEqual([(n, what.split()[-1]) for _, n, what in r.issues],
                         [(ps.SHIELD, "cooldown"), (ps.SHIELD, "short"), (ps.GROUND, "cooldown"),
                          (ps.GROUND, "short"), ("Cleanse", "modeled")])

    def test_an_affordable_replay_waits_for_mana_until_your_next_press_then_skips(self):
        # 2 mana a second from MP5 and 15 from Spirit with no spend in the last five seconds: 117 mana at 1.0 s.
        s = setup(char=dict(MP5=10.0, SPI=100), values=dict(MANA_SPRING=0.0, REGEN_BASE=5.0, SPI_REGEN=0.1))
        enc = ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=20)
        start = ps.Start(mana=100, seal=None)
        room = [(1.0, ps.FURY, None), (9.0, ps.STRIKE, None)]
        forced = one(s, enc, start, casts=room)
        self.assertEqual([(t, n) for t, n, _ in forced.issues], [(1.0, ps.FURY)])     # the default forces it
        waited = one(s, enc, start, casts=ps.afford_casts(room, s, 20))
        (t_fury, _), (t_strike, _) = waited.casts
        # Paid for between 8.5 and 9 mana later (the 0.5 mana slack of a replayed cast), looked at in steps.
        self.assertTrue(1.0 + 8.5 / 17 - 1e-9 <= t_fury <= 1.0 + 9 / 17 + 1e-9)
        self.assertEqual(t_strike, 9.0)
        self.assertEqual([(n, what.split()[0]) for _, n, what in waited.issues], [(ps.FURY, "delayed")])
        self.assertFalse(any("mana short" in what for _, _, what in waited.issues))
        # Your next press on the global cooldown comes before the mana: the seal is skipped.
        tight = one(s, enc, start, casts=ps.afford_casts([(1.0, ps.FURY, None), (2.0, ps.STRIKE, None)], s, 20))
        self.assertEqual([n for _, n in tight.casts], [ps.STRIKE])
        self.assertEqual([(t, n, what.split(":")[0]) for t, n, what in tight.issues], [(1.0, ps.FURY, "skipped")])
        # Off the global cooldown the limit is your next cast of the same spell less its cooldown.
        judged = one(s, enc, ps.Start(mana=0, seal=None),
                     casts=ps.afford_casts([(1.0, ps.JUDGE, None), (9.5, ps.JUDGE, None)], s, 20))
        self.assertEqual([what.split(":")[0] for _, _, what in judged.issues][:1], ["skipped"])

    def test_an_affordable_wait_respects_the_spells_own_cooldown_and_mana_that_arrives(self):
        s = setup(char=dict(MP5=10.0, SPI=100), values=dict(MANA_SPRING=0.0, REGEN_BASE=5.0, SPI_REGEN=0.1))
        enc = ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=20)
        # Holy Strike's 10 s cooldown, not the global cooldown, limits the wait for the first of two Strikes.
        strikes = one(s, enc, ps.Start(mana=0, seal=None),
                      casts=ps.afford_casts([(0.1, ps.STRIKE, None), (10.1, ps.STRIKE, None)], s, 20))
        self.assertFalse(any(what == "cooldown" for _, _, what in strikes.issues))
        self.assertEqual([n for _, n in strikes.casts], [ps.STRIKE])
        # A recorded gain of 150 mana at 1.2 s pays for the seal before regeneration alone would (7.4 s, after the
        # 2.5 s limit that Holy Strike at 4.0 s sets): it goes out within a step of the gain instead of being skipped.
        gain = replace(enc, mana_events=((1.2, 150.0),))
        sealed = one(s, gain, ps.Start(mana=0, seal=None),
                     casts=ps.afford_casts([(1.0, ps.FURY, None), (4.0, ps.STRIKE, None)], s, 20))
        self.assertEqual([n for _, n in sealed.casts], [ps.FURY, ps.STRIKE])
        self.assertLessEqual(sealed.casts[0][0], 1.2 + pull_init.AFFORD_STEP + 1e-9)

    def test_a_seal_the_model_does_not_play_still_lets_its_judgement_go(self):
        """A recorded Seal of Righteousness is not among the modeled spells, but it is a seal in game: the
        Judgement after it goes out (mana_error.py ledger: 139 Judgements of the 7 November Wailing Caverns run,
        level 19, were skipped as having no seal)."""
        s = setup(char=dict(MP5=10.0, SPI=100), values=dict(MANA_SPRING=0.0, REGEN_BASE=5.0, SPI_REGEN=0.1))
        enc = ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=20)
        casts = [(1.0, "Seal of Righteousness", None), (3.0, ps.JUDGE, None)]
        r = one(s, enc, ps.Start(mana=1000, seal=None), casts=ps.afford_casts(casts, s, 20))
        self.assertIn(ps.JUDGE, [n for _, n in r.casts])
        self.assertFalse(any(what.startswith("skipped") for _, _, what in r.issues))
        # The same when the sheet lists the seal's price, as it does for the ranks you know.
        priced = replace(s, spells=dict(s.spells, **{"Seal of Righteousness": s.spells[ps.FURY]}))
        r = one(priced, enc, ps.Start(mana=1000, seal=None), casts=ps.afford_casts(casts, priced, 20))
        self.assertIn(ps.JUDGE, [n for _, n in r.casts])
        # A Seal of Fury after it replaces it, as one seal replaces another in game.
        later = one(s, enc, ps.Start(mana=1000, seal=None),
                    casts=ps.afford_casts(casts[:1] + [(2.0, ps.FURY, None)], s, 20))
        self.assertEqual(later.casts[-1][1], ps.FURY)

    def test_an_affordable_judgement_waits_for_its_seal_and_is_skipped_without_one(self):
        """A Judgement whose seal the mana delayed or skipped is cast only once a seal is up: in game it can't be cast
        without one. Review 2 of PR 458: 70 mana, Seal of Fury at 1 s, Judgement at 2 s."""
        s = setup(char=dict(MP5=10.0, SPI=100), values=dict(MANA_SPRING=0.0, REGEN_BASE=5.0, SPI_REGEN=0.1))
        enc = ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=20)
        start = ps.Start(mana=70, seal=None)
        casts = [(1.0, ps.FURY, None), (2.0, ps.JUDGE, None), (2.5, ps.STRIKE, None)]
        r = one(s, enc, start, casts=ps.afford_casts(casts, s, 20))
        self.assertNotIn(ps.JUDGE, [n for _, n in r.casts])
        # No seal comes before the end of the pull (its latest second: no later Judgement), so it is skipped there.
        self.assertIn((ps.JUDGE, "skipped: no active seal"), [(n, w) for _, n, w in r.issues])
        unjudged = one(s, enc, start, casts=ps.afford_casts([casts[0], casts[2]], s, 20))
        self.assertEqual(r.mana_end, unjudged.mana_end)                  # it paid nothing
        self.assertFalse(any(what == "no active seal" for _, _, what in r.issues))
        # A seal that arrives while the Judgement waits lets it go out after the seal, before its latest second.
        # The seal waits for a recorded gain of 300 mana at 1.4 s; the Judgement at 1.2 s waits for the seal.
        gain = replace(enc, mana_events=((1.4, 300.0),))
        late = one(s, gain, start,
                   casts=ps.afford_casts([(1.0, ps.FURY, None), (1.2, ps.JUDGE, None), (9.0, ps.STRIKE, None)], s, 20))
        (t_fury, n1), (t_judge, n2) = late.casts[:2]
        self.assertEqual((n1, n2), (ps.FURY, ps.JUDGE))
        self.assertLessEqual(t_fury, t_judge)
        self.assertLessEqual(t_judge, t_fury + pull_init.AFFORD_STEP + 1e-9)

    def test_an_affordable_replay_of_casts_with_the_mana_is_the_forced_replay(self):
        enc = ps.Encounter(mobs=mobs(2), max_seconds=30)
        casts = [(0.5, ps.FURY, None), (2.0, ps.SHIELD, None), (3.6, ps.STRIKE, None), (4.0, ps.JUDGE, None),
                 (5.2, ps.GROUND, None), (13.0, ps.SHIELD, None)]
        for seed in (1, 2):
            a = one(setup(), enc, casts=casts, seed=seed)
            b = ps.simulate(setup(), enc, ps.Start(mana=setup().char["MANA"]), casts=casts, runs=1, seed=seed,
                            afford=True)[0]
            self.assertEqual(a.issues, [])
            self.assertEqual((a.threat, a.casts, a.mana_end, a.taken), (b.threat, b.casts, b.mana_end, b.taken))

    def test_holy_shield_blocks_four_times_and_each_block_answers(self):
        # every swing that is not avoided is blocked, and the block value stops it whole
        s = setup(char=dict(BLOCK=200.0), values=dict(SHIELD_BV=5000, SPIKE_DMG=18, HSHIELD_DMG=90, C_HSHIELD=0.0),
                  talents=dict(REDOUBT=0.0, RECK_BLOCK=0.0))
        enc = ps.Encounter(mobs=mobs(1, swing_times=tuple(1.0 + 0.5 * i for i in range(16))), max_seconds=10)
        r = one(s, enc, ps.Start(mana=1000, seal=None), casts=[(0.5, ps.SHIELD, None)], seed=2)
        blocks = r.counts["block"]
        self.assertEqual(blocks + r.counts["miss"] + r.counts["dodge"] + r.counts["parry"], 16)
        self.assertEqual(r.counts["shield_blocks"], 4)
        self.assertAlmostEqual(r.damage_by_source["holy_shield"], 4 * 90)
        self.assertEqual(r.taken["melee"], 0)
        # one spike per block, and Retribution Aura answers no swing that dealt nothing
        self.assertAlmostEqual(r.damage_by_source["shield_spike"] / blocks, 18,
                               delta=18 * ps.HIT_SPREAD["shield_spike"])
        self.assertEqual(r.damage_by_source["ret_aura"], 0)
        # Shield Specialization: 4% of the mana pool, at most once in 3 seconds
        self.assertEqual(r.counts["refunds"], 3)
        self.assertAlmostEqual(r.mana_gained["refund"], 3 * 0.04 * s.char["MANA"])

    def test_retribution_aura_answers_every_swing_that_deals_damage(self):
        s = setup(char=dict(BLOCK=-50.0, DODGE=-50.0, PARRY=-50.0, DEF=m.FIGHT["MOB_LVL"] * 5 - 125),
                  talents=dict(REDOUBT=0.0))
        enc = ps.Encounter(mobs=mobs(1, swing_times=tuple(float(i) for i in range(1, 9))), max_seconds=10)
        r = one(s, enc, ps.Start(mana=0, seal=None))
        self.assertEqual(r.counts["miss"] + r.counts["dodge"] + r.counts["parry"] + r.counts["block"], 0)
        per_hit = s.values["RET_BASE"] + s.values["C_RET"] * s.char["SP"]
        self.assertAlmostEqual(r.damage_by_source["ret_aura"], 8 * per_hit)
        self.assertAlmostEqual(r.threat_by_source["ret_aura"], 8 * per_hit * 1.8 * 1.9)

    def test_recorded_retribution_changes_gate_swings_and_specials(self):
        s = setup(char=dict(BLOCK=-50.0, DODGE=-50.0, PARRY=-50.0, DEF=m.FIGHT["MOB_LVL"] * 5 - 125),
                  talents=dict(REDOUBT=0.0))
        def aura(t, event, source="tank"):
            return dict(t=t, event=event, name="Retribution Aura", source=source, target="tank")
        events = [aura(1, "applied", "ally"), aura(2, "applied"), aura(4, "removed")]
        t = dict(carry_in=dict(auras=[]), aura_events=events, length=6)
        recorded = report.recorded_retribution(s, t, "tank")
        self.assertFalse(recorded.values["RET"])
        specials = ((1.5, 0), (2.5, 0), (4.5, 0))
        enc = ps.Encounter(mobs=mobs(1, swing_times=(1, 2, 3, 4)), max_seconds=6,
                           other_hits=tuple((at, 10) for at, _ in specials), melee_specials=specials)
        r = one(recorded, enc, ps.Start(mana=0, seal=None))
        per_hit = s.values["RET_BASE"] + s.values["C_RET"] * s.char["SP"]
        self.assertAlmostEqual(r.damage_by_source["ret_aura"], 3 * per_hit)
        self.assertTrue(s.values["RET"])
        t["aura_events"] = events[-1:]
        self.assertTrue(report.recorded_retribution(s, t, "tank").values["RET"])
        t["aura_events"] = []
        self.assertIs(report.recorded_retribution(s, t, "tank"), s)
        t["carry_in"]["auras"] = [aura(-1, "applied")]
        self.assertTrue(report.recorded_retribution(recorded, t, "tank").values["RET"])

    def test_lights_fury_absorbs_a_share_of_the_latest_seal_hit(self):
        enc = ps.Encounter(mobs=mobs(4), max_seconds=60)
        for seed in range(5):
            r = one(setup(), enc, seed=seed)
            self.assertGreater(r.taken["absorbed"], 0)
            self.assertLessEqual(r.taken["absorbed"], ps.LF_SHARE * r.damage_by_source["seal"] + 1e-6)
        no_seal = one(setup(), enc, ps.Start(mana=0, seal=None), seed=0)
        self.assertEqual((no_seal.taken["absorbed"], no_seal.damage_by_source["seal"]), (0, 0))

    def test_consecration_ticks_eight_times_with_four_full_targets(self):
        s = setup()
        enc = ps.Encounter(mobs=mobs(6, swing=0.0), max_seconds=12)
        r = one(s, enc, ps.Start(mana=2000, seal=None), casts=[(0.0, ps.GROUND, None)])
        full = s.values["CONS_TICK"] + s.values["C_CONS"] * s.char["SP"]
        self.assertAlmostEqual(r.damage_by_source["consecration"],
                               8 * (4 * full + 2 * s.values["CONS_EXTRA_TARGET_TICK"]))
        self.assertEqual(r.counts["ground_hits"], 48)
        half = one(s, replace(enc, ground_share=0.5), ps.Start(mana=2000, seal=None), casts=[(0.0, ps.GROUND, None)])
        self.assertLess(half.counts["ground_hits"], 40)
        ranked = replace(s, spells=dict(SPELLS, **{"Consecration (Rank 1)": ps.Spell(
            cost=122, cooldown=8.0, family=ps.GROUND, tick=6.0, extra_tick=2.0)}))
        low = one(ranked, enc, ps.Start(mana=2000, seal=None), casts=[(0.0, "Consecration (Rank 1)", None)])
        self.assertAlmostEqual(low.damage_by_source["consecration"],
                               8 * (4 * (6.0 + s.values["C_CONS"] * s.char["SP"]) + 2 * 2.0))
        self.assertAlmostEqual(low.mana_min, 2000 - 122)

    def test_judgement_of_the_crusader_adds_spell_power_on_its_target(self):
        s = setup(crusader_power=100.0)
        enc = ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=10, no_melee=((0.0, 10.0),))
        casts = [(0.0, ps.JUDGE, None), (1.0, ps.FURY, None), (8.0, ps.JUDGE, None)]
        plain = one(s, enc, ps.Start(mana=2000, seal=ps.FURY), casts=casts[1:])
        judged = one(s, enc, ps.Start(mana=2000, seal=ps.CRUSADER), casts=casts)
        self.assertAlmostEqual(judged.damage_by_source["judgement"] - plain.damage_by_source["judgement"],
                               100 * s.values["C_JOF"], delta=2 * ps.HIT_SPREAD["judgement"] * 200)
        self.assertEqual(judged.damage_by_source["white"], 0)      # no melee for the whole pull

    def test_holy_strike_takes_attack_power_at_its_own_swing_time(self):
        s = setup(char=dict(W_MIN=100.0, W_MAX=100.0, AP=560.0, SPEED=1.9, W_SPEED=1.9), crusader_power=100.0)
        a, sp = s.values, s.char["SP"]
        enc = ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=5, no_melee=((0.0, 5.0),))
        plain = one(s, enc, ps.Start(mana=500, seal=None), casts=[(1.0, ps.STRIKE, None)])
        weapon = 100.0 + 560.0 / 14 * (a["HSTRIKE_NORM_SPEED"] - 1.9)
        base = a["HSTRIKE_WPN"] * weapon + a["HSTRIKE_BASE"] + a["C_HSTRIKE"] * sp
        self.assertAlmostEqual(plain.damage_by_source["holy_strike"], base)
        # Judgement of the Crusader adds C_HSTRIKE_TARGET of its value, not the spell power coefficient
        judged = one(s, enc, ps.Start(mana=500, seal=ps.CRUSADER), casts=[(0.0, ps.JUDGE, None),
            (1.0, ps.STRIKE, None)])
        self.assertAlmostEqual(judged.damage_by_source["holy_strike"], base + a["C_HSTRIKE_TARGET"] * 100.0)
        # haste shortens SPEED and leaves the strike alone
        hasted = one(replace(s, char=dict(s.char, SPEED=1.652)), enc, ps.Start(mana=500, seal=None),
                     casts=[(1.0, ps.STRIKE, None)])
        self.assertAlmostEqual(hasted.damage_by_source["holy_strike"], base)

    def test_iron_creed_takes_its_share_off_swings_for_six_seconds_after_a_strike(self):
        every_swing_lands = dict(BLOCK=-50.0, DODGE=-50.0, PARRY=-50.0, DEF=m.FIGHT["MOB_LVL"] * 5 - 125)
        s = setup(char=every_swing_lands, talents=dict(REDOUBT=0.0), values=dict(RET=False))
        enc = ps.Encounter(mobs=mobs(1, spread=0.0, swing_times=(1.0, 2.0, 8.0)), max_seconds=10,
                           no_melee=((0.0, 10.0),))
        casts = [(0.5, ps.STRIKE, None)]
        without = one(s, enc, ps.Start(mana=500, seal=None), casts=casts)
        with_creed = one(replace(s, iron_creed=0.02), enc, ps.Start(mana=500, seal=None), casts=casts)
        self.assertAlmostEqual(with_creed.taken["melee"], without.taken["melee"] * (0.98 + 0.98 + 1) / 3)
        no_fury = one(replace(s, iron_creed=0.02, righteous_fury=False), enc, ps.Start(mana=500, seal=None),
                      casts=casts)
        self.assertAlmostEqual(no_fury.taken["melee"], without.taken["melee"] / (1 - s.talents["IMP_RF"]))
        carried = one(replace(s, iron_creed=0.02), enc, ps.Start(mana=500, seal=None, creed_left=1.5))
        self.assertAlmostEqual(carried.taken["melee"], without.taken["melee"] * (0.98 + 1 + 1) / 3)

    def test_righteous_fury_changes_mitigation_and_threat_at_the_event(self):
        s = setup(char=dict(BLOCK=-50, DODGE=-50, PARRY=-50, DEF=m.FIGHT["MOB_LVL"] * 5 - 125),
                  talents=dict(REDOUBT=0, IMP_RF=.12), values=dict(RET=False),
                  fury_changes=((2, False), (3, True)))
        enc = ps.Encounter(mobs=mobs(spread=0, swing_times=(1, 2, 3)), max_seconds=4.5,
                           no_melee=((0, 5),))
        def run(sheet):
            return one(sheet, enc, ps.Start(mana=500, seal=None), casts=[(0, ps.GROUND, None)])
        changed = run(s)
        off = run(replace(s, righteous_fury=False, fury_changes=()))
        self.assertGreater(off.taken["melee"], 0)
        self.assertAlmostEqual(changed.taken["melee"], off.taken["melee"] * (2 * .88 + 1) / 3)
        on = run(replace(s, fury_changes=()))
        key = "consecration"
        self.assertGreater(on.threat_by_source[key], off.threat_by_source[key])
        self.assertAlmostEqual(changed.threat_by_source[key],
                               (3 * on.threat_by_source[key] + off.threat_by_source[key]) / 4)

    def test_white_swings_crit_more_against_lower_levels_with_formulas(self):
        table = ps.formula_table(48, 4.5, 20.0)
        self.assertAlmostEqual(table(20)["level_crit"], 0.04 * 5 * 28 / 100)
        self.assertEqual(table(48)["level_crit"], 0.0)
        self.assertAlmostEqual(table(50)["level_crit"], -0.04 * 5 * 2 / 100)
        self.assertEqual(ps.fixed_table(setup().values)(20)["level_crit"], 0.0)
        s = setup(char=dict(CRIT=20.0, LEVEL=48))
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, level=20, leave=600.0), max_seconds=600)
        flat = one(s, enc, ps.Start(mana=0, seal=None)).counts
        level = one(replace(s, table=ps.formula_table(48, 100.0, 20.0)), enc, ps.Start(mana=0, seal=None)).counts
        self.assertAlmostEqual(flat["out_crit"] / flat["swings_out"], 0.20, delta=0.06)
        self.assertGreater(level["out_crit"], flat["out_crit"])

    def test_holy_strike_and_seal_crit_more_against_lower_levels(self):
        # The log measurement: Holy Strike and Seal of Fury hits gain the same level term as white swings.
        s = setup(char=dict(CRIT=0.0, LEVEL=48))
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, level=48, leave=600.0), max_seconds=600)
        same = ps.formula_table(48, 100.0, 0.0, 100.0)
        low = lambda level: dict(same(level), level_crit=1.0)
        start = ps.Start(mana=100000, seal=ps.FURY, seal_left=600.0)
        casts = [(1.0 + 10 * k, ps.STRIKE, None) for k in range(50)]
        flat = one(replace(s, table=same), enc, start, casts=casts)
        crits = one(replace(s, table=low), enc, start, casts=casts)
        for source, count in (("seal", "seal_hits"), ("holy_strike", "strikes")):
            self.assertGreater(flat.counts[count], 0)
            per_flat = flat.damage_by_source[source] / flat.counts[count]
            per_crit = crits.damage_by_source[source] / crits.counts[count]
            self.assertAlmostEqual(per_crit / per_flat, 2.0, delta=0.05)

    def test_killing_swing_brings_no_seal_hit(self):
        s = setup()
        start = ps.Start(mana=100000, seal=ps.FURY, seal_left=600.0)

        def seals(killed):
            enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=10.0, killed_by_swing=killed), max_seconds=20)
            return one(s, enc, start).counts["seal_hits"]
        self.assertEqual(seals(False) - seals(True), 1)

    def test_reckoning_attacks_land_with_the_next_swing(self):
        s = setup(char=dict(BLOCK=200.0), talents=dict(RECK_BLOCK=1.0, REDOUBT=0.0))
        enc = ps.Encounter(mobs=mobs(1, swing_times=(0.5, 0.6, 2.5)), max_seconds=4.0)
        r = one(s, enc, ps.Start(mana=0, seal=None), seed=3)
        # the block at 0.6 s is inside the 1.5 s lockout of the one at 0.5 s (when neither was avoided)
        self.assertLessEqual(r.counts["reckoning"], 2)
        self.assertEqual(r.counts["extra_attacks"], r.counts["swings_out"] - 3)     # swings at 0, 1.9 and 3.8 s

    def test_time_without_melee_and_extra_hits(self):
        s = setup()
        still = one(s, ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=19.5), ps.Start(mana=0))
        self.assertEqual(still.counts["swings_out"], 11)            # 0, 1.9, ... 19.0
        gap = one(s, ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=19.5, no_melee=((2.0, 10.0), (15.0, 19.5))),
                  ps.Start(mana=0))
        self.assertEqual(gap.counts["swings_out"], 2 + 3)           # 0, 1.9 | 10, 11.9, 13.8
        extra = one(s, ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=19.5, extra_hits=(5.0, 6.0)), ps.Start(mana=0))
        self.assertEqual(extra.counts["seal_hits"] - still.counts["seal_hits"], 2)
        paid = one(s, ps.Encounter(mobs=mobs(1, swing=0.0), max_seconds=19.5, extra_hits=((5.0, 90.0), 6.0)),
                   ps.Start(mana=0))
        self.assertEqual(paid.counts["seal_hits"] - still.counts["seal_hits"], 2)
        self.assertEqual(paid.damage_by_source.get("party"), 90.0)     # a recorded Windfury Totem hit

    def test_thorns_answers_every_swing_that_reaches_you(self):
        s = setup()
        base = ps.Encounter(mobs=mobs(1, swing=1.0), max_seconds=30.0)
        bare = one(s, base, ps.Start(mana=0, seal=None), seed=2)
        worn = one(s, replace(base, thorns=10.0), ps.Start(mana=0, seal=None), seed=2)
        self.assertEqual(bare.damage_by_source["party"], 0.0)
        self.assertGreater(worn.damage_by_source["party"], 0)
        self.assertEqual(worn.damage_by_source["party"] % 10.0, 0)
        self.assertLessEqual(worn.damage_by_source["party"] / 10.0, worn.counts["swings_in"])

    def test_moving_costs_fewer_swings_than_its_share_of_the_pull(self):
        s = setup()
        speed = s.char["SPEED"]
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=600.0), max_seconds=600, move_share=0.3, move_seconds=2.0)
        made = [one(s, enc, ps.Start(mana=0), seed=k).counts["swings_out"] for k in range(30)]
        lost = ps.swings_lost(0.3, speed, 2.0)
        self.assertLess(lost, 0.3)                      # the swing timer runs on while you move
        self.assertAlmostEqual(sum(made) / len(made) / (600 / speed), 1 - lost, delta=0.02)
        self.assertAlmostEqual(ps.move_share_for(lost, speed, 2.0), 0.3)
        self.assertEqual((ps.swings_lost(0.0, speed), ps.move_share_for(0.0, speed)), (0.0, 0.0))
    def test_enemies_arrive_die_and_end_the_pull(self):
        s = setup()
        late = (ps.Mob(level=41, armor=0.0, hp=1000.0), ps.Mob(level=41, armor=0.0, hp=1000.0, arrive=5.0))
        enc = ps.Encounter(mobs=late, max_seconds=200, group_dps=100.0, top_threat_share=0.5)
        r = one(s, enc, ps.Start(mana=0, seal=None), seed=1)
        self.assertEqual([i for _, i, _ in r.deaths], [0, 1])
        self.assertLess(r.deaths[0][0], 10.0)                       # 100 a second from the group and your swings
        self.assertEqual(r.seconds, r.deaths[1][0])
        self.assertLess(r.seconds, 20.0)
        # the group's top threat is half its damage: under 110% of yours only while your own threat keeps up
        idle = one(s, replace(enc, no_melee=((0.0, 200.0),)), ps.Start(mana=0, seal=None))
        self.assertGreater(idle.at_risk, r.at_risk)
        self.assertEqual(one(s, replace(enc, top_threat_share=0.0), ps.Start(mana=0, seal=None)).at_risk, 0)

    def test_health_is_tracked_when_healing_is_given(self):
        s = setup(char=dict(HP=500))
        enc = ps.Encounter(mobs=mobs(5), max_seconds=60, heal_per_second=0.0)
        r = one(s, enc, ps.Start(mana=0, seal=None))
        self.assertIsNotNone(r.died_at)
        self.assertIsNone(one(s, replace(enc, heal_per_second=None), ps.Start(mana=0, seal=None)).died_at)
        self.assertGreater(r.burst, 0)

    def test_summary_has_every_quantity(self):
        results = ps.simulate(setup(), ps.Encounter(mobs=mobs(2), max_seconds=30), ps.Start(mana=1500),
                              policy=ps.Priority(ALL), runs=8)
        out = ps.summarize(results)
        self.assertEqual(out["runs"], 8)
        for key in ("threat", "tps", "damage_taken", "dtps", "mana_end", "low_mana", "burst"):
            self.assertLessEqual(out[key]["p5"], out[key]["p95"])
        self.assertAlmostEqual(sum(v["mean"] for v in out["threat_by_source"].values()), out["threat"]["mean"])
        self.assertEqual(set(out["taken"]), {"melee", "other", "absorbed", "bulwark", "blocked", "raw"})


class AgainstTheRateModel(unittest.TestCase):
    """Long pulls with Holy Shield recast every 10 seconds have the rate model's block, crit and Reckoning rates."""

    def test_block_share_and_reckoning_rate(self):
        c, f, t = m.CHAR, m.FIGHT, m.TALENTS
        skill = f["MOB_LVL"] * 5
        shift = 0.2 * (c["LEVEL"] - f["MOB_LVL"])
        table = (max(0.0, 5 + 0.04 * (c["DEF"] - skill)) / 100, (c["DODGE"] + shift) / 100, (c["PARRY"] + shift) / 100,
                 max(0.0, 5 - 0.04 * (c["DEF"] - skill)) / 100, (c["BLOCK"] + shift) / 100)
        rate = m.simulate(*table, f["N_MOBS"], f["MOB_SPEED"], t)
        seconds, runs = 600.0, 60
        enc = ps.Encounter(mobs=mobs(f["N_MOBS"], speed=f["MOB_SPEED"], leave=seconds), max_seconds=seconds)
        casts = [(10.0 * k, ps.SHIELD, None) for k in range(int(seconds / 10))]
        # Your swings go on (they use up Reckoning's stored attacks); without a seal they change nothing else.
        results = ps.simulate(setup(), enc, ps.Start(mana=1e9, seal=None), casts=casts, runs=runs)
        swings = sum(r.counts["swings_in"] for r in results)
        self.assertAlmostEqual(sum(r.counts["block"] for r in results) / swings, rate["blk"], delta=0.012)
        self.assertAlmostEqual(sum(r.counts["crit"] for r in results) / swings, rate["crit"], delta=0.006)
        self.assertAlmostEqual(sum(r.counts["shield_blocks"] for r in results) / swings, rate["hs"], delta=0.012)
        self.assertAlmostEqual(sum(r.counts["reckoning"] for r in results) / (runs * seconds), rate["reck"],
                               delta=0.06 * rate["reck"])
        self.assertAlmostEqual(swings / (runs * seconds), rate["rate"], delta=0.02 * rate["rate"])

    def test_the_same_rates_with_a_share_of_the_swings_from_behind(self):
        c, f, t = m.CHAR, m.FIGHT, m.TALENTS
        skill = f["MOB_LVL"] * 5
        shift = 0.2 * (c["LEVEL"] - f["MOB_LVL"])
        table = (max(0.0, 5 + 0.04 * (c["DEF"] - skill)) / 100, (c["DODGE"] + shift) / 100, (c["PARRY"] + shift) / 100,
                 max(0.0, 5 - 0.04 * (c["DEF"] - skill)) / 100, (c["BLOCK"] + shift) / 100)
        front, rate = (m.simulate(*table, f["N_MOBS"], f["MOB_SPEED"], t, behind) for behind in (0.0, 0.3))
        self.assertLess(rate["blk"], 0.8 * front["blk"])        # 30% fewer swings to block, and charges last longer
        self.assertAlmostEqual(rate["hit"] + rate["crit"] + rate["blk"], 1 - table[0] - 0.7 * (table[1] + table[2]),
                               delta=0.002)
        seconds, runs = 600.0, 60
        enc = ps.Encounter(mobs=mobs(f["N_MOBS"], speed=f["MOB_SPEED"], leave=seconds), max_seconds=seconds,
                           behind_share=0.3)
        casts = [(10.0 * k, ps.SHIELD, None) for k in range(int(seconds / 10))]
        results = ps.simulate(setup(), enc, ps.Start(mana=1e9, seal=None), casts=casts, runs=runs)
        swings = sum(r.counts["swings_in"] for r in results)
        self.assertAlmostEqual(sum(r.counts["behind"] for r in results) / swings, 0.3, delta=0.01)
        self.assertAlmostEqual(sum(r.counts["block"] for r in results) / swings, rate["blk"], delta=0.012)
        self.assertAlmostEqual(sum(r.counts["crit"] for r in results) / swings, rate["crit"], delta=0.006)
        self.assertAlmostEqual(sum(r.counts["dodge"] + r.counts["parry"] for r in results) / swings,
                               0.7 * (table[1] + table[2]), delta=0.006)
        self.assertAlmostEqual(sum(r.counts["shield_blocks"] for r in results) / swings, rate["hs"], delta=0.012)


def trace():
    """A 20 second pull against two enemies as rotation_observations.extract_timelines returns it."""
    a, b = "Creature-A", "Creature-B"

    def swing(t, who, base=250, **kw):
        return dict(dict(target=who, event="SWING_DAMAGE", amount=100, base=base, blocked=0, absorbed=0, crit=False,
                         t=t), **kw)

    def dealt(t, name, who, amount, event="SPELL_DAMAGE"):
        return dict(t=t, name=name, target=who, amount=amount, event=event)

    incoming = [swing(1.0, a), swing(3.0, a, blocked=60), swing(5.0, a, base=260), swing(7.0, a, base=240),
                dict(target=a, event="SWING_MISSED", miss_type="DODGE", amount=0, base=0, blocked=0, t=9.0),
                dict(target=a, event="SWING_MISSED", miss_type="ABSORB", amount=30, base=0, blocked=0, t=11.0),
                swing(6.0, b), swing(8.0, b, crit=True)]
    melee = [dict(target=a, event="SWING_DAMAGE", amount=70, t=t) for t in (2.0, 3.9, 5.8, 5.8, 12.0)]
    damage = ([dealt(e["t"], "Melee", a, 70, "SWING_DAMAGE") for e in melee]
              + [dealt(4.0 + k, "Consecration", a, 20) for k in range(8)]
              + [dealt(6.0 + k, "Consecration", b, 20) for k in range(3)]
              + [dealt(3.0, "Mithril Shield Spike", a, 18), dealt(11.0, "Mithril Shield Spike", a, 17),
                 dealt(1.0, "Retribution Aura", a, 21, "DAMAGE_SHIELD"), dealt(4.5, "Windfury Totem", a, 80),
                 dealt(2.0, "Seal of Fury", a, 27), dealt(0.5, "Judgement of Fury", a, 120)])
    return dict(
        length=20.0, casts=[dict(t=0.5, name="Judgement", spell_id=20271, target=a, native_cost=72),
                            dict(t=3.0, name="Consecration", spell_id=20922, target=None, native_cost=320),
                            dict(t=9.5, name="Cleanse", spell_id=4987, target=None, native_cost=100)],
        absorbs=[dict(t=5, name="Light's Fury", melee=True, amount=30)],
        before=[], incoming=incoming, incoming_damage=incoming + [dict(target=b, event="SPELL_DAMAGE", amount=50, t=7)],
        melee=melee, damage=damage,
        aura_events=[dict(name="Holy Shield", event="applied", t=1.0, target="me"),
                     dict(name="Holy Shield", event="removed_dose", t=3.0, target="me"),
                     dict(name="Holy Shield", event="removed", t=11.0, target="me"),
                     dict(name="Redoubt", event="applied", t=3.0, target="me")],
        mana_changes=[dict(name="Shield Specialization", amount=84, t=3.0), dict(name="Mana Spring", amount=6, t=4.0)],
        mana_readings=[dict(mana=900, t=0.0, player_cast=False, native_cost=None),
                       dict(mana=500, t=19.0, player_cast=True, native_cost=72)],
        carry_in=dict(cooldowns={"Holy Shield": 4.0, "Cleanse": 1.0}, last_casts={}, gcd=0.5, last_spend=-2.0,
                      auras=[dict(name="Seal of Fury", remaining=12.0), dict(name="Holy Shield",
                          remaining=6.0, charges=2)],
                      last_mana_gains={"Shield Specialization": -1.0}),
        targets={a: dict(name="Trooper", npc_id=1, level=45, armor=2000, first=0.5, last=14.0, death=14.0),
                 b: dict(name="Caster", npc_id=2, level=None, armor=None, first=6.0, last=20.0, death=None)})


CONDITIONS = dict(spell_power=100, max_mana=2000, camp_mp5=29.0, start_mana=900,
                  righteous_fury=dict(start=True, changes=[]), snapshot_spirit_mana_per_second=20.0)


class RecordedPull(unittest.TestCase):
    def test_a_carried_seal_the_model_gives_no_effect_is_the_opening_seal(self):
        """A pull that opens under Seal of Righteousness judges it: the recorded Judgement goes out (the 7 November
        Wailing Caverns run judged twice in a pull with no seal cast)."""
        tr = trace()
        tr["carry_in"]["auras"] = [dict(name="Seal of Righteousness", remaining=20.0)]
        _, _, start, _, _ = report.recorded_pull(tr, CONDITIONS, setup(), {20922: ps.GROUND})
        self.assertEqual((start.seal, start.seal_left), ("Seal of Righteousness", 20.0))

    def test_rallying_cry_requires_both_sheet_and_opening_buff_evidence(self):
        sheet = setup()
        snap = dict(time=10, auras=[dict(spell_id=22888)],
                    stats=dict(GetCritChance=21, GetSpellCritChance={2: 23}))
        active = dict(buffs=[22888])
        buffed = recorded_sheet.recorded_crit(sheet, snap, 15, [active])
        self.assertEqual((buffed.char["CRIT"], buffed.char["HOLY_CRIT"]), (21, 23))
        self.assertIsNot(buffed.table, sheet.table)
        for pulls in ([], [{}], [active, dict(buffs=[])], [dict(active, buffs_source="unknown")]):
            self.assertIs(recorded_sheet.recorded_crit(sheet, snap, 15, pulls), sheet)
        self.assertIs(recorded_sheet.recorded_crit(sheet, snap, 9, [active]), sheet)
        self.assertIs(recorded_sheet.recorded_crit(sheet, dict(snap, auras=[]), 15, [active]), sheet)
        snap["stats"]["GetSpellCritChance"] = {3: 22}
        self.assertIs(recorded_sheet.recorded_crit(sheet, snap, 15, [active]), sheet)

    def test_a_sheet_crit_buff_that_every_pull_started_without_is_taken_off(self):
        base = setup(char=dict(CRIT=20.5))
        sheet = replace(base, char=dict(base.char, HOLY_CRIT=22.0))
        snap = dict(time=10, auras=[dict(spell_id=22888)], stats=dict(GetCritChance=20.5, GetSpellCritChance={2: 22}))
        rally = [dict(spell_id=22888, effects=dict(crit_pct=10, sp=80, ap=140)),
                 dict(spell_id=11390, effects=dict(sp=20))]
        gone = recorded_sheet.recorded_crit(sheet, snap, 15, [dict(buffs=[11390])], rally)
        self.assertEqual((gone.char["CRIT"], gone.char["HOLY_CRIT"]), (10.5, 12.0))
        self.assertIsNot(gone.table, sheet.table)
        # one pull of the group still had it, or the start buffs are unknown: the sheet stays
        self.assertIs(recorded_sheet.recorded_crit(sheet, snap, 15, [dict(buffs=[11390]), dict(buffs=[22888])], rally),
                      sheet)
        self.assertIs(recorded_sheet.recorded_crit(sheet, snap, 15, [dict(buffs_source="unknown", buffs=[])], rally),
                      sheet)
        self.assertIs(recorded_sheet.recorded_crit(sheet, snap, 15, [dict(buffs=[11390])]), sheet)

    def test_iron_creed_uses_applied_points_even_after_tooltip_trimming(self):
        nodes = [dict(name="Redoubt", rank=5), dict(name="Iron Creed", rank=1)]
        tree = dict(points=6, nodes=nodes)
        snap = dict(time=100, slim=True, talents=tree)
        self.assertEqual(recorded_sheet.recorded_creed(snap, 101), 1)
        self.assertIsNone(recorded_sheet.recorded_creed(snap, 99))
        self.assertIsNone(recorded_sheet.recorded_creed(snap, 101 + recorded_sheet.SAME_SESSION))
        for change in (dict(staged=True), dict(unnamed=1), dict(points=7), dict(nodes=nodes[:1]),
                       dict(nodes=[*nodes, nodes[1]], points=7)):
            self.assertIsNone(recorded_sheet.recorded_creed(dict(snap, talents=dict(tree, **change)), 101))
        tree.update(points=5, nodes=nodes[:1])
        self.assertEqual(recorded_sheet.recorded_creed(snap, 101), 0)

    def test_ogre_requires_five_pieces_and_known_opening_charges(self):
        config = dict(set_id=2135)
        snap = dict(equipped=[dict(set_id=2135)] * 4)
        aura = dict(name="Ogre Dominance", t=-1, charges=3)
        t = dict(carry_in=dict(auras=[aura]), length=10, aura_events=[
            dict(aura, event="applied_dose", charges=4, t=2), dict(aura, event="refresh", charges=4, t=2),
            dict(aura, event="removed", t=6)])
        self.assertIsNone(report.recorded_ogre(snap, t, config))
        snap["equipped"].append(dict(set_id=2135))
        effect = report.recorded_ogre(snap, t, config)
        self.assertEqual(effect, ps.Ogre(3, 3, 1))
        self.assertEqual(report.observed_ogre(t, effect), dict(gains=1, seconds=22))
        aura["charges"] = None
        self.assertIsNone(report.recorded_ogre(snap, t, config))

    def test_resolve_requires_the_recorded_set_and_a_known_zone(self):
        """Every zone with a recorded size (1,045 pulls to 25 December 2026) gets the size that its biomes name."""
        config = fpl_common.load_constants()["kroldok_resolve"]
        snap = dict(equipped=[dict(set_id=2135)] * 3)
        self.assertIsNone(report.recorded_resolve(snap, "Wailing Caverns", config))
        snap["equipped"].append(dict(set_id=2135))
        self.assertIsNone(report.recorded_resolve(snap, "Nowhere", config))
        for zone in ("Krol'dok Stronghold", "Zul'Farrak", "Alcaz Prison", "Blackfathom Deeps",
                     "The Temple of Atal'Hakkar"):
            self.assertEqual(report.recorded_resolve(snap, zone, config), ps.Resolve(44, 44, 1), zone)
        for zone in ("Maraudon", "Wailing Caverns", "Ragefire Chasm", "The Hinterlands", "Stranglethorn Vale",
                     "Blasted Lands"):
            self.assertEqual(report.recorded_resolve(snap, zone, config), ps.Resolve(14, 22, 1), zone)

    def test_conditioned_replay_matches_enemy_and_preserves_the_original_encounter(self):
        t = trace()
        fixed = report.with_recorded_swings(t, self.enc)
        self.assertEqual(fixed.mobs[0].swing_outcomes, ("hit", "block", "hit", "hit", "dodge", "block"))
        self.assertEqual(fixed.mobs[1].swing_outcomes, ("hit", "crit"))
        self.assertFalse(self.enc.mobs[0].swing_outcomes)
        for seed in range(5):
            r = one(self.setup, fixed, self.start, casts=self.casts, seed=seed)
            self.assertEqual((r.counts["dodge"], r.counts["block"], r.counts["crit"]), (1, 2, 1))
        t["incoming"][0]["t"] += .01
        with self.assertRaisesRegex(ValueError, "swing times"):
            report.with_recorded_swings(t, self.enc)

    def test_conditioned_replay_leaves_ambiguous_results_unfixed(self):
        t = trace()
        t["damage"] = []
        t["incoming"][1]["crit"] = True
        t["incoming"].append(dict(t=12, target=self.enc.mobs[0].guid, miss_type="IMMUNE", event="SWING_MISSED"))
        check = report.swing_check(t, self.setup, self.enc, self.start, self.casts, 2, 0)
        self.assertEqual((check["fixed"], check["unknown"]), (6, 2))
        self.assertEqual(check["contacts"], 1)

    def test_full_absorb_keeps_the_recorded_critical_flag(self):
        t = trace()
        t["damage"] = []
        t["incoming"][5]["crit"] = True
        self.assertEqual(report.observed(t, self.setup)["crits"], 2)
        self.assertEqual(report.with_recorded_swings(t, self.enc).mobs[0].swing_outcomes[-1], "crit")
        t["incoming"][5]["crit"] = False
        self.assertEqual(report.observed(t, self.setup)["crits"], 1)
        self.assertEqual(report.with_recorded_swings(t, self.enc).mobs[0].swing_outcomes[-1], "contact_noncrit")

    def test_negative_critical_flag_still_permits_crushing_hits(self):
        sheet = setup(char=dict(LEVEL=50, DEF=250, DODGE=10, PARRY=10, BLOCK=20))
        for outcome in ("contact_noncrit", "unblocked_noncrit"):
            enemy = mobs(level=53, swing_times=(1,), swing_outcomes=(outcome,))
            results = ps.simulate(sheet, ps.Encounter(mobs=enemy, max_seconds=1.1), ps.Start(0), runs=300)
            self.assertFalse(any(r.counts["crit"] or r.counts["miss"] for r in results))
            self.assertTrue(any(r.counts["crush"] for r in results))
            self.assertTrue(any(r.counts["hit"] for r in results))
            self.assertEqual(any(r.counts["block"] for r in results), outcome == "contact_noncrit")

    def test_full_absorbs_require_contact_and_still_allow_blocks(self):
        sheet = setup(char=dict(DODGE=55, PARRY=0, BLOCK=20))
        enemy = mobs(swing_times=(1,), swing_outcomes=("contact",))
        enc = ps.Encounter(mobs=enemy, max_seconds=1.1)
        results = ps.simulate(sheet, enc, ps.Start(0), runs=100)
        self.assertFalse(any(r.counts["miss"] + r.counts["dodge"] + r.counts["parry"] for r in results))
        self.assertTrue(any(r.counts["block"] for r in results))
        self.assertTrue(any(r.counts["hit"] for r in results))
        impossible = one(setup(char=dict(DODGE=100)), enc)
        self.assertIn("contact despite full avoidance", str(impossible.issues))

    def test_opening_swing_is_a_separate_health_check(self):
        sheet = setup(char=dict(HP=4000))
        start = ps.Start(mana=100, health=3600)
        encounter = ps.Encounter(mobs=mobs(1), max_seconds=1)
        trace = dict(player_max_hp=3000, lowest_share=0.25, full_before_swing=True)
        row = dict(trace=trace, native=dict(health=dict(died=True)), casts=[])
        trace["incoming_damage"] = [dict(killing=False)]
        check = report.opening_swing_check(row, sheet, encounter, start, 2, 0)
        self.assertEqual((check["maximum"], check["log_min"]), (3000, 0.25))
        self.assertEqual((sheet.char["HP"], start.health), (4000, 3600))
        for change in (dict(full_before_swing=False), dict(hp_changes=[(1, 0)])):
            invalid = dict(row, trace=dict(trace, **change))
            self.assertIsNone(report.opening_swing_check(invalid, sheet, encounter, start, 2, 0))
        trace["incoming_damage"][0]["killing"] = True
        self.assertEqual(report.opening_swing_check(row, sheet, encounter, start, 2, 0)["log_min"], 0)
        lines = replay_validation._opening_swing_lines([dict(index=7, log="run", opening_swing=check)])
        self.assertIn("pull 7", lines[-1])
        self.assertIn("25.0%", lines[-1])

    def test_replay_health_needs_a_recent_opening_and_stable_cap(self):
        native = dict(health=dict(max=3000, start=2700, min=0), mana=dict(start_age_s=1))
        row = dict(native=native, trace=dict(player_max_hp=3000, lowest_share=0), setup=setup(char=dict(HP=4000)),
                   start=ps.Start(mana=100, health=3600))
        s, start, low, reason = report.replay_health(row)
        self.assertEqual((s.char["HP"], start.health, low, reason), (3000, 2700, 0, None))
        self.assertEqual(row["setup"].char["HP"], 4000)
        s, start, low, reason = report.replay_health(row, override=5000)
        self.assertEqual((s.char["HP"], start.health, low, reason), (5000, 4500, None, "HP override"))
        for change in (dict(player_max_hp=3100), dict(hp_changes=[(1, 0)])):
            s, start, low, reason = report.replay_health(dict(row, trace={**row["trace"], **change}))
            self.assertEqual((s.char["HP"], start.health, low), (4000, 3600, None))
            self.assertIn("maximum", reason)
        # A buff's larger step (Mark of the Chosen, 330 HP) is replayed like Ogre Dominance's 15 HP.
        marked = dict(row, trace={**row["trace"], "hp_changes": [(1, 3330), (61, 3000)]})
        s, start, low, reason = report.replay_health(marked)
        self.assertEqual((s.char["HP"], s.hp_changes, reason), (3000, ((1, 3330), (61, 3000)), None))
        self.assertEqual(s.hp_base, 3000)
        native["mana"]["start_age_s"] = 1.001
        self.assertEqual(report.replay_health(row)[2:], (None, "no recent opening reading"))

    def test_health_gains_preserve_fraction_and_apply_before_same_time_damage(self):
        s = setup(char=dict(HP=1000), hp_changes=((1, 1015), (2, 1045)))
        enc = ps.Encounter(mobs=mobs(swing=0), max_seconds=4, heal_per_second=0, other_hits=((2, 209),))
        r = one(s, enc, ps.Start(mana=0, seal=None, health=500))
        self.assertAlmostEqual(r.health_min, 313.5)
        self.assertAlmostEqual(r.lowest_share, .3)
        self.assertEqual(s.char["HP"], 1000)

    def test_more_health_on_the_sheet_moves_each_recorded_maximum(self):
        # The changes were recorded with 1000 HP; a sheet with 200 more keeps the extra 200 through them.
        enc = ps.Encounter(mobs=mobs(swing=0), max_seconds=4, heal_per_second=0, other_hits=((3, 600),))
        base = setup(char=dict(HP=1000), hp_changes=((1, 1300), (2, 1000)), hp_base=1000)
        more = replace(base, char=dict(base.char, HP=1200))
        r0 = one(base, enc, ps.Start(mana=0, seal=None, health=1000))
        r1 = one(more, enc, ps.Start(mana=0, seal=None, health=1200))
        self.assertAlmostEqual(r0.health_min, 400)
        self.assertAlmostEqual(r1.health_min, 600)
        self.assertAlmostEqual(r1.lowest_share, 0.5)
        # Without hp_base the recorded maxima stand as they are.
        r2 = one(replace(more, hp_base=None), enc, ps.Start(mana=0, seal=None, health=1200))
        self.assertAlmostEqual(r2.health_min, 400)

    def test_replay_holds_gross_heals_fixed_and_compares_effective_healing(self):
        t = trace()
        t["self_heals"] = [dict(t=2, amount=500, over=150), dict(t=21, amount=300, over=0)]
        s, enc, start, casts, _ = report.recorded_pull(t, CONDITIONS, setup(), {20922: ps.GROUND})
        self.assertEqual(enc.self_heals, ((2, 500),))
        results = ps.simulate(s, enc, start, casts=casts, runs=2)
        rows = report.compare(report.observed(t, s), results, s, enc, start)
        row = rows["Effective healing from recorded self-heals"]
        self.assertEqual(row["log"], 350)
        self.assertEqual(row["mean"], sum(r.healing["self"] - r.healing["self_over"] for r in results) / 2)

    def test_validation_matches_named_damage_sources_for_threat_and_damage(self):
        amt = dict(white=10, seal=15, item=20, item_holy=5, other=3, heal=10)
        result = SimpleNamespace(threat_by_source=amt, damage_by_source=amt)
        measures = {name: run for name, _, run in replay_validation.MEASURES}
        self.assertEqual(measures["Modeled threat"](result), 25)
        self.assertEqual(measures["Damage dealt"](result), 25)

    def test_recorded_damage_uses_fury_at_hit_time(self):
        cond = dict(CONDITIONS, righteous_fury=dict(start=True, changes=[(4, False), (6, True)]))
        s, *_ = report.recorded_pull(trace(), cond, setup(), {20922: ps.GROUND})
        obs = report.observed(trace(), s)
        self.assertEqual(obs["damage_by_fury"][False]["consecration"], 40)
        self.assertEqual(obs["damage_by_fury"][True]["consecration"], 180)
        # The Windfury Totem attack's 80 is a party source the comparison names, so other adds nothing.
        self.assertEqual(obs["damage"]["party"], 80)
        self.assertEqual(report.observed_threat(obs, s, include_other=True) - report.observed_threat(obs, s), 0)

    def setUp(self):
        self.setup, self.enc, self.start, self.casts, self.notes = report.recorded_pull(
            trace(), CONDITIONS, setup(), {20922: ps.GROUND}, own_mp5=5.0, attack_power=m.CHAR["AP"] + 28)

    def test_swing_school_comes_from_landed_swings_of_the_same_creature_kind(self):
        data = trace()
        for hit in data["incoming"]:
            if hit["target"] == "Creature-B":
                hit["school"] = 8
        def schools():
            _, enc, *_ = report.recorded_pull(data, CONDITIONS, setup(), {})
            return {mob.guid: mob.swing_school for mob in enc.mobs}
        self.assertEqual(schools(), {"Creature-A": 1, "Creature-B": 8})
        data["targets"]["Creature-A"]["npc_id"] = 2
        self.assertEqual(schools()["Creature-A"], 8)
        data["incoming"][0]["school"] = 1
        self.assertEqual(schools()["Creature-B"], 1)

    def test_the_character_takes_the_pulls_state(self):
        c = self.setup.char
        self.assertEqual((c["SP"], c["MANA"], c["MP5"]), (100, 2000, 34.0))
        self.assertAlmostEqual(c["W_MIN"], m.CHAR["W_MIN"] + 28 / 14 * m.CHAR["SPEED"])
        self.assertEqual((self.setup.values["MANA_SPRING"], self.setup.values["CONST_DPS"]), (0.0, 0.0))
        self.assertEqual(self.setup.spirit_mps, 20.0)
        self.assertTrue(self.setup.values["RET"])
        # a cast outside the model costs the log's figure at the discount the modeled casts show (65 / 72)
        self.assertEqual(self.setup.spells["Cleanse"], ps.Spell(cost=round(100 * 288 / 320), gcd=0.0))

    def test_carried_crusader_uses_the_logged_rank_without_adding_opening_power_twice(self):
        t = trace()
        t["carry_in"]["auras"] = [dict(name=ps.CRUSADER, spell_id=20306, remaining=10)]
        s = setup(crusader_ap=238, crusader_ranks=((20306, 161), (20307, 238)))
        recorded, *_ = report.recorded_pull(t, CONDITIONS, s, {}, attack_power=s.char["AP"] + 161)
        self.assertEqual(recorded.crusader_ap, 161)
        self.assertEqual(recorded.char["W_MIN"], s.char["W_MIN"])

    def test_an_earlier_faster_weapon_is_not_haste(self):
        base = setup(char=dict(W_SPEED=2.2, SPEED=2.2))
        item = dict(slot=16, item_id=123, name="Sword", stats={}, equip_loc="INVTYPE_WEAPON",
                    tooltip=[dict(l="Sword"), dict(l="25 - 47 Damage", r="Speed 1.90")])
        sheet = dict(header=dict(level=50), stats=dict(UnitAttackPower=[420, 140, 0]), equipped=[item])
        cfg = fpl_common.load_constants()
        item["tooltip"].append(dict(l="Enchanted: Fiery Weapon"))
        prior = report.historical_weapon(base, sheet, cfg)
        self.assertAlmostEqual(prior.item_procs[0].chance, .19)
        item["tooltip"].pop()
        self.assertFalse(report.historical_weapon(prior, sheet, cfg).item_procs)
        self.assertEqual(prior.char["W_SPEED"], 1.9)
        self.assertEqual(prior.char["W_MIN"], 25 + 57)
        for speed, scale in ((1.9, 1), (1.9 / 1.15, 1 / 1.15)):
            recorded, *_ = report.recorded_pull(trace(), CONDITIONS, prior, {}, attack_power=560, swing_seconds=speed)
            self.assertAlmostEqual(ps.gcd_scale(recorded.char), scale)
            self.assertAlmostEqual(recorded.char["W_MAX"], 47 + 76)
        self.assertEqual(base.char["W_SPEED"], 2.2)
        self.assertIs(report.historical_weapon(base, None, cfg), base)
        item["tooltip"] = []
        self.assertIs(report.historical_weapon(base, sheet, cfg), base)

    def test_the_pulls_own_white_swings_and_swing_time_replace_the_sheets(self):
        base = setup()
        few, *_ = report.recorded_pull(trace(), CONDITIONS, base, {}, white_bases=[150] * (report.WHITE_SAMPLE - 1))
        self.assertEqual((few.char["W_MIN"], few.char["SPEED"]), (base.char["W_MIN"], base.char["SPEED"]))
        own, *_ = report.recorded_pull(trace(), CONDITIONS, base, {}, attack_power=m.CHAR["AP"] + 280,
                                       white_bases=[140, 160] * 4, swing_seconds=1.652)
        self.assertAlmostEqual((own.char["W_MIN"] + own.char["W_MAX"]) / 2, 150.0)
        self.assertAlmostEqual(own.char["W_MAX"] - own.char["W_MIN"], m.CHAR["W_MAX"] - m.CHAR["W_MIN"])
        self.assertEqual((own.char["SPEED"], own.char["AP"]), (1.652, m.CHAR["AP"] + 280))

    def test_enemies_keep_their_recorded_times_and_swings(self):
        first, second = self.enc.mobs
        self.assertEqual((first.name, first.level, first.armor, first.arrive), ("Trooper", 45, 2000, 0.5))
        self.assertAlmostEqual(first.leave, 14.0 + report.LEAVE_MARGIN)
        self.assertEqual(first.swing_times, (1.0, 3.0, 5.0, 7.0, 9.0, 11.0))
        self.assertAlmostEqual(first.swing, 250.0)
        # no level or armor in the log: the pull's usual level and that level's armor; few swings: the pull's mean
        self.assertEqual((second.level, second.armor), (45, af.mob_armor(45)))
        self.assertAlmostEqual(second.swing, 250.0)
        self.assertEqual(self.enc.other_hits, ((7, 50),))
        # 8 ticks from 4 to 11 s: 8 on the first enemy, 6 possible on the second from 6 s, 11 logged
        self.assertAlmostEqual(self.enc.ground_share, 11 / 14)
        self.assertEqual(self.enc.mana_events, ((4.0, 6),))
        self.assertEqual(self.enc.extra_hits, ((4.5, 80),))
        self.assertEqual(self.enc.thorns, 0.0)

    def test_sparse_enemy_uses_its_own_kind_and_level_before_the_pack(self):
        t = trace()
        t["targets"]["Creature-B"].update(npc_id=1, level=45)
        for e in t["incoming"]:
            if e["target"] == "Creature-B":
                e["base"] = 220
        t["targets"]["Creature-C"] = dict(t["targets"]["Creature-A"], level=46)
        t["incoming"].append(dict(t["incoming"][0], target="Creature-C", base=800))
        enc = report.recorded_pull(t, CONDITIONS, setup(), {})[1]
        means = {m.guid: m.swing for m in enc.mobs}
        self.assertEqual(means["Creature-A"], 250)
        self.assertEqual(means["Creature-B"], (4 * 250 + 2 * 220) / 6)
        self.assertEqual(means["Creature-C"], (4 * 250 + 2 * 220 + 800) / 7)

    def test_gaps_between_swings_become_time_without_melee(self):
        speed = m.CHAR["SPEED"]
        self.assertEqual(self.enc.no_melee, ((0.0, 2.0), (5.8 + speed / 2, 12.0), (12.0 + speed / 2, 20.0)))
        self.assertEqual(report._no_melee([], 9.0, speed), ((0.0, 9.0),))

    def test_the_start_carries_over_what_was_running(self):
        s = self.start
        self.assertEqual((s.mana, s.seal, s.seal_left, s.shield_left, s.shield_charges), (900, ps.FURY, 12.0, 6.0, 2))
        self.assertEqual((s.cooldowns, s.gcd_left, s.since_spend, s.refund_left), ({"Holy Shield": 4.0}, 0.5, 2.0, 2.0))
        self.assertEqual(s.creed_left, 0.0)
        with_creed = trace()
        with_creed["carry_in"]["auras"].append(dict(name="Iron Creed", remaining=2.5))
        self.assertEqual(report.recorded_pull(with_creed, CONDITIONS, setup(), {})[2].creed_left, 2.5)
        # No placed swings: the band's share for the pull's enemy count.
        self.assertEqual(report.recorded_pull(trace(), CONDITIONS, setup(), {})[1].behind_share,
                         ps.band_behind(len(trace()["targets"])))
        self.assertEqual(report.recorded_pull(trace(), CONDITIONS, setup(), {}, behind_share=0.2)[1].behind_share, 0.2)
        # at 15% haste the cast 1.0 s before the pull leaves 1.5 / 1.15 - 1.0 s of global cooldown, not 0.5
        hasted = report.recorded_pull(trace(), CONDITIONS, setup(char=dict(W_SPEED=1.9)), {}, swing_seconds=1.9 / 1.15)
        self.assertAlmostEqual(hasted[2].gcd_left, 1.5 / 1.15 - 1.0)
        self.assertEqual(self.casts, [(0.5, ps.JUDGE, 0), (3.0, ps.GROUND, None), (9.5, "Cleanse", None)])

    def test_carry_in_uses_haste_exactly_once_and_leaves_strike_alone(self):
        from datetime import datetime, timedelta
        from pipeline import rotation_observations
        now = datetime(2026, 12, 16)
        for name, haste, expected in [(ps.FURY, 1.15, 1.5/1.15 - 1),
                                      (ps.STRIKE, 1.15, .5), (ps.STRIKE, None, .5)]:
            t = trace()
            casts = [(now-timedelta(seconds=1), dict(name=name, native_cost=1))]
            t["carry_in"] = rotation_observations._carry_in(now, casts, {}, {}, {name: dict(gcd=1.5)}, haste)
            result = report.recorded_pull(t, CONDITIONS, setup(char=dict(W_SPEED=1.9)), {}, swing_seconds=1.9/1.15)
            self.assertAlmostEqual(result[2].gcd_left, expected)

    def test_the_log_side_counts_hidden_blocks_and_extra_attacks(self):
        seen = report.observed(trace(), self.setup)
        self.assertEqual(seen["damage"]["white"], 5 * 70)
        self.assertEqual(seen["damage"]["party"], 80)
        self.assertEqual((seen["melee"], seen["other"]), (600, 50))
        self.assertEqual(seen["blocks"], 2)                   # one the log shows and one a spike gives away
        self.assertEqual((seen["dodge"], seen["crits"], seen["absorbed"]), (1, 1, 30))
        self.assertEqual((seen["swings_out"], seen["extra_attacks"]), (5, 1))
        self.assertEqual((seen["shield_blocks"], seen["redoubt"], seen["refunds"]), (1, 1, 1))
        self.assertIsNone(seen["mana_end"])
        self.assertEqual(seen["mana_exclusion"], "cast before payment")

    def test_only_direct_ending_mana_enters_the_validation_total(self):
        t = trace()
        for i, event in enumerate(t["casts"] + t["mana_changes"]):
            event["order"] = i
        t["mana_readings"].append(dict(t=19.5, order=100, mana=0, mana_max=2000))
        seen = report.observed(t, self.setup)
        self.assertEqual(seen["mana_end"], 0)
        self.assertIsNone(seen["mana_exclusion"])
        t["mana_readings"][-1]["zero_health"] = True
        self.assertIsNone(report.observed(t, self.setup)["mana_end"])
        self.assertEqual(report.observed(t, self.setup)["mana_exclusion"], "zero health")
        t["mana_readings"][-1]["t"] = 18.99
        self.assertEqual(report.observed(t, self.setup)["mana_exclusion"], "outside final second")

    def test_the_replay_runs_and_compares(self):
        results = ps.simulate(self.setup, self.enc, self.start, casts=self.casts, runs=20)
        rows = report.compare(report.observed(trace(), self.setup), results, self.setup, self.enc, self.start)
        self.assertEqual(set(rows), {label for label, _, _ in report.MEASURES})
        self.assertEqual(rows["Your white swings"]["log"], 5)
        self.assertAlmostEqual(rows["Your white swings"]["mean"], 4 + rows["Reckoning attacks"]["mean"])
        summary = report.summarize([dict(rows=rows)])
        self.assertNotIn("Mana at the end", summary)
        swings = [r.counts["extra_attacks"] for r in results]
        variation = sum(abs(x - (sum(swings) - x) / 19) for x in swings) / 20
        self.assertAlmostEqual(rows["Reckoning attacks"]["expected_absolute_error"], variation)
        self.assertEqual(summary["Consecration"]["pulls"], 1)
        self.assertAlmostEqual(summary["Consecration"]["log"], 220)

    def test_prior_block_value_is_limited_to_recent_recorded_sheets(self):
        snapshot = dict(time=100, stats={"GetShieldBlock": 62})
        block = recorded_sheet.recorded_block_value(snapshot, 101)
        self.assertEqual(block, 62)
        self.assertIsNone(recorded_sheet.recorded_block_value(snapshot, 99))
        self.assertIsNone(recorded_sheet.recorded_block_value(snapshot, 100 + replay_validation.SAME_SESSION + 1))
        for bad in (None, False, "secret", 0, -1, float("inf"), float("nan")):
            snapshot["stats"]["GetShieldBlock"] = bad
            self.assertIsNone(recorded_sheet.recorded_block_value(snapshot, 101))
        enc = ps.Encounter(mobs=mobs(swing_times=(1,), swing_bases=(1000,), swing_outcomes=("block",)), max_seconds=2)
        current = setup()
        prior = replace(current, recorded_block_value=block)
        self.assertEqual(one(prior, enc).taken["blocked"], 62)
        self.assertIsNone(current.recorded_block_value)

    def test_historical_strike_uses_the_cast_rank_without_changing_current_advice(self):
        current = setup()
        ranks = {ps.STRIKE: {6: dict(spell_id=5569, weapon=.43, holy=24, mana=13)}}
        cast = dict(name=ps.STRIKE, spell_id=5569)
        def replay(*casts):
            return recorded_sheet.historical_strike(current, ranks, dict(casts=casts))
        prior = replay(cast, cast)
        self.assertEqual((prior.values["HSTRIKE_BASE"], prior.values["HSTRIKE_WPN"]), (24, .43))
        self.assertEqual(prior.spells[ps.STRIKE], replace(current.spells[ps.STRIKE], cost=13))
        self.assertEqual(current.spells[ps.STRIKE].cost, 15)
        other = dict(cast, spell_id=10332)
        for casts in ([], [other], [cast, other], [dict(name=ps.STRIKE)]):
            self.assertIs(replay(*casts), current)

    def test_retribution_aura_is_off_when_landed_swings_brought_none(self):
        t = trace()
        t["damage"] = [e for e in t["damage"] if e["name"] != "Retribution Aura"]
        quiet, *_ = report.recorded_pull(t, CONDITIONS, setup(), {})
        self.assertFalse(quiet.values["RET"])


    def test_lay_on_hands_restores_self_mana_after_the_drain_only_on_a_recorded_gain(self):
        t = trace()
        t["casts"] = [dict(t=20, name="Lay on Hands", spell_id=2800, native_cost=0)]
        t["mana_changes"] = [dict(t=20, name="Lay on Hands", amount=250)]
        sheet, enc, start, casts, _ = report.recorded_pull(t, CONDITIONS, setup(), {})
        self.assertEqual(enc.mana_events, ((20, -2000), (20, 250)))
        self.assertEqual(one(sheet, enc, start, casts=casts).mana_end, 250)
        t["mana_changes"] = []
        self.assertEqual(report.recorded_pull(t, CONDITIONS, setup(), {})[1].mana_events, ((20, -2000),))

    def test_immune_swings_are_left_out_and_lay_on_hands_drains_mana(self):
        t = trace()
        plain = report.recorded_pull(trace(), CONDITIONS, setup(), {})
        t["incoming"] += [dict(target="Creature-A", event="SWING_MISSED", miss_type="IMMUNE", amount=0, base=0,
                               blocked=0, t=12.0 + k) for k in range(2)]
        t["casts"].append(dict(t=12.5, name="Lay on Hands", spell_id=633, target=None, native_cost=0))
        replayed, enc, start, casts, notes = report.recorded_pull(t, CONDITIONS, setup(), {})
        self.assertEqual([m.swing_times for m in enc.mobs], [m.swing_times for m in plain[1].mobs])
        self.assertIn("2 enemy swings met an immunity and are left out", notes)
        self.assertEqual(report.observed(t, setup())["swings"], report.observed(trace(), setup())["swings"])
        self.assertIn((12.5, -2000), enc.mana_events)
        kept = one(plain[0], plain[1], plain[2], casts=plain[3])
        drained = one(replayed, enc, start, casts=casts)
        self.assertGreater(kept.mana_end, 600)
        self.assertLess(drained.mana_end, 300)        # what 7.5 s of regeneration and refunds bring back


class RegenSheet(unittest.TestCase):
    def test_the_snapshot_before_the_pull_then_the_nearest(self):
        import datetime as dt
        t = dt.datetime(2026, 12, 12, 15, 0).timestamp()

        def snap(i, hours, regen=(20.0, 2.0)):
            return dict(id=i, time=t + hours * 3600, stats=dict(GetManaRegen=list(regen)))
        snaps = [snap(1, -30), snap(2, -2), snap(3, -1, regen=()), snap(4, 3)]
        chosen, kind = report.regen_sheet(snaps, "2026-12-12T15:00:00")
        self.assertEqual((chosen["id"], kind), (2, "before"))
        # Nothing readable in the six hours before: the closest in time, here 3 hours after.
        chosen, kind = report.regen_sheet(snaps[:1] + snaps[2:], "2026-12-12T15:00:00")
        self.assertEqual((chosen["id"], kind), (4, "nearest"))
        self.assertEqual(report.regen_sheet([snap(5, -1, regen=())], "2026-12-12T15:00:00"), (None, None))


class PairedSheets(unittest.TestCase):
    """Two sheets on one seed: a point of avoidance or block changes ordinary hits and nothing else."""
    QUIET = dict(talents=dict(REDOUBT=0.0), values=dict(REDOUBT_ANY_SWING=False))

    def counts(self, **char):
        base = dict(m.CHAR)
        s = setup(char={k: base[k] + v for k, v in char.items()}, **self.QUIET)
        enc = ps.Encounter(mobs=mobs(1, leave=2000.0), max_seconds=2000)
        return one(s, enc, ps.Start(mana=0, seal=None), seed=9).counts

    def test_a_point_of_dodge_takes_only_ordinary_hits(self):
        base, more = self.counts(), self.counts(DODGE=5)
        self.assertGreater(more["dodge"], base["dodge"])
        # parries sit above dodges on the roll, so the swings pushed out of the avoided part are ordinary hits
        avoided = lambda c: c["dodge"] + c["parry"]
        self.assertEqual(avoided(more) - avoided(base), base["hit"] - more["hit"])
        for key in ("miss", "block", "crit", "crush", "swings_in"):
            self.assertEqual(more[key], base[key])

    def test_a_point_of_block_takes_only_ordinary_hits(self):
        base, more = self.counts(), self.counts(BLOCK=5)
        self.assertGreater(more["block"], base["block"])
        self.assertEqual(more["block"] - base["block"], base["hit"] - more["hit"])
        for key in ("miss", "dodge", "parry", "crit", "crush", "swings_in"):
            self.assertEqual(more[key], base[key])

    def test_the_layout_keeps_the_chances(self):
        c = self.counts()
        base = dict(m.CHAR)
        n = c["swings_in"]
        self.assertAlmostEqual(c["dodge"] / n, base["DODGE"] / 100, delta=0.03)
        self.assertAlmostEqual(c["block"] / n, base["BLOCK"] / 100, delta=0.03)
        self.assertAlmostEqual(c["crit"] / n, 0.05, delta=0.03)


class Orders(unittest.TestCase):
    def test_candidates_cover_every_order(self):
        packs = list(report.candidates(SPELLS))
        self.assertEqual(len(packs), 24 * 2)
        self.assertTrue(all(order[:2] == (ps.JUDGE, ps.SWIFT) for order, _ in packs))
        single = list(report.candidates(SPELLS, single=True))
        self.assertEqual(len(single), 24 * 2 * 2)
        self.assertTrue(any(order[0] == ps.CRUSADER for order, _ in single))
        lower = dict(SPELLS, **{"Consecration (Rank 1)": ps.Spell(cost=122, cooldown=8.0, family=ps.GROUND)})
        with_ranks = [order for order, _ in report.candidates(lower)]
        self.assertEqual(len(with_ranks), 24 * 2 * 2)
        self.assertTrue(any(order[order.index(ps.GROUND) + 1] == "Consecration (Rank 1)"
                            for order in with_ranks if "Consecration (Rank 1)" in order))

    def test_a_reserve_and_a_floor_hold_mana_back(self):
        policy = report.policy_for((ps.GROUND,), True, SPELLS, floor=100.0)
        self.assertEqual(policy.reserve[ps.GROUND], 235.0)
        self.assertEqual(policy.reserve[ps.SHIELD], 100.0)
        self.assertEqual(report.policy_for((ps.GROUND,), False, SPELLS).reserve, {})

    def test_the_pick_takes_the_least_damage_among_near_ties(self):
        def row(order, threat, taken):
            return dict(order=(order,), reserve=False, threat=threat, taken=taken, taken_se=0.0)
        rows = [row("a", 1000, 520), row("b", 998, 500), row("c", 900, 400), row("d", 1100, 700)]
        self.assertEqual(report.pick(rows, ceiling=600)["order"], ("b",))
        self.assertEqual(report.pick(rows, ceiling=100)["order"], ("c",))     # none allowed: the least damage
        self.assertEqual(report.pick(rows)["order"], ("c",))                  # within 2% of the least damage

    def test_the_advice_report_names_a_group_whose_recorded_casts_took_no_damage(self):
        row = dict(order=(ps.FURY, ps.STRIKE), reserve=False, threat=1200.0, taken=0.0, mana_end=500.0, low_mana=0.0,
                   threat_se=10.0, taken_se=0.0, threat_change_se=0.007)
        group = dict(best=row, recorded=dict(row, threat=1000.0), ranked=[row], tested=1, pulls=[1], mana_matched=row,
                     seconds=20.0)
        text = "\n".join(priority_comparison.advice_lines(dict(zone="Wailing Caverns", snapshot=1, level=48, runs=30,
                                                  formulas=True, profiles={"Kresh": group})))
        self.assertIn("threat +20.0% (+/- 0.7%), damage taken 0 against 0 recorded", text)
        self.assertIn("| 60.0 | +20.0% | 0.0 | - | 500 | 0% |", text)
        group["recorded"]["threat"] = 0
        text = "\n".join(report.profile_lines("Kresh", group))
        self.assertEqual(text.count("threat 1200 against 0 recorded"), 2)
        self.assertIn("| 60.0 | - | 0.0 | - |", text)

    def test_json_preserves_mana_floors_for_repeated_pull_indices(self):
        profile = dict(floors={("a", 2): 15, ("b", 2): 35})
        result = json.loads(report.report_json(dict(profiles={"pack": profile})))
        self.assertEqual(result["profiles"]["pack"]["floors"],
                         [dict(log="a", index=2, mana=15), dict(log="b", index=2, mana=35)])
        self.assertEqual(profile["floors"][("b", 2)], 35)

    def test_ranking_a_described_pull_is_repeatable(self):
        s = setup()
        fight = dict(m.FIGHT, N_MOBS=3)
        case = report.described_pull(s, fight, 3, 30.0, start_mana=0.5)
        self.assertEqual([round(e.leave, 6) for e in case[1].mobs], [20.0, 25.0, 30.0])
        self.assertEqual(case[1].behind_share, m.FIGHT["BEHIND"])
        # MOB_SPEED is per enemy over the whole pull; the enemies are there for 75 of its 90 enemy-seconds
        self.assertAlmostEqual(case[1].mobs[0].speed, fight["MOB_SPEED"] * 75 / 90)
        self.assertAlmostEqual(ps.swings_lost(case[1].move_share, s.char["SPEED"], case[1].move_seconds),
                               1 - s.values["MELEE_ACTIVE"])
        first, tested = report.rank([(*case, ())], runs=6, first_runs=2, keep=3)
        again, _ = report.rank([(*case, ())], runs=6, first_runs=2, keep=3)
        self.assertEqual(tested, 48)
        self.assertEqual(first, again)
        self.assertTrue(all(a["threat"] >= b["threat"] for a, b in zip(first, first[1:])))
        self.assertIn(report.pick(first), first)


class FromAnExport(unittest.TestCase):
    def character(self):
        book = {ps.JUDGE: dict(mana_cost=65, cooldown=8.0, gcd=0.0),
                ps.SWIFT: dict(mana_cost=0, cooldown=60.0, gcd=0.0),
                ps.FURY: dict(mana_cost=126, cooldown=0, gcd=1.5, duration=30.0),
                ps.STRIKE: dict(mana_cost=15, cooldown=10.0, gcd=1.5),
                ps.SHIELD: dict(mana_cost=135, cooldown=10.0, gcd=1.5, duration=10.0, charges=4),
                ps.GROUND: dict(mana_cost=288, cooldown=8.0, gcd=1.5, duration=8.0)}
        char = dict(m.CHAR, LEVEL=48, SP=67)
        data = dict(CHAR=dict(buff_independent={k: dict(value=v) for k, v in char.items()}), FIGHT={}, TALENTS={},
                    ASSUMPTIONS=dict(RF=dict(value="mult")), snapshot=dict(id=7))
        fight = dict(MOB_LVL=45, N_MOBS=3, MOB_ARMOR=2050, MOB_SPEED=2.0, MOB_RAW_HIT=250, PHYS_SHARE=0.9)
        return SimpleNamespace(model=m, spells=book, char=char, bases=af.rank_bases(spellbook(), 147), data=data,
                               fight=fight, export_level=48, formula_data=lambda fight: data, log_data=lambda: data)

    def test_event_setup_matches_rate_calibration_without_calling_it(self):
        from unittest.mock import patch
        ch = self.character()
        ch.weapon, ch.proc_rows = {"weapon": {"speed": 2.4}}, []
        ch.spells[ps.WISDOM] = dict(spell_id=20356, mana_cost=153, gcd=1.5, melee_mana=50, judgement_mana=33)
        ch.spells[ps.CRUSADER] = dict(mana_cost=126, cooldown=0, gcd=1.5,
                                      tooltip="increasing Holy damage taken by up to 127")
        ch.data["buffs"] = dict(kept=[dict(effects=dict(haste_pct=15))])
        for count in (1, 3):
            fight = dict(ch.fight, N_MOBS=count)
            expected, evidence = report.setup_for(ch, fight)
            with patch.object(report.theory, "calibrate", side_effect=AssertionError):
                actual, info = report.setup_for(ch, fight, timing_only=True)
            self.assertEqual(info["crusader_power"], evidence["crusader_power"])
            self.assertEqual(actual.table(47), expected.table(47))
            self.assertEqual(actual.spells[ps.SHIELD].gcd, 1.5)
            self.assertEqual(actual.spells[ps.GROUND].gcd, 1.5)
            self.assertEqual(replace(actual, table=expected.table), expected)

    def test_the_setup_takes_costs_ranks_and_the_hit_table(self):
        ch = self.character()
        s, _ = report.setup_for(ch, ch.fight, formulas=True)
        self.assertEqual((s.spells[ps.GROUND].cost, s.spells[ps.JUDGE].gcd, s.spells[ps.STRIKE].gcd), (288, 0.0, 1.5))
        low = s.spells["Consecration (Rank 1)"]
        ranks = ch.bases[ps.GROUND]
        self.assertEqual((low.cost, low.family, low.extra_tick), (122, ps.GROUND, ranks[1]["extra_tick"]))
        self.assertAlmostEqual(low.tick, s.values["CONS_TICK"] * ranks[1]["tick"] / ranks[3]["tick"])
        self.assertEqual(report.ground_ids(ch, s)[ranks[1]["spell_id"]], "Consecration (Rank 1)")
        self.assertLess(s.table(45)["mob_dodge"], s.table(50)["mob_dodge"])       # formula table: by enemy level
        # with formulas the block bonuses are the model's pooled ones, and Iron Creed's rank comes from its threat
        self.assertEqual((s.talents["HS_BLOCK"], s.talents["REDOUBT"]), (m.TALENTS["HS_BLOCK"], m.TALENTS["REDOUBT"]))
        self.assertEqual(s.iron_creed, 0.0)
        ch.data["TALENTS"] = dict(HSTRIKE_THREAT=dict(value=1.1), HS_BLOCK=dict(value=0.19), REDOUBT=dict(value=0.0))
        creed, _ = report.setup_for(ch, ch.fight, formulas=True)
        self.assertAlmostEqual(creed.iron_creed, 0.02)
        self.assertEqual((creed.talents["HS_BLOCK"], creed.talents["REDOUBT"]), (m.TALENTS["HS_BLOCK"], 0.0))
        self.assertEqual(report.setup_for(ch, ch.fight, formulas=False)[0].talents["HS_BLOCK"], 0.19)
        # a bonus read from the talent tooltip stays with formulas: Redoubt 3/5 gives 18 points
        ch.data["TALENTS"]["REDOUBT"] = dict(value=0.18, source="tooltip")
        partial, _ = report.setup_for(ch, ch.fight, formulas=True)
        self.assertEqual((partial.talents["HS_BLOCK"], partial.talents["REDOUBT"]), (m.TALENTS["HS_BLOCK"], 0.18))
        ch.data["TALENTS"]["REDOUBT"] = dict(value=0.0)
        fixed, _ = report.setup_for(ch, ch.fight, formulas=False)
        self.assertEqual(fixed.table(45), fixed.table(50))

    def test_a_described_pull_report_names_a_pick_for_each_size(self):
        ch = self.character()
        result = report.describe(ch, mobs_list=(1, 4), length=20.0, runs=4)
        self.assertEqual(list(result["sizes"]), [1, 4])
        text = "\n".join(priority_comparison.description_lines(result))
        self.assertIn("## 1 enemy", text)
        self.assertIn("## 4 enemies", text)
        self.assertEqual(text.count("(pick)"), 2)

    def test_real_zulfarrak_pulls_when_local_exports_and_logs_exist(self):
        export = locations.INPUTS / "fpl_inputs_zulfarrak_2026-12-09.json"
        c = fpl_common.load_constants()
        sv = Path(local_data.saved_variables(c))
        log = Path(c["paths"]["combat_logs_dir"]) / "WoWCombatLog-120826_223605.txt"
        if not (export.is_file() and sv.is_file() and log.is_file()):
            self.skipTest("Local Zul'Farrak export, SavedVariables and combat log required")
        data = report.model_modes.load_inputs(export)
        result = report.validate(data, report.fpl_sv.load_sv(sv), c, [str(log)], runs=60)
        summary = result["summary"]
        self.assertEqual(summary["Modeled threat"]["pulls"], 17)
        self.assertLess(abs(summary["Modeled threat"]["bias"]), 0.03)
        self.assertLess(summary["Modeled threat"]["error"], 0.06)
        self.assertLess(abs(summary["Melee damage taken"]["bias"]), 0.05)
        self.assertLess(abs(summary["Your white swings"]["bias"]), 0.05)
        self.assertIn("| Modeled threat |", "\n".join(replay_validation.validation_lines(result, export.name)))


if __name__ == "__main__":
    unittest.main()
