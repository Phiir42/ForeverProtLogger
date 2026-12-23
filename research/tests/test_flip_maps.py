"""The sweep over settings, its refinement and its report (research/flip_maps.py), on pulls whose answer is known."""
import contextlib
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from model.ability_formulas import physical_share
from pipeline import aura_comparison as auras
from pipeline import live_encounters as le
from pipeline import rotation_cumulative as history
from pipeline import survival_cost as sc
from research import flip_assumptions as fa
from research import flip_maps as fm
from research import flip_page
from research import flip_points as fp
from research import flip_report as fr
from research import flip_trials as ft
from test_flip_trials import KEY, PACK, recorded, sized, world
from test_pull_sim import setup

ALONE = "1 attacker"
HP = 100_000
BLOCKED = 58.95             # damage the default character's shield stops per blocked swing
TIED = 1 + history.TAKEN_TOLERANCE
# Devotion Aura's armor that puts the flip between 1.5 and 2.5 times the damage or the swing time of these pulls.
ARMOR = 145


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, FPL_SIM_WORKERS="1"))


def shielded(swings, size, armor, spread=0., pulls=1, party=None):
    """A world of one enemy whose every swing is blocked, a healer who never has to heal and Devotion Aura worth
    `armor`. Your damage taken is then the only survival cost: per swing its size times the share your armor lets
    through, less the block."""
    sheet = setup(char=dict(HP=HP), values=dict(RET=True))
    mob = ps.Mob(level=54, hp=1e9, armor=3000., swing=size, speed=1., spread=spread, party=party,
                 leave=None if party else swings + 1.,
                 swing_times=tuple(1. + i for i in range(swings)), swing_outcomes=("block",) * (4 * swings),
                 behind=(False,) * (4 * swings))
    sheet, enc, start = le.healed((sheet, ps.Encounter(mobs=(mob,), max_seconds=5. * swings),
                                   ps.Start(mana=sheet.char["MANA"], seal=None)))
    never = (9.,) * len(enc.healer.start_deficit)
    enc = replace(enc, healer=replace(enc.healer, start_deficit=never, hot_deficit=never, mend=0.))
    band = ft.Band(ALONE, [(1., (sheet, enc, start))] * pulls, ((ps.SHIELD,), False), 232, armor=armor, worn=0,
                   aura=le.DEVOTION)
    return ft.World({ALONE: band}, .5, fa.assumptions({}))


def shares(w):
    """(the share of a hit you take with Retribution on, the same with Devotion's armor)."""
    band = w.bands[ALONE]
    char, talents = band.cases[0][1][0].char, band.cases[0][1][0].talents
    return tuple(physical_share(char["ARMOR"] + armor, 54) * (1 - talents["IMP_RF"]) for armor in (0, band.armor))


def saved_on_you(w):
    band = w.bands[ALONE]
    sheet, enc, _ = band.cases[0][1]
    return auras.saved_on_you(enc, sheet.char["ARMOR"], band.armor)


def mapped(w, key, kinds=("aura",), steps=None, rounds=fm.ROUNDS):
    """The report's map of one assumption for the first choice of these kinds, with the sweep behind it."""
    if steps:
        w = replace(w, assumptions=[replace(a, steps=steps) if a.key == key else a for a in w.assumptions])
    with mock.patch.object(fm, "ROUNDS", rounds):
        sweep = fm.sweep(w, kinds=kinds, assumptions=(key,))
    choice, = fm.report(sweep)["choices"]
    made, = choice["maps"]
    return choice, made


