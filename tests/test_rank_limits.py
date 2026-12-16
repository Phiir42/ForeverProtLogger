"""Consecration rank limits in shared priorities, objective simulations and addon profiles."""
import unittest
from dataclasses import replace
from types import SimpleNamespace

import checkout_paths  # noqa: F401
import event_objectives as eo
import pull_sim as ps
from test_pull_sim import setup, mobs
import rotation_data as rd
import rotation_report as rr
from rotation_search import Action, GROUND, RotationRules, run_priority


LOW = "Consecration (Rank 1)"
MID = "Consecration (Rank 2)"
def example(mana=125, seconds=12, count=1):
    sheet = setup(char=dict(MANA=mana, MP5=0), values=dict(MANA_SPRING=0, CONS_TICK=20), spirit_mps=0)
    book = {GROUND: ps.Spell(cost=90, cooldown=8), MID: ps.Spell(cost=55, cooldown=8, family=GROUND, tick=16),
            LOW: ps.Spell(cost=30, cooldown=8, family=GROUND, tick=12)}
    enc = ps.Encounter(mobs=mobs(count, swing=0, leave=seconds), max_seconds=seconds)
    return replace(sheet, spells=book), enc, ps.Start(mana=mana)


def plans_for(case, reserve=0):
    keys = eo.keys_for((GROUND,), False, case[0].spells)
    return eo.trial_plans([(1, case)], keys, 0., reserve, fixed=True)


def spells(mana=125):
    # The theory generator inserts lower ranks in ascending order.
    return RotationRules(mana, {
        GROUND: Action(90, 8),
        LOW: Action(30, 8, family=GROUND, ground_primary_threat_per_tick=12),
        MID: Action(55, 8, family=GROUND, ground_primary_threat_per_tick=16),
    }, consecration_primary_threat_per_tick=20)


