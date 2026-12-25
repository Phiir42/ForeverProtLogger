"""What each assumption of research/flip_maps.py changes about a recorded pull, and what it must leave alone
(research/flip_assumptions.py)."""
from dataclasses import replace
import math
import unittest

import checkout_paths  # noqa: F401
from model import pull_healer
from model import pull_sim as ps
from model.pull_items import ItemProc
from pipeline import healer_observations
from pipeline import live_encounters as le
from test_pull_sim import setup
from research import flip_assumptions as fa

SECONDS = 10.0


def enemy(**kw):
    """A recorded enemy with every kind of hit: 10 s, 1,000 health, 40% of it the group's by 4 s, the rest at 10 s."""
    return ps.Mob(**{**dict(
        level=54, hp=1000.0, armor=3000.0, swing=200.0, speed=2.0,
        party=ps.PartyDamage((4.0, SECONDS), (400.0, 1000.0), SECONDS, 100.0), focus_at=0.0, retarget=(5.0,),
        swing_times=(1.0, 3.0, 5.0, 7.0, 9.0), swing_bases=(180.0, 220.0, None, 200.0, 210.0),
        behind=(False, False, True, False, False), magic_hits=((6.0, 50.0),), other_hits=((2.0, 30.0), (8.0, 40.0)),
        contacts=(4.0,)), **kw})


def cases(*pulls, **sheet):
    """One case per tuple of enemies, with the group healer and growing weights."""
    made = setup(char=dict(HP=2500), **sheet)
    return [(1.0 + i, le.healed((made, ps.Encounter(mobs=tuple(mobs)), ps.Start(mana=1000.0))))
            for i, mobs in enumerate(pulls)]


def outlived(**kw):
    """An enemy whose periodic damage is recorded past its death at 10 s, as a disease or a poison is in the log. The
    simulator plays those hits only when the enemy lives longer."""
    return enemy(**{**dict(other_hits=((8.0, 40.0), (11.0, 300.0), (14.0, 300.0)),
                           magic_hits=((6.0, 50.0), (10.5, 70.0)), contacts=(4.0, 10.2)), **kw})


def encounters(rows):
    return [enc for _, (_, enc, _) in rows]


def melee(mob):
    """The damage before armor of an enemy's recorded swings."""
    return sum(fa.hit(mob, i) for i in range(len(mob.swing_times)))


def total(hits):
    return sum(amount for _, amount in hits)


def while_alive(mob, hits):
    return tuple(h for h in hits if h[0] <= mob.party.end)


BY_KEY = {a.key: a for a in fa.assumptions({"Fire": .1})}


class HarmlessSwings(unittest.TestCase):
    def test_swings_for_nothing_keep_their_number_a_second(self):
        mob = enemy(swing=0.0, swing_bases=(0.0,) * 5)
        long = fa.respaced(mob, 10, 2.0)
        self.assertEqual((len(long.swing_times), long.swing, set(long.swing_bases)), (10, 0.0, {0.0}))
        self.assertAlmostEqual(long.speed, mob.speed)
        self.assertGreater(fa.stretched(mob, 1.4).hp, mob.hp)


