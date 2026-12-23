"""research/healer_threat_worth.py on made-up swings: replaying them with other threat, pricing the change, the answer."""
from collections import Counter
import math
import re
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
import numpy as np

from pipeline.survival_cost import DEATH_COST, LOWEST_RATE, TAKEN_RATE
from test_healer_attack_fits import made_scans, scan_of, table
from research import healer_attack_fits as fits
from research import healer_attacks as ha
from research import healer_threat_worth as worth

RULE = worth.Rule(np.array([-2.0, 1.0, 1.5]), np.array([1.0, 1.0]))


def swing(target, last=None, healer=0.0, yours=0.0, others=0.0, **more):
    """A swing with the healer's, your and the other members' threat before it."""
    current = {"you": yours, "other": others}.get(last, max(yours, others))
    row = dict(pull=0, enemy=0, size=3, since=0.0, last=last, target=target, hit=yours > 0, judged=False, mana=False,
               cast=False, heals=0.0, early=0.0, on_you=0.0, early_on_you=0.0, damage=healer, yours=yours,
               current=current, share=0.1, at=0.0, holds=2.0, others=others)
    return ha.Swing(**{**row, **more})


def study(swings, seconds=10.0, runs=1, moments=(), **fight):
    """A Study of one log. Every pull lasts `seconds`; pulls are dealt out over the runs in turn."""
    scan = ha.Scan(False, [ha.Visit("Maraudon", 349, 0, 0)] * runs, swings=list(swings), moments=list(moments))
    for n in range(max(row.pull for row in swings) + 1):
        dealt = sum(row.share for row in swings if row.pull == n and row.target == "healer")
        made = dict(size=3, dealt=Counter(swing=dealt), died=False, healer_died=False, healer_first=False,
                    held=Counter({0: seconds}), cost=Counter(lowest=1.0))
        scan.fights[n] = ha.Fight(n % runs, **{**made, **fight})
    return worth.Study([scan])


def chance(healer, target, weights):
    return 1 / (1 + math.exp(-weights[0] - weights[1] * math.log((healer + fits.OFFSET) / (target + fits.OFFSET))))


