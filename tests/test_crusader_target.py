"""Judgement of the Crusader expires on its target, including in mixed pulls."""
import unittest

import checkout_paths  # noqa: F401
import rotation_report as rr
from rotation_search import Action, RotationRules, optimize, replay


DEBUFF = "Judgement of the Crusader"


def enemy(first=0, last=10, death=None):
    return dict(first=first, last=last, death=death, health=[])


def settings(targets, *, casts=(), events=(), swings=(), carried=None):
    auras = [dict(name=rr.CRUSADER, remaining=30)]
    if carried:
        auras.append(dict(name=DEBUFF, target=carried, remaining=30))
    trace = dict(length=10, targets=targets, incoming=[], mana_changes=[],
                 carry_in=dict(last_casts={}, cooldowns={}, gcd=0, last_spend=None, auras=auras),
                 casts=[dict(t=t, name=name, target=guid) for t, name, guid in casts],
                 aura_events=[dict(t=t, name=DEBUFF, target=guid, event=kind) for t, guid, kind in events],
                 melee=[dict(t=t, target=guid, event="SWING_DAMAGE") for t, guid in swings])
    return rr.opening(trace, 0)[0]


def rules(**kwargs):
    actions = {rr.JUDGE: Action(0, gcd=False), rr.SWIFT: Action(0, gcd=False),
               rr.FURY: Action(0), rr.STRIKE: Action(0, threat=1, crusader_threat=10, gcd=False),
               rr.GROUND: Action(0)}
    return RotationRules(100, actions, **kwargs)


class CrusaderTarget(unittest.TestCase):
    def test_only_the_judged_target_death_ends_the_bonus(self):
        targets = {"A": enemy(death=3), "B": enemy(death=8)}
        for target, expected in (("A", 13), ("B", 23)):
            with self.subTest(target=target):
                fight = settings(targets, casts=[(1, rr.JUDGE, target)])
                result = replay(rules(), 10, 100, [(1, rr.JUDGE), (2, rr.STRIKE),
                                                   (4, rr.STRIKE), (8, rr.STRIKE)], **fight)
                self.assertFalse(result.issues)
                self.assertEqual(result.threat, expected)

    def test_removal_stops_fury_and_prevention_at_the_observed_time(self):
        fight = settings({"A": enemy(death=7), "B": enemy()}, casts=[(1, rr.JUDGE, "A")],
                         events=[(1, "A", "applied"), (2, "B", "removed"), (3.038, "A", "removed")])
        r = rules(crusader_fury_threat_per_second=10, crusader_fury_prevention_per_second=2)
        result = replay(r, 10, 100, [(1, rr.JUDGE), (1, rr.FURY)], **fight)
        self.assertAlmostEqual(result.threat, 20.38)
        self.assertAlmostEqual(result.prevented, 4.076)

    def test_hidden_cast_target_uses_matching_aura_and_ground_ticks_stop_at_removal(self):
        fight = settings({"A": enemy(), "B": enemy()}, casts=[(0, rr.SWIFT, None)],
                         events=[(.01, "B", "applied"), (3, "B", "removed")])
        r = rules(consecration_crusader_threat_per_tick=7)
        result = replay(r, 10, 100, [(0, rr.SWIFT), (0, rr.GROUND)], **fight)
        self.assertEqual(result.threat, 14)

    def test_carried_debuff_and_melee_refresh_cannot_extend_past_removal(self):
        fight = settings({"A": enemy()}, carried="A", events=[(4, "A", "removed")], swings=[(3, "A")])
        result = replay(rules(), 10, 100, [(3, rr.STRIKE), (4, rr.STRIKE)], **fight)
        self.assertEqual(result.threat, 12)

    def test_ambiguous_target_cannot_outlast_a_possible_recipient(self):
        targets = {"A": enemy(), "B": enemy(death=7), "C": enemy(first=2, death=2.5)}
        fight = settings(targets, casts=[(1, rr.JUDGE, None)], events=[(4, "A", "removed")])
        result = replay(rules(), 10, 100, [(1, rr.JUDGE), (3, rr.STRIKE), (5, rr.STRIKE)], **fight)
        self.assertEqual(result.threat, 12)

    def test_rejudging_the_same_target_uses_the_new_removal_time(self):
        fight = settings({"A": enemy(), "B": enemy()}, casts=[(1, rr.JUDGE, "A"), (5, rr.SWIFT, "A")],
                         events=[(1, "A", "applied"), (3, "A", "removed"),
                                 (5, "A", "applied"), (7, "A", "removed")])
        result = replay(rules(), 10, 100, [(1, rr.JUDGE), (2, rr.STRIKE), (4, rr.STRIKE),
                                           (5, rr.SWIFT), (6, rr.STRIKE), (8, rr.STRIKE)], **fight)
        self.assertEqual(result.threat, 24)

    def test_later_hypothetical_judgement_does_not_inherit_a_recorded_removal(self):
        fight = settings({"A": enemy()}, casts=[(1, rr.JUDGE, "A")],
                         events=[(1, "A", "applied"), (3, "A", "removed")])
        result = replay(rules(), 10, 100, [(4, rr.JUDGE), (6, rr.STRIKE)], **fight)
        self.assertEqual(result.threat, 11)

    def test_a_later_hypothetical_judgement_can_apply_to_a_new_enemy(self):
        fight = settings({"A": enemy(last=3), "B": enemy(first=4)}, casts=[(1, rr.JUDGE, "A")],
                         events=[(1, "A", "applied"), (2, "A", "removed")])
        result = replay(rules(), 10, 100, [(1, rr.JUDGE), (4, rr.STRIKE),
                                           (5, rr.SWIFT), (6, rr.STRIKE)], **fight)
        self.assertEqual(result.threat, 12)

    def test_unrecorded_judgement_ends_with_last_contact_and_search_can_reapply(self):
        fight = settings({"A": enemy(last=2), "B": enemy(first=3)})
        r = RotationRules(100, {rr.JUDGE: Action(0, cooldown=3, gcd=False),
                                rr.STRIKE: Action(0, cooldown=1, crusader_threat=10, requires_target=True)})
        result = replay(r, 10, 100, [(.5, rr.JUDGE), (2, rr.STRIKE), (4, rr.STRIKE)], **fight)
        self.assertEqual(result.threat, 10)
        best = optimize(r, 10, 100, step=1, beam_width=32, **fight)
        self.assertGreaterEqual(sum(name == rr.JUDGE for _, name in best.casts), 2)
        self.assertGreater(best.threat, 30)

    def test_unobserved_theory_fight_keeps_ordinary_duration_and_refresh(self):
        r = rules(crusader_debuff_duration=2)
        result = replay(r, 10, 100, [(0, rr.JUDGE), (3, rr.STRIKE), (4, rr.STRIKE)],
                        initial_seal=rr.CRUSADER, crusader_refresh_times=[1.5])
        self.assertEqual(result.threat, 12)
