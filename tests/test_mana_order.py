"""Native mana event order, including tied costs and gains."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import checkout_paths  # noqa: F401
import log_clock
from pipeline import mana_order as mo
from pipeline import rotation_observations as ro
from test_rotation_observations import ALLY, LOG, ME, MOB, adv, row

setUpModule = log_clock.read_as_local


def tied(before=80, cost=20, amount=5, after=67):
    cast = dict(t=1, order=3, name="Judgement", spell_id=20271, mana=before, mana_max=100, native_cost=cost)
    gain = dict(t=1, order=6, name="Mana Spring", amount=amount, overflow=0)
    samples = [dict(cast, player_cast=True), dict(t=1, order=6, mana=after, mana_max=100, player_cast=False)]
    return dict(casts=[cast], mana_changes=[gain], mana_readings=samples)


class ManaOrder(unittest.TestCase):
    def test_independent_costs_separate_levels_and_exclude_same_time_gains(self):
        def isolated(native, charged):
            trace = tied(cost=native, after=80-charged)
            trace["mana_changes"] = []
            trace["mana_readings"][1]["t"] = 1.05
            return trace

        first = isolated(20, 18)
        second = isolated(30, 27)
        contaminated = isolated(20, 10)
        contaminated["mana_changes"] = [dict(t=1, order=4, amount=8)]
        earlier = isolated(20, 10)
        earlier["mana_changes"] = [dict(t=1, order=1, amount=8)]
        missing_power = isolated(20, 10)
        missing_power["casts"].append(dict(t=1.025, order=5))
        drained = isolated(20, 10)
        drained["mana_readings"][1]["event"] = "SPELL_DRAIN"
        second["mana_readings"][1]["t"] = 1.1
        traces = [first, second, first, contaminated, earlier, missing_power, drained, tied()]
        self.assertEqual(mo.untied_costs(traces), {(20271, 20): {18: 2}, (20271, 30): {27: 1}})

    def test_real_parser_layout_uses_player_power_on_external_gain(self):
        lines = [
            row(3.1, "SPELL_CAST_SUCCESS", ME, MOB, (20271, "Judgement", "0x2"), adv(ME, mana=944, cost=42)),
            row(3.1, "SPELL_PERIODIC_ENERGIZE", ALLY, ME, (100, "Mana Spring", "0x8"),
                adv(ME, mana=910), (4, 0, 0)),
            row(3.1, "SPELL_ENERGIZE", ALLY, ALLY, (100, "Mana Spring", "0x8"), adv(ALLY), (4, 0, 0)),
        ]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:03.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf-8")
            traces = ro.extract_timelines([(saved, dict(duration_s=1))], {"character": {"guid": ME}}, [path])
        trace = traces[LOG, 1]
        self.assertEqual(mo.measured_payments(trace), [mo.Payment(.1, 0, 20271, 38, (1,))])
        self.assertEqual(mo.post_payment_orders(trace, {0: 38}), {1: 0})

    def test_requires_effective_cost_without_changing_trace(self):
        trace = tied()
        original = deepcopy(trace)
        self.assertEqual(mo.post_payment_orders(trace, {3: 18}), {6: 3})
        self.assertEqual(mo.post_payment_orders(trace, {3: 20}), {})
        self.assertEqual(mo.post_payment_orders(trace, {}), {})
        self.assertEqual(trace, original)

    def test_opening_at_cap_does_not_lose_the_gain(self):
        trace = tied(before=100, cost=20, amount=5, after=87)
        self.assertEqual(mo.post_payment_orders(trace, {3: 18}), {6: 3})

    def test_gain_can_be_larger_than_payment(self):
        trace = tied(before=40, cost=20, amount=30, after=52)
        trace["mana_changes"][0]["name"] = "Shield Specialization"
        self.assertEqual(mo.post_payment_orders(trace, {3: 18}), {6: 3})

    def test_earlier_gain_is_already_in_the_cast_balance(self):
        trace = tied()
        trace["mana_changes"].append(dict(t=1, order=1, amount=7, name="Wisdom"))
        self.assertEqual(mo.post_payment_orders(trace, {3: 18}), {6: 3})
        trace["mana_changes"].pop(0)
        self.assertEqual(mo.measured_payments(trace), [])

    def test_repeated_gains_require_consistent_balances(self):
        trace = tied()
        trace["mana_changes"].insert(0, dict(t=1, order=8, amount=9, name="Wisdom"))
        trace["mana_readings"].extend([dict(t=1, order=8, mana=76, mana_max=100),
                                       dict(t=1, order=4, mana=62, mana_max=100)])
        self.assertEqual(mo.measured_payments(trace), [mo.Payment(1, 3, 20271, 18, (6, 8))])
        self.assertEqual(mo.post_payment_orders(trace, {3: 18}), {6: 3, 8: 3})
        trace["mana_readings"][-1]["mana"] = 61
        self.assertEqual(mo.measured_payments(trace), [])
        trace["mana_readings"][-1].update(mana=62, event="SPELL_DRAIN")
        self.assertEqual(mo.measured_payments(trace), [])

    def test_no_inference_from_nearby_or_partial_evidence(self):
        for collection, index, fields in [
            ("casts", 0, dict(native_cost=None)), ("casts", 0, dict(native_cost=0)),
            ("casts", 0, dict(mana=None)), ("casts", 0, dict(order=None)),
            ("mana_changes", 0, dict(amount=None)), ("mana_changes", 0, dict(amount=float("nan"))),
            ("mana_changes", 0, dict(t=1.001)), ("mana_changes", 0, dict(overflow=1)),
            ("mana_changes", 0, dict(order=3)), ("mana_changes", 0, dict(order=2)),
            ("mana_readings", 1, dict(mana_max=101)), ("mana_readings", 1, dict(mana=None)),
            ("mana_readings", 1, dict(t=1.001)), ("mana_readings", 1, dict(player_cast=True)),
            ("mana_readings", 1, dict(event="SWING_DAMAGE")),
            ("mana_readings", 0, dict(mana=79)),
        ]:
            with self.subTest(collection=collection, fields=fields):
                trace = tied()
                trace[collection][index].update(fields)
                self.assertEqual(mo.measured_payments(trace), [])

    def test_nonpositive_unaffordable_or_larger_than_native_debit(self):
        for trace in (tied(after=85), tied(after=86), tied(after=60), tied(before=10, after=3),
                      tied(before=99, amount=19, after=100)):
            with self.subTest(trace=trace):
                self.assertEqual(mo.measured_payments(trace), [])

    def test_ambiguous_groups_remain_unclassified(self):
        for key in ("casts", "mana_readings", "mana_changes"):
            trace = tied()
            trace[key].append(dict(trace[key][-1]))
            self.assertEqual(mo.measured_payments(trace), [])
        trace = tied()
        trace["casts"].append(dict(trace["casts"][0], order=4))
        self.assertEqual(mo.measured_payments(trace), [])
        self.assertEqual(mo.measured_payments({}), [])
