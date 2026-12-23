"""What the cooldown report says to do with each cooldown, and how sure that is (research/cooldown_answers.py)."""
import random
import statistics
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model.gear_limits import TAKEN_TOLERANCE
from pipeline import live_encounters, survival_cost
from research import cooldown_answers as ca, cooldown_spends as cs

ps = cs.ps
NAMES = [f"Visit {k}" for k in range(8)]
WINDOWS = dict(uses=8, seconds=80.0, charged=1000.0, logged=1100.0, deaths=0, with_deaths=0, first="2026-11-15",
               last="2026-12-16")


def played(*saved, cost=10.0, threat=0.0, turned=0.0, uses=1.0):
    """A way's totals by visit from what it saved in each, for a habit that costs `cost` pools a visit."""
    return [dict(survival=cost - s, threat=1000.0 + threat, dealt=500.0, turned=turned, uses=uses) for s in saved]


FEW_SAVED, MORE_SAVED = (0.30, 0.20, 0.25, 0.35, 0.30, 0.20, 0.30, 0.25), (0.50, 0.40, 0.50, 0.60, 0.50, 0.40, 0.55, 0.45)
HABIT, FEW, MORE = played(*[0.0] * 8, uses=0.0), played(*FEW_SAVED), played(*MORE_SAVED)
NOISE = played(*[0.9, -0.8, 0.7, -0.6, 0.8, -0.7, 0.5, -0.4])


class Margins(unittest.TestCase):
    """Two ways are judged by the paired error and by the margins within which the build calls two orders tied."""

    def test_a_small_real_saving_is_a_tie_for_the_build(self):
        for cost, shown in ((10.0, "better"), (30.0, "tied")):
            got = ca.versus(played(*MORE_SAVED, cost=cost), played(*[0.0] * 8, cost=cost))
            self.assertEqual((got["better"], got["build"], got["decides"]), (True, shown, "survival"))
            self.assertAlmostEqual(got["share"], statistics.fmean(MORE_SAVED) / cost)
            back = ca.versus(played(*[0.0] * 8, cost=cost), played(*MORE_SAVED, cost=cost))
            self.assertEqual((back["worse"], back["build"]), (True, {"better": "worse"}.get(shown, "tied")))

    def test_the_survival_margin_is_the_one_that_safe_rows_uses(self):
        for saved in (0.0, 0.1, 0.19, 0.2, 0.21, 0.3, 0.9):
            rows = [dict(survival=10.0, survival_se=0.0), dict(survival=10.0 - saved, survival_se=0.0)]
            tied = len(survival_cost.safe_rows(rows)) == 2
            got = ca.versus(played(*[saved] * 8), HABIT)
            self.assertEqual(got["build"] == "tied", tied, saved)
        self.assertEqual(TAKEN_TOLERANCE, 0.02)

    def test_a_large_saving_inside_its_error_is_a_tie(self):
        lucky = played(*[4.0, -3.0, 5.0, -2.0, 4.0, -3.0, 3.0, -1.0])
        got = ca.versus(lucky, HABIT)
        self.assertGreater(got["share"], TAKEN_TOLERANCE)
        self.assertEqual((got["better"], got["build"]), (False, "tied"))

    def test_threat_and_then_damage_decide_what_survival_leaves_tied(self):
        margin = live_encounters.TOLERANCE
        for more, shown in ((1.0 / (1 - margin) - 1.001, "tied"), (1.0 / (1 - margin) - 0.999, "better")):
            got = ca.versus(played(*[0.0] * 8, threat=1000.0 * more), HABIT)
            self.assertEqual((got["better"], got["build"], got["decides"]), (True, shown, "threat"))
        stronger = [dict(row, dealt=600.0) for row in HABIT]
        self.assertEqual([ca.versus(stronger, HABIT)[k] for k in ("better", "build")], [False, "better"])


