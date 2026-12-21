"""The replay's mana inside a pull against the log's (pipeline/mana_error.py): the parts add up to the ending
difference, a log that matches the replay leaves every part at zero, the measured reading skips a paid cast's own
reading, and a cost or a gain the replay doesn't see lands in its own part."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
import test_pull_sim as tps
from test_run_mana import CASTS, Case, regen_setup

from model import pull_sim as ps
from pipeline import mana_error as me


def recorded_case(extra_cost=0.0, gain=None, paid_last=False):
    """A one-enemy pull whose trace is the replay's own ledger: each cast at its modeled cost (plus extra_cost on
    the first), the replay's ending mana read at 11 s, and optionally a logged gain or a paid cast's reading
    after it."""
    s = regen_setup()
    enc = ps.Encounter(mobs=tps.mobs(1, swing=0.0), max_seconds=11.0, replay_to_end=True)
    start = ps.Start(mana=600.0, seal=None)
    r = ps.Pull(s, enc, start, None, ps.afford_casts(CASTS, s, 11.0), 7).run()
    casts = [dict(t=t, name=n, order=i, native_cost=s.spells[n].cost + (extra_cost if i == 0 else 0.0))
             for i, (t, n, _) in enumerate(CASTS)]
    top = s.char["MANA"]
    end = r.mana_end - extra_cost
    changes = []
    if gain:
        changes.append(dict(t=9.0, name="Mana Potion", amount=gain, order=10))
        end += gain
    readings = [dict(t=11.0, mana=end, mana_max=top, order=20)]
    if paid_last:
        casts.append(dict(t=11.5, name=ps.STRIKE, order=21, native_cost=15.0))
        readings.append(dict(t=11.5, mana=end - 15.0, mana_max=top, order=21, player_cast=True, native_cost=15.0))
    trace = dict(length=12.0, casts=casts, mana_changes=changes, mana_readings=readings,
                 carry_in=dict(auras=[]), aura_events=[])
    return Case(setup=s, encounter=replace(enc, max_seconds=12.0), start=start, casts=CASTS,
                when="2026-12-18T19:40:00", trace=trace)


def drop_trace(t, before, after, native=100.0, spell_id=1, order=0):
    """A cast's reading and the next reading 50 ms later with nothing between them."""
    return [dict(t=t, mana=before, mana_max=2000, order=order, spell_id=spell_id, player_cast=True,
                 native_cost=native, name="Judgement"),
            dict(t=t + 0.05, mana=after, mana_max=2000, order=order + 1, name="Judgement")]


class PaymentsTest(unittest.TestCase):
    def test_a_cast_pays_its_measured_drop_and_other_ranks_the_spells_ratio(self):
        readings = drop_trace(1.0, 1000, 910) + drop_trace(5.0, 900, 810, order=2)
        casts = [dict(t=r["t"], name="Judgement", spell_id=1, order=r["order"], native_cost=100.0)
                 for r in readings if r.get("player_cast")]
        pay = me.Payments([dict(mana_readings=readings, casts=casts, mana_changes=[])])
        self.assertEqual(pay.cost(dict(native_cost=100.0, spell_id=1)), (90, "exact"))
        self.assertEqual(pay.cost(dict(native_cost=50.0, spell_id=1)), (45.0, "spell"))
        self.assertEqual(pay.cost(dict(native_cost=50.0, spell_id=9)), (45.0, "run"))
        self.assertEqual(me.Payments([]).cost(dict(native_cost=50.0, spell_id=9)), (50.0, "native"))

    def test_a_drop_beside_a_gain_is_not_a_payment(self):
        readings = drop_trace(1.0, 1000, 910) + drop_trace(5.0, 900, 810, order=3)
        casts = [dict(t=r["t"], name="Judgement", spell_id=1, order=r["order"], native_cost=100.0)
                 for r in readings if r.get("player_cast")]
        gains = [dict(t=1.0, name="Shield Specialization", amount=80, order=5)]
        pay = me.Payments([dict(mana_readings=readings, casts=casts, mana_changes=gains)])
        self.assertNotIn((1, 100.0), pay.exact)          # one clean drop left, under MIN_SAMPLES


class LedgerTest(unittest.TestCase):
    def test_a_log_matching_the_replay_leaves_every_part_at_zero(self):
        row = me.pull_row(recorded_case(), 1)
        self.assertAlmostEqual(row["diff"], 0.0, places=1)
        for part, value in row["parts"].items():
            self.assertAlmostEqual(value, 0.0, places=1, msg=part)

    def test_the_parts_add_up_to_the_ending_difference(self):
        row = me.pull_row(recorded_case(extra_cost=40.0, gain=100.0), 1)
        self.assertAlmostEqual(sum(row["parts"].values()), row["diff"], places=0)

    def test_a_cost_the_model_misses_lands_in_cost(self):
        row = me.pull_row(recorded_case(extra_cost=40.0), 1)
        self.assertAlmostEqual(row["parts"]["cost"], 40.0, places=1)    # the replay paid 40 less, so ends higher
        self.assertAlmostEqual(row["parts"]["regen"], 0.0, places=1)
        self.assertAlmostEqual(row["diff"], 40.0, places=1)

    def test_a_logged_gain_the_replay_never_receives_lands_in_recorded(self):
        row = me.pull_row(recorded_case(gain=100.0), 1)
        self.assertAlmostEqual(row["parts"]["recorded"], -100.0, places=1)
        self.assertAlmostEqual(row["parts"]["regen"], 0.0, places=1)

    def test_the_measure_skips_a_paid_casts_own_reading(self):
        case = recorded_case(paid_last=True)
        self.assertEqual(me.measure_point(case.trace, case.setup.char["MANA"])[0], 11.0)
        self.assertAlmostEqual(me.pull_row(case, 1)["diff"], 0.0, places=1)

    def test_no_usable_reading_gives_no_row(self):
        case = recorded_case()
        case.trace["mana_readings"] = []
        self.assertIsNone(me.pull_row(case, 1))

    def test_summary_shares_and_report(self):
        rows = [dict(me.pull_row(recorded_case(extra_cost=40.0), 1), band="1"),
                dict(me.pull_row(recorded_case(gain=100.0), 1), band="1")]
        s = me.summary(rows)
        self.assertEqual(s["pulls"], 2)
        self.assertAlmostEqual(sum(p["share"] for p in s["parts"].values()), 1.0)
        text = me.report([dict(zone="Maraudon", session="2026-12-18", pulls=rows, replayable=3)])
        for words in ("| Maraudon 2026-12-18 | 2 (3) |", "| All runs  | 2 (3) |", "Mana Potion 100",
                      f"| {ps.STRIKE} | 4 | 4.0 | 15 | 15 |"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
