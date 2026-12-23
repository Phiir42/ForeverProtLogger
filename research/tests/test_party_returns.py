"""Touch of the Grave self-heals following self-hits and enemy hits."""
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from test_party_healer import native
from research.party_returns import grave_returns


def grave(t, kind="SPELL_DAMAGE", actor="Player-1-A"):
    suffix = ["40", "40", "-1", "32", "0", "0", "0", "nil", "nil", "nil"]
    if kind == "SPELL_HEAL":
        suffix = ["55", "0", "10", "5", "nil"]
    return SimpleNamespace(t=t, ev=kind, src=actor, dst=actor, spell_name="Touch of the Grave",
                           spell_id=1260198, dst_flags="0x511", sfx=suffix)


def strike(t):
    result = grave(t)
    result.dst = "Creature-1"
    result.dst_flags = "0xa48"
    result.sfx[0] = "36"
    return result


class SelfReturns(unittest.TestCase):
    def test_passive_heal_needs_paired_healer_damage(self):
        hit, paired = strike(0), grave(0, "SPELL_HEAL")
        other = grave(0, "SPELL_HEAL", actor="Player-1-B")
        external = grave(0, "SPELL_HEAL")
        external.dst = other.src
        events = native(hit, paired, other, grave(1, "SPELL_HEAL"), external)
        self.assertEqual(grave_returns(events), {id(paired): id(hit)})

    def test_matching_spell_id_is_required_on_both_hits_and_heals(self):
        for hit in (grave(1), strike(1)):
            for spell in (0, None, 17):
                heal = grave(1.014, "SPELL_HEAL")
                heal.spell_id = spell
                self.assertFalse(grave_returns(native(hit, heal)))
            hit.spell_id = None
            heal.spell_id = None
            self.assertFalse(grave_returns(native(hit, heal)))

    def test_clock_boundary_and_native_order(self):
        hit = grave(101.111)
        for t in (101.111, 101.111001, 101.136):
            heal = grave(t, "SPELL_HEAL")
            self.assertEqual(grave_returns(native(hit, heal)), {id(heal): id(hit)})
            self.assertFalse(grave_returns(native(heal, hit)))
        for t in (101.110999, 101.136001):
            self.assertFalse(grave_returns(native(hit, grave(t, "SPELL_HEAL"))))

    def test_amounts_must_match_after_overheal_and_absorbs(self):
        hit, heal = grave(1), grave(1.014, "SPELL_HEAL")
        self.assertEqual(grave_returns(native(hit, heal)), {id(heal): id(hit)})
        for index, value in ((0, "40"), (2, "0"), (3, "0"), (3, "-1"), (0, "bad"), (2, "nan"), (3, "inf")):
            altered = grave(1.014, "SPELL_HEAL")
            altered.sfx[index] = value
            self.assertFalse(grave_returns(native(hit, altered)))
        hit.sfx[0] = "0"
        heal.sfx[0] = "15"
        self.assertFalse(grave_returns(native(hit, heal)))
        for damaged in (["40"], [], ["bad", "40", "-1"], ["nan", "40", "-1"]):
            hit.sfx = damaged
            self.assertFalse(grave_returns(native(hit, grave(1.014, "SPELL_HEAL"))))

    def test_only_direct_self_events_of_one_player(self):
        for index, field, value in ((0, "ev", "SPELL_MISSED"), (1, "ev", "SPELL_PERIODIC_HEAL"),
                                    (0, "spell_name", "Other"), (1, "spell_name", "Other"),
                                    (0, "src", "Creature-1"), (0, "dst", "Creature-1"),
                                    (1, "src", "Player-1-B"), (1, "dst", "Player-1-B")):
            events = [grave(1), grave(1.02, "SPELL_HEAL")]
            setattr(events[index], field, value)
            self.assertFalse(grave_returns(native(*events)))
        self.assertFalse(grave_returns(native(grave(1), grave(1.02, "SPELL_HEAL", "Player-1-B"))))
        self.assertFalse(grave_returns(native(grave(1, actor="Creature-1"), grave(1.02, "SPELL_HEAL", "Creature-1"))))

    def test_ambiguous_hits_and_heals_cannot_be_reused(self):
        a, b = grave(1), grave(1.01)
        x, y = grave(1.02, "SPELL_HEAL"), grave(1.03, "SPELL_HEAL")
        for events in ((a, a, x), (a, x, x), (a, b, x), (b, x, y), (a, b, x, y)):
            self.assertFalse(grave_returns(native(*events)))

    def test_separate_actors_and_later_hits_keep_their_own_pairs(self):
        a, b = grave(1), grave(1, actor="Player-1-B")
        x, y = grave(1.02, "SPELL_HEAL"), grave(1.02, "SPELL_HEAL", "Player-1-B")
        c, z = grave(16), grave(16.025, "SPELL_HEAL")
        expected = {id(x): id(a), id(y): id(b), id(z): id(c)}
        self.assertEqual(grave_returns(native(a, b, x, y, c, z)), expected)
        other = grave(1.015)
        other.sfx[0] = "39"
        self.assertEqual(grave_returns(native(a, b, other, x, y, c, z)), expected)


class EnemyReturns(unittest.TestCase):
    def test_exact_time_in_either_order_or_delayed_healing_in_native_order(self):
        hit, heal = strike(10), grave(10, "SPELL_HEAL")
        expected = {id(heal): id(hit)}
        self.assertEqual(grave_returns(native(hit, heal)), expected)
        self.assertEqual(grave_returns(native(heal, hit)), expected)
        heal.t += .025
        self.assertEqual(grave_returns(native(hit, heal)), expected)
        self.assertFalse(grave_returns(native(heal, hit)))
        heal.t += .000001
        self.assertFalse(grave_returns(native(hit, heal)))

    def test_equal_damage_and_full_overhealing_can_both_return_health(self):
        hit, heal = strike(10), grave(10.01, "SPELL_HEAL")
        hit.sfx[0] = "40"
        expected = {id(heal): id(hit)}
        self.assertEqual(grave_returns(native(hit, heal)), expected)
        heal.sfx[2] = "50"
        self.assertEqual(grave_returns(native(hit, heal)), expected)
        self.assertFalse(grave_returns(native(grave(10), heal)))
        heal.sfx[0] = "0"
        self.assertFalse(grave_returns(native(hit, heal)))

    def test_both_kinds_of_hit_compete_for_one_return(self):
        hit, heal = strike(3), grave(3.01, "SPELL_HEAL")
        self.assertFalse(grave_returns(native(hit, grave(3.002), heal)))
        self.assertFalse(grave_returns(native(hit, strike(3.002), heal)))
        self.assertFalse(grave_returns(native(hit, heal, grave(3.02, "SPELL_HEAL"))))
        other = grave(3.002)
        other.spell_id = 17
        self.assertEqual(grave_returns(native(hit, other, heal)), {id(heal): id(hit)})

    def test_hit_must_damage_a_hostile_npc_and_heal_the_caster(self):
        for index, field, value in ((0, "dst_flags", "0x10"), (0, "dst", "Player-1-B"),
                                    (0, "spell_name", "Other"), (1, "dst", "Player-1-B"),
                                    (1, "spell_name", "Other"), (1, "src", "Player-1-B")):
            events = [strike(10), grave(10.01, "SPELL_HEAL")]
            setattr(events[index], field, value)
            self.assertFalse(grave_returns(native(*events)))
        hit = strike(10)
        hit.sfx[0] = "0"
        self.assertFalse(grave_returns(native(hit, grave(10.01, "SPELL_HEAL"))))