class ClosedForm(unittest.TestCase):
    """Retribution ties Devotion on survival, and wins the tie, where its cost is TAKEN_TOLERANCE above Devotion's."""

    def damage_flip(self, w, size):
        """Both costs are straight lines in the size of a hit s: swings x (s x share - block) with LOWEST_RATE, less
        what Devotion saves on abilities, which grows with s, at TAKEN_RATE."""
        ret, dev = shares(w)
        n = len(w.bands[ALONE].cases[0][1][1].mobs[0].swing_times)
        slope = sc.LOWEST_RATE * n * (TIED * dev - ret) - TIED * sc.TAKEN_RATE * saved_on_you(w) / size
        return (TIED - 1) * sc.LOWEST_RATE * n * BLOCKED / slope

    def test_enemy_damage(self):
        w = shielded(10, 300., ARMOR)
        exact = self.damage_flip(w, 300.)
        self.assertTrue(1.5 * 300 < exact < 2.5 * 300)
        choice, made = mapped(w, "damage", steps=(.7, 1.5, 2.5))
        self.assertEqual(choice["options"][choice["picked"]], le.DEVOTION)
        flip, = made["flips"]
        self.assertAlmostEqual(flip["value"] / exact, 1, delta=.001)
        self.assertEqual((flip["up"], choice["options"][flip["to"]]), (True, le.RETRIBUTION))
        self.assertLessEqual(flip["low"], exact)
        self.assertGreaterEqual(flip["high"], exact)

    def test_a_noisy_flip_is_found_within_its_error(self):
        w = shielded(10, 300., ARMOR, spread=.3, pulls=8)
        exact = self.damage_flip(w, 300.)
        _, made = mapped(w, "damage", steps=(.7, 1.5, 2.5))
        flip, = made["flips"]
        self.assertLess(flip["low"], exact)
        self.assertGreater(flip["high"], exact)
        self.assertGreater(flip["high"] - flip["low"], .001 * exact)
        self.assertLess(flip["high"] - flip["low"], .2 * exact)

    def test_swing_timing_needs_the_added_settings(self):
        """At the same damage per second the block stops 1/k as much damage in swings k times as large, so the costs
        bend and a straight line between two settings misses the flip. The settings added near it close the gap."""
        n, size = 60, 300.
        # The group kills it at one stroke after the last swing, a little later without Retribution's share.
        party = ps.PartyDamage((n + .5,), (1e9,), n + .5, 1e9)
        w = shielded(n, size, ARMOR, party=party)
        ret, dev = shares(w)
        sheet, enc, _ = w.bands[ALONE].cases[0][1]
        fixed = saved_on_you(w) + auras.saved_on_others(enc, ARMOR)     # counted on the recorded pull at every k
        slope = sc.LOWEST_RATE * n * size * (TIED * dev - ret) - TIED * sc.TAKEN_RATE * fixed
        exact = (TIED - 1) * sc.LOWEST_RATE * n * BLOCKED / slope
        self.assertTrue(1.5 < exact < 2.5)
        found = {}
        for rounds in (0, 2):
            choice, made = mapped(w, "swings", steps=(.7, 1.5, 2.5), rounds=rounds)
            self.assertEqual(choice["options"][choice["picked"]], le.DEVOTION)
            flip, = made["flips"]
            found[rounds] = flip["value"] / made["today"]
            self.assertEqual(len(made["settings"]), 4 + rounds)
        self.assertGreater(abs(found[0] - exact), .02 * exact)
        self.assertLess(abs(found[2] - exact), .02 * exact)     # a whole number of swings in 60 s


class Outcomes(unittest.TestCase):
    def test_no_flip_in_the_tested_range(self):
        choice, made = mapped(shielded(10, 300., 10 * ARMOR), "damage", steps=(.7, 1.5, 2.5))
        self.assertEqual((made["flips"], choice["sure"]), ([], 1.))
        self.assertEqual({s["picked"] for s in made["settings"]}, {ft.AURAS.index(le.DEVOTION)})

    def test_a_tie_stays_a_tie(self):
        """With mana to spare, keeping some of it for Holy Shield never changes a cast."""
        full = [(w, (replace(sheet, char=dict(sheet.char, MANA=10 ** 6)), enc, replace(start, mana=10 ** 6)))
                for w, (sheet, enc, start) in recorded()]
        w = world(full, ((ps.JUDGE, ps.SHIELD, ps.FURY, ps.GROUND), True))
        same = [(ps.JUDGE, ps.SHIELD, ps.FURY, ps.GROUND), True], [(ps.JUDGE, ps.SHIELD, ps.FURY, ps.GROUND), False]
        with mock.patch.object(ft, "order_keys", lambda band: [tuple(k) for k in same]):
            choice, made = mapped(w, "damage", kinds=("order",))
        self.assertEqual((choice["picked"], choice["reasons"]), (0, [None, fp.TIE]))
        self.assertEqual(made["flips"], [])
        for s in made["settings"]:
            self.assertEqual((s["picked"], s["reasons"]), (0, [None, fp.TIE]))
            self.assertEqual((s["leads"][1]["survival"], s["leads"][1]["threat"]), (0., 0.))

    def test_the_healers_situation_has_no_scale(self):
        _, made = mapped(world(), "healer")
        self.assertEqual([s["name"] for s in made["settings"]],
                         ["recorded", "left alone", "attacked", "none"])
        self.assertNotIn("flips", made)

    def test_the_seal_is_pooled_over_the_bands(self):
        w = world(names=(ALONE, PACK, le.BOSS_BAND))
        sweep = fm.sweep(w, kinds=("seal",), assumptions=("damage",))
        trash, boss = fm.report(sweep)["choices"]
        self.assertEqual((trash["bands"], boss["bands"]), ([ALONE, PACK], [le.BOSS_BAND]))
        self.assertEqual(set(trash["by_band"]), {ALONE, PACK})
        self.assertNotIn("by_band", boss)
        self.assertEqual(trash["pulls"], 2 * boss["pulls"])


