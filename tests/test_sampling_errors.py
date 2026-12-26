"""The build's own sampling errors (sampling_errors.py) and the ranges of the stored stat errors (error_ranges.py)."""
from dataclasses import replace
import json
import math
from pathlib import Path
import random
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import error_ranges
from pipeline import gear_trials
from pipeline import live_encounters as le
from pipeline import run_predictions
from pipeline import sampling_errors as se
from pipeline import sampling_report
from pipeline import survival_cost
from test_pull_sim import mobs, setup

ORDER = (ps.JUDGE, ps.SHIELD, ps.FURY)
SHORT = (ps.JUDGE, ps.FURY)


def cases(count=3):
    """Pulls of different sizes and weights with the group healer."""
    sheet = setup(char=dict(HP=2500))
    return [(1.0 + i / 2, le.healed((sheet, ps.Encounter(mobs=mobs(i + 1, leave=20.0 + 5 * i)),
                                     ps.Start(mana=sheet.char["MANA"])))) for i in range(count)]


def sample(rows, mana_value=1.0):
    """A Sample of (weight, runs) cases, a run being (taken, seconds, threat, spend, dealt, cost)."""
    out = se.Sample(mana_value)
    for weight, runs in rows:
        out.add(weight, runs)
    return out


class Measured(unittest.TestCase):
    def test_a_recorder_leaves_the_measurement_alone(self):
        plain = le.measure(cases(), (ORDER, False), 0.5, 4, 7)
        with se.recording() as recorder:
            outside = le.measure(cases(), (ORDER, False), 0.5, 4, 7)
            self.assertEqual(recorder.samples, [])        # nothing asks for a row of the full order search
            se.start_band("2-4 attackers")
            inside = le.measure(cases(), (ORDER, False), 0.5, 4, 7)
        self.assertEqual(plain, outside)
        self.assertEqual(plain, inside)
        self.assertEqual(list(plain), list(inside))
        self.assertIsNone(se.active())

    def test_a_sample_gives_the_measured_row_back(self):
        with se.recording() as recorder:
            se.start_band("2-4 attackers")
            row = le.measure(cases(), (ORDER, False), 0.5, 4, 7)
            again = recorder.sample_of(row).row()
        self.assertGreater(row["survival"], 0)
        for key, value in again.items():
            self.assertAlmostEqual(value, row[key], places=9, msg=key)

    def test_a_row_without_a_healer_has_no_survival_cost(self):
        bare = [(w, (sheet, ps.Encounter(mobs=enc.mobs), start)) for w, (sheet, enc, start) in cases()]
        with se.recording() as recorder:
            se.start_band("2-4 attackers")
            rows = [le.measure(bare, (order, False), 0.5, 2, 7) for order in (ORDER, SHORT)]
            se.compare("order", ("a", "b"), rows, "a")
        self.assertIsNone(rows[0]["survival"])
        self.assertIsNone(recorder.comparisons[0]["survival"])
        self.assertNotIn("survival", recorder.comparisons[0]["alternatives"][0])

    def test_paired_error_is_the_one_survival_cost_computes(self):
        with se.recording() as recorder:
            se.start_band("2-4 attackers")
            rows = [le.measure(cases(), (order, False), 0.5, 6, 7, paired=True) for order in (ORDER, SHORT)]
            se.compare("order", ("a", "b"), rows, "a")
        got = recorder.comparisons[0]["alternatives"][0]["survival"]
        self.assertAlmostEqual(got["se_paired"], survival_cost.survival_difference_se(*rows))
        self.assertAlmostEqual(got["se_separate"], math.hypot(rows[0]["survival_se"], rows[1]["survival_se"]))
        self.assertAlmostEqual(got["difference"], rows[1]["survival"] - rows[0]["survival"])

    def test_rows_go_with_their_band(self):
        with se.recording() as recorder:
            se.start_band("1 attacker")
            le.measure(cases(1), (ORDER, False), 0.5, 1, 7)
            self.assertEqual(len(recorder.samples), 1)
            se.start_band(None)
            self.assertEqual((recorder.samples, recorder.by_id), ([], {}))

    def test_the_aura_check_is_recorded_and_unchanged(self):
        full = cases()
        plain = le.aura_check(full, (ORDER, False), 0.5, 3, 500)
        with se.recording() as recorder:
            se.start_band("Single boss")
            recorded = le.aura_check(full, (ORDER, False), 0.5, 3, 500)
        self.assertEqual(plain, recorded)
        found, = recorder.comparisons
        self.assertEqual((found["band"], found["check"], found["reference"], found["picked"], found["pulls"]),
                         ("Single boss", "aura", le.RETRIBUTION, plain["pick"], 3))


    def test_a_fault_in_the_diagnostics_never_stops_the_measurement(self):
        full = cases()
        plain = le.aura_check(full, (ORDER, False), 0.5, 3, 500)
        with se.recording() as recorder, mock.patch.object(se, "difference", side_effect=ZeroDivisionError("no")):
            se.start_band("Single boss")
            self.assertEqual(le.aura_check(full, (ORDER, False), 0.5, 3, 500), plain)
        self.assertEqual(recorder.comparisons, [])
        self.assertEqual(recorder.result()["problems"], ["Single boss: aura: ZeroDivisionError: no"])
        self.assertIn("ZeroDivisionError", sampling_report.describe(recorder.result()))


    def test_the_order_recorded_as_picked_is_the_one_returned(self):
        """A better order that the confirmation turns down is not shown as the pick."""
        full = cases(1)
        better = next(k for k in le.variants(ORDER, False, full[0][1][0].spells)
                      if k != (ORDER, False) and ps.SHIELD in k[0])

        def row(key, survival):
            return dict(priority=key[0], reserve=key[1], taken=1., seconds=10., threat=100., value=10., spend=0., dps=5.,
                        died=0., lowest=.5, lowest_se=0., survival=survival, survival_se=0., healer_mana=0.,
                        group_taken=0.)

        def confirm(before, after):
            return [row(before, 1.), row(after, 3.)]
        with mock.patch.object(le, "measure", lambda _cases, key, *_: row(key, 1. if key == better else 2.)), \
                mock.patch.object(se, "compare") as recorded:
            found = le.compare(full, dict(priority=ORDER, reserve=False), 0.5, confirm)
        self.assertIsNotNone(found["verification"])
        self.assertEqual((found["choice"]["priority"], found["choice"]["reserve"]), (ORDER, False))
        self.assertEqual(recorded.call_args.args[3], (ORDER, False))


