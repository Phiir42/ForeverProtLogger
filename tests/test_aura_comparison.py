"""The paired aura comparison, its extra trials near the tie boundary and what each aura does for the group
(pipeline/aura_comparison.py)."""
from dataclasses import replace
from functools import lru_cache
import math
import random
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import aura_comparison as auras
from pipeline import boss_auras as ba
from pipeline import event_report
from pipeline import live_encounters as le
from pipeline import rotation_cumulative as history
from pipeline import sampling_errors
from pipeline import survival_cost as sc
from test_pull_sim import mobs, setup

ORDER = (ps.JUDGE, ps.SHIELD, ps.FURY)
KEY = (ORDER, False)
CURVE = ps.PartyDamage((2.0, 8.0), (300.0, 900.0), 10.0, 90.0)


def cases(count=3, party=CURVE, **mob):
    """Pulls of different sizes and weights with the group healer."""
    sheet = setup(char=dict(HP=2500), values=dict(RET=True))
    out = []
    for i in range(count):
        enemies = tuple(replace(m, party=party, leave=None, **dict(dict(hp=2500.0), **mob)) for m in mobs(i + 1))
        out.append((1.0 + i / 2, le.healed((sheet, ps.Encounter(mobs=enemies), ps.Start(mana=sheet.char["MANA"])))))
    return out


def row(costs, effect_se=0., value=400., dps=150.):
    """A measured row whose survival cost comes from `costs`, one list of runs per pull of equal weight."""
    stats = [ps.run_stats(c) for c in costs]
    return dict(taken=100., seconds=30., threat=450., value=value, spend=0., dps=dps, lowest=None, lowest_se=None,
                survival=sum(s["mean"] for s in stats) / len(costs),
                survival_se=math.sqrt(sum(s["se"] ** 2 for s in stats)) / len(costs), healer_mana=0., group_taken=0.,
                effect_se=effect_se, paired_costs=[(1., list(c)) for c in costs])


def draws(lead, spread, seed, pulls=36, shared=.3):
    """measure() for two made-up auras: every run costs 1 +/- `shared` with the first and `lead` less with the second,
    and a run's own difference varies by `spread`."""
    def measure(second, block):
        out = []
        for p in range(pulls):
            rng = random.Random(f"{seed} {block} {p}")
            both = [(1 + rng.gauss(0, shared), rng.gauss(0, spread)) for _ in range(auras.BLOCK_RUNS)]
            out.append([base - (lead + own if second else 0) for base, own in both])
        return row(out)
    return measure


def outcome(measure, effect_se=0.):
    """(whether the second aura wins, runs a pull) under the shipped procedure."""
    def finish(rows):
        rows[1]["effect_se"] = effect_se
    rows, blocks = auras.play([False, True], measure, le.pooled, finish)
    return le.aura_pick(rows) is rows[1], len(blocks) * auras.BLOCK_RUNS


