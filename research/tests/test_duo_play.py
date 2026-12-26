"""research/duo_play.py and the partner of research/solo_play.py: the priest's damage, heals and mana."""
from dataclasses import replace
import random
import time
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import fpl_sv
from research import duo_play as duo, solo_play as solo
import test_solo_play as base

PRIEST = dict(mana=4000., dps=90., cleave=20., damage_per_mana=3., wand_dps=50., first_damage_s=2.,
              regen_per_s_between=15., regen_per_s_fighting=5., drink_per_s=80., drinks_under_share=.3, hits_per_s=.5,
              healer=dict(heal_mana=.09, size=[.2, .3]))
DEMON = dict(base.ENEMY, name="Felhound", type="Demon")
SETUPS = dict(enemies=dict(ordinary=[base.ENEMY], elite=[dict(base.ENEMY, hp=9000.)], demon=[DEMON]), priests=dict(duo=PRIEST),
              pauses=dict(solo=[20., 40.], duo=[10., 30.]), enemies_per_fight=dict(solo={"1": 3, "2": 1}, duo={"1": 1, "3+": 1}))


@unittest.skipUnless(hasattr(time, "tzset"), "the fixture's clock times need the recording's time zone")
class Played(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.Played.setUpClass.__func__(cls)
        cls.kits, _ = duo.situations(cls.data, fpl_sv.load_sv(cls.save), cls.consts, SETUPS)

    def fight(self, kit, mana=None, play=None, seed=1):
        mobs = solo.meet(random.Random(seed), [base.ENEMY], 51, 2)
        return solo.fight(kit, play or self.plan.pack, mobs, 2000., kit.setup.char["HP"], {}, seed, mana)

    def test_the_priest_shortens_a_fight(self):
        kit = self.kits["duo quest"]
        self.assertLess(self.fight(kit)[1].seconds, self.fight(replace(kit, partner=None))[1].seconds)

    def test_healing_takes_time_from_attacking(self):
        kit = self.kits["duo quest"]
        busy = replace(kit, partner=replace(kit.partner, healer=replace(kit.partner.healer, start_deficit=(.05,))))
        mana = kit.partner.mana
        self.assertGreater(solo.helped(busy.partner, *self.fight(busy), mana)[1], 0)
        self.assertGreater(self.fight(busy)[1].seconds, self.fight(kit)[1].seconds)

    def test_a_priest_without_mana_uses_the_wand_and_cannot_heal(self):
        kit = self.kits["duo quest"]
        pull, _ = self.fight(kit, 0.)
        self.assertIsNone(pull.healer)
        self.assertEqual(pull.enc.group_dps, PRIEST["wand_dps"])

    def test_damage_costs_mana(self):
        partner = replace(self.kits["duo quest"].partner, active=0.)
        pull, result = self.fight(replace(self.kits["duo quest"], partner=partner))
        dealt = sum(m.hp for m in pull.enc.mobs) - sum(result.damage_by_source.values())
        self.assertAlmostEqual(solo.helped(partner, pull, result, 4000.)[0],
                               4000. - dealt / 3 - result.healing["healer_mana"] * 4000.)

    def test_the_pair_sits_until_both_are_full(self):
        kit = replace(self.kits["duo quest"], pauses=(0.,))
        kit = replace(kit, partner=replace(kit.partner, regen=0., active=0., price=1.))
        found = solo.route(kit, replace(self.plan, drink=0., eat=0.), 3)
        self.assertGreater(found["sitting"], 0)
        self.assertGreater(min(s[2] for s in found["starts"]), kit.partner.sits * kit.partner.mana)

    def test_every_plan_meets_the_same_pauses_and_enemies(self):
        kit = self.kits["duo quest"]
        found = [solo.route(kit, replace(self.plan, drink=x), 3) for x in (0., .9)]
        self.assertEqual(*(r["paused"] for r in found))
        self.assertEqual(*(len(r["one"]) for r in found))

    def test_an_item_and_the_priest_share_the_kill(self):
        kit = self.kits["duo quest"]
        mobs = solo.meet(random.Random(1), [base.ENEMY], 51, 2)
        plain = solo.fight(kit, self.plan.pack, mobs, 2000., 4000., {}, 1)[1]
        cloud = solo._with_use(mobs, solo.Use("Cloud", 600., 1400., 20., 4))
        used = solo.fight(kit, self.plan.pack, cloud, 2000., 4000., {}, 1)[1]
        self.assertEqual(len(used.deaths), 2)
        self.assertLess(used.seconds, plain.seconds)

    def test_enemies_fought_in_turn_pause_once(self):
        kit = replace(self.kits["duo quest"], pauses=(), pause=60., size=1, apart=3, gather=5.)
        self.assertAlmostEqual(solo.route(kit, self.plan, 3)["paused"], (5. + 5. + 60.) / 3)

    def test_wisdom_on_the_priest_saves_mana(self):
        kit = replace(self.kits["duo quest"], pauses=(0.,))
        less, more = (sum(solo.route(kit, replace(self.plan, gift=g), 3)["partners"]) for g in (solo.KINGS, solo.WISDOM))
        self.assertGreater(more, less)

    def test_only_demons_let_you_cast_exorcism(self):
        spell = ps.Spell(cost=1., cooldown=15., holy_range=(400., 400.))
        play = solo.Play((ps.EXORCISM,), solo.RETRIBUTION, opener=ps.FURY)
        for enemy, cast in ((base.ENEMY, False), (DEMON, True)):
            kit = self.kits["solo quest"]
            kit = replace(kit, setup=replace(kit.setup, spells={**kit.setup.spells, ps.EXORCISM: spell}))
            pull, _ = solo.fight(kit, play, solo.meet(random.Random(1), [enemy], 51, 1), 2000., 4000., {}, 1)
            self.assertEqual(ps.EXORCISM in [name for _, name, *_ in pull.casts], cast)

    def test_a_row_reports_the_reserve_with_and_without_the_priest(self):
        kit = replace(self.kits["duo quest"], enemies=(dict(base.ENEMY, raw=400.),))
        with base.mock.patch.multiple(solo, CHAINS=2, FIGHTS=3, STRESSED=20, SAMPLED=1), solo.Trials() as trials:
            found = duo.row(trials, "x", kit, self.plan)
        self.assertLessEqual(found["absent"][0], found["stressed"][0])
        self.assertGreater(found["an_hour"], 0)


if __name__ == "__main__":
    unittest.main()
