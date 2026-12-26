"""The live gear table and item comparisons use the same measured stat responses."""
from dataclasses import replace
import math
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import score_tables
from model import encounter_scores
from model import event_weights
from model import item_lines
from model import forever_prot_weights_model as model
from pipeline import gear_trials
from model import model_modes
from model import pull_sim as ps
from test_pull_sim import mobs, setup


def inputs():
    survival = dict(Stamina=1, Armor=.04, swings=40, spells=20)
    threat = dict(Stamina=0, Armor=.01, swings=0, spells=0)
    return dict(CHAR=dict(RES_FIRE=100), FIGHT=dict(MOB_LVL=50, MAG_FIRE=.5),
                ASSUMPTIONS=dict(LAM=2), event_weights=dict(survival=survival, threat=threat))


class OutcomeChanges(unittest.TestCase):
    def test_resistance_curve_eye_and_missing_measurements(self):
        d = inputs()
        d["ASSUMPTIONS"]["MURLOC_SHARE"] = .25
        d["event_weights"].update(outcomes={"spells": [0, 0, -100, 0], "swings": [0, 0, -50, 0],
                                            item_lines.EYE_HIT: [2, 1, 0, 0]},
                                  outcome_curves={"Hit (1%)": [(0, 0, 0, 0, 0), (2, 4, 2, 0, 6)]})
        changes = {"all": {"Fire resistance": 20, "Hit (1%)": 1, "Cursed Murloc Eye": 1},
                   "partial": {"Hit (1%)": 1, "missing": 1}}
        result = event_weights.outcomes(model, d, changes)
        self.assertEqual(set(result), {"all"})
        threat, damage, taken, spent = result["all"]
        self.assertEqual((threat, damage, spent), (9, 4.5, 3))
        before = model.resist_mean(100, 50)
        self.assertAlmostEqual(taken, -50 * (model.resist_mean(120, 50) - before) / (1 - before))

    def test_weapon_and_bare_hands_add_to_stat_changes(self):
        d = inputs()
        char = d["CHAR"]
        char.update(W_MIN=40, W_MAX=60, SPEED=2)
        d["event_weights"].update(outcomes={"Stamina": [0, 0, -1, 0], "bare_hands": [-9, -8, 0, -4]},
                                  weapon_outcomes=dict(damage=[(0, 0, 0, 0, 0), (1, 2, 1, 0, 0)],
                                                       speed=[(0, 0, 0, 0, 0), (1, 0, 0, 0, 2)]))
        sheets = {1: dict(char, W_MIN=120, W_MAX=180, SPEED=4), 2: dict(char, UNARMED=True)}
        result = event_weights.outcomes(model, d, {k: {"Stamina": 2} for k in sheets}, sheets)
        self.assertEqual(result[2], [-9, -8, -2, -4])
        for got, expected in zip(result[1], [2 * math.log(1.5), math.log(1.5), -2, 2 * math.log(2)]):
            self.assertAlmostEqual(got, expected)