class OpeningSeal(unittest.TestCase):
    OLD = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND)
    NEW = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.STRIKE, ps.GROUND)

    def picked(self, start, gain):
        """The order compare picks when all orders tie after Seal of Fury and OLD gains threat after Crusader."""
        def measure(played, key, *_):
            opened = played[0][1][2].seal == ps.CRUSADER
            threat = 100. + (gain if opened and key[0] == self.OLD else -1. if opened else 0.)
            return dict(priority=key[0], reserve=key[1], taken=1., seconds=10., threat=threat, value=threat, spend=0.,
                        dps=5., died=0., lowest=.5, lowest_se=0., survival=1., survival_se=0., healer_mana=0.,
                        group_taken=0.)
        full = cases(1)
        full = [(w, (sheet, enc, replace(start_state, seal=ps.FURY))) for w, (sheet, enc, start_state) in full]
        with mock.patch.object(le, "measure", measure):
            found = le.compare(full, dict(priority=start, reserve=False), 0.5, lambda *a: self.fail("confirmed"),
                               recorded=lambda: full, opening=True)
        return found["choice"]["priority"]

    def test_an_order_that_is_better_after_crusader_is_found(self):
        # Level 60, 2 to 4 enemies: the search settled NEW after Seal of Fury and never tried OLD.
        self.assertEqual(self.picked(self.NEW, 5.), self.OLD)
        self.assertEqual(self.picked(self.OLD, 5.), self.OLD)

    def test_the_order_stays_without_a_gain(self):
        self.assertEqual(self.picked(self.NEW, -1.), self.NEW)


