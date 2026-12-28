"""Run the score generator and load its Lua output via the installed addon's TOC."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import local_data

from harness import ADDON_DIR, Game
from private_home import addon_checkout
from test_item_scores import PRELUDE
from test_model_modes import inputs_file
from test_parse_combatlog import ME, MINI_LOG

ROOT = Path(ADDON_DIR).parents[1]
import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import generated
from pipeline import fpl_common
from pipeline import fpl_items
from pipeline import fpl_logs
from pipeline import fpl_sv

CONSTS = fpl_common.load_constants()
# Runs a script with another character: the arguments are the checkout, the GUID, the script and its own arguments.
AS_CHARACTER = """
import runpy, sys
_, root, guid, *sys.argv = sys.argv
sys.path[:0] = [root, root + "/pipeline"]
from pipeline import game_paths
settings = game_paths.configured
game_paths.configured = lambda local=None: dict(settings(local), character={"guid": guid})
runpy.run_path(sys.argv[0], run_name="__main__")
"""


LIVE_CHARACTER = """
UnitGUID = function(unit) if unit == "player" then return scoreFixture.guid end end
UnitLevel = function(unit) if unit == "player" then return scoreFixture.level end end
GetInventoryItemLink = function(_, slot) return scoreFixture.links[slot] end
-- The icon is there exactly when the fixture wears an item, as on the character pane.
local slotTip = C_TooltipInfo.GetInventoryItem
C_TooltipInfo.GetInventoryItem = function(unit, slot) return scoreFixture.links[slot] and slotTip(unit, slot) or nil end
GetInventoryItemTexture = function(_, slot) return scoreFixture.links[slot] and 136516 or nil end
GetInventoryItemID = function(_, slot)
    local link = scoreFixture.links[slot]
    return link and tonumber(link:match("item:(%d+)"))
