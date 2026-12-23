"""Touch of the Grave self-hits and self-heals in native event order."""
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from test_party_healer import native
from tools.party_returns import self_returns


def grave(t, kind="SPELL_DAMAGE", actor="Player-1-A"):
    suffix = ["40", "40", "-1", "32", "0", "0", "0", "nil", "nil", "nil"]
    if kind == "SPELL_HEAL":
        suffix = ["55", "0", "10", "5", "nil"]
    return SimpleNamespace(t=t, ev=kind, src=actor, dst=actor, spell_name="Touch of the Grave",
                           spell_id=1260198, sfx=suffix)


class SelfReturns(unittest.TestCase):
    def test_clock_boundary_and_native_order(self):
        hit = grave(101.111)
        for t in (101.111, 101.111001, 101.136):
            heal = grave(t, "SPELL_HEAL")
            self.assertEqual(self_returns(native(hit, heal)), {id(heal): id(hit)})
            self.assertFalse(self_returns(native(heal, hit)))
        for t in (101.110999, 101.136001):
            self.assertFalse(self_returns(native(hit, grave(t, "SPELL_HEAL"))))

    def test_amounts_must_match_after_overheal_and_absorbs(self):
        hit, heal = grave(1), grave(1.014, "SPELL_HEAL")
        self.assertEqual(self_returns(native(hit, heal)), {id(heal): id(hit)})
        for index, value in ((0, "40"), (2, "0"), (3, "0"), (3, "-1"), (0, "bad"), (2, "nan"), (3, "inf")):
            altered = grave(1.014, "SPELL_HEAL")
            altered.sfx[index] = value
            self.assertFalse(self_returns(native(hit, altered)))
        hit.sfx[0] = "0"
        heal.sfx[0] = "15"
        self.assertFalse(self_returns(native(hit, heal)))
        for damaged in (["40"], [], ["bad", "40", "-1"], ["nan", "40", "-1"]):
            hit.sfx = damaged
            self.assertFalse(self_returns(native(hit, grave(1.014, "SPELL_HEAL"))))

    def test_only_direct_self_events_of_one_player(self):
        for index, field, value in ((0, "ev", "SPELL_MISSED"), (1, "ev", "SPELL_PERIODIC_HEAL"),
                                    (0, "spell_name", "Other"), (1, "spell_name", "Other"),
                                    (0, "src", "Creature-1"), (0, "dst", "Creature-1"),
                                    (1, "src", "Player-1-B"), (1, "dst", "Player-1-B")):
            events = [grave(1), grave(1.02, "SPELL_HEAL")]
            setattr(events[index], field, value)
            self.assertFalse(self_returns(native(*events)))
        self.assertFalse(self_returns(native(grave(1), grave(1.02, "SPELL_HEAL", "Player-1-B"))))
        self.assertFalse(self_returns(native(grave(1, actor="Creature-1"), grave(1.02, "SPELL_HEAL", "Creature-1"))))

    def test_ambiguous_hits_and_heals_cannot_be_reused(self):
        a, b = grave(1), grave(1.01)
        x, y = grave(1.02, "SPELL_HEAL"), grave(1.03, "SPELL_HEAL")
        for events in ((a, a, x), (a, x, x), (a, b, x), (b, x, y), (a, b, x, y)):
            self.assertFalse(self_returns(native(*events)))

    def test_separate_actors_and_later_hits_keep_their_own_pairs(self):
        a, b = grave(1), grave(1, actor="Player-1-B")
        x, y = grave(1.02, "SPELL_HEAL"), grave(1.02, "SPELL_HEAL", "Player-1-B")
        c, z = grave(16), grave(16.025, "SPELL_HEAL")
        expected = {id(x): id(a), id(y): id(b), id(z): id(c)}
        self.assertEqual(self_returns(native(a, b, x, y, c, z)), expected)
        other = grave(1.015)
        other.sfx[0] = "39"
        self.assertEqual(self_returns(native(a, b, other, x, y, c, z)), expected)
