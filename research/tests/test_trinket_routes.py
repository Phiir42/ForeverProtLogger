"""research/trinket_routes.py: what a route carries from fight to fight and how plans are compared."""
import contextlib
from dataclasses import replace
import io
import json
from pathlib import Path
from unittest import mock
import unittest

import checkout_paths  # noqa: F401
import test_duo_play
import test_solo_play
from pipeline import healer_observations
from research import solo_play as solo, trinket_kits as tk, trinket_routes as tr

BASE = test_solo_play.BASE
PLAN = solo.Plan(solo.Play(BASE, solo.RETRIBUTION), solo.Play(BASE, solo.RETRIBUTION))
M, J, E, B, S = tk.M, tk.J, tk.E, tk.BANANA, tk.SHARD


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Fixture(test_solo_play.Played):
            pass
        Fixture.setUpClass()
        cls.addClassCleanup(Fixture.doClassCleanups)
        cls.fixture = Fixture
        cls.kit = replace(Fixture.kit, uses=(), size=1)
        cls.one = tr.Scene("one", cls.kit, PLAN)
        cls.dress = tr.Dresser(cls.kit, tr._steps(Fixture.ch.model))

    def play(self, plan, seed=3, zone=tr.PLAIN, **kit):
        return tr.route(self.dress, replace(self.one, zone=zone, kit=replace(self.kit, **kit)), plan, seed)

    def test_every_plan_meets_the_same_enemies(self):
        met = []
        for plan in (tk.Plan((M, J)), tk.Plan((E, B, S), (E,), ((E, "ready"), (B, "ready")))):
            with mock.patch.object(tr, "fight", wraps=tr.fight) as fight:
                self.play(plan, size=0, counts=(1, 2, 3))
            met.append([call.args[4] for call in fight.call_args_list])
        self.assertEqual(*met)

    def test_a_use_waits_for_its_cooldown_across_fights(self):
        ready = ((E, "ready"), (B, "ready"))
        got = self.play(tk.Plan((E, B), use=ready))
        long = solo.FIGHTS * (got["each"] + self.kit.pause)
        self.assertEqual(got["uses"][E], 1 + int(long // 600))
        self.assertAlmostEqual(got["uses"][B], 1 + long // 300, delta=1)
        self.assertEqual(self.play(tk.Plan((E, B), use=((E, "never"), (B, "never"))))["uses"], {})
        self.assertEqual(self.play(tk.Plan((E, B), use=((E, "fight"), (B, "fight"))))["uses"], {})     # one enemy at a time

    def test_a_trinket_is_exchanged_while_it_cools(self):
        got = self.play(tk.Plan((E, S, J), (E,), ((E, "ready"),)), pause=60.)
        self.assertGreaterEqual(got["exchanges"], 2)
        self.assertEqual(self.play(tk.Plan((E, S), use=((E, "ready"),)))["exchanges"], 0)

    def test_the_shard_helps_more_against_demons_and_the_jewel_in_the_forest(self):
        demons = tuple(dict(e, type="Demon") for e in self.kit.enemies)

        def each(name, **kw):
            return sum(self.play(tk.Plan((name, tk.GUARDIAN)), c, **kw)["each"] for c in range(4))
        self.assertLess(each(S, enemies=demons), each(S))
        self.assertLess(each(J, zone=tr.FOREST), each(J))

    def test_a_priest_ends_fights_sooner_and_spends_mana(self):
        priest = solo.Partner(healer=healer_observations.GROUP_HEALER, mana=4000., dps=60., cleave=0., price=.5, wand=20., delay=1.,
                              regen=5., active=2., drink=80., sits=.3)
        helped, alone = self.play(tk.Plan((M, J)), partner=priest), self.play(tk.Plan((M, J)))
        self.assertLess(helped["each"], alone["each"])
        self.assertLess(min(state["priest"] for _, state in helped["starts"]), 4000.)

    def test_the_command_plays_every_activity(self):
        folder = Path(self.fixture.folder)
        setups, rotation, out = (folder / n for n in ("setups.json", "routes.lua", "routes.json"))
        setups.write_text(json.dumps(test_duo_play.SETUPS), encoding="utf-8")
        names = ", ".join(f'"{n}"' for n in BASE)
        rotation.write_text(test_solo_play.ROTATION % (names, names), encoding="utf-8")
        with mock.patch.object(solo, "FIGHTS", 2), contextlib.redirect_stdout(io.StringIO()) as told, \
                contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(tr.fpl_common, "load_constants", return_value=self.fixture.consts):
            tr.main(["--export", str(self.fixture.export), "--sv", str(self.fixture.save), "--setups", str(setups),
                     "--rotation", str(rotation), "--only", f"{B} + {S}", "--chains", "2", "--stress", "2", "--workers", "1",
                     "--fights", "3", "--mark", "0.5", "--resolve", "14", "22", "--pause", "0.5", "--keep", "0.2", "0.4",
                     "--out", str(out)])
        found = json.loads(out.read_text(encoding="utf-8"))["summary"]
        self.addCleanup(tk.scale_mark, 1.)
        self.assertEqual(len(found), 2 * 2 * (3 + 3 + 2 + 2))
        self.assertIn("## duo demons, forest, keeps 20%", told.getvalue())
        self.assertIn("## duo demons, forest: each plan with the share", told.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as again:
            tr.main(["--report", str(out), "--base", f"{B} + {S} [at once]"])
        self.assertIn(f'Changes against "{B} + {S} [at once]"', again.getvalue())
        self.assertIn(f"| {B} + {S} [at once] | +0.00 ± 0.00 |", again.getvalue())

    def test_an_elite_alone_is_enough_for_the_use(self):
        use = ((E, "fight"),)
        self.assertEqual(self.play(tk.Plan((E, J), use=use))["uses"], {})
        elites = tuple(dict(e, hp=2.5 * solo.usual_health(e["level"]), raw=1.) for e in self.kit.enemies)
        self.assertGreater(self.play(tk.Plan((E, J), use=use), enemies=elites)["uses"][E], 0)

    def test_a_fight_with_more_enemies_starts_as_one_of_the_route_did(self):
        plan = tk.Plan((E, S, J), (E,), ((E, "ready"),))
        starts = self.play(plan, pause=60.)["starts"]
        self.assertEqual({worn for worn, _ in starts}, {frozenset((E, S)), frozenset((S, J))})
        with mock.patch.object(tr, "fight", wraps=tr.fight) as fight:
            tr.stressed(self.dress, self.one, plan, starts, 12)
        self.assertEqual({call.args[3] for call in fight.call_args_list}, {frozenset((E, S)), frozenset((S, J))})

    def test_a_smaller_reserve_allows_more_consecrations(self):
        ground = solo.Play((*BASE, solo.ps.GROUND), solo.RETRIBUTION)
        scene = replace(self.one, plan=solo.Plan(ground, ground))
        none, most = (tr.route(self.dress, s, tk.Plan((M, J)), 3) for s in tr.keeping(scene, (0., .95)))
        self.assertGreater(none["grounds"], most["grounds"])
        self.assertEqual(none["short"], 0.)
        self.assertGreater(most["short"], 0.)

    def test_the_mark_starts_as_often_as_told(self):
        self.addCleanup(tk.scale_mark, 1.)
        tk.scale_mark(0.)
        self.assertNotIn(M, self.play(tk.Plan((M, J)))["uses"])
        tk.scale_mark(50.)
        self.assertGreater(self.play(tk.Plan((M, J)))["uses"][M], 1)

    def test_a_route_that_kills_you_goes_on(self):
        deadly = tuple(dict(e, raw=20_000.) for e in self.kit.enemies)
        got = self.play(tk.Plan((E, M, J), (E,), ((E, "ready"),)), enemies=deadly)
        self.assertEqual((got["died"], got["low"]), (solo.FIGHTS, 0.))

    def test_more_enemies_leave_less_health(self):
        top = self.kit.setup.char
        starts = [(frozenset((M, J)), dict(mana=top["MANA"], health=top["HP"], priest=0., ready={}, buffs={}, procs={}))]
        calm = [self.play(tk.Plan((M, J)), c)["low"] for c in range(3)]
        hard = tr.stressed(self.dress, self.one, tk.Plan((M, J)), starts, 6)
        self.assertLess(sum(hard) / 6, sum(calm) / 3)

    def test_a_route_without_trinkets_is_the_route_of_the_solo_study(self):
        # The same enemies and dice, and trinkets that do nothing.
        nothing = {n: tk.Trinket(n) for n in ("A", "B")}
        with mock.patch.dict(tk.TRINKETS, nothing), \
                mock.patch.object(tr, "drawn", side_effect=lambda scene, rng: (tr.meet(scene, rng, self.kit.enemies, 1), (
                    rng.random(), self.kit.pause)[1])):
            mine = self.play(tk.Plan(("A", "B")))
        theirs = solo.route(replace(self.kit, corpses=0.), PLAN, 3)
        self.assertAlmostEqual(mine["each"], theirs["each"])
        for (_, a), b in zip(mine["starts"], theirs["starts"], strict=True):
            self.assertAlmostEqual(a["mana"], b[0])
            self.assertAlmostEqual(a["health"], b[1])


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
        self.assertEqual([(q["name"], q.get("effects")) for q in data["items"]["equipped"]],
                         [("Ring", None), (J, []), ("Odd Trinket", [])])
        self.assertEqual(stats, {"Crit (1%)": .5, "Spell power": 24., "Stamina": 7.})
        self.assertEqual(names, [J, "Odd Trinket"])

    def test_each_plan_gets_the_reserve_that_suits_it(self):
        def rows(*hours):
            return [dict(hour=float(h)) for h in hours], []
        found = {f"one{tr.KEEP}20%": {"base": rows(9, 11), "regen": rows(12, 14)},
                 f"one{tr.KEEP}40%": {"base": rows(10, 12), "regen": rows(11, 13)}, "other": {"base": rows(1, 1)}}
        got = tr.suited(found, "base")
        self.assertEqual(list(got), ["one"])
        self.assertEqual((got["one"]["base"][0], got["one"]["regen"][0]), ("40%", "20%"))
        self.assertAlmostEqual(got["one"]["regen"][1], 100 * 2 / 11)

    def test_spell_power_that_the_sheet_leaves_out_is_not_taken_off_again(self):
        # fpl_items leaves a line with a bonus for some zones out of the record's stats, so the Jewel's 8 are unexplained
        # spell power, and the export then sums the sheet's spell power from the records.
        jewel = dict(name=J, slot=13, stats={"Crit (1%)": .5})
        for source, taken in (("items", {"Crit (1%)": .5}), ("snapshot", {"Crit (1%)": .5, "Spell power": 8.})):
            data = dict(items=dict(equipped=[jewel]), CHAR=dict(buff_independent=dict(SP=dict(value=81., source=source))))
            self.assertEqual(tr.bare(data, tr.PLAIN)[1], taken)

    def test_another_weapon_comes_from_the_bags(self):
        sword, fist = dict(name="Sword", slot=16), dict(name="Fist")
        data = dict(items=dict(equipped=[dict(name="Ring", slot=11), sword], bags=[fist]))
        with mock.patch.object(solo, "wear", return_value=("armed", ())) as wear:
            self.assertEqual(tr.armed("ch", "kit", data, "Fist"), "armed")
        wear.assert_called_once_with("ch", "kit", fist, sword)
        with mock.patch.object(solo, "wear", return_value=("armed", ("+1 Luck",))), self.assertRaises(tr.fpl_common.Stop):
            tr.armed("ch", "kit", data, "Fist")

    def test_the_report_compares_with_the_base(self):
        rest = dict.fromkeys(("hour", "short", "mana", "dps", "grounds"), 1.)
        rows = [dict(rest, each=20. + k, pause=0., sitting=0., died=0, low=.8, exchanges=1, uses={E: 1}) for k in range(3)]
        better = [dict(r, each=r["each"] - 1) for r in rows]
        found = tr.summary({"one": {"base": (rows, [.5, .5]), "new": (better, [.6, 0.])}}, "base")
        self.assertEqual(found["one"]["new"]["each"][1:], (-1., 0.))
        self.assertEqual(found["one"]["new"]["stress died"][0], .5)
        doc = dict(level=55, snapshot=1, chains=3, fights=12, stress=2, rolls=0, base="base", summary=found)
        self.assertIn("| new | -4.76 ± 0.00 |", "\n".join(tr.report(doc)))


if __name__ == "__main__":
    unittest.main()
