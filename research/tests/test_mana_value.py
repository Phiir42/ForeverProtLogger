"""What mana is worth to the rest of a run (research/mana_value.py), on made-up tables whose best plans are known: the
hindsight plan against every possible sequence of plans, the learned plan where earlier runs say everything about the
next one, the plans that ignore your mana, the wait a price buys, and what a player cannot know."""
import itertools
import random
import unittest
from types import SimpleNamespace

import checkout_paths  # noqa: F401
from pipeline import live_encounters as le
from research import mana_value as mv

SAVE, SPEND = "save", "spend"
PLANS = (SAVE, SPEND)
LAST = len(mv.LEVELS) - 1


def table(kind, plays, **kw):
    """A Table from {plan: level index -> (cost, threat, damage, next opening)} with one die."""
    return mv.Table(kind=kind, opened=kw.pop("opened", 1.0), fill=kw.pop("fill", 30.0),
                    plays={plan: [[f(j)] for j in range(len(mv.LEVELS))] for plan, f in plays.items()}, **kw)


def three_pulls():
    """The first two pulls gain little from spending the bar and leave nothing. The last one's threat is 100 for a
    whole bar. The best run saves twice and then spends."""
    quiet = {SAVE: lambda j: (0.1, 10, 5, mv.LEVELS[j]), SPEND: lambda j: (0.1, 12, 6, 0.0)}
    big = {SAVE: lambda j: (0.5, 20, 9, None), SPEND: lambda j: (0.5, 20 + 80 * mv.LEVELS[j], 30, None)}
    return [table(0, quiet), table(1, quiet), table(2, big)]


def random_tables(rng, pulls):
    """Pulls with one die whose every play leaves exactly one of the LEVELS, so a sequence of plans has one value."""
    rows = {plan: [[(rng.random(), rng.random(), rng.random(), rng.choice(mv.LEVELS)) for _ in mv.LEVELS]
                   for _ in range(pulls)] for plan in PLANS}
    return [table(rng.randrange(4), {plan: (lambda j, r=rows[plan][i]: r[j]) for plan in PLANS}, opened=0.3)
            for i in range(pulls)]


def followed(tables, plans, part):
    """The total of one part when pull i plays plans[i], from the first pull's recorded opening."""
    share, total = tables[0].opened, 0.0
    for t, plan in zip(tables, plans):
        play = t.play(plan)[mv.LEVELS.index(share)][0]
        total, share = total + play[part], play[-1]
    return total


class Hindsight(unittest.TestCase):
    def test_the_known_best_plan_is_found(self):
        choice, total = mv.foresee(three_pulls(), PLANS, pick=mv.most_threat)
        self.assertEqual([choice.plan(i, 1.0) for i in range(3)], [SAVE, SAVE, SPEND])
        self.assertAlmostEqual(total[mv.THREAT], 10 + 10 + 100)
        # With nothing in the bar there is nothing to save for the last pull.
        self.assertEqual([choice.plan(i, 0.0) for i in range(2)], [SPEND, SPEND])

    def test_it_equals_the_best_of_every_sequence(self):
        rng = random.Random(5)
        for _ in range(20):
            tables = random_tables(rng, 6)
            every = list(itertools.product(PLANS, repeat=6))
            _, total = mv.foresee(tables, PLANS, pick=mv.least_cost)
            self.assertAlmostEqual(total[mv.COST], min(followed(tables, p, mv.COST) for p in every))
            choice, total = mv.foresee(tables, PLANS, pick=mv.most_threat)
            self.assertAlmostEqual(total[mv.THREAT], max(followed(tables, p, mv.THREAT) for p in every))
            share, played = tables[0].opened, 0.0
            for i, t in enumerate(tables):
                play = t.play(choice.plan(i, share))[mv.LEVELS.index(share)][0]
                played, share = played + play[mv.THREAT], play[-1]
            self.assertAlmostEqual(played, total[mv.THREAT])

    def test_a_break_starts_the_run_again(self):
        first, second, last = three_pulls()
        alone = table(1, {SAVE: lambda j: (0.1, 10, 5, None), SPEND: lambda j: (0.1, 12, 6, None)})
        choice, total = mv.foresee([first, alone, last], PLANS, pick=mv.most_threat)
        # Nothing carries over the break, so saving before it is worth nothing.
        self.assertEqual(choice.plan(1, 1.0), SPEND)
        self.assertAlmostEqual(total[mv.THREAT], 12 + 12 + 100)
        self.assertEqual(second.play(SAVE)[LAST][0][-1], 1.0)