class Choice(unittest.TestCase):
    def test_the_simplest_way_that_no_richer_one_beats(self):
        for totals, way in (
                (dict(fitted=MORE), "fitted"),
                # One limit does as well as three, and a cue without a learned share as well as one limit.
                ({"fitted": MORE, "one limit": MORE}, "one limit"),
                ({"fitted": MORE, "one limit": MORE, "on cooldown": MORE}, "on cooldown"),
                ({"fitted": MORE, "one limit": MORE, "on cooldown": MORE, "cue": MORE}, "cue"),
                # The installed cue beats the habit, but by over 2% of the cost less than every rule after it.
                ({"fitted": MORE, "one limit": MORE, "on cooldown": MORE, "cue": FEW}, "on cooldown"),
                ({"fitted": FEW, "one limit": MORE, "cue": FEW}, "one limit"),
                # A simple way that does not beat the habit itself is no answer, though nothing beats it either.
                ({"fitted": MORE, "on cooldown": NOISE}, "fitted"),
                # The learned rule has to beat the habit first. Other ways are picked afterwards.
                ({"fitted": NOISE, "one limit": MORE, "on cooldown": MORE}, None),
                ({"on cooldown": MORE}, None)):
            self.assertEqual(ca.pick({"habit": HABIT, **totals}), way, list(totals))

    def test_a_richer_way_has_to_win_by_the_builds_margin(self):
        habit, few, more = (played(*saved, cost=30.0) for saved in ([0.0] * 8, FEW_SAVED, MORE_SAVED))
        self.assertTrue(ca.versus(more, few)["better"])
        self.assertEqual(ca.pick({"habit": habit, "cue": few, "on cooldown": more, "fitted": more}), "cue")

    def test_a_small_saving_that_costs_too_much_threat_is_no_answer(self):
        habit, more, quiet = (played(*saved, cost=30.0, threat=threat) for saved, threat in (
            ([0.0] * 8, 0.0), (MORE_SAVED, 0.0), (MORE_SAVED, -100.0)))
        got = ca.versus(quiet, habit)
        self.assertEqual((got["better"], got["build"], got["decides"]), (True, "worse", "threat"))
        self.assertIsNone(ca.pick(dict(habit=habit, fitted=quiet)))
        self.assertEqual(ca.pick({"habit": habit, "on cooldown": quiet, "fitted": more}), "fitted")

    def test_a_way_without_a_rule_for_a_visit_is_compared_on_the_others(self):
        got = ca.versus([None, *MORE[1:]], HABIT)
        self.assertEqual(got["visits"], 7)
        self.assertAlmostEqual(got["change"]["survival"][0], -statistics.fmean(MORE_SAVED[1:]))
        self.assertTrue(got["better"])
        self.assertEqual(ca.pick({"habit": HABIT, "fitted": [None, *MORE[1:]], "cue": MORE}), "cue")

    def test_one_visit_decides_nothing(self):
        got = ca.versus(MORE[:1], HABIT[:1])
        self.assertEqual((got["change"]["survival"], got["better"], got["worse"], got["build"]),
                         ((-0.5, None), False, False, "tied"))
        self.assertIsNone(ca.pick(dict(habit=HABIT[:1], fitted=MORE[:1])))
        self.assertIsNone(ca.without_best(MORE[:1], HABIT[:1], NAMES))


class WithoutTheBestVisit(unittest.TestCase):
    def test_one_visit_can_carry_a_saving(self):
        for saved, whole, visit, rest in (([0.0, 0.1, 0.0, 0.0, 0.1, 0.0, 0.3, 0.4], True, "Visit 7", False),
                                          ([0.5, 0.4, 0.5, 0.9, 0.5, 0.4, 0.5, 0.4], True, "Visit 3", True)):
            self.assertEqual(ca.versus(played(*saved), HABIT)["better"], whole)
            got = ca.without_best(played(*saved), HABIT, NAMES)
            self.assertEqual((got["visit"], got["better"]), (visit, rest))
            self.assertAlmostEqual(got["change"]["survival"][0], -(sum(saved) - max(saved)) / 7)

    def test_threat_decides_which_visit_goes_when_survival_ties(self):
        mine = [dict(row, threat=1000.0 + gain) for row, gain in zip(NOISE, (900, 800, 850, 5000, 900, 800, 700, 900))]
        self.assertEqual(ca.versus(mine, HABIT)["decides"], "threat")
        got = ca.without_best(mine, HABIT, NAMES)
        self.assertEqual((got["visit"], got["better"]), ("Visit 3", True))