class Replays(unittest.TestCase):
    def test_the_recorded_threat_gives_the_recorded_swings_back(self):
        made = worth.Study(made_scans(lambda size, ratio, rng: rng.random() < 0.2))
        for rule in (RULE, worth.fit_rule(made.t), worth.fit_rule(made.t, worth.step)):
            at, was = made.decide(1.0, rule)
            np.testing.assert_array_equal(at, np.repeat(made.t.at_healer[:, None], worth.REPLAYS, axis=1))
            np.testing.assert_array_equal(was, np.repeat(made.on[:, None], worth.REPLAYS, axis=1))
            self.assertFalse(made.change(1.0, rule).any())
        self.assertEqual(made.recorded[:, worth.TURNS].sum(), (made.t.at_healer & ~made.on).sum())

    def test_more_threat_never_sends_an_enemy_to_the_healer(self):
        made = worth.Study(made_scans(lambda size, ratio, rng: rng.random() < 0.2))
        before = np.ones((len(made.t), worth.REPLAYS), bool)
        for factor in (0.0, 0.5, 0.9, 1.0, 1.1, 2.0, 50.0):
            at, _ = made.decide(factor, RULE)
            self.assertFalse((at & ~before).any(), factor)
            self.assertLess(at.sum(), before.sum())
            before = at

    def test_a_swing_moves_with_the_change_in_its_chance(self):
        first = -1.0, 1.5       # the intercept with the weight of a first swing, and the ratio's weight
        cases = ((swing("healer", healer=480, yours=480), 1.5, chance(480, 720, first) / chance(480, 480, first)),
                 (swing("you", healer=480, yours=480), 0.5,
                  (chance(480, 240, first) - chance(480, 480, first)) / (1 - chance(480, 480, first))),
                 # An enemy on you compares the healer with you, whoever else is above you.
                 (swing("healer", "you", healer=480, yours=480, others=900), 1.5,
                  chance(480, 720, (-2, 1.5)) / chance(480, 480, (-2, 1.5))),
                 # An enemy that was on the healer compares with the highest other member.
                 (swing("healer", "healer", healer=480, yours=480, others=600), 1.5,
                  chance(480, 720, (1, 1)) / chance(480, 600, (1, 1))))
        for row, factor, expected in cases:
            at, _ = study([row._replace(enemy=n) for n in range(400)]).decide(factor, RULE)
            self.assertAlmostEqual(at.mean(), expected, delta=0.01)

    def test_the_next_swing_follows_the_changed_one(self):
        rows = [row._replace(enemy=n) for n in range(400) for row in (
            swing("healer", "you", healer=480, yours=480), swing("healer", "healer", healer=480, yours=480, at=2.0))]
        made = study(rows)
        at, was = made.decide(1.5, RULE)
        turned, stayed = at[::2], at[1::2]
        np.testing.assert_array_equal(was[1::2], turned)
        for among, weights in ((turned, (1, 1)), (~turned, (-2, 1.5))):
            expected = chance(480, 720, weights) / chance(480, 480, (1, 1))
            self.assertAlmostEqual(stayed[among].mean(), expected, delta=0.01)
        # A pull starts from the recorded target, whatever happened in the pull before it.
        later = study([rows[0], rows[1]._replace(pull=1)])
        self.assertTrue(later.decide(50.0, RULE)[1][1].all())

    def test_a_factor_changes_nothing_without_threat_of_yours_on_the_enemy(self):
        rows = [swing(target, last, healer=500, others=others, yours=yours, enemy=n)
                for n, (target, last, others, yours) in enumerate([
                    ("healer", None, 0, 0), ("healer", "you", 0, 0), ("healer", "other", 200, 900),
                    ("you", "other", 200, 900), ("healer", None, 900, 100), ("you", None, 0, 0)])]
        made = study(rows)
        for factor in (0.0, 0.5, 2.0):
            at, _ = made.decide(factor, RULE)
            np.testing.assert_array_equal(at, np.repeat(made.t.at_healer[:, None], worth.REPLAYS, axis=1))
        self.assertFalse((made.decide(20.0, RULE)[0] == made.t.at_healer[:, None]).all())   # above the 900 of another