class Learned(unittest.TestCase):
    def test_a_run_like_the_last_one_is_solved_exactly(self):
        tables = three_pulls()
        known, total = mv.foresee(tables, PLANS, pick=mv.most_threat)
        choice, value = mv.Past([(1.0, tables)], PLANS).learn(pick=mv.most_threat)
        for i, t in enumerate(tables):
            for share in mv.LEVELS:
                self.assertEqual(choice.plan(t.kind, share), known.plan(i, share))
        self.assertAlmostEqual(value[0, LAST][mv.THREAT], total[mv.THREAT])

    def test_the_values_are_those_of_playing_the_choice(self):
        """The elimination agrees with following the chance of each next pull step by step."""
        rng = random.Random(3)
        visits = [(w, [*random_tables(rng, 5), table(rng.randrange(4), {
            p: (lambda j: (0.2, 0.3, 0.1, None)) for p in PLANS})]) for w in (1.0, 0.4)]
        past = mv.Past(visits, PLANS)
        choice, value = past.learn(pick=mv.most_threat)
        cells = {(k, j): past.cells[k][choice.plan(k, share)][j].mean
                 for k in past.cells for j, share in enumerate(mv.LEVELS)}
        at, total = {(0, 3): 1.0} if (0, 3) in cells else {next(iter(cells)): 1.0}, 0.0
        start = next(iter(at))
        for _ in range(2000):
            ahead = {}
            for node, chance in at.items():
                (_, threat, _), onward = cells[node]
                total += chance * threat
                for after, share in onward.items():
                    ahead[after] = ahead.get(after, 0.0) + chance * share
            at = ahead
        self.assertAlmostEqual(value[start][mv.THREAT], total, places=6)

    def test_an_unknown_kind_plays_the_incumbent_and_does_not_wait(self):
        choice, value = mv.Past([], PLANS).learn(price=0.01)
        self.assertEqual((choice.plan(2, 0.5), choice.line(2), value), (SAVE, 0.0, {}))
        choice, _ = mv.Past([(1.0, three_pulls())], PLANS).learn(price=0.01)
        self.assertEqual((choice.plan(3, 0.5), choice.line(3)), (SAVE, 0.0))

    def test_the_owners_rule_keeps_the_incumbent_in_a_tie_and_puts_survival_first(self):
        tie = {SAVE: lambda j: (1.0, 100, 50, None), SPEND: lambda j: (1.0, 107, 50, None)}
        choice, _ = mv.Past([(1.0, [table(0, tie)])], PLANS).learn()
        self.assertEqual(choice.plan(0, 1.0), SAVE)            # 7% more threat is inside live_encounters.TOLERANCE
        more = dict(tie, **{SPEND: lambda j: (1.0, 120, 50, None)})
        choice, _ = mv.Past([(1.0, [table(0, more)])], PLANS).learn()
        self.assertEqual(choice.plan(0, 1.0), SPEND)
        deadly = dict(tie, **{SPEND: lambda j: (1.5, 900, 50, None)})
        choice, _ = mv.Past([(1.0, [table(0, deadly)])], PLANS).learn()
        self.assertEqual(choice.plan(0, 1.0), SAVE)

    def test_a_plan_can_cost_the_later_pulls_more_damage_than_it_deals(self):
        """Every plan but the deadly incumbent leaves an empty bar, whose next pull deals 900 less damage. The amounts
        of a plan count what follows less what follows the incumbent, so both of the others' damage is under zero."""
        first = table(0, {SAVE: lambda j: (9.0, 100, 50, 1.0), SPEND: lambda j: (1.0, 100, 50, 0.0),
                          "third": lambda j: (1.0, 100, 450, 0.0)})
        last = table(1, {plan: (lambda j: (1.0, 100, 100 + 900 * mv.LEVELS[j], None)) for plan in (*PLANS, "third")})
        choice, _ = mv.foresee([first, last], (*PLANS, "third"))
        self.assertEqual(choice.plan(0, 1.0), "third")
        choice, _ = mv.Past([(1.0, [first, last])], (*PLANS, "third")).learn()
        self.assertEqual(choice.plan(0, 1.0), "third")

    def test_the_builds_selection_decides_wherever_damage_is_positive(self):
        rng = random.Random(11)
        picked = set()
        for _ in range(400):
            rows = [dict(plan=k, survival=rng.choice((1.0, 1.02, 1.3)), value=rng.choice((90.0, 97.0, 100.0)),
                         paired_costs=[(1.0, [rng.random() * 0.01 for _ in range(3)])],
                         dps=rng.choice((40.0, 46.0, 50.0))) for k in range(4)]
            self.assertIs(mv.select(rows), le.select(rows))
            picked.add(mv.select(rows)["plan"])
        self.assertEqual(picked, {0, 1, 2, 3})

    def test_weights_decide_between_runs_that_disagree(self):
        a = [table(0, {SAVE: lambda j: (0, 10, 0, None), SPEND: lambda j: (0, 30, 0, None)})]
        b = [table(0, {SAVE: lambda j: (0, 30, 0, None), SPEND: lambda j: (0, 10, 0, None)})]
        for w, best in ((0.9, SPEND), (0.1, SAVE)):
            choice, _ = mv.Past([(w, a), (1 - w, b)], PLANS).learn(pick=mv.most_threat)
            self.assertEqual(choice.plan(0, 0.0), best)


