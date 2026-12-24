"""Tests of pipeline/rotation_report.py: the addon table, observed target lifetimes, per-cast scores against the
gear model, and the Zul'Farrak comparison when the local exports exist."""
import json
from pathlib import Path
import unittest
import tempfile

import local_data

ROOT = Path(__file__).resolve().parents[1]
import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_rules
from pipeline import rotation_data as rd
from pipeline import recorded_casts as rr
from pipeline import rotation_report as report
from pipeline.generated import lua, table_file
from pipeline import fpl_common, locations
from pipeline import event_replays as er
from test_model_modes import inputs_file, m


class RotationComparison(unittest.TestCase):
    def test_shieldsworn_shortens_only_the_learned_strike_in_the_replay(self):
        from unittest.mock import patch
        base = {rr.STRIKE: dict(cooldown=10, gcd=1.5)}
        with patch.object(rr.observations, "spell_rules", side_effect=lambda _: base.copy()):
            for rank, seconds in [(1, 6), (0, 10)]:
                snap = dict(talents=dict(nodes=[dict(name="Shieldsworn", rank=rank)]))
                self.assertEqual(rr.observations.replay_spells(snap)[rr.STRIKE], dict(cooldown=seconds, gcd=1.5))
            self.assertEqual(base[rr.STRIKE]["cooldown"], 10)

    def test_hasted_utility_casts_preserve_the_alcaz_cleanse_times(self):
        for name, gap in [("Cleanse", 1.292), ("Devotion Aura", 1.297), ("Retribution Aura", 1.286),
                          ("Hammer of Justice", 1.303), ("Divine Shield", 1.300)]:
            gcd = rr.observations.effective_gcd(name, 1.5, 1.15)
            self.assertAlmostEqual(gcd, 1.5 / 1.15)
            self.assertLessEqual(gcd, gap + 0.025)
            self.assertEqual(rr.observations.effective_gcd(name, 1.5, 1), 1.5)
        self.assertEqual(rr.observations.effective_gcd(rr.STRIKE, 1.5, 1.15), 1.5)

    def test_trainer_check_requires_a_known_lower_rank_even_without_tooltips(self):
        snap = dict(spellbook=dict(spells=[dict(name=rr.GROUND, rank="Rank 3"),
                                           dict(name=rr.SHIELD, rank=None),
                                           dict(name=rr.FURY, rank="Rank 6"),
                                           dict(name=rr.FURY, rank="Rank 1")]))
        self.assertEqual(report.trainer_check(snap, 49), [])
        self.assertEqual(report.trainer_check(snap, 50), ["Consecration rank 4"])
        self.assertEqual(report.trainer_check({}, 50), [])

    def test_trainer_check_covers_group_spells_and_leaves_out_ranks_from_books(self):
        snap = dict(spellbook=dict(spells=[dict(name="Hammer of Justice", rank="Rank 3"),
                                           dict(name="Blessing of Wisdom", rank="Rank 4"),
                                           dict(name="Holy Light", rank="Rank 8"),
                                           dict(name="Devotion Aura", rank="Rank 6")]))
        self.assertEqual(report.trainer_check(snap, 53), [])
        self.assertEqual(report.trainer_check(snap, 54), ["Blessing of Wisdom rank 5", "Hammer of Justice rank 4"])
        self.assertEqual(report.trainer_check(snap, 60), ["Blessing of Wisdom rank 5", "Devotion Aura rank 7",
                                                          "Hammer of Justice rank 4"])

    def test_unusable_pulls_and_infeasible_orders_are_listed_without_blocking_other_groups(self):
        from unittest.mock import patch
        rows = [dict(saved=dict(log="log", index=i), trace={}, native={}) for i in (45, 7, 88)]
        rows[0]["skipped"] = "no starting mana"
        groups = [(name, [(row["saved"], {})]) for name, row in zip(("Trash", "Boss", "Other"), rows)]
        with (patch.object(report.rt, "Character"),
              patch.object(report, "utility_timing", side_effect=lambda r, rules: r),
              patch.object(report.observations, "replay_spells", return_value={}),
              patch.object(report.replay, "prepared_pulls", return_value=([], rows)),
              patch.object(report.recordings, "encounter_groups", return_value=("Zone", groups)),
              patch.object(report.recordings, "pooled_zone", return_value=None),
              patch.object(report, "comparison", side_effect=[dict(pulls=[{}]), None]),
              patch.object(rr, "ground_coverage"),
              patch.object(report, "boss_identity", side_effect=lambda n, g: {"npcs": [55]} if n == "Other" else {}),
              patch.object(report, "boss_sample_exclusion", return_value=None),
              patch.object(report.seal_planner, "build", return_value={})):
            data = dict(snapshot=dict(id=216, level=51), selection=dict(pull_levels=[51]))
            result = report.analyze(data, {}, {}, None)
        self.assertEqual(list(result["profiles"]), ["Boss"])
        skipped = {r["index"]: r["reason"] for r in result["skipped_pulls"]}
        self.assertEqual(skipped[45], "no starting mana")
        self.assertIn("no common order", skipped[88])
        self.assertEqual(result["boss_identities"], {"Other": {"npcs": [55]}})

    def test_report_lists_each_group_its_comparisons_and_pulls(self):
        def outcome(threat, mana, lowest=0.5, issues=()):
            return dict(threat=threat, taken=100.0, ending_mana=mana, lowest=lowest, issues=list(issues))
        pulls = [dict(index=3, duration=20.0, actual=outcome(4000, 300, issues=[(1.5, "Judgement", "no mana")]),
                      policy=outcome(4400, 250), search=outcome(4500, 240), matched=None, holdout=outcome(4300, 260)),
                 dict(index=4, duration=10.0, actual=outcome(2000, 500, lowest=None), policy=outcome(2100, 450),
                      search=outcome(2150, 440), matched=None, holdout=None)]
        profile = dict(pulls=pulls, policies_tested=12, reserve=True,
                       priority=["Judgement", "Consecration(Rank 4)", "Consecration(Rank 3)", "Holy Shield"],
                       spacing_trials=[dict(ms=100, held=[None]),
                                       dict(ms=200, held=[dict(base=dict(threat=100.0), fitted=dict(threat=110.0))])],
                       coverage=dict(possible=[10, 6], seen=[7, 5]))
        result = dict(zone="Maraudon", snapshot=216, level=51, runs=8, formulas=False, trainer_check=["Exorcism"],
                      skipped_pulls=[dict(log="log", index=9, reason="no starting mana")],
                      profiles={"2-4 attackers": profile}, seals=None)
        text = report.describe(result)
        self.assertIn("Maraudon, snapshot 216, level 51. Each pull uses 8 event trials per priority with the "
                      "export's measured damage.", text)
        self.assertIn("Check with a trainer for Exorcism.", text)
        self.assertIn("Excluded pull 9 (no starting mana).", text)
        self.assertIn("2 pulls, 12 orders tested. Judgement > Consecration(Rank 4) > Holy Shield", text)
        self.assertIn("try the cheaper learned Consecration ranks", text)
        self.assertIn("reserves Holy Shield mana", text)
        self.assertIn("| Recorded | 2 | 200.0 | 6.7 | 400 | Unknown |", text)
        self.assertIn("| Held out | 1 | 215.0 | 5.0 | 260 | 50.0% |", text)
        self.assertNotIn("| Mana matched |", text)
        self.assertIn("| 3 | 200.0 | 220.0 | 300 | 250 | 1.50s Judgement (no mana) |", text)
        self.assertIn("| 4 | 200.0 | 210.0 | 500 | 450 | None |", text)
        self.assertIn("At 100 ms between casts there was no eligible held-out comparison.", text)
        self.assertIn("At 200 ms between casts, fitting for that gap changed held-out threat by +10.0% over 1 of 2",
                      text)
        self.assertIn("reached 12 of 16 estimated target opportunities", text)

    def test_excluded_boss_keeps_identity_and_cumulative_plan_without_measured_pulls(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        data = dict(profiles={}, level=52, combat_levels=[52], zone="Zone",
                    boss_identities={"Other": dict(npcs=[55], encounters=[22], aliases=["Other"])})
        chosen = dict(priority=["Judgement", "Seal of Fury"], reserve=True)
        band = dict(seconds=40, mobs=1, event=dict(choice=chosen, faults=[]), choice=chosen)
        plans = dict(plans=dict(sustain=dict(spend=10), survival=chosen), openings={})
        with (patch.object(rd.event_objectives, "event_band_plans", return_value=plans),
              patch.object(rd.seal_events, "history_grids", return_value={})):
            complete = rd.complete_profiles(data, SimpleNamespace(char={"LEVEL": 52}, spells={}), sessions={},
                                            cumulative=dict(bands={"Single boss": band}, mana_value=1))
        boss = complete["profiles"]["Other"]
        self.assertEqual(boss["npcs"], [55])
        self.assertEqual(boss["encounters"], [22])
        self.assertEqual(boss["priority"], complete["profiles"]["Single boss"]["priority"])
        self.assertTrue(boss["reserve"])
        self.assertFalse(boss["pulls"])
        self.assertNotIn("Other", complete["encounter_plans"])

    def test_part_mana_is_played_only_for_a_profile_of_the_newest_run(self):
        """These fights were 13% of a build, and nothing read them when the newest run gave no profile."""
        from types import SimpleNamespace
        from unittest.mock import patch
        pull = dict(duration=20., policy=dict(issues=[]))
        data = dict(profiles={"2-4 attackers": dict(pulls=[pull, pull]), "Kolk": dict(pulls=[pull])}, level=52,
                    combat_levels=[52], zone="Zone", boss_identities={})
        chosen = dict(priority=["Judgement"], reserve=True)
        plans = dict(plans=dict(sustain=dict(spend=10), survival=chosen), openings={25: dict(speed=chosen)})
        with patch.object(rd.event_objectives, "event_band_plans", return_value=plans) as play:
            found = rd._band_plans(data, SimpleNamespace(char={"LEVEL": 52}), {}, None, dict(data["profiles"]))
        self.assertEqual({c.args[2]: c.kwargs["openings"] for c in play.call_args_list},
                         {"1 attacker": False, "Single boss": False, "2-4 attackers": True, "5+ attackers": False})
        self.assertEqual(found[2], {"2-4 attackers": plans["openings"]})

    def test_a_close_aura_comparison_keeps_the_installed_aura_of_its_pull_size(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        ret, dev = rd.live_encounters.RETRIBUTION, rd.live_encounters.DEVOTION
        sizes = ("1 attacker", "2-4 attackers", "5+ attackers", "Single boss")
        chosen = dict(priority=["Judgement"], reserve=False)
        plans = dict(plans=dict(sustain=dict(spend=10), survival=chosen), openings={})

        def advised(sure, installed):
            aura = dict(pick=dev, sure=sure, swapped={}, swap_seconds=9.)
            bands = {size: dict(seconds=40, mobs=1, choice=chosen,
                                event=dict(choice=chosen, faults=[], aura=dict(aura))) for size in sizes}
            result = dict(profiles={}, level=52, combat_levels=[52], zone="Zone", boss_identities={})
            with (patch.object(rd.event_objectives, "event_band_plans", return_value=plans),
                  patch.object(rd.seal_events, "history_grids", return_value={}),
                  patch.object(rd.seal_events, "single_target", return_value=({}, {})),
                  patch.object(rd.seal_events, "boss_opener", return_value=None)):
                profiles = rd.complete_profiles(
                    result, SimpleNamespace(char={"LEVEL": 52}, spells={ret: {}, dev: {}}), sessions={},
                    cumulative=dict(bands=bands, mana_value=1), installed=installed)["profiles"]
            return [(profiles[size]["aura"], profiles[size].get("aura_swap")) for size in sizes]

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "RotationData.lua"
            shown = [dict(label=size, aura=aura) for size, aura in ((sizes[0], ret), (sizes[1], dev), (sizes[3], ret))]
            path.write_text(table_file("FPLRotationData", "test", dict(profiles=shown)), encoding="utf-8")
            # Two sizes showed the other aura and keep it, with no change in combat; the others take the pick.
            self.assertEqual(advised(False, path), [(ret, None), (dev, 9.), (dev, 9.), (ret, None)])
            self.assertEqual(advised(True, path), [(dev, 9.)] * 4)
            self.assertEqual(advised(False, Path(folder) / "missing.lua"), [(dev, 9.)] * 4)

    def test_projected_sheet_keeps_the_deficit_and_temporary_spell_power(self):
        cond = dict(max_mana=1600, start_mana=300, spell_power=92)
        original = dict(MANA=1500, SP=80)
        change = report.replay.projected_resources
        self.assertEqual(change(cond, dict(MANA=1700, SP=90), original),
                         dict(max_mana=1800, start_mana=500, spell_power=102))
        self.assertEqual(change(cond, dict(MANA=1100, SP=80), original)["start_mana"], 0)
        self.assertEqual(cond["start_mana"], 300)

    def test_inconsistent_cumulative_order_cannot_replace_the_installed_table(self):
        result = dict(cumulative=dict(bands={"5+ attackers": dict(faults=["dropping Consecration lowers damage"])}))
        with self.assertRaisesRegex(ValueError, r"consistency check failed for 5\+ attackers.*Consecration"):
            rd.addon_data(result, {}, {})

    def test_spacing_trials_hold_the_priority_fixed(self):
        from test_pull_sim import setup, mobs, ps
        row = dict(setup=setup(), encounter=ps.Encounter(mobs=mobs(), max_seconds=3),
                   start=ps.Start(mana=800), casts=[])
        for delay in (0., .25, .5):
            result = er.play(row, 2, 0, ((ps.JUDGE, ps.SHIELD), False), spacing=delay)
            self.assertEqual(result["casts"][:2], [(0, ps.JUDGE), (delay, ps.SHIELD)])

    def test_spacing_holdout_selects_both_orders_without_test_pull(self):
        def score(value):
            return dict(threat=value, damage=1, taken=10, survival=None, lowest=None, issues=[])
        before = {"first": [score(99), score(1)], "second": [score(2), score(10)]}
        after = {"first": [score(100), score(20)], "second": [score(3), score(10)]}
        held = er.holdouts(before, after)
        self.assertEqual(held[0]["base"]["threat"], 3)
        self.assertEqual(held[0]["fitted"]["threat"], 100)
        after["second"][0]["issues"].append("missed utility")
        self.assertIsNone(er.holdouts(before, after)[0])
        self.assertEqual(er.holdouts({"only": [score(9)]}), [None])

    def test_utility_gcd_and_cost_are_protected(self):
        from test_pull_sim import setup, mobs, ps
        from dataclasses import replace
        sheet = setup()
        sheet = replace(sheet, spells={**sheet.spells, "Cleanse": ps.Spell(cost=90, gcd=0)})
        row = dict(setup=sheet, encounter=ps.Encounter(mobs=mobs(), max_seconds=4),
                   start=ps.Start(mana=225), casts=[(1, "Cleanse", None)])
        row = er.utility_timing(row, {"Cleanse": dict(gcd=1.5)})
        result = er.play(row, 2, 0, ((ps.SHIELD,), False))
        self.assertEqual(result["casts"], [(1, "Cleanse"), (2.5, ps.SHIELD)])
        self.assertFalse(result["issues"])

    def test_same_instant_off_gcd_utility_gets_its_mana_before_the_priority(self):
        from dataclasses import replace
        from test_pull_sim import setup, mobs, ps
        sheet = setup(char=dict(MP5=0), spirit_mps=0)
        sheet = replace(sheet, spells={**sheet.spells, "Utility": ps.Spell(cost=15, gcd=0)})
        row = dict(setup=sheet, encounter=ps.Encounter(mobs=mobs(swing_times=()), max_seconds=1),
                   start=ps.Start(mana=65), casts=[(0., "Utility", None)])
        for mana, expected in ((65, [(0., "Utility")]), (80, [(0., ps.JUDGE), (0., "Utility")])):
            row["start"] = ps.Start(mana=mana)
            result = er.play(row, 2, 0, ((ps.JUDGE,), False))
            self.assertFalse(result["issues"])
            self.assertEqual(result["casts"], expected)

    def test_fixed_spell_can_start_at_the_exact_end_of_a_hasted_global_cooldown(self):
        from dataclasses import replace
        from test_pull_sim import setup, mobs, ps
        sheet = setup(char=dict(SPEED=2.2/1.15, W_SPEED=2.2))
        sheet = replace(sheet, spells={**sheet.spells, "Cleanse": ps.Spell(cost=20)})
        row = dict(setup=sheet, encounter=ps.Encounter(mobs=mobs(), max_seconds=3), start=ps.Start(mana=400))
        for when, first in [(1.5/1.15, ps.SHIELD), (1.5/1.15 - .001, "Cleanse")]:
            result = er.play(dict(row, casts=[(when, "Cleanse", None)]), 2, 0, ((ps.SHIELD,), False))
            self.assertFalse(result["issues"])
            self.assertEqual(result["casts"][0][1], first)
            self.assertIn((when, "Cleanse"), result["casts"])

    def test_heals_after_enemy_death_are_replayed_through_exit(self):
        from test_pull_sim import setup, mobs, ps
        from dataclasses import replace
        sheet = setup()
        sheet = replace(sheet, spells={**sheet.spells, "Holy Light": ps.Spell(cost=100, gcd=0)})
        row = dict(setup=sheet, encounter=ps.Encounter(mobs=mobs(leave=1), max_seconds=4),
                   start=ps.Start(mana=300), casts=[(2.2, "Holy Light", None)])
        row = er.utility_timing(row, {"Holy Light": dict(gcd=1.5, cast_time=2.2)})
        for key in (None, ((ps.SHIELD,), False)):
            result = er.play(row, 2, 0, key)
            self.assertEqual(result["casts"], [(2.2, "Holy Light")])
            self.assertFalse(result["issues"])

    def test_opening_payment_at_zero_preserves_full_spirit_delay(self):
        carry = dict(last_casts={}, cooldowns={}, gcd=0, auras=[])
        trace = dict(length=5, targets={}, carry_in=carry, mana_changes=[], incoming=[], melee=[])
        for last, delay in ((None, 0), (-6, 0), (-2, 3), (0, 5)):
            carry["last_spend"] = last
            settings, _, _ = rr.opening(trace, .1)
            self.assertEqual(settings["initial_spirit_delay"], delay)

    def test_carried_judgement_requires_the_same_single_target(self):
        enemy = dict(first=0, last=5, death=None, health=[])
        carry = dict(last_casts={}, cooldowns={}, gcd=0, last_spend=None, auras=[
            dict(name="Judgement of Wisdom", target="old", remaining=35),
            dict(name="Judgement of the Crusader", target="current", remaining=25),
            dict(name="Judgement of the Crusader", target="old", remaining=31),
            dict(name="Holy Shield", target="player", remaining=4)])
        trace = dict(length=5, targets={"current":enemy}, carry_in=carry, mana_changes=[], incoming=[], melee=[])
        settings, _, _ = rr.opening(trace, .1)
        self.assertEqual(settings["initial_crusader_remaining"], 25)
        self.assertEqual(settings["initial_wisdom_remaining"], 0)
        self.assertEqual(settings["initial_shield_remaining"], 4)
        trace["targets"]["old"] = enemy
        settings, _, _ = rr.opening(trace, .1)
        self.assertEqual(settings["initial_crusader_remaining"], 0)
        self.assertEqual(settings["initial_wisdom_remaining"], 0)

    def test_pull_haste_resolves_default_gcd_for_eligible_spells(self):
        rank = "Consecration (Rank 1)"
        base = {rank: rr.Action(10, 8, family=rr.GROUND), rr.STRIKE: rr.Action(10, 8)}
        actions = rr.pull_actions(base, 1.15)
        rules = rr.RotationRules(100, actions)
        result = rr.replay(rules, 1.4, 100, [(0, rank), (1.5/1.15, rr.STRIKE)])
        self.assertFalse(result.issues)
        self.assertEqual(result.casts, ((0, rank), (1.5 / 1.15, rr.STRIKE)))
        self.assertEqual(actions[rr.STRIKE], base[rr.STRIKE])
        self.assertEqual(rr.pull_actions(base, None), base)

    def test_pull_haste_applies_to_the_previous_spell_including_lower_ranks(self):
        rank = "Consecration (Rank 1)"
        base = {n: rr.Action(cost=0, gcd=1.5, cooldown=8) for n in
                (rr.GROUND, rr.SHIELD, rr.STRIKE, rr.FURY, rr.CRUSADER, rr.WISDOM, "Righteous Fury",
                 "Blessing of Kings")}
        base[rank] = rr.Action(cost=0, gcd=1.5, family=rr.GROUND, cooldown=8)
        base[rr.HAMMER] = rr.Action(cost=0, gcd=1, cast_time=0.87)
        base[rr.JUDGE] = rr.Action(cost=0, gcd=False)
        actions = rr.pull_actions(base, 1.15)
        for name in (rank, rr.GROUND, rr.SHIELD, rr.FURY, rr.CRUSADER, rr.WISDOM, "Righteous Fury",
                     "Blessing of Kings"):
            self.assertAlmostEqual(actions[name].gcd, 1.5 / 1.15)
            self.assertEqual(actions[name].cooldown, 8)
        for name in (rr.STRIKE, rr.HAMMER, rr.JUDGE):
            self.assertEqual(actions[name], base[name])
        for haste in (None, 1, 1.2):
            self.assertEqual(rr.pull_actions(base, haste), base)
        rules = rr.RotationRules(max_mana=100, actions=actions)
        result = rr.replay(rules, 4, 100, [(0, rank), (1.31, rr.STRIKE), (2.62, rr.SHIELD)])
        self.assertEqual(result.issues, ((2.62, rr.SHIELD, "global cooldown"),))

    def test_objective_priorities_trade_damage_for_mana(self):
        from pipeline import live_encounters as le
        plain = dict(priority=[rr.STRIKE], dps=100., spend=10., taken=0., reserve=False)
        full = dict(plain, priority=[rr.STRIKE, rr.GROUND], dps=106., spend=90.)
        plans = le.objective_choice([full, plain], fixed=True)
        self.assertIs(plans["speed"], full)
        self.assertIs(plans["sustain"], plain)

    def test_sustain_compares_lower_ranks_in_damage_units(self):
        from pipeline import live_encounters as le
        rank = "Consecration (Rank 1)"
        full = dict(priority=[rr.GROUND, rank], dps=42., spend=80., taken=0., reserve=False, seconds=6, threat=84.)
        low = dict(full, priority=[rank], dps=40., spend=30.)
        plans = le.objective_choice([full, low], fixed=True)
        self.assertIs(plans["speed"], full)
        self.assertIs(plans["sustain"], low)
        self.assertEqual(le.plan_entry(low)["ground_rank"], 1)

    def test_enemy_history_is_character_zone_and_capacity_specific(self):
        row = dict(zone="BFD", cap=2000, mana=1500, end=1000, damage=45,
                   enemies=[dict(name="Ghamoo-ra", id=4887, life=30)])
        rows = [row, row, row, dict(row, cap=700), dict(row, zone="Other"), dict(row, enemies=row["enemies"]*2)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            path.write_text(json.dumps(dict(version=3, guid="A", sessions={"one": dict(rows=rows)})))
            self.assertEqual(rd.enemy_history(path, "B", 2000), {})
            history = rd.enemy_history(path, "A", 2000)
            self.assertEqual(list(history), ["BFD"])
            self.assertEqual(history["BFD"][4887]["samples"], 3)
            self.assertEqual(history["BFD"][4887]["fraction"], .25)

    def test_opener_uses_isolated_lifetime_only_for_one_known_boss(self):
        profile = dict(npcs=[6243], pulls=[dict(duration=101), dict(duration=29)])
        enemies = {6243: dict(seconds=26), 4887: dict(seconds=35)}
        self.assertEqual(rd.opener_seconds(profile, enemies, 45), 26)
        self.assertEqual(rd.opener_seconds(profile, {}, 45), 45)
        self.assertEqual(rd.opener_seconds(dict(profile, npcs=[6243, 4887]), enemies, 45), 45)
        self.assertEqual(rd.opener_seconds(dict(pulls=[]), enemies, 45), 45)

    def test_boss_forecasts_use_only_kills_that_end_the_pull(self):
        end = dict(kill=True, t_end=20)
        native = dict(n_attackers=1, t_end=20.5, _boss_encounters=[end])
        self.assertIsNone(report.boss_sample_exclusion(native))
        self.assertIsNone(report.boss_sample_exclusion(dict(n_attackers=4)))
        for change in [dict(n_attackers=2), dict(t_end=20.501), dict(t_end=19),
                       dict(_boss_encounters=[end, end]), dict(_boss_encounters=[dict(kill=False)]),
                       dict(_boss_encounters=[dict(kill=True)])]:
            self.assertTrue(report.boss_sample_exclusion(dict(native, **change)))
        def row(seconds, spend, reason=None):
            return dict(duration=seconds, start_mana=500, policy=dict(ending_mana=500-spend, issues=[]),
                        boss_exclusion=reason)
        boss = dict(priority=[], reserve=False, pulls=[row(20, 100), row(26, 140), row(101, 400, "Boss with adds")])
        result = dict(zone="Test", level=48, combat_levels=[48], snapshot=1, profiles={"Boss":boss})
        self.assertEqual(rd.encounter_durations(result), {"Boss":23})
        self.assertEqual(rd.opener_seconds(boss, {}, 45), 45)  # The opener uses the cumulative band.
        table = rd.addon_data(result, dict(character=dict(guid="player")), {})
        entry = table["profiles"][0]
        self.assertEqual((entry["seconds"], entry["spend"], entry["pulls"]), (23, 120, 3))
        boss["pulls"] = boss["pulls"][2:]
        self.assertEqual(rd.opener_seconds(boss, {}, 45), 45)
        self.assertNotIn("spend", rd.addon_data(result, dict(character=dict(guid="player")), {})["profiles"][0])

    def test_boss_identity_excludes_adds(self):
        native = dict(_boss_encounters=[dict(name="Geilhast", encounter_id=2914)],
                      attackers={"boss": dict(name="Gelihast", npc_id=6243),
                                 "add": dict(name="Blindlight Muckdweller", npc_id=4819)})
        self.assertEqual(report.boss_identity("Geilhast", [(None, native)]),
                         dict(encounters=[2914], npcs=[6243], aliases=["Geilhast", "Gelihast"]))

    def test_addon_data_names_profiles_and_their_timers(self):
        result = dict(zone="Zul'Farrak", level=48, snapshot=22, combat_levels=[47], profiles={
            "Gahz'rilla": dict(priority=[rr.CRUSADER, rr.JUDGE, rr.FURY], reserve=False, pulls=[{}]),
            "5+ attackers": dict(priority=[rr.JUDGE, rr.GROUND, "Consecration (Rank 1)", rr.SHIELD], reserve=True,
                                 pulls=[{}, {}])})
        spells = {rr.CRUSADER: dict(spell_id=1, cooldown=None, gcd=1.5, duration=30, judgement_duration=40),
                  rr.JUDGE: dict(spell_id=2, cooldown=8, gcd=0, duration=None),
                  rr.FURY: dict(spell_id=3, cooldown=None, gcd=1.5, duration=None),
                  rr.GROUND: dict(spell_id=4, cooldown=8, gcd=1.5, duration=None),
                  rr.SHIELD: dict(spell_id=5, cooldown=10, gcd=1.5, duration=10)}
        consts = dict(character=dict(guid="Player-1"))
        table = rd.addon_data(result, consts, spells)
        boss, pack = table["profiles"]
        self.assertEqual((boss["kind"], boss["pulls"]), ("boss", 1))
        self.assertEqual((pack["min"], pack["max"], pack["reserve_shield"]), (5, 99, True))
        self.assertEqual(pack["priority"], [rr.JUDGE, rr.GROUND, rr.SHIELD])
        self.assertEqual(pack["lower_ranks"], ["Consecration (Rank 1)"])
        self.assertFalse(table["spells"][rr.JUDGE]["gcd"])
        self.assertEqual(table["spells"][rr.FURY]["duration"], 30)
        self.assertEqual(table["spells"][rr.GROUND]["duration"], 8)
        self.assertEqual(table["spells"][rr.CRUSADER]["judgement_duration"], 40)
        self.assertEqual((table["guid"], table["level"], table["snapshot_id"]), ("Player-1", 48, 22))
        self.assertEqual(table["known"], sorted(spells))
        self.assertEqual(table["rank_levels"][rr.SHIELD][2], 50)
        self.assertEqual(table["rank_levels"]["Hammer of Justice"][3], 54)
        self.assertIn("FPLRotationData", "FPLRotationData = " + lua(table))
        del spells[rr.SHIELD]
        with self.assertRaisesRegex(ValueError, "spellbook has no Holy Shield"):
            rd.addon_data(result, consts, spells)

    def test_addon_data_carries_exorcisms_place_and_rule(self):
        result = dict(zone="Zul'Farrak", level=48, snapshot=22, combat_levels=[47], profiles={
            "1 attacker": dict(priority=[rr.JUDGE], reserve=False, pulls=[], exorcism="early",
                                aura="Devotion Aura")})
        spells = {rr.JUDGE: dict(spell_id=2, cooldown=8, gcd=0, duration=None),
                  pull_rules.EXORCISM: dict(spell_id=10312, cooldown=15, gcd=1.5, duration=None, mana_cost=212)}
        table = rd.addon_data(result, dict(character=dict(guid="Player-1")), spells)
        self.assertEqual(table["profiles"][0]["exorcism"], "early")
        self.assertEqual(table["profiles"][0]["aura"], "Devotion Aura")
        self.assertEqual(table["spells"][pull_rules.EXORCISM], dict(spell_id=10312, cooldown=15, gcd=True, cost=212))

    def test_addon_data_carries_holy_wraths_place_and_rule(self):
        result = dict(zone="Maraudon", level=51, snapshot=218, combat_levels=[50], profiles={
            "2-4 attackers": dict(priority=[rr.JUDGE], reserve=False, pulls=[], holy_wrath="last")})
        spells = {rr.JUDGE: dict(spell_id=2, cooldown=8, gcd=0, duration=None),
                  pull_rules.HOLY_WRATH: dict(spell_id=2812, cooldown=60, gcd=1.5, duration=None, mana_cost=580)}
        table = rd.addon_data(result, dict(character=dict(guid="Player-1")), spells)
        self.assertEqual(table["profiles"][0]["holy_wrath"], "last")
        self.assertEqual(table["spells"][pull_rules.HOLY_WRATH], dict(spell_id=2812, cooldown=60, gcd=True, cost=580))

    def test_addon_data_carries_holy_wrath_before_the_pull_with_or_without_a_place(self):
        result = dict(zone="Maraudon", level=51, snapshot=218, combat_levels=[50], profiles={
            "2-4 attackers": dict(priority=[rr.JUDGE], reserve=False, pulls=[], holy_wrath_before=True),
            "5+ attackers": dict(priority=[rr.JUDGE], reserve=False, pulls=[], holy_wrath="early",
                                 holy_wrath_before=True)})
        spells = {rr.JUDGE: dict(spell_id=2, cooldown=8, gcd=0, duration=None),
                  pull_rules.HOLY_WRATH: dict(spell_id=2812, cooldown=60, gcd=1.5, duration=None, mana_cost=580)}
        table = rd.addon_data(result, dict(character=dict(guid="Player-1")), spells)
        by = {p["label"]: p for p in table["profiles"]}
        self.assertTrue(by["2-4 attackers"]["holy_wrath_before"])
        self.assertNotIn("holy_wrath", by["2-4 attackers"])
        self.assertEqual((by["5+ attackers"]["holy_wrath"], by["5+ attackers"]["holy_wrath_before"]), ("early", True))
        self.assertIn(pull_rules.HOLY_WRATH, table["spells"])

    def test_execute_and_consecration_use_observed_target_lifetimes(self):
        target = dict(first=0, last=3, death=3, health=[dict(t=2, hp=10, max_hp=100)])
        trace = dict(length=4, targets={"a": target, "b": {**target, "first": 1, "last": 4, "death": None,
                                                         "health": []}},
                     casts=[dict(t=0, name=rr.GROUND)], carry_in=dict(last_casts={}),
                     damage=[dict(t=1.025, name=rr.GROUND, target="a"), dict(t=2.03, name=rr.GROUND, target="b")])
        counts, execute = rr.opportunities(trace)
        self.assertEqual(counts, [(0, 1), (1, 2), (3.001, 1), (4, 0)])
        self.assertEqual(execute, [(2, 3.001)])
        coverage = rr.ground_coverage([trace])
        self.assertEqual(coverage["seen"], [2, 0])
        self.assertLess(coverage["fraction"][0], 1)

    def test_action_scores_reproduce_the_gear_models_per_cast_coefficients(self):
        data = inputs_file()
        encounter = dict(N_MOBS=3, CONS_UPTIME=0.75)
        spells = {rr.SHIELD: {}, rr.CRUSADER: {"tooltip": "increasing Holy damage taken by up to 127"}}
        fields, direct, evidence = rr.calibrate(m, data, encounter, spells)
        inputs = report.gear.model_modes.merged(m, data, "buff_independent")[0]
        run = m.model(c=inputs["CHAR"], t=inputs["TALENTS"], f=inputs["FIGHT"], a=inputs["ASSUMPTIONS"],
                      MANA_LIMITED=False, only_stamina_weight=True, **encounter)
        self.assertAlmostEqual(direct[rr.STRIKE][0], run["parts"]["holy_strike"] * inputs["ASSUMPTIONS"]["HSTRIKE_CD"])
        self.assertAlmostEqual(fields["consecration_primary_threat_per_tick"] * 3 * 0.75, run["parts"]["consecration"])
        self.assertTrue(0 < evidence["conditional_block"] < 1)
        self.assertGreater(fields["shield_prevention_per_proc"], 0)

    def test_snapshot_matching_requires_both_whole_snapshots_in_one_save(self):
        def snap(i):
            return dict(id=i, hash=str(i), complete=True, header=dict(guid="A"))

        with tempfile.TemporaryDirectory() as directory:
            files = {}
            for bad in [dict(slim=True), dict(header=dict(guid="B")), dict(hash="other"), dict(complete=False)]:
                path = Path(directory) / str(len(files))
                path.touch()
                files[path] = dict(snapshots=[snap(1), {**snap(2), **bad}])
            second = Path(directory) / "second"
            second.touch()
            files[second] = dict(snapshots=[snap(2)])
            wanted = [snap(1), snap(2)]
            self.assertIsNone(local_data.matching_save(files, wanted, "A", files.get))
            files[second] = dict(snapshots=wanted)
            self.assertIs(local_data.matching_save(files, wanted, "A", files.get), files[second])

    def test_real_zulfarrak_rotation_comparison_when_local_exports_exist(self):
        current = locations.INPUTS / "fpl_rotation_level48_zulfarrak.json"
        reference = locations.INPUTS / "fpl_inputs_zulfarrak_2026-12-09.json"
        c = fpl_common.load_constants()
        if not (current.is_file() and reference.is_file()):
            self.skipTest("Local Zul'Farrak exports required")
        with current.open(encoding="utf-8") as fp, reference.open(encoding="utf-8") as other:
            data, ref = json.load(fp), json.load(other)
        wanted = [data["snapshot"], ref["snapshot"]]
        db = local_data.matching_save(local_data.recording_paths(c), wanted, c["character"]["guid"],
                                      report.gear.fpl_sv.load_sv)
        if db is None:
            self.skipTest("No local save has both complete Zul'Farrak snapshots with matching hashes and character")
        result = report.analyze(data, db, c, None, ref)
        profiles = result["profiles"]
        self.assertEqual({name: len(p["pulls"]) for name, p in profiles.items()},
                         {"Gahz'rilla": 1, "1 attacker": 2, "2-4 attackers": 4, "5+ attackers": 9})
        # Two Scarabs with the neutral reaction flag attacked during pull 57.
        large = profiles["5+ attackers"]["pulls"]
        self.assertIn(57, [row["index"] for row in large])
        def casts(rows, name):
            return sum(1 for row in rows for _, cast in row["actual"]["casts"]
                       if cast == name or name == rr.GROUND and cast.startswith(name + " (Rank "))
        self.assertEqual(casts(large, rr.GROUND), 37)
        boss = profiles["Gahz'rilla"]["pulls"][0]
        self.assertEqual(casts([boss], rr.JUDGE), 4)
        for profile in profiles.values():
            for row in profile["pulls"]:
                self.assertFalse(row["search"]["issues"])
                for event in row["fixed"]:
                    self.assertIn(event, row["search"]["casts"])
        self.assertIn("held-out", report.describe(result))
