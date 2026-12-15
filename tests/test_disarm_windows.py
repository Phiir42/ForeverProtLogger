"""Holy Strike requires a weapon. A Disarm does not incapacitate the player."""
import unittest

import checkout_paths  # noqa: F401
import rotation_conditions as rc
import rotation_report as rr
from test_rotation_conditions import CONSTS, HOSTILE, SNAPSHOT, aura, mana


def disarm(t, event="applied", source=HOSTILE, spell_id=8379, **kwargs):
    return aura("Disarm", spell_id, t, event, source=source, kind="DEBUFF", **kwargs)


def prepare(events, *, carry=(), contact=0, casts=(), consts=CONSTS):
    saved = dict(index=1, log="test", length=10, start_mana=1)
    trace = dict(length=10, carry_in=dict(auras=carry, cooldowns={}, last_casts={}, last_spend=None,
                                          last_mana_gains={}, gcd=0),
                 aura_events=events, before=[], casts=[dict(t=t, name=rr.STRIKE) for t in casts],
                 incoming=[dict(t=3)], melee=[] if contact is None else [dict(t=contact, event="SWING_DAMAGE")],
                 targets={HOSTILE: dict(first=0, last=10, death=None, health=[])},
                 pre_pull_mana=None, mana_readings=[mana(0, 1000, 0)], mana_changes=[])
    cond = rc.conditions(trace, saved, {}, SNAPSHOT, consts)
    spells = {name: dict(mana_cost=10, cooldown=10, gcd=1.5) for name in (rr.STRIKE, rr.SHIELD)}
    fields = dict(max_mana=1000, base_threat_per_second=5, shield_threat_per_proc=10)
    evidence = dict(conditional_block=.5, base_block=.1, refund_fraction=.04)
    return rr.prepare(saved, trace, fields, {rr.STRIKE: (100, 0)}, evidence, spells, cond, SNAPSHOT, [], 0)


class DisarmWindows(unittest.TestCase):
    def test_strike_still_requires_evidence_of_melee_contact(self):
        self.assertNotIn(rr.STRIKE, prepare([], contact=None).rules.actions)
        p = prepare([], contact=None, casts=[3])
        self.assertEqual(p.rules.actions[rr.STRIKE].legal_windows, ((3, 10.001),))
        self.assertEqual(prepare([], contact=10).rules.actions[rr.STRIKE].legal_windows, ((10, 10.001),))

    def test_disarm_names_follow_the_native_parser_configuration(self):
        consts = dict(CONSTS, names=dict(CONSTS["names"], disarm_auras=["Other disarm"]))
        p = prepare([disarm(1), dict(disarm(2, duration=2), name="Other disarm")], consts=consts)
        self.assertEqual(p.rules.actions[rr.STRIKE].legal_windows, ((0, 2), (4, 10.001)))

    def test_only_holy_strike_is_blocked_until_removal(self):
        p = prepare([disarm(2), disarm(4, "removed")])
        self.assertEqual(p.fight["blocked_windows"], [])
        self.assertEqual(p.fight["shield_opportunities"], [(3, .5)])
        for time, name, ok in [(1.999, rr.STRIKE, True), (2, rr.STRIKE, False),
                               (3.999, rr.STRIKE, False), (4, rr.STRIKE, True), (2, rr.SHIELD, True)]:
            with self.subTest(time=time, name=name):
                result = rr.replay(p.rules, p.duration, p.mana, [(time, name)], **p.fight)
                self.assertEqual(not result.issues, ok)

    def test_contact_refresh_and_overlapping_sources(self):
        events = [disarm(1), disarm(2, "refresh"), disarm(3, source="Other", spell_id=6713),
                  disarm(4, "removed"), disarm(5, "removed", source="Other", spell_id=6713),
                  disarm(7)]
        p = prepare(events, contact=2.5)
        self.assertEqual(p.rules.actions[rr.STRIKE].legal_windows, ((5, 7),))
        for run in [rr.run_priority(p.rules, p.duration, p.mana, [rr.STRIKE], **p.fight),
                    rr.optimize(p.rules, p.duration, p.mana, **p.fight)]:
            times = [t for t, name in run.casts if name == rr.STRIKE]
            self.assertTrue(times and all(5 <= t < 7 for t in times))

    def test_carry_in_and_hard_lock_remain_separate(self):
        p = prepare([aura("Hex", 11641, 5, "applied", source=HOSTILE, kind="DEBUFF", duration=1)],
                    carry=[disarm(-1, remaining=3.25)])
        self.assertEqual(p.fight["blocked_windows"], [(5, 6)])
        result = rr.run_priority(p.rules, p.duration, p.mana, [rr.STRIKE], **p.fight)
        self.assertEqual(result.casts, ((3.25, rr.STRIKE),))

    def test_full_disarm_cannot_become_an_unrestricted_action(self):
        p = prepare([], carry=[disarm(-1, remaining=None)], casts=[2])
        self.assertEqual(p.actual.issues, ((2, rr.STRIKE, "outside eligibility window"),))
        result = rr.optimize(p.rules, p.duration, p.mana, incumbent=p.actual, **p.fight)
        self.assertNotIn(rr.STRIKE, [name for _, name in result.casts])
        self.assertGreaterEqual(result.threat, 50)

    def test_unrelated_auras_do_not_unlock_early_or_block_later_strikes(self):
        p = prepare([dict(disarm(0, source="Other"), target="Ally"), dict(disarm(1, source="Third"), kind="BUFF"),
                     disarm(1.5), disarm(2, "removed")], contact=3)
        result = rr.run_priority(p.rules, p.duration, p.mana, [rr.STRIKE], **p.fight)
        self.assertEqual(result.casts, ((3, rr.STRIKE),))
