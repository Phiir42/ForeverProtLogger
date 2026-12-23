"""The inputs of research/flip_maps.py and the trials of one setting (research/flip_trials.py). With nothing changed they are
the build's own trials, and every option and setting plays the same pulls on the same random rolls."""
from dataclasses import replace
import itertools
import json
import os
from pathlib import Path
import pickle
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import aura_comparison as auras
from pipeline import carried_runs
from pipeline import live_encounters as le
from pipeline import sampling_errors
from research import flip_assumptions as fa
from research import flip_points as fp
from research import flip_trials as ft
from test_aura_comparison import KEY, cases

MANA_VALUE = .5
ALONE, PACK, MANY = "1 attacker", "2-4 attackers", "5+ attackers"
OTHER = (ps.JUDGE, ps.SHIELD, ps.GROUND, ps.FURY), True
STUN = ps.Spell(cost=50, cooldown=60., stun_seconds=5.)


def setUpModule():
    # These trials are too small to be worth sending to worker processes.
    unittest.enterModuleContext(mock.patch.dict(os.environ, FPL_SIM_WORKERS="1"))


def recorded(count=3, **mob):
    """Pulls with recorded swings, so that every assumption has something to change."""
    out = []
    for w, (sheet, enc, start) in cases(count, **mob):
        enemies = tuple(replace(m, swing_times=tuple(1. + j + .3 * i for j in range(8)), focus_at=0.)
                        for i, m in enumerate(enc.mobs))
        out.append((w, (sheet, replace(enc, mobs=enemies), start)))
    return out


def world(full=None, key=KEY, errors=None, names=(PACK,), **band):
    full = recorded() if full is None else full
    fields = dict(dict(stride=232, armor=500, worn=0, aura=le.DEVOTION), **band)
    return ft.World(bands={name: ft.Band(name, full, key, **fields) for name in names}, mana_value=MANA_VALUE,
                    assumptions=fa.assumptions(errors or {}), opening=ps.FURY)


def sized():
    """A world whose sizes of pulls each have an installed order of their own."""
    full = recorded(6)
    w = world(full, names=(ALONE, PACK, MANY, le.BOSS_BAND))
    stun = le.with_justice(KEY[0], "first"), KEY[1]
    pulls = {ALONE: (le.stunning_cases(full[:1], STUN), stun), PACK: (full[1:4], KEY), MANY: (full[4:], OTHER),
             le.BOSS_BAND: (full[:1], KEY)}
    return replace(w, bands={name: replace(w.bands[name], cases=cases, key=key)
                             for name, (cases, key) in pulls.items()})


class Woken(ps.Pull):
    """A pull with extra events that do nothing."""
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        for when in (.35, 2.21, 4.84, 7.77):
            self.schedule(when, ps.EV_WAKE, "invariant")


def without_costs(rows):
    return [{k: v for k, v in r.items() if k != "paired_costs"} for r in rows]


