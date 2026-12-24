"""research/solo_play.py: which outdoor enemies count, how a route carries your state, and when a change is advised."""
import contextlib
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import random
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model import model_modes
from model import pull_sim as ps
from pipeline import fpl_build, fpl_common, fpl_sv
from research import solo_play as solo
import replay_fixture

ENEMY = dict(name="Boar", level=50, hp=3800., raw=110., armor=2300., speed=2., uptime=.8, other=0.)
BASE = ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.STRIKE, ps.FURY
RING = dict(name="Plain Ring", slot=11, item_id=1, equip_loc="INVTYPE_FINGER", stats={"Stamina": 5.}, unscored=[])
ROTATION = """FPLRotationData = {
  profiles = {{label="1 attacker", priority={%s}}, {label="2-4 attackers", priority={%s}}},
  plans = {["1 attacker"]={}, ["2-4 attackers"]={}},
}
"""


def row(**enemy):
    fields = dict(name="Boar", level=50, hp=3800, raw=110., armor=None, swing_times=[1., 3., 5., 9.], first=0.,
                  health_events=[(20., 3800)], other=[(4., 30.)], magic=[(6., 10.)])
    return dict(seconds=20., zone="Azshara", enemies=[dict(fields, **enemy)])


class Enemies(unittest.TestCase):
    def test_an_ordinary_enemy_is_measured(self):
        found, = solo.measured([row()])
        self.assertEqual((found["speed"], found["uptime"], found["other"]), (2., .75, 2.))

    def test_elites_low_levels_and_short_contacts_are_left_out(self):
        rows = [row(hp=9000), row(level=30, hp=1500), row(swing_times=[1., 3.]), row(raw=None), row(hp=None)]
        self.assertEqual(solo.measured(rows), [])

    def test_only_zones_on_the_continents_are_outdoors(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "log.txt")
            log.write_text('12/20 10:00:00.000  ZONE_CHANGE,1,"Azshara",0\n'
                           '12/20 10:10:00.000  ZONE_CHANGE,349,"Maraudon",1\n', encoding="utf-8")
            self.assertEqual(solo.outdoor_zones(log), {"Azshara"})

    def test_an_enemy_grows_with_its_level(self):
        self.assertEqual(solo.at_level(ENEMY, 50), ENEMY)
        older = solo.at_level(ENEMY, 60)
        self.assertAlmostEqual(older["hp"] / ENEMY["hp"], solo.usual_health(60) / solo.usual_health(50))
        self.assertGreater(older["raw"], ENEMY["raw"])


def played(each, died=0.):
    """A Trials that gives each option's routes and reserve from its name."""
    def play(jobs):
        out = []
        for name, what, _, _, rolls in jobs:
            value = each[name] if not isinstance(each[name], tuple) else each[name][min(rolls, 1)]
            noise = [0., .1, -.1, 0.]
            out.append([dict(each=value + x) for x in noise] if what == "routes"
                       else died.get(name, (.5, 0.)) if died else (.5, 0.))
        return out
    return SimpleNamespace(play=play)


