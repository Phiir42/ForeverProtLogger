"""The addon's saved data and its guards: a newer SavedVariables file, retries queued by combat,
cosmetic tooltip lines, the text archive, size caps, pull fields, buff descriptions and hidden values.

Run from the repository root:
    .venv\\Scripts\\python -m unittest discover -s tests -v
"""

import json
import os
from pathlib import Path
import re
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
if not os.path.exists(os.path.join(_HERE, "harness.py")):
    _HERE = os.path.join(os.getcwd(), "tests")

import checkout_paths  # noqa: F401
from harness import Game
from pipeline import history_files, history_readers, snapshot_archive

# FPL_ADDON_FILE=<path> runs these tests against another copy of the addon (one .lua file),
# for example the previous release, to check that a test catches what it was written for.
ADDON_FILE = os.environ.get("FPL_ADDON_FILE")


def game(**kw):
    if ADDON_FILE:
        kw.setdefault("addon_files", [ADDON_FILE])
    return Game(**kw)

SHIELD = 275051   # slot 17, Twilight Barrier (its tooltip has the transmog lines)
SWORD = 279886    # slot 16, Sacrificial Sword (its tooltip has "Equipment Sets:")


def snapshots(g):
    return g.db()["snapshots"]


def item_tooltip(snap, slot):
    for it in snap["equipped"]:
        if it.get("slot") == slot:
            return it.get("tooltip") or []
    return []


class NewerSavedVariables(unittest.TestCase):
    SV = ('ForeverProtLoggerDB = { ["schema_version"] = 9, ["future"] = { 1, 2 }, '
          '["settings"] = { ["autolog"] = false, ["keep_pulls"] = 50 } }\n')

    def test_file_is_left_exactly_as_it_was(self):
        g = game(sv_text=self.SV).login(advance=12)
        before = {"future": [1, 2], "schema_version": 9, "settings": {"keep_pulls": 50, "autolog": False}}
        self.assertEqual(g.db(), before)
        g.slash("/fpl snapshot force")
        g.enter_combat(); g.advance(2); g.leave_combat(); g.advance(3)
        self.assertEqual(g.db(), before, "the newer file must not change")
        reloaded = g.load_sv(g.save_sv())
        self.assertEqual(reloaded.db(), before)

    def test_session_still_records_and_says_it_is_not_saving(self):
        g = game(sv_text=self.SV).login(advance=12)
        self.assertEqual(g.chat, [], "the warning goes to the status display, not chat (Chris, 19 December 2026)")
        status = "\n".join(g.slash("/fpl"))
        self.assertIn("newer version (schema 9)", status)
        self.assertIn("not saving this session", status)
        self.assertTrue(g.G.FPLLauncher.warned, "the minimap icon turns red")
        self.assertNotIn("/reload or log out", status)
        # autolog off was copied from the file's settings
        g.setInstance({"name": "The Deadmines", "type": "party"})
        g.fire("ZONE_CHANGED_NEW_AREA")
        g.advance(3)
        self.assertFalse(any(c.get("nargs", 0) > 0 for c in g.logging_calls))
        self.assertEqual(g.errors, [])


class RetryQueuedByCombat(unittest.TestCase):
    def test_retry_in_combat_replaces_its_incomplete_snapshot(self):
        g = game()
        g.setUncached(SHIELD)
        g.login(advance=0)
        g.advance(8.5)                           # login snapshot at 8 s: shield info not cached yet
        snaps = snapshots(g)
        self.assertEqual(len(snaps), 1)
        self.assertFalse(snaps[0]["complete"])
        g.enter_combat()
        g.advance(4)                             # the 3 s retry falls in combat and is queued
        self.assertEqual(len(snapshots(g)), 1)
        g.leave_combat()
        g.advance(3)                             # runs 2 s after combat
        snaps = snapshots(g)
        self.assertEqual(len(snaps), 1, [s["reason"] for s in snaps])
        self.assertTrue(snaps[0]["complete"], snaps[0].get("missing"))
        self.assertEqual(snaps[0]["id"], 1)
        self.assertEqual(snaps[0]["reason"], "login+retry")
        self.assertFalse(any("in combat" in line for line in g.chat), "no 'in combat' line for a retry")
        self.assertEqual(g.errors, [])