class Differences(unittest.TestCase):
    def test_shared_rolls_cancel(self):
        rng = random.Random(1)
        base = [(1.0, [(0., 10., rng.gauss(500, 50), 0., 0., rng.gauss(1, .2)) for _ in range(30)]) for _ in range(5)]
        better = [(w, [(*r[:2], r[2] + 20, *r[3:5], r[5] - .1) for r in runs]) for w, runs in base]
        found = se.difference(sample(base), sample(better), "survival")
        self.assertAlmostEqual(found["difference"], -.1)
        self.assertAlmostEqual(found["se_paired"], 0, places=9)
        self.assertGreater(found["se_separate"], .01)
        threat = se.difference(sample(base), sample(better), "value")
        self.assertAlmostEqual(threat["difference"], 2)
        self.assertAlmostEqual(threat["se_paired"], 0, places=9)

    def test_pulls_that_disagree_widen_the_error_over_pulls(self):
        runs = [(0., 10., 100., 0., 0., 1.)] * 4
        base = [(1.0, runs)] * 4
        other = [(1.0, [(*r[:5], r[5] + change) for r in runs]) for change in (.3, -.1, .3, -.1)]
        found = se.difference(sample(base), sample(other), "survival")
        self.assertAlmostEqual(found["se_paired"], 0)
        # The spread of (.3, -.1, .3, -.1) over the root of 4.
        self.assertAlmostEqual(found["se_pulls"], math.sqrt(4 * .04 / 3) / 2)

    def test_one_run_or_one_pull_has_no_error(self):
        one = sample([(1.0, [(0., 10., 100., 0., 0., 1.)])])
        found = se.difference(one, one, "survival")
        self.assertEqual((found["se_paired"], found["se_separate"], found["se_pulls"]), (None, None, None))

    def test_errors_match_repeated_draws(self):
        """The paired and separate errors against the spread over many made-up seed sets."""
        rng = random.Random(4)

        def draw():
            a, b = [], []
            for _ in range(3):
                shared = [rng.gauss(0, 1) for _ in range(12)]
                seconds = [rng.uniform(8, 12) for _ in range(12)]
                a.append((1.0, [(0., t, 100 * t + 40 * x, 0., 0., 5 + x) for x, t in zip(shared, seconds)]))
                b.append((1.0, [(0., t, 104 * t + 40 * x + rng.gauss(0, 8), 0., 0., 5.2 + x + rng.gauss(0, .3))
                                for x, t in zip(shared, seconds)]))
            return sample(a), sample(b)
        for field in ("survival", "value"):
            found = [se.difference(*draw(), field) for _ in range(300)]
            spread = math.sqrt(se._variance([f["difference"] for f in found]))
            mean = sum(f["se_paired"] for f in found) / len(found)
            self.assertAlmostEqual(mean / spread, 1, delta=.12, msg=field)
            self.assertGreater(sum(f["se_separate"] for f in found) / len(found), 2 * spread, msg=field)

    def test_seed_blocks_pool_into_one_sample(self):
        blocks = [sample([(2.0, [(0., 10., 100. + k, 0., 0., 1. + k)])]) for k in range(3)]
        pooled = se.pooled_sample(blocks)
        self.assertEqual([(w, len(runs)) for w, runs in pooled.cases], [(2.0, 3)])
        self.assertAlmostEqual(pooled.row()["survival"], 2)