class TieBreak(unittest.TestCase):
    """Between plans that live_encounters.select leaves tied, the rule for recorded pulls, clause by clause."""

    def pick(self, *challengers):
        """The position owners_rule picks among a plan and challengers whose four pulls differ from it by (survival
        cost, its spread, threat, its spread). Two standard errors of the mean are 1.15 spreads."""
        rows = []
        for k, (cost, wide, threat, broad) in enumerate(((0.0,) * 4, *challengers)):
            units = [(1.0, 1.0 + cost + a * wide, 100.0 + threat + b * broad, 50.0)
                     for a, b in ((-1, -1), (-1, 1), (1, -1), (1, 1))]
            rows.append(dict(plan=k, survival=1.0 + cost, value=100.0 + threat, dps=50.0, units=units,
                             paired_costs=[(1.0, [1.0 + cost] * 2)] * 4))
        return mv.owners_rule(rows)["plan"]

    def test_more_threat_wins_only_when_survival_is_not_worse(self):
        self.assertEqual(self.pick((0.0, 0.0, 5.0, 1.0)), 1)
        self.assertEqual(self.pick((0.01, 0.001, 5.0, 1.0)), 0)        # worse by nine errors of its cost
        self.assertEqual(self.pick((0.01, 0.012, 5.0, 1.0)), 1)        # by 1.4, within two

    def test_a_gain_within_two_errors_is_none(self):
        self.assertEqual(self.pick((0.0, 0.0, 3.0, 1.0)), 1)
        self.assertEqual(self.pick((0.0, 0.0, 3.0, 4.0)), 0)           # 1.3 errors of its threat
        self.assertEqual(self.pick((-0.01, 0.012, 0.0, 0.0)), 0)       # 1.4 errors of its cost

    def test_a_safer_plan_wins_whatever_its_threat(self):
        self.assertEqual(self.pick((-0.01, 0.001, -5.0, 1.0)), 1)
        self.assertEqual(self.pick((0.0, 0.0, 5.0, 1.0), (-0.005, 0.001, 0.0, 0.0), (-0.01, 0.001, -2.0, 1.0)), 3)

    def test_of_several_with_more_threat_the_most_wins(self):
        self.assertEqual(self.pick((0.0, 0.0, 3.0, 1.0), (0.0, 0.0, 5.0, 1.0), (0.0, 0.0, 4.0, 1.0)), 2)


