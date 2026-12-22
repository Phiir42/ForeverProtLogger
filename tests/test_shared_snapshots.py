"""Shared snapshot sections: a large section equal to the next snapshot's is stored once (Snap.SHARED).

The older snapshot holds {same_as = <newer id>}; the addon reads it back with Snap.section, and the exporter's
load_sv returns whole snapshots. Requested by Chris on 2026-12-10 to make the saved file smaller.
"""
import os
import tempfile
import unittest


from harness import Game
import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import fpl_sv
SHARED = ("spellbook", "talents", "equipped", "bags")
NO_LOG = 'ForeverProtLoggerDB = { settings = { autolog = false } }'


def snaps(g):
    s = g.db().get("snapshots") or []
    return list(s.values()) if isinstance(s, dict) else list(s)


def reloaded(g):
    """The exporter's view of the saved file."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "ForeverProtLogger.lua")
        g.save_sv(path)
        return fpl_sv.snapshots(fpl_sv.load_sv(path))


class SharedSections(unittest.TestCase):
    def start(self, sv=NO_LOG):
        g = Game(sv_text=sv)
        g.login(advance=12.0)
        return g

    def test_an_unchanged_section_is_stored_once_in_the_newer_snapshot(self):
        g = self.start()
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        first, second = snaps(g)[-2:]
        for name in SHARED:
            self.assertEqual(first[name], {"same_as": second["id"]}, name)
            self.assertNotIn("same_as", second[name])
        whole = reloaded(g)
        for name in SHARED:
            self.assertEqual(whole[-2][name], whole[-1][name], name)
            self.assertEqual(whole[-1][name], second[name])

    def test_a_changed_section_keeps_its_own_copy(self):
        g = self.start()
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        g.lua.execute('ForeverProtLoggerDB.snapshots[#ForeverProtLoggerDB.snapshots].bags.gear = {}')
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        a, b, c = snaps(g)[-3:]
        self.assertEqual(a["spellbook"], {"same_as": b["id"]})
        self.assertEqual(b["spellbook"], {"same_as": c["id"]})
        self.assertNotIn("same_as", b["bags"])                        # b's bags differ from c's
        whole = reloaded(g)
        self.assertEqual(whole[-3]["spellbook"], whole[-1]["spellbook"])   # a chain of two
        self.assertEqual(whole[-2]["bags"]["gear"], [] if isinstance(whole[-2]["bags"]["gear"], list) else {})

    def test_older_files_are_shared_once_at_login(self):
        g = self.start()
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        # Undo the sharing, as in a file written before this format.
        g.lua.execute("""
            local list = ForeverProtLoggerDB.snapshots
            for i = #list - 1, 1, -1 do
                for _, n in ipairs({ "spellbook", "talents", "equipped", "bags" }) do
                    if type(list[i][n]) == "table" and list[i][n].same_as then list[i][n] = list[i + 1][n] end
                end
            end
            ForeverProtLoggerDB.shared_sections = nil""")
        text = g.save_sv()
        self.assertNotIn("same_as", text)
        g2 = g.load_sv(text)
        g2.login(advance=12.0)
        self.assertEqual(g2.db().get("shared_sections"), 2)
        self.assertIn("same_as", g2.save_sv())
        self.assertLess(len(g2.save_sv()), len(text))

    def test_volatile_parts_do_not_keep_a_copy(self):
        # Durability, a spell's cooldown state and a volatile tooltip line differ; the sections are still shared.
        g = self.start()
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        g.lua.execute("""
            local s = ForeverProtLoggerDB.snapshots[#ForeverProtLoggerDB.snapshots]
            s.equipped[1].v_durability = { cur = 1, max = 99 }
            local spell = s.spellbook.spells[1]
            spell.v_cooldown = { start = 5, duration = 99 }
            table.insert(spell.tooltip, 2, { l = "Cooldown remaining: 9 sec", v = true })""")
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        a, b = snaps(g)[-2:]
        self.assertEqual(a["equipped"], {"same_as": b["id"]})
        self.assertEqual(a["spellbook"], {"same_as": b["id"]})

    def test_a_weapon_oil_time_left_keeps_its_copy(self):
        # v_left is what the exporter reads to tell whether an oil was on; it is compared exactly.
        g = self.start()
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        g.lua.execute("""
            local s = ForeverProtLoggerDB.snapshots[#ForeverProtLoggerDB.snapshots]
            table.insert(s.equipped[1].tooltip, { l = "Brilliant Mana Oil", v_left = "(29 min)" })""")
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        a, b = snaps(g)[-2:]
        self.assertNotIn("same_as", a["equipped"])
        self.assertEqual(a["equipped"][0]["tooltip"][-1]["v_left"], "(29 min)")

    def test_a_file_shared_with_the_exact_rule_is_shared_again(self):
        g = self.start()
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        g.lua.execute("""
            local list = ForeverProtLoggerDB.snapshots
            local older = list[#list - 1]
            older.equipped = ForeverProtLoggerDB.snapshots[#list].equipped
            local copy = {}
            for i, it in ipairs(older.equipped) do
                copy[i] = {}
                for k, v in pairs(it) do copy[i][k] = v end
            end
            copy[1].v_durability = { cur = 2, max = 99 }
            older.equipped = copy
            ForeverProtLoggerDB.shared_sections = 1""")
        older_id = snaps(g)[-2]["id"]
        self.assertNotIn("same_as", snaps(g)[-2]["equipped"])
        text = g.save_sv()
        g2 = g.load_sv(text)
        g2.login(advance=12.0)
        self.assertEqual(g2.db().get("shared_sections"), 2)
        older = next(x for x in snaps(g2) if x["id"] == older_id)
        self.assertIn("same_as", older["equipped"])

    def unshared_file(self):
        g = self.start()
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        g.lua.execute("""
            local list = ForeverProtLoggerDB.snapshots
            for i = #list - 1, 1, -1 do
                for _, n in ipairs({ "spellbook", "talents", "equipped", "bags" }) do
                    if type(list[i][n]) == "table" and list[i][n].same_as then list[i][n] = list[i + 1][n] end
                end
            end
            ForeverProtLoggerDB.shared_sections = nil""")
        return g, g.save_sv()

    def test_a_conversion_put_off_by_combat_runs_after_it(self):
        g, text = self.unshared_file()
        g2 = g.load_sv(text)
        g2.login(advance=0.0)
        g2.enter_combat()
        g2.advance(20.0)
        self.assertIsNone(g2.db().get("shared_sections"))
        g2.leave_combat()
        g2.advance(30.0)
        self.assertEqual(g2.db().get("shared_sections"), 2)
        self.assertIn("same_as", g2.save_sv())

    def test_a_retry_that_removes_the_newest_snapshot_gives_the_older_one_its_data_back(self):
        # As test_addon 06c: an incomplete capture shares sections with the snapshot before it, then its retry
        # equals that snapshot and the incomplete one is removed.
        g = Game(sv_text=NO_LOG)
        g.login(advance=12.0)
        before = reloaded(g)[-1]
        g.setUncached(275051)                                       # Twilight Barrier, slot 17
        g.fire("TRAIT_CONFIG_UPDATED", g.lua.eval("C_ClassTalents.GetActiveConfigID()"))
        g.advance(12.0)
        after = snaps(g)
        self.assertEqual(len(after), 1)
        whole = reloaded(g)
        for name in SHARED:
            self.assertNotIn("same_as", after[-1][name], name)
            self.assertEqual(whole[-1][name], before[name], name)

    def test_slimming_a_snapshot_with_references_keeps_what_slim_keeps(self):
        g = self.start('ForeverProtLoggerDB = { settings = { autolog = false, keep_full_snapshots = 1 } }')
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        whole = reloaded(g)
        old = whole[-2]
        self.assertTrue(old.get("slim"))
        self.assertIsNone(old.get("spellbook"))
        self.assertTrue(old["equipped"])                                  # gear history stays
        self.assertTrue(old["talents"])

    def test_the_last_complete_snapshot_outlives_incomplete_ones(self):
        """The PC reads the newest complete snapshot, so slimming and the cap leave it whole until a newer one is."""
        for full, cap in ((1, 30), (3, 30), (2, 4), (1, 1)):
            with self.subTest(keep_full_snapshots=full, keep_snapshots=cap):
                g = self.start("ForeverProtLoggerDB = { settings = { autolog = false, keep_full_snapshots = %d,"
                               " keep_snapshots = %d } }" % (full, cap))
                first = reloaded(g)[-1]
                self.assertTrue(first["complete"])
                g.lua.execute("""
                    TestHidden = nil
                    local real = GetInventoryItemLink
                    GetInventoryItemLink = function(unit, slot)
                        if slot == TestHidden then return Mock.secret("string") end
                        return real(unit, slot)
                    end""")
                for slot in (6, 7, 8, 9, 10, 6, 7):
                    g.lua.execute(f"TestHidden = {slot}")
                    g.slash("/fpl snapshot force")
                    g.advance(12.0)                                       # every retry
                    stored = reloaded(g)
                    self.assertFalse(stored[-1]["complete"])
                    # whole, and unchanged by the incomplete snapshots stored, slimmed and dropped after it
                    self.assertEqual(fpl_sv.pick_snapshot(stored), first)
                    self.assertLessEqual(len(stored), max(full, cap) + 1)
                g.lua.execute("TestHidden = nil")
                g.slash("/fpl snapshot force")
                g.advance(12.0)
                stored = reloaded(g)
                self.assertGreater(fpl_sv.pick_snapshot(stored)["id"], first["id"])
                self.assertLessEqual(len(stored), max(full, cap))
                old = [s for s in stored if s["id"] == first["id"]]
                self.assertTrue(all(s.get("slim") for s in old))          # an ordinary old snapshot again


if __name__ == "__main__":
    unittest.main()