class Prices(unittest.TestCase):
    def test_seconds_and_pulls_with_two_enemies_on_the_healer(self):
        rows = [swing("healer", enemy=0, at=1.0, share=0.3), swing("healer", enemy=1, at=2.0, holds=1.5, share=0.2),
                swing("you", "healer", enemy=1, at=3.5), swing("healer", enemy=2, at=9.5, share=0.1),
                swing("healer", pull=1, enemy=0, at=0.2, share=0.4), swing("healer", pull=2, enemy=0, share=0.1),
                swing("healer", pull=2, enemy=1, at=1.9, holds=0.3, share=0.1)]
        base = study(rows).base
        # On the healer: 1 to 3 s, 2 to 3.5 s and from 9.5 s to the end; then 0.2 to 2.2 s, read at 0.5 to 2 s; then 0
        # to 2 s and 1.9 to 2.2 s, which meet at no half second.
        np.testing.assert_allclose(base, [[3, 0.6, 0.1, 1 + 0.5 + 0.5, 1, 1], [1, 0.4, 0, 2, 0, 0],
                                          [2, 0.2, 0, 2.5, 0, 0]])
        rows[-1] = rows[-1]._replace(at=1.5)
        np.testing.assert_allclose(study(rows).base[-1], [2, 0.2, 0, 1.5, 0.5, 1])

    def test_a_swing_that_moves_deals_what_enemies_deal_to_the_healer(self):
        rows = [swing("you", share=0.1, yours=1), swing("healer", "you", share=0.4, at=2, yours=1),
                swing("healer", "healer", share=0.0, at=4, yours=1), swing("you", "healer", share=0.1, at=6, yours=1),
                swing("you", enemy=1, share=0.3, yours=1), swing("other", enemy=2, share=0.2, yours=1)]
        made = study(rows)
        self.assertEqual((made.harder, made.hit_both), (2.0, 1))        # 0.2 a swing with its miss, against 0.1
        everything = made.measure(np.ones((6, 1), bool), np.zeros((6, 1), bool))
        self.assertAlmostEqual(everything[0, worth.DAMAGE], 0.2 + 0.4 + 0.0 + 0.2 + 0.6 + 0.2)
        self.assertEqual(everything[0, worth.ELSEWHERE], 0)

    def test_a_swing_kept_off_the_healer_lands_on_you(self):
        rows = [swing("you", share=0.1, yours=1), swing("healer", "you", share=0.4, at=2, yours=1),
                swing("healer", "healer", share=0.0, at=4, yours=1), swing("you", "healer", share=0.1, at=6, yours=1),
                swing("you", enemy=1, share=0.3, yours=1), swing("other", enemy=2, share=0.2, yours=1)]
        made = study(rows, dealt=Counter(swing=0.4, spell=0.1))
        nothing = made.measure(np.zeros((6, 1), bool), np.zeros((6, 1), bool))
        self.assertAlmostEqual(nothing[0, worth.ELSEWHERE], 0.1 + 0.4 / 2 + 0.1 + 0.3 + 0.2)
        # Without an enemy on the healer the 0.4 there become 0.2 on you, and the spells follow at the same rate.
        change = made.nobody()
        np.testing.assert_allclose(change[0, [worth.TURNS, worth.DAMAGE, worth.ELSEWHERE]], [-1, -0.4, 0.2])
        np.testing.assert_allclose(change[0], (nothing - made.recorded)[0])
        healer, yours, *_ = made.pools(change)[:, 0, 1]
        self.assertAlmostEqual(healer, -TAKEN_RATE * 0.5)
        self.assertAlmostEqual(yours, TAKEN_RATE * 0.25)
        self.assertAlmostEqual(made.share(change)[0, 1], made.pools(change)[:, 0, 1].sum() / 1.0)
        self.assertAlmostEqual(made.share(change)[0, 1] - made.share(change, gross=True)[0, 1], yours / 1.0)

    def test_the_price_of_a_change(self):
        made = study([swing("healer", share=0.8), swing("you", enemy=1)], dealt=Counter(swing=0.8, spell=0.2, area=0.9),
                     healing=0.5, died=True, healer_first=False, cost=Counter(lowest=1.2, mana=0.8))
        made.kept = [np.full((1, 1), 0.9), np.full((1, 1), 0.4)]
        change = np.zeros((1, 6))
        change[0, [worth.DAMAGE, worth.ELSEWHERE, worth.ONE, worth.TWO]] = -0.4, 0.16, -2, -1
        damage = -0.4 * (0.8 + 0.2) / 0.8
        lost = (0.1 * -2 + 0.6 * -1) * 0.5 / 10        # seconds without heals times the healing each second
        expected = [TAKEN_RATE * damage, TAKEN_RATE * 0.2, LOWEST_RATE * lost, DEATH_COST * damage]
        np.testing.assert_allclose(made.pools(change)[:, 0, 1], expected)
        np.testing.assert_allclose(made.pools(change)[:, 0, -1], expected)
        self.assertAlmostEqual(made.share(change)[0, 1], sum(expected) / 2.0)
        self.assertTrue(np.isnan(made.share(change)[0, 0]))     # no pull of that size

    def test_whose_deaths_count(self):
        def fight(swing=0.0, area=0.0, died=True, healer_first=False):
            return ha.Fight(0, 3, Counter(swing=swing, area=area), died, healer_first, healer_first)
        self.assertTrue(worth.died_through_healer(fight(0.6)))
        self.assertTrue(worth.died_through_healer(fight(0.3, 0.3)))
        self.assertTrue(worth.died_through_healer(fight(0.2, healer_first=True)))
        for spared in (fight(0.6, died=False), fight(0.3, 0.4), fight(0.5), fight(healer_first=True)):
            self.assertFalse(worth.died_through_healer(spared))

    def test_a_dead_healer_and_enemies_on_the_healer_cost_heals(self):
        def moment(heal, on=0, dead=False, recent=0.0):
            return ha.Moment(0, 0.5, 0.0, dead, on, recent, heal)
        calm = [moment("you" if k % 2 else None) for k in range(400)]
        moments = calm + [moment("you" if k % 5 == 0 else None, 1) for k in range(20)] \
            + [moment("you" if k % 10 == 0 else None, 1 + k % 2 + 1) for k in range(20)] + [moment(None, dead=True)] * 6
        made = study([swing("healer", share=0.5), swing("you", enemy=1)], moments=moments, healing=1.0)
        np.testing.assert_allclose([made.kept[0][0, 0], made.kept[1][0, 0]], [0.4, 0.2], rtol=0.01)
        self.assertEqual(made.dead_s.sum(), 6 * ha.STEP_S)
        # All 0.5 health bars gone: 3 s with a living healer, at 1 health bar in 10 s.
        change = np.zeros((1, 6))
        change[0, worth.DAMAGE] = -0.5
        self.assertAlmostEqual(made.pools(change)[2, 0, 1], -LOWEST_RATE * 3 * 1.0 / 10)
        by_area = study([swing("healer", share=0.5), swing("you", enemy=1)], moments=moments,
                        dealt=Counter(swing=0.5, area=0.6))
        self.assertEqual(by_area.dead_s.sum(), 0)

    def test_the_interval_draws_whole_runs(self):
        rows = [swing("healer", pull=n) for n in range(8)]
        for runs in (1, 4):
            made = study(rows, runs=runs)
            counts = made.total([1 if n % 4 else 5 for n in range(8)])
            self.assertEqual((counts.shape, counts[0, 1]), ((1 + fits.DRAWS, 4), 16))
            value, low, high = worth.spread(counts[:, 1])
            self.assertEqual((value, low < 16 < high), (16, runs > 1))
            self.assertTrue(set(made.times.sum(axis=1)) == {runs})
        np.testing.assert_allclose(worth.spread(np.append(5, np.linspace(0, 1, 2001))), [5, 0.025, 0.975])

    def test_parts_of_one_visit_are_drawn_together(self):
        scans = made_scans(lambda size, ratio, rng: rng.random() < 0.2)
        apart = worth.Study(scans)
        for s in (2, 3):
            scans[s].runs = [ha.Visit("Maraudon", 349, 2e6 + 700 * s, 2e6 + 700 * s + 600)]
        joined = worth.Study(scans)
        self.assertEqual((apart.times.shape[1], joined.times.shape[1]), (6, 5))
        ones = [1] * len(joined.fights)
        np.testing.assert_allclose(apart.total(ones)[0], joined.total(ones)[0])