class CosmeticTooltipLines(unittest.TestCase):
    def test_lines_are_marked(self):
        g = game().login(advance=12)
        s = snapshots(g)[-1]
        shield = {ln["l"]: ln for ln in item_tooltip(s, 17)}
        self.assertTrue(shield["Transmogrified to:"].get("v"))
        self.assertTrue(shield["Warrior's Shield"].get("v"))
        self.assertFalse(shield["21 Block"].get("v", False))
        sword = [ln for ln in item_tooltip(s, 16) if ln["l"].startswith("Equipment Sets:")]
        self.assertEqual(len(sword), 1)
        self.assertTrue(sword[0].get("v"))

    def test_transmog_and_enchant_time_left_do_not_change_the_hash(self):
        g = game().login(advance=12)
        g.setTransmog(17, "Knight's Shield")                      # another appearance
        out = "\n".join(g.slash("/fpl snapshot"))
        self.assertIn("no change", out)
        # A weapon oil is a real change (it is on the character)...
        g.setTempEnchant(16, "Brilliant Mana Oil", 29 * 60 + 30)
        out = "\n".join(g.slash("/fpl snapshot"))
        self.assertIn("saved", out)
        oil = [ln for ln in item_tooltip(snapshots(g)[-1], 16) if ln["l"] == "Brilliant Mana Oil"]
        self.assertEqual(len(oil), 1)
        self.assertRegex(oil[0].get("v_left") or "", r"^\(\d+ min\)$")
        # ...but its time running down is not.
        g.advance(120)
        out = "\n".join(g.slash("/fpl snapshot"))
        self.assertIn("no change", out)
        self.assertEqual(g.errors, [])


