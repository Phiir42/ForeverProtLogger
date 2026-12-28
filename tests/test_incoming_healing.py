"""The group's healer in model/pull_sim.py and its fit and replay in pipeline/incoming_healing.py."""
import random
import unittest
import unittest.mock
from dataclasses import replace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import healer_observations as ih
from model import pull_healer, pull_sim as ps
from test_pull_sim import SPELLS, mobs, one, setup

QUIET = dict(RET=0, SPIKE_DMG=0.0)
# A healer that always starts a 2 s heal of 30% at 25% missing and never casts a heal over time.
FIXED = ps.Healer(start_deficit=(0.25,), size=(0.30,), cast=2.0, heal_mana=0.1)
HEALER = "Player-1-AAAA"


def row(hits, heals=(), casts=(), starts=(), hp_max=1000, window=30.0, n_attackers=3):
    """An incoming_healing row: hits (t, amount, health read or None), heals as dicts."""
    return dict(log="WoWCombatLog-120126_000000.txt", index=0, zone="Test", start="2026-12-01T00:00:00",
                duration=window, n_attackers=n_attackers, hp_max=hp_max, hp_start=hp_max, hp_min=None, end=window,
                window=window, levels=[], hits=list(hits), heals=list(heals), casts=list(casts),
                starts=list(starts), given=[])


def heal(t, amount, hp, src=HEALER, kind="party", spell="Heal", periodic=False, over=0):
    return dict(t=t, src=src, kind=kind, spell=spell, periodic=periodic, amount=amount, over=over, absorbed=0,
                crit=False, hp=hp, hp_max=1000)


class Draws(unittest.TestCase):
    def test_quantile_draws_cover_the_range_and_one_point_is_constant(self):
        rng = random.Random(1)
        values = [ps.draw_quantile((0.0, 0.5, 1.0), rng) for _ in range(4000)]
        self.assertTrue(all(0.0 <= v <= 1.0 for v in values))
        self.assertAlmostEqual(sum(values) / len(values), 0.5, delta=0.02)
        self.assertEqual(ps.draw_quantile((0.3,), rng), 0.3)