def once(kind, amounts, after=None, dice=1, **kw):
    """A Table whose every play of a plan costs the same: {plan: (cost, threat, damage)}, leaving `after`."""
    return mv.Table(kind=kind, opened=kw.pop("opened", 1.0), fill=30.0, plays={
        plan: [[(*row, after)] * dice for _ in mv.LEVELS] for plan, row in amounts.items()}, **kw)


class Blind(unittest.TestCase):
    """One plan per kind of pull, or for every pull, whatever your mana: what a player can follow who can't read it."""

    def learn(self, *visits, plans=PLANS, **kw):
        return mv.Past(visits, plans).learn_blind(**kw)

    def test_the_known_best_plan_of_each_kind_is_found(self):
        choice = self.learn((1.0, three_pulls()), pick=mv.most_threat)
        for share in mv.LEVELS:
            self.assertEqual([choice.plan(kind, share) for kind in range(4)], [SAVE, SAVE, SPEND, SAVE])

    def test_a_single_plan_is_the_best_of_them_played_whole(self):
        """Four pulls of four kinds, so the chain of kinds is the run itself."""
        rng, picked = random.Random(17), set()
        for _ in range(40):
            tables = [mv.Table(**{**t.__dict__, "kind": k}) for k, t in enumerate(random_tables(rng, 4))]
            whole = {plan: followed(tables, [plan] * 4, mv.THREAT) for plan in PLANS}
            choice = self.learn((1.0, tables), pick=mv.most_threat, by_kind=False)
            self.assertEqual({choice.plan(kind, share) for kind in range(4) for share in mv.LEVELS},
                             {max(whole, key=whole.get)})
            picked.add(choice.default)
            # No kind alone does better with another plan.
            choice = self.learn((1.0, tables), pick=mv.least_cost)
            chosen = [choice.plan(kind, 0.5) for kind in range(4)]
            for kind, plan in itertools.product(range(4), PLANS):
                other = [*chosen[:kind], plan, *chosen[kind + 1:]]
                self.assertLessEqual(followed(tables, chosen, mv.COST), followed(tables, other, mv.COST) + 1e-9)
        self.assertEqual(picked, set(PLANS))

    def test_the_rows_hold_what_playing_a_plan_whole_gives(self):
        rng = random.Random(23)
        tables = [mv.Table(**{**t.__dict__, "kind": k}) for k, t in enumerate(random_tables(rng, 4))]
        rows = []
        mv.Past([(1.0, tables)], PLANS).learn_blind(by_kind=False, pick=lambda found: rows.extend(found) or found[0])
        for row in rows:
            for part, key in ((mv.COST, "survival"), (mv.THREAT, "value"), (mv.DEALT, "dps")):
                self.assertAlmostEqual(4 * row[key], followed(tables, [row["plan"]] * 4, part))
            self.assertAlmostEqual(sum(w * costs[0] for w, costs in row["paired_costs"]),
                                   followed(tables, [row["plan"]] * 4, mv.COST))

    def test_every_pull_counts_once_however_many_dice_it_has(self):
        """The only pull of its kind gains 10 with SPEND on each of four dice, and each of two others loses 6."""
        tables = [once(0, {SAVE: (1, 0, 1), SPEND: (1, 10, 1)}, 1.0, dice=4),
                  once(1, {SAVE: (1, 6, 1), SPEND: (1, 0, 1)}, 1.0), once(1, {SAVE: (1, 6, 1), SPEND: (1, 0, 1)})]
        choice = self.learn((1.0, tables), pick=mv.most_threat, by_kind=False)
        self.assertEqual(choice.plan(0, 1.0), SAVE)

    def test_the_tie_margins_are_those_of_a_pull_of_the_kind(self):
        """20% more threat in one pull of eleven is under 2% of a run's, and still changes that pull's order, as the
        build chooses one for each band."""
        rare = once(0, {SAVE: (1, 100, 50), SPEND: (1, 120, 50)}, 1.0, dice=2)
        often = [once(1, {SAVE: (1, 100, 50), SPEND: (1, 100, 50)}, 1.0) for _ in range(9)]
        tables = [rare, *often, once(1, {SAVE: (1, 100, 50), SPEND: (1, 100, 50)})]
        choice = self.learn((1.0, tables))
        self.assertEqual([choice.plan(kind, 1.0) for kind in (0, 1)], [SPEND, SAVE])

    def test_a_run_starts_again_after_a_break(self):
        """The second pull opens full after a break, so what the first leaves can't make its plan worse."""
        spend = {SAVE: lambda j: (0.1, 10, 5, None), SPEND: lambda j: (0.1, 30, 6, None)}
        late = {plan: (lambda j: (0.1, 100 * mv.LEVELS[j], 5, None)) for plan in PLANS}
        choice = self.learn((1.0, [table(0, spend), table(1, late)]), pick=mv.most_threat)
        self.assertEqual(choice.plan(0, 1.0), SPEND)
        joined = {SAVE: lambda j: (0.1, 10, 5, 1.0), SPEND: lambda j: (0.1, 30, 6, 0.0)}
        choice = self.learn((1.0, [table(0, joined), table(1, late)]), pick=mv.most_threat)
        self.assertEqual(choice.plan(0, 1.0), SAVE)

    def test_the_line_you_drink_to_decides_what_pays(self):
        """SPEND pays from 40% of the bar, and the pulls open at 10%."""
        def pull(after):
            return table(2, {SAVE: lambda j: (0.1, 10, 5, after),
                             SPEND: lambda j: (0.1, 30 if mv.LEVELS[j] >= 0.4 else 0, 5, after)}, opened=0.1)
        for by_kind in (True, False):
            for line, plan in ((0.0, SAVE), (0.4, SPEND)):
                choice = self.learn((1.0, [pull(0.1), pull(0.1), pull(None)]), line=line, by_kind=by_kind,
                                    pick=mv.most_threat)
                self.assertEqual(choice.plan(2, 0.1), plan, (by_kind, line))

    def test_a_pull_leaves_what_it_leaves_after_the_drink(self):
        """From 40% the first pull leaves a full bar and from less an empty one. SPEND pays in the second pull from a
        full bar alone."""
        first = table(0, {plan: (lambda j: (0.1, 10, 5, 1.0 if mv.LEVELS[j] >= 0.4 else 0.0)) for plan in PLANS},
                      opened=0.1)
        last = table(1, {SAVE: lambda j: (0.1, 10, 5, None),
                         SPEND: lambda j: (0.1, 30 if mv.LEVELS[j] == 1.0 else 0, 5, None)})
        for line, plan in ((0.0, SAVE), (0.4, SPEND)):
            choice = self.learn((1.0, [first, last]), line=line, pick=mv.most_threat)
            self.assertEqual(choice.plan(1, 1.0), plan, line)

    def test_a_kind_no_earlier_run_met(self):
        """It gets the incumbent, or the plan of every pull. With no earlier run both are the incumbent."""
        tables = [once(0, {SAVE: (1, 10, 5), SPEND: (1, 90, 5)}, dice=2)]
        self.assertEqual(self.learn((1.0, tables)).plan(3, 0.5), SAVE)
        self.assertEqual(self.learn((1.0, tables), by_kind=False).plan(3, 0.5), SPEND)
        for by_kind in (True, False):
            self.assertEqual(self.learn(by_kind=by_kind).plan(0, 0.5), SAVE)

    def test_later_runs_weigh_as_given(self):
        a = [once(0, {SAVE: (1, 10, 5), SPEND: (1, 30, 5)})]
        b = [once(0, {SAVE: (1, 30, 5), SPEND: (1, 10, 5)})]
        for by_kind in (True, False):
            for w, best in ((0.9, SPEND), (0.1, SAVE)):
                choice = self.learn((w, a), (1 - w, b), pick=mv.most_threat, by_kind=by_kind)
                self.assertEqual(choice.plan(0, 0.0), best)


