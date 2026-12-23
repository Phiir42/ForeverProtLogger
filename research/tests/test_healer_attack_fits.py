"""research/healer_attack_fits.py on made-up swings, pulls and moments."""
from collections import Counter, defaultdict
import math
import re
import unittest

import checkout_paths  # noqa: F401
import numpy as np

from research import healer_attack_fits as fits
from research import healer_attacks as ha


def made_scans(turn, runs=6, seed=1):
    """Scans of made-up swings, one run each. turn(size, log ratio, rng) says whether a swing is at the healer."""
    rng = np.random.default_rng(seed)
    scans = []
    for s in range(runs):
        scan = ha.Scan(s < runs / 2, [ha.Visit("Maraudon", 349, 1e6 * s, 1e6 * s + 600)], pulls=20)
        for n in range(20):
            size = int(rng.choice((1, 3, 8, 15)))
            scan.fights[n] = ha.Fight(0, size, Counter(swing=0.1 * rng.random()), n == 0, False, False,
                                      [(0, 2.5), (1, 2.6)], Counter({0: 10.0, 1: 2.0}))
            for enemy in range(size):
                last = None
                for k in range(6):
                    heals, yours = rng.exponential(300, 2)
                    ratio = math.log((heals / 2 + fits.OFFSET) / (yours + fits.OFFSET))
                    target = "healer" if turn(size, ratio, rng) else "you"
                    scan.swings.append(ha.Swing(n, enemy, size, 2.0 * k, last, target, k > 0, False, False, False,
                                                heals, 0.0, heals, 0.0, 0.0, yours, yours, 0.02, 2.0 * k, 2.0, 0.0))
                    last = target
            for missing in (0.1, 0.3, 0.5):
                scan.moments.append(ha.Moment(n, missing, 0.0, False, 0, 0.0, "you" if rng.random() < 0.3 else None))
                scan.moments.append(ha.Moment(n, missing, 0.0, False, 2, 0.1, None))
        scans.append(scan)
    return scans


def varied(scans, seed=7):
    """The same swings with healing on others, early healing and damage by the healer, turning by the full ratio."""
    rng = np.random.default_rng(seed)
    for scan in scans:
        last = {}
        for k, row in enumerate(scan.swings):
            heals, early, damage = rng.exponential((300, 60, 150))
            ratio = fits.log_ratio((heals + early) / 2 + damage, row.current)
            scan.swings[k] = row._replace(
                heals=heals, early=early, on_you=heals * rng.random(), early_on_you=early * rng.random(), damage=damage,
                hit=bool(rng.random() < 0.7), mana=bool(rng.random() < 0.3), last=last.get((row.pull, row.enemy)),
                target="healer" if rng.random() < 1 / (1 + math.exp(2.5 - 1.5 * ratio)) else "you")
            last[row.pull, row.enemy] = scan.swings[k].target
    return scans


def swing(damage=0.0, **more):
    """An enemy's first swing, at you. With damage d by the healer the threat ratio is (d + 20) / 100."""
    row = dict(pull=0, enemy=0, size=1, since=0.0, last=None, target="you", hit=False, judged=False, mana=False,
               cast=False, heals=0.0, early=0.0, on_you=0.0, early_on_you=0.0, damage=damage, yours=80.0, current=80.0,
               share=0.0, at=0.0, holds=2.0, others=0.0)
    return ha.Swing(**{**row, **more})


def scan_of(swings=(), fights=None, begin=0.0, **more):
    """A Scan of one run. Without fights each pull of the swings gets an empty one."""
    fights = fights or {n: ha.Fight(0, 1, Counter(), False, False, False) for n in {row.pull for row in swings}}
    return ha.Scan(**{**dict(known=False, runs=[ha.Visit("Maraudon", 349, begin, begin)], swings=list(swings),
                             fights=fights), **more})


def table(text):
    """The cells after the first of each table row, by the first cell. A row that comes again replaces the earlier."""
    lines = text if isinstance(text, list) else text.splitlines()
    return {cells[1]: cells[2:-1] for cells in ([cell.strip() for cell in line.split("|")] for line in lines)
            if len(cells) > 3}


