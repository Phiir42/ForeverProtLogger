"""Diagnostic Wisdom counts on synthetic opportunities and a native log fixture."""
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import checkout_paths  # noqa: F401
import wisdom_calibration as wc
import wisdom_clusters as clusters


def melee(t, rank=20166):
    return t, "Melee", {wc.S: rank}


class WisdomPairs(unittest.TestCase):
    def test_first_tick_matches_only_judged_enemies_and_keeps_misses_separate(self):
        me = "Player-1-123"
        player = f'{me},"Player",0x410,0x0'
        a = 'Creature-0-1-2-3-4-5,"Enemy",0x840,0x0'
        b, c, d = [a.replace("4-5", f"4-{i}") for i in (6, 7, 8)]
        events = [(0, f'SPELL_AURA_APPLIED,{player},{unit},20186,"Judgement of Wisdom",2,DEBUFF')
                  for unit in (a, b, c)]
        cast = f'SPELL_CAST_SUCCESS,{player},{a},20922,"Consecration",2'
        hit = f'SPELL_DAMAGE,{player},{a},20922,"Consecration",2,100,100,-1,2,nil,nil,nil,nil,nil,nil'
        miss = f'SPELL_MISSED,{player},{b},20922,"Consecration",2,RESIST'
        events += [(100, cast), (120, hit.replace(a, c)), (999, hit.replace(a, c)),
                   (1000, hit), (1001, hit), (1002, hit.replace(a, d)), (1003, hit.replace(a, c).replace(me, "Other")),
                   (1200, miss), (1201, hit.replace(a, c))]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.txt"
            path.write_text("".join(f"12/9/2026 22:00:{t//1000:02d}.{t%1000:03d}-5  {event}\n"
                                    for t, event in events), encoding="utf8")
            diagnostics = {}
            self.assertEqual(wc.scan(path, me, diagnostics=diagnostics), [])
        self.assertEqual(diagnostics["ground_ticks"], [dict(judged=3, damage=1, missed=1, returns=0)])
        self.assertIn("| 3 | 1 | 1 | 1 | 1 | 0 | 0 |", wc.ground_tick_lines({"a": diagnostics}))

    def test_multi_target_casts_are_isolated_and_kept_out_of_training(self):
        me = "Player-1-123"
        player = f'{me},"Player",0x410,0x0'
        enemy = 'Creature-0-1-2-3-4-5,"Enemy",0x840,0x0'
        other = enemy.replace("4-5", "4-6")
        apply = f'SPELL_AURA_APPLIED,{player},{enemy},20186,"Judgement of Wisdom",2,DEBUFF'
        cast = f'SPELL_CAST_SUCCESS,{player},{enemy},20922,"Consecration",2'
        gain = f'SPELL_ENERGIZE,{player},{player},20268,"Judgement of Wisdom",2,33,0,0'
        events = [(0, apply), (1, apply.replace(enemy, other)), (100, cast), (101, gain), (180, gain),
                  (300, cast), (500, cast), (580, cast), (700, f"UNIT_DIED,{enemy},{other}"), (900, cast)]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.txt"
            path.write_text("".join(f"12/9/2026 22:00:00.{t:03d}-5  {event}\n" for t, event in events),
                            encoding="utf8")
            diagnostics = {}
            rows = wc.scan(path, me, diagnostics=diagnostics)
        self.assertEqual([(r["n"], r["hits"]) for r in rows], [(1, 0)])
        self.assertEqual([c["returns"] for c in diagnostics["multi_ground"]], [2, 0])
        self.assertEqual(diagnostics["multi_ground"][0]["ranks"], [20186, 20186])
        session = dict(rows=[dict(rows[0], n=100, hits=0)], **diagnostics)
        lines = wc.multi_ground_lines({"a": session, "b": session})
        self.assertIn("| 2 | 2 | 1.5 | 1 | 1 | 2.0 | 2 |", wc.multi_ground_lines({"a": session}))
        self.assertIn("| 2 | 4 | 2.4 | 2 | 2 | 3.0 | 4 |", lines)

    def test_return_in_the_overlap_counts_once_and_zero_return_pairs_stay_in(self):
        hits = [melee(t) for t in (100, 130, 300, 330, 500, 530, 700, 730)]
        gains = {wc.S: [99, 140, 211, 510, 560, 703, 715, 753]}
        row, = clusters.count_pairs(hits, gains)
        self.assertEqual((row["pairs"], row["zero"], row["one"], row["two"], row["more"]), (4, 1, 1, 1, 1))
        self.assertEqual(row["before_and_after"], 1)
        self.assertEqual(row["distinct_doubles"], [dict(attacks_ms=[500, 530], returns_ms=[510, 560])])

    def test_both_endpoints_inclusive_and_timing_ties_stay_distinct_from_strict_order(self):
        hits = [melee(t) for t in (100, 180, 400, 430, 700, 730)]
        row, = clusters.count_pairs(hits, {wc.S: [100, 260, 430, 460, 740, 740]})
        self.assertEqual((row["pairs"], row["two"], row["before_and_after"]), (3, 3, 0))
        self.assertEqual([r["returns_ms"] for r in row["distinct_doubles"]], [[100, 260], [430, 460]])

    def test_adjacent_windows_never_reuse_an_energize(self):
        hits = [melee(t) for t in (100, 130, 161, 191)]
        gains = {wc.S: [160, 161]}
        self.assertEqual(clusters.count_pairs(hits, gains), [])
        row, = clusters.count_pairs(hits, gains, window_ms=30)
        self.assertEqual((row["pairs"], row["one"]), (2, 2))

    def test_mixed_missed_simultaneous_or_nonmelee_attacks_cannot_qualify(self):
        for trigger in ("Melee miss", "Holy Strike", "Judgement of Fury", "Consecration", "Windfury Totem"):
            with self.subTest(trigger=trigger):
                self.assertEqual(clusters.count_pairs([melee(100), (130, trigger, {wc.S: 20166})], {}), [])
        for trigger in ("Melee miss", "Judgement of Fury", "Consecration", "Windfury Totem"):
            self.assertEqual(clusters.count_pairs([(t, trigger, {wc.J: 20186}) for t in (100, 130)], {}), [])
        self.assertEqual(clusters.count_pairs([melee(100), melee(100)], {}), [])
        self.assertEqual(clusters.count_pairs([melee(100), melee(181)], {}), [])

    def test_nearby_ineligible_attacks_and_chains_disqualify_the_entire_group(self):
        for hits in ([(20, "Melee miss", {}), melee(100), melee(140)],
                     [melee(100), melee(140), (220, "Judgement", {})],
                     [melee(100), (125, "Consecration", {}), melee(140)],
                     [melee(t) for t in (100, 160, 220, 280)]):
            with self.subTest(hits=hits):
                self.assertEqual(clusters.count_pairs(hits, {wc.S: [110, 155]}), [])

    def test_only_the_same_active_rank_of_each_effect_counts(self):
        for rank in (None, 0, "unknown"):
            self.assertEqual(clusters.count_pairs([melee(t, rank) for t in (100, 140)], {}), [])
        self.assertEqual(clusters.count_pairs([melee(100), melee(140, 20356)], {}), [])
        self.assertEqual(clusters.count_pairs([melee(100), (140, "Melee", {})], {}), [])
        hits = [(100, "Melee", {wc.S: 20166, wc.J: 20186}), (140, "Melee", {wc.S: 20356, wc.J: 20186})]
        row, = clusters.count_pairs(hits, {wc.S: [110, 150], wc.J: [140]})
        self.assertEqual((row["effect"], row["rank"], row["one"]), ("Judgement", 20186, 1))

    def test_separate_ranks_and_trigger_types_without_mutating_the_reader_output(self):
        hits = [melee(100), melee(130), melee(300, 20356), melee(330, 20356),
                (500, "Holy Strike", {wc.S: 20166}), (530, "Holy Strike", {wc.S: 20166})]
        gains = defaultdict(list)
        before = deepcopy((hits, gains))
        rows = clusters.count_pairs(hits, gains)
        self.assertEqual({(r["rank"], r["trigger"], r["zero"]) for r in rows},
                         {(20166, "Melee", 1), (20356, "Melee", 1), (20166, "Holy Strike", 1)})
        self.assertEqual((hits, gains), before)

    def test_unordered_inputs_are_rejected(self):
        with self.assertRaises(ValueError):
            clusters.count_pairs([melee(130), melee(100)], {})
        with self.assertRaises(ValueError):
            clusters.count_pairs([melee(100), melee(130)], {wc.S: [160, 110]})
        with self.assertRaises(ValueError):
            clusters.count_pairs([], {}, window_ms=0)

    def test_native_returns_are_separate_by_effect_and_excluded_from_training(self):
        me = "Player-1-123"
        player = f'{me},"Player",0x410,0x0'
        enemy = 'Creature-0-1-2-3-4-5,"Enemy",0x840,0x0'
        swing = f"SWING_DAMAGE,{player},{enemy},100,100,-1,1,nil,nil,nil,nil,nil,nil"
        seal = f'SPELL_ENERGIZE,{player},{player},20168,"Seal of Wisdom",2,50,0,0'
        judged = f'SPELL_ENERGIZE,{player},{player},20268,"Judgement of Wisdom",2,33,0,0'
        events = [(0, f'SPELL_AURA_APPLIED,{player},{player},20166,"Seal of Wisdom",2,BUFF'),
                  (5, f'SPELL_AURA_APPLIED,{player},{enemy},20186,"Judgement of Wisdom",2,DEBUFF'),
                  (100, swing), (115, seal), (115, judged), (130, swing), (150, seal),
                  (155, judged.replace(me, "Player-1-999", 1)), (300, swing)]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.txt"
            path.write_text("".join(f"12/9/2026 22:00:00.{t:03d}-5  {event}\n" for t, event in events),
                            encoding="utf-8")
            rows = {r["effect"]: r for r in clusters.scan(path, me)}
            training = wc.scan(path, me)
        self.assertEqual((rows["Seal"]["two"], rows["Judgement"]["one"]), (1, 1))
        self.assertEqual(rows["Seal"]["weapon"], "unknown")
        self.assertEqual(sorted((r["effect"], r["n"], r["returns"]) for r in training),
                         [("Judgement", 1, 0), ("Seal", 1, 0)])