class TextArchive(unittest.TestCase):
    def test_archive_keeps_texts_after_slimming_and_caps_snapshots(self):
        g = game().login(advance=12)
        settings = g.db_lua().settings
        settings.keep_full_snapshots = 2
        settings.keep_snapshots = 3
        for _ in range(4):
            g.slash("/fpl snapshot force")
        db = g.db()
        snaps = db["snapshots"]
        self.assertEqual([s["id"] for s in snaps], [3, 4, 5])
        self.assertTrue(snaps[0].get("slim"))
        self.assertNotIn("spellbook", snaps[0])
        for it in snaps[0]["equipped"]:
            self.assertNotIn("tooltip", it)
            self.assertNotIn("link", it)
        self.assertTrue(all(n["rank"] > 0 for n in snaps[0]["talents"]["nodes"]))
        texts = db["texts"]
        shield = [e for k, e in texts["item"].items() if e["item_string"].startswith("item:%d:" % SHIELD)]
        self.assertEqual(len(shield), 1, "one entry per distinct text")
        self.assertEqual(shield[0]["first"], 1)
        self.assertEqual(shield[0]["last"], 5)
        self.assertNotIn("Warrior's Shield", [ln["l"] for ln in shield[0]["lines"]], "no v lines in the archive")
        hs = [e for e in texts["spell"].values() if e.get("name") == "Holy Shield"]
        self.assertTrue(hs and hs[0]["lines"], "Holy Shield tooltip archived")
        self.assertTrue(texts["talent"] and texts["aura"])

    def test_what_the_addon_writes_can_be_taken_back_from_a_kept_archive(self):
        """pipeline/history_recover.py takes only entries that history_readers.py accepts, whose shapes stand in Python."""
        g = game().login(advance=12)
        g.slash("/fpl snapshot force")
        with tempfile.TemporaryDirectory() as folder:
            save = Path(folder, "ForeverProtLogger.lua")
            save.write_text(g.save_sv(), encoding="utf-8")
            snapshot_archive.load(str(save))
            texts, snaps = (history_files.load(Path(folder, f"{name}-archive.json.xz"))["value"] for name in ("text", "snapshot"))
        self.assertEqual([len(snaps), *map(bool, texts.values())], [2, True, True, True, True])
        for kind, entries in texts.items():
            refused = [entry for key, entry in entries.items()
                       if not history_readers.usable("save-copy/text-archive.json.xz", "value", (kind, key), entry)]
            self.assertEqual(refused, [], kind)
        for snap in snaps:
            self.assertTrue(history_readers.usable("save-copy/snapshot-archive.json.xz", "value", (json.dumps(snap["id"]),), snap))

    def test_snapshots_newer_than_the_installed_scores_stay_whole(self):
        # Gear scores built from snapshot 2 mean the PC archived snapshots 1 and 2 whole: only those slim.
        g = game().login(advance=12)
        g.lua.execute('FPLGearScores = { character_guid = UnitGUID("player"), snapshot_id = 2 }')
        settings = g.db_lua().settings
        settings.keep_full_snapshots = 1
        for _ in range(4):
            g.slash("/fpl snapshot force")
        slim = {s["id"]: bool(s.get("slim")) for s in g.db()["snapshots"]}
        self.assertEqual(slim, {1: True, 2: True, 3: False, 4: False, 5: False})
        # Scores for another character say nothing about this one's archive.
        g.lua.execute('FPLGearScores.character_guid = "Player-0-0"')
        g.slash("/fpl snapshot force")
        self.assertEqual([s["id"] for s in g.db()["snapshots"] if not s.get("slim")], [6])
        self.assertEqual(g.errors, [])

    def test_texts_the_pc_has_archived_are_dropped(self):
        g = game().login(advance=12)
        g.slash("/fpl snapshot force")
        texts = lambda: sum(len(v) for v in g.db()["texts"].values())
        before = texts()
        self.assertGreater(before, 0)
        # Scores built from snapshot 2 by a refresh that archives texts: texts last seen in 1 or 2 go.
        g.lua.execute('FPLGearScores = { character_guid = UnitGUID("player"), snapshot_id = 2 }')
        g.slash("/fpl snapshot force")
        self.assertEqual(texts(), before, "kept until the scores say the PC archives texts")
        g.lua.execute('FPLGearScores.texts_archived = true')
        g.slash("/fpl snapshot force")
        lasts = [e["last"] for v in g.db()["texts"].values() for e in v.values()]
        self.assertTrue(lasts)
        self.assertTrue(all(last > 2 for last in lasts))
        self.assertEqual(g.errors, [])

    def test_the_old_default_of_twenty_whole_snapshots_becomes_three(self):
        g = game(sv_text='ForeverProtLoggerDB = { settings = { keep_full_snapshots = 20 } }').login(advance=12)
        self.assertEqual(g.db()["settings"]["keep_full_snapshots"], 3)

    def test_reset_snapshots_clears_the_archive(self):
        g = game().login(advance=12)
        g.slash("/fpl reset snapshots")
        g.accept_popup()
        db = g.db()
        self.assertFalse(db["snapshots"])
        self.assertEqual(sum(len(v) for v in db["texts"].values()), 0)
        self.assertEqual(db["next_id"]["snapshot"], 2, "IDs keep counting")


