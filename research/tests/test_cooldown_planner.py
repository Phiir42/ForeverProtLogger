"""The comparison of ways to spend long cooldowns (research/cooldown_planner.py), its report and its command."""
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
from research import cooldown_answers as ca, cooldown_learning as cl, cooldown_planner as cp, cooldown_report as cr
from research import cooldown_spends as cs, cooldown_visits as cv

ps = cs.ps
DAY = 86400.0
NAMES = [ps.BULWARK, cs.HEALING_POTION]
CHAR = setup().char
SEEN = dict(taken=1000.0, low=0.5, died=False, bulwark=0.0, fight=None)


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

    def test_every_visit_is_played_with_todays_cooldowns_and_its_own_potions(self):
        drank = recorded(1, *MILD)
        first = drank.pulls[0]
        drank.pulls[0] = replace(first, recorded=[(4.0, "Healing Potion", None)],
                                 encounter=replace(first.encounter, self_heals=((4.0, 700.0),)))
        today = {**SPENDS, ps.DIVINE_SHIELD: replace(SPENDS[ps.DIVINE_SHIELD], cooldown=77.0)}
        s = cp.study_of([drank, recorded(2, *MILD)], today, ORDERS, CHAR, 1)
        for v in s.visits:
            self.assertEqual({p.setup.spells[ps.DIVINE_SHIELD].cooldown for p in v.pulls}, {77.0})
        potion = cs.Planned(cs.HEALING_POTION, ((0, 4.0),))
        self.assertEqual([s.habit(v).get(cs.HEALING_POTION) for v in (0, 1)], [potion, None])
        self.assertEqual(s.visits[0].pulls[0].encounter.self_heals, ())
        # A potion you don't carry today stays in the pull as recorded.
        none = {n: spend for n, spend in SPENDS.items() if n != cs.HEALING_POTION}
        s = cp.study_of([drank], none, ORDERS, CHAR, 1)
        self.assertEqual((s.visits[0].drinks, s.visits[0].pulls[0].encounter.self_heals), ((), ((4.0, 700.0),)))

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
        got = cp.kits(cs.habit(), {ps.BULWARK: {"fitted": rule, "fitted, boss known": rule}})
        self.assertEqual(got["all fitted"], cp.kit(ps.BULWARK, rule))
        self.assertEqual([r.name for r in got["fitted, no immunity"]], [ps.BULWARK, ps.LAY_ON_HANDS, cs.CLOUD])
        self.assertEqual(got["nothing"], ())
        self.assertNotIn("all fitted", cp.kits(cs.habit(), {ps.BULWARK: {}}))

    def test_the_cue_kits_change_the_cues_and_nothing_else(self):
        potion = cs.Planned(cs.MANA_POTION, ((3, 9.0),))
        habit = {**cs.habit(), cs.MANA_POTION: potion}
        got = cp.kits(habit, {})
        self.assertEqual(got["every cue"], (*cs.ladder().values(), potion, habit[cs.CLOUD]))
        raised = [way for way in got if way.startswith("Lay on Hands at")]
        self.assertEqual(raised, [f"Lay on Hands at {share}%" for share in (30, 40, 50, 60)])
        for way in raised:
            changed = [(a, b) for a, b in zip(got["every cue"], got[way], strict=True) if a != b]
            self.assertEqual(changed, [(cs.ladder()[ps.LAY_ON_HANDS], cs.Rule(ps.LAY_ON_HANDS, (int(way[-3:-1]) / 100,) * 3))])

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
        cls.study.visits[1].windows = [dict(at=2 * DAY, name=ps.DIVINE_SHIELD, seconds=12.0, swings=1000.0, other=0.0,
                                            group=500.0, deaths=1)]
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
            for way, rules in (("never", cp.kit(ps.BULWARK)), ("habit", cp.kit())):
                costs = [sum(o.cost for o in cs.play(seen, ORDERS, rules, SPENDS, k, cp.SEEDS * v)) for k in range(2)]
                self.assertAlmostEqual(ways[way]["by_visit"][i]["survival"], sum(costs) / 2)
        saved = [b["survival"] - a["survival"] for a, b in zip(ways["never"]["by_visit"], ways["habit"]["by_visit"])]
        used = [row["uses"] for row in ways["habit"]["by_visit"]]
        self.assertGreater(sum(used), 0)
        self.assertAlmostEqual(ways["never"]["change"]["uses"][0], -sum(used) / 2)
        mean, error = ways["never"]["change"]["survival"]
        self.assertAlmostEqual(mean, -sum(saved) / 2)
        self.assertAlmostEqual(error, abs(saved[0] - saved[1]) / 2)

    def test_a_plan_in_hindsight_knows_its_own_dice_and_a_known_route_never_does(self):
        name = cs.HEALING_POTION
        found = self.doc["cooldowns"][name]
        ways = found["ways"]
        # The share of hindsight counts from not using the cooldown. The habit already has a part of it with Bulwark.
        bulwark = self.doc["cooldowns"][ps.BULWARK]["ways"]
        self.assertEqual([(cr.captured(w, "never"), cr.captured(w, "hindsight")) for w in (ways, bulwark)], [(0.0, 1.0)] * 2)
        self.assertGreater(cr.captured(bulwark, "habit"), 0)
        cp._adopt(self.study)
        made, _, planned, added = cp._table((1, name, True))
        plans = [cl.hindsight(made, k) for k in range(2)]
        self.assertEqual(planned["hindsight"], [plan for plan, _ in plans])
        self.assertNotEqual(*planned["hindsight"])
        self.assertAlmostEqual(added, sum(worth for _, worth in plans) / 2)
        self.assertAlmostEqual(found["added_hindsight"][0], added)
        self.assertEqual(planned["route known"][0], cs.Route(name, cl.route(made, [1])))
        self.assertEqual(planned["route known"][1], cs.Route(name, cl.route(made, [0])))
        # Each plan is played in the trial it was made for.
        costs = [sum(o.cost for o in cs.play(self.study.visits[1], ORDERS, (*cp.kit(name), plan), SPENDS, k, cp.SEEDS))
                 for k, (plan, _) in enumerate(plans)]
        self.assertAlmostEqual(ways["hindsight"]["by_visit"][0]["survival"], sum(costs) / 2)

    def test_one_limit_is_learned_from_earlier_visits_as_the_fitted_limits_are(self):
        found = self.doc["cooldowns"][ps.BULWARK]
        for row in (*found["limits"], found["next"]):
            self.assertEqual(len(set(row["one limit"]["limits"])), 1)
        cp._adopt(self.study)
        prior = [(self.study.visits[0].level, cp._table((0, ps.BULWARK, False))[1]["attackers"])]
        self.assertEqual(found["limits"][0]["one limit"]["limits"],
                         cl.learn(prior, CHAR["LEVEL"], SPENDS[ps.BULWARK], "attackers", same=True))
        # The cloud's rule has one limit anyway.
        self.assertEqual(set(cp.fitted_ways(self.study, {(0, cs.CLOUD): self.cloud()}, cs.CLOUD, 1)),
                         {"now against later", "fitted", "fitted, boss known"})

    def cloud(self):
        cp._adopt(self.study)
        return cp._table((0, cs.CLOUD, False))

    def test_the_cues_are_compared_with_the_installed_share_of_lay_on_hands(self):
        cues, kits = self.doc["cues"]["ways"], self.doc["kits"]["ways"]
        self.assertEqual(list(cues), ["every cue", *(f"Lay on Hands at {share}%" for share in (30, 40, 50, 60))])
        for share in (30, 60):
            got = {r.name: r for r in cp.kits(cs.habit(), {})[f"Lay on Hands at {share}%"]}
            installed = {r.name: r for r in cp.kits(cs.habit(), {})["every cue"]}
            self.assertEqual(got.pop(ps.LAY_ON_HANDS), replace(installed.pop(ps.LAY_ON_HANDS), limits=(share / 100,) * 3))
            self.assertEqual(got, installed)
        for way, row in cues.items():
            self.assertAlmostEqual(row["change"]["survival"][0],
                                   kits[way]["change"]["survival"][0] - kits["every cue"]["change"]["survival"][0])

    def test_the_groups_part_of_the_cost_is_split_by_the_number_of_enemies(self):
        v = visit(*(pull(300.0 * i, n=n, swing=200.0, boss="Boss" if n == 5 else None) for i, n in enumerate((1, 3, 5))))
        played = cs.play(v, ORDERS, [cs.Rule(ps.DIVINE_SHIELD, (2.0,) * 3)], SPENDS, 0)
        total = cp.summary(v, played)
        self.assertEqual([total[f"turned {n}"] for n in ("1", "2-4", "5+")], [o.turned for o in played])
        self.assertAlmostEqual(total["turned"], sum(o.turned for o in played))
        self.assertGreater(min(o.turned for o in played), 0)
        row = self.doc["cooldowns"][ps.BULWARK]["ways"]["habit"]["by_visit"][0]
        self.assertLessEqual({"turned 1", "turned 2-4", "turned 5+"}, set(row))

    def test_a_cooldown_is_down_until_it_returns_or_the_visit_ends(self):
        v = visit(*(pull(500.0 * i) for i in range(3)))
        length = v.end - v.start
        blank = cs.play(v, ORDERS, (), SPENDS, 0)

        def share(*uses):
            """uses: (index of the pull, second in it) of each use."""
            played = [o._replace(uses=tuple((t, ps.BULWARK, 1) for pull_, t in uses if pull_ == i)) for i, o in enumerate(blank)]
            return cp.cooling(v, played, {ps.BULWARK: cs.Spend(ps.BULWARK, cooldown=240.0)}).get(ps.BULWARK, 0.0)
        self.assertEqual(share(), 0.0)
        self.assertAlmostEqual(share((0, 5.0), (1, 5.0)), 480.0 / length)
        self.assertAlmostEqual(share((2, 5.0)), (length - 1005.0) / length)
        row = self.doc["cues"]["ways"]["Lay on Hands at 60%"]
        uses = sum(n for name, _, n in row["uses"] if name == ps.LAY_ON_HANDS)
        self.assertGreater(row["cooling"][ps.LAY_ON_HANDS], 0)
        self.assertLessEqual(row["cooling"][ps.LAY_ON_HANDS], min(1.0, uses))

    def test_the_logged_immunities_check_the_price(self):
        self.assertEqual((self.doc["windows"]["uses"], self.doc["windows"]["logged"], self.doc["windows"]["deaths"]),
                         (1, 500.0, 1))
        self.assertAlmostEqual(self.doc["windows"]["charged"], cs.turned_on_group(1000.0, 0.0))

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
        # What the saving rests on stands beside the answers, and hindsight is not called a ceiling.
        answer = text.split("## Answer\n")[1].split("\n## ")[0]
        self.assertIn("The saving was earned with the limits of each visit, learned from the visits before it.", answer)
        self.assertRegex(answer, r"about one in \d+ would still pass it by chance, and about \d+% of such reports "
                                  "would find")
        self.assertIn("tied within 2% of the lower survival cost and then within 8% of the threat", answer)
        self.assertNotIn("ceiling", text)
        cues = text.split("## Lay on Hands at another share of health\n")[1].split("\n## ")[0]
        self.assertEqual([line.split(" | ")[0] for line in cues.split("\n") if line.startswith("| ")],
                         ["| Under", "| 20%", "| 30%", "| 40%", "| 50%", "| 60%"])
        self.assertIn(ca.HEALER, cues)
        # Both what the installed cues save against the habit and what each other share saves against them.
        at_50 = next(line for line in cues.split("\n") if line.startswith("| 50%")).split(" | ")
        for column, group in ((1, "cues"), (3, "kits")):
            saved = self.doc[group]["ways"]["Lay on Hands at 50%"]["change"]["survival"]
            self.assertEqual(at_50[column], ca.change(saved, scale=-1))

    def test_the_report_of_an_immunity_names_its_price(self):
        s = study(recorded(1, *HARD[:3]), recorded(2, *HARD[:3]), recorded(3, *HARD[:3]), scored=[1, 2], trials=1)
        # Noon in UTC, so that the local date is the same on every PC that runs this.
        s.visits[0].windows = [dict(at=1.5 * DAY, name=ps.DIVINE_SHIELD, seconds=12.0, swings=1000.0, other=100.0,
                                    group=900.0, deaths=2)]
        names = [ps.DIVINE_SHIELD, ps.PROTECTION]
        text = cr.report(json.loads(json.dumps(cp.evaluate(s, names))))
        price = text.split("## What an immunity costs the group\n")[1].split("\n## ")[0]
        self.assertIn("show 1 use in a fight, 1970-01-02 to 1970-01-02, 12 seconds together. That price comes to "
                      f"{cs.turned_on_group(1000.0, 100.0):,.0f} damage for them, and the enemies dealt the group 900 "
                      "more "
                      "than in as many seconds before. 2 other members died in 1 of them.", price)
        for name in names:
            self.assertRegex(price, rf"\| {name} \| \w+ \|")
        self.assertIn("20 of 20 casts", text.split(f"## {ps.PROTECTION}\n")[1])
        self.assertNotIn("20 of 20 casts", text.split(f"## {ps.DIVINE_SHIELD}\n")[1].split("\n## ")[0])
        self.assertIn("- all fitted: Divine Shield and Blessing of Protection at the fitted limits, the rest as the habit", text)
        # Without an immunity in the report there is nothing to price.
        self.assertNotIn("## What an immunity costs", cr.report(json.loads(json.dumps(self.doc))))

    def test_the_report_counts_the_potions_of_the_logs(self):
        v = recorded(2, *HARD, boss="Boss")
        for i in (1, 2):
            v.pulls[i] = replace(v.pulls[i], recorded=[(4.0, "Healing Potion", None), (5.0, cs.SATCHEL, None)])
        s = cp.study_of([recorded(1, *HARD), v], SPENDS, ORDERS, CHAR, 1, last=1)
        text = cr.report(json.loads(json.dumps(cp.evaluate(s, [cs.HEALING_POTION]))))
        self.assertIn("You drank 2 potions of this kind in the pulls of these visits, 2.0 a visit and 1 on bosses. "
                      "The habit drinks one at the same seconds. What you got from 2 uses of the Satchel of Potions "
                      "stays in every way.",
                      text)

    def test_a_first_visit_says_that_there_is_nothing_to_learn_from(self):
        doc = cp.evaluate(study(recorded(1, *HARD), trials=1), NAMES[:1])
        self.assertEqual(doc["missing"], [])
        text = cr.report({**doc, "missing": [cs.CLOUD]})
        self.assertIn(f"That snapshot does not show {cs.CLOUD}, so the report leaves it out.", text)
        self.assertIn("## Lay on Hands at another share", text)
        self.assertNotIn("## Lay on Hands at another share", cr.report({**doc, "missing": [ps.LAY_ON_HANDS]}))
        self.assertIn("No scored visit has an earlier visit to learn from", text)
        self.assertIn("One visit gives no error over visits, so there is no verdict.", text)
        for word in ("±", "better survival", "worse survival"):
            self.assertNotIn(word, text.split("## Whole kits")[1])
        self.assertNotIn("fitted", doc["cooldowns"][ps.BULWARK]["ways"])
        self.assertIn("| hindsight |", text)

    def test_a_rule_that_only_one_visit_could_learn_has_no_error(self):
        s = study(recorded(1, *HARD[:3]), recorded(2, *HARD[:3]), scored=[0, 1], trials=1)
        text = cr.report(json.loads(json.dumps(cp.evaluate(s, NAMES[:1]))))
        answer = text.split("## Answer\n")[1].split("\n## ")[0]
        self.assertIn("- Templar's Bulwark: keep the habit. Only one visit had an earlier one to learn from, so the "
                      "fitted rule "
                      "has no error (", answer)
        self.assertNotIn("by chance", answer)
        self.assertNotIn("beyond the error", answer)

    def test_the_cloud_is_tried_where_enemies_die_from_damage(self):
        s = study(recorded(1, *MILD), recorded(2, *MILD))
        self.assertEqual((s.world(cs.CLOUD), s.world(ps.BULWARK), s.world()), ("fights", "recorded", "recorded"))
        self.assertEqual(replace(s, fights=True).world(ps.BULWARK), "fights")
        fight = replace(s.visits[1].pulls[0].encounter, max_seconds=99.0)
        s.visits[1].logged = [dict(SEEN, fight=fight), *[SEEN] * 7]
        self.assertEqual([p.encounter.max_seconds for p in s.stage(1, "fights").pulls], [99.0] + [12.0] * 7)
        self.assertEqual(s.stage(1, "recorded").pulls[0].encounter.max_seconds, 12.0)