class Answers(unittest.TestCase):
    def test_the_condition_for_a_link(self):
        def saved(value, low, size=2):
            shares = np.full((201, 5), np.nan)
            shares[:, size] = np.linspace(low, 2 * value - low, 201)
            shares[0, size] = value
            shares[:, -1] = 1.0         # every size together does not count
            return shares
        self.assertTrue(worth.meets(saved(0.02, 0.01)))
        self.assertFalse(worth.meets(saved(0.0199, 0.01)))
        self.assertFalse(worth.meets(saved(0.05, -0.01)))
        self.assertFalse(worth.meets(saved(1.0, 0.9, size=4)))

    def test_the_least_threat_by_the_estimate_and_by_the_interval(self):
        def priced(slope):
            def share(change):
                shares = np.full((101, 5), np.nan)
                shares[:, 1] = slope * change
                shares[1:, 1] *= np.linspace(0.5, 1.5, 100)
                return shares
            return SimpleNamespace(change=lambda factor, rule: 1 - factor, share=share)
        self.assertEqual([round(v, 2) for v in worth.least_threat(priced(0.11), RULE)], [0.85, 0.9])
        self.assertEqual(worth.least_threat(priced(0.001), RULE), [0.0, 0.0])
        self.assertEqual(worth.least_threat(priced(5.0), RULE), [1.0, 1.0])

        def once(change):       # too dear at half your threat only, by the upper end of the interval
            shares = np.full((101, 5), np.nan)
            shares[:, 1] = 0.001
            shares[1:, 1] += 0.05 * (abs(change - 0.5) < 0.01)
            return shares
        study_once = SimpleNamespace(change=lambda factor, rule: 1 - factor, share=once)
        self.assertEqual([round(v, 2) for v in worth.least_threat(study_once, RULE)], [0.0, 0.55])

    def made(self, cost):
        scans = made_scans(lambda size, ratio, rng: rng.random() < 1 / (1 + math.exp(3 - 1.5 * ratio)))
        for scan in scans:
            for fight in scan.fights.values():
                fight.cost, fight.healing = Counter(lowest=cost), 0.5
                fight.dealt.update(spell=fight.dealt["swing"] / 2, other=0.01, unseen=0.02, area=0.04)
            scan.swings = [row._replace(hit=False, yours=0.0, current=0.0) if row.last is None and row.enemy % 2 else
                           row._replace(last="other", others=50.0, current=50.0) if row.last == "you" and row.enemy == 2
                           else row._replace(others=row.yours * (0.8, 0.95, 1.05, 1.2)[k % 4])
                           if row.last == "you" and row.enemy == 1 else row for k, row in enumerate(scan.swings)]
            scan.swings = [row._replace(share=0.03 if row.target == "healer" else 0.02) for row in scan.swings]
        self.scans = scans
        turned = [row for scan in scans for row in scan.swings if row.target == "healer" != row.last]
        self.counts = (sum(not row.yours for row in turned), len(turned), sum(row.last == "other" for row in turned))
        return worth.report(scans)

    def test_the_report_says_whether_the_condition_is_met(self):
        dear, cheap = self.made(0.001), self.made(100.0)
        self.assertIn("It is met.", dear)
        self.assertIn("It isn't met, so the link isn't worth adding.", cheap)
        unhit, turned, other = self.counts
        self.assertGreater(min(unhit, other), 0)
        self.assertIn(f"- {unhit} of the {turned} turns were by enemies you had not hit yet, and {other} more", cheap)
        for text in (dear, cheap):
            self.assertNotIn("nan", text)
            text.encode("ascii")            # PowerShell writes redirected output in the system's code page
            self.assertEqual(text.count("| x 1.1 |"), len(fits.SIZE_NAMES) + 1)
        recorded = [row.split("|")[2:] for row in cheap.splitlines() if row.startswith("| as recorded")]
        self.assertAlmostEqual(sum(float(row[0]) for row in recorded[:-1]), float(recorded[-1][0]), delta=0.2)
        gone = [row.split("|")[2:6] for row in cheap.splitlines() if row.startswith("| no enemy")]
        self.assertEqual({float(cell) for row in gone for cell in (row[0], row[1], row[3])}, {0.0})
        self.assertGreater(min(float(row[2]) for row in gone), 0)

    def test_the_report_leads_with_the_net_saving(self):
        text = self.made(1.0)
        first, second, *_ = [line for line in text.splitlines() if line.startswith("- ")]
        net, gross = (float(first.split(words)[1].split("%")[0]) for words in (
            "10% more threat on every enemy saves ", "Without that charge it is "))
        self.assertLess(net, gross)
        self.assertEqual(text.count("gross"), 1)
        avoided, more = (float(second.split(words)[1].split(" ")[0])
                         for words in ("turns to the healer and ", "You take "))
        self.assertAlmostEqual((gross - net) / (100 * TAKEN_RATE), more / (120 * 1.0), delta=2e-4)
        self.assertAlmostEqual(avoided, 1.5 * more, delta=0.02)     # an enemy deals the healer 1.5 times as much
        self.assertTrue(self.tables(text)["Every pull size"]["x 1.1"][-1].startswith(f"-{net:.2f}%"))

    def tables(self, text):
        """The rows of each table under a heading."""
        return {part.splitlines()[0]: table(part) for part in text.split("### ")[1:]}

    def test_the_tables_count_spells_with_the_swings(self):
        rows = self.tables(self.made(1.0))
        for heading, sizes in (("1 attacker", [1]), ("2-4 attackers", [3]), ("5-12 attackers", [8]),
                               ("13+ attackers", [15]), ("Every pull size", [1, 3, 8, 15])):
            dealt = sum(fight.dealt["swing"] + fight.dealt["spell"] for scan in self.scans
                        for fight in scan.fights.values() if fight.size in sizes)
            self.assertEqual(rows[heading]["as recorded"][1], f"{dealt:.2f}")
            self.assertEqual(rows[heading]["no enemy on the healer"][1:3], ["0.00", f"+{dealt / 1.5:.2f}"])

    def test_the_other_numbers_of_the_answer(self):
        text = self.made(1.0)
        bullets, study = [line for line in text.splitlines() if line.startswith("- ")], worth.Study(self.scans)
        stepped = -study.share(study.change(worth.MORE, worth.fit_rule(study.t, worth.step)))[0, :4]
        self.assertIn(f"above 110%, the most it saves is {stepped.max():.2%}, with "
                      + worth.attackers(fits.SIZE_NAMES[stepped.argmax()]), bullets[2])
        # What keeping every enemy off the healer saves is net as well, as in the tables.
        for heading, cells in self.tables(text).items():
            if "no enemy on the healer" in cells:
                words = r"would save (\S+)% " if heading == "Every pull size" else rf" (\S+)% with {re.escape(heading)}"
                self.assertAlmostEqual(-float(cells["no enemy on the healer"][-1].split("%")[0]),
                                       float(re.search(words, bullets[3])[1]), delta=0.06)
        self.assertIn("This isn't the most that threat could save.", bullets[3])
        self.assertIn(f"they dealt the healer {120 * (0.01 + 0.02):.2f} health bars.", bullets[3])
        on_you = [(row.others, row.yours) for scan in self.scans for row in scan.swings if row.last == "you"]
        for factor, words in ((1, "of the swings"), (0.9, "with x 0.9"), (0.75, "with x 0.75")):
            above = sum(other > 1.1 * factor * yours for other, yours in on_you) / len(on_you)
            self.assertIn(f"at {above:.1%} {words}", bullets[5])

    def test_the_recorded_cost_of_a_pull(self):
        costs = (1, dict(mana=0.4, death=2.0)), (3, dict(lowest=0.5, group=0.1)), (3, dict(mana=0.2))
        rows = table(worth.cost_table(worth.Study([scan_of([swing("you", pull=n) for n in range(3)], {
            n: ha.Fight(0, size, Counter(), False, False, False, held=Counter({0: 10.0}), cost=Counter(cost))
            for n, (size, cost) in enumerate(costs)})])))
        self.assertEqual([rows[name] for name in ("1", "2-4", "All")], [
            ["1", "0.400", "0.000", "0.000", "2.000", "2.400"], ["2", "0.100", "0.250", "0.050", "0.000", "0.400"],
            ["3", "0.200", "0.167", "0.033", "0.667", "1.067"]])

    def test_too_few_turns_give_no_section(self):
        self.assertEqual(worth.report([]), "")
        self.assertEqual(worth.report(made_scans(lambda *_: False)), "")


if __name__ == "__main__":
    unittest.main()