class PullFields(unittest.TestCase):
    def test_creature_type_is_optional_and_bound_to_each_target_guid(self):
        g = game().login(advance=12)
        g.lua.execute("""
            ForeverProtLoggerDB.settings.threat = false
            TestKind = "Undead"
            UnitCreatureType = function(unit)
                if unit == "target" then return TestKind end
            end
        """)
        a, b, c = [f"Creature-0-1-0-1-201-{i}" for i in (1, 2, 3)]
        g.setTarget(dict(guid=a))
        g.enter_combat()
        g.G.TestKind = "Demon"
        g.setTarget(dict(guid=b))
        g.setTarget(dict(guid="Player-1-123"))
        g.lua.execute('TestKind = Mock.secret("string", "kind")')
        g.setTarget(dict(guid=c))
        g.G.TestKind = "Beast"
        g.setTarget(dict(guid=a))
        g.G.TestKind = "Undead"
        g.setTarget(dict(guid=a))
        g.advance(4)
        g.leave_combat()
        self.assertEqual(g.db()["pulls"][-1]["creature_types"], {a: False, b: "Demon"})
        self.assertEqual(g.errors, [])

    def test_creature_type_is_bounded_and_hidden_guids_do_not_join_by_name(self):
        g = game().login(advance=12)
        g.lua.execute('UnitCreatureType = function() return "Beast" end')
        g.enter_combat()
        g.setTarget(dict(guid="Player-1-123"))
        g.lua.execute("""
            local original = UnitGUID
            UnitGUID = function(unit)
                if unit == "target" then return Mock.secret("string", "guid") end
                return original(unit)
            end
            Mock.setTarget({})
            UnitGUID = original
        """)
        for i in range(41):
            g.setTarget(dict(guid=f"Creature-0-1-0-1-1234-{i}"))
        g.advance(4)
        g.leave_combat()
        p = g.db()["pulls"][-1]
        self.assertTrue(p["creature_types_capped"])
        self.assertEqual(len(p["creature_types"]), 40)
        self.assertIn("Creature-0-1-0-1-1234-39", p["creature_types"])
        self.assertEqual(g.errors, [])

    def test_pull_has_buff_sources_clock_error_and_buff_info(self):
        g = game().login(advance=12)
        g.addAura({"spellId": 25780, "name": "Righteous Fury"})         # cast by the player
        g.addAura({"spellId": 99001, "name": "Campfire Warmth", "src": False, "desc": "Warm."})
        g.advance(1)                                                    # buff cache, 0.5 s debounce
        g.enter_combat(); g.advance(3); g.leave_combat(); g.advance(1)
        db = g.db()
        p = db["pulls"][-1]
        self.assertIn(99001, p["buffs"])
        self.assertNotIn(99001, p["buffs_mine"])
        self.assertTrue(set(p["buffs_mine"]) <= set(p["buffs"]))
        self.assertEqual(p["clock"], "anchored")
        self.assertIsInstance(p["clock_err"], float)
        self.assertLessEqual(p["clock_err"], 0.125)
        info = db["buff_info"]
        self.assertIn(99001, info)
        self.assertEqual(info[99001]["name"], "Campfire Warmth")
        self.assertIn("first", info[99001])
        self.assertIsNone(g.secret_path())
        self.assertEqual(g.errors, [])

    def test_advanced_cvar_recorded_while_logging(self):
        g = game().login(advance=12)
        g.setLogging(True)
        g.enter_combat(); g.advance(1); g.leave_combat(); g.advance(1)
        p = g.db()["pulls"][-1]
        self.assertTrue(p["logging"])
        self.assertEqual(p["advanced"], "1")


# Hidden ("secret") values. The mock's secrets raise on arithmetic, concatenation, #,
# indexing and string.format, but Lua 5.1 cannot make `secret == "player"` raise, so the
# comparison guards are reviewed, not tested; these cover what the mock can show.
SECRET_AURA_IN_COMBAT = """
local real = C_UnitAuras.GetAuraDataByIndex
C_UnitAuras.GetAuraDataByIndex = function(unit, i, filter)
  if Mock.combat then return Mock.secret("table", "aura record") end
  return real(unit, i, filter)
end
"""

UNREADABLE_SPELLBOOK_SLOT = """
local real = C_SpellBook.GetSpellBookItemName
C_SpellBook.GetSpellBookItemName = function(slot, bank)
  if slot == 50 then error("slot 50 is unreadable") end
  return real(slot, bank)
end
"""

COMBAT_STATE_UNREADABLE = """
InCombatLockdown = function() return false end
UnitAffectingCombat = function() return false end
"""