class HealerState(unittest.TestCase):
    def test_heal_starts_at_the_threshold_and_lands_after_the_cast(self):
        state = ps.HealerState(FIXED, 1000, random.Random(0))
        self.assertEqual(state.act(0.0, 800), [])
        self.assertEqual(state.act(1.0, 750), [(3.0, "heal", 300.0)])
        self.assertEqual(state.act(2.0, 500), [])          # still casting
        self.assertEqual(state.casts, dict(heal=1, hot=0))
        self.assertAlmostEqual(state.mana, 0.1)

    def test_a_prayer_of_mending_leaves_the_later_heals_as_they_were(self):
        """All of the healer's draws came from one stream, so a mend one variant had more gave every later heal another
        size and threshold, and chance no longer cancelled between two variants of a pull."""
        healer = replace(FIXED, start_deficit=(0.2, 0.6), size=(0.1, 0.5), mend=0.05, mend_first=(0.0, 1.0),
                         mend_gap=(1.0, 9.0))
        plain, mended = (ps.HealerState(healer, 1000, random.Random(4)) for _ in range(2))
        mended.took(5.0, 100)
        mended.took(7.0, 100)
        self.assertEqual(len(mended.act(7.0, 1000)), 1)
        for state in (plain, mended):
            state.act(10.0, 100)
        self.assertEqual((plain.size, plain.heal_at), (mended.size, mended.heal_at))

    def test_lookback_starts_the_heal_earlier_under_steady_damage(self):
        state = ps.HealerState(replace(FIXED, lookback=2.0), 1000, random.Random(0))
        state.took(0.0, 50)
        state.took(1.0, 50)
        # 10% missing now, 100 damage over the last 2 s projects 10% more over the 2 s cast: 20% < 25%
        self.assertEqual(state.act(1.0, 900), [])
        state.took(2.0, 100)
        # 20% missing, 200 over 2 s projects 20% more: 40%
        self.assertEqual(state.act(2.0, 800)[0][:2], (4.0, "heal"))

    def test_an_attacked_healer_spends_some_decided_heals_elsewhere(self):
        healer = replace(FIXED, attacked_share=0.0)
        state = ps.HealerState(healer, 1000, random.Random(0), attacked=True)
        self.assertEqual(state.act(1.0, 750), [(3.0, "free", 0.0)])   # busy for the cast, nothing reaches you
        self.assertEqual(state.act(2.0, 500), [])
        self.assertEqual((state.casts["heal"], state.elsewhere, state.mana), (0, 1, 0.0))
        calm = ps.HealerState(healer, 1000, random.Random(0))
        self.assertEqual(calm.act(1.0, 750), [(3.0, "heal", 300.0)])

    def test_attack_chance_goes_by_the_pull_size(self):
        healer = replace(FIXED, attacked_chance=((1, 0.01), (13, 0.2)))
        self.assertEqual([pull_healer.attacked_chance(healer, n) for n in (1, 12, 13, 20)], [0.01, 0.01, 0.2, 0.2])
        self.assertEqual(pull_healer.attacked_chance(FIXED, 20), 0.0)

    def test_heal_over_time_ticks_and_holds_the_global_cooldown(self):
        healer = replace(FIXED, start_deficit=(0.9,), hot_deficit=(0.05,), hot=0.15, hot_mana=0.06)
        state = ps.HealerState(healer, 1000, random.Random(0))
        events = state.act(0.0, 900)
        ticks = [e for e in events if e[1] == "tick"]
        self.assertEqual([t for t, _, _ in ticks], [3.0, 6.0, 9.0, 12.0, 15.0])
        self.assertAlmostEqual(sum(a for _, _, a in ticks), 150.0)
        self.assertIn((ps.HEALER_GCD, "free", 0.0), events)
        self.assertEqual(state.act(5.0, 800), [])          # one heal over time at a time

    def test_a_passed_over_heal_over_time_waits_for_the_next_direct_heal(self):
        healer = replace(FIXED, hot_deficit=(0.05,), hot=0.15, hot_chance=0.0)
        state = ps.HealerState(healer, 1000, random.Random(0))
        self.assertEqual(state.act(0.0, 900), [])
        self.assertEqual(state.hot_at, float("inf"))
        state.act(1.0, 700)                                 # a direct heal draws the threshold again
        self.assertEqual(state.hot_at, 0.05)


    def test_prayer_of_mending_heals_on_the_first_hit_once_it_is_on_you(self):
        healer = replace(FIXED, start_deficit=(0.9,), mend=0.06, mend_first=(2.0,), mend_gap=(5.0,))
        state = ps.HealerState(healer, 1000, random.Random(0))
        state.took(1.0, 50)                                 # first hit: the first charge is on you at 3.0 s
        self.assertEqual(state.act(1.0, 950), [])
        state.took(3.5, 50)
        self.assertEqual(state.act(3.5, 900), [(3.5 + ps.MEND_DELAY, "heal", 60.0)])
        state.took(4.0, 50)                                 # the next charge is on you 5 s after that heal
        self.assertEqual(state.act(4.0, 910), [])
        state.took(8.6, 50)
        self.assertEqual(len(state.act(8.6, 860)), 1)
        self.assertEqual((state.mends, state.casts), (2, dict(heal=0, hot=0)))

    def test_without_prayer_of_mending_nothing_changes(self):
        state = ps.HealerState(FIXED, 1000, random.Random(0))
        state.took(1.0, 300)
        self.assertEqual(state.act(1.0, 700), [(3.0, "heal", 300.0)])
        self.assertEqual(state.mends, 0)


