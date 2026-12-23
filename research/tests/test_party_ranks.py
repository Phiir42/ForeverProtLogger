"""Synthetic evidence for cheaper direct heals in the party replay."""
import unittest

import checkout_paths  # noqa: F401
from pipeline import combatlog_lines as log
from test_party_healer import native, row
from research.party_ranks import Direct, choose, options


def heal(name="Heal", cost=15):
    began = row(10.111, "SPELL_CAST_START", dst="0000000000000000", name=name, cost=None)
    paid = row(12.123, name=name, dst="tank", cost=cost)
    effect = row(12.123, "SPELL_HEAL", name=name, dst="tank", cost=None)
    effect.sfx = ["62", "0", "28", "2", "nil"]
    return began, paid, effect


def ranks(*events):
    return options(native(*events), "healer", 10, 100)


class DirectRanks(unittest.TestCase):
    def test_same_time_heal_in_either_order_includes_overheal_and_excludes_absorbed(self):
        for name in ("Heal", "Greater Heal", "Lesser Heal", "Flash Heal"):
            with self.subTest(name=name):
                began, paid, effect = heal(name)
                expected = (Direct(2.123, 15, 60, 2.012),)
                self.assertEqual(ranks(began, paid, effect), expected)
                self.assertEqual(ranks(began, effect, paid), expected)
                self.assertEqual(ranks(began, row(11, src="another"), paid, effect), expected)

    def test_success_needs_one_matching_direct_heal_and_start(self):
        for index, field, value in ((0, "src", "another"), (0, "spell_name", "Flash Heal"),
                                    (0, "spell_id", 2), (0, "dst", "mage"), (0, "t", 12.123),
                                    (1, "src", "another"), (1, "spell_id", None),
                                    (2, "ev", "SPELL_PERIODIC_HEAL"), (2, "src", "another"),
                                    (2, "spell_name", "Greater Heal"), (2, "spell_id", 2),
                                    (2, "dst", "mage"), (2, "t", 12.123001)):
            with self.subTest(index=index, field=field, value=value):
                events = heal()
                setattr(events[index], field, value)
                self.assertFalse(ranks(*events))
        began, paid, effect = heal()
        self.assertFalse(ranks(paid, effect))
        self.assertFalse(ranks(began, paid))
        self.assertFalse(ranks(began, paid, paid, effect))
        self.assertFalse(ranks(began, paid, effect, effect))
        other = heal()[2]
        other.dst = "mage"
        self.assertFalse(ranks(began, paid, effect, other))
        other.src = "another"
        self.assertEqual(ranks(began, paid, effect, other), ranks(began, paid, effect))
        paid.dst = effect.dst = "0000000000000000"
        self.assertFalse(ranks(began, paid, effect))

    def test_no_inference_from_stale_superseded_or_failed_attempts(self):
        began, paid, effect = heal()
        for between in (row(11, "SPELL_CAST_FAILED"), row(11, "SPELL_CAST_START", spell=2),
                        row(11, "SPELL_INTERRUPT", src="enemy", dst="healer"), row(11)):
            with self.subTest(event=between.ev):
                self.assertFalse(ranks(began, between, paid, effect))
        paid.t = effect.t = 15
        self.assertFalse(ranks(began, paid, effect))

    def test_excludes_criticals_passives_area_heals_and_unreadable_or_zero_amounts(self):
        for name in ("Prayer of Mending", "Prayer of Healing", "Touch of the Grave", "Renew"):
            self.assertFalse(ranks(*heal(name)))
        for field, value in ((0, "nan"), (0, "inf"), (0, "bad"), (3, "-1"), (3, "62"), (4, "1"), (4, "?")):
            with self.subTest(field=field, value=value):
                events = heal()
                events[2].sfx[field] = value
                self.assertFalse(ranks(*events))
        events = heal()
        events[2].sfx.pop()
        self.assertFalse(ranks(*events))
        events = heal()
        events[2].sfx.append("AOE")
        self.assertFalse(ranks(*events))

    def test_only_positive_listed_mana_costs_charged_to_the_same_pool(self):
        for cost in (0, -1, "nan", "bad", None, 101):
            self.assertFalse(ranks(*heal(cost=cost)))
        for field, value in ((log.A_GUID, "other"), (log.A_PTYPE, "1"), (log.A_POWMAX, "110"),
                             (log.A_POWMAX, "nil"), (log.A_POW, "bad")):
            with self.subTest(field=field, value=value):
                events = heal()
                events[1].adv[field] = value
                self.assertFalse(ranks(*events))
        self.assertFalse(options(native(*heal()), "healer", 10, None))
        self.assertFalse(options(native(*heal()), None, 10, 100))

    def test_earlier_cast_remains_available_and_later_readings_cannot_discount_it(self):
        first, second = heal(), heal()
        for e in second:
            e.t += 3
        second[2].sfx[0] = "58"
        casts = ranks(*first, row(12.15, "SWING_DAMAGE", mana=88),
                      *second, row(15.15, "SWING_DAMAGE", mana=88))
        self.assertEqual(casts, (Direct(2.123, 15, 60, 2.012), Direct(5.123, 15, 56, 2.012)))
        self.assertIsNone(choose(casts, 10, 12))
        self.assertIsNone(choose(casts, 2.123, 15))
        self.assertEqual(choose(casts, 5.123, 15), casts[0])
        self.assertEqual(choose(casts, 5.123001, 15), casts[1])

    def test_choose_most_expensive_affordable_earlier_cast(self):
        low = Direct(2, 10, 33, 1.5)
        high = Direct(4, 15, 60, 2)
        casts = (high, low)
        self.assertEqual(choose(casts, 4, 30), low)
        self.assertEqual(choose(casts, 5, 14), low)
        self.assertEqual(choose(casts, 5, 15), high)
        self.assertIsNone(choose(casts, 5, 9))
        self.assertIsNone(choose((), 5, 20))