class Prices(unittest.TestCase):
    def test_only_unfinished_encounters_fall_back_to_cumulative_analytical_scores(self):
        from types import SimpleNamespace
        ch = SimpleNamespace(char=dict(LEVEL=52))
        selected = {"1 attacker": dict(faults=[], choice={})}
        live = gear_trials.live_encounters
        with patch.object(live, "rotation_orders", return_value=dict(mana_value=1)), \
                patch.object(live, "orders", return_value=({}, selected)), \
                patch.object(live, "finite_setup", return_value=({"start": 1.}, {}, {})), \
                patch.object(gear_trials, "pack_blocks", return_value={}), \
                patch.object(gear_trials, "stat_weights") as measure:
            measure.side_effect = ValueError("Unfinished encounter at 300s. Cannot rank partial damage.")
            self.assertEqual(gear_trials.pack_measurements(ch, {})["weights"], {})
            measure.side_effect = ValueError("broken data")
            with self.assertRaisesRegex(ValueError, "broken data"):
                gear_trials.pack_measurements(ch, {})

    def test_large_pulls_play_more_runs_than_the_other_bands(self):
        """One draw of 40 runs left the values for 5 or more attackers up to twice as large as another."""
        from types import SimpleNamespace
        bands = {b: dict(faults=[], choice={}) for b in ("1 attacker", "2-4 attackers", "5+ attackers")}
        live = gear_trials.live_encounters
        with patch.object(live, "rotation_orders", return_value=dict(mana_value=1)), \
                patch.object(live, "orders", return_value=({}, bands)), \
                patch.object(live, "finite_setup", return_value=({"start": 1.}, {}, {})), \
                patch.object(gear_trials, "pack_blocks", return_value={}), \
                patch.object(gear_trials, "stat_weights", return_value=None) as measure:
            gear_trials.pack_measurements(SimpleNamespace(char=dict(LEVEL=52)), {})
        self.assertEqual({c.kwargs["band"]: c.kwargs["runs"] for c in measure.call_args_list},
                         {"1 attacker": 40, "2-4 attackers": 40, "5+ attackers": 80})

    def test_no_spell_sample_does_not_inherit_another_boss_school(self):
        d = inputs()
        data = dict(CHAR={}, _event_weights=d["event_weights"])
        with patch.object(model_modes, "merged", return_value=(d, None, None)):
            profile = encounter_scores.encounter_inputs(model, data, {})
        self.assertEqual(event_weights.prices(model, profile)[0]["Fire resistance"], 0)

    def test_missing_pack_uses_the_history_without_a_boss_use(self):
        history = dict(fight=dict(MOB_LVL=49, N_MOBS=1), samples=[(.75, 15)])
        groups = [("Boss", [1]), ("5+ attackers", [2])]
        complete = score_tables._complete_groups(groups, {"1 attacker": history, "5+ attackers": history})
        self.assertEqual(complete, [*groups, ("1 attacker", [])])
        fight, _, samples = score_tables._profile_fight("1 attacker", [], {}, {}, {}, history, None, "Alcaz")
        self.assertEqual(samples, history["samples"])
        self.assertEqual((fight["ZONE"], fight["BOSS_PROFILE"], fight["MOB_LVL"]), ("Alcaz", 0, 49))

    def test_hit_cap_has_different_gain_and_loss_values(self):
        d = inputs()
        d["event_weights"]["curves"] = {"Hit (1%)": [[-2, -1, -3], [-1, -.5, -1], [0, 0, 0]]}
        delta = {k: {"Hit (1%)": v} for k, v in (("up", 2), ("down", -1), ("middle", -1.5))}
        survival = {}
        values = model_modes.swap_values(model, d, [], delta, general=False, survival=survival)
        self.assertEqual(values, dict(up=0, down=-2.5, middle=-4.75))
        self.assertEqual(survival["middle"], -.75)

    def test_steps_cover_both_sides_and_stop_at_the_actual_roster_cap(self):
        sheet = setup(char=dict(LEVEL=52, HIT=5, EXP=0))
        cases = [(1, (sheet, ps.Encounter(mobs=mobs(level=52)), ps.Start(mana=0)))]
        steps = gear_trials.cap_steps(cases, "HIT")
        self.assertIn(-1, steps)
        self.assertEqual((steps[0], steps[-1]), (-5, 0))
        self.assertEqual(gear_trials.cap_steps(cases, "EXP")[0], 0)

    def test_stat_only_item_uses_the_event_price_without_rate_calculation(self):
        d = inputs()
        survival = {}
        with patch.object(model, "model", side_effect=AssertionError("unexpected rate evaluation")):
            values = model_modes.swap_values(model, d, [], {"ring": dict(Stamina=-1, Armor=100)},
                                             general=False, survival=survival)
        self.assertAlmostEqual(values["ring"], 5)
        self.assertAlmostEqual(survival["ring"], 3)

    def test_mixed_weapon_keeps_its_weapon_sheet_and_only_unmeasured_channels(self):
        d = inputs()
        survival = {}
        def remainder(m, data, pulls, changes, chars, *, general, survival):
            self.assertEqual(changes, {"weapon": {"Enemy armor": -30}})
            self.assertEqual(chars, {"weapon": {"SPEED": 2}})
            survival["weapon"] = 1
            return {"weapon": 3}
        changes = {"weapon": {"Enemy armor": -30, "Stamina": 4}}
        values = event_weights.swaps(model, d, [], changes, {"weapon": {"SPEED": 2}}, survival, remainder)
        self.assertEqual(values["weapon"], 7)
        self.assertEqual(survival["weapon"], 5)

    def test_resistance_applies_only_to_its_school_and_caps_at_five_times_level(self):
        d = inputs()
        total, _ = event_weights.prices(model, d)
        self.assertEqual(total["Nature resistance"], 0)
        self.assertAlmostEqual(total["Fire resistance"], 20 * .5 * .003 / .7)
        values = model_modes.swap_values(model, d, [], {"item": {"Fire resistance": 300}}, general=False)
        self.assertAlmostEqual(values["item"], total["Fire resistance"] * 150)
        d["CHAR"]["RES_FIRE"] = 250
        values = model_modes.swap_values(model, d, [], {"loss": {"Fire resistance": -10}}, general=False)
        self.assertLess(values["loss"], 0)

    def test_different_damage_channels_preserve_timing_and_input(self):
        mob, = mobs(swing=300)
        mob = replace(mob, swing_bases=(300, None), other_hits=((1, 50),))
        cases = [(1, (setup(), ps.Encounter(mobs=(mob,)), ps.Start(mana=100)))]
        def reduced(swings):
            return gear_trials.reduced_hits(cases, swings)[0][1][1].mobs[0]
        self.assertEqual(reduced(True).swing_bases, (270, None))
        self.assertEqual(reduced(True).other_hits, ((1, 50),))
        self.assertEqual(reduced(False).swing_bases, (300, None))
        self.assertEqual(reduced(False).other_hits, ((1, 45),))
        self.assertEqual(mob.other_hits, ((1, 50),))

    def test_changed_sheet_moves_avoidance_with_defense_and_weapon_damage_with_attack_power(self):
        base = setup(char=dict(LEVEL=52, DODGE=5., PARRY=5., BLOCK=5., W_MIN=100., W_MAX=200., SPEED=2.8,
                               W_SPEED=2.8))
        sheet = gear_trials.changed(base, {"DEF": 10, "AP": 14, "BV": 6, "ARMOR": 50}, 2)
        self.assertAlmostEqual(sheet.char["DODGE"], 5.8)
        self.assertAlmostEqual(sheet.char["PARRY"], 5.8)
        self.assertAlmostEqual(sheet.char["BLOCK"], 5.8)
        self.assertAlmostEqual(sheet.char["W_MIN"], 100 + 2 * 14 * 2.8 / 14)
        self.assertAlmostEqual(sheet.char["W_MAX"], 200 + 2 * 14 * 2.8 / 14)
        self.assertEqual(sheet.char["ARMOR"], base.char["ARMOR"] + 100)
        self.assertEqual(sheet.char["DEF"], base.char["DEF"] + 20)
        self.assertEqual(sheet.values["BV_OFFSET"], base.values["BV_OFFSET"] + 12)
        self.assertNotIn("BV", sheet.char)
        self.assertEqual(base.char["DODGE"], 5.)

    def test_changed_sheet_adds_spell_crit_from_intellect_and_direct_spell_crit(self):
        base = setup()
        per = base.values["INT_PER_SPELL_CRIT"]
        self.assertAlmostEqual(gear_trials.changed(base, {"INT": per}, 1).char["HOLY_CRIT"], 1.)
        self.assertAlmostEqual(gear_trials.changed(base, {"SCRIT": 1}, 2).char["HOLY_CRIT"], 2.)

    def test_fixed_length_enemies_leave_at_the_recorded_time_with_health_untracked(self):
        mob, = mobs(hp=1000)
        party = ps.PartyDamage(times=(1.,), totals=(100.,), end=42.5, tail_dps=10.)
        enc = gear_trials.fixed_length(ps.Encounter(mobs=(replace(mob, party=party),)))
        self.assertEqual((enc.mobs[0].hp, enc.mobs[0].leave, enc.mobs[0].party), (None, 42.5, None))
        self.assertEqual(enc.max_seconds, 42.5)