class StatValues(unittest.TestCase):
    def test_jackknife_of_a_mean_is_its_standard_error(self):
        values = [1., 4., 2., 8., 5.]
        left = [(sum(values) - v) / 4 for v in values]
        self.assertAlmostEqual(se.jackknife_se(left), math.sqrt(se._variance(values) / 5))

    def recorded(self, noise):
        """A made-up stat calculation: Stamina and Armor against a reference, noise(run) on Stamina's own trial."""
        with se.recording() as recorder:
            recorder.keep_rows = True

            def play(trial):
                row = dict(survival=None)
                costs = [trial + (noise(k) if trial == .8 else 0.) for k in range(40)]
                kept = sample([(1.0, [(1., 10., 100., 0., 1., c) for c in costs])] * 3)
                row.update(kept.row())
                se.keep(row, kept)
                return row

            def calculate(player, _without=None):
                base, stamina, armor = (player(x)["survival"] for x in (1., .8, .9))
                cost = 100 * math.log(base / stamina)
                worth = 100 * math.log(base / armor) / cost
                return dict(stamina_log_cost=cost, survival={"Stamina": 1., "Armor": worth, "Half": worth / 2}, threat={})
            weights = recorder.stat_weights("band", 40, 3, play, calculate)
            return weights, recorder.stats["band"], recorder

    def test_every_value_shares_the_stamina_measurement(self):
        rng = random.Random(2)
        rolls = [rng.gauss(0, .1) for _ in range(40)]
        weights, found, recorder = self.recorded(lambda k: rolls[k])
        self.assertAlmostEqual(found["values"]["survival: Armor"], weights["survival"]["Armor"])
        self.assertEqual(found["se_rolls"]["survival: Stamina"], 0)
        # Only Stamina's trial is noisy, so both stats move together: their ratio has no error of its own.
        names = list(found["values"])
        armor, half = names.index("survival: Armor"), names.index("survival: Half")
        for repeat in found["repeats_rolls"]:
            self.assertAlmostEqual(repeat[armor], 2 * repeat[half])
        relative = found["se_rolls"]["survival: Armor"] / found["values"]["survival: Armor"]
        self.assertAlmostEqual(relative, found["se_rolls"]["Stamina cost"] / found["values"]["Stamina cost"], places=2)
        self.assertEqual((found["trials"], len(found["repeats_rolls"]), len(found["repeats_shapes"])),
                         (3, se.BLOCKS, 3))
        self.assertEqual(recorder.samples, [])

    def test_no_noise_gives_no_error(self):
        _, found, _ = self.recorded(lambda k: 0.)
        self.assertTrue(all(abs(v) < 1e-9 for v in found["se_rolls"].values()))

    def test_an_unfinished_trial_is_unfinished_in_every_repeat(self):
        with se.recording() as recorder:
            def fail(*_):
                raise ValueError("Unfinished encounter at 300 s")
            trials = se.Trials(recorder, fail)
            with self.assertRaises(ValueError):
                trials.play()
            with self.assertRaisesRegex(ValueError, "Unfinished"):
                trials.replay(drop=(0, 2))()

    def test_repeats_make_the_calls_of_the_measurement(self):
        """gear_trials' own calculation, on two shapes: unchanged with a recorder, and rebuilt from its samples."""
        sheet = setup(char=dict(HP=2500, W_MIN=50., W_MAX=80., SPEED=2.4))
        trial = (sheet, ps.Encounter(mobs=mobs(2, leave=20.0)), ps.Start(mana=sheet.char["MANA"]))
        summary = dict(shapes=[{}, {}], pulls=2)
        ch = SimpleNamespace(model=SimpleNamespace(stat_steps=lambda *_: {
            "Stamina": ({"HP": 10}, 60), "Armor": ({"ARMOR": 1}, 100), "Hit (1%)": ({"HIT": 1}, 1)}))
        choice = dict(priority=[ps.JUDGE, ps.STRIKE, ps.FURY], reserve=False)

        def weights():
            with mock.patch.object(gear_trials.enemy_lifetimes, "dynamic_case", return_value=trial), \
                    mock.patch.object(le, "worn_devotion", return_value=0):
                return gear_trials.stat_weights(ch, summary, {}, sheet, choice, 0.5, runs=10, band="2-4 attackers")
        plain = weights()
        self.assertIsNotNone(plain)
        with se.recording(weights=True) as recorder:
            self.assertEqual(plain, weights())
        found = recorder.stats["2-4 attackers"]
        self.assertEqual(len(found["weights_rolls"]), 10)
        self.assertEqual(recorder.repeats(), {"2-4 attackers": dict(rolls=found["weights_rolls"],
                                                                    shapes=found["weights_shapes"])})
        self.assertFalse([k for k in recorder.result()["stats"]["2-4 attackers"] if k.startswith("weights_")])
        for repeat in found["weights_rolls"] + found["weights_shapes"]:
            self.assertEqual(repeat.keys(), plain.keys())
            self.assertEqual(repeat["survival"].keys(), plain["survival"].keys())
        # A repeat without a shape is the calculation on the other shapes, their raw damage included.
        light = (trial[0], ps.Encounter(mobs=mobs(1, leave=20.0)), trial[2])
        both = [(1.0, trial), (1.0, light)]
        with se.recording(weights=True) as recorder, \
                mock.patch.object(gear_trials, "_damage_share", wraps=gear_trials._damage_share) as share, \
                mock.patch.object(gear_trials.enemy_lifetimes, "dynamic_case", side_effect=[c for _, c in both]), \
                mock.patch.object(le, "worn_devotion", return_value=0):
            gear_trials.stat_weights(ch, summary, {}, sheet, choice, 0.5, runs=10, band="2-4 attackers")
        self.assertEqual([len(c.args[0]) for c in share.call_args_list], [2] * 11 + [1, 1])
        self.assertEqual([len(c.args[0][0][1][1].mobs) for c in share.call_args_list[-2:]], [1, 2])
        # A calculation left whole is the measurement itself.
        with se.recording() as recorder, mock.patch.object(se.Trials, "replay", lambda s, **_: _whole(s)):
            weights()
        for name, error in recorder.stats["2-4 attackers"]["se_rolls"].items():
            self.assertAlmostEqual(error, 0, msg=name)


