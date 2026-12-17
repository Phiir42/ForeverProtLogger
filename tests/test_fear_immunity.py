"""Tests of fear immunity and resistance use effects (model/item_effects.py) and the fears an export measures
(pipeline/fpl_logvalues.py): Glimmering Mithril Insignia's line, Mark of Resolution's share, and their value through
the Threat (%) channel of the rate model."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import forever_prot_weights_model as m
from model import effect_text
from model import item_effects as ie

INSIGNIA = "Use: Increases all Resistances by 10 and grants Immunity to Fear for 30 sec. (10 Min Cooldown)"


def rates(**kw):
    return dict(dict(interval=60.0, t_pull=40.0, feared_s=2.0, fear_pulls=0.05, defaults=ie.DEFAULTS), **kw)


class Parse(unittest.TestCase):
    def test_insignia_gives_resistances_and_fear_immunity(self):
        stats, fear = ie.parse(INSIGNIA)
        self.assertEqual((stats["trigger"], stats["cooldown_s"], stats["seconds"]), ("use", 600.0, 30.0))
        self.assertEqual(stats["stats"], {s: 10.0 for s in effect_text.RESISTANCES})
        self.assertEqual((fear["kind"], fear["seconds"], fear["cooldown_s"]), ("fear_immunity", 30.0, 600.0))

    def test_fear_immunity_alone_and_a_reduced_fear_chance(self):
        (alone,) = ie.parse("Use: Grants immunity to Fear for 10 sec. (3 Min Cooldown)")
        self.assertEqual((alone["kind"], alone["seconds"]), ("fear_immunity", 10.0))
        (mark,) = ie.parse("Equip: Reduces the hit chance of Stun and Fear effects against you by 1%.")
        self.assertEqual((mark["kind"], mark["trigger"], mark["share"]), ("fear_immunity", "equip", 0.01))


class Value(unittest.TestCase):
    def test_a_short_cooldown_covers_the_fears_in_its_duration_on_the_pulls_with_a_fear(self):
        (fear,) = ie.parse("Use: Grants immunity to Fear for 30 sec. (3 Min Cooldown)")
        # 5% of pulls have a fear, so a use every 180 s reaches min(1, 60 / 9) = all of them; it covers 30 of 40 s.
        got = ie.equivalents(fear, rates())["Threat (%)"]
        self.assertAlmostEqual(got, 100 * 0.78 * 2.0 * 30 / 40 / 40)
        # Fears in half the pulls: a use reaches 60 / 90 of them.
        self.assertAlmostEqual(ie.equivalents(fear, rates(fear_pulls=0.5))["Threat (%)"], got * 60 / 90)

    def test_no_fears_no_value(self):
        _, fear = ie.parse(INSIGNIA)
        self.assertIn("Threat (%)", ie.equivalents(fear, rates(boss=True)))
        self.assertEqual(ie.equivalents(fear, rates(boss=True, feared_s=0.0)), {})
        self.assertEqual(ie.equivalents(fear, rates(boss=True, fear_pulls=0.0)), {})

    def test_an_equip_share_prevents_that_share_of_the_fears(self):
        (mark,) = ie.parse("Equip: Reduces the hit chance of Stun and Fear effects against you by 1%.")
        self.assertAlmostEqual(ie.equivalents(mark, rates())["Threat (%)"], 100 * 0.78 * 2.0 * 0.01 / 40)

    def test_rates_read_the_fight(self):
        r = ie.rates(dict(FIGHT=dict(FEARED_S=1.5, FEAR_PULLS=0.02)))
        self.assertEqual((r["feared_s"], r["fear_pulls"]), (1.5, 0.02))
        self.assertEqual(ie.rates({})["feared_s"], 0.0)

    def test_kept_threat_has_value_in_the_model(self):
        r = m.model(swaps={"fear": {"Threat (%)": 1.0}, "none": {}})
        self.assertGreater(r["swaps"]["fear"]["value"], 0)
        self.assertAlmostEqual(r["swaps"]["fear"]["survival"], 0)

    def test_fight_defaults_have_no_fears(self):
        self.assertEqual((m.FIGHT["FEARED_S"], m.FIGHT["FEAR_PULLS"]), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()


class LongCooldownUses(unittest.TestCase):
    """Chris, 16 Dec: a long-cooldown trinket use is saved for bosses (item_effects.uses_per_pull)."""

    def test_long_cooldowns_are_ready_on_bosses_and_unused_on_trash(self):
        self.assertAlmostEqual(ie.uses_per_pull(600, 70, True), 0.60)
        self.assertEqual(ie.uses_per_pull(600, 70, False), 0.0)
        self.assertEqual(ie.uses_per_pull(300, 70, False), 0.0)
        self.assertAlmostEqual(ie.uses_per_pull(120, 70, False), 70 / 120)
        self.assertAlmostEqual(ie.uses_per_pull(120, 70, True), 70 / 120)
        self.assertEqual(ie.uses_per_pull(0, 70, True), 0.0)

    def test_boss_readiness_falls_with_the_cooldown(self):
        self.assertAlmostEqual(ie.boss_ready(300), 0.77)
        self.assertAlmostEqual(ie.boss_ready(390), (0.77 + 0.64) / 2)
        self.assertEqual(ie.boss_ready(7200), ie.BOSS_READY[-1][1])
        shares = [ie.boss_ready(cd) for cd, _ in ie.BOSS_READY]
        self.assertEqual(shares, sorted(shares, reverse=True))

    def test_insignia_on_a_boss_and_on_trash(self):
        stats, fear = ie.parse(INSIGNIA)
        boss = rates(boss=True)
        ready = ie.boss_ready(stats["cooldown_s"])
        self.assertAlmostEqual(ie.uptime(stats, boss), ready * 30 / 40)
        self.assertAlmostEqual(ie.equivalents(fear, boss)["Threat (%)"], 100 * 0.78 * 2.0 * ready * 30 / 40 / 40)
        trash = rates(boss=False)
        self.assertEqual(ie.uptime(stats, trash), 0.0)
        self.assertEqual(ie.equivalents(fear, trash), {})

    def test_satchel_counts_per_boss_pull(self):
        from model import model_modes as mm
        satchel = dict(name="Satchel", use_effect=dict(cooldown_s=600, heal=80, mana=188))
        boss = mm.use_effect_stats(satchel, dict(PULL_INTERVAL=70.0, BOSS_PROFILE=1.0))
        self.assertEqual((round(boss["Use healing per pull"], 6), round(boss["Use mana per pull"], 6)),
                         (round(80 * 0.60, 6), round(188 * 0.60, 6)))
        self.assertEqual(mm.use_effect_stats(satchel, dict(PULL_INTERVAL=70.0, BOSS_PROFILE=0.0)),
                         {"Use healing per pull": 0.0, "Use mana per pull": 0.0})
        self.assertIn("saved for bosses", mm.use_effect_text(satchel, dict(PULL_INTERVAL=70.0)))
        self.assertIn("ready for 60% of boss pulls",
                      mm.use_effect_text(satchel, dict(PULL_INTERVAL=70.0, BOSS_PROFILE=1.0)))