class Search(unittest.TestCase):
    def improve(self, each, died=None):
        def options(now):
            return [solo.Option(n, n, None, None) for n in each if n not in ("now", now.name)]
        best, made, _ = solo.improve(played(each, died), solo.Option("now", "now", None, None), options)
        return best.name, made

    def test_the_largest_confirmed_gain_is_taken(self):
        self.assertEqual(self.improve(dict(now=40., a=38., b=36.)), ("b", ["b"]))

    def test_a_gain_that_the_second_rolls_do_not_show_is_no_gain(self):
        self.assertEqual(self.improve(dict(now=40., a=(38., 40.))), ("now", []))

    def test_a_gain_below_one_percent_changes_nothing(self):
        self.assertEqual(self.improve(dict(now=40., a=39.8)), ("now", []))

    def test_a_faster_plan_that_breaks_the_reserve_is_refused(self):
        self.assertEqual(self.improve(dict(now=40., a=30., b=38.), dict(a=(.1, 0.))), ("b", ["b"]))

    def test_a_short_reserve_is_restored_before_time_counts(self):
        short = dict(now=(0., .2), a=(0., .2), b=(.4, 0.), c=(.3, 0.))
        self.assertEqual(self.improve(dict(now=40., a=30., b=45., c=42.), short), ("c", ["c"]))

    def test_a_costly_spell_is_also_tried_with_a_mana_floor(self):
        found = solo.plays(solo.Play(BASE, solo.RETRIBUTION), dict.fromkeys((*BASE, ps.HAMMER)))
        self.assertEqual(found[f"{ps.HAMMER} last"].spare, 0)
        floored = found[f"{ps.HAMMER} last, leaving 40% mana"]
        self.assertEqual((floored.order, floored.spare), ((*BASE, ps.HAMMER), .4))
        self.assertFalse([k for k in found if "without" in k and "leaving" in k])

    def test_the_changes_to_an_order(self):
        spells = dict.fromkeys((*BASE, ps.JUSTICE, ps.HAMMER, ps.GROUND, ps.WISDOM))
        found = solo._orders((ps.JUSTICE, *BASE), spells)
        self.assertEqual(found[f"without {ps.JUSTICE}"], BASE)
        self.assertEqual(found[f"{ps.HAMMER} last"], (ps.JUSTICE, *BASE, ps.HAMMER))
        self.assertEqual(found[f"{ps.GROUND} after {ps.SHIELD}"][4], ps.GROUND)
        self.assertIn(ps.WISDOM, found[f"{ps.WISDOM} instead of {ps.FURY}"])
        self.assertNotIn(f"without {ps.JUDGE}", found)


class Refusals(unittest.TestCase):
    def reason(self, new, worn=RING, **others):
        equipped = {worn["slot"]: worn, **{r["slot"]: r for r in others.values()}}
        return solo.refusal(dict(RING, name="Other", item_id=2, **new), worn, equipped)

    def test_a_plain_swap_is_played(self):
        self.assertIsNone(self.reason({}))

    def test_what_the_trials_cannot_play_is_refused(self):
        shield = dict(RING, slot=17, equip_loc="INVTYPE_SHIELD")
        piece = dict(RING, set_id=7)
        self.assertIn("two-hander", self.reason(dict(equip_loc="INVTYPE_2HWEAPON")))
        self.assertIn("shield", self.reason(dict(equip_loc="INVTYPE_HOLDABLE"), shield))
        self.assertIn("set", self.reason({}, piece, other=dict(piece, slot=1)))
        self.assertIsNone(self.reason({}, piece))
        self.assertEqual(self.reason(dict(usable=False, why_not="requires level 60")), "requires level 60")