class Today(unittest.TestCase):
    def test_an_unchanged_assumption_is_the_recorded_pulls_themselves(self):
        rows = cases((enemy(),), (enemy(), enemy(boss=True)))
        for a in BY_KEY.values():
            self.assertIs(a.apply(rows, a.today), rows, a.key)
            self.assertIs(a.effects(rows, a.today), rows, a.key)
            self.assertNotIn(a.today, a.steps, a.key)

    def test_every_change_keeps_the_pulls_their_order_and_their_weights(self):
        rows = cases((enemy(),), (enemy(), enemy(level=52)), (enemy(boss=True), enemy()))
        for a in BY_KEY.values():
            for x in a.steps:
                changed = a.apply(rows, x)
                self.assertEqual([w for w, _ in changed], [w for w, _ in rows], (a.key, x))
                for enc in encounters(changed):
                    for mob in enc.mobs:
                        self.assertEqual(list(mob.swing_times), sorted(mob.swing_times), (a.key, x))
                        self.assertGreaterEqual(min(mob.swing_times), mob.arrive, (a.key, x))
                        self.assertLessEqual(max(mob.swing_times), mob.party.end, (a.key, x))
                        self.assertEqual(len(mob.swing_times), len(mob.behind), (a.key, x))
                        self.assertEqual(len(mob.swing_times), len(mob.swing_bases), (a.key, x))

    def test_every_change_can_be_played(self):
        rows = cases((enemy(), enemy(level=52)))
        for a in BY_KEY.values():
            for x in a.steps:
                sheet, enc, start = a.apply(rows, x)[0][1]
                result = ps.simulate(sheet, enc, start, le.replay.policy_for((ps.JUDGE, ps.FURY), False, sheet.spells),
                                     runs=1, seed=3)[0]
                self.assertTrue(result.died_at is not None or len(result.deaths) == len(enc.mobs), (a.key, x))

    def test_a_change_too_small_to_matter_changes_no_trial(self):
        """Otherwise a choice could change between today's value and one beside it for no reason in the pulls."""
        # Uneven seconds, so that no recorded hit falls together with one of your own actions.
        uneven = dict(swing_times=(1.013, 3.127, 5.231, 7.339, 9.241), retarget=(5.071,), contacts=(4.057, 10.2),
                      other_hits=((8.083, 40.0), (11.0, 300.0), (14.0, 300.0)),
                      magic_hits=((6.091, 50.0), (10.5, 70.0)))
        rows = cases((outlived(**uneven), outlived(level=52, **uneven)), (outlived(boss=True, **uneven),),
                     item_procs=(Procs.FIRE,))

        def played(changed):
            out = []
            for _, (sheet, enc, start) in changed:
                policy = le.replay.policy_for((ps.JUDGE, ps.FURY), False, sheet.spells)
                out += [(r.seconds, r.threat, r.health_min, *r.taken.values())
                        for r in ps.simulate(sheet, enc, start, policy, runs=4, seed=3)]
            return out
        today = played(rows)
        for a in BY_KEY.values():
            if a.names:
                continue
            for step in (-1e-9, 1e-9):
                changed = a.apply(rows, a.today + step)
                for now, then in zip(played(changed), today, strict=True):
                    for x, y in zip(now, then, strict=True):
                        self.assertAlmostEqual(x, y, delta=1e-4, msg=(a.key, step))


class SwingTiming(unittest.TestCase):
    def test_fewer_larger_hits_do_the_same_damage_in_the_same_time(self):
        rows = cases((enemy(), enemy(swing_times=(2.0,), swing_bases=(150.0,), behind=(True,))),
                     (enemy(swing_times=(), swing_bases=(), behind=()),))
        for k in (.4, .7, 1.5, 2.5):
            for before, after in zip(encounters(rows), encounters(BY_KEY["swings"].apply(rows, k))):
                for old, new in zip(before.mobs, after.mobs):
                    self.assertAlmostEqual(melee(new), melee(old))
                    self.assertAlmostEqual(new.swing / new.speed, old.swing / old.speed)
                    self.assertEqual((new.magic_hits, new.other_hits, new.hp, new.party),
                                     (old.magic_hits, old.other_hits, old.hp, old.party))
        five, one = encounters(BY_KEY["swings"].apply(rows, 2.5))[0].mobs
        self.assertEqual((len(five.swing_times), len(one.swing_times)), (2, 1))
        self.assertEqual(len(encounters(BY_KEY["swings"].apply(rows, .4))[0].mobs[0].swing_times), 12)

    def test_the_pattern_keeps_its_centre(self):
        """Shifting every hit earlier or later would change the lowest health by itself."""
        rows = cases((enemy(swing_times=tuple(float(t) for t in range(10)), swing_bases=(100.0,) * 10,
                            behind=(False,) * 10),))
        for k in (.5, 2.0):
            times = encounters(BY_KEY["swings"].apply(rows, k))[0].mobs[0].swing_times
            self.assertAlmostEqual(sum(times) / len(times), 4.5, delta=.15)

    def test_an_auras_effect_on_the_group_does_not_grow_with_the_hits(self):
        rows = cases((enemy(),))
        self.assertIs(BY_KEY["swings"].effects(rows, 2.5), rows)


class EnemyDamage(unittest.TestCase):
    def test_every_hit_changes_by_the_same_factor(self):
        rows = cases((enemy(other_dps=5.0),))
        old, new = rows[0][1][1].mobs[0], BY_KEY["damage"].apply(rows, 1.5)[0][1][1].mobs[0]
        self.assertAlmostEqual(melee(new), 1.5 * melee(old))
        self.assertIsNone(new.swing_bases[2])
        self.assertAlmostEqual(total(new.magic_hits), 75.0)
        self.assertAlmostEqual(total(new.other_hits), 105.0)
        self.assertAlmostEqual(new.other_dps, 7.5)
        self.assertEqual((new.swing_times, new.speed, new.hp), (old.swing_times, old.speed, old.hp))


