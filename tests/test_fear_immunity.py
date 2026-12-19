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
    """A long-cooldown use follows the whole-run rule (item_effects.USE_POLICY, Chris 19 Dec: saving it for bosses is
    a habit to test, not a constraint)."""

    def test_long_cooldowns_follow_the_measured_rule_by_band(self):
        self.assertAlmostEqual(ie.uses_per_pull(600, 70, True, kind="area"), 0.184)
        self.assertAlmostEqual(ie.uses_per_pull(600, 70, False, kind="area", n_mobs=6), 0.196)
        self.assertEqual(ie.uses_per_pull(600, 70, False, kind="area", n_mobs=1), 0.0)
        self.assertAlmostEqual(ie.uses_per_pull(450, 70, False, kind="target", n_mobs=3), (0.202 + 0.128) / 2)
        self.assertAlmostEqual(ie.uses_per_pull(7200, 70, True, kind="defensive"), 0.013)
        self.assertAlmostEqual(ie.uses_per_pull(120, 70, False), 70 / 120)
        self.assertAlmostEqual(ie.uses_per_pull(120, 70, True), 70 / 120)
        self.assertEqual(ie.uses_per_pull(0, 70, True), 0.0)

    def test_bands_and_kinds(self):
        self.assertEqual([ie.use_band(False, n) for n in (1, 2, 4, 5, 9)], ["1", "2-4", "2-4", "5+", "5+"])
        self.assertEqual(ie.use_band(True, 7), "boss")
        stats, fear = ie.parse(INSIGNIA)
        self.assertEqual((ie.use_kind(stats), ie.use_kind(fear)), ("defensive", "defensive"))
        (cloud,) = ie.parse("Use: Creates a cloud of poison in a 0 yard radius around the caster. Enemies inside the "
                            "cloud suffer 140 Nature damage every 2 sec.  Deals 2 times as much damage to Trolls.  "
                            "Lasts for 20 sec. (10 Min Cooldown)")
        self.assertEqual(ie.use_kind(cloud), "area")
        self.assertEqual(ie.use_kind(dict(kind="stats", stats={"Attack Power": 100})), "target")

    def test_the_profile_band_wins_over_the_attacker_count(self):
        # The 5+ attackers profile carries a mean of about 4 attackers on you at once (n_mobs 4.0 in the 12-19
        # table), so the band comes from the profile's label (USE_BAND), not from rounding n_mobs.
        self.assertEqual(ie.use_band(False, 4, "5+"), "5+")
        self.assertEqual(ie.use_band(True, 4, "5+"), "boss")
        self.assertAlmostEqual(ie.uses_per_pull(600, 70, False, kind="area", n_mobs=4, band="5+"), 0.196)
        stats, _ = ie.parse(INSIGNIA)
        r = rates(boss=False, n_mobs=4, use_band="5+")
        self.assertAlmostEqual(ie.uptime(stats, r), ie.policy_uses(600, "defensive", "5+") * 30 / 40)
        inputs = dict(CHAR={}, FIGHT=dict(N_MOBS=4), TALENTS={}, ASSUMPTIONS=dict(USE_BAND="5+"))
        self.assertEqual(ie.rates(inputs)["use_band"], "5+")

    def test_rows_fall_with_the_cooldown_on_bosses(self):
        for kind, rows in ie.USE_POLICY.items():
            boss = [r[0] for _, r in rows]
            self.assertEqual(boss, sorted(boss, reverse=True), kind)

    def test_insignia_on_a_boss_and_on_a_big_pack(self):
        stats, fear = ie.parse(INSIGNIA)
        for kw, band in ((dict(boss=True), "boss"), (dict(boss=False, n_mobs=6), "5+")):
            r = rates(**kw)
            used = ie.policy_uses(600, "defensive", band)
            self.assertAlmostEqual(ie.uptime(stats, r), used * 30 / 40)
            self.assertAlmostEqual(ie.equivalents(fear, r)["Threat (%)"], 100 * 0.78 * 2.0 * used * 30 / 40 / 40)
        single = rates(boss=False, n_mobs=1)
        self.assertEqual(ie.uptime(stats, single), 0.0)
        self.assertEqual(ie.equivalents(fear, single), {})

    def test_satchel_counts_by_band(self):
        from model import model_modes as mm
        satchel = dict(name="Satchel", use_effect=dict(cooldown_s=600, heal=80, mana=188))
        boss = mm.use_effect_stats(satchel, dict(PULL_INTERVAL=70.0, BOSS_PROFILE=1.0))
        used = ie.policy_uses(600, "defensive", "boss")
        self.assertEqual((round(boss["Use healing per pull"], 6), round(boss["Use mana per pull"], 6)),
                         (round(80 * used, 6), round(188 * used, 6)))
        self.assertIn("used on 3% of these pulls by the whole-run rule",
                      mm.use_effect_text(satchel, dict(PULL_INTERVAL=70.0, BOSS_PROFILE=1.0)))