@unittest.skipUnless(hasattr(time, "tzset"), "the fixture's clock times need the recording's time zone")
class Played(unittest.TestCase):
    """The tool on the character of the replay fixture."""

    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(time.tzset)     # cleanups run last first, so this one sees the restored TZ
        cls.enterClassContext(mock.patch.dict(os.environ, TZ="EST5EDT", FPL_SIM_WORKERS="1"))
        time.tzset()
        cls.folder = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.consts = fpl_common.load_constants()
        cls.consts["character"] = {**cls.consts["character"], **replay_fixture.CHARACTER}
        log, cls.save = replay_fixture.unpack(cls.folder)
        args = fpl_build.options(sv=cls.save, logs=[log], no_write=True, no_diff=True, **replay_fixture.SELECTION)
        with contextlib.redirect_stdout(io.StringIO()):
            export, _ = fpl_build.build(args, cls.consts)
        cls.export = Path(cls.folder, "export.json")
        cls.export.write_text(json.dumps(fpl_build.json_safe(export), default=str), encoding="utf-8")
        cls.data = model_modes.load_inputs(cls.export)
        cls.kit, cls.ch = solo.solo_kit(cls.data, fpl_sv.load_sv(cls.save), cls.consts, [ENEMY])
        cls.plan = solo.Plan(solo.Play(BASE, solo.RETRIBUTION), solo.Play(BASE, solo.DEVOTION))

    def test_no_other_player_buffs_you(self):
        planned = self.data["CHAR"]["planned"]["HP"]["value"]
        self.assertLessEqual(self.kit.setup.char["HP"], planned)
        self.assertEqual(self.ch.char["HP"], self.data["CHAR"]["buff_independent"]["HP"]["value"])

    def test_every_plan_meets_the_same_enemies(self):
        met = {}
        for name, plan in dict(a=self.plan, b=replace(self.plan, one=replace(self.plan.one, order=BASE[:1]))).items():
            with mock.patch.object(solo, "fight", wraps=solo.fight) as fight:
                solo.route(self.kit, plan, 3)
            met[name] = [call.args[2] for call in fight.call_args_list]
        self.assertEqual(met["a"], met["b"])

    def test_you_sit_when_mana_is_low_and_the_time_counts(self):
        kit = replace(self.kit, pause=0.)
        never, often = (solo.route(kit, replace(self.plan, drink=x, eat=0.), 3) for x in (0., .9))
        self.assertEqual(never["sitting"], 0)
        self.assertGreater(often["sitting"], 0)
        self.assertGreater(min(m for m, _ in often["starts"]), min(m for m, _ in never["starts"]))

    def test_a_pause_is_no_part_of_the_time_and_restores_you(self):
        rested = solo.route(replace(self.kit, pause=600.), self.plan, 3)
        lengths = rested["one"] + rested["pack"]
        self.assertAlmostEqual(rested["each"], sum(lengths) / len(lengths))
        self.assertEqual(set(rested["starts"]), {(self.kit.setup.char["MANA"], self.kit.setup.char["HP"])})

    def test_a_death_costs_time_and_wins_nothing(self):
        deadly = replace(self.kit, enemies=(dict(ENEMY, raw=20_000.),))
        found = solo.route(deadly, self.plan, 3)
        self.assertEqual(found["died"], solo.FIGHTS)
        self.assertGreater(found["each"], solo.FIGHTS * solo.DEATH_SECONDS)
        self.assertEqual(solo.stressed(deadly, self.plan), (0., 1.))

    def righteous(self, order=BASE):
        return tuple(solo.RIGHTEOUS if n == ps.FURY else n for n in order)

    def test_righteousness_takes_its_damage_from_the_tooltip_and_absorbs_nothing(self):
        # Snapshot 216, rank 6 with 76 spell power: "an additional 21 to 62 Holy damage", judged 157 to 168.
        seal, power = self.kit.righteous, 76
        for speed, tooltip in ((solo.FASTEST, 21), (4., 62)):
            values = seal.values(speed)
            self.assertAlmostEqual(values["SOF_BASE"] + values["C_SOF"] * power, tooltip, delta=.6)
        self.assertAlmostEqual(seal.judged + solo.JUDGED_POWER * power, 162.5)
        mobs = solo.meet(random.Random(1), [ENEMY], 51, 1)
        plays = [solo.Play(order, solo.RETRIBUTION) for order in (BASE, self.righteous())]
        fury, righteous = (solo.fight(self.kit, p, mobs, 2000., 4000., {}, 1)[0] for p in plays)
        self.assertGreater(fury.lf_pool, 0)
        self.assertEqual(righteous.lf_pool, 0)
        self.assertGreater(righteous.dmg["seal"] / righteous.counts["seal_hits"],
                           fury.dmg["seal"] / fury.counts["seal_hits"])

    def test_a_blessing_replaces_kings(self):
        self.assertEqual(self.kit.setup.values["KINGS"], 1)      # this snapshot has no blessing
        might, wisdom = (self.kit.blessed(b).setup.char for b in (solo.MIGHT, solo.WISDOM))
        bare = self.kit.setup.char
        self.assertAlmostEqual(might["AP"] - bare["AP"], 83)
        self.assertAlmostEqual(wisdom["MP5"] - bare["MP5"], 30)
        kings = replace(self.kit.setup, values=dict(self.kit.setup.values, KINGS=1.1))
        found = solo.blessings(self.ch, kings)
        strength, stamina = (self.ch.snap["stats"]["UnitStat"][i][1] for i in (0, 2))
        per = kings.values["HP_PER_STA"]
        self.assertAlmostEqual(found[solo.WISDOM]["HP"], -per * stamina / 11)
        self.assertAlmostEqual(found[solo.WISDOM]["AP"], -kings.values["AP_PER_STR"] * strength / 11)
        self.assertEqual(found[solo.KINGS], {})

    def test_cannibalize_needs_a_corpse_and_its_cooldown(self):
        kit, plan = replace(self.kit, pause=0., corpses=1.), replace(self.plan, drink=0., eat=0.)
        never, always, none = (solo.route(k, replace(plan, feed=x), 3) for k, x in
                               ((kit, 0.), (kit, 1.01), (replace(kit, corpses=0.), 1.01)))
        self.assertEqual(never["starts"], none["starts"])
        uses = always["sitting"] * solo.FIGHTS / solo.FEED_SECONDS
        self.assertGreaterEqual(uses, 1)
        self.assertLessEqual(uses, 1 + sum(always["one"] + always["pack"]) // solo.FEED_COOLDOWN)
        gained = always["starts"][1][0] - never["starts"][1][0]
        self.assertGreaterEqual(gained, solo.FED * self.kit.setup.char["MANA"] - 1e-6)

    def test_a_pull_size_fills_every_fight_and_counts_the_walk(self):
        kit = replace(self.kit, size=2)
        near, far = (solo.route(replace(kit, gather=g), self.plan, 3) for g in (0., 5.))
        self.assertEqual(near["one"], [])
        self.assertAlmostEqual(far["each"] - near["each"], 5.)
        labels = [o.label for o in solo.changes(solo.Option("", "", kit, self.plan))]
        self.assertFalse([x for x in labels if x.startswith("One enemy")])

    def test_a_group_fought_one_by_one_pauses_after_its_last_enemy(self):
        kit = replace(self.kit, size=1, apart=3, gather=0., pause=600.)
        full = self.kit.setup.char["MANA"]
        starts = [mana for mana, _ in solo.route(kit, replace(self.plan, drink=0., eat=0.), 3)["starts"]]
        self.assertEqual([m for n, m in enumerate(starts) if n % 3 == 0], [full] * 4)
        self.assertLess(max(m for n, m in enumerate(starts) if n % 3), full)

    def test_enemies_an_hour_count_the_walks_and_the_pause(self):
        row = dict(size=2, pause=30., rows=[dict(each=60.)], alone=[dict(each=20.)])
        once, apart = solo.enemies_an_hour(row)
        self.assertAlmostEqual(once, 7200 / 90)
        self.assertAlmostEqual(apart, 7200 / (40 + solo.GATHER + 30))

    def test_costly_spells_leave_the_mana_to_spare(self):
        order = (*BASE, ps.GROUND)
        mobs = solo.meet(random.Random(1), [ENEMY], 51, 2)
        top = self.kit.setup.char["MANA"]
        for spare, cast in ((0., True), (.95, False)):
            pull, _ = solo.fight(self.kit, solo.Play(order, solo.RETRIBUTION, spare=spare), mobs, top, 4000., {}, 1)
            self.assertEqual(ps.GROUND in [name for _, name in pull.casts], cast)

    def test_an_item_is_used_when_it_is_ready(self):
        cloud = solo.Use("Cloud", 600., 1400., 20., 4)
        with mock.patch.object(solo, "_with_use", wraps=solo._with_use) as used:
            helped = solo.route(replace(self.kit, uses=(cloud,)), self.plan, 3)
        total = sum(helped["one"] + helped["pack"]) + self.kit.pause * solo.FIGHTS
        self.assertEqual(used.call_count, 1 + int(total // 600))
        self.assertLess(helped["each"], solo.route(self.kit, self.plan, 3)["each"])

    def test_a_swap_moves_stats_procs_and_the_weapon(self):
        proc = "Equip: When struck in combat has a 1% chance of dealing 75 to 125 Fire damage to the attacker."
        effect = solo.item_effects.parse(proc)
        ring = dict(RING, name="Fire Ring", stats={"Strength": 10.}, effects=effect)
        kit, unknown = solo.wear(self.ch, self.kit, ring, RING)
        self.assertEqual(unknown, ())
        self.assertGreater(kit.setup.char["AP"], self.kit.setup.char["AP"])
        self.assertLess(kit.setup.char["HP"], self.kit.setup.char["HP"])
        self.assertEqual(len(kit.setup.item_procs), len(self.kit.setup.item_procs) + 1)
        back, _ = solo.wear(self.ch, kit, RING, ring)
        self.assertEqual(back.setup.item_procs, self.kit.setup.item_procs)
        self.assertAlmostEqual(back.setup.char["AP"], self.kit.setup.char["AP"])
        sword = next(r for r in self.data["items"]["equipped"] if r["slot"] == 16)
        slow = dict(sword, weapon=dict(sword["weapon"], speed=2 * sword["weapon"]["speed"]))
        self.assertAlmostEqual(solo.wear(self.ch, self.kit, slow, sword)[0].setup.char["SPEED"],
                               2 * self.kit.setup.char["SPEED"])

    def test_an_effect_the_trials_lack_is_named(self):
        odd = dict(RING, name="Odd Ring", unscored=["Equip: Something new."])
        self.assertIn("Equip: Something new.", solo.wear(self.ch, self.kit, odd, RING)[1])

    def test_the_command_writes_the_advice(self):
        names = [", ".join(f'"{n}"' for n in order) for order in ((ps.JUSTICE, *BASE), BASE)]
        rotation, enemies, out = (Path(self.folder, n) for n in ("RotationData.lua", "enemies.json", "advice.md"))
        rotation.write_text(ROTATION % tuple(names), encoding="utf-8")
        enemies.write_text(json.dumps([ENEMY]), encoding="utf-8")
        with mock.patch.multiple(solo, CHAINS=3, FIGHTS=3, STRESSED=20, SAMPLED=2, ROUNDS=1), \
                mock.patch.object(fpl_common, "load_constants", return_value=self.consts):
            solo.main(["advice", "--enemies", str(enemies), "--inputs", str(self.export), "--sv", self.save,
                       "--rotation", str(rotation), "--pause", "20", "--sizes", "2", "--out", str(out)])
        text = out.read_text(encoding="utf-8")
        for part in ("## 20 seconds between fights", "| Aura | ", "Fights won an hour", "Spell power",
                     "## How many enemies to fight at once"):
            self.assertIn(part, text)
        self.assertNotIn(replay_fixture.CHARACTER["guid"], text)


class Meetings(unittest.TestCase):
    def test_enemies_are_at_your_level_or_a_little_below(self):
        mobs = solo.meet(random.Random(1), [ENEMY], 60, 40, first=9.)
        self.assertEqual({m.level for m in mobs}, {57, 58, 59, 60})
        same = next(m for m in mobs if m.level == 60)
        self.assertAlmostEqual(same.swing, solo.at_level(ENEMY, 60)["raw"] * solo.UNDERSTATED)
        self.assertEqual(mobs[0].arrive, 9.)
        self.assertLessEqual(max(m.arrive for m in mobs), 11.)


if __name__ == "__main__":
    unittest.main()
