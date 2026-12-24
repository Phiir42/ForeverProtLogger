"""Where your casts and the advice disagree (pipeline/play_disagreements.py) and its report
(pipeline/disagreement_report.py): the edits that value a disagreement, the idle check, the mana carried between
pulls, the verdicts and their order, the report text, and a run of the whole analysis on the replay fixture."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import checkout_paths  # noqa: F401
from types import SimpleNamespace

from model import pull_rules as pr
from model import pull_sim as ps
import test_pull_sim as tps
from pipeline import disagreement_report as dr
from pipeline import play_disagreements as pd

HERE = os.path.dirname(os.path.abspath(__file__))
SPELLS = {"Holy Shield": pr.Spell(cost=135, cooldown=10.0), "Consecration": pr.Spell(cost=288, cooldown=8.0),
          "Holy Strike": pr.Spell(cost=15, cooldown=10.0), "Seal of Fury": pr.Spell(cost=126),
          "Judgement": pr.Spell(cost=67, cooldown=8.0, gcd=0.0)}
TM = pd.Timing(SPELLS, 1.0)


def inst(kind, yours, advice, t, cast_index=None):
    return pd.Instance(kind, yours, advice, t, cast_index=cast_index)


class ApplyTest(unittest.TestCase):
    CASTS = [(0.0, "Seal of Fury", None), (1.5, "Consecration", None), (3.0, "Holy Strike", 0),
             (6.0, "Holy Shield", None), (7.5, "Judgement", 0)]

    def test_no_change_keeps_the_recorded_casts(self):
        self.assertEqual(pd.apply(self.CASTS, [], TM, 30.0), self.CASTS)

    def test_idle_goes_into_the_gap_and_takes_the_later_cast_of_its_spell(self):
        # Holy Shield at 4.5 s (an unused global cooldown) puts your 6.0 s Holy Shield on cooldown: that one goes.
        out = pd.apply(self.CASTS, [inst("idle", None, "Holy Shield", 4.5)], TM, 30.0)
        self.assertEqual([(t, n) for t, n, _ in out],
                         [(0.0, "Seal of Fury"), (1.5, "Consecration"), (3.0, "Holy Strike"), (4.5, "Holy Shield"),
                          (7.5, "Judgement")])

    def test_instead_puts_yours_after_it_and_pushes_the_chain(self):
        # Holy Shield in place of Consecration at 1.5 s: Consecration moves to 3.0, Holy Strike to 4.5, and your own
        # Holy Shield at 6.0 is on cooldown, so the two swapped places. The off-GCD Judgement keeps its time.
        out = pd.apply(self.CASTS, [inst("instead", "Consecration", "Holy Shield", 1.5, cast_index=1)], TM, 30.0)
        self.assertEqual([(round(t, 3), n) for t, n, _ in out],
                         [(0.0, "Seal of Fury"), (1.5, "Holy Shield"), (3.0, "Consecration"), (4.5, "Holy Strike"),
                          (7.5, "Judgement")])

    def test_extra_leaves_the_global_cooldown_unused(self):
        out = pd.apply(self.CASTS, [inst("extra", "Consecration", None, 1.5, cast_index=1)], TM, 30.0)
        self.assertNotIn("Consecration", [n for _, n, _ in out])
        self.assertEqual(len(out), len(self.CASTS) - 1)

    def test_casts_off_timing_in_the_recording_stay(self):
        # A recorded Holy Strike 0.5 s into the global cooldown is outside the simulator's timing; the change alone
        # must separate the two replays, so it stays where it was.
        casts = [(0.0, "Seal of Fury", None), (0.5, "Holy Strike", 0), (3.0, "Consecration", None)]
        out = pd.apply(casts, [inst("idle", None, "Holy Shield", 1.5)], TM, 30.0)
        self.assertIn((0.5, "Holy Strike", 0), out)

    def test_casts_pushed_past_the_end_go(self):
        casts = [(0.0, "Seal of Fury", None), (1.5, "Consecration", None)]
        out = pd.apply(casts, [inst("instead", "Seal of Fury", "Holy Shield", 0.0, cast_index=0)], TM, 2.0)
        self.assertEqual([n for _, n, _ in out], ["Holy Shield", "Seal of Fury"])


    def test_a_substitution_whose_cast_was_pushed_out_is_skipped(self):
        # Holy Shield in place of both seals: the first change pushes the second seal past the end of the pull, so the
        # second change has no cast left to replace and is not counted.
        casts = [(3.0, "Seal of Fury", None), (3.2, "Judgement", 0), (4.5, "Seal of Fury", None)]
        group = [inst("instead", "Seal of Fury", "Holy Shield", 3.0, cast_index=0),
                 inst("instead", "Seal of Fury", "Holy Shield", 4.5, cast_index=2)]
        out, applied = pd.apply_counted(casts, group, TM, 4.8)
        self.assertEqual([n for _, n, _ in out], ["Holy Shield", "Judgement", "Seal of Fury"])
        self.assertEqual(applied, group[:1])

    def test_only_the_idle_moments_that_stay_in_count(self):
        # Consecration has an 8 s cooldown: of two idle moments 2 s apart only the first can be cast.
        casts = [(0.0, "Seal of Fury", None)]
        group = [inst("idle", None, "Consecration", 2.0), inst("idle", None, "Consecration", 4.0)]
        out, applied = pd.apply_counted(casts, group, TM, 30.0)
        self.assertEqual([n for _, n, _ in out], ["Seal of Fury", "Consecration"])
        self.assertEqual(applied, group[:1])

    def test_a_seal_the_change_put_up_is_not_cast_again_until_it_ends(self):
        # The recording has no seal, so the advice asks for one at every idle moment. The one at 2.0 s lasts to 32.0 s.
        group = [inst("idle", None, "Seal of Fury", t) for t in (2.0, 3.5, 31.0, 32.5)]
        out, applied = pd.apply_counted([(0.0, "Holy Shield", None)], group, TM, 60.0)
        self.assertEqual([(t, n) for t, n, _ in out],
                         [(0.0, "Holy Shield"), (2.0, "Seal of Fury"), (32.5, "Seal of Fury")])
        self.assertEqual(applied, [group[0], group[3]])

    def test_your_cast_stays_when_the_seal_it_would_give_way_to_is_up(self):
        casts = [(2.0, "Holy Strike", 0), (13.0, "Holy Strike", 0)]
        group = [inst("instead", "Holy Strike", "Seal of Fury", t, cast_index=k) for k, (t, _, _) in enumerate(casts)]
        out, applied = pd.apply_counted(casts, group, TM, 30.0)
        self.assertEqual([(round(t, 3), n) for t, n, _ in out],
                         [(2.0, "Seal of Fury"), (3.5, "Holy Strike"), (13.5, "Holy Strike")])
        self.assertEqual(applied, group[:1])

    def test_your_own_late_cast_of_the_seal_goes(self):
        # You put the seal up at 5.0 s; the change puts it up at 2.0 s instead. Your refresh at 40.0 s stays.
        casts = [(5.0, "Seal of Fury", None), (6.5, "Holy Strike", 0), (40.0, "Seal of Fury", None)]
        out = pd.apply(casts, [inst("idle", None, "Seal of Fury", 2.0)], TM, 60.0)
        self.assertEqual([(t, n) for t, n, _ in out],
                         [(2.0, "Seal of Fury"), (6.5, "Holy Strike"), (40.0, "Seal of Fury")])

    def test_a_seal_you_replaced_with_another_is_cast_again(self):
        casts = [(5.0, "Seal of the Crusader", None)]
        group = [inst("idle", None, "Seal of Fury", 2.0), inst("idle", None, "Seal of Fury", 8.0)]
        out, applied = pd.apply_counted(casts, group, TM, 30.0)
        self.assertEqual([n for _, n, _ in out], ["Seal of Fury", "Seal of the Crusader", "Seal of Fury"])
        self.assertEqual(applied, group)


class IdleTest(unittest.TestCase):
    def test_gap_needs_reaction_and_room_before_your_next_cast(self):
        casts = [(0.0, 1.5), (5.0, 6.5)]
        self.assertTrue(pd._gcd_idle(casts, 2.0, 1.5, 0.3))        # ready at 1.5, next at 5.0
        self.assertFalse(pd._gcd_idle(casts, 1.6, 1.5, 0.3))       # inside your reaction time
        self.assertFalse(pd._gcd_idle(casts, 4.0, 1.5, 0.3))       # would push your 5.0 s cast


def run_effect(effect, later=3, drink_s=0.0, **extra):
    """A run_mana.effect record over a run of 50,000 threat and 10,000 damage taken."""
    return dict(dict(pulls=7, later=later, drink_s=drink_s, by_source={},
                     effect=dict(dict(survival=0.0, lowest=0.0, taken=0.0, threat=0.0, dealt=0.0, low=0.0, empty=0.0,
                                      skipped=0.0), **effect),
                     noise=dict(survival=0.01, lowest=0.001, taken=10.0, threat=100.0, dealt=50.0, low=0.1, empty=0.1,
                                skipped=0.1),
                     base=dict(survival=3.0, lowest=0.7, taken=10000.0, threat=50000.0, dealt=20000.0)), **extra)


def item(effect, base=None, noise=None, run=None, **extra):
    base = base or dict(lowest=0.0, taken=10000.0, threat=50000.0)
    out = dict(band="1 attacker", kind="idle", yours=None, advice="Holy Shield", pulls=4, instances=8,
               effect=dict(dict(lowest=0.0, taken=0.0, threat=0.0, dealt=0.0, mana_end=0.0), **effect), base=base,
               noise=noise or dict(lowest=0.001, taken=10.0, threat=100.0), corrected_threat=None,
               log_miss=dict(lowest=0.01, taken=100.0, threat=500.0), log_total=dict(taken=10000.0, threat=50000.0),
               run=run, flagged=dict(reasons={}, share=0.0), agree=1.0)
    out.update(extra)
    out["pull_decided"] = pd.deciding(out["effect"], out["base"], out["noise"])
    measured = run or out
    out["decided"] = pd.deciding(measured["effect"], measured["base"], measured["noise"])
    if out["corrected_threat"] is None:
        out["corrected_threat"] = measured["effect"].get("threat", 0.0)
    return out


class VerdictTest(unittest.TestCase):
    def test_equivalent_under_tolerance(self):
        it = item(dict(threat=500.0))           # 1% of 50,000: under the 2% tolerance
        self.assertEqual(pd.verdict(it, {})[0], "equivalent")

    def test_equivalent_inside_trial_noise(self):
        it = item(dict(threat=3000.0), noise=dict(lowest=0.001, taken=10.0, threat=4000.0))
        self.assertEqual(pd.verdict(it, {})[0], "equivalent")

    def test_likely_improvement(self):
        self.assertEqual(pd.verdict(item(dict(threat=3000.0)), {})[0], "likely improvement")

    def test_simulator_error_when_spell_values_erase_it(self):
        it = item(dict(threat=3000.0), corrected_threat=400.0)
        self.assertEqual(pd.verdict(it, {})[0], "simulator error")

    def test_simulator_error_when_the_replay_misses_these_pulls(self):
        it = item(dict(threat=3000.0), log_miss=dict(lowest=0.01, taken=100.0, threat=20000.0))
        self.assertEqual(pd.verdict(it, {})[0], "simulator error")

    def test_advice_losing_in_its_own_replay(self):
        self.assertEqual(pd.verdict(item(dict(threat=-3000.0), agree=0.0), {})[0], "simulator error")

    def test_the_whole_run_decides_over_its_own_pulls(self):
        """A change that wins its own pulls but whose spent mana costs more in the later pulls is better as you
        played; one level on its pulls that wins through the mana it keeps is decided by the run as well."""
        spends = item(dict(threat=3000.0, mana_end=-400.0), run=run_effect(dict(threat=-2500.0)))
        out = pd.verdict(spends, {})
        self.assertEqual(out[0], pd.BETTER_YOURS)
        self.assertIn("3 later pulls", out[1])
        keeps = item(dict(threat=200.0, mana_end=300.0), run=run_effect(dict(threat=4000.0)))
        self.assertEqual(pd.verdict(keeps, {})[0], "likely improvement")
        washed = item(dict(threat=3000.0), run=run_effect(dict(threat=300.0)))
        self.assertEqual(pd.verdict(washed, {})[0], "equivalent")

    def test_a_change_that_loses_its_own_pulls_and_the_run_is_a_simulator_error(self):
        it = item(dict(threat=-3000.0), agree=0.0, run=run_effect(dict(threat=-3000.0)))
        self.assertEqual(pd.verdict(it, {})[0], "simulator error")

    def test_a_missing_run_lowest_health_falls_to_the_next_measure(self):
        it = item(dict(threat=3000.0), run=run_effect(dict(lowest=None, threat=3000.0)))
        self.assertEqual(it["decided"][0], "threat")
        self.assertEqual(pd.weight(it, dict(taken=20000.0, threat=200000.0))[0], 3)

    def test_instance_flags_come_from_the_log_only(self):
        inst = pd.Instance("idle", None, "Holy Shield", 3.0, facts=dict(swinging=True, utility=[]))
        self.assertEqual(pd.flags(inst), [])

    def test_flagged_instances_are_missing_information(self):
        it = item(dict(threat=3000.0), flagged=dict(reasons={"not swinging": 6}, share=0.75))
        self.assertEqual(pd.verdict(it, {})[0], "missing information")

    def test_few_instances_cannot_conclude(self):
        it = item(dict(threat=3000.0), instances=1, pulls=1)
        self.assertEqual(pd.verdict(it, {})[0], "cannot conclude")

    def test_split_pulls_cannot_conclude(self):
        self.assertEqual(pd.verdict(item(dict(threat=3000.0), agree=0.5), {})[0], "cannot conclude")

    def test_lowest_health_decides_before_threat(self):
        it = item(dict(lowest=0.05, threat=-3000.0))
        self.assertEqual(it["decided"][0], "lowest")


class AgreementTest(unittest.TestCase):
    def test_unchanged_pulls_count_in_the_share(self):
        entries = [dict(effect=dict(threat=100.0)), dict(effect=dict(threat=0.0)), dict(effect=dict(threat=0.0))]
        self.assertAlmostEqual(pd._agreement(entries, ("threat", 100.0)), 0.333, places=3)


class OrderTest(unittest.TestCase):
    def test_survival_first_then_size_then_equivalent_last(self):
        run = dict(taken=20000.0, threat=200000.0)
        threat_big = item(dict(threat=12000.0))
        threat_small = item(dict(threat=5000.0))
        taken = item(dict(taken=-600.0))
        same = item(dict(threat=100.0))
        for it in (threat_big, threat_small, taken, same):
            it["weight"] = pd.weight(it, run)
        ranked = sorted([same, threat_small, taken, threat_big], key=pd.consequence)
        self.assertEqual(ranked, [taken, threat_big, threat_small, same])

    def test_a_pattern_seen_once_ranks_after_repeated_ones(self):
        run = dict(taken=20000.0, threat=200000.0)
        once = item(dict(lowest=-0.02), pulls=1, instances=2)     # passes the lowest-health tier from one pull
        repeated = item(dict(threat=8000.0))
        for it in (once, repeated):
            it["weight"] = pd.weight(it, run)
        self.assertEqual(sorted([once, repeated], key=pd.consequence), [repeated, once])


class ProbeTest(unittest.TestCase):
    def test_an_earlier_pick_is_paid_for_before_the_next_one_is_asked(self):
        """An off-global-cooldown Judgement the advice picks leaves less mana for the Seal of Fury after it; the
        pull's own mana is unchanged after the question."""
        sim = SimpleNamespace(now=5.0, gcd_ready=0.0, ready={}, mana=150.0, engaged=1, spells=SPELLS,
                              wake_at=lambda when: None)

        def advice(probe):
            for name in ("Judgement", "Seal of Fury"):
                if probe.mana >= SPELLS[name].cost:
                    probe.cast(name)

        shadow = pd.Shadow(advice, [5.0])
        shadow(sim)
        query, = shadow.queries
        self.assertEqual(query.wanted, ("Judgement",))       # 150 - 67 = 83 is short of the seal's 126
        self.assertEqual((sim.mana, query.mana), (150.0, 150.0))