class PullWithHealer(unittest.TestCase):
    def test_recorded_party_healing_recomputes_overheal_without_another_healer(self):
        sheet = setup(char=dict(HP=1000), values=QUIET)
        enc = ps.Encounter(mobs=mobs(swing_times=()), max_seconds=4, party_heals=((1, 400),),
                           self_heals=((2, 100),))
        start = ps.Start(mana=0, seal=None, health=700)
        result = one(sheet, enc, start)
        self.assertEqual((result.healing["party"], result.healing["party_over"]), (400, 100))
        self.assertEqual((result.healing["self"], result.healing["self_over"]), (100, 100))
        for other in (replace(enc, healer=FIXED), replace(enc, heal_per_second=10)):
            with self.assertRaisesRegex(ValueError, "Recorded party heals"):
                one(sheet, other, start)

    def test_party_control_is_separate_from_normal_and_fixed_swing_runs(self):
        from pipeline import replay_defense as defense
        from pipeline import replay_validation as validation
        sheet = setup(char=dict(HP=1000), values=QUIET)
        enc = ps.Encounter(mobs=mobs(guid="a", swing_times=()), max_seconds=5, healer=FIXED,
                           self_heals=((2, 300),))
        trace = dict(incoming=[], damage=[], length=5, party_heals=[
            dict(t=1, amount=400, over=350), dict(t=6, amount=900, over=0)])
        result = defense.swing_check(trace, sheet, enc, ps.Start(mana=0, seal=None, health=600), [], 2, 0)
        self.assertEqual(result["self_healing"], 300)
        self.assertEqual(result["party"], dict(events=1, gross=400, lowest=.6, self_healing=0))
        self.assertIs(enc.healer, FIXED)
        self.assertEqual(enc.party_heals, ())
        row = dict(swing_check=result, rows={"Effective healing from recorded self-heals": dict(log=25, mean=100)})
        lines = validation.party_healing_lines([row])
        self.assertIn("| Effective self-healing (health) | 1 | 75.00 | 275.00 | 25.00 |", lines)
        self.assertFalse(any("percentage points" in line for line in lines))

    def test_health_is_tracked_and_the_healer_keeps_it_up(self):
        s = setup(char=dict(HP=3000), values=QUIET)
        enc = ps.Encounter(mobs=mobs(4, swing=400.0, speed=1.5, leave=40.0), max_seconds=40)
        start = ps.Start(mana=0, seal=None)
        alone = one(s, replace(enc, heal_per_second=0.0), start)
        healed = one(s, replace(enc, healer=FIXED), start)
        self.assertIsNotNone(alone.died_at)
        self.assertIsNone(healed.died_at)
        self.assertGreater(healed.healing["healer"], 0)
        self.assertEqual(alone.seconds, alone.died_at)
        self.assertLess(alone.taken["melee"], healed.taken["melee"])
        # Without health tracking the same rolls run to the end, as with the healer.
        self.assertEqual(healed.taken, one(s, enc, start).taken)
        self.assertGreater(healed.health_min, 0)
        self.assertAlmostEqual(healed.healing["healer_mana"], 0.1 * healed.healing["healer_casts"])

    def test_a_recorded_attack_on_the_healer_or_its_chance_cuts_your_heals(self):
        s = setup(char=dict(HP=3000), values=QUIET)
        enc = ps.Encounter(mobs=mobs(4, swing=400.0, speed=1.5, leave=40.0), max_seconds=40,
                           healer=replace(FIXED, attacked_share=0.0))
        start = ps.Start(mana=0, seal=None)
        healed = one(s, enc, start)
        self.assertGreater(healed.healing["healer"], 0)
        for attacked in (replace(enc, healer_attacked=True),
                         replace(enc, healer=replace(enc.healer, attacked_chance=((4, 1.0),)))):
            self.assertEqual(one(s, attacked, start).healing["healer"], 0)
        self.assertEqual(one(s, replace(enc, healer_attacked=False,
                                        healer=replace(enc.healer, attacked_chance=((1, 1.0),))), start).healing,
                         healed.healing)

    def test_no_healer_leaves_results_unchanged(self):
        s = setup(values=QUIET)
        enc = ps.Encounter(mobs=mobs(2), max_seconds=30)
        r = one(s, enc, policy=ps.Priority(tuple(SPELLS)), seed=2)
        self.assertIsNone(r.health_min)
        self.assertNotIn("healer", r.healing)

    def test_start_health_and_summary(self):
        s = setup(char=dict(HP=3000), values=QUIET)
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=5.0), max_seconds=5, healer=FIXED)
        results = ps.simulate(s, enc, ps.Start(mana=0, seal=None, health=1500), runs=3)
        self.assertEqual(results[0].health_min, 1500)
        # half missing at the start: one heal of 30%, which leaves 20% missing, under the threshold
        self.assertEqual(results[0].healing["healer"], 900.0)
        self.assertIn("health_min", ps.summarize(results))

    def test_reference_health_keeps_the_heal_amount_when_maximum_health_changes(self):
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=5.0), max_seconds=5,
                           healer=replace(FIXED, reference_hp=2000))
        r = ps.simulate(setup(char=dict(HP=3000), values=QUIET), enc, ps.Start(mana=0, seal=None, health=1500))[0]
        # 30% of 2000 each, not of 3000; the second starts because 30% of 3000 is still missing after the first
        self.assertEqual((r.healing["healer"], r.healing["healer_casts"]), (1200.0, 2))

    def test_the_reference_sizes_every_heal_and_leaves_the_decisions_on_the_new_maximum(self):
        healer = replace(FIXED, hot_deficit=(0.1,), hot=0.15, mend=0.06, reference_hp=2000)
        worn, more = (pull_healer.HealerState(healer, hp, random.Random(0)) for hp in (2000, 3000))
        for state in (worn, more):
            state.took(0.0, 1.0)
        # A quarter of either maximum missing starts the same direct heal; a fifth starts only the heal over time.
        self.assertEqual(worn.act(0.0, 1500), more.act(0.0, 2250))
        self.assertEqual([e[2] for e in more.act(3.0, 2400) if e[1] == "tick"], [60.0] * 5)
        # 500 missing is a quarter of 2,000 and only a sixth of 3,000.
        self.assertEqual(worn.act(10.0, 1500)[0][1], "heal")
        self.assertNotIn("heal", [e[1] for e in more.act(30.0, 2500)])

    def test_sized_for_keeps_an_earlier_reference(self):
        sized = pull_healer.sized_for(FIXED, 2000)
        self.assertEqual(sized, replace(FIXED, reference_hp=2000))
        self.assertIs(pull_healer.sized_for(sized, 3000), sized)
        self.assertIsNone(pull_healer.sized_for(None, 2000))


