"""Synthetic checks of the party healer's cast clock and mana debits."""
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from model.pull_healer import HEALER_GCD
from pipeline import combatlog_lines as log
from tools import party_healer
from tools.party_healer import Cast, Schedule, cast_cost, payments, recorded, recovery


def row(t, event="SPELL_CAST_SUCCESS", spell=1, dst="a", cost=20, mana=100, name="Bolt", src="healer"):
    e = SimpleNamespace(t=t, ev=event, spell_id=spell, src=src, dst=dst, spell_name=name, adv=None)
    if cost is not None:
        e.adv = ["0"] * log.ADV_N
        e.adv[log.A_GUID] = src
        e.adv[log.A_POW:log.A_COST + 1] = [str(mana), "100", str(cost)]
    return e


def native(*events):
    return [(e, False) for e in events]


def tick(t, mana, amount=10, overflow=0, spell=7, dst="healer", src="healer", name="Dark Sacrifice"):
    e = row(t, "SPELL_PERIODIC_ENERGIZE", spell, dst, 0, mana, name, src)
    e.sfx = [str(amount), str(overflow), "0"]
    return e


class DarkSacrifice(unittest.TestCase):
    def test_ticks_follow_their_utility_cast_in_log_order_through_a_refresh(self):
        early, before, after = tick(0, 10), tick(2, 20), tick(2, 30)
        events = native(early, row(0, spell=8, name="Heal", dst="tank"),
                        row(0, spell=7, name="Dark Sacrifice", dst="healer"), before,
                        row(2, spell=7, name="Dark Sacrifice", dst="healer"), after)
        casts, links = recorded(events, "healer", ["a"], 0)
        self.assertEqual(casts, (Cast(0, 0, "healer", 20, False, next=2), Cast(2, 2, "healer", 20, False)))
        self.assertEqual(links, {id(before): 0, id(after): 1})
        clock = Schedule(casts, 20, offense=False)
        for t in sorted(clock.times()):
            clock.advance(t, True, {"healer": 100})
        self.assertTrue(clock.allowed(links[id(before)]))
        self.assertFalse(clock.allowed(links[id(after)]))

    def test_only_the_same_spell_and_caster_on_self_qualify(self):
        yes = tick(3, 80)
        events = native(row(0, spell=7, name="Dark Sacrifice", src="other"), tick(1, 20),
                        row(1, spell=7, name="Another"), tick(1, 30),
                        row(2, spell=7, name="Dark Sacrifice", dst="healer"),
                        tick(2, 40, src="other"), tick(2, 50, dst="tank"), tick(2, 60, spell=8),
                        tick(2, 70, name="Another"), yes)
        _, links = recorded(events, "healer", ["a"], 0)
        self.assertEqual(links, {id(yes): 1})

    def test_only_the_measured_share_of_this_reading_depends_on_the_cast(self):
        events = native(row(10, spell=7, name="Dark Sacrifice", dst="healer", cost=0, mana=10),
                        tick(11, 30, 12, 4), row(11, "SWING_DAMAGE", mana=35), tick(12, 38))
        _, links = recorded(events, "healer", ["a"], 10)
        self.assertEqual(tuple(party_healer.credits(events, "healer", 10, 100, links)),
                         ((1, 8, 0), (1, 12, None), (1, 5, None), (2, 3, 0)))
        self.assertEqual(recovery(events, "healer", 10, 100), ((1, 25), (2, 3)))

    def test_no_extra_gain_for_invalid_or_unlinked_ticks(self):
        for fields in ([], ["10", "0"], ["0", "0", "0"], ["10", "10", "0"], ["5", "8", "0"],
                       ["10", "0", "1"], ["10", "-1", "0"], ["nan", "0", "0"], ["10", "nil", "0"]):
            with self.subTest(fields=fields):
                invalid = tick(2, 40)
                invalid.sfx = fields
                events = native(row(0, "SWING_DAMAGE", mana=20), tick(1, 30),
                                row(1, spell=7, name="Dark Sacrifice", dst="healer", cost=0, mana=30),
                                invalid, tick(3, 40))
                _, links = recorded(events, "healer", ["a"], 0)
                self.assertEqual(tuple(party_healer.credits(events, "healer", 0, 100, links)),
                                 ((1, 10, None), (2, 10, None)))

    def test_tick_after_simultaneous_success_still_waits_and_hidden_recovery_is_preserved(self):
        events = native(row(0), row(.01, "SWING_DAMAGE", mana=80),
                        row(2, spell=7, name="Dark Sacrifice", dst="healer", cost=0, mana=80),
                        tick(2, 85), row(4, mana=85), tick(5, 80))
        _, links = recorded(events, "healer", ["a"], 0)
        self.assertEqual(tuple(party_healer.credits(events, "healer", 0, 100, links)),
                         ((2.000001, 5, 1), (5, 10, 1), (5, 5, None)))
        self.assertEqual(recovery(events, "healer", 0, 100), ((2.000001, 5), (5, 15)))