def against(row, step, reference):
    """stat_weights' effects without the other outcomes: survival and threat of row against reference."""
    return (100 * math.log(reference["survival"] / row["survival"]) / step,
            100 * (row["value"] / reference["value"] - 1) / step)


class RetributionAura(unittest.TestCase):
    def test_aura_is_priced_from_its_event_measurement(self):
        d = inputs()
        d["event_weights"]["auras"] = {"Retribution Aura": [2.0, 3.0]}
        survival = {}
        with patch.object(model, "model", side_effect=AssertionError("unexpected rate evaluation")):
            values = model_modes.swap_values(model, d, [], {"ret": {"Retribution Aura": 1}},
                                             general=False, survival=survival)
        self.assertAlmostEqual(values["ret"], 2.0 + 2 * 3.0)
        self.assertAlmostEqual(survival["ret"], 2.0)

    def test_measurement_switches_the_aura_against_the_sheet(self):
        reference = dict(survival=2.0, value=5.0)
        for running, step in ((True, -1.0), (False, 1.0)):
            sheet = setup()
            sheet = replace(sheet, values=dict(sheet.values, RET=running))
            seen = []

            def play(trials):
                seen.extend(case.values["RET"] for _, (case, _, _) in trials)
                return dict(survival=1.0, value=6.0)
            cases = [(1., (sheet, ps.Encounter(mobs=mobs()), ps.Start(mana=0)))]
            survival, threat = gear_trials.retribution_aura(cases, play, reference, 0, against)
            self.assertAlmostEqual(survival, 100 * math.log(2.0) / step)
            self.assertAlmostEqual(threat, 20 / step)
            self.assertEqual(seen, [not running])

    def test_worn_devotion_armor_comes_off_before_the_aura_goes_on(self):
        sheet = setup()
        sheet = replace(sheet, values=dict(sheet.values, RET=False))
        armor = sheet.char["ARMOR"]
        seen = []

        def play(trials):
            (_, (case, _, _)), = trials
            seen.append((case.char["ARMOR"], case.values["RET"]))
            return dict(survival=1.0, value=1.0)
        cases = [(1., (sheet, ps.Encounter(mobs=mobs()), ps.Start(mana=0)))]
        gear_trials.retribution_aura(cases, play, dict(survival=9.0, value=9.0), 505, against)
        self.assertEqual(seen, [(armor - 505, False), (armor - 505, True)])
        self.assertIsNone(gear_trials.retribution_aura(cases, play, dict(survival=1.0, value=1.0), None, against))


