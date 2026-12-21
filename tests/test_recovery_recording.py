"""Between-pull recovery records (Recovery.lua) in the mock client: drinks and food with their start, length, end and
how they ended, power update times while drinking, the mana ladder from C_Spell.IsSpellUsable, moving and standing
time, the party's drinks, and the bounds and guards (hidden answers, duplicate events, reloads, the cap).

The mock reproduces what the Forever client showed the probes: current mana is secret even out of combat. The answers
that matter (party auras out of combat, IsSpellUsable's mana flag out of combat, the moving events, aura points) come
from the game; the self-checks in pipeline/client_checks.py report them.

Run from the repository root:
    .venv\\Scripts\\python -m unittest tests.test_recovery_recording -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Game

DRINK, FOOD = 1135, 1127
DRINK_DESC = "Restores 2394 mana over 30 sec. Must remain seated while drinking."
FOOD_DESC = "Restores 2148 health over 30 sec. Must remain seated while eating."

# Moving events and IsPlayerMoving exist on retail-derived clients; the mock lists them as synthetic. A party member
# (party1, a priest healer) whose auras the test sets in PartyAuras. Mana: TestMana is the hidden current mana that
# IsSpellUsable compares with each spell's cost, as the client does.
PRELUDE = """
Mock.allowEvents({ "PLAYER_STARTED_MOVING", "PLAYER_STOPPED_MOVING" })
TestMoving = false
IsPlayerMoving = function() return TestMoving end
TestMana = 2000
PartyAuras = {}
TestParty = false
local byIndex = C_UnitAuras.GetAuraDataByIndex
C_UnitAuras.GetAuraDataByIndex = function(unit, index, filter)
  if unit == "party1" then
    local a = PartyAuras[index]
    if not a then return nil end
    return { name = a.name, spellId = a.spellId, duration = a.duration, expirationTime = a.applied + a.duration,
             auraInstanceID = 900 + index, applications = 0, points = {} }
  end
  return byIndex(unit, index, filter)
