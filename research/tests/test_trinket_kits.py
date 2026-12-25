"""research/trinket_kits.py: what a worn trinket does in a pull, when it is exchanged and what a report compares."""
import unittest
from dataclasses import replace
from unittest import mock

import checkout_paths  # noqa: F401
from model import forever_prot_weights_model as model
from test_cooldown_spends import ORDERS, SPENDS, pull, visit
from research import cooldown_spends as cs, trinket_kits as tk

M, J, E, T = tk.M, tk.J, tk.E, tk.T
SMALL = {n: s for n, s in SPENDS.items() if n != cs.CLOUD}


def steps(setup):
    return model.stat_steps(setup.char, {}, setup.talents, setup.values)


def made(*pulls, free=60.0):
    v = visit(*pulls)
    v.free = [[]] + [[(b.at - free, b.at)] for b in pulls[1:]]
    return v


def play(v, plan, trial=0, **kw):
    return tk.play(v, ORDERS, plan, SMALL, tk.Wardrobe(v, steps, ()), trial, 0, **kw)[0]


def many(gap=120.0, count=8, **kw):
    return made(*(pull(1e6 + gap * i, **{**dict(swing=500., n=6, seconds=25.), **kw}) for i in range(count)))


class Exchange(unittest.TestCase):
    def test_a_trinket_makes_room_while_it_cools_and_comes_back_before_it_is_ready(self):
        plan = tk.TODAY
        self.assertEqual(tk.desired(plan, {}, 0.), {E, M})
        self.assertEqual(tk.desired(plan, {E: 100.}, 0.), {J, M})
        self.assertEqual(tk.desired(plan, {E: 60.}, 0.), {E, M})
        self.assertEqual(tk.desired(tk.Plan((E, T, M), (E, T)), {E: 500., T: 100.}, 0.), {E, M})

    def test_a_trinket_put_on_waits_before_its_use(self):
        ready = {E: 90.}
        worn, count = tk.exchange(tk.TODAY, [(0., 50.)], frozenset({M, J}), ready, 0., 1)
        self.assertEqual((worn, count), ({E, M}, 1))
        self.assertEqual(ready[E], 90.)         # comes on at 32 s, so its own cooldown is longer than the wait
        ready = {E: 90.}
        tk.exchange(tk.TODAY, [(80., 100.)], frozenset({M, J}), ready, 0., 1)
        self.assertEqual(ready[E], 112.)

    def test_nothing_changes_in_combat_or_when_forgotten(self):
        for free, plan in (([], tk.TODAY), ([(0., 1.)], tk.TODAY), ([(0., 50.)], replace(tk.TODAY, forget=1.))):
            self.assertEqual(tk.exchange(plan, free, frozenset({E, M}), {E: 600.}, 0., 1), ({E, M}, 0))


class Raised(unittest.TestCase):
    def test_six_levels_change_the_sheet_and_the_enemies_and_nothing_of_the_visit(self):
        v = many(count=2)
        up = tk.cv.raised(v, 1.3)
        up.free = v.free
        was, now = v.pulls[0], up.pulls[0]
        self.assertEqual(now.setup.char["LEVEL"], was.setup.char["LEVEL"] + 6)
        self.assertAlmostEqual(now.start.health / now.setup.char["HP"], was.start.health / was.setup.char["HP"])
        self.assertAlmostEqual(now.encounter.mobs[0].swing, 1.3 * was.encounter.mobs[0].swing)
        self.assertEqual(now.at, was.at)
        self.assertGreater(play(up, tk.TODAY)["cost"], 0)

    def test_every_pair_is_also_played_with_the_exchange(self):
        self.assertEqual(len(tk.pairs([M, T, J])), 1 + 3 * 3)
        self.assertEqual(len(tk.pairs([M, E])), 2)