class KillTime(unittest.TestCase):
    def test_a_longer_pull_keeps_every_rate(self):
        rows = cases((enemy(arrive=1.0, heals=((6.0, 100.0, None),)),))
        for f in (.4, .7, 1.5, 2.5):
            changed = BY_KEY["seconds"].apply(rows, f)
            old, enc = rows[0][1][1].mobs[0], changed[0][1][1]
            new = enc.mobs[0]
            self.assertAlmostEqual(new.hp, f * old.hp)
            self.assertAlmostEqual(new.party.end, f * SECONDS)
            self.assertAlmostEqual(new.party.lethal_time(new.hp), f * SECONDS)
            self.assertAlmostEqual(new.party.delivered(f * SECONDS), f * old.party.delivered(SECONDS))
            self.assertEqual(new.party.tail_dps, old.party.tail_dps)
            self.assertAlmostEqual(melee(new), f * melee(old))
            self.assertAlmostEqual(new.swing / new.speed, old.swing / old.speed)
            self.assertAlmostEqual(total(new.magic_hits), f * 50.0)
            self.assertAlmostEqual(total(new.other_hits), f * 70.0)
            self.assertAlmostEqual(new.heals[0][1], f * 100.0)
            self.assertAlmostEqual(new.arrive, f)
            self.assertGreaterEqual(enc.max_seconds, 4 * new.party.end)

    def test_hits_recorded_after_the_kill_stay_after_it(self):
        rows = cases((outlived(),))
        for f in (.4, .7, 1.5, 2.5):
            enc = BY_KEY["seconds"].apply(rows, f)[0][1][1]
            new = enc.mobs[0]
            self.assertAlmostEqual(total(while_alive(new, new.other_hits)), f * 40.0)
            self.assertAlmostEqual(total(new.other_hits), f * 640.0)
            self.assertAlmostEqual(total(while_alive(new, new.magic_hits)), f * 50.0)
            self.assertAlmostEqual(total(new.magic_hits), f * 120.0)
            self.assertLessEqual(new.contacts[0], f * SECONDS)
            self.assertGreater(new.contacts[-1], f * SECONDS)

    def test_hits_without_an_enemy_keep_their_place_too(self):
        rows = [(w, (sheet, replace(enc, other_hits=((5.0, 30.0), (12.0, 200.0))), start))
                for w, (sheet, enc, start) in cases((enemy(),))]
        for f in (.4, 2.5):
            enc = BY_KEY["seconds"].apply(rows, f)[0][1][1]
            self.assertAlmostEqual(sum(a for t, a in enc.other_hits if t <= f * SECONDS), f * 30.0)
            self.assertAlmostEqual(total(enc.other_hits), f * 230.0)

    def test_the_group_is_hit_for_as_much_longer(self):
        """The measured hits on the others are per pull, so a pull twice as long holds twice as many."""
        rows = cases((enemy(),))
        read = BY_KEY["seconds"].effects(rows, 2.5)
        self.assertAlmostEqual(read[0][1][1].mobs[0].swing, 2.5 * 200.0)