end
local exists, guid = UnitExists, UnitGUID
UnitExists = function(unit) if unit == "party1" then return TestParty end return exists(unit) end
TestPartyGuid = "Player-1-00000001"
UnitGUID = function(unit) if unit == "party1" then return TestParty and TestPartyGuid or nil end return guid(unit) end
UnitGroupRolesAssigned = function(unit) if unit == "party1" then return "HEALER" end return "TANK" end
"""


def game():
    g = Game(prelude=PRELUDE).login(advance=12)
    g.lua.execute("""
        C_Spell.IsSpellUsable = function(id)
          local costs = C_Spell.GetSpellPowerCost(id)
          local cost = costs and costs[1] and costs[1].cost or 0
          local short = TestMana < cost
          return not short, short
        end
    """)
    return g


def pull(g, seconds=3):
    g.enter_combat()
    g.advance(seconds)
    g.leave_combat()


def record(g, back=1):
    return g.db()["pulls"][-back].get("recovery")


def episodes(rec):
    out = []
    for part in filter(None, (rec.get("auras") or "").split(";")):
        member, spell, kind, start, dur, stop, how, pts = part.split(" ")
        out.append(dict(member=int(member), id=int(spell), kind=kind, start=float(start),
                        dur=None if dur == "?" else float(dur), stop=float(stop), how=how))
    return out


def drink(g, spell=DRINK, name="Drink", desc=DRINK_DESC, duration=30):
    g.addAura({"spellId": spell, "name": name, "duration": duration, "desc": desc})


class Episodes(unittest.TestCase):
    def test_a_full_drink_ran_out_with_its_ticks_and_mana_steps(self):
        g = game()
        g.G.TestMana = 50
        pull(g)
        g.advance(1)
        drink(g)
        for _ in range(30):
            g.advance(1)
            g.G.TestMana = g.G.TestMana + 83
            g.fire("UNIT_POWER_FREQUENT", "player", "MANA")
        g.removeAura(DRINK)
        g.advance(2)
        pull(g)
        rec = record(g, 2)
        self.assertEqual(rec["why"], "pull")
        [ep] = episodes(rec)
        self.assertEqual((ep["member"], ep["id"], ep["kind"], ep["dur"], ep["how"]), (0, DRINK, "drink", 30.0, "finished"))
        self.assertAlmostEqual(ep["start"], 1.0, delta=0.1)
        self.assertEqual(len(rec["ticks"].split(" ")), 30)
        steps = [tuple(map(float, s.split(" "))) for s in rec["mana"].split(";")]
        rungs = [r for _, r in steps]
        self.assertEqual(rungs, sorted(rungs))
        self.assertGreater(rungs[-1], rungs[0])
        self.assertEqual(rec["reads"]["ladder_bad"], 0)
        self.assertGreater(len(rec["ladder"].split(" ")), 1)
        self.assertGreaterEqual(rec["ended"], 33)
        self.assertEqual(g.errors, [])
        self.assertIsNone(g.secret_path())

    def test_a_short_drink_attempt_is_kept_and_its_description_learned(self):
        # The buff cache's 0.5 s debounce never saw a drink this short.
        g = game()
        pull(g)
        g.advance(1)
        drink(g)
        g.advance(0.2)
        g.removeAura(DRINK)
        g.advance(1)
        pull(g)
        [ep] = episodes(record(g, 2))
        self.assertEqual(ep["how"], "stopped")
        self.assertLess(ep["stop"] - ep["start"], 0.5)
        self.assertIn(DRINK, g.db()["buff_info"])

    def test_moving_ends_a_drink_and_splits_the_gap(self):
        g = game()
        pull(g)
        g.advance(2)
        drink(g)
        g.advance(4)
        g.G.TestMoving = True
        g.fire("PLAYER_STARTED_MOVING")
        g.fire("PLAYER_STARTED_MOVING")     # a duplicate event changes nothing
        g.removeAura(DRINK)
        g.advance(3)
        g.G.TestMoving = False
        g.fire("PLAYER_STOPPED_MOVING")
        g.advance(1)
        pull(g)
        rec = record(g, 2)
        [ep] = episodes(rec)
        self.assertEqual(ep["how"], "moved")
        self.assertEqual(len(rec["moves"].split(";")), 2)
        self.assertAlmostEqual(rec["moving_s"], 3.0, delta=0.1)
        self.assertAlmostEqual(rec["still_s"] + rec["moving_s"], rec["ended"], delta=0.01)
        self.assertIs(rec["moving_at_open"], False)

    def test_eating_and_drinking_together_end_at_combat(self):
        g = game()
        pull(g)
        g.advance(1)
        drink(g)
        g.addAura({"spellId": FOOD, "name": "Food", "duration": 30, "desc": FOOD_DESC})
        g.advance(5)
        pull(g)
        eps = episodes(record(g, 2))
        self.assertEqual(sorted((e["kind"], e["how"]) for e in eps), [("drink", "combat"), ("food", "combat")])

    def test_duplicate_aura_events_open_one_episode(self):
        g = game()
        pull(g)
        drink(g)
        g.fire("UNIT_AURA", "player", {"isFullUpdate": True})
        g.fire("UNIT_AURA", "player", {"isFullUpdate": True})
        g.advance(2)
        pull(g)
        self.assertEqual(len(episodes(record(g, 2))), 1)

    def test_other_buffs_are_not_recorded(self):
        g = game()
        pull(g)
        g.addAura({"spellId": 20217, "name": "Blessing of Kings", "duration": 600, "desc": "Increases total stats."})
        g.advance(2)
        pull(g)
        self.assertEqual(episodes(record(g, 2)), [])


class GapEnds(unittest.TestCase):
    def test_a_loading_screen_or_reload_closes_the_gap(self):
        g = game()
        pull(g)
        drink(g)
        g.advance(3)
        g.fire("PLAYER_LEAVING_WORLD")
        rec = record(g)
        self.assertEqual(rec["why"], "left")
        self.assertEqual(episodes(rec)[0]["how"], "left")

    def test_an_unclosed_gap_stays_open(self):
        g = game()
        pull(g)
        g.advance(3)
        self.assertEqual(record(g)["why"], "open")

    def test_the_gap_stops_at_the_cap(self):
        g = game()
        pull(g)
        g.advance(601, step=0.5)
        rec = record(g)
        self.assertEqual(rec["why"], "cap")
        self.assertAlmostEqual(rec["ended"], 600, delta=1)
        pull(g)
        self.assertEqual(record(g, 2)["why"], "cap")


class Mana(unittest.TestCase):
    def test_full_mana_reaches_the_top_rung(self):
        g = game()
        g.G.TestMana = 1e6
        pull(g)
        g.advance(1)
        pull(g)
        rec = record(g, 2)
        top = len(rec["ladder"].split(" "))
        self.assertEqual(rec["mana"], "0 %d" % top)

    def test_a_spellbook_change_in_the_gap_keeps_the_gaps_ladder(self):
        g = game()
        g.G.TestMana = 1e6
        pull(g)
        g.advance(1)
        g.fire("SPELLS_CHANGED")
        pull(g)
        rec = record(g, 2)
        self.assertTrue(rec.get("ladder"), "the steps' ladder is saved with them")
        self.assertEqual(rec["mana"], "0 %d" % len(rec["ladder"].split(" ")))

    def test_hidden_mana_answers_are_counted_not_stored(self):
        g = game()
        g.lua.execute("C_Spell.IsSpellUsable = function() return Mock.secret('boolean'), Mock.secret('boolean') end")
        pull(g)
        g.fire("UNIT_POWER_FREQUENT", "player", "MANA")
        g.advance(1)
        pull(g)
        rec = record(g, 2)
        self.assertEqual(rec["mana"], "")
        self.assertGreater(rec["reads"]["ladder_hidden"], 0)
        self.assertIsNone(g.secret_path())
        self.assertEqual(g.errors, [])

    def test_no_usable_call_leaves_the_ladder_unread(self):
        g = game()
        g.lua.execute("C_Spell.IsSpellUsable = nil")
        pull(g)
        g.advance(1)
        pull(g)
        self.assertEqual(record(g, 2)["mana"], "")
        self.assertEqual(g.errors, [])

    def test_non_monotone_answers_are_flagged(self):
        g = game()
        g.lua.execute("""
            local n = 0
            C_Spell.IsSpellUsable = function(id) n = n + 1; local short = n % 2 == 0; return not short, short end
        """)
        pull(g)
        g.advance(1)
        pull(g)
        self.assertGreater(record(g, 2)["reads"]["ladder_bad"], 0)


class Party(unittest.TestCase):
    def test_the_healers_drink_is_recorded_with_their_guid(self):
        g = game()
        g.G.TestParty = True
        pull(g)
        g.advance(1)
        g.lua.execute("PartyAuras[1] = { name = 'Drink', spellId = 1135, duration = 30, applied = GetTime() }")
        g.fire("UNIT_AURA", "party1", {"isFullUpdate": True})
        g.advance(10)
        g.lua.execute("PartyAuras[1] = nil")
        g.fire("UNIT_AURA", "party1", {"isFullUpdate": True})
        g.advance(1)
        pull(g)
        rec = record(g, 2)
        self.assertEqual(rec["party"], "Player-1-00000001 HEALER ? 0")
        [ep] = episodes(rec)
        self.assertEqual((ep["member"], ep["id"], ep["how"]), (1, DRINK, "stopped"))
        self.assertAlmostEqual(ep["stop"] - ep["start"], 10, delta=0.1)

    def test_a_new_player_in_the_slot_is_not_the_old_members_drink(self):
        g = game()
        g.G.TestParty = True
        pull(g)
        g.advance(1)
        g.lua.execute("PartyAuras[1] = { name = 'Drink', spellId = 1135, duration = 30, applied = GetTime() }")
        g.fire("UNIT_AURA", "party1", {"isFullUpdate": True})
        g.advance(5)
        g.lua.execute("TestPartyGuid = 'Player-1-00000002'")
        g.lua.execute("PartyAuras[1] = { name = 'Drink', spellId = 1135, duration = 30, applied = GetTime() }")
        g.fire("UNIT_AURA", "party1", {"isFullUpdate": True})
        g.advance(10)
        pull(g)
        rec = record(g, 2)
        [ep] = episodes(rec)
        self.assertEqual((ep["member"], ep["how"]), (1, "left"))
        self.assertAlmostEqual(ep["stop"] - ep["start"], 5, delta=0.1)

    def test_party_auras_of_strangers_are_ignored(self):
        g = game()
        pull(g)
        g.fire("UNIT_AURA", "party2", {"isFullUpdate": True})
        g.advance(1)
        pull(g)
        self.assertEqual(record(g, 2)["party"], "")
        self.assertEqual(g.errors, [])


class Bounds(unittest.TestCase):
    def test_many_movement_changes_are_capped(self):
        g = game()
        pull(g)
        for i in range(200):
            g.G.TestMoving = i % 2 == 0
            g.fire("PLAYER_STARTED_MOVING" if i % 2 == 0 else "PLAYER_STOPPED_MOVING")
            g.advance(0.05)
        pull(g)
        rec = record(g, 2)
        self.assertEqual(len(rec["moves"].split(";")), 80)
        self.assertTrue(rec["reads"]["moves_capped"])

    def test_time_after_the_movement_cap_still_counts(self):
        g = game()
        pull(g)
        for i in range(81):
            g.G.TestMoving = i % 2 == 0
            g.fire("PLAYER_STARTED_MOVING" if i % 2 == 0 else "PLAYER_STOPPED_MOVING")
            g.advance(0.05)
        g.advance(60)            # the 81st change started moving
        pull(g)
        rec = record(g, 2)
        self.assertGreater(rec["moving_s"], 60)
        self.assertLess(rec["still_s"], 3)

    def test_a_closed_gap_is_not_kept_by_its_cap_timer(self):
        g = game()
        pull(g)
        g.lua.execute("RecWeak = setmetatable({}, { __mode = 'v' })")
        weak = g.lua.eval("RecWeak")
        weak[1] = g.ns.core.Recovery.gap
        g.advance(1)
        pull(g)
        g.advance(1)
        g.lua.execute("collectgarbage('collect'); collectgarbage('collect')")
        self.assertIsNone(weak[1])

    def test_no_recording_during_a_pull(self):
        g = game()
        g.enter_combat()
        drink(g)
        g.fire("PLAYER_STARTED_MOVING")
        g.advance(2)
        g.leave_combat()
        self.assertEqual(episodes(record(g)), [])
        self.assertEqual(g.errors, [])


if __name__ == "__main__":
    unittest.main()
