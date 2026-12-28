"""Historical and paired dungeon checks using synthetic observations."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import history_store as history
from pipeline import forecast_accuracy as fa
import json
from pipeline import rotation_data as rd
from pipeline import rotation_conditions as rc
from model.cast_replay import Action, RotationRules, replay


class DungeonHistory(unittest.TestCase):
    def test_unmatched_account_readings_do_not_become_character_forecasts(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "db.lua"
            path.write_text('FPLRotationDB = { ["accuracy"] = { { ["guid"] = "other" } }, '
                            '["pulls"] = { { ["start"] = 1797110943, ["profile"] = "1 attacker", '
                            '["reads"] = { ["casting"] = "plain", ["combat_aura"] = "hidden" } } } }')
            records, diagnostics = fa.live_data(path, "me")
            self.assertEqual(records, [])
            self.assertEqual(fa.live(path, "me"), [])
            text = history.dashboard([], records, {}, {}, diagnostics=diagnostics)
            self.assertIn("1 attacker | — | — | — | plain | — | hidden", text)
            self.assertIn("No retained combat diagnostics matched", text)

    def test_zero_peak_does_not_turn_a_fallback_into_a_measured_pack(self):
        pull = dict(start=1797110943, profile="2-4 attackers", attackers=0, lastCount=0, reads={})
        self.assertIn("Count unknown (legacy) | 0 | —", fa.recent_readings([pull])[-1])
        chosen = dict(pull, profileSource="chosen")
        self.assertIn("2-4 attackers (manual) | 0 | —", fa.recent_readings([chosen])[-1])

    def test_add_profile_keeps_the_preceding_boss_name(self):
        pull = dict(start=1797110943, reads={}, boss=True, bossProfile="Ghamoo-ra",
                    profile="1 attacker", attackers=3, lastCount=1)
        self.assertIn("1 attacker after Ghamoo-ra | 3 | 1", fa.recent_readings([pull])[-1])

    def test_pair_report_keeps_zero_delay_and_distinguishes_missing_second_cast(self):
        pair = dict(at=2, profile="Boss", pick="Judgement", pair="Holy Shield", first="Holy Shield")
        events = [dict(pair, delay=0), pair, dict(pair, delay=500), dict(pair, first="Other"), {},
                  dict(pair, delay=501), dict(pair, delay=1000), dict(pair, delay=1001)]
        text = "\n".join(fa.recent_readings([dict(start=1797110943, reads={}, pairCasts=events)]))
        self.assertIn("| 2.0 | Boss | Judgement + Holy Shield | Holy Shield | 0 ms |", text)
        self.assertIn("| Holy Shield | Unobserved |", text)
        self.assertIn("| Holy Shield | 500 ms |", text)
        self.assertIn("| Holy Shield | 501 ms (later) |", text)
        self.assertIn("| Holy Shield | 1000 ms (later) |", text)
        self.assertNotIn("1001 ms", text)
        self.assertNotIn("| Other |", text)

    def test_paired_rank_is_separate_from_the_latest_hint(self):
        event = dict(at=2, pick="Judgement", pair="Consecration", first="Judgement", delay=350,
                     groundRank=1, groundKey="SHIFT", latestRank=2, groundCast=2, groundSame=False)
        text = "\n".join(fa.recent_readings([dict(start=1797110943, reads={}, pairCasts=[event])]))
        self.assertIn("| 350 ms | 1 | SHIFT | 2 | 2 | No |", text)

    def test_ground_rank_report_preserves_mismatch_and_missing_advice(self):
        events = [dict(at=1, recommended=1, key="SHIFT", button="matched", cast=3, same=False),
                  dict(at=10, cast=2), dict(at=20, recommended=2, key="CTRL", button="unmapped", cast=2, same=True)]
        text = "\n".join(fa.recent_readings([dict(start=1797110943, reads={}, groundCasts=events)]))
        self.assertIn("| 1.0 | 1 | SHIFT | matched | 3 | No |", text)
        self.assertIn("| 10.0 | — | — | — | 2 | — |", text)
        self.assertIn("| 20.0 | 2 | CTRL | unmapped | 2 | Yes |", text)

    def test_tanking_flags_do_not_imply_readable_threat_amounts(self):
        rows = [dict(reads=dict(player_tanking="plain", player_amount="secret", party_tanking="plain",
                                threat_recovery="flags+player")), dict(reads={})]
        lines = fa.read_report(rows)
        self.assertIn("| Player tanking flag | 1 | 0 | 0 | 0 | 1 |", lines)
        self.assertIn("| Player threat amount | 0 | 0 | 1 | 0 | 1 |", lines)
        self.assertIn("1 pull with tanking checks, 1 used both", lines[-1])
        recent = fa.recent_readings([dict(r, start=1797110943) for r in rows])
        self.assertIn("| plain | secret | plain | — | flags+player |", "\n".join(recent))
        self.assertIn("No party tanking checks were recorded in these pulls.",
                      fa.recent_readings([dict(start=1797110943, reads={})]))

    def test_recent_readings_separate_peak_last_and_spell_flags(self):
        pull = dict(start=1797110943, profile="1 attacker", attackers=3, lastCount=1, data_snapshot=108,
                    reads=dict(stance_forms="read", advisor_mana="secret", usable_mana="enough+short",
                               ground_macro="SHIFT+CTRL", ground_button="matched", opening_mana="prepull"))
        row = fa.recent_readings([pull])[-1]
        self.assertIn("1 attacker | 3 | 1 | 108", row)
        self.assertIn("read | secret | enough+short | SHIFT+CTRL", row)
        self.assertIn("matched | prepull", row)

    def test_read_diagnostics_require_unique_rounded_duration_match(self):
        record = dict(start=3, snapshot=9, duration=dict(observed=10.047))
        pull = dict(start=3, data_snapshot=9, seconds=10, reads=dict(advisor_mana="secret",
                                                                   plate_threat="secret+plain"))
        for matches in ([pull, pull], [dict(pull, seconds=10.2)], [dict(pull, data_snapshot=8)]):
            fa.attach_reads([record], matches)
            self.assertNotIn("reads", record)
        fa.attach_reads([record, dict(record, guid="other")], [pull])
        self.assertNotIn("reads", record)
        fa.attach_reads([record], [pull])
        lines = fa.read_report([record])
        self.assertIn("| Current mana | 0 | 0 | 1 | 0 | 0 |", lines)
        self.assertIn("| Nameplate threat | 0 | 1 | 0 | 0 | 0 |", lines)
        self.assertIn("| Current cast | 0 | 0 | 0 | 0 | 1 |", lines)

    def test_only_score_mana_after_payment_within_pull(self):
        native = dict(mana=dict(start=90, max=100, end=99))
        last = dict(t=9.8, order=5, mana=60, mana_max=100, native_cost=30)
        trace = dict(length=10, mana_readings=[last], casts=[last], mana_changes=[])
        self.assertEqual(fa.mana_bounds(native, trace), (90, None, 100))
        trace["mana_readings"].append(dict(last, order=6, mana=33, native_cost=None))
        self.assertEqual(fa.mana_bounds(native, trace), (90, 33, 100))
        trace["mana_changes"].append(dict(order=7))
        self.assertIsNone(fa.mana_bounds(native, trace)[1])
        trace["mana_changes"].clear()
        trace["length"] = 11
        self.assertIsNone(fa.mana_bounds(native, trace)[1])
        native["mana"]["start_age_s"] = 5
        trace["mana_readings"].insert(0, dict(t=.2, order=1, mana=85, mana_max=100))
        self.assertEqual(fa.mana_bounds(native, trace)[0], 85)
        trace["mana_changes"].append(dict(order=1))
        self.assertIsNone(fa.mana_bounds(native, trace)[0])

    def test_forecasts_are_chronological_and_mana_scales_with_cap(self):
        a = dict(zone="A",profile="Boss",start="1",mana=100,cap=100,end=75,threat=None,damage=55,seconds=5)
        b = dict(a,start="2",mana=140,cap=200,end=80,threat=200,seconds=10)
        results = history.scores([b,dict(a,zone="B"),a])
        self.assertEqual(results["A","end"], [(90,80)])
        self.assertEqual(results["A","seconds"], [(5,10)])
        self.assertFalse(results["A","threat"])
        self.assertFalse(results["B","end"])

    def test_reset_and_target_switch_do_not_create_threat_gains(self):
        sample = lambda t,v,s: (t,dict(value=v),s)
        data = dict(samples=[sample(0,20,0),sample(5,15,0),sample(6,90,1),sample(10,110,1)])
        with patch.object(history.threat_observations,"parse_threat",return_value=data):
            self.assertEqual(history.threat_rate([dict(id=1,start=10)],dict(t0=10,t1=20)),5)

    def test_death_requires_matching_boss_or_unit_event(self):
        enemy = dict(name="Boss",npc_id=1,first=1,death=None,armor=100)
        trace = dict(targets=dict(a=enemy,b=dict(enemy,name="Add",npc_id=2)),
                     incoming_damage=[dict(target="b",amount=10,event="SWING_DAMAGE",name="Melee")],
                     damage=[dict(target="a",event="SPELL_MISSED",name="Holy",miss_type="RESIST")])
        pull = dict(mana={},start="1",index=3,t0=0,t1=10,t_start=0,t_end=10,zone="A",n_attackers=2,
                    duration_s=10,_boss_encounters=[dict(name="Boss",kill=True,t_end=9)])
        row = history.observation(pull,trace)
        boss, add = history.profiles([row])
        self.assertEqual((boss["life"],boss["resisted"]["Holy"],boss["companions"]), (8,1,[("Add",1)]))
        self.assertIsNone(add["life"])
        self.assertEqual(add["damage"],10)
        row["enemies"][0].update(level=48, hp=8311, spells={"Melee": 10, "Bolt": 3, "Burn": 2, "Cleave": 1})
        entries = history.profiles([row])
        saved = json.loads(json.dumps(dict(guid="player", enemies=entries), allow_nan=False))
        self.assertIn([48, 8311, 1], [triple for e in saved["enemies"] for triple in e["health"]])
        report = history.describe_profiles(entries)
        self.assertIn("48 / 8311 (1)", report)
        self.assertIn("Cleave ×1", report)

    def test_a_lost_pull_keeps_what_a_later_study_needs_without_names(self):
        enemy = dict(name="Boss", npc_id=1, first=1, death=None, died=None, armor=100)
        hit = dict(target="boss", amount=900, event="SWING_DAMAGE", name="Melee", t=2.0)
        aura = dict(name="Sonic Burst", event="applied", t=3.0, target="Player-1-me")
        trace = dict(targets={"boss": enemy}, damage=[], player_max_hp=5000,
                     incoming_damage=[hit, dict(hit, event="SWING_MISSED", miss_type="DODGE")],
                     party_heals=[dict(t=1.0, src="Player-1-druid", amount=50, over=0)]
                     + [dict(t=t, src="Player-1-priest", amount=700, over=20) for t in (1.5, 4.0)],
                     self_heals=[dict(t=5.0, name="Lay on Hands", amount=5000, over=9)],
                     casts=[dict(t=2.5, name="Holy Shield")], before=[dict(t=-90.0, name="Templar's Bulwark")],
                     aura_events=[aura, dict(aura, target="boss")], party_hits={"Player-1-priest": 300},
                     player_deaths=[dict(t=8.0, target="Player-1-priest", you=False),
                                    dict(t=9.0, target="Player-1-me", you=True)])
        pull = dict(mana={}, start="1", index=3, t0=0, t1=10, t_start=0, t_end=10, zone="A", n_attackers=1,
                    duration_s=10, health=dict(start=4900, died=True))
        row = json.loads(json.dumps(history.observation(pull, trace)))
        self.assertTrue(row["died"])
        self.assertEqual(row["lost"], dict(
            max_hp=5000, start_hp=4900, hits=[[2.0, 900, 0]], heals=[[1.0, 50, 0, 1], [1.5, 700, 20, 0], [4.0, 700, 20, 0]],
            self_heals=[[5.0, "Lay on Hands", 5000, 9]], casts=[[2.5, "Holy Shield"]],
            before=[[-90.0, "Templar's Bulwark"]], auras=[[3.0, "Sonic Burst", "applied"]], party_hits=[[0, 300]],
            deaths=[[8.0, 0], [9.0, None]]))
        self.assertNotIn("Player-", json.dumps(row))
        pull["health"]["died"] = False
        won = history.observation(pull, trace)
        self.assertEqual((won["died"], "lost" in won), (False, False))

    def test_geilhast_kill_times_only_the_unambiguous_boss(self):
        boss = dict(name="Gelihast", npc_id=6243, first=1, death=None, armor=100)
        trace = dict(targets={"boss": boss, "add": dict(boss, name="Blindlight Oracle", npc_id=4820)},
                     incoming_damage=[], damage=[])
        event = dict(name="Geilhast", kill=True, t_end=128)
        pull = dict(mana={}, start="1", index=3, t0=100, t1=201, t_start=100, t_end=201,
                    zone="Blackfathom Deeps", n_attackers=2, duration_s=101, _boss_encounters=[event])

        def lifetimes():
            return [e["life"] for e in history.observation(pull, trace)["enemies"]]

        self.assertEqual(lifetimes(), [27, None])
        event["kill"] = False
        self.assertEqual(lifetimes(), [None, None])
        event["kill"] = True
        trace["targets"]["other"] = dict(boss)
        self.assertEqual(lifetimes(), [None, None, None])
        boss["death"] = 25
        self.assertEqual(lifetimes(), [24, None, None])

    def test_starting_mana_fits_only_count_partial_plans_on_stable_pulls(self):
        records, rows = [], []
        for i, changes in enumerate(({}, dict(bandSource="prepull"), dict(planBand=100),
                                     dict(bandSource="unknown"), dict(fullSpend=False),
                                     dict(planSpend=None), {}, {}, {}, {}), 1):
            duration = dict(raw=25, predicted=25, observed=25, planBand=50, bandSource="live",
                            planSpend=350, fullSpend=750, objective="sustain")
            duration.update(changes)
            records.append(dict(zone="A", opening="Boss", final="Other" if i == 7 else "Boss",
                                start=i*100, level=48, duration=duration, expanded=i == 8))
            rows.append(dict(zone="A", t0=i*100, start=str(i), profile="Boss", seconds=25, enemies=[{}],
                             cap=1000, mana=625 if i == 2 else 500, end=None if i == 9 else 200))
        rows.append(dict(rows[-1]))
        result = fa.validate(records, {"session": {"rows": rows}})
        self.assertEqual([r["native_band"] for r in result["checks"] if "native_band" in r], [50, 75])
        lines = fa.validation_report(result)
        self.assertIn("| live | 50% | 1 | 1 | 200.0 | 50.0 |", lines)
        self.assertIn("| prepull | 50% | 1 | 0 | 200.0 | 75.0 |", lines)

    def test_threat_trends_exclude_unpaired_and_invalid_samples(self):
        old = dict(predicted=9, observed=7)
        paired = dict(old, current=12, trend=-3, seconds=3.75)
        bad = [old, dict(paired, seconds=3.76), dict(paired, current=False), dict(paired, trend=float("nan"))]
        self.assertIn("No pulls", fa.lead_report([dict(lead=v) for v in bad])[-1])
        lines = fa.lead_report([dict(lead=v) for v in bad + [paired, dict(paired, seconds=3, observed=11)]])
        self.assertIn("| Live warning | +0.0 | 2.0 | 2.0 |", lines)
        self.assertIn("| Unchanged | +3.0 | 3.0 | 3.0 |", lines)
        self.assertIn("| Signed trend | -12.0 | 12.0 | 12.0 |", lines)

    def test_compare_opening_costs_only_on_matched_mana_pairs(self):
        records, rows = [], []
        for start, cost in [(100, 300), (200, 800), (300, None), (400, False), (500, 100)]:
            records.append(dict(zone="A", opening="Boss", start=start, level=48,
                                duration=dict(predicted=22, observed=30, spend=450,
                                              planSpend=cost, objective="sustain")))
            rows.append(dict(zone="A", t0=start, start=str(start), profile="Boss", seconds=30,
                             enemies=[{}], cap=1000, mana=650, end=250 if start != 500 else None))
        result = fa.validate(records, {"session": {"rows": rows}})
        self.assertIn("| Sustain | 2 | 50.0 | 175.0 | -75.0 |", fa.validation_report(result))

    def test_held_out_sessions_and_exported_factor(self):
        records, sessions = [], {}
        for i in range(12):
            start = 100 + i * 60
            records.append(dict(zone="A", opening="Boss", start=start, level=48,
                                duration=dict(raw=20, predicted=22, observed=30, spend=450)))
            native = dict(zone="A", t0=start, start=str(start), profile="Boss", seconds=30, enemies=[{}],
                          cap=1000, mana=650, end=250)
            sessions.setdefault(str(i // 4), {"rows": []})["rows"].append(native)
        result = fa.validate(records[::-1], sessions)
        self.assertEqual(result["checks"][0]["native_mana_error"], -50)
        fit, = result["fits"]
        self.assertEqual((fit["tests"], fit["sessions"], fit["factor"]), (8, 2, 1.25))
        self.assertTrue(fit["applied"])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "forecast-validation.json"
            path.write_text(json.dumps(dict(guid="player", **result)))
            table = dict(guid="other", zone="A", level=48, profiles=[dict(label="Boss", seconds=15)])
            rd.apply_timing(table, path)
            self.assertNotIn("timing", table["profiles"][0])
            table["guid"] = "player"
            rd.apply_timing(table, path)
            self.assertEqual(table["profiles"][0]["timing"], 1.25)
        records[-1]["uncertain"] = True
        self.assertFalse(fa.validate(records, sessions)["fits"][0]["applied"])
        records[-1]["uncertain"] = False
        for row in records[4:]:
            row["duration"]["raw"] = 30
        self.assertFalse(fa.validate(records, sessions)["fits"][0]["applied"])

    def test_ambiguous_legacy_and_changed_pulls_never_train(self):
        row = dict(start=100, duration=dict(raw=15, predicted=15, observed=30))
        native = dict(zone="A", t0=100, start="1", profile="Boss", seconds=30, enemies=[{}, {}])
        def check(records):
            result = fa.validate(records, {"1": {"rows": [native]}})
            self.assertFalse(result["fits"])
            return result["checks"][0]["status"]
        self.assertEqual(check([row]), "Opening not recorded")
        row.update(zone="A", opening="Boss", level=48)
        self.assertEqual(check([row]), "Boss with adds")
        self.assertEqual(check([row, row]), "No unique match")
        self.assertEqual(check([dict(row, opening="1 attacker")]), "Profile changed")
        native["enemies"] = [{}]
        self.assertEqual(check([dict(row, final="1 attacker")]), "Profile changed")
        native["boss_exclusion"] = "Pull and kill ended apart"
        self.assertEqual(check([row]), "Pull and kill ended apart")

    def test_rows_keep_the_group_of_the_visit_they_were_fought_in(self):
        def visit(since, group, outdoor=False):
            return dict(since=since, until=since + 600, group=group, partner="PRIEST" if group == 2 else None,
                        outdoor=outdoor)
        rows = [dict(t0=t) for t in (995., 1300., 5000., 9100., 20100.)] + [dict(t0=30100., group=2)]
        history.mark_groups(rows, [visit(1000, 2), visit(9000, 5), visit(20000, 2, outdoor=True), visit(30000, None)])
        self.assertEqual([r.get("group") for r in rows], [2, 2, None, 5, None, 2])
        self.assertEqual([r.get("partner") for r in rows], ["PRIEST", "PRIEST", None, None, None, None])

    def test_a_log_read_again_keeps_the_groups_of_pulls_the_addon_dropped(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"WoWCombatLog-121126_142925.txt"
            path.write_text("a")
            sessions = {"2026-12-11T14:29:25": dict(fingerprint=[], rows=[dict(start="a", group=2, partner="PRIEST"), dict(start="b")])}
            with patch.object(history.fpl_logs,"find_logs",return_value=[str(path)]), \
                 patch.object(history,"scan",return_value=[dict(start="a"), dict(start="b"), dict(start="c")]):
                history._update_sessions({}, set(), sessions)
            self.assertEqual(sessions["2026-12-11T14:29:25"]["rows"],
                             [dict(start="a", group=2, partner="PRIEST"), dict(start="b"), dict(start="c")])

    def test_session_cache_replaces_growth(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/"WoWCombatLog-121126_142925.txt"
            path.write_text("a")
            cfg = dict(character=dict(guid="player"),export=dict(match_tolerance_s=3,min_match_cover=.25))
            with patch.object(history.fpl_logs,"find_logs",return_value=[str(path)]), \
                 patch.object(history,"scan",return_value=[]) as scan:
                for text in (None,None,"ab"):
                    if text:
                        path.write_text(text)
                    history.refresh(cfg,{},path,root)
                self.assertEqual(scan.call_count,2)
                self.assertTrue((root/"accuracy.md").exists())


class ManaChecks(unittest.TestCase):
    def test_expired_world_buff_uses_matching_saved_tooltip_only_for_confirmed_pulls(self):
        name = "Warchief's Blessing"
        info = {"16609": dict(name=name, desc="10 mana regen every 5 seconds.")}
        party = dict(instance=dict(type="party"), buffs=[16609], buffs_source="live")
        self.assertEqual(rc.blessing_mp5({name}, {}, info, [party]), 10)
        for bad in [dict(party, buffs=[]), dict(party, buffs_source="unknown"),
                    dict(party, instance=dict(type="raid")), dict(party, buffs=[123])]:
            self.assertEqual(rc.blessing_mp5({name}, {}, info, [party, bad]), 0)
        self.assertEqual(rc.blessing_mp5({name}, {}, {}, [party]), 0)
        self.assertEqual(rc.blessing_mp5(None, {}, info, [party]), 0)

    def test_buff_needs_a_party_and_start_evidence(self):
        name = "Warchief's Blessing"
        snap = dict(auras=[dict(name=name)])
        with patch.object(rc.fpl_buffs,"aura_text",return_value="10 mana regen every 5 seconds."):
            self.assertEqual(rc.blessing_mp5({name},snap,{},[dict(instance=dict(type="party"))]),10)
            self.assertEqual(rc.blessing_mp5({name},snap,{},[dict(instance=dict(type="raid"))]),0)
            self.assertEqual(rc.blessing_mp5(None,snap,{},[dict(instance=dict(type="party"))]),0)

    def test_matched_shield_keeps_actual_refund_after_expected_depletion(self):
        rules = RotationRules(100, {"Holy Shield": Action(0)},shield_charges=1,shield_duration=10)
        settings = dict(shield_opportunities=[(1,1)],shield_refund_events=[(2,40,True,.5)],
                        observed_shield_windows=[(0,4)])
        self.assertEqual(replay(rules,3,0,[(0,"Holy Shield")],**settings).mana_remaining,40)
        self.assertEqual(replay(rules,3,0,[(.5,"Holy Shield")],**settings).mana_remaining,20)
