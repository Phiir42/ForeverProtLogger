"""Item effect channels played by the event simulator (gear_trials.item_rates): each sheet key changes only
what it names, and a key at 0 plays the same pull as no key."""
from dataclasses import replace
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from model.ability_formulas import physical_share
from test_pull_sim import mobs, setup
from test_sim_invariants import SEEDS, flat, generated

KEYS = {"THREAT_PCT": 10.0, "INC_PCT": -10.0, "ENEMY_ARMOR": -300.0, "EXTRA_ATTACK": 0.2,
        "MOVE_BONUS": 20.0, "ITEM_HEAL": 20.0, "ITEM_ABSORB": 20.0, "ITEM_POOL": 300.0, "CURSED_EYE": 2.0}


def played(sheet, enc, seed, **values):
    sheet = replace(sheet, values=dict(sheet.values, **values))
    return ps.Pull(sheet, enc, ps.Start(mana=0, seal=None, health=sheet.char["HP"]), seed=seed).run()


class Channels(unittest.TestCase):
    def test_a_key_at_zero_plays_the_same_pull(self):
        for seed in list(SEEDS)[:15]:
            sheet, enc = generated(seed, heal_per_second=30.0, health=1500)
            enc = replace(enc, move_share=0.1, move_seconds=2.0)  # a default MOVE_PCT once moved every pull
            plain = flat(played(sheet, enc, seed))
            for key in KEYS:
                self.assertEqual(flat(played(sheet, enc, seed, **{key: 0.0})), plain, (seed, key))

    def test_threat_percent_scales_every_threat_source(self):
        sheet, enc = generated(3)
        a, b = played(sheet, enc, 3), played(sheet, enc, 3, THREAT_PCT=10.0)
        self.assertAlmostEqual(b.threat, 1.1 * a.threat, delta=1e-6 * a.threat)
        for source, value in a.threat_by_source.items():
            self.assertAlmostEqual(b.threat_by_source[source], 1.1 * value, delta=1e-6 * max(1.0, value))

    def test_incoming_percent_scales_damage_taken(self):
        sheet, enc = generated(4, health=10 ** 6)
        a, b = played(sheet, enc, 4), played(sheet, enc, 4, INC_PCT=-10.0)
        for kind in ("melee", "other"):
            self.assertAlmostEqual(b.taken[kind], 0.9 * a.taken[kind], delta=1e-6 * max(1.0, a.taken[kind]))

    def test_enemy_armor_raises_physical_damage(self):
        sheet = setup(char=dict(HP=10 ** 6))
        enc = ps.Encounter(mobs=mobs(hp=10 ** 7, leave=None), max_seconds=30)
        a, b = played(sheet, enc, 1), played(sheet, enc, 1, ENEMY_ARMOR=-500.0)
        self.assertGreater(b.damage_by_source["white"], a.damage_by_source["white"])
        armor = mobs()[0].armor
        ratio = physical_share(armor - 500, sheet.char["LEVEL"]) / physical_share(armor, sheet.char["LEVEL"])
        self.assertAlmostEqual(b.damage_by_source["white"] / a.damage_by_source["white"], ratio, delta=0.02)

    def test_extra_attacks_add_that_share_of_swings(self):
        sheet = setup(char=dict(HP=10 ** 6))
        enc = ps.Encounter(mobs=mobs(hp=10 ** 8, leave=None), max_seconds=600)
        a, b = played(sheet, enc, 2), played(sheet, enc, 2, EXTRA_ATTACK=0.2)
        regular = b.counts["swings_out"] - b.counts["item_extra_attacks"] - b.counts["extra_attacks"]
        self.assertEqual(regular, a.counts["swings_out"] - a.counts["extra_attacks"])
        self.assertAlmostEqual(b.counts["item_extra_attacks"] / regular, 0.2, delta=0.05)

    def test_faster_movement_shortens_time_away_from_melee(self):
        sheet = setup(char=dict(HP=10 ** 6))
        enc = ps.Encounter(mobs=mobs(hp=10 ** 8, leave=None), max_seconds=600, move_share=0.2, move_seconds=3.0)
        a, b = played(sheet, enc, 6), played(sheet, enc, 6, MOVE_BONUS=50.0)
        self.assertGreater(b.counts["swings_out"], a.counts["swings_out"])

    def test_cursed_eye_adds_a_shadow_hit_to_each_landed_attack(self):
        sheet = setup(char=dict(HP=10 ** 6))
        enc = ps.Encounter(mobs=mobs(hp=10 ** 7, leave=None), max_seconds=60)
        a, b = played(sheet, enc, 7), played(sheet, enc, 7, CURSED_EYE=2.0)
        landed = a.counts["swings_out"] - sum(a.counts["out_" + k] for k in ("miss", "dodge", "parry"))
        self.assertGreaterEqual(b.damage_by_source["cursed_eye"], 2 * landed)
        self.assertEqual(a.damage_by_source["cursed_eye"], 0.0)

    def test_steady_item_healing_fills_missing_health_and_is_lost_at_full_health(self):
        sheet, enc = generated(5, health=1500)
        a, b = played(sheet, enc, 5), played(sheet, enc, 5, ITEM_HEAL=20.0)
        self.assertGreater(b.health_min, a.health_min)
        self.assertLessEqual(b.healing["item_steady"], 20.0 * b.seconds + 1e-6)
        # A pull you take no damage in gains nothing: full health takes none of it.
        quiet = ps.Encounter(mobs=mobs(hp=10 ** 7, leave=None, swing=0.0), max_seconds=30)
        self.assertEqual(played(sheet, quiet, 5, ITEM_HEAL=20.0).healing.get("item_steady", 0.0), 0.0)

    def test_item_absorbs_take_damage_off_the_hits_that_reach_you(self):
        sheet, enc = generated(4, health=10 ** 6)
        a = played(sheet, enc, 4)
        for key, value in (("ITEM_ABSORB", 5.0), ("ITEM_POOL", 300.0)):
            b = played(sheet, enc, 4, **{key: value})
            saved = b.taken["item"]
            self.assertGreater(saved, 0.0, key)
            taken = lambda r: r.taken["melee"] + r.taken["other"]
            # Damage the bank takes first can leave Light's Fury's pool for a later hit, so the drop is near saved.
            self.assertAlmostEqual(taken(a) - taken(b), saved, delta=0.05 * saved, msg=key)
            limit = value * b.seconds if key == "ITEM_ABSORB" else value
            self.assertLessEqual(saved, limit + 1e-6, key)


    def test_item_mana_at_full_mana_costs_nothing(self):
        """A mana channel step is mana restored, counted against the starting balance, so mana that the cap discards
        is worth nothing rather than a cost (review of PR 403)."""
        from pipeline import gear_trials
        sheet, enc = generated(8, health=10 ** 6)
        full = sheet.char["MANA"]
        spent = []

        def play(trials):
            (_, (case, e, start)), = trials
            r = ps.Pull(case, e, start, seed=8).run()
            spent.append(start.mana - r.mana_end)
            return dict(survival=1., value=1.)
        gear_trials.item_rates([(1., (sheet, enc, ps.Start(mana=full, seal=None, health=10 ** 6)))], play,
                               lambda row, step: (0., 0.))
        base = ps.Pull(sheet, enc, ps.Start(mana=full, seal=None, health=10 ** 6), seed=8).run()
        self.assertLessEqual(spent[-1], full - base.mana_end + 1e-9)


    def test_item_mana_arrives_before_the_opening_cast(self):
        """An enemy arriving at 0 s lets the rotation cast before same-second events; mana restored at the start
        must already be in place, so at full mana a Consecration opener can't make room for it (review of PR 403)."""
        from pipeline import gear_trials
        from test_pull_sim import ALL
        sheet = setup(char=dict(HP=10 ** 6))
        enc = ps.Encounter(mobs=mobs(hp=10 ** 6, leave=None, arrive=0.0), max_seconds=20)
        start = ps.Start(mana=sheet.char["MANA"], seal=None, health=10 ** 6)
        policy = ps.Priority(ALL)
        ends = []

        def play(trials):
            (_, (case, e, s)), = trials
            ends.append(ps.Pull(case, e, s, policy, seed=8).run().mana_end)
            return dict(survival=1., value=1.)
        gear_trials.item_rates([(1., (sheet, enc, start))], play, lambda row, step: (0., 0.))
        base = ps.Pull(sheet, enc, start, policy, seed=8).run()
        self.assertGreater(base.casts and sheet.char["MANA"] - base.mana_end, 0)
        self.assertAlmostEqual(ends[-1], base.mana_end)


if __name__ == "__main__":
    unittest.main()