class ManaRecovery(unittest.TestCase):
    def test_recovery_hidden_by_a_payment_uses_the_same_spells_observed_drop(self):
        # Three casts of one rank list 20 mana. The first costs at least 18.
        # The next two readings show 8 and 22 mana recovered after that cost.
        events = native(row(10, mana=95), row(10.01, "SWING_DAMAGE", mana=77),
                        row(12, mana=77), row(15, mana=67), row(17, "SWING_DAMAGE", mana=71))
        self.assertEqual(recovery(events, "healer", 10, 100), ((5, 8), (7, 22)))

    def test_mana_drop_is_a_lower_bound_even_when_both_casts_hide_recovery(self):
        events = native(row(3, mana=90), row(6, mana=82), row(9, mana=65))
        self.assertEqual(recovery(events, "healer", 3, 100), ((3, 9),))
        events[1:1] = native(row(4, "SPELL_CAST_FAILED", cost=None), row(5, src="other"))
        self.assertEqual(recovery(events, "healer", 3, 100), ((3, 9),))

    def test_insufficient_cost_evidence_leaves_only_visible_gains(self):
        for cast in (row(0, spell=2), row(0, cost=22), row(0, cost=None),
                     row(0, cost=0), row(0, spell=None), row(0, src="other")):
            with self.subTest(cast=cast):
                events = native(cast, row(.01, "SWING_DAMAGE", mana=80),
                                row(2, mana=80), row(4, "SWING_DAMAGE", mana=75))
                self.assertEqual(recovery(events, "healer", 0, 100), ())

    def test_no_inferred_gain_from_a_duplicate_or_ambiguous_payment(self):
        start = [row(0), row(.02, "SWING_DAMAGE", mana=80), row(2, mana=80)]
        for end in ([row(2, "SWING_DAMAGE", mana=80), row(3, "SWING_DAMAGE", mana=60)],
                    [row(2, "SWING_DAMAGE", mana=74)], [row(3, "SWING_DAMAGE", mana=80)],
                    [row(2, mana=80), row(3, "SWING_DAMAGE", mana=77)],
                    [row(3, "SPELL_DRAIN", mana=77)],
                    [row(2.5, "SPELL_LEECH", cost=None, src="enemy", dst="healer"),
                     row(3, "SWING_DAMAGE", mana=77)],
                    [row(2.5, cost=None), row(3, "SWING_DAMAGE", mana=77)]):
            with self.subTest(end=end):
                self.assertEqual(recovery(native(*start, *end), "healer", 0, 100), ())

    def test_ambiguous_costs_cannot_exceed_the_listed_price_or_available_mana(self):
        events = native(row(0), row(1, "SWING_DAMAGE", mana=74), row(2, mana=74),
                        row(3, "SWING_DAMAGE", mana=59), row(4, "SWING_DAMAGE", mana=10),
                        row(5, mana=10), row(6, "SWING_DAMAGE", mana=8))
        self.assertEqual(recovery(events, "healer", 0, 100), ())

    def test_visible_gain_after_same_timestamp_payment_still_waits_one_tick(self):
        events = native(row(0), row(.02, "SWING_DAMAGE", mana=80),
                        row(2, mana=75), row(2, "SPELL_ENERGIZE", mana=80))
        self.assertEqual(recovery(events, "healer", 0, 100), ((2.000001, 5),))

    def test_drain_does_not_establish_a_spell_cost_or_hide_visible_gains(self):
        events = native(row(0), row(.01, "SPELL_DRAIN", mana=80),
                        row(2, mana=80), row(4, "SWING_DAMAGE", mana=76),
                        row(6, mana=76), row(7, "SPELL_PERIODIC_DRAIN", mana=81))
        self.assertEqual(recovery(events, "healer", 0, 100), ((7, 5),))

    def test_only_visible_increases_after_the_opening_balance(self):
        events = native(row(10, mana=80, cost=20), row(11, "SPELL_ENERGIZE", mana=75),
                        row(11.100004, "SWING_DAMAGE", mana=87), row(12, "SWING_DAMAGE", mana=87),
                        row(13, mana=92, cost=30), row(14, "SWING_DAMAGE", mana=62))
        self.assertEqual(recovery(events, "healer", 10, 100), ((1.100004, 12), (3, 5)))
        self.assertEqual(recovery(events, "healer", 10, None), ())
        self.assertEqual(recovery(events, None, 10, 100), ())
        self.assertEqual(recovery(events[:1], "healer", 10, 100), ())

    def test_other_actors_and_events_without_readings_do_not_change_the_chain(self):
        hit = row(4, "SPELL_DAMAGE", dst="healer", src="enemy", mana=40)
        hit.adv[log.A_GUID] = "healer"
        events = native(row(1, "SWING_DAMAGE", mana=0), row(2, "SPELL_CAST_START", cost=None),
                        row(3, "SWING_DAMAGE", src="other", mana=90), hit)
        self.assertEqual(recovery(events, "healer", 1, 100), ((3, 40),))

    def test_changed_caps_and_invalid_readings_break_the_chain(self):
        for field, value in ((log.A_POWMAX, "110"), (log.A_POWMAX, "nil"), (log.A_PTYPE, "1"),
                             (log.A_POW, "nan"), (log.A_POW, "-1"), (log.A_POW, "101"), (log.A_POW, "bad")):
            with self.subTest(field=field, value=value):
                broken = row(1, "SWING_DAMAGE", mana=60)
                broken.adv[field] = value
                events = native(row(0, "SWING_DAMAGE", mana=30), broken, row(2, "SWING_DAMAGE", mana=75),
                                row(3, "SWING_DAMAGE", mana=90))
                self.assertEqual(recovery(events, "healer", 0, 100), ((3, 15),))

    def test_same_time_post_success_gain_cannot_fund_earlier_cast(self):
        events = native(row(2, "SWING_DAMAGE", mana=10), row(2.119, "SPELL_ENERGIZE", mana=13),
                        row(2.119, mana=17), row(2.119, "SPELL_ENERGIZE", mana=25),
                        row(2.119, "SWING_DAMAGE", mana=27), row(2.119001, "SWING_DAMAGE", mana=29))
        self.assertEqual(recovery(events, "healer", 2, 100), ((.119, 7), (.119001, 12)))

    def test_only_the_healers_success_delays_a_later_reading(self):
        events = native(row(1, "SWING_DAMAGE", mana=10), row(2, src="other"),
                        row(2, "SPELL_ENERGIZE", mana=20), row(2, cost=None),
                        row(2, "SPELL_ENERGIZE", mana=25))
        self.assertEqual(recovery(events, "healer", 1, 100), ((1, 10), (1.000001, 5)))


