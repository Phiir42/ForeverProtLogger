"""Native Hammer of Wrath start and success pairing."""
from pathlib import Path
import tempfile
import unittest

import checkout_paths  # noqa: F401
import log_clock
from pipeline import rotation_observations as ro
from test_rotation_observations import ALLY, LOG, ME, MOB, NULL, adv, row

setUpModule = log_clock.read_as_local


HAMMER = (24275, "Hammer of Wrath", "0x2")
OTHER = (20271, "Judgement", "0x2")


def start(t, source=ME, target=NULL, spell=HAMMER):
    return row(t, "SPELL_CAST_START", source, target, spell)


def success(t, source=ME, target=MOB, spell=HAMMER):
    return row(t, "SPELL_CAST_SUCCESS", source, target, spell, adv(source, cost=295))


def timeline(*lines):
    saved = dict(log=LOG, index=1, start="2026-12-10T12:00:03.000", zone="Dungeon")
    native = dict(duration_s=30, attackers={MOB: dict(name="Target")})
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / LOG
        path.write_text("\n".join(lines), encoding="utf-8")
        return ro.extract_timelines([(saved, native)], {"character": {"guid": ME}}, [path])[(LOG, 1)]


class CastTiming(unittest.TestCase):
    def test_pull_timing_drives_alternatives_but_preserves_observed_pushback(self):
        from pipeline import rotation_conditions as rc
        from pipeline import recorded_casts as rr
        from test_rotation_conditions import CONSTS, HOSTILE, SNAPSHOT, mana

        spells = {rr.HAMMER: dict(cast_time=.87, mana_cost=295, gcd=1, cooldown=6,
                                  tooltip="for 200 to 300 Holy damage")}
        fields = dict(max_mana=1000, base_threat_per_second=5)
        evidence = dict(conditional_block=.5, base_block=.1, refund_fraction=.04,
                        execute_multiplier=1, swing_threat=100)
        for haste, duration, elapsed in [(1, 1, None), (1.15, .87, None), (1.15, .87, 1.4)]:
            saved = dict(index=1, log="test", length=10, start_mana=1, haste=haste)
            trace = dict(length=10, carry_in=dict(auras=[], cooldowns={}, last_casts={}, last_spend=None,
                                                  last_mana_gains={}, gcd=0),
                         aura_events=[], before=[], casts=[dict(t=8, name=rr.HAMMER, cast_elapsed=elapsed)],
                         incoming=[], melee=[], pre_pull_mana=None, mana_changes=[],
                         mana_readings=[mana(0, 1000, 0)],
                         targets={HOSTILE: dict(first=0, last=10, death=None,
                                                health=[dict(t=5, hp=10, max_hp=100)])})
            cond = rc.conditions(trace, saved, {}, SNAPSHOT, CONSTS)
            pull = rr.prepare(saved, trace, fields, {}, evidence, spells, cond, SNAPSHOT, [], 0)
            action = pull.rules.actions[rr.HAMMER]
            self.assertAlmostEqual(action.cast_time, duration)
            self.assertAlmostEqual(action.threat, 250 - 100 * duration)
            self.assertAlmostEqual(action.legal_windows[0][1], 10 - duration)
            self.assertAlmostEqual(pull.casts[0][0], 8 - (elapsed or duration))
            if elapsed:
                self.assertAlmostEqual(pull.observed_durations[pull.casts[0]], elapsed)
        self.assertEqual(spells[rr.HAMMER]["cast_time"], .87)

    def test_delayed_completion_changes_payment_only_in_observed_replay(self):
        from model.cast_replay import Action, RotationRules, replay
        spell = "Hammer of Wrath"
        rules = RotationRules(200, {spell: Action(40, cast_time=.87, cooldown=6)})
        casts = [(1, spell)]
        payments = []
        replay(rules, 4, 100, casts, payments=payments, observed_durations={(1, spell):1.279},
               mana_events=[(2, 20, None)])
        self.assertEqual(payments, [(2.279, spell, 120, 40)])
        payments.clear()
        replay(rules, 4, 100, casts, payments=payments, mana_events=[(2, 20, None)])
        self.assertAlmostEqual(payments[0][0], 1.87)
        self.assertEqual(payments[0][2], 100)

    def test_targetless_start_matches_player_success_without_changing_power_or_order(self):
        trace = timeline(start(4), start(4.1, ALLY), success(4.5, ALLY),
                         row(4.6, "SPELL_INTERRUPT", MOB, ALLY, OTHER, suffix=HAMMER), success(4.875))
        cast, = trace["casts"]
        self.assertEqual((cast["cast_elapsed"], cast["t"], cast["target"]), (.875, 1.875, MOB))
        self.assertEqual((cast["order"], cast["native_cost"]), (4, 295))
        self.assertEqual([r["order"] for r in trace["mana_readings"]], [4])

    def test_pair_can_start_before_pull_and_success_is_used_once(self):
        trace = timeline(start(2.5), success(3.375), success(11))
        first, second = trace["casts"]
        self.assertEqual((first["t"], first["cast_elapsed"]), (.375, .875))
        self.assertNotIn("cast_elapsed", second)
        self.assertEqual(trace["before"], [])

    def test_cancel_interrupt_death_and_restart_invalidate_start(self):
        for interruption in [
            row(4.5, "SPELL_CAST_FAILED", ME, NULL, HAMMER, suffix=["Interrupted"]),
            row(4.5, "SPELL_INTERRUPT", MOB, ME, OTHER, suffix=HAMMER),
            row(4.5, "UNIT_DIED", NULL, ME),
            "12/10/2026 12:00:04.500-5  COMBAT_LOG_VERSION,22",
            start(4.5, spell=OTHER),
            success(4.5, spell=OTHER),
        ]:
            with self.subTest(interruption=interruption):
                trace = timeline(start(4), interruption, success(5), start(12), success(13.279))
                self.assertNotIn("cast_elapsed", trace["casts"][-2])
                self.assertEqual(trace["casts"][-1]["cast_elapsed"], 1.279)

    def test_only_matching_player_spell_rank_and_target(self):
        for first, second in [
            (start(4, ALLY), success(5)),
            (start(4, spell=(24274, *HAMMER[1:])), success(5)),
            (start(4, target=ALLY), success(5)),
            (start(4, spell=OTHER), success(5, spell=OTHER)),
            (start(4), success(5, spell=OTHER)),
            (start(4), success(4)),
            (start(4), success(10)),
        ]:
            with self.subTest(first=first, second=second):
                cast, = timeline(first, second)["casts"]
                self.assertNotIn("cast_elapsed", cast)

    def test_multiple_starts_need_a_clear_retry(self):
        trace = timeline(start(4), start(4.2), success(5), start(12),
                         row(12.2, "SPELL_CAST_FAILED", ME, NULL, HAMMER, suffix=["Cancelled"]),
                         start(13), success(14.01))
        ambiguous, retry = trace["casts"]
        self.assertNotIn("cast_elapsed", ambiguous)
        self.assertEqual(retry["cast_elapsed"], 1.01)

    def test_stale_start_does_not_poison_later_pair(self):
        cast, = timeline(start(4), start(12, target=MOB), success(12.858))["casts"]
        self.assertEqual(cast["cast_elapsed"], .858)