class RankLimits(unittest.TestCase):
    def test_event_plan_reports_kill_time_without_inventing_a_cast_sequence(self):
        from live_encounters import plan_entry
        plan = plan_entry(dict(priority=[MID, LOW], seconds=29, spend=72, taken=3000, threat=2500))
        skip = dict(plan, priority=[], seconds=33)
        result = dict(encounter_plans={"Boss": dict(speed=plan)}, opening_plans={"Boss": {25: dict(speed=skip)}})
        text = rd.ground_plan_report(result)
        self.assertIn("| 25% | Speed | Skip | None | 72.0 | 33.0 s |", text)
        self.assertIn("| 100% | Speed | 2 | Not recorded | 72.0 | 29.0 s |", text)

    def test_rank_report_preserves_historical_single_simulation_rows(self):
        speed = dict(priority=[GROUND], ground_casts=["Full", 1], damage=208, spend=120)
        held = dict(speed, ground_casts=[], damage=0, spend=0)
        plans = dict(speed=speed, reserved_sustain=held)
        text = rd.ground_plan_report(dict(encounter_plans={"Boss": plans}))
        self.assertIn("| 100% | Sustain with reserve | Full | None | 0.0 | 0.0% |", text)
        self.assertIn("| 100% | Speed | Full | Full, 1 | 120.0 | 100.0% |", text)
        self.assertNotIn("ground_casts", rd._live_plans({"Boss": plans})["Boss"]["speed"])

    def test_sustain_reserve_compares_against_unrestricted_speed(self):
        baseline = plans_for(example())["plans"]
        self.assertNotIn("reserved_sustain", baseline)
        for keep in (15, 50, 100):
            plans = plans_for(example(), keep)["plans"]
            guarded = plans.pop("reserved_sustain")
            self.assertEqual(plans, baseline)
            self.assertLessEqual(guarded["spend"] + keep, 125)
            self.assertEqual(guarded["meets_floor"], keep != 100)

    def test_partial_opening_spend_excludes_missing_initial_mana(self):
        case = example(120, 8)
        trial = plans_for(case)
        self.assertEqual(trial["openings"][25]["speed"]["spend"], 30)
        self.assertEqual(trial["plans"]["speed"]["spend"], 90)
        for invalid in (-.01, 1.1):
            with self.assertRaises(ValueError):
                eo.at_mana([(1, case)], invalid)

    def test_encounter_duration_uses_current_level_and_two_eligible_samples(self):
        def profile(*durations):
            return dict(pulls=[dict(duration=t, policy=dict(issues=[])) for t in durations]
                        + [dict(duration=200, policy=dict(issues=["mana"])), dict(duration=150, policy=None)])
        result = dict(level=48, combat_levels=[48], profiles={"Boss": profile(15, 23, 85),
                      "1 attacker": profile(5), "2-4 attackers": profile(27, 40)})
        self.assertEqual(rd.encounter_durations(result), {"Boss": 23, "2-4 attackers": 33.5})
        result["combat_levels"] = [47, 48]
        self.assertEqual(rd.encounter_durations(result), {})

    def test_priorities_try_highest_affordable_rank_after_reserve(self):
        rules = spells()
        pull = SimpleNamespace(rules=rules)
        names = next(order for order, _ in rr.priorities([pull, pull]) if GROUND in order and LOW in order)
        self.assertEqual([n for n in names if n in rules.actions], [GROUND, MID, LOW])
        for mana, rank in ((110, GROUND), (75, MID), (74, LOW), (49, None)):
            result = run_priority(rules, 6, mana, names, mana_reserve={GROUND: 20})
            self.assertEqual(result.casts, ((0, rank),) if rank else ())

    def test_lower_rank_can_be_preferred_even_when_full_rank_is_affordable(self):
        rules = spells(110)
        pull = rr.Pull(1, "mock", 12, 110, rules, {}, [], [], rr.replay(rules, 12, 110, []))
        profile = rr.compare_profile([pull], 32, .5)
        self.assertEqual(profile["priority"], [MID, LOW])
        policy = profile["pulls"][0]["policy"]
        self.assertEqual(policy["casts"], [(0, MID), (8, MID)])
        self.assertEqual(policy["threat"], 192)
        self.assertEqual(run_priority(rules, 12, 40, profile["priority"]).casts, ((0, LOW),))

    def test_shield_window_matches_rank_choice_at_cooldown_boundary(self):
        base = spells()
        rules = replace(base, actions={**base.actions, rr.SHIELD: Action(45, 10)})
        for cooldown, guard, expected in [(5, False, MID), (5.001, False, GROUND), (9, True, MID)]:
            pull = SimpleNamespace(rules=rules, duration=6, mana=100, fixed=[],
                                   fight=dict(initial_cooldowns={rr.SHIELD: cooldown}))
            result, = rr.test_priority([pull], [GROUND, MID, LOW, rr.SHIELD], guard, .5)
            self.assertEqual(result.casts[0], (0, expected))

    def test_shared_priority_checks_both_fixed_cost_and_shield_reserve(self):
        base = spells()
        rules = replace(base, actions={**base.actions, rr.SHIELD: Action(45, 10),
                                       "Utility": Action(25, gcd=False, searchable=False)})
        pull = SimpleNamespace(rules=rules, duration=6, mana=125, fixed=[(2, "Utility")], fight={})
        names = next(order for order, _ in rr.priorities([pull])
                     if GROUND in order and order.index(GROUND) < order.index(rr.SHIELD))
        result, = rr.test_priority([pull], names, True, .5)
        self.assertEqual(result.casts, ((0, MID), (1.5, rr.SHIELD), (2, "Utility")))
        self.assertEqual(result.mana_remaining, 0)

    def test_rank_order_is_numeric_and_skips_unusable_ranks(self):
        rules = spells()
        high = "Consecration (Rank 10)"
        actions = {**rules.actions, high: replace(rules.actions[MID], cost=70),
                   "Consecration (Rank 8)": replace(rules.actions[MID], searchable=False),
                   "Consecration (Rank 7)": replace(rules.actions[MID], cost=90)}
        pull = SimpleNamespace(rules=replace(rules, actions=actions))
        names = next(order for order, _ in rr.priorities([pull]) if GROUND in order)
        self.assertEqual([n for n in names if n in actions], [GROUND, high, MID, LOW])

    def test_speed_can_follow_full_rank_with_a_cheaper_rank(self):
        case = example()
        plan = plans_for(case)["plans"]["speed"]
        self.assertEqual(plan["priority"], [GROUND])
        self.assertNotIn("ground_rank", plan)
        self.assertEqual(plan["spend"], 120)
        result, = ps.simulate(*case, eo.PlanPolicy((GROUND, MID, LOW)), runs=1, seed=0)
        self.assertEqual(result.casts, [(0, GROUND), (8, LOW)])

    def test_capped_objective_can_drop_another_rank_without_raising_its_limit(self):
        order = list(eo.limits((GROUND,), example()[0].spells))[1]
        self.assertEqual(order, (MID, LOW))
        result, = ps.simulate(*example(85), eo.PlanPolicy(order), runs=1, seed=0)
        self.assertEqual(result.casts, [(0, MID), (8, LOW)])
        self.assertEqual(result.mana_end, 0)

    def test_objective_allows_three_seconds_on_one_enemy_and_one_tick_on_packs(self):
        for count, duration, spend in ((1, 10.99, 90), (1, 11, 120), (3, 8.99, 90), (3, 9, 120)):
            with self.subTest(count=count, duration=duration):
                result, = ps.simulate(*example(125, duration, count), eo.PlanPolicy((GROUND, MID, LOW)), runs=1, seed=0)
                self.assertEqual(125 - result.mana_end, spend)

    def test_export_preserves_the_first_rank_without_capping_full_rank_fallbacks(self):
        result = dict(zone="Mock", level=48, snapshot=22, combat_levels=[48], profiles={
            "1 attacker": dict(priority=[MID, LOW], reserve=False, pulls=[], theory=True,
                               model_seconds=12, model_mobs=1),
            "2-4 attackers": dict(priority=[GROUND, MID, LOW], reserve=False, pulls=[]),
            "5+ attackers": dict(priority=[LOW], reserve=True, pulls=[
                dict(duration=20, start_mana=125, policy=dict(ending_mana=95, issues=[]))])})
        book = {GROUND: dict(spell_id=123, cooldown=8, gcd=1.5, mana_cost=90)}
        table = rd.addon_data(result, dict(character=dict(guid="mock")), book)
        capped, full, measured = table["profiles"]
        self.assertEqual(capped["priority"], [GROUND])
        self.assertEqual(capped["ground_rank"], 2)
        self.assertNotIn("ground_rank", full)
        self.assertEqual((measured["ground_rank"], measured["seconds"], measured["spend"]), (1, 20, 30))
        self.assertNotIn("plan", measured)