class Trials(unittest.TestCase):
    def test_a_lead_hidden_by_shared_rolls_is_found_by_pairing(self):
        measure = draws(.05, .02, 1)
        rows = [measure(False, 0), measure(True, 0)]
        unpaired = [{k: v for k, v in r.items() if k != "paired_costs"} for r in rows]
        self.assertIs(le.aura_pick(unpaired), unpaired[0])
        self.assertEqual(outcome(measure), (True, auras.BLOCK_RUNS))

    def test_a_clear_result_stops_at_once_and_a_close_one_reaches_the_limit(self):
        for lead, runs in ((-.10, 4), (0., 4), (.10, 4), (history.TAKEN_TOLERANCE, 64)):
            found = [outcome(draws(lead, .01 if lead != .02 else .3, s))[1] for s in range(5)]
            self.assertEqual(max(found) if runs == 64 else set(found), 64 if runs == 64 else {4}, lead)

    def test_few_pulls_need_more_trials_before_stopping(self):
        # One pull at 4 runs has 3 degrees of freedom; 30 are reached at 32 runs.
        self.assertEqual(outcome(draws(.10, .0, 1, pulls=1))[1], 32)
        self.assertEqual(outcome(draws(.10, .0, 1, pulls=10))[1], 4)

    def test_the_longer_comparison_starts_with_the_same_trials(self):
        seen = []

        def measure(second, block):
            seen.append((second, block))
            return draws(.02, .3, 2)(second, block)
        auras.play([False, True], measure, le.pooled, lambda rows: None)
        blocks = [b for second, b in seen if second]
        self.assertEqual(blocks, list(range(len(blocks))))
        self.assertEqual(blocks, [b for second, b in seen if not second])

    def test_extra_trials_do_not_favor_an_answer(self):
        """How often the second aura is picked with extra trials and with MAX_RUNS every time, from the same rolls, at
        true leads on both sides of the boundary and on it. The run-to-run spread is the largest measured on the
        recorded pulls (error at 4 runs 1.25% of the cost with 39 pulls), kept with a third of the pulls."""
        pulls, spread, n = 13, .0125 * math.sqrt(13 * 4), 80

        def fixed(measure):
            rows = [le.pooled([measure(arm, k) for k in range(auras.MAX_RUNS // auras.BLOCK_RUNS)])
                    for arm in (False, True)]
            return le.aura_pick(rows) is rows[1]
        for lead in (0., .01, .02, .03, .045):
            with self.subTest(lead=lead):
                extra = reference = 0
                for s in range(n):
                    measure = lru_cache(maxsize=None)(draws(lead, spread, s, pulls))
                    extra += outcome(measure)[0]
                    reference += fixed(measure)
                if lead == 0:
                    self.assertLessEqual(extra, 1)
                elif lead == .045:
                    self.assertGreaterEqual(extra, n - 2)
                self.assertLessEqual(abs(extra - reference), .1 * n, (extra, reference))

    def test_rows_without_a_survival_cost_play_one_block(self):
        bare = [(w, (sheet, replace(enc, healer=None, top_threat_share=0.), start)) for w, (sheet, enc, start) in cases()]
        found = le.aura_check(bare, KEY, .5, 3, 500)
        self.assertEqual(found["runs"], auras.BLOCK_RUNS)
        self.assertNotIn("lead", found)

    def test_identical_inputs_give_identical_results(self):
        first, second = (le.aura_check(cases(), KEY, .5, 3, 500) for _ in range(2))
        self.assertEqual(first, second)
        self.assertGreaterEqual(first["runs"], auras.BLOCK_RUNS)
        self.assertNotIn("paired_costs", first["rows"][0])
        self.assertNotIn("paired_costs", first["swapped"])


class Errors(unittest.TestCase):
    def test_pooled_rows_keep_every_paired_run(self):
        a, b = ([row([[1., 2.], [3., 4.]]), row([[5., 6.], [7., 8.]])], [row([[1.1, 2.]]), row([[1., 2.]])])
        self.assertEqual(le.pooled(a)["paired_costs"], [(1., [1., 2., 5., 6.]), (1., [3., 4., 7., 8.])])
        b[1].pop("paired_costs")
        self.assertNotIn("paired_costs", le.pooled(b))

    def test_pooled_rows_equal_one_row_of_all_the_runs(self):
        """Blocks of different length: the rates are totals over total seconds, not means of the blocks' rates."""
        with sampling_errors.recording() as recorder:
            sampling_errors.start_band("Single boss")
            blocks = [le.measure(cases(), KEY, .5, 4, 100 * k) for k in range(3)]
            whole = sampling_errors.pooled_sample([recorder.sample_of(b) for b in blocks]).row()
        found = le.pooled(blocks)
        for field, value in whole.items():
            self.assertAlmostEqual(found[field], value, places=9, msg=field)
        for field in set(blocks[0]) - set(whole) - {"priority", "reserve", "lowest_se", "survival_se"}:
            self.assertAlmostEqual(found[field], sum(b[field] for b in blocks) / 3, places=9, msg=field)

    def test_blocks_of_different_length_do_not_change_the_pick(self):
        def blocks(rates):
            return [dict(row([[1., 1.1]]), seconds=t, value=v, threat=v, dps=v, died=d)
                    for t, v, d in zip((10., 30.), rates, (0., .5))]
        ret, dev = le.pooled(blocks((90., 110.))), le.pooled(blocks((109., 109.)))
        self.assertEqual((ret["value"], ret["threat"], ret["dps"], ret["died"]), (105., 105., 105., .25))
        self.assertIs(le.aura_pick([ret, dev]), ret)

    def test_unsure_effects_leave_a_tie_and_no_further_trials(self):
        measure = draws(.05, .02, 1)
        self.assertEqual(outcome(measure, effect_se=.01), (True, 4))
        # A 5% lead with 4% standard error in what the aura does for the group is no lead.
        self.assertEqual(outcome(measure, effect_se=.04), (False, 4))

    def test_effects_widen_the_difference_error_and_nothing_else(self):
        a, b = row([[1., 1.2], [1., 1.1]]), row([[.9, 1.2], [1., 1.]], effect_se=.03)
        self.assertAlmostEqual(sc.survival_difference_se(a, b), math.hypot(sc.roll_se(a, b), .03))
        b.pop("effect_se")
        self.assertEqual(sc.survival_difference_se(a, b), sc.roll_se(a, b))


class GroupEffects(unittest.TestCase):
    def test_only_a_grouped_pull_and_an_armor_aura_spare_the_others(self):
        for _, (_, enc, _) in cases():
            self.assertGreater(auras.saved_on_others(enc, 500), 0)
            self.assertGreater(auras.saved_on_others(enc, 700), auras.saved_on_others(enc, 500))
            self.assertEqual(auras.saved_on_others(enc, 0), 0)
        for party in (None, ps.PartyDamage((), (), 10., 0.), ps.PartyDamage((1.,), (0.,), 10., 0.)):
            for _, (_, enc, _) in cases(party=party):
                self.assertEqual(auras.saved_on_others(enc, 500), 0)

    def test_every_kind_of_pull_has_its_measurements(self):
        one, two, five = (ps.Encounter(mobs=tuple(mobs(n))) for n in (1, 2, 5))
        boss = replace(two, mobs=(replace(two.mobs[0], boss=True), two.mobs[1]))
        kinds = [auras.pull_kind(e) for e in (one, two, five, boss)]
        self.assertEqual(kinds, ["1", "2-4", "5+", "boss"])
        for table in (auras.ON_OTHERS, auras.ON_YOU, auras.ANSWERED):
            self.assertEqual(sorted(table), sorted(kinds))

    def test_what_the_aura_spares_lowers_the_cost_at_the_healers_price(self):
        sheet, enc, start = cases()[1][1]
        runs = ps.simulate(sheet, enc, start, le.replay.policy_for(*KEY, sheet.spells), runs=2, seed=1)
        plain = sc.survival_costs(runs, enc, 2500)
        less = sc.survival_costs(runs, replace(enc, aura_saved=100.), 2500)
        for a, b in zip(plain, less):
            self.assertAlmostEqual(a - b, sc.TAKEN_RATE * 100 / 2500)

    def test_a_loose_enemy_is_charged_once(self):
        """The group's hits less those you would have taken: the simulator already gives you the enemy's swings."""
        sheet, enc, _ = cases()[1][1]
        result = mock.Mock(healing={}, lowest_share=1., health_min=2500., died_at=None, at_risk=10.)
        full, = sc.survival_costs([result], enc, 2500)
        net, = sc.survival_costs([result], replace(enc, loose_net=1 - auras.MOVED), 2500)
        yours = 10. * sc.group_swing_rate(enc) * auras.MOVED
        self.assertAlmostEqual(full - net, sc.TAKEN_RATE * yours / 2500)
        self.assertGreater(net, 0)

    def test_recorded_hits_keep_their_size_whatever_lands_with_them(self):
        """The history adds up what lands at the same moment, so a physical attack's time does not say how much of the
        amount armor can stop. Devotion's part on you comes from the measured share instead."""
        mob, = mobs(1)
        hits = ((3., 600.), (4., 70.), (5., 90., "Rend"))
        enc = ps.Encounter(mobs=(replace(mob, other_hits=hits, contacts=(3., 6.), magic_hits=((4., 50.),),
                                         other_dps=7.),))
        ret, dev = (auras.lived(enc, 4000, *arm) for arm in ((0, True), (600, False)))
        for changed in (ret, dev):
            now, = changed.mobs
            self.assertEqual((now.other_hits, now.magic_hits, now.other_dps, now.swing),
                             (hits, ((4., 50.),), 7., mob.swing))
        self.assertEqual((ret.aura_saved, dev.aura_saved), (0., auras.saved_on_you(enc, 4000, 600)))
        self.assertGreater(dev.aura_saved, 0)

    def test_armor_on_you_saves_less_the_more_you_have_and_nothing_past_the_cap(self):
        enc = ps.Encounter(mobs=tuple(mobs(2)))
        self.assertGreater(auras.saved_on_you(enc, 3000, 600), auras.saved_on_you(enc, 7000, 600))
        self.assertEqual((auras.saved_on_you(enc, 90_000, 600), auras.saved_on_you(enc, 3000, 0)), (0., 0.))

    def test_only_retribution_keeps_its_answers_in_the_party_damage(self):
        _, (_, enc, _) = cases()[1]
        ret, dev, other = (auras.lived(enc, 4000, *arm) for arm in ((0, True), (500, False), (0, False)))
        self.assertEqual(ret.mobs[0].party, CURVE)
        share = 1 / (1 + auras.ANSWERED["2-4"])
        for enc in (dev, other):
            self.assertAlmostEqual(enc.mobs[0].party.totals[-1], 900 * share)
            self.assertAlmostEqual(enc.mobs[0].party.tail_dps, 90 * share)
            self.assertEqual(enc.mobs[0].party.times, CURVE.times)
        self.assertIsNone(auras.lived(cases(party=None)[0][1][1], 4000, 0, False).mobs[0].party)

    def test_effects_do_not_act_on_each_other(self):
        """Damage spared to the others changes the cost alone, not the simulated pull."""
        full = cases()
        with mock.patch.object(auras, "MAX_RUNS", auras.BLOCK_RUNS):
            found = le.aura_check(full, KEY, .5, 3, 500)
            with mock.patch.object(auras, "saved_on_others", return_value=0.):
                without = le.aura_check(full, KEY, .5, 3, 500)
        for field in ("taken", "threat", "dps", "seconds", "healer_mana", "group_taken"):
            self.assertEqual(found["rows"][1][field], without["rows"][1][field], field)
        self.assertLess(found["rows"][1]["survival"], without["rows"][1]["survival"])
        self.assertAlmostEqual(found["lead_alone"], without["lead"])

    def test_the_change_in_combat_plays_the_picks_effects(self):
        full = cases()
        arms = {ret: auras.arm(full, 0, *a) for ret, a in ((True, (0, True)), (False, (500, False)))}
        for ret, (pick, other) in ((True, ((0, True), (500, False))), (False, ((500, False), (0, True)))):
            for (_, (sheet, enc, _)), (_, (_, whole, _)), (_, (start, _, _)) in zip(
                    auras.arm(full, 0, *pick, swap=other), arms[ret], arms[not ret]):
                self.assertEqual(enc, whole)
                self.assertEqual((sheet.char, sheet.values), (start.char, start.values))
                self.assertEqual(sheet.aura_swap, (0., ret, pick[0] - other[0]))

    def test_a_worn_devotion_aura_comes_off_first(self):
        full = cases()
        for _, (sheet, _, _) in auras.arm(full, 390, 500, False):
            self.assertEqual(sheet.char["ARMOR"], full[0][1][0].char["ARMOR"] + 110)

    def test_uncertainty_grows_with_each_effect(self):
        full = auras.arm(cases(), 0, 500, False)
        ret, dev = dict(survival=1., group_taken=50.), dict(survival=.95, group_taken=50.)
        base = auras.uncertainty(full, 500, False, dev, ret)
        self.assertGreater(base, 0)
        self.assertGreater(auras.uncertainty(full, 500, False, dict(dev, group_taken=80.), ret), base)
        self.assertGreater(base, auras.uncertainty(full, 0, False, dev, ret))
        self.assertEqual(auras.uncertainty(full, 0, True, ret, ret), 0)


class Consumers(unittest.TestCase):
    def test_a_boss_with_a_resistance_aura_uses_the_same_comparison(self):
        """boss_auras lists the band's pick first and gives a resistance aura no effect on the others."""
        full = cases(2)
        effects = ((500, False), (0, True), (0, False))
        arms = [auras.arm(full, 0, *e) for e in effects]
        rows, blocks = le.compared_auras(arms, KEY, .5, 3, effects)
        self.assertEqual((rows[1]["effect_se"], len(rows)), (0., 3))
        self.assertGreater(rows[0]["effect_se"], rows[2]["effect_se"])
        self.assertEqual({len(costs) for r in rows for _, costs in r["paired_costs"]},
                         {len(blocks) * auras.BLOCK_RUNS})
        # Without any aura you take the hits of the Retribution arm and deal less.
        self.assertGreater(rows[2]["survival"], rows[0]["survival"])

    def test_a_boss_is_picked_with_the_paired_errors(self):
        measure = draws(.05, .02, 1)
        rows = [dict(measure(second, 0), died=0.) for second in (False, True)]
        creature = dict(id=9, name="Boss", level=54)
        found = dict(devotion_armor=500, worn_devotion=0, finite_setup=(None, None, None), compared_auras=(rows, [0]))
        with mock.patch.multiple(ba, resistance_auras=mock.Mock(return_value={4: ("Fire Resistance Aura", 60)}),
                                 _templates=mock.Mock(return_value=[(1., dict(seconds=40.))]),
                                 trash_hits=mock.Mock(return_value={}), boss_rows=mock.Mock(return_value=[]),
                                 candidate_bosses=mock.Mock(return_value=[("Dungeon", creature)]),
                                 school_shares=mock.Mock(return_value={4: 1.}), cases=mock.Mock(return_value=cases(1))), \
                mock.patch.multiple(le, **{k: mock.Mock(return_value=v) for k, v in found.items()}), \
                mock.patch.object(ba.history, "weigh"), mock.patch.object(ba.up, "hp_fit", return_value={}):
            boss = ba.check(mock.Mock(char=dict(LEVEL=54)), {}, KEY, .5, le.RETRIBUTION, catalog={})[9]
        self.assertEqual((boss["pick"], boss["auras"][1]), (le.DEVOTION, le.DEVOTION))
        self.assertNotIn("paired_costs", boss["rows"][0])

    def test_the_first_row_wins_a_tie(self):
        a, b = row([[1., 1.1]]), row([[1., 1.1]])
        self.assertIs(le.aura_pick([a, b]), a)
        self.assertIs(le.aura_pick([b, a]), b)

    def test_only_a_pick_past_the_ties_and_the_noise_is_sure(self):
        def check(*rows):
            with mock.patch.object(le, "compared_auras", return_value=(list(rows), [0])), \
                    mock.patch.object(le, "swap_seconds", return_value=None), \
                    mock.patch.object(auras, "margin", return_value={}):
                return le.aura_check(cases(), KEY, .5, 3, 500)

        def costs(center, noise):
            return [[center + d for d in (-noise, noise) * 20]]

        for name, retribution, devotion, pick, sure in (
                ("clear lead", 1.2, 1., le.DEVOTION, True), ("clear loss", 1., 1.2, le.RETRIBUTION, True),
                ("tie order", 1., 1., le.RETRIBUTION, False), ("beside the boundary", 1.021, 1., le.DEVOTION, False)):
            with self.subTest(name):
                found = check(row(costs(retribution, .02)), row(costs(devotion, -.02)))
                self.assertEqual((found["pick"], found["sure"]), (pick, sure))

    def test_the_report_states_the_lead_and_its_errors(self):
        found = le.aura_check(cases(), KEY, .5, 3, 500)
        text = "\n".join(event_report.check_lines(dict(aura=found)))
        self.assertIn(f"Devotion Aura costs the healer {found['lead']:.1%} less", text)
        self.assertIn(f"keeps {found['saved']:.0f} damage a pull off the others", text)
        bare = {k: v for k, v in found.items() if not k.startswith("lead") and k != "saved"}
        self.assertNotIn("costs the healer", "\n".join(event_report.check_lines(dict(aura=bare))))

    def test_other_checks_keep_their_costs(self):
        """An encounter outside the aura comparison costs exactly what it did before the group's fields existed."""
        sheet, enc, start = cases()[2][1]
        runs = ps.simulate(sheet, enc, start, le.replay.policy_for(*KEY, sheet.spells), runs=3, seed=1)
        per_s = sc.group_swing_rate(enc)
        self.assertEqual(sc.survival_costs(runs, enc, 2500), [
            r.healing.get("healer_mana", 0.0) + sc.LOWEST_RATE * (1 - sc.lowest_share(r, 2500))
            + sc.TAKEN_RATE * r.at_risk * per_s / 2500 + sc.DEATH_COST * (r.died_at is not None) for r in runs])


if __name__ == "__main__":
    unittest.main()