class Today(unittest.TestCase):
    """The unchanged assumption reproduces the choice of the installed code on the same cases."""

    def test_the_aura_check(self):
        w = world()
        found = ft.play(w, ft.Job("aura", PACK))
        built = le.aura_check(w.bands[PACK].cases, KEY, MANA_VALUE, 232 * 5000, 500, 0)
        self.assertEqual(ft.AURAS[found.pick()], built["pick"])
        self.assertEqual(found.runs, built["runs"])
        for ours, theirs in zip(found.rows, built["rows"], strict=True):
            for field, value in without_costs([theirs])[0].items():
                self.assertEqual(ours[field], value, field)
        lead = found.leads(1)[0]
        self.assertAlmostEqual(lead["survival"], built["lead"])
        self.assertAlmostEqual(lead["survival_se"], built["lead_se"])
        self.assertAlmostEqual(lead["effect_se"], built["lead_effect_se"])
        self.assertAlmostEqual(found.rows[1]["saved"], built["saved"])
        self.assertEqual(found.rows[0]["saved"], 0.)

    def test_the_seal_check(self):
        w = world(names=("1 attacker", PACK))
        parts = [ft.play(w, ft.Job("seal", name)) for name in w.bands]
        built = [le.prepull_check(b.cases, KEY, MANA_VALUE, 232 * 7000) for b in w.bands.values()]
        for ours, theirs in zip(parts, built, strict=True):
            self.assertEqual({k: ours[k] for k in ("gains", "costs", "weight", "pulls", "runs")},
                             {k: theirs[k] for k in ("gains", "costs", "weight", "pulls", "runs")})
        choice = next(c for c in ft.choices(w) if c.kind == "seal")
        self.assertEqual(choice.bands, ("1 attacker", PACK))
        found = ft.joined(choice, parts, parts)
        self.assertEqual(fp.Checks.options[found.pick()], le.prepull_pick(built)["pick"])

    def test_the_rule_on_the_ability_orders(self):
        w = world()
        band = w.bands[PACK]
        found = ft.play(w, ft.Job("order", PACK))
        keys = ft.order_keys(band)
        self.assertEqual(keys[0], KEY)
        self.assertEqual(set(keys), {KEY, *le.variants(*KEY, band.cases[0][1][0].spells)})
        seed = 232 - le.CONFIRM_RUNS + le.CONFIRM_RUNS * 7000        # live_encounters.compare's tie-break
        blocks = found.runs // auras.BLOCK_RUNS
        rows = [le.pooled([le.measure(band.cases, key, MANA_VALUE, auras.BLOCK_RUNS,
                                      seed + k * len(band.cases) * auras.BLOCK_RUNS, paired=True)
                           for k in range(blocks)]) for key in keys]
        self.assertIs(le.select(rows), rows[found.pick()])
        for ours, theirs in zip(found.rows, rows, strict=True):
            self.assertEqual((ours["survival"], ours["value"], ours["dps"]),
                             (theirs["survival"], theirs["value"], theirs["dps"]))

    def test_a_stun_in_the_installed_order_keeps_its_place_in_every_rival(self):
        order = (ps.JUSTICE, *KEY[0])
        full = recorded()
        spells = dict(full[0][1][0].spells)
        spells[ps.JUSTICE] = spells[ps.JUDGE]
        full = [(w, (replace(sheet, spells=spells), enc, start)) for w, (sheet, enc, start) in full]
        for key, _ in ft.order_keys(ft.Band(PACK, full, (order, False), 232)):
            self.assertEqual(key[0], ps.JUSTICE)
            self.assertEqual(key.count(ps.JUSTICE), 1)


class Pairing(unittest.TestCase):
    def seeds(self, w, job):
        """The seeds of every pull in the order they were played, one list per measured arm."""
        real, seen = le.sim_pool.simulate_many, []

        def record(calls):
            calls = list(calls)
            seen.append([seed for *_, seed in calls])
            return real(calls)
        with mock.patch.object(le.sim_pool, "simulate_many", record):
            ft.play(w, job)
        return seen

    def test_options_and_settings_play_the_same_rolls(self):
        w = world()
        for kind, options in (("aura", 2), ("order", len(ft.order_keys(w.bands[PACK]))), ("seal", 2)):
            today = self.seeds(w, ft.Job(kind, PACK))
            for arms in (today[i:i + options] for i in range(0, len(today), options)):
                self.assertEqual(len({tuple(seeds) for seeds in arms}), 1)
            changed = self.seeds(w, ft.Job(kind, PACK, "damage", 1.5))
            shorter = min(len(today), len(changed))
            self.assertEqual(changed[:shorter], today[:shorter])

    def test_shared_rolls_cancel_in_the_differences(self):
        """The errors of the two auras added up would be far larger than the error of their paired difference."""
        found = ft.play(world(), ft.Job("aura", PACK))
        apart = (found.rows[0]["survival_se"] ** 2 + found.rows[1]["survival_se"] ** 2) ** .5
        self.assertLess(found.cost_se[0][1], .5 * apart)
        spread = [a - b for a, b in zip(*found.cost_draws)]
        self.assertAlmostEqual((sum(x * x for x in spread) / len(spread)) ** .5 / found.cost_se[0][1], 1, delta=.2)

    def test_the_draws_move_the_damage_as_they_move_the_threat(self):
        """With the damage in the place of the threat and mana worth nothing, both have the same errors."""
        with sampling_errors.recording() as recorder:
            sampling_errors.start_band(PACK)
            le.measure(world().bands[PACK].cases, KEY, MANA_VALUE, 8, 0, paired=True)
        sample = recorder.samples[0][1]
        other = sampling_errors.Sample(0.)
        for w, runs in sample.cases:
            other.add(w, [(*r[:2], r[4], 0., *r[4:]) for r in runs])
        for ours, theirs in zip(ft._dealt(sample), other.influence("value"), strict=True):
            for a, b in zip(ours, theirs, strict=True):
                self.assertAlmostEqual(a, b)
        found = ft.play(world(), ft.Job("aura", PACK))
        self.assertGreater(max(map(abs, found.dps_draws[0])), 0.)

    def test_a_change_that_changes_nothing_gives_the_same_trials(self):
        w = world()
        for kind in ("aura", "order"):
            today = ft.play(w, ft.Job(kind, PACK))
            for key in ("swings", "damage", "seconds", "heal start", "heal size"):
                a = w.assumption(key)
                same = replace(a, today=None)       # so that the factor 1 goes through the change itself
                with mock.patch.dict(w.by_key, {key: same}):
                    again = ft.play(w, ft.Job(kind, PACK, key, 1.))
                for ours, theirs in zip(again.rows, today.rows, strict=True):
                    self.assertAlmostEqual(ours["survival"], theirs["survival"], places=9, msg=key)
                    self.assertAlmostEqual(ours["value"], theirs["value"], places=6, msg=key)

    def test_an_unrelated_wake_changes_no_result(self):
        """At every setting of every assumption, pulls with extra events that do nothing give the same rows."""
        w = world(recorded(3))
        for a in w.assumptions:
            for x in a.steps:
                job = ft.Job("aura", PACK, a.key, x)
                with mock.patch.object(auras, "MAX_RUNS", auras.BLOCK_RUNS):
                    plain = ft.play(w, job)
                    with mock.patch.object(ps, "Pull", Woken):
                        woken = ft.play(w, job)
                for ours, theirs in zip(woken.rows, plain.rows, strict=True):
                    for field, value in theirs.items():
                        if isinstance(value, float):
                            self.assertAlmostEqual(ours[field], value, places=6, msg=(a.key, x, field))


