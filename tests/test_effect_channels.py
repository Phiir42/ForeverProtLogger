"""Item effect channels played by the event simulator (gear_trials.effect_channels): each sheet key changes only
what it names, and a key at 0 plays the same pull as no key."""
from dataclasses import replace
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from model.ability_formulas import physical_share
from test_pull_sim import mobs, setup
from test_sim_invariants import SEEDS, flat, generated

KEYS = {"THREAT_PCT": 10.0, "INC_PCT": -10.0, "ENEMY_ARMOR": -300.0, "EXTRA_ATTACK": 0.2, "HEAL_PS": 5.0,
        "MOVE_BONUS": 20.0, "CURSED_EYE": 1}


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

    def test_landed_item_healing_takes_its_amount_off_damage_taken(self):
        sheet, enc = generated(5, health=10 ** 6)
        a, b = played(sheet, enc, 5), played(sheet, enc, 5, HEAL_PS=2.0)

        def taken(r):
            return r.taken["melee"] + r.taken["other"]
        # Healing that lands is never wasted (item_effects already discounts overhealing): with more damage than
        # healing, all of it comes off.
        self.assertAlmostEqual(taken(a) - taken(b), b.healing["item"], delta=1e-6)
        self.assertAlmostEqual(b.healing["item"], 2.0 * int(b.seconds), delta=2.0)
        self.assertGreaterEqual(b.health_min, a.health_min)

    def test_steady_self_damage_lowers_health(self):
        sheet, enc = generated(5, health=2000)
        a, b = played(sheet, enc, 5), played(sheet, enc, 5, HEAL_PS=-20.0)
        self.assertGreater(b.taken["other"], a.taken["other"])
        self.assertLess(b.health_min, a.health_min)

    def test_faster_movement_shortens_time_away_from_melee(self):
        sheet = setup(char=dict(HP=10 ** 6))
        enc = ps.Encounter(mobs=mobs(hp=10 ** 8, leave=None), max_seconds=600, move_share=0.2, move_seconds=3.0)
        a, b = played(sheet, enc, 6), played(sheet, enc, 6, MOVE_BONUS=50.0)
        self.assertGreater(b.counts["swings_out"], a.counts["swings_out"])


    def test_cursed_eye_adds_a_shadow_hit_to_each_landed_attack(self):
        sheet = setup(char=dict(HP=10 ** 6))
        enc = ps.Encounter(mobs=mobs(hp=10 ** 7, leave=None), max_seconds=60)
        a, b = played(sheet, enc, 7), played(sheet, enc, 7, CURSED_EYE=1)
        landed = a.counts["swings_out"] - sum(a.counts["out_" + k] for k in ("miss", "dodge", "parry"))
        self.assertGreaterEqual(b.damage_by_source["cursed_eye"], 2 * landed)
        self.assertEqual(a.damage_by_source["cursed_eye"], 0.0)


if __name__ == "__main__":
    unittest.main()