class HiddenValueGuards(unittest.TestCase):
    def assertNoErrors(self, g):
        self.assertEqual(g.errors, [])
        self.assertFalse(g.db().get("errors"), g.db().get("errors"))
        self.assertIsNone(g.secret_path())

    def test_a_secret_aura_record_in_combat_uses_the_cached_buffs(self):
        g = game(prelude=SECRET_AURA_IN_COMBAT).login(advance=12)
        helpful = sorted(a["spell_id"] for a in snapshots(g)[-1]["auras"] if a["filter"] == "HELPFUL")
        self.assertTrue(helpful)
        g.enter_combat(); g.advance(3); g.leave_combat(); g.advance(1)
        p = g.db()["pulls"][-1]
        self.assertEqual(p["buffs_source"], "cache")
        self.assertEqual(p["buffs"], helpful)
        self.assertNoErrors(g)

    def test_an_unreadable_spellbook_slot_marks_the_snapshot_incomplete(self):
        g = game(prelude=UNREADABLE_SPELLBOOK_SLOT).login(advance=20)
        snaps = snapshots(g)
        self.assertEqual(len(snaps), 1, [x["reason"] for x in snaps])
        s = snaps[0]
        self.assertFalse(s["complete"])
        self.assertTrue(any(re.match(r"^spellbook line \d+: 1 slot\(s\) unreadable$", m) for m in s["missing"]),
                        s["missing"])
        self.assertNoErrors(g)

    def test_event_arguments_that_are_secret_raise_nothing(self):
        g = game().login(advance=12)
        g.slash("/fpl debug on")
        unit = g.mock.secret("string", "unit token")
        for event in ("UNIT_AURA", "UNIT_POWER_UPDATE", "UNIT_POWER_FREQUENT", "UNIT_SPELLCAST_SUCCEEDED",
                      "NAME_PLATE_UNIT_ADDED"):
            g.fire(event, unit)
        g.fire("ADDON_ACTION_FORBIDDEN", unit, "Something()")
        g.fire("ADDON_ACTION_FORBIDDEN", "ForeverProtLogger", g.mock.secret("string", "function name"))
        g.advance(1)
        self.assertNoErrors(g)
        out = "\n".join(g.slash("/fpl probe"))
        self.assertNotIn("CRASHED", out)
        self.assertNoErrors(g)

    def test_no_snapshot_during_a_pull_even_if_the_game_says_not_in_combat(self):
        g = game(prelude=COMBAT_STATE_UNREADABLE).login(advance=12)
        n = len(snapshots(g))
        g.enter_combat(); g.advance(1)
        out = "\n".join(g.slash("/fpl snapshot force"))
        self.assertIn("in combat", out)
        self.assertEqual(len(snapshots(g)), n, "nothing stored during the pull")
        g.leave_combat(); g.advance(3)
        self.assertEqual(len(snapshots(g)), n + 1, "taken when the pull ended")
        self.assertNoErrors(g)


class TalentDiagnostics(unittest.TestCase):
    def test_staged_changes_are_noted(self):
        g = game().login(advance=12)
        g.lua.execute("C_Traits.ConfigHasStagedChanges = function() return true end")
        g.slash("/fpl snapshot force")
        s = snapshots(g)[-1]
        self.assertTrue(s["talents"]["staged"])
        self.assertFalse(s["complete"])
        self.assertTrue(any("pending" in m for m in s["missing"]))
        self.assertEqual(s["talents"]["unnamed"], 0)


class Commands(unittest.TestCase):
    def test_force_reason_and_fractional_pull_count(self):
        g = game().login(advance=12)
        g.slash("/fpl snapshot force")
        self.assertEqual(snapshots(g)[-1]["reason"], "force")
        g.enter_combat(); g.advance(1); g.leave_combat(); g.advance(1)
        g.enter_combat(); g.advance(1); g.leave_combat(); g.advance(1)
        g.enter_combat(); g.advance(1); g.leave_combat(); g.advance(1)
        out = g.slash("/fpl pulls 2.7")                 # 2.7 counts as 2: one line per pull
        self.assertEqual(len(out), 2, out)
        self.assertIn("#2 ", out[0])
        self.assertIn("#3 ", out[1])
        self.assertEqual(g.errors, [])


if __name__ == "__main__":
    unittest.main()