class Sizes(unittest.TestCase):
    """More or fewer enemies than recorded: each pull plays the installed order for its new number of them."""

    def setUp(self):
        self.w = sized()

    def expected(self, x, sealed=None):
        """[(weight, the changed pull, its order)] of the pulls recorded with 2 to 4 enemies."""
        out = []
        for weight, (sheet, enc, start) in self.w.assumption("enemies").apply(self.w.bands[PACK].cases, x):
            band = self.w.bands[ALONE if len(enc.mobs) == 1 else PACK if len(enc.mobs) < 5 else MANY]
            out.append((weight, (replace(sheet, spells={**sheet.spells, ps.JUSTICE: STUN}), enc, start), band.key))
        return out

    def test_each_pull_plays_the_order_of_its_new_size_with_each_aura(self):
        """Two more enemies make 4, 5 and 6 of 2, 3 and 4, and four fewer leave one, which the order for one attacker
        stuns. Every pull keeps its random rolls."""
        runs = auras.BLOCK_RUNS
        for x, orders in ((2., {KEY, OTHER}), (-4., {self.w.bands[ALONE].key})):
            pulls = self.expected(x)
            self.assertEqual({key for *_, key in pulls}, orders)
            with mock.patch.object(auras, "MAX_RUNS", runs):
                found = ft.play(self.w, ft.Job("aura", PACK, "enemies", x))
            for row, effect in zip(found.rows, ((0, True), (500, False)), strict=True):
                arm = auras.arm([(weight, case) for weight, case, _ in pulls], 0, *effect)
                alone = [le.measure([pull], key, MANA_VALUE, runs, 232 * 5000 + i * runs)
                         for i, (pull, (*_, key)) in enumerate(zip(arm, pulls, strict=True))]
                total = sum(weight for weight, _ in arm)
                seconds = sum(weight * r["seconds"] for (weight, _), r in zip(arm, alone, strict=True))
                for field, over in (("survival", lambda r: 1.), ("taken", lambda r: 1.)):
                    self.assertAlmostEqual(row[field], sum(
                        weight * r[field] for (weight, _), r in zip(arm, alone, strict=True)) / total, msg=field)
                for field in ("value", "dps"):
                    self.assertAlmostEqual(row[field], sum(weight * r["seconds"] * r[field] for (weight, _), r in
                                                           zip(arm, alone, strict=True)) / seconds, msg=field)

    def test_each_pull_plays_the_order_of_its_new_size_with_each_seal(self):
        for x in (2., -4., -1.):
            pulls = self.expected(x)
            found = ft.play(self.w, ft.Job("seal", PACK, "enemies", x))
            total = sum(weight for weight, *_ in pulls)
            self.assertAlmostEqual(found["weight"], total)
            for k in range(le.HAMMER_BLOCKS):
                gain = cost = 0.
                for i, (weight, (sheet, enc, start), key) in enumerate(pulls):
                    seed = 232 * 7000 + (k * len(pulls) + i) * le.HAMMER_RUNS
                    fury, crusader = (le.measure([(1., (sheet, enc, replace(start, seal=seal)))], key, MANA_VALUE,
                                                 le.HAMMER_RUNS, seed) for seal in (ps.FURY, ps.CRUSADER))
                    net = [r["value"] * r["seconds"] for r in (fury, crusader)]
                    gain += weight * (net[1] - net[0]) / total
                    cost += weight * (crusader["survival"] - fury["survival"]) / total
                self.assertAlmostEqual(found["gains"][k], gain, places=6)
                self.assertAlmostEqual(found["costs"][k], cost)

    def test_any_two_settings_have_results_between_them(self):
        """All pulls of a size can move to another one, whose order has more spells or fewer."""
        with mock.patch.object(auras, "MAX_RUNS", auras.BLOCK_RUNS):
            for choice in (c for c in ft.choices(self.w) if c.kind in ("aura", "seal")):
                made = []
                for setting in ((), ("enemies", 1.), ("enemies", 4.), ("enemies", -4.)):
                    parts = [ft.play(self.w, ft.Job(choice.kind, name, *setting)) for name in choice.bands]
                    made.append(ft.joined(choice, parts, parts))
                for a, b in itertools.permutations(made, 2):
                    for t, end in ((1e-9, a), (1 - 1e-9, b)):
                        for ours, theirs in zip(a.between(b, t).rows, end.rows, strict=True):
                            self.assertAlmostEqual(ours["survival"], theirs["survival"], places=5)
                            self.assertAlmostEqual(ours["value"], theirs["value"], places=2)

    def test_a_pull_that_a_setting_leaves_alone_keeps_its_order(self):
        """The log holds pulls of the 2-4 band with a fifth enemy, and the build plays that band's order there."""
        bands, pack = self.w.bands, self.w.bands[PACK].cases
        five = [pack[0], self.w.bands[MANY].cases[0]]
        self.assertEqual(ft.sizes(bands, PACK, five, five), [PACK, PACK])
        more = self.w.assumption("enemies").apply(five, 1.)
        self.assertEqual(ft.sizes(bands, PACK, more, five), [PACK, MANY])
        self.assertEqual(ft.sizes({PACK: bands[PACK]}, PACK, more, five), [PACK, PACK])     # no order for five or more
        self.assertEqual(ft.sizes(bands, le.BOSS_BAND, more, five), [le.BOSS_BAND] * 2)

    def test_the_pulls_of_an_ability_order_keep_the_size_it_is_for(self):
        """With five enemies the addon shows another order, so a flip there would say nothing about this one."""
        def sizes(name, x, w=self.w):
            return [len(enc.mobs) for _, (_, enc, _) in ft.applied(w, "order", name, "enemies", x)]
        self.assertEqual([sizes(PACK, x) for x in (-4., -1., 0., 1., 4.)],
                         [[2, 2, 2], [2, 2, 3], [2, 3, 4], [3, 4, 4], [4, 4, 4]])
        self.assertEqual([sizes(MANY, x) for x in (-4., 2.)], [[5, 5], [7, 8]])
        self.assertIsNone(ft.changed(self.w, "order", ALONE, "enemies", 2.))
        self.assertIsNotNone(ft.changed(self.w, "aura", ALONE, "enemies", 2.))
        self.assertEqual(sizes(le.BOSS_BAND, 2.), [3])
        five = replace(self.w, bands={PACK: replace(self.w.bands[PACK], cases=self.w.bands[MANY].cases[:1])})
        self.assertEqual([sizes(PACK, x, five) for x in (-2., 2.)], [[3], [5]])


