"""research/trinket_routes.py: what a route carries from fight to fight and how plans are compared."""
from dataclasses import replace
from unittest import mock
import unittest

import checkout_paths  # noqa: F401
import test_solo_play
from research import solo_play as solo, trinket_kits as tk, trinket_routes as tr

BASE = test_solo_play.BASE
PLAN = solo.Plan(solo.Play(BASE, solo.RETRIBUTION), solo.Play(BASE, solo.RETRIBUTION))
ONE = tr.Scene("one", (1,), plan=PLAN)
M, J, E, B, S = tk.M, tk.J, tk.E, tk.BANANA, tk.SHARD


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Fixture(test_solo_play.Played):
            pass
        Fixture.setUpClass()
        cls.addClassCleanup(Fixture.doClassCleanups)
        cls.dress = tr.Dresser(replace(Fixture.kit, uses=()), tr._steps(Fixture.ch.model))

    def play(self, plan, scene=ONE, seed=3):
        return tr.route(self.dress, scene, plan, seed)

    def test_every_plan_meets_the_same_enemies(self):
        met = []
        for plan in (tk.Plan((M, J)), tk.Plan((E, B, S), (E,), ((E, "ready"), (B, "ready")))):
            with mock.patch.object(tr, "fight", wraps=tr.fight) as fight:
                self.play(plan, replace(ONE, sizes=(1, 2, 3)))
            met.append([call.args[4] for call in fight.call_args_list])
        self.assertEqual(*met)

    def test_a_use_waits_for_its_cooldown_across_fights(self):
        ready = ((E, "ready"), (B, "ready"))
        got = self.play(tk.Plan((E, B), use=ready))
        long = solo.FIGHTS * (got["each"] + ONE.pause)
        self.assertEqual(got["uses"][E], 1 + int(long // 600))
        self.assertAlmostEqual(got["uses"][B], 1 + long // 300, delta=1)
        self.assertEqual(self.play(tk.Plan((E, B), use=((E, "never"), (B, "never"))))["uses"], {})
        self.assertEqual(self.play(tk.Plan((E, B), use=((E, "fight"), (B, "fight"))))["uses"], {})     # one enemy at a time

    def test_a_trinket_is_exchanged_while_it_cools(self):
        got = self.play(tk.Plan((E, S, J), (E,), ((E, "ready"),)), replace(ONE, pause=60.))
        self.assertGreaterEqual(got["exchanges"], 2)
        self.assertEqual(self.play(tk.Plan((E, S), use=((E, "ready"),)))["exchanges"], 0)

    def test_the_shard_helps_more_against_demons_and_the_jewel_in_the_forest(self):
        demons, forest = replace(ONE, demons=1.), replace(ONE, zone=tr.FOREST)

        def each(plan, scene):
            return sum(self.play(plan, scene, c)["each"] for c in range(4))
        never = tk.Plan((S, tk.GUARDIAN))
        self.assertLess(each(never, demons), each(never, ONE))
        self.assertLess(each(tk.Plan((J, tk.GUARDIAN)), forest), each(tk.Plan((J, tk.GUARDIAN)), ONE))

    def test_a_priest_ends_fights_sooner(self):
        helped = replace(ONE, partner=tr.Partner(dps=60.))
        self.assertLess(self.play(tk.Plan((M, J)), helped)["each"], self.play(tk.Plan((M, J)))["each"])

    def test_a_route_that_kills_you_goes_on(self):
        got = self.play(tk.Plan((E, M, J), (E,), ((E, "ready"),)), replace(ONE, hits=100.))
        self.assertEqual((got["died"], got["least"]), (solo.FIGHTS, 0.))

    def test_more_enemies_leave_less_health(self):
        starts = [(self.dress.kit.setup.char["MANA"], self.dress.kit.setup.char["HP"])]
        calm = [self.play(tk.Plan((M, J)), seed=c)["low"] for c in range(3)]
        hard = tr.stressed(self.dress, ONE, tk.Plan((M, J)), starts, 6)
        self.assertLess(sum(hard) / 6, sum(calm) / 3)


class Plans(unittest.TestCase):
    def test_each_way_to_use_a_trinket_is_played_once(self):
        made = tr.with_uses(tk.owned_plans(), tr.WAYS)
        self.assertIn(f"{M} + {J}", made)
        self.assertEqual(len({(p.carry[:2], p.carry, p.swap, p.use) for p in made.values()}), len(made))
        self.assertEqual({p.use for n, p in made.items() if n.startswith(f"{E} + {S} ")},
                         {((E, "ready"),), ((E, "fight"),)})

    def test_a_snapshot_loses_what_its_trinkets_give(self):
        ring = dict(name="Ring", slot=11, stats={"Stamina": 5.})
        jewel = dict(name=J, slot=13, stats={"Crit (1%)": .5, "Spell power": 24.})
        other = dict(name="Odd Trinket", slot=14, stats={"Stamina": 7.})
        data, stats, names = tr.bare(dict(items=dict(equipped=[ring, jewel, other])), tr.FOREST)
        self.assertEqual(data["items"]["equipped"], [ring])
        self.assertEqual(stats, {"Crit (1%)": .5, "Spell power": 24., "Stamina": 7.})
        self.assertEqual(names, [J, "Odd Trinket"])

    def test_the_report_compares_with_the_base(self):
        rows = [dict(each=20. + k, died=0, low=.8, priest=0., exchanges=1, uses={E: 1}) for k in range(3)]
        better = [dict(r, each=r["each"] - 1) for r in rows]
        found = tr.summary({"one": {"base": (rows, [.5, .5]), "new": (better, [.6, 0.])}}, "base")
        self.assertEqual(found["one"]["new"]["each"][1:], (-1., 0.))
        self.assertEqual(found["one"]["new"]["stress died"][0], .5)
        doc = dict(level=55, snapshot=1, chains=3, fights=12, stress=2, rolls=0, base="base", summary=found)
        self.assertIn("| new | -4.76 ± 0.00 |", "\n".join(tr.report(doc)))


if __name__ == "__main__":
    unittest.main()