class LogEvidence(unittest.TestCase):
    def test_caster_cost_requires_the_right_resource_owner_and_readable_amount(self):
        self.assertEqual(cast_cost(row(0, cost=0)), 0)
        for cost in (None, "nil", "", -1, "bad", "inf", "nan"):
            self.assertIsNone(cast_cost(row(0, cost=cost)))
        for field, value in ((log.A_GUID, "other"), (log.A_PTYPE, "1"), (log.A_PTYPE, "nil")):
            e = row(0)
            e.adv[field] = value
            self.assertIsNone(cast_cost(e))
        self.assertIsNone(cast_cost(row(0, "SPELL_DAMAGE")))

    def test_isolated_mana_debits_and_native_fallback_cover_healing_too(self):
        a, b = row(0), row(2)
        heal = row(4, spell=2, name="Heal", dst="tank")
        unknown = row(6, cost=None)
        events = native(a, row(.01, "SWING_DAMAGE", mana=82), b, row(2.02, "SWING_DAMAGE", mana=82),
                        heal, row(4.01, "SPELL_ENERGIZE", mana=90), unknown, row(8, src="other"))
        costs = payments(events, "healer")
        self.assertEqual(costs, {id(a): 18, id(b): 18, id(heal): 20, id(unknown): None})
        casts, _ = recorded(events, "healer", ["a"], 0, costs)
        self.assertEqual([c.cost for c in casts], [18, 18, None])

    def test_no_discount_from_capped_delayed_or_interrupted_readings(self):
        for between in (row(.2, "SWING_DAMAGE", mana=85), row(.01, "SWING_DAMAGE", mana=100),
                        row(.01, "SPELL_DRAIN", mana=85), row(.01, mana=85), row(0, "SPELL_ENERGIZE", mana=85)):
            cast = row(0)
            costs = payments(native(cast, between, row(.21, "SWING_DAMAGE", mana=85)), "healer")
            self.assertEqual(costs[id(cast)], 20)

    def test_latest_start_matches_and_all_effects_follow_one_success(self):
        hit, miss = row(12, "SPELL_DAMAGE"), row(12, "SPELL_MISSED", dst="b")
        tick, other = row(15, "SPELL_PERIODIC_DAMAGE"), row(15, "SPELL_DAMAGE", spell=2)
        events = native(row(10, "SPELL_CAST_START"), row(11, "SPELL_CAST_START"),
                        hit, row(12), miss, tick, other, row(16, "SWING_DAMAGE"))
        casts, links = recorded(events, "healer", ["a", "b"], 10)
        self.assertEqual(casts, (Cast(1, 2, "a", 20),))
        self.assertEqual(links, {id(hit): 0, id(miss): 0, id(tick): 0})

    def test_periodic_ticks_keep_their_target_through_a_second_cast(self):
        early = row(.5, "SPELL_PERIODIC_DAMAGE")
        a, b = row(4, "SPELL_PERIODIC_DAMAGE"), row(4, "SPELL_PERIODIC_DAMAGE", dst="b")
        refresh = row(6, "SPELL_PERIODIC_MISSED")
        events = native(early, row(1), row(3, dst="b"), a, b, row(5), refresh)
        _, links = recorded(events, "healer", ["a", "b"], 0)
        self.assertEqual(links, {id(a): 0, id(b): 1, id(refresh): 2})

    def test_tick_coinciding_with_a_cast_on_another_target_keeps_its_original_cast(self):
        tick = row(3, "SPELL_PERIODIC_DAMAGE")
        events = native(row(0), tick, row(3, dst="b"))
        _, links = recorded(events, "healer", ["a", "b"], 0)
        self.assertEqual(links, {id(tick): 0})

    def test_ticks_follow_native_order_at_a_same_target_refresh(self):
        early, before = row(0, "SPELL_PERIODIC_DAMAGE"), row(3, "SPELL_PERIODIC_DAMAGE")
        after = row(3, "SPELL_PERIODIC_MISSED")
        events = native(early, row(0), before, row(3), after)
        casts, links = recorded(events, "healer", ["a"], 0)
        self.assertEqual(links, {id(before): 0, id(after): 1})
        clock = Schedule(casts, 20)
        for t in sorted(clock.times()):
            clock.advance(t, True, {"a": 10})
        self.assertTrue(clock.allowed(links[id(before)]))
        self.assertFalse(clock.allowed(links[id(after)]))

    def test_projectile_keeps_its_target_when_another_success_coincides(self):
        for kind in ("RANGE_DAMAGE", "RANGE_MISSED", "SPELL_DAMAGE", "SPELL_MISSED"):
            with self.subTest(kind=kind):
                hit = row(2, kind)
                events = native(row(0), row(2, dst="b"), hit)
                casts, links = recorded(events, "healer", ["a", "b"], 0)
                self.assertEqual(links[id(hit)], 0)
                clock = Schedule(casts, 20)
                for t in sorted(clock.times()):
                    clock.advance(t, True, {"a": 10, "b": 10})
                self.assertTrue(clock.allowed(links[id(hit)]))
                self.assertFalse(clock.allowed(1))

    def test_wand_shots_in_flight_at_the_same_target_land_once_in_order(self):
        first, second = row(2, "RANGE_DAMAGE"), row(3, "RANGE_MISSED")
        unrelated = row(2, "RANGE_DAMAGE", dst="b")
        events = native(row(0), row(2), first, unrelated, second)
        _, links = recorded(events, "healer", ["a", "b"], 0)
        self.assertEqual(links, {id(first): 0, id(second): 1})

    def test_direct_area_hits_can_both_precede_the_success(self):
        hit, miss = row(0, "SPELL_DAMAGE"), row(0, "SPELL_MISSED", dst="b")
        events = native(hit, miss, row(0))
        _, links = recorded(events, "healer", ["a", "b"], 0)
        self.assertEqual(links, {id(hit): 0, id(miss): 0})

    def test_untargeted_area_application_updates_all_targets(self):
        hit, tick = row(2, "SPELL_DAMAGE"), row(3, "SPELL_PERIODIC_DAMAGE")
        events = native(row(0), hit, row(2, dst=""), tick)
        _, links = recorded(events, "healer", ["a"], 0)
        self.assertEqual(links, {id(hit): 1, id(tick): 1})

    def test_failed_or_stale_start_cannot_occupy_another_cast(self):
        events = native(row(0, "SPELL_CAST_START"), row(1, "SPELL_CAST_FAILED"), row(2),
                        row(4, "SPELL_CAST_START"), row(12))
        casts, _ = recorded(events, "healer", ["a"], 0)
        self.assertEqual(casts, (Cast(2, 2, "a", 20, next=12), Cast(12, 12, "a", 20)))

    def test_delayed_wand_shot_and_untargeted_area_hits(self):
        shot = row(1.6, "RANGE_DAMAGE")
        a, b = row(2, "SPELL_DAMAGE", spell=2), row(2, "SPELL_DAMAGE", spell=2, dst="b")
        events = native(row(0, "SPELL_CAST_START"), row(.5, cost=0), row(1.3, "SPELL_CAST_START"), shot,
                        row(1.8, cost=0), row(2, spell=2, dst=""), a, b)
        casts, links = recorded(events, "healer", ["a", "b"], 0)
        self.assertEqual(casts, (Cast(0, .5, "a", 0, next=1.3), Cast(1.3, 1.8, "a", 0, next=2), Cast(2, 2, None, 20)))
        self.assertEqual(links, {id(shot): 0, id(a): 2, id(b): 2})

    def test_utility_costs_stay_and_replaced_heals_leave_no_debits(self):
        events = native(row(0, dst="tank", name="Dispel Magic"), row(2, spell=2, dst="tank", name="Renew"),
                        row(4, spell=3, dst="tank", name="Healing spell"),
                        row(4, "SPELL_HEAL", spell=3, dst="tank", name="Healing spell"))
        casts, links = recorded(events, "healer", ["a"], 0)
        self.assertEqual(casts, (Cast(0, 0, "tank", 20, False, next=2),))
        self.assertFalse(links)

    def test_her_next_recorded_cast_proves_the_global_cooldown_was_over(self):
        # Dropping the heal keeps its evidence that she could cast again at 3.1.
        events = native(row(0), row(1.1, "SPELL_CAST_START"), row(2), row(3.1, spell=2, dst="tank", name="Renew"),
                        row(9))
        casts, _ = recorded(events, "healer", ["a"], 0)
        self.assertEqual([c.release for c in casts], [1.1, 2, 10.5])
        clock = Schedule(casts, 100)
        for t in sorted(clock.times()):
            clock.advance(t, True, {"a": 10})
        self.assertEqual((clock.conflicts, clock.spent), (0, 60))
        self.assertEqual([c.release for c in recorded(native(row(0), row(0, spell=2), row(5)), "healer", ["a"], 0)[0]],
                         [0, 1.5, 6.5])