class Settings(unittest.TestCase):
    def test_the_recorder_leaves_nothing_behind(self):
        ft.play(world(), ft.Job("aura", PACK))
        self.assertIsNone(sampling_errors.active())

    def test_a_result_travels_between_processes(self):
        found = ft.play(world(), ft.Job("aura", PACK))
        again = pickle.loads(pickle.dumps(found))
        self.assertEqual((again.rows, again.pick()), (found.rows, found.pick()))
        self.assertNotIn("paired_costs", found.rows[0])

    def test_without_a_healer_the_choice_falls_to_lowest_health(self):
        found = ft.play(world(), ft.Job("aura", PACK, "healer", "none"))
        self.assertEqual(found.runs, ft.BARE_RUNS)
        self.assertIsNone(found.rows[0]["survival"])
        self.assertIsNone(found.sure())
        self.assertIn("lowest", found.leads(found.pick())[1 - found.pick()])

    def test_the_effects_on_the_group_follow_the_assumption(self):
        """Devotion keeps as much more off the others as the enemies hit harder or the pull lasts longer, and as much
        as before when only the swing timing changes."""
        w = world()
        with mock.patch.object(auras, "MAX_RUNS", auras.BLOCK_RUNS):
            saved = {key: ft.play(w, ft.Job("aura", PACK, key, 1.5)).rows[1]["saved"]
                     for key in ("damage", "seconds", "swings")}
            today = ft.play(w, ft.Job("aura", PACK)).rows[1]["saved"]
        self.assertAlmostEqual(saved["damage"], 1.5 * today)
        self.assertAlmostEqual(saved["seconds"], 1.5 * today)
        self.assertAlmostEqual(saved["swings"], today)

    def test_options_are_named_by_what_they_change(self):
        order = (ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND)
        names = {
            (order, True): "installed order",
            (order, False): "no mana kept for Holy Shield",
            (order[:-1], False): "without Consecration",
            ((ps.JUDGE, ps.SHIELD, ps.FURY, ps.GROUND), True): "without Holy Strike",
            ((ps.JUDGE, ps.STRIKE, ps.SHIELD, ps.FURY, ps.GROUND), True): "Holy Strike before Holy Shield",
        }
        for key, name in names.items():
            self.assertEqual(ft.order_name(key, (order, True)), name)
        short = (ps.JUDGE, ps.SHIELD, ps.FURY)
        self.assertEqual(ft.order_name(((*short, ps.GROUND), False), (short, False)), "with Consecration last")
        self.assertEqual(ft.order_name(((ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY), False), (short, False)),
                         "with Holy Strike before Seal of Fury")


