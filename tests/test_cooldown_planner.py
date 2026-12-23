"""The comparison of ways to spend long cooldowns (tools/cooldown_planner.py), its report and its command."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import cooldown_runs, fpl_common, run_trials
from test_cooldown_spends import ORDERS, SPENDS, pull, visit
from test_pull_sim import setup
from tools import cooldown_learning as cl, cooldown_planner as cp, cooldown_report as cr, cooldown_spends as cs

ps = cs.ps
DAY = 86400.0
NAMES = [ps.BULWARK, cs.HEALING_POTION]
CHAR = setup().char
SEEN = dict(taken=1000.0, low=0.5, bulwark=0.0, fight=None)


def recorded(day, *swings, n=3, level=None, boss=None):
    """A visit on a day with one pull a minute whose enemies hit this hard."""
    v = visit(*(pull(DAY * day + 60.0 * i, swing=swing, n=n, seconds=12.0, boss=boss if i == 2 else None)
                for i, swing in enumerate(swings)))
    if level:
        v = replace(v, pulls=[replace(p, setup=replace(p.setup, char={**p.setup.char, "LEVEL": level}))
                              for p in v.pulls])
    return replace(v, name=f"Day {day}", logged=[SEEN] * len(v.pulls))


MILD = (150, 200, 150, 250, 150, 200, 150, 150)
HARD = (150, 900, 150, 250, 800, 200, 150, 700)
DEADLY = (3000,) * 8


def study(*visits, scored=None, trials=2, **kw):
    return cp.Study(list(visits), [len(visits) - 1] if scored is None else scored, ORDERS, SPENDS, CHAR, trials, **kw)


class Sample(unittest.TestCase):
    def test_a_rule_learns_only_from_visits_that_ended_before(self):
        low = CHAR["LEVEL"] - run_trials.MAX_LEVELS_BELOW
        long = recorded(3, *MILD)
        long.pulls[-1] = replace(long.pulls[-1], at=4 * DAY + 5)
        s = study(recorded(1, *MILD, level=low - 1), recorded(2, *MILD, level=low), long, recorded(4, *MILD),
                  recorded(5, *MILD))
        self.assertEqual([s.earlier(v) for v in range(1, 5)], [[0], [1], [1], [1, 2, 3]])
        self.assertEqual(s.earlier(), [1, 2, 3, 4])

    def test_enemies_far_below_you_teach_nothing(self):
        old = recorded(1, *MILD)
        old.pulls = [replace(p, encounter=replace(p.encounter, mobs=[replace(m, level=10) for m in p.encounter.mobs]))
                     for p in old.pulls]
        self.assertEqual(study(old, recorded(2, *MILD)).earlier(1), [])

    def test_visits_without_pulls_or_a_healer_are_left_out(self):
        alone = replace(recorded(1, *MILD), pulls=[pull(DAY + 60.0 * i, healer=None) for i in range(8)])
        empty, short = cs.Visit("Empty", []), recorded(2, 150, 150)
        with self.assertRaisesRegex(fpl_common.Stop, "none of the 3 recorded visits has a healer, at least 8 pulls"):
            cp.study_of([alone, empty, short], SPENDS, ORDERS, CHAR, 1)
        with self.assertRaisesRegex(fpl_common.Stop, "none of the 0"):
            cp.study_of([], SPENDS, ORDERS, CHAR, 1)
        got = cp.study_of([alone, empty, recorded(3, *MILD, level=10), recorded(4, *MILD), recorded(5, *MILD)], SPENDS,
                          ORDERS, CHAR, 1, last=1)
        self.assertEqual(([v.name for v in got.visits], got.scored), (["Day 3", "Day 4", "Day 5"], [2]))

    def test_pulls_fall_into_the_bands_of_the_gear_scores(self):
        for n, boss in ((1, None), (4, None), (5, None), (1, "Boss")):
            theirs = cooldown_runs.Pull(0, 1, "Test", boss=boss, enemies=list(range(n)))
            self.assertEqual(cp.kind(pull(0.0, n=n, boss=boss)), cooldown_runs.band(theirs))


class Ways(unittest.TestCase):
    def test_a_kit_changes_one_cooldown_and_keeps_the_order(self):
        rule = cs.Rule(cs.HEALING_POTION, (0.5,) * 3)
        names = [r.name for r in cp.kit(cs.HEALING_POTION, rule)]
        self.assertEqual(names, [ps.BULWARK, ps.LAY_ON_HANDS, ps.DIVINE_SHIELD, cs.HEALING_POTION, cs.CLOUD])
        self.assertNotIn(ps.BULWARK, [r.name for r in cp.kit(ps.BULWARK, None)])
        self.assertEqual(cp.kit(ps.BULWARK, cs.ladder()[ps.BULWARK]), cp.kit())

    def test_whole_kits_keep_the_habit_where_nothing_was_fitted(self):
        rule = cs.Rule(ps.BULWARK, (0.4,) * 3)
        got = cp.kits({ps.BULWARK: {"fitted": rule, "fitted, boss known": rule}})
        self.assertEqual(got["all fitted"], cp.kit(ps.BULWARK, rule))
        self.assertEqual([r.name for r in got["fitted, no immunity"]], [ps.BULWARK, ps.LAY_ON_HANDS, cs.CLOUD])
        self.assertEqual(got["nothing"], ())
        self.assertEqual({r.name for r in got["every cue"]}, set(cs.ladder()))
        self.assertNotIn("all fitted", cp.kits({ps.BULWARK: {}}))

    def test_on_cooldown_waits_until_a_restore_fits(self):
        self.assertEqual(cp.on_cooldown(ps.BULWARK, SPENDS, CHAR).limits, (2.0,) * 3)
        self.assertEqual(cp.on_cooldown(cs.CLOUD, SPENDS, CHAR).limits, (1,))
        self.assertEqual(cp.on_cooldown(cs.HEALING_POTION, SPENDS, dict(HP=4000, MANA=3000)).limits, (0.75,) * 3)
        self.assertEqual(cp.on_cooldown(cs.MANA_POTION, SPENDS, dict(HP=4000, MANA=3000)).limits, (0.6,) * 3)

    def test_bosses_only_is_the_cue_or_the_first_use_on_boss_pulls(self):
        self.assertEqual(cp.simple_ways(ps.BULWARK, SPENDS, CHAR)["bosses only"].limits, (0.7,) * 3)
        potion = cp.simple_ways(cs.HEALING_POTION, SPENDS, CHAR)
        self.assertNotIn("cue", potion)
        self.assertEqual((potion["habit"], potion["bosses only"].where), (None, "boss"))
        self.assertEqual(cp.simple_ways(cs.CLOUD, SPENDS, CHAR)["bosses only"], cs.habit()[cs.CLOUD])


class Evaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.study = study(recorded(1, *HARD), recorded(2, *HARD, boss="Boss"), recorded(3, *MILD), scored=[1, 2])
        cls.doc = cp.evaluate(cls.study, NAMES)

    def limits(self, *visits, scored):
        """What the fitted ways of the scored visit use."""
        doc = cp.evaluate(study(*visits, scored=[scored]), NAMES)
        return [doc["cooldowns"][n]["limits"] for n in NAMES]

    def test_the_scored_and_later_visits_cannot_change_a_choice(self):
        first = recorded(1, *HARD)
        expected = self.limits(first, recorded(2, *MILD), scored=1)
        self.assertEqual(expected, self.limits(first, recorded(2, *DEADLY), recorded(3, *DEADLY), scored=1))
        # The visit before does change it, so the comparison above is not empty.
        self.assertNotEqual(expected, self.limits(recorded(1, *MILD), recorded(2, *MILD), scored=1))

    def test_ways_with_the_same_rules_are_the_same_play(self):
        ways = self.doc["cooldowns"][ps.BULWARK]["ways"]
        self.assertEqual(ways["cue"]["by_visit"], ways["habit"]["by_visit"])
        self.assertEqual(set(ways["cue"]["change"].values()), {(0.0, 0.0)})
        self.assertFalse(ways["cue"]["better"] or ways["cue"]["worse"])

    def test_a_way_is_compared_with_the_habit_on_the_same_dice(self):
        ways = self.doc["cooldowns"][ps.BULWARK]["ways"]
        for i, v in enumerate(self.study.scored):
            seen = self.study.visits[v]
            for way, rules in (("never", cp.kit(ps.BULWARK, None)), ("habit", cp.kit())):
                costs = [sum(o.cost for o in cs.play(seen, ORDERS, rules, SPENDS, k, cp.SEEDS * v)) for k in range(2)]
                self.assertAlmostEqual(ways[way]["by_visit"][i]["survival"], sum(costs) / 2)
        saved = [b["survival"] - a["survival"] for a, b in zip(ways["never"]["by_visit"], ways["habit"]["by_visit"])]
        used = [row["uses"] for row in ways["habit"]["by_visit"]]
        self.assertGreater(sum(used), 0)
        self.assertAlmostEqual(ways["never"]["change"]["uses"][0], -sum(used) / 2)
        mean, error = ways["never"]["change"]["survival"]
        self.assertAlmostEqual(mean, -sum(saved) / 2)
        self.assertAlmostEqual(error, abs(saved[0] - saved[1]) / 2)

    def test_hindsight_is_the_ceiling_and_a_known_route_never_sees_its_dice(self):
        ways = self.doc["cooldowns"][ps.BULWARK]["ways"]
        for way, row in ways.items():
            self.assertLessEqual(row["saved"], ways["hindsight"]["saved"] + 1e-9, way)
        self.assertEqual((cr.captured(ways, "never"), cr.captured(ways, "hindsight")), (0.0, 1.0))
        cp._adopt(self.study)
        made, _, planned = cp._table((1, ps.BULWARK, True))
        self.assertEqual(planned["route known"][0], cs.Route(ps.BULWARK, cl.route(made, [1])))
        self.assertEqual(planned["route known"][1], cs.Route(ps.BULWARK, cl.route(made, [0])))

    def test_two_workers_find_the_same_as_one(self):
        self.assertEqual(json.dumps(cp.evaluate(self.study, NAMES[:1], workers=2)),
                         json.dumps(cp.evaluate(self.study, NAMES[:1])))

    def test_the_report_shows_every_way_and_every_limit(self):
        text = cr.report(json.loads(json.dumps(self.doc)))
        self.assertIn("2 recorded visits near level", text)
        self.assertEqual([line.split(":")[0] for line in text.split("\n") if ": keep the habit." in line or
                          ": spend it " in line], [f"- {name}" for name in NAMES])
        for name in NAMES:
            section = text.split(f"## {name}\n")[1].split("\n## ")[0]
            for way in ("habit", "never", "on cooldown", "fitted", "route known", "hindsight"):
                self.assertRegex(section, rf"\| {way} \| [+-]?\d")
            self.assertIn("| The next visit |", section)
        self.assertRegex(text, r"\| nothing \| [+-].* \| 0\.0 \| -\d.* \| 0\.0 \|")
        self.assertNotIn("nan", text)

    def test_a_first_visit_says_that_there_is_nothing_to_learn_from(self):
        doc = cp.evaluate(study(recorded(1, *HARD), trials=1), NAMES[:1])
        self.assertEqual(doc["missing"], [])
        text = cr.report({**doc, "missing": [cs.CLOUD]})
        self.assertIn(f"That snapshot does not show {cs.CLOUD}, so the report leaves it out.", text)
        self.assertIn("No scored visit has an earlier visit to learn from", text)
        self.assertIn("One visit gives no error over visits, so there is no verdict.", text)
        for word in ("±", "better survival", "worse survival"):
            self.assertNotIn(word, text.split("## Whole kits")[1])
        self.assertNotIn("fitted", doc["cooldowns"][ps.BULWARK]["ways"])
        self.assertIn("| hindsight |", text)

    def test_the_cloud_is_tried_where_enemies_die_from_damage(self):
        s = study(recorded(1, *MILD), recorded(2, *MILD))
        self.assertEqual((s.world(cs.CLOUD), s.world(ps.BULWARK), s.world()), ("fights", "recorded", "recorded"))
        self.assertEqual(replace(s, fights=True).world(ps.BULWARK), "fights")
        fight = replace(s.visits[1].pulls[0].encounter, max_seconds=99.0)
        s.visits[1].logged = [dict(SEEN, fight=fight), *[SEEN] * 7]
        self.assertEqual([p.encounter.max_seconds for p in s.stage(1, "fights").pulls], [99.0] + [12.0] * 7)
        self.assertEqual(s.stage(1, "recorded").pulls[0].encounter.max_seconds, 12.0)


class Words(unittest.TestCase):
    def test_limits(self):
        for limits, signal, text in (((0.7, 0.7, 0.7), "health", "70%"), ((2.0, 0.5, None), "health", "at once / 50% / never"),
                                     ((None,), "attackers", "never"), ((1,), "attackers", "at once"),
                                     ((3, 5), "attackers", "from 3 attackers / from 5 attackers")):
            self.assertEqual(cr.limits_text(limits, signal), text)

    def test_a_verdict_says_what_decided_it(self):
        def row(cost, error, better=False, worse=False):
            return dict(change=dict(survival=(cost, error)), better=better, worse=worse)
        self.assertEqual(cr.verdict(row(-1.0, 0.1, better=True), "cue"), "better survival")
        self.assertEqual(cr.verdict(row(1.0, 0.1, worse=True), "cue"), "worse survival")
        self.assertEqual(cr.verdict(row(-0.1, 0.1, better=True), "cue"), "survival tied, more threat")
        self.assertEqual(cr.verdict(row(-0.1, 0.1), "cue"), "no difference beyond the error")
        self.assertEqual(cr.change((-0.5, 0.125), scale=-1), "+0.50 ± 0.25")


    def test_the_advice_follows_the_fitted_rule_and_only_names_the_others(self):
        def row(cost, error, threat=0.0, **verdict):
            return dict(change=dict(survival=(cost, error), threat=(threat, 1.0)), better=False, worse=False, **verdict)
        better = {"better": True}
        found = dict(signal="health", next=dict(fitted=dict(limits=(0.6, None, 2.0))),
                     ways={"habit": row(0, 0), "fitted": {**row(-1.0, 0.1), **better}, "cue": row(0, 0)})
        self.assertEqual(cr.advice("X", found), "X: spend it by your health, under 60% with one attacker, not at all with "
                         "2-4, at once with 5 or more. The fitted rule saved survival cost (+1.00 ± 0.20 pools a visit, "
                         "threat +0 ± 2).")
        found["ways"]["fitted"] = {**row(-0.1, 0.1, 500.0), **better}
        self.assertIn("was as safe as the habit and made more threat (+0.10 ± 0.20 pools a visit, threat +500 ± 2)",
                      cr.advice("X", found))
        found["ways"].update(fitted=row(-0.1, 0.1), hindsight={**row(-9, 0.1), **better})
        self.assertNotIn("beat the habit", cr.advice("X", found))
        found["ways"]["cue"] = {**row(-2.0, 0.1), **better}
        self.assertRegex(cr.advice("X", found), '^X: keep the habit. .* nothing beyond the error .* "cue" beat the habit, but')
        found["ways"]["fitted"] = {**row(1.0, 0.1), "worse": True}
        self.assertIn("X: keep the habit. The fitted rule cost survival (-1.00", cr.advice("X", found))
        for limits, signal, words in (((None,) * 3, "mana", "never"), ((0.3,) * 3, "mana", "when your mana is under 30%"),
                                      ((2.0,) * 3, "health", "as soon as it is ready"), ((None,), "attackers", "never"),
                                      ((3,), "attackers", "when 3 or more enemies attack you")):
            self.assertEqual(cr.spend_text(limits, signal), words)

    def test_a_measure_the_log_lacks_leaves_a_dash(self):
        self.assertEqual(cr._accuracy_row(dict(pulls=1, taken_log=0, taken=0.0, deaths=0.0))[1:5], ["-"] * 4)


class Command(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "result.json"
            script = Path(__file__).resolve().parent / "cooldown_fixture.py"
            run = subprocess.run([sys.executable, str(script), str(out)], capture_output=True, text=True, timeout=600,
                                 env={**os.environ, "TZ": "EST5EDT", "PYTHONHASHSEED": "0"}, check=False)
            if run.returncode:
                raise AssertionError(f"cooldown_fixture.py failed:\n{run.stderr[-3000:]}")
            cls.result = json.loads(out.read_text(encoding="utf-8"))

    def test_a_visit_too_short_and_a_missing_snapshot_give_a_clear_answer(self):
        status, said = self.result["short"]
        self.assertEqual(status, 2)
        self.assertIn("none of the 1 recorded visits has a healer, at least 9 pulls and enemies near level 51", said)
        status, said = self.result["missing"]
        self.assertEqual(status, 2)
        self.assertIn("no export with a whole snapshot", said)

    def test_the_command_reads_the_log_and_reports_the_visit(self):
        status, said = self.result["full"]
        self.assertEqual(status, 0, said)
        seen, = self.result["numbers"]["visits"]
        self.assertEqual((seen["name"], seen["pulls"], seen["level"], seen["earlier"]), ("Maraudon, 2026-12-14", 8, 50, 0))
        self.assertIn("No earlier visit to learn from: Maraudon, 2026-12-14.", self.result["report"])
        self.assertIn("Your level, cooldowns and potions are those of snapshot #216 ", self.result["report"])

    def test_the_replay_of_the_casts_made_stays_near_the_log(self):
        got, = self.result["numbers"]["accuracy"]
        # Two trials of eight pulls: the simulated damage is within a sixth of the log's and the lowest health within ten
        # points a pull (a judgement; 24 trials of the eight visits of December 2026 gave 2% and 6 points).
        self.assertLess(abs(got["taken"] / got["taken_log"] - 1), 0.17)
        self.assertLess(got["low_off"] / got["lows"], 0.10)


if __name__ == "__main__":
    unittest.main()