class WeaponCurves(unittest.TestCase):
    CHAR = dict(W_MIN=60., W_MAX=100., SPEED=2.0, W_SPEED=2.0, AP=500)

    def test_weapon_change_splits_damage_per_second_from_swing_time(self):
        old, new = dict(min=50, max=90, speed=2.0), dict(min=90, max=150, speed=3.0)
        char = model_modes.weapon_char(self.CHAR, old, new)
        damage, speed = event_weights.weapon_change(self.CHAR, char)
        self.assertAlmostEqual(speed, math.log(1.5))
        sheet = gear_trials.weapon_sheet(replace(setup(), char=dict(self.CHAR)), damage, speed)
        for key in ("SPEED", "W_SPEED"):
            self.assertAlmostEqual(sheet.char[key], char[key], msg=key)
        # The measurement scales both ends alike, so only the mean damage per swing matches the swapped weapon's.
        self.assertAlmostEqual(sheet.char["W_MIN"] + sheet.char["W_MAX"], char["W_MIN"] + char["W_MAX"])

    def test_a_proc_rated_by_the_minute_keeps_its_rate_when_the_swing_time_changes(self):
        """Fiery Weapon procs 6 times a minute (model/item_effects.py); a proc with a chance per hit keeps the chance."""
        effects = [dict(trigger="hit", kind="damage", amount=40., school="Fire", targets=1, ppm=6., text="Fiery Weapon"),
                   dict(trigger="hit", kind="damage", amount=40., school="Fire", targets=1, chance=.1, text="Per hit")]
        case = replace(setup(), char=dict(self.CHAR), item_procs=ps.item_procs(effects, 2.0))
        slower = gear_trials.weapon_sheet(case, speed=math.log(1.5)).item_procs
        self.assertEqual([round(p.chance, 9) for p in slower], [.3, .1])
        self.assertEqual([p.chance for p in ps.item_procs(effects, 3.0)], [.3, .1])
        self.assertEqual(gear_trials.weapon_sheet(case, damage=.3).item_procs, case.item_procs)
        unarmed = gear_trials.bare_sheet(case).item_procs
        self.assertAlmostEqual(unarmed[0].chance, 6 * model_modes.UNARMED["speed"] / 60)

    def test_bare_hands_is_not_a_step_on_the_weapon_curves(self):
        bare = model_modes.weapon_char(self.CHAR, dict(min=50, max=90, speed=2.0), model_modes.UNARMED)
        self.assertIsNone(event_weights.weapon_change(self.CHAR, bare))
        self.assertIsNone(event_weights.weapon_change(self.CHAR, dict(self.CHAR, AP=510)))

    def test_bare_hands_is_priced_from_its_own_measurement(self):
        """Taking the main hand off is one measured change (gear_trials.bare_hands), added to the item's stats."""
        d = inputs()
        d["CHAR"].update(self.CHAR)
        d["event_weights"].update(bare_hands=(-6., -3.), weapon={"damage": [(0, 0, 0), (.3, 1, 1)],
                                                                 "speed": [(0, 0, 0), (.3, 1, 1)]})
        bare = model_modes.weapon_char(d["CHAR"], dict(min=50, max=90, speed=2.0), model_modes.UNARMED)
        survival = {}
        with patch.object(model, "model", side_effect=AssertionError("unexpected rate evaluation")):
            values = model_modes.swap_values(model, d, [], {"sword": {"Stamina": -10}}, {"sword": bare},
                                             general=False, survival=survival)
        self.assertAlmostEqual(survival["sword"], -10 - 6)
        self.assertAlmostEqual(values["sword"], -10 - 6 + 2 * -3)

    def test_bare_sheet_matches_the_gear_models_unarmed_character(self):
        worn = dict(min=50, max=90, speed=2.5)
        char = dict(self.CHAR, W_MIN=50 + 500 / 14 * 2.5, W_MAX=90 + 500 / 14 * 2.5, SPEED=2.5 / 1.1, W_SPEED=2.5)
        expected = model_modes.weapon_char(char, worn, model_modes.UNARMED)
        sheet = gear_trials.bare_sheet(replace(setup(), char=dict(char))).char
        for key in ("W_MIN", "W_MAX", "SPEED", "W_SPEED"):
            self.assertAlmostEqual(sheet[key], expected[key], msg=key)

    def test_stat_weights_removes_only_holy_strike_for_the_unarmed_trial(self):
        from types import SimpleNamespace
        case = replace(setup(), char=dict(setup().char, **self.CHAR))
        trial = (case, ps.Encounter(mobs=mobs()), ps.Start(mana=100))
        row = dict(survival=1, value=1, threat=1, dps=1, taken=1, seconds=1, spend=1)
        choice = dict(priority=[ps.STRIKE, "other"], reserve=42)
        live = gear_trials.live_encounters
        with (patch.object(gear_trials.enemy_lifetimes, "dynamic_case", return_value=trial),
              patch.object(live, "healed", return_value=trial),
              patch.object(live, "measure", side_effect=[row, dict(row, survival=.9), dict(row, dps=.5)]),
              patch.object(gear_trials, "_damage_share", return_value=1),
              patch.object(model, "stat_steps", return_value={"Stamina": ({"HP": 10}, 10)}),
              patch.object(gear_trials, "weapon_curves", return_value=None),
              patch.object(live, "worn_devotion", return_value=0),
              patch.object(gear_trials, "retribution_aura", side_effect=StopIteration)):
            with self.assertRaises(StopIteration):
                gear_trials.stat_weights(SimpleNamespace(model=model), {"shapes": [{}]}, {}, case, choice, 1)
            normal, stamina, bare = live.measure.call_args_list
            self.assertEqual(normal.args[1], ((ps.STRIKE, "other"), 42))
            self.assertEqual(stamina.args[1:], normal.args[1:])
            self.assertEqual(bare.args[1], (("other",), 42))
            self.assertEqual(bare.args[2:], normal.args[2:])

    def test_mana_stats_also_restore_mana_between_pulls(self):
        base = setup()
        steps = model.stat_steps(base.char, {}, base.talents, base.values)
        a, full = base.values, base.char["MANA"]

        def opening(name, amount, mana, rest):
            sheet = gear_trials.changed(base, steps[name][0], amount)
            return gear_trials.rested(ps.Start(mana=mana), base, sheet, rest).item_mana
        self.assertAlmostEqual(opening("MP5", 5, 100, 30), 30)
        # Spirit restores nothing for the first 4.6 s after the last pull's spells.
        self.assertAlmostEqual(opening("Spirit", 10, 100, 24.6), 200 * a["KINGS"] * a["SPI_REGEN"])
        self.assertEqual(opening("Spirit", 10, 100, 4), 0)
        self.assertEqual(opening("Intellect", 10, 100, 30), 0)
        self.assertAlmostEqual(opening("Intellect", 10, full, 30), 10 * a["MANA_PER_INT"] * a["KINGS"])
        for name in ("Stamina", "Armor", "Spell power"):
            self.assertEqual(opening(name, 10, full, 30), 0)
        self.assertEqual(opening("MP5", 5, 100, None), 0)       # the first pull of a visit

    def test_regeneration_in_a_pause_stops_at_a_full_bar(self):
        """You seal or bless on the way to the next pull, so it can open below full after a pause that filled the bar."""
        base = setup()
        steps = model.stat_steps(base.char, {}, base.talents, base.values)
        a, full = base.values, base.char["MANA"]
        always, spirit = gear_trials.regen(base)

        def opening(name, amount, rest, left):
            sheet = gear_trials.changed(base, steps[name][0], amount)
            return gear_trials.rested(ps.Start(mana=.9 * full), base, sheet, rest, left).item_mana
        larger = 10 * a["MANA_PER_INT"] * a["KINGS"]
        for name in ("MP5", "Spirit"):
            self.assertAlmostEqual(opening(name, 5, 10, 0), opening(name, 5, 10, None))      # not full by the pull
            self.assertEqual(opening(name, 5, 600, .9), 0)                                   # full without the item
        self.assertAlmostEqual(opening("Intellect", 10, 600, .9), larger)
        self.assertEqual(opening("Intellect", 10, 10, 0), 0)
        # 10 mana short of full after 20 s: only that much of the item's 40 fits.
        left = 1 - (always * 20 + spirit * (20 - gear_trials.FIVE_SECONDS + gear_trials.SPIRIT_LEAD) + 10) / full
        self.assertAlmostEqual(opening("MP5", 10, 20, left), 10)

    def test_stat_trials_open_with_the_mana_restored_since_the_last_pull(self):
        from types import SimpleNamespace
        case = setup()
        trial = (case, ps.Encounter(mobs=mobs()), ps.Start(mana=100))
        row = dict(survival=1, value=1, threat=1, dps=1, taken=1, seconds=1, spend=1)
        live = gear_trials.live_encounters
        with (patch.object(gear_trials.enemy_lifetimes, "dynamic_case", return_value=trial),
              patch.object(live, "healed", return_value=trial),
              patch.object(live, "measure", side_effect=[row, dict(row, survival=.9), StopIteration]),
              patch.object(gear_trials, "_damage_share", return_value=1),
              patch.object(model, "stat_steps", return_value={"Stamina": ({"HP": 10}, 10), "MP5": ({"MP5": 1}, 5)})):
            with self.assertRaises(StopIteration):
                gear_trials.stat_weights(SimpleNamespace(model=model), {"shapes": [{"rest": 20.}, {"rest": 40.}, {}, {"rest": 900., "left": .9}]},
                                         {}, case, dict(priority=["other"], reserve=42), 1)
            opened = [[start.item_mana for _, (_, _, start) in call.args[0]] for call in live.measure.call_args_list]
        self.assertEqual(opened, [[0, 0, 0, 0], [0, 0, 0, 0], [20, 40, 0, 0]])

    def test_threat_is_priced_by_what_stamina_saves_on_every_pull(self):
        """The 24 shapes also priced threat, so one heavy pull among them moved the threat of every item."""
        from types import SimpleNamespace
        case = setup()
        trial = (case, ps.Encounter(mobs=mobs()), ps.Start(mana=100))
        row = dict(survival=1, value=1, threat=1, dps=1, taken=1, seconds=1, spend=1)
        every = [(2., dict(seconds=10)), (1., dict(seconds=20)), (1., dict(seconds=30))]
        live = gear_trials.live_encounters

        def measure(cases, key, mana_value, runs, seed, paired=False):
            stamina = cases[0][1][0].char["HP"] > case.char["HP"]
            unit = seed == gear_trials.UNIT_SEED
            if unit:
                self.assertEqual((runs, [w for w, _ in cases]), (gear_trials.UNIT_FIGHTS / 3, [2., 1., 1.]))
            # A point saves twice as much on the pulls the stats are measured on as on every pull.
            return dict(row, survival=math.exp(-.1 if unit else -.2)) if stamina else dict(
                row, value=1.1 if cases[0][1][0].char["AP"] > case.char["AP"] else 1.,
                paired_costs=[(w, [1., 1.]) for w, _ in cases])
        with (patch.object(gear_trials.enemy_lifetimes, "dynamic_case", return_value=trial),
              patch.object(live, "healed", side_effect=lambda t: t),
              patch.object(live, "measure", side_effect=measure),
              patch.object(live, "worn_devotion", return_value=0),
              patch.object(gear_trials, "_damage_share", return_value=.5),
              patch.object(gear_trials, "retribution_aura", return_value=None),
              patch.object(gear_trials, "ogre_dominance", return_value=None),
              patch.object(gear_trials, "weapon_curves", return_value=None),
              patch.object(gear_trials, "bare_hands", return_value=None),
              patch.object(gear_trials, "item_rates", return_value={}),
              patch.object(model, "stat_steps", return_value={"Stamina": ({"HP": 10}, 10),
                                                              "Attack power": ({"AP": 1}, 10)})):
            shapes, pulls = (gear_trials.stat_weights(SimpleNamespace(model=model), {"shapes": [{}], "pulls": 3}, {}, case,
                                                      dict(priority=["other"], reserve=0), 1, every=e)
                             for e in (None, every))
        self.assertAlmostEqual(shapes["threat"]["Attack power"], 1. / (.5 * 2))
        self.assertAlmostEqual(pulls["threat"]["Attack power"], 1. / (.5 * 1))
        self.assertEqual(pulls["survival"], shapes["survival"])
        self.assertEqual(pulls["stamina_log_cost"], shapes["stamina_log_cost"])

    def test_costly_pulls_are_drawn_more_often_at_a_lower_weight(self):
        """Drawn by level weight alone, a build held one costly pull more or fewer than the one before, and the values
        of Defense and Block value moved with it."""
        weights, costs = [2.] * 90 + [1.] * 10, [1.] * 90 + [30.] * 10
        drawn = gear_trials.survival_draw(weights, costs, list(range(100)), 48)
        self.assertEqual(len(drawn), 48)
        self.assertGreater(sum(i >= 90 for i, _ in drawn), 25)             # 2.5 by level weight alone
        # The draw stays a fair picture of every pull: the same mean cost and share of weight as all of them.
        total = sum(w * c for w, c in zip(weights, costs)) / sum(weights)
        self.assertAlmostEqual(sum(w * costs[i] for i, w in drawn), total, delta=.05 * total)
        self.assertAlmostEqual(sum(w for i, w in drawn if i >= 90), 10 / 190, delta=.005)
        self.assertAlmostEqual(sum(w for _, w in drawn), 1, delta=.05)
        self.assertEqual([i for i, _ in drawn], sorted(i for i, _ in drawn))        # along the pulls' length

    def test_stats_are_measured_on_the_drawn_pulls(self):
        from types import SimpleNamespace
        case = setup()
        trial = (case, ps.Encounter(mobs=mobs()), ps.Start(mana=100))
        row = dict(survival=1, value=1, threat=1, dps=1, taken=1, seconds=1, spend=1)
        live = gear_trials.live_encounters
        every = [(1., dict(seconds=10, rest=20.)), (1., dict(seconds=20, rest=40.))]
        costs = [(1., [1., 1.]), (1., [3., 3.])]
        steps = {"Stamina": ({"HP": 10}, 10), "MP5": ({"MP5": 1}, 5), "Defense": ({"DEF": 1}, 5),
                 "Armor": ({"ARMOR": 1}, 100)}
        with (patch.object(gear_trials.enemy_lifetimes, "dynamic_case", return_value=trial),
              patch.object(live, "healed", return_value=trial),
              patch.object(live, "measure", side_effect=[
                  dict(row, paired_costs=costs), dict(row, survival=.9, paired_costs=costs),
                  row, dict(row, survival=.9), row, row, row, StopIteration]),
              patch.object(gear_trials, "weapon_curves", side_effect=StopIteration),
              patch.object(live, "worn_devotion", return_value=0),
              patch.object(model, "stat_steps", return_value=steps)):
            with self.assertRaises(StopIteration):
                gear_trials.stat_weights(SimpleNamespace(model=model), {"shapes": [{}] * 24, "pulls": 2}, {}, case,
                                         dict(priority=["other"], reserve=0), 1, runs=40, every=every,
                                         band="5+ attackers")
            calls = [c.args for c in live.measure.call_args_list[2:]]
        reference, _, mp5, defense, armor = [c[0] for c in calls[:5]]
        self.assertEqual([(len(c[0]), c[3]) for c in calls[:5]], [(48, 16)] * 5)     # two fifths of the 40 runs
        # Drawn by cost, 1 to 3, and each pull's weights add up to its own half.
        self.assertEqual([round(w * 48, 6) for w, _ in reference], [2.] * 12 + [round(2 / 3, 6)] * 36)
        self.assertEqual([start.item_mana for _, (_, _, start) in mp5], [20.] * 12 + [40.] * 36)  # its own rest
        self.assertAlmostEqual(defense[0][1][0].char["DEF"] - case.char["DEF"], 15)
        self.assertAlmostEqual(armor[0][1][0].char["ARMOR"] - case.char["ARMOR"], 300)

    def test_bare_hands_uses_unarmed_speed(self):
        orders = []

        def play(trials):
            orders.append(trials[0][1][0].char["W_SPEED"])
            return dict(survival=0.5, value=1.)
        case = replace(setup(), char=dict(self.CHAR))
        cases = [(1., (case, ps.Encounter(mobs=mobs()), ps.Start(mana=100)))]
        self.assertEqual(gear_trials.bare_hands(cases, play, lambda row, step: (row["survival"], step)), (0.5, 1.))
        self.assertEqual(orders, [model_modes.UNARMED["speed"]])

    def test_points_interpolate_and_extend_the_outer_segments(self):
        points = [(-.3, -3., -6.), (0., 0., 0.), (.3, 2., 4.)]
        self.assertEqual(event_weights.along(points, .15), (1., 2.))
        self.assertAlmostEqual(event_weights.along(points, .6)[0], 4.)
        self.assertAlmostEqual(event_weights.along(points, -.6)[1], -12.)

    def test_weapon_swap_is_priced_from_the_curves_without_the_gear_model(self):
        d = inputs()
        d["CHAR"].update(self.CHAR)
        d["event_weights"]["weapon"] = dict(damage=[(-.3, -3., -3.), (0., 0., 0.), (.3, 3., 3.)],
                                            speed=[(-.3, 0., 0.), (0., 0., 0.), (.3, 0., 0.)])
        char = dict(d["CHAR"], W_MIN=66., W_MAX=110.)   # 10% more damage at the same speed
        survival = {}
        with patch.object(model, "model", side_effect=AssertionError("unexpected rate evaluation")):
            values = event_weights.swaps(model, d, [], {"w": {"Stamina": 1}}, {"w": char}, survival,
                                         model_modes._unmeasured_swaps)
        step = math.log(1.1)
        self.assertAlmostEqual(values["w"], 1 + 10 * step * 3)
        self.assertAlmostEqual(survival["w"], 1 + 10 * step)

    def test_measurement_scales_damage_and_swing_time_on_every_case(self):
        sheet = replace(setup(), char=dict(setup().char, **self.CHAR))
        cases = [(1., (sheet, ps.Encounter(mobs=mobs()), ps.Start(mana=0)))]
        seen = []

        def play(trials):
            (_, (case, _, _)), = trials
            seen.append((round(case.char["W_MIN"] / case.char["SPEED"], 6), case.char["W_SPEED"]))
            return dict(survival=1.0, value=1.0)
        curves = gear_trials.weapon_curves(cases, play, lambda row, step: (0., 0.))
        self.assertEqual([p[0] for p in curves["damage"]], [-.3, -.1, 0., .1, .3])
        self.assertEqual(seen[0], (round(30 * math.exp(-.3), 6), 2.0))
        self.assertAlmostEqual(seen[4][0], 30.)
        self.assertAlmostEqual(seen[4][1], 2.0 * math.exp(-.3))

    def test_unfinished_weapon_step_keeps_the_band_and_drops_only_the_weapon_curves(self):
        sheet = replace(setup(), char=dict(setup().char, **self.CHAR))
        cases = [(1., (sheet, ps.Encounter(mobs=mobs()), ps.Start(mana=0)))]

        def play(trials):
            raise ValueError("Unfinished encounter at 300s. Cannot rank partial damage.")
        self.assertIsNone(gear_trials._unless_unfinished(gear_trials.weapon_curves, cases, play,
                                                         lambda row, step: (0., 0.)))

        def broken(trials):
            raise ValueError("broken data")
        with self.assertRaisesRegex(ValueError, "broken data"):
            gear_trials._unless_unfinished(gear_trials.weapon_curves, cases, broken, lambda row, step: (0., 0.))


