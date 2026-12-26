"""research/mana_worth.py: where the mana of a route went, and what a mana given to a run is worth."""
from dataclasses import replace
import random
import time
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import fpl_sv
from research import duo_play as duo, mana_worth as worth, solo_play as solo, whole_kills
from test_duo_play import SETUPS
from test_openers import ORDERS
from test_whole_kills import mortal
import test_solo_play as base


@unittest.skipUnless(hasattr(time, "tzset"), "the fixture's clock times need the recording's time zone")
class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.Played.setUpClass.__func__(cls)
        cls.kits, cls.sheet = duo.situations(cls.data, fpl_sv.load_sv(cls.save), cls.consts, SETUPS)
        play = solo.Play((ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND), solo.RETRIBUTION, spare=.4)
        cls.spender = solo.Plan(play, play, drink=0.)

    def test_watching_changes_nothing(self):
        for name in ("solo quest", "duo quest"):
            seen = worth.followed(self.kits[name], self.spender, 3)
            plain = solo.route(self.kits[name], self.spender, 3)
            self.assertEqual([seen[k] for k in ("each", "sitting", "died", "lows")], [plain[k] for k in ("each", "sitting", "died", "lows")])
            self.assertIs(ps.Pull.__name__, "Pull")

    def test_the_mana_of_a_route_adds_up(self):
        seen = worth.followed(self.kits["solo quest"], self.spender, 3)
        top = self.kits["solo quest"].setup.char["MANA"]
        self.assertAlmostEqual((seen["opening"] - seen["ending"]) * top, seen["paid"] - seen["gained"], places=3)

    def test_a_floor_holds_back_and_a_full_bar_never_does(self):
        kit = replace(self.kits["solo quest"], pauses=(), pause=5.)
        poor = worth.followed(kit, self.spender, 3)
        rich = worth.followed(worth.endless(kit), self.spender, 3)
        self.assertGreater(poor["kept"][ps.GROUND], 0)
        self.assertEqual((rich["kept"][ps.GROUND], rich["short"][ps.GROUND]), (0, 0))
        self.assertGreater(rich["casts"][ps.GROUND], poor["casts"][ps.GROUND])
        self.assertLess(rich["seconds"], poor["seconds"])

    def test_seconds_short_of_mana(self):
        kit = self.kits["solo quest"]
        kit = replace(kit, setup=replace(kit.setup, char=dict(kit.setup.char, MP5=0.), spirit_mps=0.,
                                          values=dict(kit.setup.values, SS_REFUND=0., MANA_SPRING=0.)))
        mobs = solo.meet(random.Random(1), [base.ENEMY], 51, 1)
        play = replace(self.spender.one, order=(ps.SHIELD,), spare=0.)
        original, ps.Pull = ps.Pull, worth.watched(play, 1000.)
        try:
            pull, result = solo.fight(kit, play, mobs, 0., kit.setup.char["HP"], {}, 1)
        finally:
            ps.Pull = original
        self.assertAlmostEqual(pull.short[ps.SHIELD], pull.fighting, places=6)
        self.assertGreater(result.seconds, 0)

    def test_every_stat_moves_the_mana(self):
        kit = self.kits["solo quest"]
        kit = replace(kit, pauses=(), pause=15.)
        plain = worth.followed(kit, self.spender, 3)
        for stat, amount in worth.STATS:
            self.assertGreater(worth.followed(worth.fed(kit, self.sheet, stat, amount), self.spender, 3)["paid"], plain["paid"], stat)

    def test_the_report_names_every_arm(self):
        kit = self.kits["duo quest"]
        starts = dict.fromkeys(("alone", "played", "group"), self.spender)
        arms = worth.route_arms(kit, self.sheet, starts)
        rows = {n: dict(against=a, rows=[worth.followed(k, p, s) for s in (1, 2)]) for n, (k, p, a) in list(arms.items())[:4]}
        text = "\n".join(worth.route_lines(dict(scenes=dict(quest=rows))))
        for name in rows:
            self.assertIn(f"| {name} |", text)


class Runs(unittest.TestCase):
    def test_a_gift_reaches_only_its_kind_of_pull_and_stops_at_a_full_bar(self):
        start = mortal(mana=500.).start
        for to, most, wanted in (((whole_kills.ONE,), 2000., 700.), ((whole_kills.ONE,), 600., 600.), ((whole_kills.MANY,), 2000., 500.)):
            self.assertEqual(worth.Gift(mana=200., to=to).begins(whole_kills.ONE, start, most).mana, wanted)

    def test_a_mana_is_worth_what_the_run_gains_for_each_given(self):
        def total(threat):
            return dict(all=dict(threat=threat))
        rows = [dict(pulls=4, kinds={whole_kills.ONE: 1}, played={
            whole_kills.BASE: [total(100.), total(120.)], f"{worth.GIFT:g} mana at every opening": [total(900.), total(920.)],
            f"{worth.GIFT:g} mana at every opening: {whole_kills.ONE}": [total(500.), total(520.)]})]
        self.assertEqual(worth.worth(rows, f"{worth.GIFT:g} mana at every opening", "threat"), (1., 0.))
        self.assertEqual(worth.worth(rows, f"{worth.GIFT:g} mana at every opening: {whole_kills.ONE}", "threat"), (2., 0.))

    def test_every_arm_plays(self):
        run = [mortal(mana=300.), mortal(at=60.)]
        for name, (_, _, rule) in worth.run_arms().items():
            got = whole_kills.play(run, ORDERS, rule, 1, 0, (0., 0.), True, {}, worth.mana_rules.policy)[0]["all"]
            self.assertGreater(got["dealt"], 0, name)

    def test_regeneration_at_a_full_bar_is_lost_in_a_pause(self):
        run = [mortal(mana=500.), mortal(at=120.)]
        most = run[1].setup.char["MANA"]
        # He was full long before the pull and then paid 300 for a buff, so more regeneration gives him nothing.
        run = [replace(run[0], mana_start=500., mana_end=most - 100., seconds=10.),
               replace(run[1], mana_start=most - 300., mana_end=0., between=((119.9, -300.),))]
        gap, = worth.gap_rows(run, (0., 0.))
        scored, filled, through = gap["added"]["MP5"]
        self.assertGreater(scored, 250.)
        self.assertLess(through, 5.)


if __name__ == "__main__":
    unittest.main()
