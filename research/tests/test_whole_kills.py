"""Ability orders over whole runs with enemies that die from damage (research/whole_kills.py)."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
from test_openers import ORDERS, SAME, pull
from test_pull_sim import mobs

from pipeline import run_trials as rt
from research import whole_kills, whole_openers

ps = whole_kills.ps
HAMMER = ps.Spell(cost=300, cooldown=6.0, gcd=1.5, cast_time=1.0, holy_range=(300.0, 300.0))


def mortal(at=0.0, hp=3000.0, **start):
    """A pull of one enemy that dies from damage, with Hammer of Wrath learned."""
    p = pull(at=at, **start)
    enemy = replace(p.encounter.mobs[0], leave=None, hp=hp)
    enc = replace(p.encounter, mobs=(enemy,), no_melee=(), max_seconds=300.0)
    return replace(p, encounter=enc, setup=replace(p.setup, spells={**p.setup.spells, ps.HAMMER: HAMMER}))


def play(run, orders, name=whole_kills.BASE, pace=True):
    return whole_kills.play(run, orders, whole_kills.arms(orders)[name], 1, 0, (0.0, 0.0), pace)[0]["all"]


class WholeKills(unittest.TestCase):
    def test_damage_ends_a_fight_sooner_only_against_an_enemy_with_health(self):
        many = {name: ((ps.JUDGE,), False) for name in ORDERS[rt.KEYS[0]]}
        for run, sooner in (([mortal()], True), ([pull()], False)):
            both, one = (play(run, {**ORDERS, rt.KEYS[0]: plans}) for plans in (ORDERS[rt.KEYS[0]], many))
            self.assertGreater(both["dealt"], 0)
            self.assertEqual(both["seconds"] < one["seconds"], sooner)

    def test_hammer_of_wrath_is_cast_only_where_an_order_has_it(self):
        run = [mortal()]
        self.assertEqual(play(run, ORDERS)[ps.HAMMER], 0)
        self.assertGreater(play(run, ORDERS, f"{rt.KEYS[0]}: {ps.HAMMER} last")[ps.HAMMER], 0)
        self.assertEqual(play([pull()], ORDERS, f"Everywhere: {ps.HAMMER} last")[ps.HAMMER], 0)

    def test_no_order_repeats_the_hammers_and_stuns_he_cast(self):
        stun = {ps.JUSTICE: ps.Spell(cost=68, cooldown=60.0, stun_seconds=5.0)}
        run = [replace(mortal(), casts=[(1.0, ps.HAMMER, 0), (2.0, ps.JUSTICE, 0), (3.0, ps.LAY_ON_HANDS, None)])]
        self.assertEqual([c[1] for c in whole_kills.with_kit(run, stun)[0].casts], [ps.LAY_ON_HANDS])

    def test_a_stun_works_on_every_enemy_but_a_boss(self):
        stun = {ps.JUSTICE: ps.Spell(cost=68, cooldown=60.0, stun_seconds=5.0)}
        p = mortal()
        p = replace(p, encounter=replace(p.encounter, mobs=tuple(replace(m, stuns=((3.0, 8.0),)) for m in p.encounter.mobs)))
        arm = whole_kills.Arm(orders={band: {n: ((ps.JUSTICE, ps.JUDGE), False) for n in plans} for band, plans in ORDERS.items()})
        landed = []
        for run in ([p], [replace(p, boss="Boss")]):
            played = whole_kills.with_kit(run, stun)[0]
            landed.append(ps.Pull(played.setup, played.encounter, played.start, whole_kills.policy(played, ORDERS, arm), (), 1)
                          .run().counts["stuns"])
        self.assertEqual(landed, [1, 0])

    def test_a_stun_kept_for_low_health_waits_for_it(self):
        stun = {ps.JUSTICE: ps.Spell(cost=68, cooldown=60.0, stun_seconds=5.0)}
        run = whole_kills.with_kit([mortal(hp=20000.0, health=500.0)], stun)
        orders = {band: {n: ((ps.JUSTICE, ps.JUDGE), False) for n in plans} for band, plans in ORDERS.items()}
        cast = [whole_kills.play(run, ORDERS, whole_kills.Arm(orders=orders, below={ps.JUSTICE: share}), 1, 0, (0.0, 0.0),
                                 True)[0]["all"][ps.JUSTICE] for share in (0.0, 1.1)]
        self.assertEqual(cast[0], 0)
        self.assertGreater(cast[1], 0)

    def test_the_recorded_pause_follows_a_fight_of_another_length(self):
        # The second pull is recorded 10 s after the first one's 20 s. A longer fight must not eat into that pause.
        run = [mortal(hp=5000.0, mana=0.0), mortal(at=30.0)]
        kept, clock = (play(run, ORDERS, pace=pace) for pace in (True, False))
        self.assertGreater(kept["opening"], clock["opening"])

    def test_a_mana_floor_and_a_number_of_enemies_hold_a_cast_back(self):
        full = {b: {n: ((*SAME, ps.GROUND), False) for n in plans} for b, plans in ORDERS.items()}
        run = [mortal(hp=20000.0)]
        cast = play(run, full)[ps.GROUND]
        self.assertGreater(cast, 0)
        band = rt.KEYS[0]
        for arm in (whole_kills.Arm(floor={band: {ps.GROUND: 1.0}}), whole_kills.Arm(least={band: {ps.GROUND: 2}})):
            held = whole_kills.play(run, full, arm, 1, 0, (0.0, 0.0), True)[0]["all"]
            self.assertEqual(held[ps.GROUND], 0)

    def test_the_seal_before_the_pull_replaces_only_fury_and_crusader(self):
        arm = whole_kills.arms(ORDERS)[f"{whole_kills.ONE}: {ps.CRUSADER} before the pull"]
        self.assertEqual(arm.seal, {whole_openers.ONE: ps.CRUSADER})

    def test_which_enemies_die_from_damage(self):
        run = [pull(), pull(at=60.0)]
        whole, each = (replace(run[0].encounter, mobs=mobs(1, swing_times=(), hp=hp)) for hp in (1.0, 2.0))
        fights = {id(run[0]): (whole, each), id(run[1]): (None, each)}
        found = {kind: [p.encounter for p in whole_kills.with_kills(run, fights, kind)] for kind in whole_kills.KILLS}
        self.assertEqual(found, dict(log=[p.encounter for p in run], whole=[whole, run[1].encounter], each=[whole, each]))


if __name__ == "__main__":
    unittest.main()