class Uses(unittest.TestCase):
    def test_a_use_follows_its_cue_and_its_cooldown(self):
        got = play(many(), tk.Plan((M, T)))
        self.assertEqual(got[f"use {T}"], 4)        # 180 s of cooldown, a pull every 120 s
        self.assertEqual(play(many(), tk.Plan((M, T), use=((T, "never"),))).get(f"use {T}", 0), 0)
        self.assertEqual(play(many(n=2), tk.Plan((M, T))).get(f"use {T}", 0), 0)

    def test_a_shield_absorbs_no_more_than_it_holds_and_only_swings(self):
        got, none = play(many(), tk.Plan((M, T))), play(many(), tk.Plan((M, T), use=((T, "never"),)))
        self.assertGreater(got["warded"], 0)
        self.assertLessEqual(got["warded"], 630 * got[f"use {T}"] + 1e-6)
        self.assertLess(got["taken"], none["taken"])

    def test_todays_plan_exchanges_after_each_use_of_the_cloud(self):
        got = play(many(count=12), tk.TODAY)
        self.assertEqual(got[f"use {E}"], 3)        # at 0, 600 and 1200 s
        self.assertGreaterEqual(got["exchanges"], 4)
        self.assertGreater(got["jewel"], 0)
        self.assertEqual(play(many(count=12), tk.Plan((M, E)))["exchanges"], 0)

    def test_every_trinket_plays_and_reports(self):
        v = many(count=3)
        study = tk.Study([v], ORDERS, SMALL, 2, 0)
        tk._study = study
        tk._ready.clear()
        tk._ready["steps"] = steps
        found = {n: {0: [tk.play(v, ORDERS, p, SMALL, tk.Wardrobe(v, steps, ()), k, 0) for k in range(2)]}
                 for n, p in tk.plans().items()}
        base = next(iter(found))
        rows = tk.summary(found, base)
        self.assertEqual(rows[base]["cost"][1], 0.)
        doc = dict(title="t", base=base, trials=2, seed=0, snapshot=0, visits=[("a", 3)], summary=rows)
        self.assertEqual("\n".join(tk.report(doc)).count("\n| "), len(found) + 1)

    def test_added_enemies_meet_the_buffed_sheet_too(self):
        v = many(count=2, swing=900.)
        cases = [(1., (p.setup, p.encounter, p.start)) for p in v.pulls]
        troubled = {t.key: [enc for _, (_, enc, _) in tk.ad.troubled(cases, t)] for t in tk.TROUBLES}
        dress = tk.Wardrobe(v, steps, ())
        often = replace(tk.TRINKETS[M], chance=.5)
        with mock.patch.dict(tk.TRINKETS, {M: often}):
            total, branches = tk.play(v, ORDERS, tk.Plan((M, J)), SMALL, dress, 0, 0, troubled)
        self.assertGreater(total[f"use {M}"], 0)
        self.assertEqual({key for _, key, _, _ in branches}, {t.key for t in tk.TROUBLES})
        more = tk.ev.ad.troubled(cases, tk.TROUBLES[-1])[0][1][1]
        self.assertEqual([len(dress.pull(0, frozenset({M, J}), (), frozenset({M}), e).incoming)
                          for e in (more, v.pulls[0].encounter)], [len(more.mobs), len(v.pulls[0].encounter.mobs)])

    def test_a_buff_changes_the_sheet_only_while_it_lasts(self):
        v = many(count=1)
        dress = tk.Wardrobe(v, steps, ("stronghold or city",))
        name = "Mark of Tyranny"
        worn, plain = dress.sheet(0, frozenset({name})), v.pulls[0].setup
        self.assertAlmostEqual(worn.char["DODGE"], plain.char["DODGE"] + 1)
        self.assertEqual(dress.sheet(0, frozenset({name}), (), frozenset({name})).char["HP"], plain.char["HP"] + 1240)
        t, p = tk.TRINKETS[name], v.pulls[0]
        sim = tk.KitPull(worn, p.encounter, p.start, cs.ps.Priority(()), (), 1)
        sim.wear((t,), lambda up: dress.pull(0, frozenset({name}), (), up, p.encounter), ("stronghold or city",), 1, {}, {})
        sim.effect(t)
        self.assertEqual(sim.max_hp, plain.char["HP"] + 1240)
        sim.now = t.seconds + .1
        sim.expire()
        self.assertEqual(sim.max_hp, plain.char["HP"])

    def test_the_fields_are_all_that_a_sheet_changes(self):
        v = many(count=1)
        p = v.pulls[0]
        for buff in ({s: 21. for s in tk.ALL_STATS}, {"Armor": 725.}, {"Block (1%)": 8.}, {"Dodge (1%)": 20.}):
            other = cs.ps.Pull(tk.with_stats(p.setup, buff, steps), p.encounter, p.start, None, (), 1)
            mine = cs.ps.Pull(p.setup, p.encounter, p.start, None, (), 1)
            differ = {k for k in vars(mine) if repr(vars(mine)[k]) != repr(vars(other)[k])
                      and " at 0x" not in repr(vars(mine)[k])}
            self.assertLessEqual(differ - {"max_hp", "health", "mana", "health_min"}, set(tk.FIELDS), buff)


if __name__ == "__main__":
    unittest.main()