class FitAndReplay(unittest.TestCase):
    def sample(self):
        starts = [(1.0, HEALER, "Heal"), (9.0, HEALER, "Heal")]
        hits = [(0.5, 300, 700), (8.5, 400, None), (8.8, 100, None)]
        heals = [heal(3.5, 300, 1000), heal(11.5, 300, 800)]
        casts = [(3.5, HEALER, "Heal", 300, 2700, 3000, True), (11.5, HEALER, "Heal", 300, 2400, 3000, True)]
        return row(hits, heals, casts, starts)

    def test_samples_read_health_between_readings_from_the_logged_changes(self):
        s = ih.healer_samples([self.sample()], cast=2.5)
        self.assertEqual(s["cast"], [2.5, 2.5])
        # at 1.0 s: 700 read after the first hit; at 9.0 s: 1,000 after the heal, less 500 since
        self.assertEqual([round(x, 3) for x in s["start_deficit"]], [0.3, 0.5])
        self.assertEqual([round(x, 3) for x in s["land_deficit"]], [0.3, 0.5])
        self.assertEqual(s["size"], [0.3, 0.3])
        for paid in s["heal_mana"]:
            self.assertAlmostEqual(paid, 0.1 * ih.DIRECT_PAID)   # the log's cost is before the healer's discount

    def test_log_values_and_replay(self):
        r = self.sample()
        log = ih.logged(r)
        self.assertEqual((log["raw"], log["healed"], log["heals"], log["hots"]), (600, 600, 2, 0))
        self.assertAlmostEqual(log["mana"], 0.2 * ih.DIRECT_PAID)
        self.assertAlmostEqual(log["low"], 0.7)               # the swings at 8.5 and 8.8 s carry no reading
        self.assertAlmostEqual(log["true_low"], 0.5)
        runs = ih.replay(r, FIXED, runs=5)
        for x in runs:
            self.assertEqual(x["heals"], 2)                    # at 0.5 s (30% missing) and at 8.5 s
            self.assertAlmostEqual(x["true_low"], 0.5)
            self.assertFalse(x["died"])

    def test_fit_gives_a_healer(self):
        healer, sizes = ih.fit([self.sample()] * 3, lookback=0.0, threshold="land", healer_guid=HEALER)
        self.assertEqual(sizes["size"], 6)
        self.assertEqual(healer.cast, 2.5)
        self.assertEqual(healer.hot, 0.0)
        self.assertEqual(len(healer.start_deficit), ih.QUANTILES)

    def test_damage_on_the_healer_during_the_fight_is_a_share_of_your_health(self):
        r = dict(self.sample(), end=10.0,
                 party_hits=[(2.0, HEALER, 400), (4.0, "Player-2-BBBB", 900), (12.0, HEALER, 500)])
        self.assertAlmostEqual(ih.healer_hit(r), 0.4)         # another player's hit and the one after the end left out
        self.assertEqual(ih.healer_hit(self.sample()), 0.0)   # rows scanned before party_hits was recorded

    def test_a_trace_says_whether_enemies_attacked_the_healer(self):
        heals = [dict(src=HEALER, amount=500, over=0), dict(src="Player-2-BBBB", amount=100, over=0)]
        trace = dict(party_heals=heals, party_hits={HEALER: 700, "Player-2-BBBB": 5000})
        self.assertTrue(ih.trace_healer_attacked(trace, 1000))
        self.assertFalse(ih.trace_healer_attacked(dict(trace, party_hits={HEALER: 500}), 1000))
        self.assertIsNone(ih.trace_healer_attacked(dict(party_heals=heals), 1000))   # read before it was recorded
        self.assertIsNone(ih.trace_healer_attacked(dict(trace, party_heals=[]), 1000))

    def test_calibration_counts_deaths_and_coverage_by_pull_size(self):
        sim = [dict(low=x / 100, died=x == 0) for x in range(100)]
        checked = [dict(band="2-4 attackers", attackers=3, healer_hit=0.0, log=dict(low=0.5, true_low=0.5), sim=sim),
                   dict(band="5+ attackers", attackers=14, healer_hit=0.8, log=dict(low=0.0, true_low=0.0), sim=sim)]
        lines = ih.calibration_lines(checked)
        rows = {line.split(" (")[0].strip("| "): line.split("|")[1:-1] for line in lines[2:]}
        self.assertEqual(rows["2-4 attackers"][5].strip(), "100%")
        self.assertEqual(rows["13+ attackers"][5].strip(), "0%")   # 0 is below the runs' 5th percentile
        self.assertEqual([c.strip() for c in rows["healer attacked"][6:]], ["1", "0.0"])
        self.assertEqual([c.strip() for c in rows["all"][6:]], ["1", "0.0"])
        self.assertNotIn("1 attacker", rows)


    def test_prayer_of_mending_is_fitted_apart_from_direct_heals_and_from_its_first_use(self):
        before = self.sample()
        after = dict(self.sample(), start="2026-12-02T00:00:00")
        after["heals"] = after["heals"] + [heal(0.53, 60, 790, spell="Prayer of Mending"),
                                           heal(8.53, 60, 600, spell="Prayer of Mending")]
        self.assertEqual(ih.mending_rows([before, after]), [after])
        m = ih.mending_samples([before, after])
        self.assertEqual(m["size"], [0.06, 0.06])
        self.assertAlmostEqual(m["first"][0], 0.03)
        self.assertEqual([round(g, 2) for g in m["gap"]], [8.0, 0.27])
        self.assertEqual(ih.healer_samples([after])["size"], [0.3, 0.3])
        self.assertEqual(ih.logged(after)["mends"], 2)
        healer, sizes = ih.fit([before, after] * 2, lookback=0.0, threshold="land", healer_guid=HEALER)
        self.assertEqual((healer.mend, sizes["mend"]), (0.06, 4))
        self.assertGreaterEqual(healer.mend_gap[0], 0.27)

    def test_group_heals_shields_and_shadow_healing_are_not_heals_aimed_at_you(self):
        """Until 25 December 2026 Holy Nova, Prayer of Healing and Vampiric Embrace counted as direct heals, 18% of the
        fit's sample, and a shield or a dispel on you counted as the price of one."""
        plain, mixed = self.sample(), self.sample()
        mixed["heals"] = mixed["heals"] + [heal(4.0, 40, 1000, spell="Holy Nova"), heal(5.0, 90, 1000, spell="Prayer of Healing"),
                                           heal(6.0, 4, 1000, spell="Vampiric Embrace")]
        mixed["casts"] = mixed["casts"] + [(4.0, HEALER, "Holy Nova", 600, 2000, 3000, False),
                                           (5.5, HEALER, "Power Word: Shield", 900, 1500, 3000, True),
                                           (6.5, HEALER, "Dispel Magic", 60, 1400, 3000, True)]
        a, b = (ih.healer_samples([r], cast=2.5) for r in (plain, mixed))
        for key in ("size", "heal_mana", "land_deficit", "start_deficit"):
            self.assertEqual(a[key], b[key], key)
        x, y = ih.logged(plain), ih.logged(mixed)
        self.assertEqual({k: x[k] for k in ("raw", "heals", "hots", "mana")},
                         {k: y[k] for k in ("raw", "heals", "hots", "mana")})

    def test_only_the_discounted_heals_cost_less_than_the_log_says(self):
        self.assertEqual([ih.paid(x) for x in ("Greater Heal", "Heal", "Lesser Heal", "Flash Heal", "Renew")],
                         [0.85, 0.85, 0.85, 1.0, 1.0])

    def test_a_group_heal_of_the_healer_stays_as_logged_in_the_replay(self):
        never = replace(FIXED, start_deficit=(2.0,))
        r = row([(0.5, 300, 700), (8.0, 300, None)], [heal(4.0, 200, 900, spell="Holy Nova")])
        self.assertAlmostEqual(ih.replay(r, never, runs=1)[0]["true_low"], 0.6)
        self.assertEqual(ih.replay(r, never, runs=1)[0]["raw"], 0)

    def test_the_healer_learns_prayer_of_mending_in_maraudon(self):
        self.assertEqual(ih.healer_on("2026-12-14T23:00:00").mend, 0.0)
        self.assertEqual(ih.healer_on("2026-12-15T01:00:00"), ih.GROUP_HEALER)
        self.assertGreater(ih.GROUP_HEALER.mend, 0)

    def test_a_pull_healed_by_another_healer_replays_that_healer(self):
        name, model = next(iter(ih.OTHER_HEALERS.items()))
        main, other = "Player-0001-00000002", "Player-0001-00000003"
        self.enterContext(unittest.mock.patch.object(ih, "healer_ids", return_value={ih.MAIN_HEALER: main, name: other}))
        heals = [dict(src=other, amount=900), dict(src=main, amount=200)]
        self.assertIs(ih.healer_on("2026-12-16T01:00:00", heals), model)
        mine = [dict(src=main, amount=900), dict(src=other, amount=200)]
        self.assertEqual(ih.healer_on("2026-12-16T01:00:00", mine), ih.GROUP_HEALER)

    def test_fit_counts_only_the_named_healers_pulls(self):
        mine = self.sample()
        theirs = dict(mine, heals=[dict(h, src="Player-2-BBBB") for h in mine["heals"]])
        _, sizes = ih.fit([mine, theirs, theirs], lookback=0.0, threshold="land", healer_guid=HEALER)
        _, alone = ih.fit([mine], lookback=0.0, threshold="land", healer_guid=HEALER)
        self.assertEqual(sizes["size"], alone["size"])
        with unittest.mock.patch.object(ih, "healer_ids", return_value={ih.MAIN_HEALER: HEALER}):
            _, main = ih.fit([mine, theirs, theirs], lookback=0.0, threshold="land")
        self.assertEqual(main["size"], alone["size"])
        with unittest.mock.patch.object(ih, "healer_ids", return_value={}), self.assertRaises(KeyError):
            ih.fit([mine], lookback=0.0, threshold="land")      # no fit on every healer's pulls by accident

    def test_older_pulls_replay_the_healers_earlier_renew_rate(self):
        self.assertEqual(ih.healer_on("2026-12-01T20:00:00").hot_chance, ih.EARLIER_HOT_CHANCE)
        self.assertEqual(ih.healer_on("2026-12-13T20:00:00").hot_chance, ih.GROUP_HEALER.hot_chance)
        self.assertGreater(ih.GROUP_HEALER.hot_chance, ih.EARLIER_HOT_CHANCE)

    def test_hot_chance_is_fitted_on_the_newest_pulls(self):
        rows = [dict(self.sample(), start=f"2026-12-{d:02d}T00:00:00") for d in range(1, 6)]
        self.assertEqual([r["start"][8:10] for r in ih.recent_rows(list(reversed(rows)), 2)], ["04", "05"])