def regen_case(casts, mana=300.0):
    """A one-enemy pull of the simulator's test character with known regeneration, as a replay case."""
    s = tps.setup(char=dict(MP5=10.0, SPI=100), values=dict(MANA_SPRING=0.0, REGEN_BASE=5.0, SPI_REGEN=0.1))
    return SimpleNamespace(setup=s, encounter=ps.Encounter(mobs=tps.mobs(1, swing=0.0), max_seconds=20),
                           start=ps.Start(mana=mana, seal=None), casts=casts, runs=2, seed=1)


class AffordTest(unittest.TestCase):
    def test_the_replay_skips_what_the_mana_cannot_pay_for(self):
        case = regen_case([(1.0, ps.GROUND, None), (2.5, ps.FURY, None), (4.0, ps.STRIKE, None)])
        totals, results = pd.replay(case)
        self.assertEqual(totals["skipped"], 1.0)                          # the seal: 300 - 288 leaves too little
        self.assertTrue(all(ps.FURY not in [n for _, n in r.casts] for r in results))
        self.assertFalse(any("mana short" in what for r in results for _, _, what in r.issues))

    def test_a_change_that_spends_mana_you_lack_loses_the_casts_it_cannot_pay_for(self):
        """The advice's Consecration in an unused moment takes the mana your later seal needed: the edited replay
        skips the seal instead of casting it without the mana (your Holy Strike follows before the mana would come),
        and the record counts it."""
        case = regen_case([(4.0, ps.FURY, None), (5.0, ps.STRIKE, None)], mana=300.0)
        base, _ = pd.replay(case)
        self.assertEqual(base["skipped"], 0.0)
        tm = pd.timing(case)
        (key, rec, edited), = pd.pattern_effects(case, [pd.Instance("idle", None, ps.GROUND, 1.0)], tm, base)
        self.assertIn((1.0, ps.GROUND, None), edited)
        self.assertEqual(key, ("idle", None, ps.GROUND))
        self.assertEqual(rec["skipped"], 1.0)
        self.assertGreater(rec["effect"]["mana_end"], -288.0 - 1e-6)     # the seal's 126 was never spent