class Price(unittest.TestCase):
    def row(self, saved=0.5, charged=0.25, uses=5.0, cost=10.0, rest=True):
        mine = [dict(row, turned=charged, uses=uses)
                for row in played(*[saved + d for d in (.1, -.1, .1, -.1) * 2], cost=cost)]
        return dict(ca.versus(mine, played(*[0.0] * 8, cost=cost, uses=0.0)),
                    without=dict(visit="Visit 0", visits=7, better=rest, change=dict(survival=(-0.4 if rest else -0.1, 0.1), threat=(0.0, 0.0))))

    def test_the_break_even_price_and_deaths(self):
        multiple, per_death = ca.break_even(self.row())
        # At three times the price the charge has grown by the whole saving. A death costs two pools.
        self.assertAlmostEqual(multiple, 3.0)
        self.assertAlmostEqual(per_death, 2.0 * 5.0 / 0.5)
        self.assertIsNone(ca.break_even(self.row(saved=-0.5)))
        self.assertIsNone(ca.break_even(self.row(charged=0.0)))

    def test_what_an_immunitys_saving_has_to_clear(self):
        for row, windows, doubts in ((self.row(), dict(uses=20), 0), (self.row(), dict(uses=19), 1),
                                     (self.row(), dict(uses=39, deaths=2), 1), (self.row(), dict(uses=40, deaths=2), 0),
                                     (self.row(rest=False), dict(uses=20), 1), (self.row(cost=30.0), dict(uses=20), 1),
                                     (self.row(cost=30.0, rest=False), dict(uses=8), 3)):
            self.assertEqual(len(ca.doubts(row, dict(WINDOWS, **windows))), doubts)

    def test_more_threat_does_not_settle_an_immunity(self):
        # The group pays for an immunity, so only survival can speak for one.
        louder = [dict(row, threat=1150.0, uses=5.0) for row in NOISE]
        frail = [dict(row, threat=1005.0 + k % 2, uses=5.0)
                 for k, row in enumerate(played(*[0.0, 0.3, 0.0, 0.0, 0.3, 0.0, 0.9, 1.2]))]
        for mine, reasons in ((louder, ("its survival cost ties", "it is inside the error")),
                              (frail, ("without Visit 7, which helps it most, it is inside the error",))):
            row = dict(ca.versus(mine, HABIT), without=ca.without_best(mine, HABIT, NAMES))
            self.assertTrue(row["build"] == "better" and row["without"]["better"])
            got = ca.doubts(row, dict(WINDOWS, uses=99))
            self.assertEqual(len(got), len(reasons), got)
            for reason, said in zip(reasons, got):
                self.assertIn(reason, said)

    def test_chance(self):
        one, some = ca.by_chance(8, 8)
        rng = random.Random(4)

        def useless():
            cost, threat = ([rng.gauss(0, 1) for _ in range(8)] for _ in range(2))
            (a, sa), (b, sb) = ((statistics.fmean(x), statistics.stdev(x) / 8 ** 0.5) for x in (cost, threat))
            return a < -2 * sa or (a <= 2 * sa and b > 2 * sb)
        self.assertAlmostEqual(one, sum(useless() for _ in range(20000)) / 20000, delta=0.008)
        self.assertAlmostEqual(some, 1 - (1 - one) ** 8)
        self.assertGreater(ca.by_chance(3, 8)[0], one)


