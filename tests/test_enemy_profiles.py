"""pipeline/enemy_profiles.py and the simulator's dual wielding enemy."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import enemy_observations as ep
from model import pull_sim as ps
from test_pull_sim import mobs, one, setup


def sessions(**kinds):
    """One session per key with one pull; kinds are name=(id, rolls, misses)."""
    return {key: dict(rows=[dict(enemies=[dict(id=npc, name=name, rolls=rolls, misses=misses)
                                          for name, (npc, rolls, misses) in group.items()])])
            for key, group in kinds.items()}


class DualWield(unittest.TestCase):
    def test_replay_excludes_entire_sessions_including_archived_logs(self):
        history = sessions(other=dict(Monk=(4540, 150, 36)), empty={})
        history.update({"2026-12-12T15:22:09": {}, "2026-11-07T21:35:48": {}})
        data = dict(per_pull=[dict(log="WoWCombatLog-121226_152209.txt"),
                              dict(log=None, skip="not in the logs"),
                              dict(log="Archive-WoWCombatLog-110726_213548.txt")])
        self.assertEqual(ep.replay_sample(history, data), {"other": history["other"]})
        data["per_pull"].append(dict(log="unknown"))
        self.assertEqual(ep.replay_sample(history, data), {})
        self.assertEqual(len(history), 4)

    def test_the_misses_decide_or_leave_it_open(self):
        self.assertIs(ep.dual_wield(273, 70, 0.07), True)       # Gelihast: 25.6%
        self.assertIs(ep.dual_wield(757, 57, 0.07), False)      # Krol'dok Brute: 7.5%
        self.assertIsNone(ep.dual_wield(12, 2, 0.07))
        self.assertIsNone(ep.dual_wield(0, 0, 0.07))

    def test_ids_come_from_the_sessions_not_skipped(self):
        history = sessions(a=dict(Gelihast=(6243, 200, 52), Brute=(1, 400, 30)),
                           b=dict(Monk=(4540, 150, 36), Brute=(1, 400, 26)))
        self.assertEqual(ep.dual_wielders(history), {6243, 4540})
        self.assertEqual(ep.dual_wielders(history, skip={"b"}), {6243})
        self.assertEqual(ep.dual_wielders(None), frozenset())

    def test_offhand_observations_do_not_leak_from_an_excluded_session(self):
        history = sessions(a=dict(Wolf=(1001, 3, 0)), b=dict(Wolf=(1001, 2, 0)))
        history["a"]["rows"][0]["enemies"][0]["offhand"] = True
        self.assertEqual(ep.dual_wielders(history), {1001})
        self.assertEqual(ep.dual_wielders(history, skip={"a"}), set())

    def test_rows_scanned_before_the_counts_existed_are_ignored(self):
        history = dict(a=dict(rows=[dict(enemies=[dict(id=5, name="Old")])]))
        self.assertEqual(ep.tallies(history), {})
        self.assertEqual(ep.mark(history), frozenset())
        self.assertIs(history["a"]["rows"][0]["enemies"][0]["dual_wield"], False)

    def test_mark_sets_every_row(self):
        history = sessions(a=dict(Gelihast=(6243, 200, 52), Brute=(1, 400, 30)))
        ep.mark(history)
        flags = {e["name"]: e["dual_wield"] for e in history["a"]["rows"][0]["enemies"]}
        self.assertEqual(flags, dict(Gelihast=True, Brute=False))

    def test_session_key(self):
        self.assertEqual(ep.session_key("WoWCombatLog-121226_152209.txt"), "2026-12-12T15:22:09")
        self.assertEqual(ep.session_key("Archive-WoWCombatLog-110726_213548.txt"), "2026-11-07T21:35:48")
        self.assertIsNone(ep.session_key("notes.txt"))
        self.assertIsNone(ep.session_key(None))     # a pull the logs do not hold

    def test_the_simulated_enemy_misses_19_points_more(self):
        s = setup()
        plain = mobs(1, leave=600.0)
        both = tuple(replace(m, dual_wield=True) for m in plain)
        rate = {}
        for name, group in (("one", plain), ("two", both)):
            r = one(s, ps.Encounter(mobs=group, max_seconds=600), ps.Start(mana=0, seal=None), seed=2)
            rate[name] = r.counts["miss"] / r.counts["swings_in"]
        self.assertAlmostEqual(rate["two"] - rate["one"], ps.DUAL_WIELD_MISS, delta=0.05)


ME = "Player-1-0000000A"
WOLF = "Creature-0-1-1-1-1001-000000000A"
BEAR = "Creature-0-1-1-1-1002-000000000B"


def adv(guid, hp, level):
    return f"{guid},0000000000000000,{hp},{hp},10,0,100,0,0,0,1,0,0,0,1.0,2.0,1,0.5,{level}"


def swing(stamp, src, name, base, crit=False, level=30):
    return (f'12/13/2026 21:00:{stamp}-5  SWING_DAMAGE,{src},"{name}",0xa48,0x0,{ME},"Me",0x511,0x0,'
            f'{adv(src, 500, level)},{base // 2},{base},-1,1,0,0,0,{"1" if crit else "nil"},nil,nil')


def missed(stamp, src, name, kind="DODGE"):
    return f'12/13/2026 21:00:{stamp}-5  SWING_MISSED,{src},"{name}",0xa48,0x0,{ME},"Me",0x511,0x0,{kind},nil'


LOG = [
    swing("01.000", WOLF, "Wolf", 100),
    swing("03.000", WOLF, "Wolf", 110),
    missed("05.000", WOLF, "Wolf"),
    swing("07.000", WOLF, "Wolf", 90, crit=True),
    missed("09.000", WOLF, "Wolf", "IMMUNE"),
    f'12/13/2026 21:00:09.500-5  SPELL_DAMAGE,{BEAR},"Bear",0xa48,0x0,{ME},"Me",0x511,0x0,1234,"Maul",0x1,'
    f'{adv(BEAR, 900, 31)},40,40,-1,1,0,0,0,nil,nil,nil,ST',
    swing("10.000", BEAR, "Bear", 300, level=31),
    f'12/13/2026 21:00:12.000-5  UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{WOLF},"Wolf",0xa48,0x0,0',
]


def unit(session, npc, level, landed, gaps=(), rolls=None, contact=10.0, schools=None):
    return dict(session=session, npc=npc, name=str(npc), level=level, player=40, contact=contact, life=contact,
                hp=500, rolls=len(landed) if rolls is None else rolls, misses=0, crits=0, crushes=0,
                landed=list(landed), gaps=list(gaps), schools=schools or {}, spell_names=[])


class KindProfiles(unittest.TestCase):
    def test_swing_mix_weights_attempts_separately_from_raw_damage(self):
        boss = dict(raw=300, rolls=10, kind=dict(swing_school=8))
        add = dict(raw=100, rolls=20)
        mix = ep.swing_mix([(1, dict(enemies=[boss])), (.5, dict(enemies=[add]))])
        self.assertEqual(mix, dict(physical=.5, pulls=2, samples=30, damage={"NATURE": .75}))
        self.assertIsNone(ep.swing_mix([(1, dict(enemies=[add]))]))

    def test_native_offhand_flag_survives_both_scans(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from pipeline import history_store
        from pipeline import rotation_observations

        with TemporaryDirectory() as folder:
            path = Path(folder) / "log.txt"
            path.write_text(missed("01.000", WOLF, "Wolf").replace("DODGE,nil", "DODGE,1"), encoding="utf8")
            rows = ep.unit_rows({"a": ep.scan_log(path, ME)})
        self.assertEqual(ep.dual_wielders_from_rows(rows), {1001})
        event = SimpleNamespace(ev="SWING_MISSED", sfx=["DODGE", "1"])
        swing = rotation_observations._swing(event, WOLF)
        trace = dict(incoming=[dict(swing, t=0)], targets={WOLF: {}})
        self.assertTrue(history_store.health_record(trace, WOLF, dict(first=0))["offhand"])
        event.sfx = ["ABSORB", "nil", "1", "100", "1"]
        self.assertFalse(rotation_observations._swing(event, WOLF).get("offhand"))

    def test_scan_log_reads_swings_spells_and_deaths(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "WoWCombatLog-121326_210000.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(LOG) + "\n")
            scan = ep.scan_log(path, ME)
            again = ep.scanned([path], ME)
        self.assertEqual(list(again), ["2026-12-13T21:00:00"])
        self.assertEqual([s[2] for s in scan["swings"]], ["HIT", "HIT", "DODGE", "HIT", "IMMUNE", "HIT"])
        self.assertEqual(scan["swings"][0][3], 100)
        self.assertTrue(scan["swings"][3][4])
        self.assertEqual(scan["spells"][0][2:6], [1234, "Maul", 1, 40])
        self.assertEqual(scan["units"][WOLF][3] - scan["units"][WOLF][1], 11.0)    # death 11 s after contact
        self.assertEqual(scan["units"][WOLF][4], 30)
        self.assertEqual(scan["units"][WOLF][6], 1)              # power type from the advanced fields: rage
        self.assertEqual(scan["gaps"][WOLF], [2.0, 2.0, 2.0, 2.0])
        rows = {r["npc"]: r for r in ep.unit_rows(again)}
        self.assertEqual(rows[1001]["rolls"], 4)                 # the immune swing rolled nothing
        self.assertEqual(rows[1001]["landed"], [100, 110])       # crits are left out of hit size
        self.assertEqual(rows[1001]["swing_schools"], [1])
        self.assertEqual(rows[1001]["power"], 1)
        self.assertEqual(rows[1002]["schools"], {"1": [1, 40]})

    def test_a_kind_with_few_hits_stays_near_the_level_curve(self):
        rows = []
        for k in range(20):                                       # 20 kinds that hit like the curve
            rows.append(unit("a", 100 + k, 30, [100 * (1 + 0.1 * (k % 3 - 1))] * 40))
        rows.append(unit("a", 1, 30, [300] * 200))                # hits three times as hard, well sampled
        rows.append(unit("a", 2, 30, [300] * 2))                  # the same, two hits
        profiles = ep.kind_profiles(rows)
        strong = ep.hit_at(profiles, 1, 30) / ep.hit_at(profiles, 999, 30)
        weak = ep.hit_at(profiles, 2, 30) / ep.hit_at(profiles, 999, 30)
        self.assertGreater(strong, 2.0)
        self.assertLess(weak, strong)
        self.assertIsNone(ep.hit_at(None, 1, 30))

    def test_speed_needs_enough_gaps(self):
        rows = [unit("a", 1, 30, [100] * 20, gaps=[1.0] * 30), unit("a", 2, 30, [100] * 20, gaps=[1.0] * 5),
                unit("a", 3, 30, [100] * 20, gaps=[2.0] * 100)]
        kinds = ep.kind_profiles(rows)["kinds"]
        self.assertEqual(kinds["1"]["speed"], 1.0)
        self.assertEqual(kinds["2"]["speed"], 2.0)               # pooled median

    def test_held_out_leaves_the_session_out(self):
        rows = [unit(s, 1, 30, [200] * 30) for s in "abc"] + [unit(s, 2, 30, [100] * 30) for s in "abc"]
        check = ep.held_out(rows)
        self.assertLess(check["hit"]["kind"], check["hit"]["pooled"])
        self.assertEqual(check["hit"]["known_share"], 1.0)

    def test_mark_sets_the_kind(self):
        rows = [unit("a", 1, 30, [200] * 30, gaps=[1.5] * 30)] + [unit("a", 2, 30, [100] * 30)]
        rows[0]["swing_schools"] = [64]
        kinds = ep.kind_profiles(rows)
        history = sessions(a=dict(Wolf=(1, 100, 6), Other=(77, 100, 6)))
        for enemy in history["a"]["rows"][0]["enemies"]:
            enemy["level"] = 30
        ep.mark(history, kinds=kinds)
        wolf, other = history["a"]["rows"][0]["enemies"]
        self.assertEqual(wolf["kind"]["speed"], 1.5)
        self.assertEqual(wolf["kind"]["swing_school"], 64)
        self.assertEqual(other["kind"]["swing_school"], 1)
        rows.append(dict(rows[0], session="b", swing_schools=[1]))
        self.assertEqual(ep.kind_profiles(rows)["kinds"]["1"]["swing_school"], 1)
        self.assertEqual(ep.kind_profiles(rows, skip={"b"})["kinds"]["1"]["swing_school"], 64)
        self.assertAlmostEqual(wolf["kind"]["hit"], ep.hit_at(kinds, 1, 30))
        self.assertEqual(other["kind"]["speed"], kinds["speed"])

    def test_describe_lists_the_kinds(self):
        rows = [unit("a", 1, 30, [200] * 30), unit("b", 1, 30, [210] * 30), unit("a", 2, 30, [100] * 30)]
        profiles = ep.kind_profiles(rows)
        text = ep.describe(profiles, ep.held_out(rows), rows)
        self.assertIn("| 1 (1) |", text)



class HistoryRefresh(unittest.TestCase):
    def test_special_contacts_are_the_enemys_flagged_hits(self):
        from pipeline import history_store
        trace = dict(incoming_damage=[dict(t=2, target=WOLF, ogre_contact=True), dict(t=3, target=WOLF),
                                      dict(t=4, target="other", ogre_contact=True)])
        self.assertEqual(history_store.special_contacts(trace, WOLF), [2])

    def test_a_session_whose_log_is_gone_keeps_its_rows(self):
        from unittest.mock import patch
        from pipeline import history_store
        kept = {"2026-12-01T10:00:00": dict(fingerprint=["old"], rows=[dict(zone="BFD")])}
        with patch.object(history_store.fpl_logs, "find_logs", return_value=[]):
            history_store._update_sessions({}, {"BFD"}, kept)
        self.assertEqual(kept["2026-12-01T10:00:00"]["rows"], [dict(zone="BFD")])

    def test_rescanned_sessions_keep_their_ending_mana(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from pipeline import history_store
        tags = ["mana-boundaries-1", "special-contacts-1"]
        sessions = {"a": dict(fingerprint=["x", *tags], rows=[dict(zone="BFD", end=500)]),
                    "b": dict(fingerprint=["x", "spell-block-1"], rows=[dict(zone="BFD", end=400)])}
        seen = {}

        def stop(addons, rows, *args, **kw):
            seen.update({r["end"]: True for r in rows})
            raise StopIteration
        with TemporaryDirectory() as folder:
            Path(folder, "dungeon-history.json").write_text(json.dumps(dict(version=3, guid="G", sessions=sessions)))
            with patch.object(history_store, "_update_sessions"), \
                    patch.object(history_store.fpl_sv, "recorded_pulls", return_value=[]), \
                    patch.object(history_store.fpl_logs, "match_pulls", side_effect=stop):
                with self.assertRaises(StopIteration):
                    cfg = dict(character=dict(guid="G"), export=dict(match_tolerance_s=1, min_match_cover=0))
                    history_store.refresh(cfg, {}, None, Path(folder))
        self.assertEqual(set(seen), {500, None})


if __name__ == "__main__":
    unittest.main()