class Drinking(unittest.TestCase):
    def tables(self):
        """Two pulls of a kind that costs one healer pool more when it opens under 30% of maximum."""
        flat = {SAVE: lambda j: (1.0 if mv.LEVELS[j] >= 0.3 else 2.0, 10, 5, 0.1)}
        last = {SAVE: lambda j: (1.0 if mv.LEVELS[j] >= 0.3 else 2.0, 10, 5, None)}
        return [table(2, flat, opened=0.1), table(2, flat), table(2, last)]

    def test_the_wait_stops_where_a_second_stops_paying(self):
        # The step at 30% costs 9 s of the 30 s a whole bar takes, so it pays under 1/9 of a pool a second.
        for price, line in ((None, 0.0), (0.05, 0.3), (0.11, 0.3), (0.12, 0.0)):
            with self.subTest(price=price):
                self.assertEqual(mv.Past([(1.0, self.tables())], (SAVE,)).learn(price=price)[0].line(2), line)
                choice, total = mv.foresee(self.tables(), (SAVE,), price=price)
                self.assertEqual([choice.line(i) for i in range(3)], [line] * 3)
                # From 10% each pull waits for 20% of the bar: 6 s.
                self.assertAlmostEqual(total[mv.WAIT], 18.0 if line else 0.0)
                self.assertAlmostEqual(total[mv.COST], 3.0 if line else 6.0)

    def test_drinking_while_standing_still_lifts_the_next_opening_only_when_it_is_played(self):
        tables = self.tables()
        tables[1] = mv.Table(**{**tables[1].__dict__, "free": 0.2})
        for free, cost in ((False, 6.0), (True, 5.0)):
            self.assertAlmostEqual(mv.foresee(tables, (SAVE,), free=free)[1][mv.COST], cost)

    def test_the_first_pull_waits_too_when_it_is_worth_it(self):
        _, value = mv.Past([(1.0, self.tables())], (SAVE,)).learn(price=0.05)
        self.assertAlmostEqual(value[2, 1][mv.WAIT] - value[2, 3][mv.WAIT], 6.0)