class Settings(unittest.TestCase):
    def test_a_setting_that_changes_no_pull_is_not_played(self):
        """One enemy can't become fewer, so removing enemies leaves the recorded pulls."""
        w = world([recorded()[0]] * 3, names=(ALONE,))
        played = []
        real = ft.play

        def play(w_, job):
            played.append(job)
            return real(w_, job)
        with mock.patch.object(ft, "play", play):
            _, made = mapped(w, "enemies", rounds=0)
        self.assertEqual([s["x"] for s in made["settings"]], [0., 1., 2., 4.])
        self.assertEqual(sorted(j.x for j in played if j.assumption), [1., 2., 4.])
        self.assertEqual(len(played), len(set(played)))

    def test_a_pooled_choice_reuses_the_bands_that_stay_the_same(self):
        w = world([recorded()[0]] * 3, names=(ALONE,))
        w = replace(w, bands={**w.bands, **world().bands})
        with mock.patch.object(fm, "ROUNDS", 0):
            sweep = fm.sweep(w, kinds=("seal",), assumptions=("enemies",))
        fewer = [j for j in sweep.results if j.x in (-2., -4.)]
        self.assertEqual({j.band for j in fewer}, {PACK})

    def test_settings_come_in_the_order_of_their_values_with_todays_among_them(self):
        _, made = mapped(world(), "damage")
        values = [s["value"] for s in made["settings"]]
        self.assertEqual(values, sorted(values))
        self.assertIn(made["today"], values)
        self.assertEqual([s["x"] for s in made["settings"] if s["value"] == made["today"]], [1.])

    def test_the_recorded_range_leaves_out_projected_pulls(self):
        """The projected pull has hits ten times as large. It counts for today's value, which the trials play."""
        full = recorded(3)
        w, (sheet, enc, start) = full[2]
        full[2] = w, (sheet, fa.enemy_damage(enc, 10.), start)
        choice, made = mapped(world(full, recorded=full[:2]), "damage", rounds=0)
        _, every = mapped(world(full), "damage", rounds=0)
        self.assertEqual((choice["pulls"], choice["recorded"]), (3, 2))
        self.assertEqual(made["today"], every["today"])
        self.assertAlmostEqual(every["covered"][1] / made["covered"][1], 10)

    def test_every_choice_is_reported_across_sizes_with_orders_of_their_own(self):
        """Between two settings the pulls of one size can all move to another one, with another order."""
        with mock.patch.object(auras, "MAX_RUNS", auras.BLOCK_RUNS), mock.patch.object(fm, "ROUNDS", 1):
            made = fm.report(fm.sweep(sized(), assumptions=("enemies",)))
        self.assertEqual([c["kind"] for c in made["choices"]], ["aura"] * 4 + ["seal"] * 2 + ["order"] * 4)
        for write in (fr.markdown, flip_page.page):
            self.assertIn("othing to vary in these pulls", write(json.loads(json.dumps(made, allow_nan=False))))
        single = next(c for c in made["choices"] if c["kind"] == "order" and c["bands"] == [ALONE])
        self.assertEqual(len(single["maps"][0]["settings"]), 1)

    def test_the_summary_names_recorded_values_that_no_setting_reaches(self):
        """Four fewer enemies leave two of six, and pulls of several sizes together get no further setting."""
        full = [(1., case) for _, case in recorded(6)]
        with mock.patch.object(fm, "ROUNDS", 0):
            made = fm.report(fm.sweep(world(full, names=(ALONE, PACK)), ("seal",), ("enemies",)))
        m, = made["choices"][0]["maps"]
        self.assertEqual((m["covered"][0], f"{m['settings'][0]['value']:.2f}"), (1., "1.17"))
        text = fr.markdown(made)
        self.assertIn("| Not tested |", text)
        self.assertIn("| enemies from 1.0 to 1.2 |", text)

    def test_the_settings_reach_at_least_the_recorded_range(self):
        """One recorded pull hits for a twentieth of the usual damage and another for four times it, past the steps."""
        full = [(1., case) for _, case in recorded(5)]
        for i, f in ((0, .05), (1, 4.)):
            sheet, enc, start = full[i][1]
            full[i] = 1., (sheet, fa.enemy_damage(enc, f), start)
        _, made = mapped(world(full), "damage", steps=(.7, 1.5), rounds=0)
        values = [s["value"] for s in made["settings"]]
        self.assertEqual(len(values), 5)
        self.assertAlmostEqual(values[0] / made["covered"][0], 1, places=4)
        self.assertAlmostEqual(values[-1] / made["covered"][1], 1, places=4)
        # Pulls of several sizes together never reach the sizes of single pulls.
        sweep = world(full, names=(ALONE, PACK))
        with mock.patch.object(fm, "ROUNDS", 0):
            pooled = fm.sweep(replace(sweep, assumptions=[replace(a, steps=(.7, 1.5)) for a in sweep.assumptions]),
                              kinds=("seal",), assumptions=("damage",))
        self.assertEqual([len(s) for s in pooled.steps.values()], [3])

    def test_the_answer_does_not_depend_on_the_workers(self):
        found = [fm.report(fm.sweep(world(), kinds=("aura",), assumptions=("damage",), pool=pool))
                 for pool in (None, fm.Pool(2, world))]
        self.assertEqual(*map(json.dumps, found))