class CastClock(unittest.TestCase):
    def setUp(self):
        self.hp = {"a": 50, "tank": 50}

    def test_heal_in_progress_drops_the_whole_attack_even_after_release(self):
        clock = Schedule((Cast(1, 3, "a", 25),), 30)
        clock.reserve(2, 20)
        clock.advance(1, True, self.hp)
        self.assertTrue(clock.casting(1))
        clock.finish(True)
        clock.advance(3, True, self.hp)
        self.assertFalse(clock.allowed(0))
        self.assertTrue(clock.allowed(None))
        self.assertEqual((clock.spent, clock.mana, clock.metrics()["healer_cast_conflicts"]), (20, 10, 1))

    def test_hard_cast_pays_once_on_success_and_ticks_do_not_lock_or_pay(self):
        clock = Schedule((Cast(0, 2, "a", 25),), 25)
        clock.advance(0, True, self.hp)
        self.assertTrue(clock.casting(0))
        self.assertFalse(clock.free(1.999999))
        self.assertEqual(clock.spent, 0)
        clock.advance(2, True, self.hp)
        self.assertTrue(clock.free(2))
        self.assertFalse(clock.casting(2))
        clock.reserve(4, 0)
        for t in (2.1, 2.5, 3):
            clock.advance(t, True, self.hp)
            self.assertTrue(clock.allowed(0))
        self.assertEqual((clock.spent, clock.mana, clock.metrics()["healer_offense_spent"]), (25, 0, 25))

    def test_death_at_success_cancels_payment_and_impacts(self):
        for alive, target in ((False, 50), (True, 0)):
            clock = Schedule((Cast(0, 2, "a", 20),), 50)
            clock.advance(0, True, self.hp)
            clock.advance(2, alive, {"a": target})
            self.assertFalse(clock.allowed(0))
            self.assertEqual((clock.spent, clock.mana), (0, 50))

    def test_instant_and_heal_gcd_lock_without_blocking_melee(self):
        a = HEALER_GCD
        casts = (Cast(a - .000001, a - .000001, "a", 5), Cast(a, a, "a", 10),
                 Cast(a + .1, a + .1, "a", 20))
        clock = Schedule(casts, 50)
        clock.reserve(a)
        self.assertIn(2 * a, clock.times())
        for t in sorted(clock.times()):
            clock.advance(t, True, self.hp)
            self.assertFalse(clock.casting(t))
        self.assertFalse(clock.free(2 * a - .000001))
        self.assertTrue(clock.free(2 * a))
        self.assertEqual((clock.spent, clock.metrics()["healer_cast_conflicts"]), (10, 2))

    def test_simultaneous_release_cannot_spend_mana_twice(self):
        clock = Schedule((Cast(2, 2, "a", 20),), 30)
        clock.reserve(2, 20)
        clock.finish(True)
        clock.advance(2, True, self.hp)
        self.assertFalse(clock.pay(11))
        self.assertFalse(clock.allowed(0))
        self.assertTrue(clock.free(2))
        self.assertEqual((clock.spent, clock.mana, clock.metrics()["healer_cast_short"]), (20, 10, 1))

    def test_completed_attack_pays_before_another_attempt_and_empty_wakes_change_nothing(self):
        casts = (Cast(0, 2, "a", 20), Cast(2, 2, "a", 20))
        for extra in ([], [.001, .5, 1.9, 2.001]):
            clock = Schedule(casts, 30)
            for t in sorted([*clock.times(), *extra]):
                clock.advance(t, True, self.hp)
            self.assertEqual((clock.spent, clock.mana, clock.metrics()["healer_cast_short"]), (20, 10, 1))
            self.assertEqual([clock.allowed(i) for i in (0, 1)], [True, False])

    def test_death_cancels_generated_cost_and_short_cast_keeps_gcd(self):
        clock = Schedule((), 20)
        clock.reserve(1.5, 20, completion=1)
        clock.finish(False)
        self.assertFalse(clock.casting(1))
        self.assertFalse(clock.free(1))
        self.assertEqual(clock.mana, 20)

    def test_stop_new_casts_at_window_end_without_renumbering_linked_attacks(self):
        casts = (Cast(2.1, 2.1, "a", 20), Cast(2, 3, "a", 10))
        clock = Schedule(casts, 30, end=2)
        self.assertEqual(sorted(clock.times()), [2, 3])
        for t in sorted(clock.times()):
            clock.advance(t, True, self.hp)
        self.assertEqual([clock.allowed(i) for i in (0, 1)], [False, True])
        self.assertEqual(clock.mana, 20)

    def test_insufficient_mana_unknown_cost_and_utility_only_trial(self):
        casts = (Cast(0, 0, "a", 90), Cast(2, 2, "a", None), Cast(4, 4, "tank", 10, False))
        for offense in (False, True):
            clock = Schedule(casts, 10, offense=offense)
            for t in sorted(clock.times()):
                clock.advance(t, True, self.hp)
            self.assertEqual([clock.allowed(i) for i in range(3)], [False, offense, True])
            self.assertEqual((clock.mana, clock.spent, clock.metrics()["healer_utility_spent"]), (0, 10, 10))
            self.assertEqual(clock.metrics()["healer_cost_unknown"], int(offense))
            self.assertEqual(clock.metrics()["healer_cast_short"], int(offense))
