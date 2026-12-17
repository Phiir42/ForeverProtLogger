"""Player and timing attribution in the defensive effect archive."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import defense_observations as dc
from test_parse_combatlog import GROX, ME, OTHER

PLAYER = f'{ME},"Tank",0x511,0x0'
ALLY = f'{OTHER},"Ally",0x511,0x0'
MOB = 'Creature-0-1-0-1-100-0000000001,"Ogre",0xa48,0x0'
INFO = GROX.split("  ", 1)[1]
BLOCK = f"SWING_MISSED,{MOB},{PLAYER},BLOCK,nil,120,120"
SWING = f"SWING_DAMAGE,{PLAYER},{MOB},100,100,-1,1,nil,nil,nil,nil,nil,nil"
USE = f"SPELL_CAST_SUCCESS,{PLAYER},{PLAYER},1309685,Satchel,1"
HEAL = f"SPELL_HEAL,{PLAYER},{PLAYER},1309725,Potion,1"
REFUND = f"SPELL_ENERGIZE,{PLAYER},{PLAYER},1310925,Shield Specialization,1"


def advanced(cap):
    return ",".join([ME] + ["0"] * 10 + ["500", str(cap)] + ["0"] * 6)


def scan(*events):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "events.txt"
        path.write_text("".join(f"12/9/2026 22:00:{t:06.3f}-5  {event}\n" for t, event in events),
                        encoding="utf8")
        return dc.scan(path, ME)


class DefenseEvidence(unittest.TestCase):
    def test_foreign_effects_do_not_count_or_start_cooldowns(self):
        c = scan((0, INFO), (1, BLOCK),
                 (1.01, f"SPELL_AURA_APPLIED,{ALLY},{PLAYER},20132,Redoubt,1,BUFF"),
                 (1.02, f"SPELL_AURA_APPLIED,{ALLY},{PLAYER},1326084,Reckoning,1,BUFF"),
                 (1.03, f"{REFUND.replace(PLAYER, ALLY, 1)},{advanced(1000)},40,0,0"),
                 (2, BLOCK), (2.01, f"{REFUND},{advanced(1000)},40,0,0"))
        self.assertEqual((c["red_n"], c["red"]), (2, 0))
        self.assertEqual((c["reck_4_block_n"], c["reck_4_block"]), (2, 0))
        self.assertEqual((c["refund_n"], c["refund"], c["refund_samples"]), (2, 1, 1))

    def test_malformed_party_record_mentioning_player_does_not_clear_player(self):
        c = scan((0, INFO), (1, f"COMBATANT_INFO,{OTHER},[{ME},1,1]"), (2, BLOCK),
                 (3, f"COMBATANT_INFO,{ME},bad"), (4, BLOCK))
        self.assertEqual(c["red_n"], 1)

    def test_header_separates_trials_and_resets_equipment(self):
        c = scan((0, INFO), (1, BLOCK), (1.01, "COMBAT_LOG_VERSION,22"),
                 (1.02, f"SPELL_AURA_APPLIED,{PLAYER},{PLAYER},20132,Redoubt,1,BUFF"),
                 (2, BLOCK), (3, SWING))
        self.assertEqual((c["red_n"], c["red"], c["oil_attacks"]), (1, 0, 0))

    def test_oil_tracks_observed_main_hand_only(self):
        remove = f"ENCHANT_REMOVED,{PLAYER},{PLAYER},Shadow Oil,279886,Sword"
        c = scan((0, INFO), (1, remove.replace("279886", "123")), (2, SWING),
                 (3, remove.replace(f",{PLAYER},Shadow", f",{ALLY},Shadow")), (4, SWING),
                 (5, remove), (6, SWING), (7, remove.replace("REMOVED", "APPLIED")), (8, SWING))
        self.assertEqual(c["oil_attacks"], 3)

    def test_latest_player_mana_cap_can_come_from_outgoing_cast(self):
        c = scan((0, INFO), (1, f"{REFUND},{advanced(1000)},40,0,0"),
                 (2, f"SPELL_CAST_SUCCESS,{PLAYER},{MOB},123,Test,1,{advanced(2000)}"),
                 (3, f"{REFUND},70,10,0"))
        self.assertEqual((c["refund_samples"], c["refund_match"]), (2, 2))

    def test_truncated_and_invalid_resources_are_not_measurements(self):
        c = scan((0, INFO), (1, f"{REFUND},{advanced(1000)},40"),
                 (2, f"{REFUND},40,0,3"), (3, f"{REFUND},nan,0,0"),
                 (4, USE), (4.01, f"{HEAL},200"), (5, USE),
                 (5.01, f"SPELL_ENERGIZE,{PLAYER},{PLAYER},1309726,Potion,1,150,0,0"))
        self.assertEqual((c["refund_samples"], c["uses"], c["outcomes"], c["mana"]), (0, 2, 1, 150))

    def test_satchel_net_heal_excludes_absorption_and_ambiguous_uses(self):
        c = scan((1, USE), (1.01, f"{HEAL},200,200,20,5"),
                 (2, USE), (2.04, USE), (2.05, f"{HEAL},300,300,0,0"))
        self.assertEqual((c["uses"], c["outcomes"], c["health"]), (3, 1, 175))

    def test_satchel_requires_use_before_or_at_outcome(self):
        c = scan((.91, f"{HEAL},20,20,0,0"), (1, USE),
                 (2, USE), (2.1, f"{HEAL},30,30,0,0"), (2.18, USE),
                 (3, USE), (3, f"{HEAL},40,40,0,0"),
                 (4, USE), (4.101, f"{HEAL},50,50,0,0"))
        self.assertEqual((c["uses"], c["outcomes"], c["health"]), (5, 2, 70))

    def test_crit_proc_does_not_start_reckoning_block_cooldown(self):
        attacks = [(t, True, kind, True, {105627: 4}, 0)
                   for t, kind in [(1, "crit"), (1.5, "block"), (2, "block"), (3, "block")]]
        counts = Counter()
        dc.match_attacks(attacks, defaultdict(list, reck=[1.02, 1.54, 3.01]), counts)
        self.assertEqual((counts["reck_4_crit"], counts["reck_4_block_n"], counts["reck_4_block"]),
                         (1, 2, 2))

    def test_blocked_crit_is_a_block_for_refunds_and_crit_for_reckoning(self):
        c = scan((0, INFO), (1, f"SWING_DAMAGE,{MOB},{PLAYER},100,150,-1,1,nil,50,nil,1,nil,nil"),
                 (1.02, f"{REFUND},{advanced(1000)},40,0,0"))
        self.assertEqual((c["reck_4_crit_n"], c["reck_4_block_n"], c["refund"]), (1, 0, 1))

    def test_exact_sixty_ms_cluster_excluded(self):
        c = scan((0, INFO), (1, BLOCK), (1.06, BLOCK), (2, BLOCK))
        self.assertEqual(c["red_n"], 1)

    def test_refund_cooldown_runs_from_block_even_when_mana_arrives_late(self):
        c = scan((0, INFO), (1, BLOCK), (1.05, f"{REFUND},{advanced(1000)},40,0,0"),
                 (3.9, BLOCK), (4, BLOCK), (4.06, f"{REFUND},{advanced(1000)},40,0,0"))
        self.assertEqual((c["refund_n"], c["refund"]), (2, 2))

    def test_cluster_starts_cooldowns_even_when_excluded_from_trials(self):
        attacks = [(t, True, "block", True, {105627: 4, 110874: 2}, 0)
                   for t in (1, 1.02, 2, 3, 5)]
        counts = Counter()
        dc.match_attacks(attacks, dict(reck=[1.04], refund=[1.04]), counts)
        self.assertEqual((counts["reck_4_block_n"], counts["refund_n"]), (2, 1))

    def test_each_reckoning_proc_consumes_one_trigger_with_crit_priority(self):
        attacks = [(t, True, kind, True, {105627: 4}, 0)
                   for t, kind in [(1, "crit"), (1.01, "block"), (2, "block"), (2.51, "block")]]
        for procs, expected in [([1.02], 2), ([1.02, 1.03], 1)]:
            with self.subTest(procs=procs):
                counts = Counter()
                dc.match_attacks(attacks, dict(reck=procs), counts)
                self.assertEqual(counts["reck_4_block_n"], expected)

    def test_unmatched_refund_starts_cooldown_without_crediting_the_block(self):
        c = scan((0, INFO), (1, BLOCK), (1.08, f"{REFUND},{advanced(1000)},40,0,0"),
                 (2, BLOCK), (4, BLOCK), (4.08, BLOCK), (4.09, f"{REFUND},{advanced(1000)},40,0,0"))
        self.assertEqual((c["refund_n"], c["refund"]), (2, 1))

    def test_resolve_cooldown_begins_on_the_triggering_block(self):
        attacks = [(t, True, "block", True, {}, 4) for t in (1, 1.5, 2, 2.999, 4)]
        counts = Counter()
        dc.match_attacks(attacks, dict(resolve=[1.025, 2.025, 4.025]), counts)
        self.assertEqual((counts["resolve_n"], counts["resolve"]), (5, 3))
        self.assertEqual((counts["resolve_ready_n"], counts["resolve_ready"]), (3, 3))
        self.assertEqual((counts["resolve_cooling_n"], counts["resolve_cooling"]), (2, 0))

    def test_gear_trials_require_own_effects_and_current_record(self):
        info = INFO
        for item, replacement in zip((10763, 10711, 7718, 6125, 3844), sorted(dc.SET)):
            info = info.replace(f"({item},", f"({replacement},")
        hit = f"SWING_DAMAGE,{MOB},{PLAYER},100,150,-1,1,nil,50,nil,nil,nil,nil"
        resolve = f"SPELL_HEAL,{PLAYER},{PLAYER},1324296,Resolve,1,50,50,0,0"
        stack = f"SPELL_AURA_APPLIED,{PLAYER},{PLAYER},1324308,Ogre Dominance,1,BUFF"
        c = scan((0, info), (1, hit), (1.01, resolve.replace(PLAYER, ALLY, 1)),
                 (1.02, stack.replace(PLAYER, ALLY, 1)), (2, hit), (2.01, resolve), (2.02, stack))
        self.assertEqual((c["resolve_n"], c["resolve"], c["stack_n"], c["stack"]), (2, 1, 2, 1))

    def test_worn_item_procs_count_against_their_trigger_events(self):
        table = {10763: dict(name="Test sword", ppm=2, spell=900, buff=901, trigger="hit")}
        dmg = f"SPELL_DAMAGE,{PLAYER},{MOB},900,Test Proc,4,30,30,-1,4,0,0,0,nil,nil,nil"
        aura = f"SPELL_AURA_APPLIED,{PLAYER},{PLAYER},901,Test Proc,4,BUFF"
        with patch.object(dc.item_effects, "known_rates", return_value=table):
            c = scan((0, INFO), (1, SWING), (1.01, dmg), (1.05, aura), (2, SWING), (3, SWING),
                     (3.5, dmg.replace(PLAYER, ALLY, 1)))
        self.assertEqual((c["proc_10763_n"], c["proc_10763"]), (3, 1))   # the aura 40 ms later is the same proc
        effect = dict(trigger="hit", kind="damage", chance=None, ppm=2.0, rate_source="measured")
        items = dict(equipped=[dict(item_id=10763, effects=[effect])])
        dc.item_procs(items, Counter(proc_10763_n=100, proc_10763=10))
        self.assertEqual(effect["rate_source"], "measured")              # too few events: the prior stays
        dc.item_procs(items, Counter(proc_10763_n=1000, proc_10763=50))
        self.assertEqual(effect["rate_source"], "log")
        self.assertAlmostEqual(effect["chance"], (50 + 20 * 2 * 2 / 60) / 1020, places=5)
        self.assertIsNone(effect["ppm"])
        self.assertIn("50 procs in 1000", effect["rate_note"])

    def test_struck_proc_counts_ready_hits_by_kind_and_flags_early_procs(self):
        table = {10763: dict(name="Test mark", chance=0.02, buff=901, trigger="struck", source="tooltip")}
        struck = f"SWING_DAMAGE,{MOB},{PLAYER},100,150,-1,1,nil,nil,nil,nil,nil,nil"
        bolt = f"SPELL_DAMAGE,{MOB},{PLAYER},700,Bolt,4,30,30,-1,4,0,0,0,nil,nil,nil"
        aura = f"SPELL_AURA_APPLIED,{PLAYER},{PLAYER},901,Test Mark,1,BUFF"
        events = ((0, INFO), (1, struck), (2, struck), (2, aura),   # proc on a swing
                  (3, struck), (5, bolt),                             # cooling down (10 s): no rolls
                  (13, aura), (13.02, bolt),                          # proc logged before its spell hit
                  (15, aura), (15.01, struck),                        # 2 s after the last: early
                  (30, struck), (31, bolt))
        with tempfile.TemporaryDirectory() as tmp, patch.object(dc.item_effects, "known_rates", return_value=table):
            path = Path(tmp) / "events.txt"
            path.write_text("".join(f"12/9/2026 22:00:{t:06.3f}-5  {event}\n" for t, event in events),
                            encoding="utf8")
            c = dc.scan(path, ME, {10763: 10})
            lines = dc.proc_report(c, table)
        self.assertEqual(c["proc_10763"], 3)
        self.assertEqual(c["proc_10763_n"], 6)          # 1, 2, 13.02, 15.01, 30, 31 s
        self.assertEqual((c["proc_10763_by_melee"], c["proc_10763_by_spell"]), (2, 1))
        self.assertEqual((c["proc_10763_n_melee"], c["proc_10763_n_spell"]), (4, 2))
        self.assertEqual((c["proc_10763_spaced"], c["proc_10763_early"]), (2, 1))
        table_row = next(line for line in lines if line.startswith("| Test mark"))
        self.assertIn("| 6 | 3 | 50.00% | 2.00% (tooltip) | 0.1 | melee 2/4, spell 1/2 | 1 of 2 |", table_row)

    def test_ogre_counts_contact_at_zero_damage_and_a_refresh_at_the_cap(self):
        info = INFO
        for item, replacement in zip((10763, 10711, 7718, 6125, 3844), sorted(dc.SET)):
            info = info.replace(f"({item},", f"({replacement},")
        dose = f"SPELL_AURA_APPLIED_DOSE,{PLAYER},{PLAYER},1324308,Ogre Dominance,1,BUFF,20"
        refresh = f"SPELL_AURA_REFRESH,{PLAYER},{PLAYER},1324308,Ogre Dominance,1,BUFF"
        physical = f"SPELL_DAMAGE,{MOB},{PLAYER},123,Strike,1,100,150,-1,1,nil,50,nil,nil,nil,nil"
        c = scan((0, info), (1, BLOCK), (1.01, dose), (1.011, refresh), (2, BLOCK),
                 (4, BLOCK.replace("BLOCK", "ABSORB")), (4.03, refresh),
                 (6.9, physical), (7, physical), (7.04, refresh),
                 (10, physical.replace("Strike,1,", "Bolt,8,")),
                 (11, physical.replace("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE")),
                 (12, BLOCK.replace("BLOCK", "PARRY")))
        self.assertEqual((c["ogre_ready_n"], c["ogre_ready"]), (3, 3))
        self.assertEqual((c["ogre_prevented_n"], c["ogre_prevented"]), (2, 2))
        self.assertEqual((c["ogre_cooling_n"], c["ogre_cooling"]), (2, 0))

    def test_invalid_damage_does_not_stop_later_trials(self):
        c = scan((0, INFO), (1, f"SWING_DAMAGE,{MOB},{PLAYER},bad"),
                 (2, f"SPELL_DAMAGE,{PLAYER},{MOB},350026,Shadow Bolt,1,nan"),
                 (3, BLOCK))
        self.assertEqual((c["red_n"], c["oil_hits"], c["oil_damage"]), (1, 0, 0))

    def test_refresh_recounts_old_cache_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "WoWCombatLog-120926_220000.txt"
            path.write_text("", encoding="utf8")
            old = dict(counts=dict(red_n=50), fingerprint=[0, path.stat().st_mtime_ns])
            state = dict(version=2, guid=ME, sessions={"2026-12-09T22:00:00": old})
            (root / "defense.json").write_text(json.dumps(state), encoding="utf8")
            cfg = dict(character=dict(guid=ME))
            with patch.object(dc.fpl_logs, "find_logs", return_value=[path]), patch.object(
                    dc, "scan", return_value=Counter(red_n=2)) as scanner:
                dc.refresh(cfg, root)
                refreshed = dc.refresh(cfg, root)
                self.assertEqual(refreshed["counts"]["red_n"], 2)
                self.assertEqual(refreshed["legacy_sessions"], {})
                scanner.assert_called_once_with(path, ME, None)

    def test_legacy_sessions_survive_missing_logs_until_stable_rescan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "WoWCombatLog-120926_220000.txt"
            path.write_text("", encoding="utf8")
            date = "2026-12-09T22:00:00"
            missing = "2026-12-08T22:00:00"
            old = dict(counts=dict(red_n=50), fingerprint=[0, path.stat().st_mtime_ns])
            state = dict(version=1, guid=ME, sessions={date: old, missing: old}, counts=dict(red_n=100))
            (root / "defense.json").write_text(json.dumps(state), encoding="utf8")
            cfg = dict(character=dict(guid=ME))
            with patch.object(dc.fpl_logs, "find_logs", return_value=[]) as logs:
                dc.refresh(cfg, root)
                cached = dc.load(ME, root)
                self.assertEqual(cached["counts"], {})
                self.assertEqual(cached["sessions"], {})
                self.assertEqual(cached["legacy_sessions"][date]["counts"], old["counts"])
                self.assertEqual(dc.load(OTHER, root), {})
                logs.return_value = [path]

                def growing_log(filename, guid, cooldowns=None):
                    filename.write_text("appended", encoding="utf8")
                    return Counter(red_n=99)

                with patch.object(dc, "scan", side_effect=growing_log):
                    unstable = dc.refresh(cfg, root)
                    self.assertEqual(unstable["counts"], {})
                    self.assertEqual(unstable["legacy_sessions"], cached["legacy_sessions"])
                with patch.object(dc, "scan", return_value=Counter(red_n=2)):
                    dc.refresh(cfg, root)
                logs.return_value = []
                current = dc.refresh(cfg, root)
                self.assertEqual(current["counts"], {"red_n": 2})
                self.assertEqual(set(current["sessions"]), {date})
                self.assertEqual(set(current["legacy_sessions"]), {missing})
                self.assertEqual(current["legacy_sessions"][missing]["fingerprint"], old["fingerprint"])
                report = (root / "defense-validation.md").read_text(encoding="utf8")
                self.assertIn("exclude 1 older session", report)
                self.assertNotIn(missing, report)