class ReportTest(unittest.TestCase):
    def doc(self, patterns):
        pulls = [dict(index=1, start="2026-12-18T19:40:00", band="1 attacker", engaged=True, seconds=10.0, mobs=1,
                      replay=dict(threat=4000.0, taken=300.0, lowest=0.9, mana_end=500.0, skipped=1.0, delayed=0.5),
                      casts={"Holy Shield": 4, "Seal of Fury": 6},
                      advice={w: dict(threat=5000.0, taken=280.0, lowest=0.9, mana_end=300.0)
                              for w in ("instant", "delayed", "from first action")}),
                 dict(index=2, start="2026-12-18T19:42:00", band="1 attacker", engaged=False, seconds=5.0, mobs=1,
                      replay=dict(threat=0.0, taken=30.0, lowest=0.95, mana_end=900.0),
                      advice={w: dict(threat=700.0, taken=30.0, lowest=0.95, mana_end=800.0)
                              for w in ("instant", "delayed", "from first action")})]
        return dict(zone="The Temple of Atal'Hakkar", session="2026-12-18T19:39:52", reaction=0.3, pulls=pulls,
                    spell_ratios={"holy_shield": dict(log=1000, replay=1300, ratio=1.3)},
                    block_ratio=dict(log=10, replay=12.0, ratio=1.2), patterns=patterns)

    def test_report_names_what_you_did_the_difference_and_the_verdict(self):
        it = item(dict(threat=3000.0))
        it.update(weight=[2, 3.0], verdict="likely improvement", why="the advice does better on 100% of the 4 pulls",
                  skipped=2.0, delayed=0.0,
                  examples=dict(pull=1, start="2026-12-18T19:40:00", seconds=10.0, mobs=1,
                                instances=[dict(t=2.0, mana=0.4, swinging=True, alive=1, attacking=1, utility=[])]))
        text = "\n".join(dr.run_lines(self.doc([it])))
        for words in ("Where your play and the advice disagreed", "What you did (log)", "Estimated difference",
                      "Evidence", "likely improvement", "Holy Shield damage in that replay is 1.30 times",
                      "1 had no swing, cast or hit", "1.0 of your 10 casts were skipped and 0.5 delayed",
                      "the change makes +2.0 casts skip and +0.0 wait for mana or a seal"):
            self.assertIn(words, text)

    def test_report_gives_the_whole_run_and_the_carry_check(self):
        it = item(dict(threat=3000.0), run=run_effect(dict(threat=-2500.0, low=1.5), drink_s=12.0))
        it.update(weight=[2, 3.0], verdict=pd.BETTER_YOURS, why="the advice is better on the 4 pulls", skipped=0.0,
                  delayed=0.0, examples=dict(pull=1, start="2026-12-18T19:40:00", seconds=10.0, mobs=1,
                                             instances=[dict(t=2.0, mana=0.4, swinging=True, alive=1, attacking=1,
                                                             utility=[])]))
        doc = self.doc([it])
        vs = dict(survival=[-0.1, 0.05], lowest=[0.01, 0.005], least=[0.02, 0.01], taken=[-200.0, 50.0],
                  threat=[900.0, 400.0], dealt=[100.0, 50.0], wait=[0.0, 0.0], time=[0.0, 0.0], low=[1.0, 0.5],
                  empty=[0.0, 0.0], deaths=[0.0, 0.0])
        yours = dict(survival=3.0, lowest=0.7, least=0.5, taken=10000.0, threat=50000.0, dealt=20000.0, deaths=0.0,
                     wait=0.0, time=600.0, low=2.0, empty=0.0)
        doc["whole_run"] = {label: {"yours": yours, **{w: dict(yours, vs_yours=vs) for w in pd.rm.WAYS[1:]}}
                            for label, _ in pd.rm.DRINKS}
        doc["carry_check"] = dict(pulls=7, carry=[-188.0, 194.0], gap=[-3.0, 13.0], top=2111, outside=[13.3, 0.0],
                                  runs=1)
        text = "\n".join(dr.run_lines(doc))
        for words in ("The advice against your casts over the whole run", "No drinking:", "Drinking:",
                      "| Threat | 50,000 | +900 ± 400 | +900 ± 400 |", "Run time, pulls and drinking (s)",
                      "open the 7 pulls after each run's first -188 mana", "Over the whole run, your mana carried",
                      "of the 7 pulls it changed, 3 of them later pulls", "would drink about +12 s more",
                      "changes the pulls you open under 30% mana by +1.5", pd.BETTER_YOURS,
                      "| +6% | -5% | +0% | +0.0 pts |"):
            self.assertIn(words, text)

    def test_after_run_figure_counts_pulls_without_action(self):
        rows = dr.advice_table(self.doc([]))
        # All pulls: (5000 + 700 - 4000) / 4000 = +42%; acted pulls only: +25%.
        self.assertIn("| 1 attacker | 2 (1) | +42% | +25% | +25% | +25% |", rows[2])

    def test_recurring_patterns_and_spell_checks(self):
        it = item(dict(threat=3000.0))
        it.update(verdict="likely improvement")
        doc = self.doc([it])
        text = "\n".join(dr.recurring_lines([doc, dict(doc, session="2026-12-19T19:00:00")]))
        self.assertIn("| 1 attacker | nothing → Holy Shield | 2 |", text)
        self.assertIn("Holy Shield 1.30, 1.30", text)
        self.assertIn("+6% (its pulls), +6% (its pulls)", text)        # run files without the whole run
        it["run"] = run_effect(dict(threat=-2500.0))
        text = "\n".join(dr.recurring_lines([doc, dict(doc, session="2026-12-19T19:00:00")]))
        self.assertIn("| -5%, -5% |", text)                         # the whole-run threat beside its verdicts

    def test_one_trial_shows_no_uncertainty(self):
        from pipeline import whole_run_mana as wm
        self.assertEqual(wm._cell([500.0, None], 10000.0, pct=True), "+5.0%")
        self.assertEqual(wm._cell([500.0, 100.0], 10000.0, pct=True), "+5.0% ± 1.0")