class LowestHealthFirst(unittest.TestCase):
    """pull_sim_report.pick: lowest health first, then damage taken, then threat (Chris, 14 December 2026)."""

    @staticmethod
    def r(order, threat, taken, lowest, se=0.01):
        return dict(order=(order,), reserve=False, threat=threat, taken=taken, taken_se=1.0, threat_se=1.0,
                    lowest=lowest, lowest_se=se)

    def test_a_safer_order_wins_over_more_threat(self):
        from pipeline import pull_replay as psr
        rows = [self.r("a", 1000, 500, 0.40), self.r("b", 900, 500, 0.60)]
        self.assertEqual(psr.pick(rows)["order"], ("b",))

    def test_within_noise_threat_decides(self):
        from pipeline import pull_replay as psr
        rows = [self.r("a", 1000, 500, 0.59), self.r("b", 900, 500, 0.60)]
        self.assertEqual(psr.pick(rows)["order"], ("a",))

    def test_the_recorded_casts_set_a_floor_and_rows_without_health_keep_the_old_rule(self):
        from pipeline import pull_replay as psr
        rows = [self.r("a", 1000, 500, 0.50), self.r("b", 900, 500, 0.52, se=0.03)]
        self.assertEqual(psr.pick(rows, floor=0.60)["order"], ("b",))
        plain = [dict(row, lowest=None) for row in rows]
        self.assertEqual(psr.pick(plain)["order"], ("a",))

    def test_score_reports_the_mean_lowest_share(self):
        from pipeline import pull_replay as psr
        s = setup(char=dict(HP=3000), values=QUIET)
        enc = ps.Encounter(mobs=mobs(2, swing=300.0, leave=20.0), max_seconds=20, healer=FIXED)
        runs = ps.simulate(s, enc, ps.Start(mana=0, seal=None), runs=4)
        score = psr.score_runs([runs, runs], [3000, 3000])
        self.assertAlmostEqual(score["lowest"], sum(r.health_min for r in runs) / 4 / 3000)
        self.assertIsNone(psr.score_runs([runs])["lowest"])