class Reports(unittest.TestCase):
    def test_the_report_is_plain_json_that_names_nobody(self):
        full = [(w, (sheet, replace(enc, mobs=tuple(replace(m, name="Secret Troll", guid="Creature-0-1-2") for m in
                                                    enc.mobs)), start)) for w, (sheet, enc, start) in recorded()]
        sweep = fm.sweep(world(full), assumptions=("damage", "healer"))
        text = json.dumps(fm.report(sweep), allow_nan=False)
        for private in ("Secret", "Creature-", "Player-", "guid"):
            self.assertNotIn(private, text)

    def test_whole_runs_keep_the_installed_order_only_where_they_picked_it(self):
        for pick, held in (("installed order", True), ("without Holy Strike", False)):
            found = dict(pick=pick, runs=8, pulls=104)
            w = world(recorded(1), whole_runs=found)
            aura, order = (mapped(w, "damage", kinds=(kind,), steps=(.7, 1.5), rounds=0)[0]
                           for kind in ("aura", "order"))
            self.assertEqual((order["held"], order["whole_runs"]), (held, found))
            self.assertEqual((aura["held"], aura.get("whole_runs")), (False, None))

    def test_the_report_names_the_installed_order_and_the_aura_of_the_trials(self):
        w = world(recorded(1), left_out=(ps.HAMMER,))
        with mock.patch.object(fm, "ROUNDS", 0):
            made = fm.report(fm.sweep(w, kinds=("order",), assumptions=("healer",)))
        self.assertEqual(made["aura"], w.aura)
        self.assertEqual(made["choices"][0]["order"], dict(cast=list(KEY[0]), reserve=KEY[1], left_out=[ps.HAMMER]))

    def test_each_option_shows_what_the_objective_weighs(self):
        choice, _ = mapped(world(), "damage")
        for row in choice["rows"]:
            self.assertLessEqual({"survival", "healer_mana", "lowest", "taken", "saved", "group_taken", "value", "dps",
                                  "seconds", "died"}, set(row))
        lead = choice["leads"][1 - choice["picked"]]
        self.assertLessEqual({"survival", "survival_se", "effect_se", "pulls_se", "threat", "threat_se", "damage"},
                             set(lead))


class CommandLine(unittest.TestCase):
    def run_main(self, *args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                fm.main([str(a) for a in args])
            except SystemExit as stop:
                return stop.code, err.getvalue()
        return 0, err.getvalue()

    def test_a_missing_input_is_named(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as made:
            code, text = self.run_main("--inputs", folder, "--out", Path(made) / "maps.md")
            self.assertEqual(code, 2)
            self.assertIn("No character export", text)
            self.assertEqual(os.listdir(made), [])

    def test_nothing_is_written_into_the_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            code, text = self.run_main("--inputs", folder, "--json", Path(folder) / "maps.json")
            self.assertEqual((code, os.listdir(folder)), (2, []))
            self.assertIn("outside the inputs folder", text)

    def test_an_output_is_required(self):
        code, text = self.run_main("--inputs", ".")
        self.assertEqual(code, 2)
        self.assertIn("--out", text)

    def test_all_three_reports_are_written(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as made:
            out = {k: Path(made) / f"maps.{k}" for k in ("md", "json", "html")}
            with mock.patch.object(ft, "find", return_value="files"), mock.patch.object(ft, "load",
                                                                                     return_value=world()):
                code, text = self.run_main("--inputs", folder, "--out", out["md"], "--json", out["json"], "--html",
                                           out["html"], "--choices", "aura", "--assumptions", "damage", "--workers", 1)
            self.assertEqual(code, 0, text)
            self.assertEqual(json.loads(out["json"].read_text(encoding="utf-8"))["choices"][0]["kind"], "aura")
            self.assertIn("Devotion Aura", out["md"].read_text(encoding="utf-8"))
            self.assertIn("<html", out["html"].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