class OgreDominance(unittest.TestCase):
    def test_bonus_is_priced_from_its_event_measurement(self):
        d = inputs()
        d["event_weights"]["bonuses"] = {"Stacking Stamina": (2., 1.)}
        survival = {}
        with patch.object(model, "model", side_effect=AssertionError("unexpected rate evaluation")):
            values = model_modes.swap_values(model, d, [], {"set": {"Stacking Stamina": -1}}, general=False,
                                             survival=survival)
        self.assertAlmostEqual(values["set"], -4)
        self.assertAlmostEqual(survival["set"], -2)

    def test_fixed_stack_scenario_prices_the_stacks_as_stamina(self):
        d = inputs()
        d["event_weights"]["bonuses"] = {"Stacking Stamina": (2., 1.)}
        d["ASSUMPTIONS"]["FIXED_STACKS"] = 20
        values = model_modes.swap_values(model, d, [], {"set": {"Stacking Stamina": 1}}, general=False)
        self.assertAlmostEqual(values["set"], 20)

    def test_measurement_adds_the_bonus_to_every_case(self):
        sheet = setup()
        cases = [(1., (sheet, ps.Encounter(mobs=mobs()), ps.Start(mana=0)))] * 2
        seen = []

        def play(trials):
            seen.extend(case.ogre for _, (case, _, _) in trials)
            return dict(survival=1.0, value=1.0)
        self.assertEqual(gear_trials.ogre_dominance(cases, play, lambda row, step: (step, 0.)), (1., 0.))
        self.assertEqual([(o.cooldown, o.stacks) for o in seen], [(3.0, 0)] * 2)


