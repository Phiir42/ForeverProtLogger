"""Proc rates of set bonuses whose tooltip gives none (model/set_procs.py)."""
import math
import unittest

from model import item_effects, model_modes

LIGHTFORGE = ("(5) Set: Chance on melee autoattack and spellcast to increase your damage and healing done by magical "
              "spells and effects by up to 65 for 10 sec.")
VALOR = "(5) Set: Chance on melee attack to heal for 88 to 132 and generate 10 Rage"
DEATHBONE = ("(3) Set: Grants a chance when struck in combat to increase damage and healing done by magical spells and "
             "effects by up to 70 for 10 sec.")
# SYNTHETIC event rates a second: 0.4 landed white swings of a 2.4 s weapon, a mana cast every 4 s, 1.5 swings on you.
RATES = dict(swings=0.4, hits=0.9, attacks=1.1, spells=0.2, spell_casts=0.25, struck=1.5, blocks=0.45,
             weapon_speed=2.4, t_pull=40.0, interval=90.0, n_mobs=3, types={}, defaults=item_effects.DEFAULTS)


class SetProcs(unittest.TestCase):
    def rate(self, line):
        effect, = item_effects.parse(line)
        return effect, item_effects.proc_rate(effect, RATES)

    def test_lightforge_rolls_on_white_swings_and_mana_casts_only(self):
        effect, rate = self.rate(LIGHTFORGE)
        self.assertAlmostEqual(rate, 0.4 * 2.4 / 60 + 0.25 * 0.025)
        self.assertAlmostEqual(item_effects.equivalents(effect, RATES)["Spell power"], 65 * (1 - math.exp(
            -rate * item_effects.combat_seconds(10, RATES))))

    def test_valor_heals_once_a_minute_of_white_swings(self):
        effect, rate = self.rate(VALOR)
        self.assertEqual(effect["kind"], "heal")
        self.assertAlmostEqual(rate, 0.4 * 2.4 / 60)

    def test_deathbone_has_a_minute_between_procs(self):
        effect, rate = self.rate(DEATHBONE)
        raw = 1.5 * item_effects.DEFAULTS["struck_hurts"] * 0.15
        self.assertAlmostEqual(rate, raw / (1 + raw * item_effects.combat_seconds(60, RATES)))
        # Never above the share of the minute that the 10 s cover, both counted in seconds of combat.
        self.assertLess(item_effects.uptime(effect, RATES),
                        item_effects.combat_seconds(10, RATES) / item_effects.combat_seconds(60, RATES))

    def test_a_known_rate_is_not_called_assumed(self):
        for line, sd in ((LIGHTFORGE, 0.05), (VALOR, 0.05), (DEATHBONE, 0.02)):
            effect, = item_effects.with_known_rate(item_effects.parse(line), None)
            self.assertEqual(item_effects.rate_sd(effect), sd)
            bonus = dict(text=line, stats={}, effects=[effect], pieces=None)
            self.assertTrue(model_modes.set_line_stats(bonus, assumptions={"ITEM_RATES": RATES}))

    def test_an_item_with_the_same_words_keeps_its_own_rate(self):
        effect, = item_effects.with_known_rate(item_effects.parse(LIGHTFORGE.replace("(5) Set", "Equip")), None)
        self.assertEqual(effect["rate_source"], "default")


if __name__ == "__main__":
    unittest.main()
