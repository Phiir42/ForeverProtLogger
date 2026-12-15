"""Passive mana observations in the Lua mock and offline comparison."""
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from harness import CORE_FILES, Game
import checkout_paths  # noqa: F401
import mana_probe as audit


class ManaCapture(unittest.TestCase):
    def start(self):
        g = Game(addon_files=CORE_FILES)
        g.login()
        g.lua.execute("""
            C_Spell.IsSpellUsable = function(id)
                if id == 1042 then return true, false end
                if id == 3472 then return false, true end
                if id == 10328 then return Mock.secret("boolean", "can"), true end
                if id == 25780 then error("unavailable") end
                return false, false
            end
            C_Spell.GetSpellPowerCost = function(id)
                local cost = ({[1042]=275, [3472]=365, [10328]=465})[id] or 100
                if id == 25780 then cost = Mock.secret("number", "price") end
                return {{type=0, cost=cost, minCost=cost, costPerSec=0, requiredAuraID=0}}
            end
        """)
        g.enter_combat()
        return g

    def test_independent_fields_cast_timing_and_power(self):
        g = self.start()
        g.advance(.3)
        g.lua.execute("C_Spell.IsSpellUsable = function() return false, true end")
        for _ in range(5):
            g.fire("UNIT_POWER_UPDATE", "player", "MANA")
        g.advance(.1)
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-a", 20271)
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-b", g.secret("number", "id"))
        g.advance(.5)
        g.leave_combat()
        g.advance(2)
        m = g.db()["pulls"][-1]["mana_probe"]
        self.assertEqual([r[1] for r in m["rows"]], ["start", "update", "cast", "after"])
        self.assertEqual(m["rows"][0][2].split(":")[1].split(",")[:4], ["10275", "01365", "s1465", "ees"])
        self.assertEqual([x[1] for x in m["casts"]], [20271, 0])
        self.assertAlmostEqual(m["casts"][0][0], .4, places=2)
        self.assertNotIn("failed", m)

    def test_caps_and_new_pull(self):
        g = self.start()
        for _ in range(245):
            g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast", 20271)
            g.advance(.1)
        g.leave_combat()
        g.enter_combat()
        g.leave_combat()
        a, b = [p["mana_probe"] for p in g.db()["pulls"][-2:]]
        self.assertTrue(a["capped"] and a["casts_capped"])
        self.assertEqual((len(a["rows"]), len(a["casts"])), (240, 160))
        self.assertEqual(len(b["rows"]), 1)

    def test_exit_and_first_visible_drink_are_separate(self):
        g = self.start()
        g.lua.execute("""
            UnitPower = function() return amount end
            UnitPowerMax = function() return 1200 end
            GetManaRegen = function() return rate, 0 end
            amount, rate = 180, 20
        """)
        g.leave_combat()
        g.advance(2)
        g.lua.execute("""
            amount, rate = 268, 103
            Mock.addAura({spellId=1135,name="Drink",duration=30,sourceUnit="player"})
        """)
        g.fire("UNIT_AURA", "player")
        g.advance(.75)
        g.lua.execute("amount = 600")
        g.fire("UNIT_AURA", "player")
        g.advance(.75)
        probe = g.db()["pulls"][-1]["mana_probe"]
        self.assertEqual(probe["exit"], dict(mana=180, cap=1200, delay=0, regen=20))
        self.assertEqual(probe["drink"]["mana"], 268)
        self.assertEqual(probe["drink"]["regen"], 103)
        self.assertEqual(probe["drink"]["spell_id"], 1135)
        self.assertGreaterEqual(probe["drink"]["delay"], 2)
        self.assertEqual(g.errors, [])

    def test_secret_exit_retries_once_and_does_not_cross_pulls(self):
        g = self.start()
        g.lua.execute("""
            UnitPower = function() return amount or Mock.secret("number", "mana") end
            UnitPowerMax = function() return 1000 end
        """)
        g.leave_combat()
        g.lua.execute("amount = 37")
        g.advance(.75)
        g.enter_combat()
        g.lua.execute("amount = nil")
        g.leave_combat()
        g.advance(.75)
        first, second = [p["mana_probe"] for p in g.db()["pulls"][-2:]]
        self.assertEqual(first["exit"]["mana"], 37)
        self.assertGreaterEqual(first["exit"]["delay"], .5)
        self.assertNotIn("exit", second)
        self.assertEqual(g.errors, [])

    def test_unusable_and_unknown_flags_keep_their_independent_values(self):
        g = self.start()
        g.lua.execute("""
            C_Spell.IsSpellUsable = function(id)
                if id == 1042 then return true, true end
                if id == 3472 then return false, Mock.secret("boolean", "mana") end
                if id == 10328 then return nil, false end
                if id == 25780 then return false, false end
                return true, nil
            end
        """)
        g.fire("UNIT_POWER_UPDATE", "player", "MANA")
        g.advance(.4)
        g.leave_combat()
        g.advance(1)
        state = g.db()["pulls"][-1]["mana_probe"]["rows"][-1][2]
        cells = state.split(":")[1].split(",")
        self.assertEqual(cells[:5], ["11275", "0s365", "?0465", "00s", "1?100"])
        self.assertEqual(g.errors, [])