class Words(unittest.TestCase):
    def found(self, answer, signal="health", habit=HABIT, **ways):
        """A cooldown's part of the document with these ways' totals."""
        out = {}
        for way, totals in {"habit": habit, **{w.replace("_", " "): t for w, t in ways.items()}}.items():
            out[way] = dict(ca.versus(totals, habit), by_visit=totals, without=ca.without_best(totals, habit, NAMES))
        limits = {"one limit": dict(limits=(0.6,) * 3), "fitted": dict(limits=(0.6, None, 2.0))}
        earlier = [{"one limit": dict(limits=(share,) * 3), "fitted": dict(limits=(share, None, 2.0))}
                   for share in (0.4, 0.8, 0.6, 0.6, 0.6, 0.6, 0.6, 0.6)]
        return dict(signal=signal, answer=answer, ways=out, next=limits, limits=earlier,
                    rules={"cue": dict(limits=(0.2,) * 3), "on cooldown": dict(limits=(0.5,) * 3)})

    def test_the_answer_says_when_what_it_saves_and_what_one_visit_carries(self):
        self.assertEqual(ca.advice("X", self.found("on cooldown", fitted=MORE, on_cooldown=MORE), WINDOWS),
                         'X: spend it when your health is under 50%. That rule ("on cooldown") saved survival cost against '
                         "the habit (+0.49 ± 0.05 pools a visit, 4.9% of the cost, threat 0). Without Visit 3, which "
                         "helps it most, it saves +0.47 ± 0.04.")
        said = ca.advice("X", self.found("one limit", fitted=MORE, one_limit=MORE), WINDOWS)
        self.assertIn("X: spend it when your health is under 60%.", said)
        self.assertIn("Each visit was played with the limit learned before it, from 40% to 80%.", said)
        said = ca.advice("X", self.found("fitted", fitted=MORE), WINDOWS)
        self.assertIn("X: spend it by your health, under 60% with one attacker, not at all with 2-4, at once with 5 "
                      "or more.",
                      said)
        self.assertIn("Each visit was played with the limits learned before it, which are listed below.", said)
        frail = played(*[0.0, 0.3, 0.0, 0.0, 0.3, 0.0, 0.9, 1.2])
        louder = [dict(row, threat=1005.0 + k % 2) for k, row in enumerate(frail)]
        for mine in (frail, louder):
            self.assertIn("Without Visit 7, which helps it most, it saves +0.21 ± 0.25, which is inside the error.",
                          ca.advice("X", self.found("fitted", fitted=mine), WINDOWS))

    def test_two_visits_leave_one_without_the_best_and_that_has_no_error(self):
        habit, mine = HABIT[:2], played(0.5, 0.6)
        said = ca.advice("X", self.found("fitted", habit=habit, fitted=mine), WINDOWS)
        self.assertIn("Without Visit 1, which helps it most, it saves +0.50. One visit gives no error.", said)
        self.assertNotIn("inside the error", said)
        mine = [dict(row, turned=0.25, uses=5.0) for row in mine]
        said = ca.advice(ps.DIVINE_SHIELD, self.found("fitted", habit=habit, fitted=mine), dict(WINDOWS, uses=99))
        self.assertIn("but not clearly: without Visit 1, which helps it most, one visit is left and gives no error.", said)

    def test_a_real_saving_inside_the_builds_margin_changes_nothing_in_game(self):
        habit, more = (played(*saved, cost=30.0) for saved in ([0.0] * 8, MORE_SAVED))
        said = ca.advice("X", self.found("on cooldown", habit=habit, fitted=more, on_cooldown=more), WINDOWS)
        self.assertTrue(said.startswith(
            'X: spending it when your health is under 50% is a little better than the habit. That rule ("on cooldown") '
            "saved survival cost against the habit (+0.49 ± 0.05 pools a visit, 1.6% of the cost, threat 0). That is "
            "real, but the build calls two ways tied within 2% of the cost, so it is too small to change what the "
            "game shows."),
            said)
        louder = [dict(row, threat=1000.0 + gain) for row, gain in zip(HABIT, (20, 25, 30, 22, 28, 24, 26, 25))]
        said = ca.advice("X", self.found("fitted", fitted=louder), WINDOWS)
        self.assertIn("was as safe as the habit and made more threat (0 pools a visit, 0.0% of the cost, threat +25 ± "
                      "2)."
                      " That is real, but the build calls two ways tied within 8% of the threat, so", said)
        self.assertIn("Without Visit 2, which helps it most, it makes +24 ± 2 threat.", said)

    def test_a_tie_that_a_simple_way_wins_names_the_richer_way_that_saved_more(self):
        habit, few, more = (played(*saved, cost=30.0) for saved in ([0.0] * 8, FEW_SAVED, MORE_SAVED))
        ways = dict(habit=habit, cue=few, on_cooldown=more, fitted=few)
        said = ca.advice("X", self.found("cue", **ways), WINDOWS)
        self.assertIn('"on cooldown" saved +0.22 ± 0.02 more than that (0.7% of the cost), which the build calls a tie.', said)
        # Nothing richer saved more beyond the error, so there is nothing to name.
        self.assertNotIn("more than that", ca.advice("X", self.found("on cooldown", **ways), WINDOWS))
        louder = [dict(row, threat=1000.0 + gain) for row, gain in zip(few, (20, 25, 30, 22, 28, 24, 26, 25))]
        said = ca.advice("X", self.found("cue", habit=habit, cue=few, fitted=louder), WINDOWS)
        self.assertNotIn("more than that", said)

    def test_the_answer_keeps_the_habit_and_only_names_ways_picked_afterwards(self):
        said = ca.advice("X", self.found(None, fitted=NOISE, on_cooldown=MORE, cue=HABIT), WINDOWS)
        self.assertRegex(said, r"^X: keep the habit\. The fitted rule changed nothing beyond the error \(")
        self.assertIn('On the same visits "on cooldown" beat the habit, but picked afterwards, so test that on new visits '
                      "first.", said)
        habit, quiet = played(*[0.0] * 8, cost=30.0), played(*MORE_SAVED, cost=30.0, threat=-100.0)
        self.assertIn("The fitted rule saved survival cost against the habit (+0.49 ± 0.05 pools a visit, 1.6% of the "
                      "cost, threat -100 ± 0). The build's margins put it behind the habit on threat.",
                      ca.advice("X", self.found(None, habit=habit, fitted=quiet), WINDOWS))
        worse = played(*[-s for s in MORE_SAVED])
        self.assertIn("The fitted rule cost survival against the habit (-0.49",
                      ca.advice("X", self.found(None, fitted=worse), WINDOWS))

    def test_an_immunity_keeps_the_habit_while_its_saving_is_in_doubt(self):
        mine = [dict(row, turned=0.25, uses=5.0) for row in MORE]
        found = self.found("fitted", fitted=mine)
        said = ca.advice(ps.DIVINE_SHIELD, found, dict(WINDOWS, deaths=4, with_deaths=1))
        self.assertEqual(said, 'Divine Shield: keep the habit. The simplest rule that no richer one beats ("fitted") saved '
                         "survival cost against the habit (+0.49 ± 0.05 pools a visit, 4.9% of the cost, threat 0), but not clearly: no "
                         "price covers another member's death, one in 21 uses would cancel the saving, and in the 8 "
                         "uses in a group that the logs show 4 others died. The saving is gone at 3.0 times the price "
                         "charged for the group's damage.")
        habit, few, more = ([dict(row, turned=turned, uses=uses) for row in played(*saved, cost=30.0)]
                            for saved, turned, uses in (([0.0] * 8, 0.0, 0.0), (FEW_SAVED, 0.25, 5.0), (MORE_SAVED, 0.25, 5.0)))
        said = ca.advice(ps.DIVINE_SHIELD, self.found("cue", habit=habit, cue=few, fitted=more), WINDOWS)
        self.assertIn('The simplest rule that no richer one beats ("cue") saved', said)
        self.assertIn('"fitted" saved +0.22 ± 0.02 more than that (0.7% of the cost), which the build calls a tie.', said)
        said = ca.advice(ps.DIVINE_SHIELD, found, dict(WINDOWS, uses=30))
        self.assertTrue(said.startswith("Divine Shield: spend it by your health"), said)
        self.assertIn("The saving is gone at 3.0 times the price charged for the group's damage.", said)
        self.assertNotIn("not clearly", said)

    def test_the_answer_for_lay_on_hands_names_what_the_healer_leaves_out(self):
        for found in (self.found("on cooldown", fitted=MORE, on_cooldown=MORE), self.found(None, fitted=NOISE)):
            said = ca.advice(ps.LAY_ON_HANDS, found, WINDOWS)
            self.assertIn("The healer of this study never dies and never runs out of mana.", said)
            self.assertIn("chosen on pulls with and without a healer", said)
            self.assertIn("Without one it prevented 25.0 deaths per 100 pulls and 40% prevented 20.7", said)
            self.assertNotIn("never dies", ca.advice(ps.BULWARK, found, WINDOWS))

    def test_a_verdict_says_what_decided_it(self):
        for totals, paired, build in ((MORE, "better survival", "better survival"),
                                      (played(*[-s for s in MORE_SAVED]), "worse survival", "worse survival"),
                                      (HABIT, "no difference beyond the error", "tied"),
                                      (played(*[0.0] * 8, threat=500.0), "survival tied, more threat", "more threat"),
                                      ([dict(row, threat=1500.0) for row in NOISE], "survival tied, more threat",
                                       "more threat"),
                                      (played(*[0.0] * 8, threat=20.0), "survival tied, more threat", "tied"),
                                      (played(*[0.0] * 8, threat=-20.0), "survival tied, less threat", "tied")):
            got = ca.versus(totals, HABIT)
            self.assertEqual((ca.verdict(got), ca.shown(got)), (paired, build))
        self.assertEqual((ca.verdict(ca.versus(MORE[:1], HABIT[:1])), ca.shown(ca.versus(MORE[:1], HABIT[:1]))), ("-", "-"))

    def test_spending_in_words(self):
        for limits, signal, words in (((None,) * 3, "mana", "never"), ((0.3,) * 3, "mana", "when your mana is under 30%"),
                                      ((2.0,) * 3, "health", "as soon as it is ready"), ((None,), "attackers", "never"),
                                      ((1,), "attackers", "as soon as it is ready"),
                                      ((3,), "attackers", "when 3 or more enemies attack you")):
            self.assertEqual(ca.spend_text(limits, signal), words)

    def test_changes(self):
        self.assertEqual(ca.change((-0.5, 0.125), scale=-1), "+0.50 ± 0.25")
        self.assertEqual((ca.change((0.0, 0.0)), ca.change((12.4, None), 0)), ("0", "+12"))


if __name__ == "__main__":
    unittest.main()
