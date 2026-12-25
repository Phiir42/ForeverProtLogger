"""research/emergency_visits.py: the visit it plays is the planner's, and each trouble starts from the visit's state."""
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from test_cooldown_planner import HARD, recorded, study
from test_cooldown_spends import SPENDS
from research import cooldown_planner as cp, cooldown_spends as cs, emergency_visits as ev

ps = cs.ps


class Visits(unittest.TestCase):
    def setUp(self):
        self.study = study(recorded(1, *HARD, n=5))
        patched = mock.patch.object(cp, "_study", self.study)
        patched.start()
        self.addCleanup(patched.stop)
        ev._in_trouble.cache_clear()

    def test_without_trouble_it_is_the_planners_visit(self):
        total, branches = ev._visit((0, .2, ps.REACTION, 1))
        theirs = cs.play(self.study.visits[0], self.study.orders, ev.rules(.2), SPENDS, 1)
        self.assertAlmostEqual(total["cost"], sum(o.cost for o in theirs))
        self.assertEqual(total["died"], sum(o.died for o in theirs))
        self.assertEqual(len(branches), len(HARD) * len(ev.TROUBLES))

    def test_added_enemies_arrive_hit_and_leave(self):
        pulls, more = self.study.visits[0].pulls, ev._in_trouble(0)["adds"]
        for before, after in zip(pulls, more, strict=True):
            new = after.encounter.mobs[len(before.encounter.mobs):]
            self.assertEqual(len(new), 2)
            self.assertTrue(all(8 <= m.arrive <= 15 and m.leave - m.arrive == 12 for m in new))
            self.assertEqual(after.encounter.max_seconds, new[0].leave)
        costs = {t.key: [] for t in ev.TROUBLES}
        for k in range(4):
            for _, key, _, cost, _ in ev._visit((0, .2, ps.REACTION, k))[1]:
                costs[key].append(cost)
        self.assertGreater(sum(costs["adds"]), 1.2 * sum(costs["dead"]))

    def test_only_lay_on_hands_moves(self):
        for share in (.4, None):
            mine, base = ({r.name: r for r in ev.rules(s)} for s in (share, .2))
            hands = mine.pop(ps.LAY_ON_HANDS, None)
            base.pop(ps.LAY_ON_HANDS)
            self.assertEqual(mine, base)
            self.assertEqual(hands and hands.limits, share and (share,) * 3)

    def test_an_earlier_cue_is_ready_less_often(self):
        ready = {s: sum(b[4] for k in range(4) for b in ev._visit((0, s, ps.REACTION, k))[1]) for s in (.2, .5, None)}
        self.assertLess(ready[.5], ready[.2])
        self.assertGreaterEqual(ready[None], ready[.2])

    def test_a_kit_changes_only_its_own_cue(self):
        self.assertEqual(ev.rules("installed"), ev.rules(.25))
        for name, changes in ev.KITS.items():
            mine, base = ({r.name: r for r in ev.rules(s)} for s in (name, "installed"))
            self.assertEqual({n for n in mine if mine[n] != base.get(n)}, set(changes), name)

    def test_a_varied_share_follows_the_state_of_the_pull(self):
        rule = {r.name: r for r in ev.rules("hands 30% with 12+")}[ps.LAY_ON_HANDS]
        dead = {r.name: r for r in ev.rules("hands 30% once the healer is dead")}[ps.LAY_ON_HANDS]
        held = {r.name: r for r in ev.rules("Bulwark 40% while hands can't be cast")}[ps.BULWARK]
        cues = ev.Cues(None, (), SPENDS)

        def limit(rule, engaged=5, away=(100., ev.ad.FOREVER), now=0., ready=0.):
            return cues._limit(mock.Mock(engaged=engaged, now=now, healer=mock.Mock(away=away), forbearance_end=50.,
                                         ready={ps.LAY_ON_HANDS: ready}, spells={ps.LAY_ON_HANDS: mock.Mock(family=None)}),
                               rule)
        self.assertEqual([limit(rule, n) for n in (1, 11, 12, 20)], [.25, .25, .3, .3])
        self.assertEqual([limit(dead, now=t) for t in (0., 101.)], [.25, .3])
        self.assertEqual(limit(dead, away=(0., 8.), now=1.), .25)
        self.assertEqual([limit(held, ready=r) for r in (0., 60.)], [.7, .4])

    def test_a_share_can_wait_until_a_spell_and_a_potion_are_both_spent(self):
        rule = {r.name: r for r in ev.rules("hands 30% while Bulwark and the potion can't be used")}[ps.LAY_ON_HANDS]
        key = SPENDS[cs.HEALING_POTION].key

        def limit(bulwark=0., potion=0., left=5, forbearance=0.):
            cues = ev.Cues(None, (), SPENDS, left={cs.HEALING_POTION: left})
            return cues._limit(mock.Mock(engaged=5, now=10., healer=mock.Mock(away=None), forbearance_end=forbearance,
                                         ready={ps.BULWARK: bulwark, key: potion},
                                         spells={ps.BULWARK: mock.Mock(family=None)}), rule)
        self.assertEqual([limit(), limit(bulwark=60.), limit(potion=60.), limit(bulwark=60., potion=60.)], [.25, .25, .25, .3])
        self.assertEqual([limit(bulwark=60., left=0), limit(forbearance=30., potion=60.)], [.3, .3])

    def test_one_cue_can_be_answered_faster_than_the_others(self):
        rules = {r.name: r for r in ev.rules("hands answered after 0.7 s")}
        cues = ev.Cues(None, tuple(rules.values()), SPENDS, reaction=1.5)
        sim = mock.Mock(engaged=5, now=0., health=10., max_hp=100., spells={}, ready={}, healer=mock.Mock(away=None))
        due = {}
        for now in (0., .8, 1.6):
            sim.now = now
            due[now] = [cues._due(sim, n, rules[name]) for n, name in enumerate((ps.LAY_ON_HANDS, ps.BULWARK))]
        self.assertEqual(due, {0.: [False, False], .8: [True, False], 1.6: [True, True]})
        self.assertEqual(cues.reaction, 1.5)

    def test_a_second_heal_comes_beside_the_potion(self):
        spends = {**SPENDS, ev.SECOND.name: ev.SECOND}
        rules = ev.rules("second heal 45%")
        played = cs.play(self.study.visits[0], self.study.orders, rules, spends, 1)
        self.assertIn(ev.SECOND.name, {name for o in played for _, name, _ in o.uses})
        self.assertNotIn(ev.SECOND.name, {r.name for r in ev.rules("installed")})

    def test_the_report_compares_with_the_first_share(self):
        text = "\n".join(ev.report(ev.compare(self.study, (.2, .4), (1.5,)), (.2, .4)))
        self.assertIn("+0.00 ± 0.00", text)
        self.assertEqual(text.count("| 40% |"), 1 + len(ev.TROUBLES))


if __name__ == "__main__":
    unittest.main()