class ManaComparison(unittest.TestCase):
    def test_rank_checks_separate_reserve_failures_from_unnecessary_downranks(self):
        def at(mana):
            return {k: (v, mana < v) for k, v in zip((*audit.GROUND, audit.SHIELD, *audit.EXTRA),
                                                     (122, 212, 288, 135, 275, 365, 465, 339), strict=True)}

        for mana, expected in [(100, "match_bounded_match"), (211, "match_bounded_match"),
                               (265, "match_bounded_under"), (275, "match_bounded_match"),
                               (288, "over_bounded_match"), (347, "over_bounded_under"),
                               (365, "over_bounded_match"), (423, "match_bounded_under"),
                               (465, "match_bounded_match")]:
            self.assertEqual(audit.reserve_check(at(mana), mana), "direct_" + expected, mana)
        checks = at(465)
        checks[1042] = 275, True
        self.assertEqual(audit.reserve_check(checks, 465), "contradiction")
        del checks[audit.SHIELD]
        self.assertEqual(audit.reserve_check(checks, 465), "missing")

    def test_recovery_uses_elapsed_offsets_and_rejects_cap_changes(self):
        probe = dict(exit=dict(mana=310, cap=500, delay=.5), drink=dict(spell_id=1135, delay=4, cap=500))
        pull = dict(id=2, start=100, duration=10, mana_probe=probe)
        readings = [(110.8, 300, 500), (111.0, 300, 500), (114.4, 460, 600)]
        end, drink = audit.recovery_rows(pull, .4, readings, [])
        self.assertEqual((end["phase"], end["evidence"], end["difference"]), ("exit", "bracketed", 10))
        self.assertEqual(drink["evidence"], "different_cap")
        self.assertNotIn("difference", drink)
        self.assertEqual(list(audit.recovery_rows(pull, None, [], []))[0]["evidence"], "unaligned")
        self.assertEqual(list(audit.recovery_rows(dict(mana_probe={}), None, [], [])), [])

    def test_alignment_and_ambiguous_readings(self):
        p = dict(start=100, clock="coarse", mana_probe=dict(casts=[[1, 1], [2, 2]]))
        self.assertIsNone(audit.alignment(p, {1: [101.6]}))
        self.assertIsNone(audit.alignment(p, {1: [101.6], 2: [103.2]}))
        self.assertAlmostEqual(audit.alignment(p, {1: [101.6], 2: [102.6]}), .6)
        self.assertEqual(audit.balance(1, [(1, 200, 500)], [.9]), ("near_change", None))
        self.assertEqual(audit.balance(1, [(.9, 200, 500), (1.1, 200, 550)], []), ("changing", None))
        self.assertEqual(audit.balance(1, [(1.05, 200, 500)], []), ("nearby", 200))

    def test_player_ownership_threshold_equality_and_unknown_flags(self):
        start = datetime(2026, 12, 12, 20).timestamp()
        probe = dict(v=1, casts=[[1, 20271]], ids=[1042, 3472, 10328, 25780],
                     rows=[[2, "update", "1:10275,01365,00465,01332"]])
        snap = dict(time=start - 1, complete=True, stats={"level": 49}, header=dict(guid="Player-1"),
                    spellbook=dict(spells=[dict(spell_id=i) for i in probe["ids"]]))
        db = dict(snapshots=[snap], pulls=[dict(id=1, start=start, clock="anchored", mana_probe=probe)])

        def line(t, event, owner, mana):
            return (f'12/12/2026 20:00:{t}-5  {event},Player-1,"A",0,0,Creature-1,"B",0,0,20271,"J",1,'
                    f'{owner},0000000000000000,1,1,0,0,0,0,0,0,0,{mana},500,0,0,0,0,0,0\n')

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.txt"
            path.write_text(line("01.000", "SPELL_CAST_SUCCESS", "Player-1", 400)
                            + line("01.900", "SPELL_DAMAGE", "Player-1", 332)
                            + line("02.000", "SPELL_DAMAGE", "Creature-1", 100)
                            + line("02.100", "SPELL_DAMAGE", "Player-1", 332))
            report = audit.compare(db, [path])
            self.assertEqual(report["thresholds"][-1], dict(spell=25780, price=332,
                             evidence="bracketed_short", rows=1, pulls=1, min_mana=332, max_mana=332, conflicts=1))
            probe["rows"].extend([[2.01, "update", "1:10275,01365,00465,01332"],
                                  [2.02, "update", "1:10300,01365,00465,01332"]])
            groups = audit.compare(db, [path])["thresholds"]
            self.assertEqual([(s["price"], s["rows"], s["pulls"]) for s in groups if s["spell"] == 1042],
                             [(275, 2, 1), (300, 1, 1)])
            del probe["rows"][1:]
            snap.update(slim=True, spell_ids="1042,3472,10328,25780")
            del snap["spellbook"]
            self.assertEqual(audit.compare(db, [path]), report)
            snap.pop("spell_ids")
            snap["spellbook"] = dict(restored=True, spells=[dict(spell_id=1042)])
            inferred = audit.compare(db, [path])["spells"][1042]
            self.assertEqual(inferred, {"flags_10": 1, "unconfirmed_rank": 1, "inferred_bracketed_covered": 1})
        self.assertEqual(report["totals"]["bracketed"], 1)
        self.assertEqual(report["spells"][1042]["bracketed_covered"], 1)
        self.assertEqual(report["spells"][3472]["bracketed_short"], 1)
        self.assertEqual(report["spells"][10328], {"flags_00": 1})
        self.assertEqual([x["spell"] for x in report["conflicts"]], [25780])