class Accuracy(unittest.TestCase):
    def test_a_death_that_the_log_shows_counts_without_a_health_reading(self):
        v = recorded(1, *MILD[:3])
        v.logged[:] = [dict(SEEN, low=None, died=True), dict(SEEN, low=0.0, died=True), dict(SEEN, low=0.4, died=False)]
        got = cv.accuracy((v, 1, 0))
        self.assertEqual((got["deaths_log"], got["pulls"]), (2, 3))


class Words(unittest.TestCase):
    def test_limits(self):
        for limits, signal, text in (((0.7, 0.7, 0.7), "health", "70%"), ((2.0, 0.5, None), "health", "at once / 50% / never"),
                                     ((None,), "attackers", "never"), ((1,), "attackers", "at once"),
                                     ((3, 5), "attackers", "from 3 attackers / from 5 attackers")):
            self.assertEqual(cr.limits_text(limits, signal), text)

    def test_the_kits_name_what_they_fit(self):
        doc = dict(cooldowns=dict.fromkeys(cs.ORDER), missing=[])
        self.assertEqual(cr.kit_words(doc)["all fitted"], "every cooldown at its fitted limits")
        doc = dict(cooldowns=dict.fromkeys(n for n in cs.ORDER if n in ps.IMMUNITY), missing=[])
        words = cr.kit_words(doc)
        self.assertEqual(words["all fitted"], "Divine Shield, Divine Protection and Blessing of Protection at the fitted "
                         "limits, the rest as the habit")
        self.assertTrue(words["all fitted, boss known"].startswith(words["all fitted"]))
        # A cooldown that the snapshot lacks is not one that keeps the habit.
        doc = dict(cooldowns=dict.fromkeys(cs.ORDER[1:]), missing=cs.ORDER[:1])
        self.assertEqual(cr.kit_words(doc)["all fitted"], "every cooldown at its fitted limits")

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
        # Two trials of eight pulls: the simulated damage is within a sixth of the log's and the lowest health within
        # ten points a pull (a judgement; 24 trials of the eight visits of December 2026 gave 2% and 6 points).
        self.assertLess(abs(got["taken"] / got["taken_log"] - 1), 0.17)
        self.assertLess(got["low_off"] / got["lows"], 0.10)


if __name__ == "__main__":
    unittest.main()