class Inputs(unittest.TestCase):
    def test_each_missing_file_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(ft.InputError, "No character export"):
                ft.find(root)
            (root / "Zone_20261219_0045_snap3.json").write_text("{}")
            files = ft.find(root)
            self.assertEqual(files.export.name, "Zone_20261219_0045_snap3.json")
            with self.assertRaisesRegex(ft.InputError, "saved variables"):
                ft.load(files)
            files.saved.parent.mkdir()
            files.saved.write_text("ForeverProtLoggerDB = {}")
            with self.assertRaisesRegex(ft.InputError, "dungeon history"):
                ft.load(files)
            files.history.write_text("{}")
            with self.assertRaisesRegex(ft.InputError, "rotation table"):
                ft.load(files)
            files.rotation.write_text("FPLRotationData = {}")
            with self.assertRaisesRegex(ft.InputError, "installed order"):
                ft.load(files)

    def test_the_newest_whole_export_is_used(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("A_20261218_2300_snap9.json", "B_20261219_0045_snap10.json", "B_20261219_0045_snap10_x.json"):
                (root / name).write_text("{}")
            self.assertEqual(ft.find(root).export.name, "B_20261219_0045_snap10.json")

    def test_a_band_without_pulls_or_an_order_is_left_out_with_the_reason(self):
        full = recorded(2)
        installed = {PACK: KEY, "5+ attackers": KEY}
        setups = {PACK: ("summary", "fight", "base"), "5+ attackers": None, "1 attacker": ("summary", "fight", "base")}
        character = mock.Mock(char=dict(LEVEL=54), spells={})
        with mock.patch.object(le, "finite_setup", lambda ch, weighted, band: setups.get(band)), \
                mock.patch.object(le, "qualifying_cases", lambda *a: full), \
                mock.patch.object(ft, "_stride", lambda summary: 232), \
                mock.patch.object(le, "devotion_armor", lambda ch: 500), \
                mock.patch.object(le, "worn_devotion", lambda ch, base: 0):
            bands, gaps = ft.bands(character, [], installed, {}, None)
        self.assertEqual(list(bands), [PACK])
        self.assertIn("no installed order", gaps["1 attacker"])
        self.assertIn("no complete recorded pull", gaps["5+ attackers"])
        self.assertIn("Single boss", gaps)

    def test_the_whole_runs_pick_is_read_beside_the_rotation_table(self):
        """The file can name another order than the installed one, which the next build then installs."""
        order, reserve = KEY
        with tempfile.TemporaryDirectory() as folder:
            table = Path(folder) / "RotationData.lua"
            self.assertEqual(ft.whole_runs(table, {PACK: KEY}), {})
            for pick, name in ((KEY, "installed order"), ((order[:-1], reserve), f"without {order[-1]}")):
                table.with_name(carried_runs.RUN_ORDERS).write_text(json.dumps(
                    dict(bands={PACK: dict(base=KEY, pick=pick, runs=8, pulls=104)})))
                self.assertEqual(ft.whole_runs(table, {PACK: KEY}), {PACK: dict(pick=name, runs=8, pulls=104)})
            self.assertEqual(ft.whole_runs(table, {PACK: (order[::-1], reserve)}), {}, "another order is installed")

    def test_a_spell_the_build_adds_later_is_left_out_by_name(self):
        order, reserve = KEY
        weighted = [(w, dict(case=case, session="log")) for w, case in recorded(1)]
        band = self.bands(weighted, installed=((*order, ps.HAMMER), reserve))[0][PACK]
        self.assertEqual((band.key, band.left_out), (KEY, (ps.HAMMER,)))
        self.assertEqual(self.bands(weighted)[0][PACK].left_out, ())

    def test_the_trials_wear_the_aura_of_the_export(self):
        def worn(ret, armor):
            full = [(w, (replace(sheet, values=dict(sheet.values, RET=ret)), enc, start))
                    for w, (sheet, enc, start) in recorded(1)]
            return world(full, worn=armor).aura
        self.assertEqual([worn(True, 0), worn(False, 500), worn(False, None)], [le.RETRIBUTION, le.DEVOTION, None])

    def bands(self, weighted, projected=(), sample=None, installed=KEY):
        """ft.bands on pulls that are cases already."""
        character = mock.Mock(char=dict(LEVEL=54), spells={})
        with mock.patch.object(le, "finite_setup", lambda ch, weighted, band: ("summary", "fight", "base")), \
                mock.patch.object(le, "qualifying_cases", lambda weighted, *a: [(w, p["case"]) for w, p in weighted]), \
                mock.patch.object(ft, "_stride", lambda summary: 232), \
                mock.patch.object(le, "devotion_armor", lambda ch: 500), \
                mock.patch.object(le, "worn_devotion", lambda ch, base: 0):
            return ft.bands(character, weighted, {PACK: installed}, {}, None, projected, sample)

    def test_projected_pulls_are_told_from_recorded_ones(self):
        """Both are played, as the build plays them, but only the recorded ones show what happens in your dungeons."""
        full = recorded(3)
        weighted = [(w, dict(case=case, session="next" if i == 1 else "log")) for i, (w, case) in enumerate(full)]
        found, gaps = self.bands(weighted, {"next"})
        self.assertEqual(found[PACK].cases, full)
        self.assertEqual(found[PACK].recorded, [full[0], full[2]])
        self.assertNotIn(PACK, gaps)
        self.assertEqual(self.bands(weighted, {"next"}, sample=1)[0][PACK].recorded, [full[0], full[2]])
        found, gaps = self.bands(weighted, {"next", "log"})
        self.assertEqual(found[PACK].cases, full)
        self.assertIn("only projected pulls", gaps[PACK])

    def test_a_sample_takes_pulls_from_the_whole_history(self):
        self.assertEqual(ft.sampled(list(range(10)), 5), [0, 2, 4, 6, 8])
        self.assertEqual(ft.sampled([1, 2], 5), [1, 2])
        self.assertEqual(ft.sampled([1, 2, 3], None), [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
