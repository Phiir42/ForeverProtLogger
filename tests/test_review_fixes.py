"""Tests for the 0.2.0 review fixes: newer SavedVariables, retries queued by combat,
cosmetic tooltip lines, the text archive, size caps, pull fields and buff descriptions.

Run from the repository root:
    .venv\\Scripts\\python -m unittest discover -s tests -v
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
if not os.path.exists(os.path.join(_HERE, "harness.py")):
    _HERE = os.path.join(os.getcwd(), "tests")
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from harness import Game  # noqa: E402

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
        g = Game(sv_text=self.SV).login(advance=12)
        before = {"future": [1, 2], "schema_version": 9, "settings": {"keep_pulls": 50, "autolog": False}}
        self.assertEqual(g.db(), before)
        g.slash("/fpl snapshot force")
        g.enter_combat(); g.advance(2); g.leave_combat(); g.advance(3)
        self.assertEqual(g.db(), before, "the newer file must not change")
        reloaded = g.load_sv(g.save_sv())
        self.assertEqual(reloaded.db(), before)

    def test_session_still_records_and_says_it_is_not_saving(self):
        g = Game(sv_text=self.SV).login(advance=12)
        chat = "\n".join(g.chat)
        self.assertIn("newer version (schema 9)", chat)
        self.assertIn("Not saved", chat)
        status = "\n".join(g.slash("/fpl"))
        self.assertIn("not saving this session", status)
        self.assertNotIn("/reload or log out", status)
        # autolog off was copied from the file's settings
        g.setInstance({"name": "The Deadmines", "type": "party"})
        g.fire("ZONE_CHANGED_NEW_AREA")
        g.advance(3)
        self.assertFalse(any(c.get("nargs", 0) > 0 for c in g.logging_calls))
        self.assertEqual(g.errors, [])


class RetryQueuedByCombat(unittest.TestCase):
    def test_retry_in_combat_replaces_its_incomplete_snapshot(self):
        g = Game()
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
        g = Game().login(advance=12)
        s = snapshots(g)[-1]
        shield = {ln["l"]: ln for ln in item_tooltip(s, 17)}
        self.assertTrue(shield["Transmogrified to:"].get("v"))
        self.assertTrue(shield["Warrior's Shield"].get("v"))
        self.assertFalse(shield["21 Block"].get("v", False))
        sword = [ln for ln in item_tooltip(s, 16) if ln["l"].startswith("Equipment Sets:")]
        self.assertEqual(len(sword), 1)
        self.assertTrue(sword[0].get("v"))

    def test_transmog_and_enchant_time_left_do_not_change_the_hash(self):
        g = Game().login(advance=12)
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
        g = Game().login(advance=12)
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

    def test_reset_snapshots_clears_the_archive(self):
        g = Game().login(advance=12)
        g.slash("/fpl reset snapshots")
        g.accept_popup()
        db = g.db()
        self.assertFalse(db["snapshots"])
        self.assertEqual(sum(len(v) for v in db["texts"].values()), 0)
        self.assertEqual(db["next_id"]["snapshot"], 2, "IDs keep counting")


class PullFields(unittest.TestCase):
    def test_pull_has_buff_sources_clock_error_and_buff_info(self):
        g = Game().login(advance=12)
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
        g = Game().login(advance=12)
        g.setLogging(True)
        g.enter_combat(); g.advance(1); g.leave_combat(); g.advance(1)
        p = g.db()["pulls"][-1]
        self.assertTrue(p["logging"])
        self.assertEqual(p["advanced"], "1")


class TalentDiagnostics(unittest.TestCase):
    def test_staged_changes_are_noted(self):
        g = Game().login(advance=12)
        g.lua.execute("C_Traits.ConfigHasStagedChanges = function() return true end")
        g.slash("/fpl snapshot force")
        s = snapshots(g)[-1]
        self.assertTrue(s["talents"]["staged"])
        self.assertFalse(s["complete"])
        self.assertTrue(any("pending" in m for m in s["missing"]))
        self.assertEqual(s["talents"]["unnamed"], 0)


class Commands(unittest.TestCase):
    def test_force_reason_and_fractional_pull_count(self):
        g = Game().login(advance=12)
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