class ItemRates(unittest.TestCase):
    def test_each_channel_is_measured_with_its_step_added(self):
        base = setup(values=dict(SPIKE_DMG=18.))
        cases = [(1., (base, ps.Encounter(mobs=mobs()), ps.Start(mana=100)))]
        seen = []

        def play(trials):
            case, _, start = trials[0][1]
            changed = {k: v for k, v in case.values.items() if base.values.get(k) != v}
            if start.item_mana:
                changed["mana"] = start.item_mana
            seen.append(changed)
            if "ITEM_DPS_HOLY" in changed:
                raise ValueError("Unfinished encounter at 300s.")
            return dict(survival=0. if "ITEM_DPS_MAGIC" in changed else 1., value=1.)
        rates = gear_trials.item_rates(cases, play, lambda row, step: (step, 0.))
        expected = [{key: step + (18. if key == "SPIKE_DMG" else 0.)}
                    for key, step in gear_trials.ITEM_RATES.values()] + [{"mana": gear_trials.MANA_STEP}]
        self.assertEqual(seen, expected)
        # An unfinished run or one with no time to death leaves only that channel unpriced.
        missing = {"Item Holy damage per s", "Item magic damage per s"}
        self.assertEqual(set(rates), set(gear_trials.ITEM_RATES) - missing | {"Use mana per pull"})
        self.assertEqual(rates["Shield spike damage"], (10., 0.))

    def test_measured_channels_and_health_skip_the_gear_model(self):
        d = inputs()
        d["ASSUMPTIONS"].update(HP_PER_STA=10, KINGS=1.1)
        for name, (s, t) in {"Item magic damage per s": (3, 1), "Movement speed (%)": (0.5, 0.25)}.items():
            d["event_weights"]["survival"][name] = s
            d["event_weights"]["threat"][name] = t
        changes = {"trinket": {"Item magic damage per s": 2, "Health": 22},
                   "boots": {"Swim speed (%)": 10}}
        survival = {}
        with patch.object(model, "model", side_effect=AssertionError("unexpected rate evaluation")):
            values = model_modes.swap_values(model, d, [], changes, general=False, survival=survival)
        self.assertAlmostEqual(values["trinket"], 2 * (3 + 2 * 1) + 2)
        self.assertAlmostEqual(survival["trinket"], 6 + 2)
        # Swim speed is priced as run speed.
        self.assertAlmostEqual(values["boots"], 10 * (0.5 + 2 * 0.25))

    def test_speed_is_priced_against_the_worn_speed_on_land_and_in_water(self):
        # The simulator scales the recorded movement by 100 / (100 + step). A change of x points at worn speed S
        # takes S / (S + x) as long, which is the measured step at 100 * x / S.
        d = inputs()
        d["event_weights"]["survival"]["Movement speed (%)"] = 0.5
        d["event_weights"]["threat"]["Movement speed (%)"] = 0.25
        changes = {"boots": {"Movement speed (%)": -8}}
        land = model_modes.swap_values(model, d, [], changes, general=False)["boots"]
        d["ASSUMPTIONS"]["MOVE_PCT"] = 133.0
        water = model_modes.swap_values(model, d, [], changes, general=False)["boots"]
        self.assertAlmostEqual(land, -8 * (0.5 + 2 * 0.25))
        self.assertAlmostEqual(water, -8 * 100 / 133 * (0.5 + 2 * 0.25))

    def test_healing_absorbs_and_self_damage_are_priced_from_their_measurements(self):
        """Healing, absorbs and a use effect's healing each have their own simulator channel; damage an effect deals
        to you is a negative absorb (item_effects._damage)."""
        self.assertLessEqual({"Use healing per s", "Absorb per s", "Use healing per pull"}, set(gear_trials.ITEM_RATES))
        d = inputs()
        for name, (s, t) in {"Use healing per s": (2, 0), "Absorb per s": (3, 0.5),
                             "Use healing per pull": (0.01, 0)}.items():
            d["event_weights"]["survival"][name] = s
            d["event_weights"]["threat"][name] = t
        changes = {"cloak": {"Use healing per s": 1.5, "Absorb per s": -2, "Use healing per pull": 300}}
        survival = {}
        with patch.object(model, "model", side_effect=AssertionError("unexpected rate evaluation")):
            values = model_modes.swap_values(model, d, [], changes, general=False, survival=survival)
        self.assertAlmostEqual(survival["cloak"], 1.5 * 2 - 2 * 3 + 300 * 0.01)
        self.assertAlmostEqual(values["cloak"], survival["cloak"] + 2 * (-2 * 0.5))

    def test_cursed_eye_is_priced_at_each_profiles_murloc_share(self):
        """One simulator price per point of Shadow damage on each eligible hit; the profile's share of hits on
        Murlocs sets the eye's damage per hit (2, or 8 on a Murloc), so profiles keep their own value (review of
        PR 403)."""
        self.assertEqual(gear_trials.ITEM_RATES[item_lines.EYE_HIT], ("CURSED_EYE", 2.))
        values = []
        for share in (0., .25, 1.):
            d = inputs()
            d["ASSUMPTIONS"]["MURLOC_SHARE"] = share
            d["event_weights"]["survival"][item_lines.EYE_HIT] = 0.
            d["event_weights"]["threat"][item_lines.EYE_HIT] = 0.5
            with patch.object(model, "model", side_effect=AssertionError("unexpected rate evaluation")):
                values.append(model_modes.swap_values(model, d, [], {"eye": {"Cursed Murloc Eye": 1}},
                                                      general=False)["eye"])
        self.assertAlmostEqual(values[0], 2 * 2 * 0.5)
        self.assertAlmostEqual(values[1], 1.75 * values[0])
        self.assertAlmostEqual(values[2], 4 * values[0])

    def item_runs(self, hp, extra, party=None, dps=10.):
        """The same pull with and without unrelated wake events at `extra` seconds."""
        party = party or ps.PartyDamage((0.5, 2.0), (10.0, 100.0), 2.0, 0.0)
        enc = ps.Encounter(mobs=mobs(swing=0, swing_times=(), party=party, hp=hp, leave=None), max_seconds=2,
                           heal_per_second=0, top_threat_share=1.0)
        sheet = setup(values=dict(ITEM_DPS_MAGIC=dps))
        runs = []
        for times in ((), extra):
            sim = ps.Pull(sheet, enc, ps.Start(mana=0, seal=None, health=1000), seed=1)
            for t in times:
                sim.schedule(t, ps.EV_WAKE, "test")
            runs.append(sim.run())
        return runs

    def test_item_damage_before_a_lethal_party_hit_counts_however_events_split_the_time(self):
        for extra in ((0.5,), tuple(k / 10 for k in range(1, 20))):
            plain, split = self.item_runs(100, extra)
            # Your swings and 10 a second of item damage kill it at 1.9 s, before the party's lethal step.
            self.assertEqual((plain.seconds, split.seconds), (1.9, 1.9))
            self.assertAlmostEqual(plain.damage_by_source["item"], 19)
            self.assertAlmostEqual(split.damage_by_source["item"], 19)
            self.assertAlmostEqual(plain.threat, split.threat)
        plain, split = self.item_runs(10 ** 4, (0.5,), ps.PartyDamage((0.5, 2.0), (10.0, 9990.0), 2.0, 0.0))
        self.assertEqual(plain.seconds, 2)
        self.assertAlmostEqual(plain.damage_by_source["item"], 20)   # all of it came before the step at 2 s

    def test_item_threat_counts_in_the_group_exposure_within_an_interval(self):
        for extra in ((0.5,), tuple(k / 10 for k in range(1, 20))):
            # 300 item damage a second overtakes the group's 500 threat during the pull.
            plain, split = self.item_runs(10 ** 5, extra, ps.PartyDamage((0.1,), (500.0,), 2.0, 0.0), dps=300.)
            self.assertAlmostEqual(plain.damage_by_source["item"], 600)
            self.assertGreater(plain.at_risk, 0)
            self.assertAlmostEqual(plain.at_risk, split.at_risk)
            self.assertAlmostEqual(plain.threat, split.threat)

    def test_item_damage_moves_the_enemys_death_forward(self):
        party = ps.PartyDamage((1.0,), (50.0,), 10.0, 0.0)
        self.assertEqual(party.lethal_time(80.0, 0.0, 10.0), 3.0)     # 50 at 1 s, then 10 a second
        self.assertEqual(party.lethal_time(55.0, 0.0, 10.0), 1.0)     # the step at 1 s reaches it
        self.assertEqual(party.lethal_time(5.0, 0.0, 10.0), 0.5)      # before the step
        self.assertEqual(party.lethal_time(80.0), math.inf)

    def test_simulator_deals_at_the_item_rates(self):
        enc = ps.Encounter(mobs=mobs(swing=0, swing_times=(), leave=10, armor=0), max_seconds=10, heal_per_second=0)
        start = ps.Start(mana=0, seal=None, health=500)
        values = dict(ITEM_DPS_PHYSICAL=4., ITEM_DPS_HOLY=2., ITEM_DPS_MAGIC=1.)
        r = ps.Pull(setup(char=dict(HP=1000), values=values), enc, start).run()
        self.assertAlmostEqual(r.damage_by_source["item"], 50)
        self.assertAlmostEqual(r.damage_by_source["item_holy"], 20)
        self.assertEqual(r.healing.get("item"), None)