class Grid(unittest.TestCase):
    def test_a_share_is_the_mix_of_its_neighbours(self):
        for share in (-0.1, 0.0, 0.05, 0.1, 0.299, 0.5, 0.99, 1.0, 1.2):
            mix = mv.between(share)
            self.assertAlmostEqual(sum(w for _, w in mix), 1.0)
            self.assertAlmostEqual(sum(w * mv.LEVELS[j] for j, w in mix), min(1.0, max(0.0, share)))
        self.assertEqual([mv.LEVELS[mv.nearest(x)] for x in (0.0, 0.04, 0.06, 0.45, 0.95)], [0.0, 0.0, 0.1, 0.4, 1.0])

    def test_a_pull_is_known_by_the_enemies_that_arrive_together(self):
        def encounter(*arrive):
            return SimpleNamespace(mobs=[SimpleNamespace(arrive=t) for t in arrive])
        self.assertEqual(mv.KINDS[mv.kind_of(encounter(0.5, 3, 5.5, 5.6, 40), False)], "2-4 enemies")
        self.assertEqual(mv.KINDS[mv.kind_of(encounter(0, 9, 9, 9, 9, 9), False)], "1 enemy")
        self.assertEqual(mv.KINDS[mv.kind_of(encounter(0, 1, 2, 3, 4), False)], "5+ enemies")
        self.assertEqual(mv.KINDS[mv.kind_of(encounter(0), True)], "boss")

    def test_a_pull_without_a_healer_uses_the_healers_rates(self):
        measures = dict(survival=None, taken=500.0, lowest=0.75)
        self.assertAlmostEqual(mv.pull_cost(measures, 1000), 0.327 * 0.5 + 1.198 * 0.25)
        self.assertEqual(mv.pull_cost(dict(measures, survival=0.4), 1000), 0.4)

    def test_elimination_solves_what_needs_an_exchange(self):
        rows = [[0.0, 2.0, 4.0, 2.0], [1.0, 1.0, 5.0, 0.0]]
        (a, b), (c, d) = mv.solve(rows)
        self.assertEqual((a, c), (3.0, 2.0))
        self.assertEqual((b, d), (-1.0, 1.0))


if __name__ == "__main__":
    unittest.main()