def _whole(trials):
    made = iter(trials.made)
    return lambda *_: next(made).row()


class Written(unittest.TestCase):
    def test_the_file_is_plain_json(self):
        with se.recording() as recorder:
            se.start_band("1 attacker")
            rows = [le.measure(cases(1), (order, False), 0.5, 1, 7) for order in (ORDER, SHORT)]
            se.compare("order", ((ORDER, True), (SHORT, False)), rows, (SHORT, False))
        with tempfile.TemporaryDirectory() as folder:
            recorder.write(Path(folder) / "sampling-errors.json")
            saved = json.loads((Path(folder) / "sampling-errors.json").read_text(encoding="utf-8"))
        found, = saved["comparisons"]
        self.assertEqual(found["reference"], " > ".join(ORDER) + " (keeps Holy Shield mana)")
        self.assertEqual(found["picked"], " > ".join(SHORT))
        self.assertIsNone(found["alternatives"][0]["survival"]["se_pulls"])
        self.assertIn("| 1 attacker | order | " + " > ".join(SHORT), sampling_report.describe(saved))


class StoredErrors(unittest.TestCase):
    @staticmethod
    def run_of(errors, noise=.01):
        return {(0, "Armor", "level"): [(e, 1.) for e in errors],
                (0, "Armor", run_predictions.hr.RESEED): [(noise, 1.) for _ in errors]}

    def test_whole_runs_are_drawn_and_a_lone_group_stands_out(self):
        runs = [self.run_of([.1, .1]) for _ in range(7)] + [self.run_of([3.])]
        found = error_ranges.ranges(runs, run_predictions.errors_from)
        armor = found["stats"]["Armor"]
        self.assertEqual(armor["error"], run_predictions.errors_from(error_ranges._pooled(runs))["Armor"]["error"])
        self.assertGreater(armor["top_group"], .95)
        self.assertEqual(armor["low"], .1)             # draws without the odd run
        self.assertGreater(armor["high"], armor["error"])
        self.assertEqual(armor["without_one"][0], .1)
        self.assertEqual(found, error_ranges.ranges(runs, run_predictions.errors_from))

    def test_groups_of_a_run_stay_together(self):
        """Two runs of two groups each: every draw holds both groups of a run, so only three tables are possible."""
        runs = [self.run_of([.1, .1], 0.), self.run_of([.2, .4], 0.)]
        seen = set()

        def estimate(pairs):
            seen.add(tuple(sorted(a for a, _ in pairs[0, "Armor", "level"])))
            return run_predictions.errors_from(pairs)
        error_ranges.ranges(runs, estimate, draws=50)
        self.assertEqual({len(x) for x in seen}, {2, 4})
        self.assertLessEqual({x for x in seen if len(x) == 4},
                             {(.1, .1, .1, .1), (.1, .1, .2, .4), (.2, .2, .4, .4)})

    def test_an_error_inside_the_noise_is_counted_as_absent(self):
        runs = [self.run_of([.5], .1), self.run_of([.1], .5)]
        armor = error_ranges.ranges(runs, run_predictions.errors_from)["stats"].get("Armor")
        self.assertIsNone(armor)                       # equal error and noise: the table has no Armor
        runs[0] = self.run_of([.6], .1)
        self.assertGreater(error_ranges.ranges(runs, run_predictions.errors_from)["stats"]["Armor"]["absent"], .1)


if __name__ == "__main__":
    unittest.main()