end
C_ClassTalents.GetActiveConfigID = function() return scoreFixture.config end
C_Traits.GetConfigInfo = function() return {treeIDs={1}} end
C_Traits.GetTreeNodes = function() return scoreFixture.ids end
C_Traits.GetNodeInfo = function(_, id) return scoreFixture.nodes[id] end
C_Traits.ConfigHasStagedChanges = function() return false end
function scoreFixtureHover(link, id)
    GameTooltip:SetText("Native item")
    FPLTestItemPostCall(GameTooltip, { id=id, hyperlink=link, lines={{leftText="Binds when picked up"}} })
    local out = {}
    for i = 2, GameTooltip:NumLines() do
        local left = _G["GameTooltipTextLeft" .. i]:GetText()
        local right = _G["GameTooltipTextRight" .. i]:GetText()
        out[#out + 1] = right and (left .. "  " .. right) or left
    end
    return table.concat(out, "\\n")
end
"""


def synthetic_item(id_, name, location, stamina, *, slot=None, set_id=None, enchant=0):
    link = f"|Hitem:{id_}:{enchant}:::::::48:1486::11:0|h[{name}]|h"
    item = dict(item_id=id_, enchant_id=enchant, name=name, link=link, equip_loc=location,
                stats={"ITEM_MOD_STAMINA_SHORT": stamina}, req_level=40,
                tooltip=[dict(l=name), dict(l="Binds when picked up")],
                **{"class": "Armor", "subclass": "Plate" if set_id else "Cloth"})
    if slot:
        item["slot"] = slot
    if set_id:
        item["set_id"] = set_id
        item["tooltip"].append(dict(l="(2) Set: Chance to restore health.", c="00ff00"))
    return item


class ScorePipeline(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = root / "inputs.json"
        self.addon = root / "ForeverProtLogger"
        shutil.copytree(ADDON_DIR, self.addon)
        self.score_file = root / "ItemScoreData.lua"

    def install(self):
        shell = shutil.which("pwsh") or shutil.which("powershell")
        if shell:
            # Stand-in rotation and advice tables, so the local ones in inputs\ don't enter the test.
            rotation = self.score_file.with_name("RotationData.lua")
            rotation.write_text("FPLRotationInstalled = true\n", encoding="utf-8")
            advice = self.score_file.with_name("AdviceData.lua")
            advice.write_text("FPLAdviceInstalled = true\n", encoding="utf-8")
            repo = addon_checkout(self.score_file.parent)
            subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(repo / "tools" / "deploy.ps1"),
                            "-Destination", str(self.addon), "-ScoreData", str(self.score_file),
                            "-RotationData", str(rotation), "-AdviceData", str(advice)],
                           capture_output=True, check=True)
            manifest = (self.addon / "ForeverProtLogger.toc").read_text(encoding="utf-8").split()
            self.assertEqual(manifest[-6:], ["Launcher.lua", "ItemScoreData.lua", "RotationData.lua", "AdviceData.lua",
                                             "RunReviewData.lua", "ServiceHealthData.lua"])
        else:
            # Exercise the same module load order on systems without Windows deployment tools.
            shutil.copyfile(self.score_file, self.addon / "ItemScoreData.lua")
            with (self.addon / "ForeverProtLogger.toc").open("a", encoding="utf-8") as manifest:
                manifest.write("\nItemScoreData.lua\n")

    def python(self, script, *args, guid=None):
        """Run a script. guid names the character of a made-up log in place of the one in config/local.yaml."""
        if script == "build_item_scores.py":
            # The PC service has live dungeon history. Synthetic gear must only use this test's files.
            self.assertIn("--history", args)
            self.assertEqual(Path(args[args.index("--history") + 1]).parent, self.out.parent)
        start = [] if guid is None else ["-c", AS_CHARACTER, str(ROOT), guid]
        result = subprocess.run([sys.executable, *start, str(ROOT / "pipeline" / script), *map(str, args)],
                                capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def game(self, snap):
        game = Game(toc=str(self.addon / "ForeverProtLogger.toc"), prelude=PRELUDE).login(advance=0)
        talents = snap["talents"]
        stats = {}
        for node in talents["nodes"]:
            if node.get("entry_id") is not None:
                stats[node["node_id"]] = dict(currentRank=node["rank"], activeEntry={"entryID": node["entry_id"]})
        game.G.scoreFixture = game.to_lua(dict(
            links={i["slot"]: i["link"] for i in snap["equipped"]},
            guid=snap["header"]["guid"], level=fpl_sv.level_of(snap), config=talents["config_id"],
            nodes=stats, ids=list(stats),
        ))
        game.lua.execute(LIVE_CHARACTER)
        return game

    def test_synthetic_native_log_through_generator_and_normal_toc(self):
        root = self.addon.parent
        log = root / "WoWCombatLog-120626_202402.txt"
        log.write_text("\n".join(MINI_LOG) + "\n", encoding="utf-8")
        pulls, _ = fpl_logs.parse_logs([str(log)], dict(CONSTS, character={"guid": ME}))
        old = synthetic_item(300001, "Old Drape", "INVTYPE_CLOAK", 12, slot=15, enchant=247)
        new = synthetic_item(300002, "New Drape", "INVTYPE_CLOAK", 25)
        chest = synthetic_item(300003, "Worn Chest", "INVTYPE_CHEST", 15, slot=5, set_id=777777)
        boots = synthetic_item(300004, "Worn Boots", "INVTYPE_FEET", 15, slot=8, set_id=777777)
        snap = dict(id=1, date="2026-12-07 00:30:00", complete=True, hash="fixture",
                    header=dict(level=48, guid=ME), stats={"marker": 1},
                    talents=dict(config_id=12, nodes=[dict(node_id=10, entry_id=20, rank=1)]),
                    equipped=[chest, boots, old], bags=dict(gear=[new]))
        sv = root / "SavedVariables.lua"
        db = dict(snapshots=[snap])
        sv.write_text("ForeverProtLoggerDB = " + generated.lua(db), encoding="utf-8")
        items = fpl_items.items_section(db, snap, CONSTS, {})
        export = inputs_file(
            snapshot=dict(id=snap["id"], date=snap["date"], hash=snap["hash"], level=48),
            items=items, selection=dict(pull_levels=[47]),
            per_pull=[dict(log=log.name, zone=p["zone"], start=p["start"], index=p["index"],
                           length=p["duration_s"], n_attackers=p["n_attackers"], start_mana=0.4) for p in pulls],
        )
        self.out.write_text(json.dumps(export), encoding="utf-8")
        listed = root / "candidates.yaml"
        listed.write_text("items:\n  - {name: Listed Drape, id: 300006, "
                          "equip_loc: INVTYPE_CLOAK, stats: {Stamina: 20}}\n",
                          encoding="utf-8")
        self.python("build_item_scores.py", "--inputs", self.out, "--sv", sv, "--logs", log,
                    "--out", self.score_file, "--candidates", listed, "--history", root / "absent-history.json", guid=ME)
        self.install()
        game = self.game(snap)
        self.assertEqual(game.lua.eval("FPLGearScores.catalog[300006].name"), "Listed Drape")
        self.assertEqual(game.lua.eval("FPLGearScores.items['item:990001:0:0:0:0:0:0']"), None)
        text = game.G.scoreFixtureHover("|Hitem:300006|h[Listed Drape]|h", 300006)
        self.assertIn("Compared with Old Drape", text)
        self.assertNotIn("Estimate", text)
        listed = "\n".join(game.slash("/fpl gear list"))
        self.assertRegex(listed, r"(Wear|Keep|Sell): New Drape")
        gear = "\n".join(game.slash("/fpl gear balanced"))
        self.assertIn("Overseer Mugg (other pulls) (1 pull)", gear)
        self.assertIn("Old Drape -> New Drape (bags)", gear)
        self.assertIn("time to death", gear)
        self.assertIn("loadouts scored: 1", gear)
        survival = " ".join(game.slash("/fpl gear survival overseer mugg"))
        self.assertIn("Overseer Mugg", survival)
        self.assertNotIn("Twilight Commander", survival)
        self.assertIn("Old Drape -> New Drape", survival)
        self.assertIn("No recorded encounter", " ".join(game.slash("/fpl gear damage missing")))
        self.assertIn("survival and threat", " ".join(game.slash("/fpl gear mana")))
        game.lua.execute("""
            local cache = FPLGearScores
            cache.extra_sets = {{label="2-4 attackers", samples=2, gear={tested=3, exact=false,
                objectives={damage={lines={"Damage +2%"}}}}}}
        """)
        limited = " ".join(game.slash("/fpl gear damage 2-4"))
        self.assertIn("limited search", limited)
        self.assertIn("Damage +2%", limited)
        self.assertIn("no survival score", " ".join(game.slash("/fpl gear survival 2-4")))
        game.lua.execute("ForeverProtLoggerDB.bank = {time = 9999999999}")
        self.assertIn("Newer records", " ".join(game.slash("/fpl gear balanced")))
        hover = game.G.scoreFixtureHover
        text = hover(new["link"], new["item_id"])
        self.assertIn("Compared with Old Drape", text)
        self.assertIn("Hold Shift for details", text)
        game.lua.execute("IsShiftKeyDown = function() return true end")   # the details
        text = hover(new["link"], new["item_id"])
        self.assertIn("Krol'dok Stronghold, level 47 combat", text)
        self.assertRegex(text, r"Overseer Mugg \(other pulls\) \(1 pull\)  \+\d")
        self.assertRegex(text, r"Twilight Commander Zarmok \(other pulls\) \(1 pull\)  \+\d")

        game.lua.execute("""
            C_Item.GetItemInfo = function(link)
                return "Chest drop", link, 3, 48, 40, "Armor", "Plate", 1, "INVTYPE_CHEST"
            end
            C_Item.GetItemStats = function() return {ITEM_MOD_STAMINA_SHORT=30} end
        """)
        text = hover("|Hitem:300005|h[Chest drop]|h", 300005)
        self.assertIn("Estimate from stats only", text)
        self.assertIn("Compared with Worn Chest", text)
        self.assertIn("Lost set effect outside score", text)

        game.lua.execute("""
            C_Item.GetItemInfo = function(link)
                return "Cursed Murloc Eye", link, 3, 29, 24, "Armor", "Miscellaneous", 1, "INVTYPE_TRINKET"
            end
            C_Item.GetItemStats = function() return {} end
            local tip = GameTooltip
            tip:SetText("Cursed Murloc Eye")
            FPLTestItemPostCall(tip, {id=273840, hyperlink="|Hitem:273840|h[Cursed Murloc Eye]|h",
                lines={{leftText="Equip: Spells and attacks deal 2 Shadow damage. " ..
                    "Deals 4 times as much damage to Murlocs."}}})
            previewLines = {}
            for i=1,tip:NumLines() do previewLines[i] = _G["GameTooltipTextLeft"..i]:GetText() or "" end
        """)
        self.assertIn("Modeled effect estimate", list(game.G.previewLines.values()))
        self.assertNotIn("273840", gear)

        game.G.scoreFixture.links[15] = None
        game.fire("PLAYER_EQUIPMENT_CHANGED", 15, True)
        self.assertIn("Scored before you changed your back item.", " ".join(game.slash("/fpl gear balanced")))
        text = hover(new["link"], new["item_id"])
        self.assertIn("Scored before you changed your back item.", text)

    def test_local_zulfarrak_projection_if_recordings_are_available(self):
        sv = Path(local_data.saved_variables(CONSTS))
        if not sv.is_file():
            self.skipTest("the recorded SavedVariables are unavailable")
        db = fpl_sv.load_sv(sv)
        snap = next((s for s in fpl_sv.snapshots(db) if s["id"] == 9 and s["date"] == "2026-12-09 02:49:21"), None)
        if not snap:
            self.skipTest("the recorded level-48 character snapshot is unavailable")
        if local_data.slimmed(db, [9]):
            self.skipTest(local_data.skip_message([9]))
        start = fpl_sv.epoch_of("2026-12-09T02:04")
        end = fpl_sv.epoch_of("2026-12-09T02:30")
        logs = fpl_logs.find_logs(CONSTS, None, start, end)
        if not any("120826_223605" in path for path in logs):
            self.skipTest("the native Zul'Farrak log is unavailable")
        self.python("fpl_export.py", "--sv", sv, "--snapshot", 9, "--since", "2026-12-09T02:04",
                    "--until", "2026-12-09T02:30",
                    "--instance", "Zul'Farrak", "--no-diff", "--out", self.out)
        self.python("build_item_scores.py", "--inputs", self.out, "--sv", sv, "--out",
                    self.score_file, "--history", self.out.with_name("absent-history.json"))
        self.install()
        cape = next(i for i in snap["bags"]["gear"] if i["name"] == "South Seas Shroud")
        game = self.game(snap)
        game.lua.execute("IsShiftKeyDown = function() return true end")   # the zone line is a Shift detail
        text = game.G.scoreFixtureHover(cape["link"], cape["item_id"])
        self.assertIn("Zul'Farrak, level 47 combat", text)
        self.assertEqual(game.G.FPLGearScores.level, 48)
        self.assertRegex(text, r"Gahz'rilla \(other pulls\) \(1 pull\)  -\d")
        self.assertRegex(text, r"Single target \(2 pulls\)  [+-]\d")
        self.assertRegex(text, r"\n  2-4 mobs  (?:[+-]\d|0\.0\n)")  # 3 pulls or more: no count shown; near 0
                                                                      # since the worn Drape's resistances count
        self.assertRegex(text, r"\n  5\+ mobs  -\d")
        profiles = game.G.FPLGearScores.profiles
        self.assertEqual({profiles[i].label: profiles[i].samples for i in range(1, len(profiles) + 1)},
                         {"Gahz'rilla (other pulls)": 1, "1 attacker": 2, "2-4 attackers": 4, "5+ attackers": 9})
        self.assertIn("Compared with Desert Ziggurat Drape", text)