class RecurringTest(unittest.TestCase):
    def test_a_source_must_be_off_in_every_run(self):
        runs = [dict(spell_ratios={"holy_shield": dict(replay=10, log=8, ratio=1.25)}, block_ratio={}),
                dict(spell_ratios={"holy_shield": dict(replay=10, log=8, ratio=1.25)}, block_ratio={}),
                dict(spell_ratios={}, block_ratio={})]
        self.assertTrue(dr.consistent_ratio_lines(runs)[0].startswith("No damage source"))
        self.assertFalse(dr.consistent_ratio_lines(runs[:2])[0].startswith("No damage source"))


def run_doc(session="2026-12-18T19:39:52", zone="Zone"):
    return dict(format=pd.FORMAT, zone=zone, session=session, reaction=0.3, pulls=[], spell_ratios={}, block_ratio={},
                patterns=[])


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name)
        dr.folder(self.work).mkdir(parents=True)
        (self.work / "after-run" / "rows").mkdir(parents=True)
        (self.work / "dungeon-history.json").write_text(json.dumps(dict(sessions={})), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_logout_adds_pack_readings_to_a_finished_run_once(self):
        doc = run_doc()
        name = dr.run_id(doc["session"], doc["zone"])
        sessions = {doc["session"]: dict(rows=[dict(zone=doc["zone"], t0=100, t1=110)] * 20)}
        path = dr.folder(self.work) / f"{name}.json"
        (self.work / "after-run" / "rows" / f"{name}.json").write_text("{}")
        doc["pack"] = dict(matched=0, starts=[])
        path.write_text(json.dumps(doc))
        with mock.patch.object(dr.pack_replay, "available", return_value=[100]):
            self.assertEqual(len(dr.pending(self.work, sessions)), 1)
            doc["pack"]["starts"] = [100]
            path.write_text(json.dumps(doc))
            self.assertEqual(dr.pending(self.work, sessions), [])
        with mock.patch.object(dr.pack_replay, "available", return_value=[]):
            self.assertEqual(dr.pending(self.work, sessions), [])

    def test_the_retry_state_is_not_a_run(self):
        doc = run_doc()
        (dr.folder(self.work) / f"{dr.run_id(doc['session'], doc['zone'])}.json").write_text(json.dumps(doc))
        (dr.folder(self.work) / "state.json").write_text(json.dumps(dict(failures={"x": 1})))
        self.assertEqual(dr.load_runs(self.work), [doc])
        self.assertIsNotNone(dr.write_report(self.work))

    def test_a_run_file_without_its_report_section_is_due_and_published(self):
        doc = run_doc()
        name = dr.run_id(doc["session"], doc["zone"])
        (dr.folder(self.work) / f"{name}.json").write_text(json.dumps(doc))
        md = self.work / "after-run" / f"{name}.md"
        md.write_text("# After the run\n")
        self.assertTrue(dr.due(self.work))
        dr.publish(self.work)
        self.assertIn(dr.HEADING, md.read_text())
        self.assertTrue((self.work / dr.REPORT).exists())
        self.assertFalse(dr.due(self.work))

    def test_nothing_is_due_without_the_history(self):
        # The job reads dungeon-history.json before it publishes; starting it without one fails every time.
        doc = run_doc()
        (dr.folder(self.work) / f"{dr.run_id(doc['session'], doc['zone'])}.json").write_text(json.dumps(doc))
        (self.work / "dungeon-history.json").unlink()
        self.assertFalse(dr.due(self.work))

    def test_a_job_stopped_before_the_index_is_due_again(self):
        doc = run_doc()
        name = dr.run_id(doc["session"], doc["zone"])
        (dr.folder(self.work) / f"{name}.json").write_text(json.dumps(doc))
        (self.work / "after-run" / f"{name}.md").write_text("# After the run\n")
        with mock.patch.object(dr.rp, "write_index", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                dr.publish(self.work)
        self.assertTrue(dr.due(self.work))
        dr.publish(self.work)
        self.assertIn(dr.HEADING, (self.work / "after-run.md").read_text())
        self.assertFalse(dr.due(self.work))

    def test_an_unreadable_run_file_is_never_due(self):
        (dr.folder(self.work) / "broken.json").write_text("{not json")
        self.assertFalse(dr.due(self.work))

    def test_a_reanalysed_run_replaces_its_section(self):
        doc = run_doc()
        name = dr.run_id(doc["session"], doc["zone"])
        path = dr.folder(self.work) / f"{name}.json"
        md = self.work / "after-run" / f"{name}.md"
        path.write_text(json.dumps(doc))
        md.write_text("# After the run\n\nbody\n")
        dr.publish(self.work)
        path.write_text(json.dumps(dict(doc, reaction=0.65)))
        self.assertTrue(dr.due(self.work))
        dr.publish(self.work)
        text = md.read_text()
        self.assertEqual(text.count(dr.HEADING), 1)
        self.assertIn("0.65", text)
        self.assertTrue(text.startswith("# After the run\n\nbody\n"))
        self.assertFalse(dr.due(self.work))

    def put(self, session):
        doc = run_doc(session=session)
        name = dr.run_id(doc["session"], doc["zone"])
        (dr.folder(self.work) / f"{name}.json").write_text(json.dumps(doc))
        (self.work / "after-run" / f"{name}.md").write_text("# After the run\n")
        return doc

    def test_an_unwritable_state_file_still_publishes_and_names_the_same_work(self):
        self.put("2026-12-18T19:39:52")
        real = dr.write_atomic

        def refuse_state(path, text):
            if Path(path).name == dr.STATE:
                raise PermissionError(path)
            return real(path, text)
        with mock.patch.object(dr, "write_atomic", side_effect=refuse_state), \
                mock.patch.object(dr.fpl_common, "load_constants", return_value={}), \
                mock.patch("traceback.print_exc"):
            key = dr.due_key(self.work)
            dr.auto(self.work)
            self.assertTrue((self.work / dr.REPORT).exists())
            self.assertEqual(dr.due_key(self.work), key)    # the watcher won't start it again (Watcher test)

    def test_an_unchanged_older_run_is_not_rewritten(self):
        self.put("2026-12-18T19:39:52")
        dr.publish(self.work)
        newer = self.put("2026-12-19T20:00:00")
        with mock.patch.object(dr, "write_section", wraps=dr.write_section) as spy:
            dr.publish(self.work)
        self.assertEqual([c.args[0]["session"] for c in spy.call_args_list], [newer["session"]])
        self.assertFalse(dr.due(self.work))

    def test_a_section_that_fails_does_not_stop_the_others(self):
        older = self.put("2026-12-18T19:39:52")
        self.put("2026-12-19T20:00:00")
        real = dr.write_section

        def refuse(doc, work):
            if doc["session"] == older["session"]:
                raise PermissionError("read-only")
            return real(doc, work)
        with mock.patch.object(dr, "write_section", side_effect=refuse), mock.patch("traceback.print_exc"):
            dr.publish(self.work)
        key = dr.due_key(self.work)
        self.assertEqual([k for k, *_ in key[2]], [dr.run_id(older["session"], "Zone")])
        self.assertIn(dr.HEADING, (self.work / "after-run.md").read_text())   # the newer run's section is the index

    def test_a_run_that_fails_to_render_does_not_stop_newer_runs(self):
        bad = dict(run_doc(session="2026-12-17T19:00:00"), patterns=[dict(band=None)])   # loads, can't render
        name = dr.run_id(bad["session"], bad["zone"])
        (dr.folder(self.work) / f"{name}.json").write_text(json.dumps(bad))
        (self.work / "after-run" / f"{name}.md").write_text("# After the run\n")
        newer = self.put("2026-12-19T20:00:00")
        with mock.patch("traceback.print_exc"):
            dr.publish(self.work)
        md = self.work / "after-run" / f"{dr.run_id(newer['session'], 'Zone')}.md"
        self.assertIn(dr.HEADING, md.read_text())

    def test_a_run_whose_report_appears_later_is_published_then(self):
        doc = run_doc()
        name = dr.run_id(doc["session"], doc["zone"])
        (dr.folder(self.work) / f"{name}.json").write_text(json.dumps(doc))
        dr.publish(self.work)                        # no after-run report yet
        md = self.work / "after-run" / f"{name}.md"
        before = dr.due_key(self.work)
        md.write_text("# After the run\n")
        self.assertNotEqual(dr.due_key(self.work), before)    # new work for the watcher
        dr.publish(self.work)
        self.assertIn(dr.HEADING, md.read_text())

    def test_a_state_file_of_the_wrong_shape_is_read_as_empty(self):
        self.put("2026-12-18T19:39:52")
        for bad in ([], dict(published=None, failures=[], empty={}), dict(published={"x": 1}, failures={"y": "2"})):
            (dr.folder(self.work) / dr.STATE).write_text(json.dumps(bad))
            self.assertIsNotNone(dr.due_key(self.work))
            dr.publish(self.work)
            self.assertFalse(dr.due(self.work))

    def test_malformed_patterns_of_an_older_run_leave_the_recurring_lines(self):
        older = dict(run_doc(session="2026-12-17T19:00:00"), patterns=[dict(band=None)])
        lines = dr.recurring_lines([older, run_doc()])
        self.assertEqual(lines[0], "## Across runs")

    def test_a_run_file_of_an_earlier_format_is_analysed_again(self):
        """Run files written before the replay skipped unaffordable casts are not runs: pending treats them as damaged
        and analyses the run again."""
        self.assertTrue(dr.is_run(run_doc()))
        self.assertFalse(dr.is_run(dict(run_doc(), format=1)))
        self.assertFalse(dr.is_run({k: v for k, v in run_doc().items() if k != "format"}))

    def test_null_fields_are_not_a_run(self):
        doc = dict(run_doc(), pulls=None)
        (dr.folder(self.work) / "nulls.json").write_text(json.dumps(doc))
        self.assertEqual(dr.load_runs(self.work), [])

    def test_a_document_without_the_report_fields_is_not_a_run(self):
        (dr.folder(self.work) / "partial.json").write_text(json.dumps(dict(session="2026-12-18T19:39:52")))
        self.assertEqual(dr.load_runs(self.work), [])
        self.assertFalse(dr.due(self.work))


class AutoTest(unittest.TestCase):
    def test_a_damaged_run_file_leaves_its_run_pending(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "after-run" / "rows").mkdir(parents=True)
            dr.folder(work).mkdir()
            (work / "dungeon-history.json").write_text(json.dumps(dict(sessions={})), encoding="utf-8")
            run = dict(session="2026-12-18T19:39:52", zone="Zone", pulls=12, end=0)
            name = dr.run_id(run["session"], run["zone"])
            (work / "after-run" / "rows" / f"{name}.json").write_text("{}")
            (dr.folder(work) / f"{name}.json").write_text("{")
            with mock.patch.object(dr.rp, "finished_runs", return_value=[run]):
                self.assertEqual([r["session"] for r in dr.pending(work)], [run["session"]])

    def test_a_run_file_that_cannot_render_or_names_another_run_leaves_it_pending(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "after-run" / "rows").mkdir(parents=True)
            dr.folder(work).mkdir()
            (work / "dungeon-history.json").write_text(json.dumps(dict(sessions={})), encoding="utf-8")
            run = dict(session="2026-12-18T19:39:52", zone="Zone", pulls=12, end=0)
            name = dr.run_id(run["session"], run["zone"])
            (work / "after-run" / "rows" / f"{name}.json").write_text("{}")
            for bad in (dict(run_doc(), pulls=[None]), dict(run_doc(), spell_ratios={"white": None}),
                        run_doc(zone="Another")):
                (dr.folder(work) / f"{name}.json").write_text(json.dumps(bad))
                with mock.patch.object(dr.rp, "finished_runs", return_value=[run]):
                    self.assertEqual(len(dr.pending(work)), 1, bad)

    def test_malformed_names_and_ratios_leave_the_recurring_lines(self):
        good = item(dict(threat=3000.0))
        good.update(verdict="likely improvement")
        bad = dict(good, yours=[])
        runs = [dict(run_doc(session="2026-12-17T19:00:00"), patterns=[bad], spell_ratios={"white": None}),
                dict(run_doc(), patterns=[good], spell_ratios={"white": dict(replay=1, log=1, ratio=1.0)})]
        self.assertEqual(dr.recurring_lines(runs)[0], "## Across runs")

    def test_a_run_without_a_replayable_pull_is_not_tried_again(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "after-run" / "rows").mkdir(parents=True)
            (work / "dungeon-history.json").write_text(json.dumps(dict(sessions={})), encoding="utf-8")
            run = dict(session="2026-12-18T19:39:52", zone="Zone", pulls=12, end=0)
            (work / "after-run" / "rows" / f"{dr.run_id(run['session'], run['zone'])}.json").write_text("{}")
            with mock.patch.object(dr.rp, "finished_runs", return_value=[run]), \
                    mock.patch.object(dr, "run_file", return_value=None), \
                    mock.patch.object(dr.fpl_common, "load_constants", return_value={}):
                self.assertEqual(dr.auto(work), 0)
                self.assertEqual(dr.pending(work), [])

    def test_a_failing_run_is_counted_and_skipped_after_retries(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "after-run" / "rows").mkdir(parents=True)
            (work / "dungeon-history.json").write_text(json.dumps(dict(sessions={})), encoding="utf-8")
            run = dict(session="2026-12-18T19:39:52", zone="Zone", pulls=12, end=0)
            (work / "after-run" / "rows" / f"{dr.run_id(run['session'], run['zone'])}.json").write_text("{}")
            with mock.patch.object(dr.rp, "finished_runs", return_value=[run]), \
                    mock.patch.object(dr, "run_file", side_effect=RuntimeError("no log")), \
                    mock.patch.object(dr.fpl_common, "load_constants", return_value={}), \
                    mock.patch("traceback.print_exc"):
                for _ in range(dr.RETRIES + 1):
                    self.assertEqual(dr.auto(work), 0)
                self.assertEqual(dr.pending(work), [])


class FixtureRun(unittest.TestCase):
    """The whole analysis on the replay fixture's 8 Maraudon pulls."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "result.json")
            run = subprocess.run([sys.executable, os.path.join(HERE, "disagreement_fixture.py"), out],
                                 env={**os.environ, "TZ": "EST5EDT", "PYTHONHASHSEED": "0"},
                                 capture_output=True, text=True, timeout=900, check=False)
            if run.returncode:
                raise AssertionError(f"disagreement_fixture.py failed:\n{run.stderr[-3000:]}")
            with open(out, encoding="utf-8") as fh:
                cls.result = json.load(fh)

    def test_asking_the_advice_casts_nothing(self):
        for drift, queries in self.result["drift"]:
            self.assertGreater(queries, 0)
            self.assertLess(drift, 1e-6)

    def test_no_change_replays_your_casts(self):
        self.assertTrue(self.result["unchanged"])

    def test_every_pattern_has_a_verdict_and_the_order_holds(self):
        patterns = self.result["doc"]["patterns"]
        self.assertTrue(patterns)
        verdicts = {"equivalent", "simulator error", pd.BETTER_YOURS, "missing information", "likely improvement",
                    "cannot conclude"}
        self.assertTrue(all(p["verdict"] in verdicts for p in patterns))
        keys = [pd.consequence(p) for p in patterns]
        self.assertEqual(keys, sorted(keys))
        self.assertTrue(all((p["decided"] is None) == (p["verdict"] == "equivalent") for p in patterns))

    def test_every_pull_is_analysed(self):
        doc = self.result["doc"]
        self.assertEqual(len(doc["pulls"]), 8)
        self.assertTrue(all(p["engaged"] for p in doc["pulls"]))
        self.assertIn("holy_shield", doc["spell_ratios"])

    def test_the_whole_run_of_your_casts_anchored_to_the_log_is_the_one_pull_replay(self):
        """Without drinking your casts' chain opens every pull at its recorded mana, so its totals are the per-pull
        replays' (the same dice); every pattern carries its whole-run effect, and the carry check reads the log."""
        doc = self.result["doc"]
        dry = doc["whole_run"]["no drinking"]
        self.assertEqual(set(dry), set(pd.rm.WAYS))
        self.assertEqual(set(doc["whole_run"]), {label for label, _ in pd.rm.DRINKS})
        self.assertAlmostEqual(dry["yours"]["threat"], sum(p["replay"]["threat"] for p in doc["pulls"]), places=2)
        self.assertAlmostEqual(dry["yours"]["taken"], sum(p["replay"]["taken"] for p in doc["pulls"]), places=2)
        self.assertEqual(dry["yours"]["wait"], 0.0)
        self.assertGreaterEqual(doc["whole_run"]["drinking"]["yours"]["wait"], 0.0)
        self.assertTrue(all(p["run"] is not None and p["run"]["pulls"] >= 1 for p in doc["patterns"]))
        self.assertEqual(doc["carry_check"]["pulls"], 7)

    def test_the_replay_of_your_casts_rarely_lacks_the_mana_you_had(self):
        """Your casts all went out in game; the replay's mana skips or delays only a few of them (0.7 skipped and 1.8
        delayed of 143 on this fixture when written), and every record says how many."""
        doc = self.result["doc"]
        self.assertEqual(doc["format"], pd.FORMAT)
        casts = sum(sum(p["casts"].values()) for p in doc["pulls"])
        lost = sum(p["replay"]["skipped"] + p["replay"]["delayed"] for p in doc["pulls"])
        self.assertLess(lost, 0.05 * casts)
        self.assertTrue(all("skipped" in p and "delayed" in p for p in doc["patterns"]))


if __name__ == "__main__":
    unittest.main()