class Fits(unittest.TestCase):
    def test_a_fit_recovers_the_weights_and_survives_no_events(self):
        rng = np.random.default_rng(2)
        x = np.column_stack([np.ones(40000), rng.normal(size=40000)])
        w = np.array([-2.0, 1.5])
        y = rng.random(len(x)) < fits.chance(x, w)
        np.testing.assert_allclose(fits.fit(x, y), w, atol=0.06)
        self.assertLess(fits.chance(x, fits.fit(x, np.zeros(len(x), bool))).max(), 1e-3)

    def test_the_weights_are_pulled_to_zero_but_not_the_intercept(self):
        y = np.arange(40) % 10 == 0
        self.assertAlmostEqual(fits.fit(np.ones((40, 1)), y)[0], math.log(4 / 36), places=2)
        x = np.column_stack([np.ones(40), np.arange(40) % 2])       # nothing happens where the second column is 1
        w = fits.fit(x, y)
        np.testing.assert_allclose(x.T @ (y - fits.chance(x, w)), [1e-3 * w[0], fits.RIDGE * w[1]], atol=1e-6)

    def test_the_standard_error_of_a_mean(self):
        values = np.array([1.0, 2.0, 4.0, 9.0])
        without = np.array([[np.delete(values, k).mean()] for k in range(4)])
        np.testing.assert_allclose(fits.jackknife(without), [values.std(ddof=1) / 2])

    def test_what_each_rule_sees(self):
        # 100 and 50 healed are 75 threat. With 200 damage and OFFSET that is 295 against 245, a ratio of 1.2. Healing
        # alone is 95, and healing you 60.
        later = swing(200.0, size=5, since=3.0, last="you", hit=True, mana=True, heals=100.0, early=50.0, on_you=60.0,
                      early_on_you=20.0, current=225.0)
        t = fits.Table([scan_of([swing(hit=True), later])], lambda row: True)
        ratio = math.log(295 / 245)
        expected = {"One rate": [], fits.PACK: [0, 1, 0], fits.JOINED: [0, 1, 0, 0, 0, 0],
                    "First swing, and whether you had hit it": [0, 1, 0], fits.ABOVE: [0, 1],
                    "Healer above 130% of its target": [0, 0], fits.THREAT: [0, ratio],
                    fits.HEALS_ONLY: [0, math.log(95 / 245)], fits.ON_YOU: [0, math.log(60 / 245)],
                    "Threat ratio and pack size": [0, ratio, 0, 1, 0], "Threat ratio, and whether it has mana":
                    [0, ratio, 1], "Threat ratio, and whether you had hit it": [0, ratio, 1]}
        self.assertEqual(list(fits.RULES), list(expected))
        for name, columns in fits.RULES.items():
            np.testing.assert_allclose(fits.design(columns(t), 2)[1], [1, *expected[name]], err_msg=name)
        first = fits.design(fits.RULES["First swing, and whether you had hit it"](t), 2)[0]
        np.testing.assert_array_equal(first, [1, 1, 1, 1])

    def test_a_run_never_shapes_its_own_prediction(self):
        rng = np.random.default_rng(3)
        x = np.column_stack([np.ones(600), rng.normal(size=600)])
        run = np.repeat([0, 1, 2], 200)
        y = rng.random(600) < 0.2
        before = fits.held_out(x, y, run)[0]
        changed = np.where(run == 1, ~y, y)
        after = fits.held_out(x, changed, run)[0]
        np.testing.assert_allclose(before[run == 1], after[run == 1], atol=1e-9)
        self.assertGreater(abs(before[run == 0] - after[run == 0]).max(), 0.01)

    def test_auc_counts_ties_half(self):
        rng = np.random.default_rng(4)
        p, y = rng.integers(0, 5, 80) / 5, rng.random(80) < 0.3
        pairs = [(a > b) + (a == b) / 2 for a in p[y] for b in p[~y]]
        self.assertAlmostEqual(fits.auc(p, y), sum(pairs) / len(pairs))
        self.assertTrue(math.isnan(fits.auc(p, np.ones(80, bool))))
        # The same chances multiplied in another order differ by rounding and still tie.
        chances = np.array([[0.2, 0.02, 0.02, 0.2, 0.02, 0.2], [0.2, 0.2, 0.2, 0.02, 0.02, 0.02]])
        q = fits.any_of(chances.ravel(), np.repeat([0, 1], 6))
        self.assertNotEqual(q[0], q[1])
        self.assertEqual([fits.auc(q, np.array(y)) for y in ([True, False], [False, True])], [0.5, 0.5])

    def test_chance_of_any_and_the_interval_over_runs(self):
        np.testing.assert_allclose(fits.any_of(np.array([0.5, 0.5, 0.1]), np.array([0, 0, 1])), [0.75, 0.1])
        self.assertEqual(fits.interval([2, 2, 2], float), (6, 6))
        low, high = fits.interval([-1, 1] * 200, float)     # the sum of 400 draws has a standard deviation of 20
        self.assertAlmostEqual(low, -1.96 * 20, delta=3)
        self.assertAlmostEqual(high, 1.96 * 20, delta=3)
        low, high = fits.interval(np.arange(20), float)
        self.assertTrue(low < 190 < high)
        self.assertEqual((low, high), fits.interval(np.arange(20), float))

    def gain(self, text, other):
        return float(text.split(f"- Threat ratio against {other}: log loss lower by ")[1].split(" ")[0])

    def test_the_comparison_finds_the_rule_that_made_the_turns(self):
        by_threat = fits.report(made_scans(lambda size, ratio, rng: rng.random() < 1 / (1 + math.exp(3 - 1.5 * ratio))))
        by_size = fits.report(made_scans(lambda size, ratio, rng: rng.random() < (0.3 if size >= 13 else 0.01)))
        self.assertGreater(self.gain(by_threat, "pack size"), 50)
        self.assertLess(self.gain(by_size, "pack size"), -50)
        self.assertIn("### Fitted on the known logs, scored on the others", by_threat)
        self.assertNotIn("nan", by_threat)
        by_threat.encode("ascii")           # PowerShell writes redirected output in the system's code page

    def test_the_known_logs_alone_make_the_second_fit(self):
        known = made_scans(lambda size, ratio, rng: rng.random() < 0.3, runs=4)[:2]
        others = made_scans(lambda *_: False, runs=4, seed=5)[2:]
        swings = [row.last != "healer" for scan in known for row in scan.swings]
        turned = [row.target == "healer" for scan in known for row in scan.swings if row.last != "healer"]
        rate, new = sum(turned) / sum(swings), sum(len(scan.swings) for scan in others)
        second = fits.report(known + others).split("### Fitted on the known logs")[1]
        loss = float(second.split("| One rate | ")[1].split(" ")[0])
        self.assertAlmostEqual(loss, -new * math.log(1 - rate), delta=0.01 * new)

    def test_what_brings_an_enemy_back(self):
        scans = made_scans(lambda size, ratio, rng: rng.random() < 0.05, runs=4)
        swing = scans[0].swings[0]._replace(last="other", target="other", hit=False)
        judged, hit = swing._replace(judged=True, hit=True), swing._replace(hit=True)
        for s, scan in enumerate(scans):
            # Three runs with 5 of 5 swings back at you after a judgement and one with 5 of 15. The judgement counts
            # before the hit. A swing after one at you, a first swing and a spell don't count.
            scan.swings = [judged._replace(target="you")] * 5 + [judged._replace(target="healer")] * (10 * (s == 3)) \
                + [hit._replace(target=to, last="healer") for to in ["you"] * 3 + ["healer"] * 2 + ["other"]] \
                + [hit] * 9 + [swing] * 8 \
                + [judged._replace(last=last) for last in ("you", None)] * 7 + [judged._replace(cast=True)] * 7
        rows = table(fits.return_section(scans, fits.Table(scans, lambda row: row.last == "healer")))
        # The fourth run comes up three times in 4.7% of the draws: 20 of 50. It comes up four times in 0.4%.
        self.assertEqual(rows["Judgement of Fury reached it"], ["30", "20", "66.7%", "40.0% to 100.0%"])
        self.assertEqual(rows["You had hit it, no judgement since"], ["60", "12", "20.0%", "20.0% to 20.0%"])
        self.assertEqual(rows["You had not hit it"], ["32", "0", "0.0%", "0.0% to 0.0%"])
        # Every swing of these copies has the same threat ratio.
        self.assertEqual([cells for name, cells in rows.items() if name in fits.RATIO_NAMES], [["24", "8", "12", "4"]])

    def test_parts_of_one_visit_count_as_one_run(self):
        def turn(size, ratio, rng):
            return rng.random() < 1 / (1 + math.exp(3 - 1.5 * ratio))
        apart, joined = made_scans(turn), made_scans(turn)
        for scans in (apart, joined):
            for s, scan in enumerate(scans):
                for n, fight in scan.fights.items():
                    fight.healed, fight.dealt = True, Counter(swing=0.6 * (n % (s + 2) == 0))
        for scan, (s, minutes) in zip(joined, ((0, 0), (1, 0), (2, 0), (2, 20), (3, 0), (4, 0))):
            scan.runs = [ha.Visit("Maraudon", 349, 1e6 * s + 60 * minutes, 1e6 * s + 60 * minutes + 600)]
        many, few = fits.report(apart), fits.report(joined)
        self.assertEqual([table(text)["Known"][1:2] + table(text)["Others"][1:2] for text in (many, few)],
                         [["3", "3"], ["3", "2"]])          # the third known run goes on in the first of the others
        self.assertIn("swings in 3 runs", many)
        self.assertIn("swings in 2 runs", few)
        self.assertRegex(few.split("### Fitted")[0], r"lower in \d of 5 runs")
        self.assertEqual(len(fits.tables(joined)[0].runs), 5)
        for section in (fits.constants_section, fits.heal_section):
            self.assertNotEqual(section(apart), section(joined))
        counts = [[row[1:4] for row in map(lambda line: line.split("|"), fits.heal_section(scans)) if len(row) > 6]
                  for scans in (apart, joined)]
        self.assertEqual(*counts)       # the same pulls and moments, whatever the number of runs

    def test_the_heal_table_compares_with_the_calm_rate_at_the_same_health(self):
        text = fits.report(made_scans(lambda size, ratio, rng: rng.random() < 0.05))
        rows = {cells[1]: cells for cells in ([c.strip() for c in row.split("|")] for row in text.splitlines())
                if len(cells) > 6}
        calm, two = rows["No enemy on the healer, unhurt"], rows["2 on the healer"]
        self.assertEqual((calm[3], calm[6]), ("240", "1.00"))       # 0.1 missing is under MISSING
        self.assertEqual((two[3], two[4], two[5]), ("240", "0", calm[5]))

    def test_heals_are_expected_at_the_rate_of_the_same_run(self):
        scans = made_scans(lambda size, ratio, rng: rng.random() < 0.05)
        for s, scan in enumerate(scans):
            scan.moments = [ha.Moment(n, 0.5, 0.0, False, on, 0.0, "you" if s % 2 and k % 2 else None)
                            for n in range(20) for on in (0, 2) for k in range(40)]
        text = fits.report(scans)
        two = [cell.strip() for cell in text.split("| 2 on the healer |")[1].split("|")[:6]]
        self.assertEqual(two[2:5], ["1200", "1200.0", "1.00"])
        low, high = map(float, two[5].split(" to "))
        self.assertGreater(low, 0.8)        # every run's rate moves from 1/4 toward its own 1/2 or 0
        self.assertLess(high, 1.2)

    def test_the_simulators_constants_beside_the_same_counts(self):
        scans = made_scans(lambda size, ratio, rng: rng.random() < 0.05, runs=2)
        for scan in scans:
            scan.fights = {n: ha.Fight(0, 15 if n < 5 else 3, Counter(swing=0.6 if n in (0, 5, 6) else 0.59), False,
                                       False, False, held=Counter({0: 10.0}), healed=n != 6,
                                       low=Counter(all=10, answered=1 if n in (0, 5, 6) else 4)) for n in range(20)}
        rows = [[cell.strip() for cell in line.split("|")[2:-1]] for line in fits.constants_section(scans)
                if line.startswith(("| Attacked", "| Half"))]
        # The seventh pull was attacked, but nobody healed you in it: only its half seconds count.
        self.assertEqual([row[:2] + row[3:] for row in rows],
                         [["2 of 28", "7.14%", "0.62%", "no"], ["2 of 10", "20.00%", "17.00%", "no"],
                          ["6 of 60 against 136 of 340", "0.25", "0.51", "no"]])
        self.assertEqual(rows[1][2], "20.00% to 20.00%")        # both runs are alike
        for scan in scans:
            scan.fights = {n: fight for n, fight in scan.fights.items() if fight.size < 13}
        self.assertIn("| Attacked pulls from 13 attackers | 0 of 0 | n/a | n/a | 17.00% | n/a |",
                      fits.constants_section(scans))

    def scored(self, t, p, keep):
        """The log loss and AUC over swings, enemies and pulls, from their definitions."""
        cells = []
        for keys in (np.arange(len(t)), t.enemy, t.pull):
            among = defaultdict(list)
            for key, chance, turned in zip(keys[keep], p[keep], t.at_healer[keep]):
                among[key].append((chance, turned))
            q = np.array([1 - math.prod(1 - c for c, _ in rows) for rows in among.values()])
            y = np.array([any(turned for _, turned in rows) for rows in among.values()])
            above = q[y][:, None] - q[~y]
            cells += [f"{-np.log(np.where(y, q, 1 - q)).sum():.1f}",
                      f"{((above > 1e-12) + (abs(above) <= 1e-12) / 2).mean():.3f}"]
        return cells

    def test_every_number_of_the_comparison(self):
        scans = varied(made_scans(lambda *_: False))
        t, y = fits.tables(scans)[0], fits.tables(scans)[0].at_healer
        sizes = np.array([scans[s].fights[n].size for s, n in t.pulls])
        run_of, turned = (np.array([of[t.pull == n].max() for n in range(len(sizes))]) for of in (t.run, y))
        large, everything, runs = np.column_stack([np.ones(len(sizes)), sizes >= 13]), np.ones(len(t), bool), range(6)

        def without(x, y, run):
            """Each row by the fit on the other runs."""
            p = np.empty(len(y))
            for r in np.unique(run):
                p[run == r] = fits.chance(x[run == r], fits.fit(x[run != r], y[run != r]))
            return p

        def by_known(x, y, run):
            return fits.chance(x, fits.fit(x[run < 3], y[run < 3]))
        first, second = fits.report(scans).split("### Fitted on the known logs")
        second, weights = second.split("### Weights on all logs")
        for text, keep, chances in ((first, everything, without), (second, t.run >= 3, by_known)):
            printed, lines, losses, pulls = table(text), text.splitlines(), {}, {}
            for name, columns in fits.RULES.items():
                p = chances(fits.design(columns(t), len(t)), y, t.run)
                self.assertEqual(printed[name], self.scored(t, p, keep), name)
                losses[name] = -np.log(np.where(y, p, 1 - p))
                pulls[name] = 1 - np.array([math.prod(1 - p[t.pull == n]) for n in range(len(sizes))])
            present, kept = chances(large, turned, run_of), np.isin(run_of, t.run[keep])
            cells = printed["One rate per pull, two pack sizes (present form)"]
            self.assertEqual(cells[4], f"{-np.log(np.where(turned, present, 1 - present))[kept].sum():.1f}")
            self.assertEqual(cells[5], f"{fits.auc(present[kept], turned[kept]):.3f}")
            gains = {f"- {fits.THREAT} against {other.lower()}": [
                (losses[other] - losses[fits.THREAT])[(t.run == r) & keep].sum() for r in runs if r in t.run[keep]]
                for other in (fits.PACK, fits.JOINED, "First swing, and whether you had hit it")}
            gains |= {f"- {name} against the present form on whether any enemy turned in a pull": [
                np.log(np.where(turned, pulls[name] / present, (1 - pulls[name]) / (1 - present)))[run_of == r].sum()
                for r in runs if r in t.run[keep]] for name in (fits.THREAT, fits.ON_YOU)}
            for start, gain in gains.items():
                low, high = fits.interval(gain, float)
                self.assertIn(f"{start}: log loss lower by {sum(gain):.1f} ({low:.1f} to {high:.1f}), lower in "
                              f"{sum(g > 0 for g in gain)} of {len(gain)} runs.", lines)
        for name in (fits.THREAT, fits.HEALS_ONLY, fits.ON_YOU, fits.ABOVE):
            x = fits.design(fits.RULES[name](t), len(t))
            errors = fits.jackknife(np.array([fits.fit(x[t.run != r], y[t.run != r]) for r in runs]))
            self.assertEqual(table(weights)[name], [f"{w:.3f} ({e:.3f})" for w, e in zip(fits.fit(x, y), errors)])

    def test_turns_by_threat_ratio_and_by_a_label_of_the_pull(self):
        rows = [swing(100, target="healer"), swing(20, last="you"), swing(100, enemy=1),
                swing(480, pull=1), swing(20, pull=1, enemy=1, last="you", target="healer"),
                swing(20, pull=2, last="other")]
        t = fits.Table([scan_of(rows)], lambda row: True)
        chances = {fits.THREAT: np.array([0.5, 0.1, 0.2, 0.3, 0.6, 0.4]),
                   fits.HEALS_ONLY: np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6]),
                   fits.ON_YOU: np.array([0.6, 0.5, 0.4, 0.3, 0.2, 0.1])}
        text = "\n".join(fits.ratio_section(t, chances))
        first, later = table(text.split("| Later swing")[0]), table(text.split("| Later swing")[1])
        none = ["0", "0", "n/a", "0.0", "0.0", "0.0"]
        self.assertEqual([first[name] for name in ("below 0.5", "1.1 to 1.3", "4 or more", "AUC")], [
            none, ["2", "1", "50.0%", "0.7", "0.4", "1.0"], ["1", "0", "0.0%", "0.3", "0.4", "0.3"],
            ["", "", "", "1.000", "0.000", "1.000"]])
        self.assertEqual([later[name] for name in ("below 0.5", "1.1 to 1.3", "4 or more", "AUC")], [
            ["3", "1", "33.3%", "1.1", "1.3", "0.8"], none, none, ["", "", "", "1.000", "0.500", "0.500"]])
        # In the pulls labelled a: 1 - 0.5 x 0.9 x 0.8 + 0.4 by threat and 1 - 0.4 x 0.5 x 0.6 + 0.1 from heals on you.
        self.assertEqual(table(fits.group_section(t, chances, ["a", "b", "a"], "Label", ["a", "b"])), {
            "Label": ["Pulls", "Enemies", "Turns", "Predicted", "From heals on you", "Pulls with a turn", "Predicted",
                      "From heals on you"],
            "---": ["---:"] * 8, "a": ["2", "3", "1", "1.2", "1.6", "1", "1.0", "1.0"],
            "b": ["1", "2", "1", "0.9", "0.5", "1", "0.7", "0.4"]})

    def test_the_log_loss_of_each_coefficient(self):
        t, stays = fits.tables(varied(made_scans(lambda *_: False)))
        lines = fits.coefficient_section(t, stays)
        for title, grid, name, truth in (("Effective healing", fits.HEAL_GRID, "heal", 0.5),
                                         ("Damage", fits.DAMAGE_GRID, "damage", 1.0)):
            at = next(n for n, line in enumerate(lines) if line.startswith(f"| {title} |"))
            losses = []
            for c in grid:
                xs = [(fits.design([*more, fits.ratio(s, **{name: c})], len(s)), s.at_healer)
                      for s, more in ((t, [t.first]), (stays, []))]
                losses.append(sum(fits.log_loss(fits.chance(x, fits.fit(x, y)), y).sum() for x, y in xs))
            self.assertEqual(table(lines[at:at + 3])["Log loss"], [f"{loss:.1f}" for loss in losses])
            best, low, high = map(float, re.match(r"Best (\S+)\. The best value lies from (\S+) to (\S+) in 95%",
                                                  lines[at + 4]).groups())
            self.assertEqual(best, grid[losses.index(min(losses))])
            self.assertTrue(grid[0] < low <= min(best, truth) <= max(best, truth) <= high < grid[-1], (low, best, high))

    def test_spells_of_enemies_that_never_swing(self):
        scans = varied(made_scans(lambda *_: False))
        t = fits.tables(scans)[0]
        self.assertEqual(fits.caster_section(scans, t)[0], "No enemy fought with direct spells alone.")
        spells = [swing(480, cast=True, enemy=90, target="healer"), swing(100, cast=True, enemy=90, last="you"),
                  swing(20, cast=True, enemy=91, last="other"), swing(480, cast=True, enemy=91, last="healer")]
        scans[2].swings += spells
        w = fits.fit(fits.design(fits.RULES[fits.THREAT](t), len(t)), t.at_healer)
        p = [1 / (1 + math.exp(-w[0] - w[1] * (row.last is None) - w[2] * math.log((row.damage + 20) / 100)))
             for row in spells[:3]]
        self.assertEqual(
            fits.caster_section(scans, t)[0],
            "2 enemies never swung and hit one member with 3 direct spells while not on the healer. "
            f"1 hit the healer, {sum(p):.1f} by the rule fitted on swings (AUC 1.000).")

    def test_damage_to_the_healer_and_the_pulls_it_came_in(self):
        def fight(size, dealt, held, healer_died=False, first=False, died=False):
            return ha.Fight(0, size, Counter(dealt), died, healer_died, first, held=Counter(held))
        rows = table(fits.damage_section([scan_of(fights=dict(enumerate([
            fight(1, dict(swing=0.3, spell=0.2, other=0.04, unseen=0.03, area=0.02), {0: 5, 1: 4}),
            fight(3, dict(swing=0.6), {1: 1, 2: 2, 3: 3}, healer_died=True, died=True),      # just attacked
            fight(15, dict(area=1.0), {2: 7}, healer_died=True, first=True), fight(2, {}, {1: 6}),
            fight(5, dict(swing=0.1, spell=0.6, other=0.5), {0: 9})])))]))
        fourth = "1 0.60 0.00 0.00 0.00 0.00 1 5 1 1 0 1"
        for name, cells in {
                "1": "1 0.30 0.20 0.04 0.03 0.02 4 0 0 0 0 0", "2-4": "2 0.60 0.00 0.00 0.00 0.00 7 5 1 1 0 1",
                "5-12": "1 0.10 0.60 0.50 0.00 0.00 0 0 0 0 0 0", "13+": "1 0.00 0.00 0.00 0.00 1.00 0 7 1 1 1 0",
                "All": "5 1.00 0.80 0.54 0.03 1.02 11 12 2 2 1 1",
                "The healer died": "2 0.60 0.00 0.00 0.00 1.00 1 12 2 2 1 1", "You died": fourth,
                "Attacked, 1": "0 0.00 0.00 0.00 0.00 0.00 0 0 0 0 0 0", "Attacked, 2-4": fourth,
                "Attacked, 5-12": "1 0.10 0.60 0.50 0.00 0.00 0 0 0 0 0 0",
                "Attacked, 13+": "1 0.00 0.00 0.00 0.00 1.00 0 7 1 1 1 0",
                "Attacked, half or more from enemies on the healer": "2 0.70 0.60 0.50 0.00 0.00 1 5 1 1 0 1"}.items():
            self.assertEqual(rows[name], cells.split(), name)

    def test_heals_on_you_by_the_state_of_the_healer(self):
        def moment(pull, heal=None, on=0, recent=0.0, hurt=0.0, dead=False, missing=0.5):
            return ha.Moment(pull, missing, hurt, dead, on, recent, heal)

        def fights(*casts):
            return {n: ha.Fight(0, 3, Counter(area=0.6 * (n == 0)), False, False, False, list(casts) * (n == 0))
                    for n in range(3)}      # the first pull is attacked
        # Unhurt and alone, the healer heals you in half of the moments: 18 of 20 in one run and 2 of 20 in the other.
        # Moved toward each run by OWN_RATE that is 0.5 x (10 + 18) / (10 + 10) = 0.7 a moment, and 0.3.
        one = [moment(2, heal) for heal in ["you"] * 18 + ["self", "other"]] + [
            moment(0, "you", 1, 0.05, 0.3), moment(0, None, 2, 0.1, 0.5), moment(1, "self", 4, 0.4, 0.7),
            moment(1, dead=True, recent=0.5, hurt=1.0), moment(0, "other", recent=0.2), moment(0, dead=True)]
        other = [moment(1, heal) for heal in ["you"] * 2 + [None] * 18] + [
            moment(0, "you", hurt=0.4), moment(0, "you", missing=0.1)]      # the last misses under MISSING
        rows = table(fits.heal_section([
            scan_of(fights=fights((0, 2.0), (0, 3.0), (0, 2.2), (2, 4.0)), moments=one),
            scan_of(fights=fights((1, 2.5), (3, 3.5), (5, 4.5)), moments=other, begin=1e6)]))
        recent = "Damage to the healer in 6 s, {} of your health"
        hurt = "Healer missing {} of the healer's own health"
        for name, cells in {
                "No enemy on the healer, unhurt": ["2", "40", "20", "20.0", "1.00", "0.33 to 1.29", "1", "1"],
                "Healer dead": ["2", "2", "0", "1.4", "0.00", "0.00 to 0.00", "0", "0"],
                "0 on the healer": ["4", "42", "21", "21.0", "1.00", "0.48 to 1.22", "1", "2"],
                "1 on the healer": ["1", "1", "1", "0.7", "1.43", "1.43 to 1.43", "0", "0"],
                "2 on the healer": ["1", "1", "0", "0.7", "0.00", "0.00 to 0.00", "0", "0"],
                "3+ on the healer": ["1", "1", "0", "0.7", "0.00", "0.00 to 0.00", "1", "0"],
                recent.format("0 to 0.05"): ["1", "1", "1", "0.7", "1.43", "1.43 to 1.43", "0", "0"],
                recent.format("0.05 to 0.1"): ["1", "1", "0", "0.7", "0.00", "0.00 to 0.00", "0", "0"],
                recent.format("0.1 to 0.2"): ["1", "1", "0", "0.7", "0.00", "0.00 to 0.00", "0", "1"],
                recent.format("0.2 to 0.4"): ["1", "1", "0", "0.7", "0.00", "0.00 to 0.00", "1", "0"],
                recent.format("over 0.4"): ["0", "0", "0", "0.0", "n/a", "n/a", "0", "0"],
                hurt.format("0% to 30%"): ["3", "41", "20", "20.7", "0.97", "0.33 to 1.22", "1", "2"],
                hurt.format("30% to 50%"): ["2", "2", "2", "1.0", "2.00", "1.43 to 3.33", "0", "0"],
                hurt.format("50% to 70%"): ["1", "1", "0", "0.7", "0.00", "0.00 to 0.00", "0", "0"],
                hurt.format("70% to 100%"): ["1", "1", "0", "0.7", "0.00", "0.00 to 0.00", "1", "0"],
                "Attacked pulls, enemy on the healer": ["1", "2", "1", "1.4", "0.71", "0.71 to 0.71", "0", "0"],
                "Attacked pulls, no enemy on the healer": ["2", "2", "1", "1.0", "1.00", "0.00 to 3.33", "0", "1"],
                "0": ["3", "2.20"], "1": ["1", "2.50"], "2": ["1", "4.00"], "3+": ["2", "4.00"]}.items():
            self.assertEqual(rows[name], cells, name)

    def test_the_first_table_counts_logs_pulls_and_swings(self):
        rows = [swing(), swing(pull=1)]
        text = fits.report([scan_of(rows, known=True, pulls=9, outside=2, alone=3),
                            scan_of(rows[:1], begin=1e6, pulls=8, outside=4, alone=1),
                            scan_of(begin=2e6, pulls=5, outside=5)], refused=2)
        self.assertEqual([table(text)[name] for name in ("Known", "Others")],
                         [["1", "1", "9", "2", "3", "2", "2"], ["2", "1", "13", "9", "1", "1", "1"]])
        self.assertIn("2 files are not advanced combat logs.", text)

    def test_too_few_turns_say_so(self):
        self.assertIn("Too few swings", fits.report([]))
        self.assertIn("Too few swings", fits.report(made_scans(lambda *_: False)))
        one_run = made_scans(lambda size, ratio, rng: rng.random() < 0.3, runs=1)
        self.assertIn("Too few swings", fits.report(one_run))       # nothing is left to fit when it is left out


if __name__ == "__main__":
    unittest.main()