class Enemies(unittest.TestCase):
    def test_an_added_enemy_dies_with_the_one_it_copies(self):
        rows = cases((enemy(),), (enemy(boss=True), enemy(level=52, hp=700.0)))
        first, second = encounters(BY_KEY["enemies"].apply(rows, 2.0))
        self.assertEqual((len(first.mobs), len(second.mobs)), (3, 4))
        self.assertEqual(first.mobs[:1], rows[0][1][1].mobs)
        for copy in (*first.mobs[1:], *second.mobs[2:]):
            self.assertFalse(copy.boss)
            self.assertIsNone(copy.focus_at)
            self.assertEqual(copy.retarget, ())
            self.assertEqual(copy.party.lethal_time(copy.hp), SECONDS)
            self.assertAlmostEqual(melee(copy), melee(enemy()))
        self.assertEqual({m.level for m in second.mobs[2:]}, {52})
        self.assertNotEqual(first.mobs[1].swing_times, first.mobs[2].swing_times)

    def test_a_copy_does_the_damage_of_the_enemy_it_copies(self):
        """What the log holds past the original's death stays past the copy's."""
        old, *copies = encounters(BY_KEY["enemies"].apply(cases((outlived(),)), 4.0))[0].mobs
        self.assertEqual(len(copies), 4)
        for copy in copies:
            for hits in ("other_hits", "magic_hits"):
                self.assertAlmostEqual(total(while_alive(copy, getattr(copy, hits))),
                                       total(while_alive(old, getattr(old, hits))), msg=hits)
            self.assertEqual([t <= SECONDS for t in copy.contacts], [True, False])

    def test_a_copy_of_an_enemy_you_killed_alone_still_dies_on_time(self):
        rows = cases((enemy(party=ps.PartyDamage((), (), SECONDS, 0.0)),))
        copy = encounters(BY_KEY["enemies"].apply(rows, 1.0))[0].mobs[1]
        self.assertEqual(copy.party.lethal_time(copy.hp), SECONDS)

    def test_a_boss_alone_gets_an_enemy_of_another_pull_that_fits_its_length(self):
        long = enemy(level=50, party=ps.PartyDamage((30.0,), (1000.0,), 30.0, 50.0))
        rows = cases((enemy(boss=True),), (enemy(boss=True), long))
        added = encounters(BY_KEY["enemies"].apply(rows, 1.0))[0].mobs[1]
        self.assertEqual((added.level, added.boss), (50, False))
        self.assertAlmostEqual(added.party.end, SECONDS)

    def test_only_bosses_leave_nothing_to_copy(self):
        with self.assertRaisesRegex(ValueError, "no enemy other than a boss"):
            BY_KEY["enemies"].apply(cases((enemy(boss=True),)), 1.0)

    def test_fewer_enemies_keep_the_boss_and_the_length_of_the_pull(self):
        late = enemy(level=51, party=ps.PartyDamage((12.0,), (1000.0,), 12.0, 50.0))
        healer = enemy(level=53)
        pull = (enemy(boss=True), healer, enemy(heals=((3.0, 50.0, 1), (4.0, 60.0, 0))), late)
        for x, left in ((-1.0, 3), (-2.0, 2), (-4.0, 2)):
            enc = encounters(BY_KEY["enemies"].apply(cases(pull), x))[0]
            self.assertEqual(len(enc.mobs), left)
            self.assertTrue(any(m.boss for m in enc.mobs))
            self.assertIn(51, [m.level for m in enc.mobs])
            for mob in enc.mobs:
                for _, amount, source in mob.heals:
                    self.assertEqual(enc.mobs[source].level, 53 if amount == 50.0 else 54)
                    self.assertEqual(enc.mobs[source].boss, amount == 60.0)

    def test_a_larger_change_contains_a_smaller_one(self):
        """The pulls that change by one more enemy at a fractional step stay changed at every larger one."""
        rows = cases(*[(enemy(),) * 3] * 40)
        counts = [[len(e.mobs) for e in encounters(BY_KEY["enemies"].apply(rows, x))]
                  for x in (-1.5, -1.0, -.5, .25, .5, 1.0, 1.75)]
        for fewer, more in zip(counts, counts[1:]):
            self.assertTrue(all(a <= b for a, b in zip(fewer, more)))
        self.assertAlmostEqual(sum(counts[4]) / 40, 3.5, delta=.25)
        self.assertEqual(set(counts[5]), {4})


class Healer(unittest.TestCase):
    def test_the_recorded_share_of_pulls_with_an_attacked_healer(self):
        """A planned pull draws it by its number of enemies, and a replayed one holds what the log showed."""
        rows = cases((enemy(),) * 13, (enemy(),))
        many, few = (pull_healer.attacked_chance(enc.healer, len(enc.mobs)) for enc in encounters(rows))
        self.assertGreater(many, few)
        covered = BY_KEY["healer"].covered
        self.assertAlmostEqual(covered(rows), (many + 2 * few) / 3)
        logged = [(w, (sheet, replace(enc, healer_attacked=len(enc.mobs) == 1), start))
                  for w, (sheet, enc, start) in rows]
        self.assertAlmostEqual(covered(logged), 2 / 3)

    def test_she_starts_earlier_or_heals_for_less(self):
        rows = cases((enemy(),))
        old = rows[0][1][1].healer
        early = BY_KEY["heal start"].apply(rows, .4)[0][1][1].healer
        self.assertEqual(early, replace(old, start_deficit=tuple(x * .4 for x in old.start_deficit),
                                        hot_deficit=tuple(x * .4 for x in old.hot_deficit)))
        small = BY_KEY["heal size"].apply(rows, .7)[0][1][1].healer
        self.assertEqual(small, replace(old, size=tuple(x * .7 for x in old.size), hot=old.hot * .7,
                                        mend=old.mend * .7))

    def test_a_later_healer_never_waits_longer_than_the_longest_recorded_wait(self):
        """Past 100% of your health missing there would be no heal at all, which is the setting without a healer."""
        rows = cases((enemy(),))
        old = rows[0][1][1].healer
        a = BY_KEY["heal start"]
        late = a.apply(rows, max(a.steps))[0][1][1].healer
        for now, then in ((late.start_deficit, old.start_deficit), (late.hot_deficit, old.hot_deficit)):
            self.assertEqual(max(now), max(then))
            self.assertEqual(now[10], then[10] * max(a.steps))

    def test_under_attack_left_alone_or_absent(self):
        rows = cases((enemy(),))
        a = BY_KEY["healer"]
        self.assertEqual(set(a.names), {a.today, *a.steps})
        self.assertIsNone(rows[0][1][1].healer_attacked)
        self.assertIs(a.apply(rows, "attacked")[0][1][1].healer_attacked, True)
        self.assertIs(a.apply(rows, "left alone")[0][1][1].healer_attacked, False)
        sheet, enc, start = a.apply(rows, "none")[0][1]
        self.assertIsNone(enc.healer)
        self.assertEqual(start.health, 2500)
        self.assertIsNotNone(ps.simulate(sheet, enc, start, runs=1)[0].health_min)