class LiveOrders(unittest.TestCase):
    """live_encounters picks pack orders by lowest health first, then the damage taken rule."""

    @staticmethod
    def r(taken, value, lowest, se=0.01):
        return dict(taken=taken, value=value, dps=10, lowest=lowest, lowest_se=se)

    def test_lower_health_loses_even_with_less_damage_and_noise_leaves_the_old_rule(self):
        from pipeline import live_encounters as le
        base = self.r(100, 100, 0.60)
        riskier = self.r(90, 200, 0.50)
        self.assertIs(le.select([base, riskier]), base)
        close = self.r(90, 100, 0.59)
        self.assertIs(le.select([base, close]), close)
        # the incumbent dropped for lower health: the safer challenger wins outright
        self.assertIs(le.select([riskier, self.r(103, 50, 0.60)])["taken"], 103)
        self.assertEqual(le.survivors([dict(base, lowest=None), riskier]), [dict(base, lowest=None), riskier])

    def test_measure_reports_lowest_health_with_the_healer(self):
        from pipeline import live_encounters as le
        s = setup(char=dict(HP=3000), values=QUIET)
        enc = ps.Encounter(mobs=mobs(2, swing=300.0, leave=20.0), max_seconds=20)
        case = le.healed((s, enc, ps.Start(mana=0, seal=None)))
        self.assertEqual(case[1].healer, replace(ih.GROUP_HEALER, reference_hp=3000))
        with unittest.mock.patch.object(le.enemy_lifetimes, "require_kill", lambda *a: None):
            row = le.measure([(1.0, case)], ((ps.JUDGE,), False), 0.0, 3, 0)
            plain = le.measure([(1.0, (s, enc, case[2]))], ((ps.JUDGE,), False), 0.0, 3, 0)
        self.assertTrue(0 < row["lowest"] <= 1 and row["lowest_se"] >= 0)
        self.assertIsNone(plain["lowest"])
        self.assertEqual(row["taken"], plain["taken"])


if __name__ == "__main__":
    unittest.main()