class Procs(unittest.TestCase):
    FIRE = ItemProc(name="Fire", triggers=("hit",), chance=.4, damage=40.0)
    BLOCK = ItemProc(name="Block", triggers=("block",), chance=1.0, damage=25.0)

    def test_only_a_rate_that_can_be_wrong_changes(self):
        rows = cases((enemy(),), item_procs=(self.FIRE, self.BLOCK))
        a = BY_KEY["procs"]
        for x, chance in ((0.0, 0.0), (.5, .2), (4.0, 1.0)):
            fire, block = a.apply(rows, x)[0][1][0].item_procs
            self.assertAlmostEqual(fire.chance, chance)
            self.assertEqual(block, self.BLOCK)
        self.assertAlmostEqual(a.value(rows), 40.0)
        self.assertAlmostEqual(a.covered(rows)[0], 32.0)
        self.assertAlmostEqual(a.covered(rows)[1], 48.0)

    def test_no_proc_with_an_uncertain_rate_leaves_the_assumption_out(self):
        self.assertNotIn("procs", [a.key for a in fa.assumptions({})])


class Values(unittest.TestCase):
    def test_what_a_reader_sees_for_each_setting(self):
        rows = cases((enemy(),), (enemy(), enemy(arrive=4.0)))      # weights 1 and 2
        value = {k: a.value(rows) for k, a in BY_KEY.items() if k not in ("healer", "procs")}
        self.assertAlmostEqual(value["enemies"], (1 + 2 * 2) / 3)
        self.assertAlmostEqual(value["swings"], (10 + 2 * (10 + 6)) / (5 + 2 * 10))
        self.assertAlmostEqual(value["damage"], 1010 / 5)
        self.assertAlmostEqual(value["seconds"], SECONDS)
        healer = healer_observations.GROUP_HEALER       # read, not copied: a refit moves both medians
        self.assertAlmostEqual(value["heal start"], 100 * healer.start_deficit[10])
        self.assertAlmostEqual(value["heal size"], 100 * healer.size[10])
        for key in ("damage", "seconds", "heal start", "heal size"):
            x = max(BY_KEY[key].steps)
            changed = BY_KEY[key].apply(rows, x)
            self.assertAlmostEqual(BY_KEY[key].value(changed), x * value[key], msg=key)

    def test_the_recorded_range_is_the_middle_eighty_percent_of_the_pulls(self):
        self.assertEqual(fa.middle([(float(v), 1.0) for v in range(1, 101)]), (10.0, 90.0))
        self.assertEqual(fa.middle([(1.0, 1.0), (2.0, 18.0), (3.0, 1.0)]), (2.0, 2.0))
        rows = cases((enemy(),), *[(enemy(), enemy())] * 9)
        self.assertEqual(BY_KEY["enemies"].covered(rows), (2.0, 2.0))

    def test_the_healers_range_is_the_healers_fitted_from_the_logs(self):
        rows = cases((enemy(),))
        starts = [100 * h.start_deficit[10] for h in (healer_observations.GROUP_HEALER,
                                                      *healer_observations.OTHER_HEALERS.values())]
        self.assertEqual(BY_KEY["heal start"].covered(rows), (min(starts), max(starts)))

    def test_a_pull_without_swings_has_no_gap_between_them(self):
        rows = cases((enemy(swing_times=(), swing_bases=(), behind=()),), (enemy(),))
        self.assertEqual(BY_KEY["swings"].covered(rows), (2.0, 2.0))
        self.assertTrue(math.isfinite(BY_KEY["swings"].value(rows)))


if __name__ == "__main__":
    unittest.main()
