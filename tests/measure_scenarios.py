"""Measure the addon's Lua work and allocation per scenario in the mock client (a relative measure, not frame time).

Run from the repository root: .venv\\Scripts\\python.exe tests\\measure_scenarios.py [--top N]

All the addon files load as the .toc lists them, with the rotation table, a score table and the styled panel.
Each scenario reports:
- Lua lines run in each addon file (a line hook, so exact; a line is a few VM instructions);
- kilobytes allocated inside the addon's own handlers (every OnUpdate, OnEvent, C_Timer callback and the
  tooltip post-call, wrapped when the addon sets them) with the garbage collector stopped. Client calls the addon
  makes run in
  the mock's Lua and count too, as a table-returning C API would allocate in game;
- with --top N, the N addon functions that ran the most lines, and the handlers that allocated the most.
Last, a ten-minute session with the collector running: collectgarbage("count") after a full collection at the
start and at the end, which is the memory the mock and the addon keep (the addon's SavedVariables included).
"""
import sys
from collections import Counter

import test_rotation_display as trd
from harness import Game
from test_item_scores import PRELUDE as TOOLTIP_PRELUDE, variant
from test_options import MINIMAP_STUB, SETTINGS_STUB

_load = Game._load_mock


def _keep_debug(self):
    self.lua.execute("CostDebug = debug")      # taken before the mock's sandbox removes it
    _load(self)


Game._load_mock = _keep_debug

# Four bars of 12 action buttons and 300 frames of other addons, as in measure_cost.py.
BAR = """
    TestSlots = {}
    GetActionInfo = function(slot) if TestSlots[slot] then return "spell", TestSlots[slot] end end
    for i = 1, 48 do
        local b = CreateFrame("Button", "EABButton" .. i, UIParent)
        b:SetAttribute("action", i)
    end
    for i = 1, 300 do CreateFrame("Frame", nil, UIParent) end
"""

# Every frame created from here on gets a SetScript that wraps its OnUpdate and OnEvent handlers: the KB each
# allocates, and how often it runs, keyed by the file and line where the handler is defined.
WRAP = """
    CostKB, CostRuns, CostOn = {}, {}, false
    local function measured(key, fn)
        return function(...)
            if not CostOn then return fn(...) end
            local a = collectgarbage("count")
            local r1, r2, r3 = fn(...)
            CostKB[key] = (CostKB[key] or 0) + collectgarbage("count") - a
            CostRuns[key] = (CostRuns[key] or 0) + 1
            return r1, r2, r3
        end
    end
    CostMeasured = measured
    local function addonKey(fn, what)
        local info = CostDebug.getinfo(fn, "S")
        local src = info.short_src
        if src:find("ForeverProtLogger/", 1, true) then
            return (src:match("([^/]+%.lua)") or src) .. ":" .. info.linedefined .. " " .. what
        end
    end
    -- Timer callbacks too: C_Timer.After and NewTicker run addon work outside any script handler.
    for _, name in ipairs({ "After", "NewTimer", "NewTicker" }) do
        local orig = C_Timer and C_Timer[name]
        if orig then
            C_Timer[name] = function(t, fn, ...)
                local key = type(fn) == "function" and addonKey(fn, "timer")
                return orig(t, key and measured(key, fn) or fn, ...)
            end
        end
    end
    local create = CreateFrame
    CreateFrame = function(...)
        local f = create(...)
        local set = f.SetScript
        f.SetScript = function(self, script, fn)
            if type(fn) == "function" and (script == "OnUpdate" or script == "OnEvent") then
                local info = CostDebug.getinfo(fn, "S")
                local src = info.short_src
                if src:find("ForeverProtLogger/", 1, true) then
                    fn = measured((src:match("([^/]+%.lua)") or src) .. ":" .. info.linedefined .. " " .. script, fn)
                end
            end
            return set(self, script, fn)
        end
        return f
    end
"""

# The mock has no C_Spell.IsSpellUsable. The client has it, and with it the advice checks each spell and the mana
# recorder in Pulls.lua runs, so the scenarios define one that answers "usable, mana not short".
USABLE = """
    C_Spell.IsSpellUsable = function() return true, false end
    Mock.allowEvents({ "PLAYER_STARTED_MOVING", "PLAYER_STOPPED_MOVING" })
"""

PRELUDE = TOOLTIP_PRELUDE + SETTINGS_STUB + MINIMAP_STUB + BAR + trd.RotationDisplay.PLATES + USABLE + WRAP

# Lines run per addon file and per addon function.
HOOK = """
    local d = CostDebug
    CostFiles, CostFuncs = {}, {}
    d.sethook(function()
        local info = d.getinfo(2, "S")
        local src = info and info.short_src
        if src and src:find("ForeverProtLogger/", 1, true) then
            local file = src:match("([^/]+%.lua)") or src
            CostFiles[file] = (CostFiles[file] or 0) + 1
            local key = file .. ":" .. tostring(info.linedefined)
            CostFuncs[key] = (CostFuncs[key] or 0) + 1
        end
    end, "l")
"""


def score_table(g):
    """A score table for the equipped items and one bag item, as test_item_scores.py builds it."""
    g.lua.execute("""
        TestTalents = { config_id = C_ClassTalents.GetActiveConfigID(), nodes = {} }
        for _, tree in ipairs(C_Traits.GetConfigInfo(TestTalents.config_id).treeIDs) do
            for _, id in ipairs(C_Traits.GetTreeNodes(tree)) do
                local n = C_Traits.GetNodeInfo(TestTalents.config_id, id)
                if n.currentRank > 0 then
                    TestTalents.nodes[id] = { rank = n.currentRank,
                        entry_id = n.activeEntry and n.activeEntry.entryID or n.entryIDs[1] }
                end
            end
        end
    """)
    G = g.G
    equipped = {}
    for slot in range(1, 19):
        link = G.GetInventoryItemLink("player", slot)
        if link and slot != 4:
            equipped[slot] = dict(key=variant(link), name=G.C_Item.GetItemInfo(link)[0], simple=False)
    link = "|Hitem:20001:4:5:0:0:0:3:777:48:1486:0:11:2:12719:5255:1:28:6326|h[Candidate]|h"
    old = G.FPLGearScores
    cache = g.to_lua(dict(
        schema=1, character_guid=G.UnitGUID("player"), level=G.UnitLevel("player"), equipped=equipped,
        items={variant(link): dict(name="Candidate", scores=[dict(delta=1.25, slot=16), dict(delta=-0.75, slot=17)])},
        profiles=[dict(label="Boss", weights={"Stamina": 1}), dict(label="2-4 attackers", weights={"Stamina": 1})],
        slots={"INVTYPE_WAIST": [6], "INVTYPE_SHIELD": [17]},
        item_stats={"ITEM_MOD_STAMINA_SHORT": "Stamina"},
    ))
    if old is not None and old.profiles is not None:
        cache.profiles = old.profiles
    cache.talents = G.TestTalents
    G.FPLGearScores = cache
    return link


class Run:
    def __init__(self, addon=True):
        case = trd.RotationDisplay("run")
        real = trd.Game
        files = None if addon else []
        trd.Game = lambda addon_files=None, **k: real(addon_files=files, **k)
        try:
            self.g = case.start(PRELUDE, data=addon)
        finally:
            trd.Game = real
        g = self.g
        self.ids = getattr(case, "ids", None) or {}
        self.link = "|Hitem:20001:4:5:0:0:0:3:777:48:1486:0:11:2:12719:5255:1:28:6326|h[Candidate]|h"
        if addon:
            g.lua.execute(f"TestSlots[1] = {self.ids['Consecration']}; TestSlots[2] = {self.ids['Seal of Fury']}; "
                          f"TestSlots[3] = {self.ids['Holy Strike']}; TestSlots[4] = 25780; TestSlots[5] = 20217")
            score_table(g)
            g.slash("/fpl rotation show")
        g.lua.execute("FPLTestItemPostCall = CostMeasured('ItemScores.lua tooltip post-call', "
                      "FPLTestItemPostCall or function() end)")
        g.advance(15)

    def measure(self, play, lines):
        """Lines run per file and function (with the line hook on), or KB per handler (with it off: the hook
        itself allocates)."""
        g = self.g
        if lines:
            g.lua.execute(HOOK)
            play(self)
            g.lua.execute("CostDebug.sethook()")
            return {k: v for k, v in g.G.CostFiles.items()}, Counter({k: v for k, v in g.G.CostFuncs.items()})
        g.lua.execute("CostKB, CostRuns = {}, {}; collectgarbage('collect'); collectgarbage('stop'); CostOn = true")
        play(self)
        g.lua.execute("CostOn = false; collectgarbage('restart')")
        return ({k: v for k, v in g.G.CostKB.items()}, {k: v for k, v in g.G.CostRuns.items()})

    # ---- scenarios ------------------------------------------------------------------------------------------
    def idle_town(self):
        self.g.advance(60)

    def dungeon_out_of_combat(self):
        self.g.setInstance()
        self.g.advance(60)
        self.g.leaveInstance()

    def pull_3_mobs(self):
        g = self.g
        g.setInstance()
        g.setTarget({})
        for i in (1, 2, 3):
            g.lua.execute(f'TestPlates["nameplate{i}"] = true')
            g.fire("NAME_PLATE_UNIT_ADDED", f"nameplate{i}")
        g.enter_combat()
        order = ["Holy Strike", "Consecration", "Seal of Fury", "Judgement", "Holy Shield"]
        for t in range(120):                       # 60 s in half-second steps
            if t % 3 == 0 and self.ids:
                name = order[(t // 3) % len(order)]
                if name in self.ids:
                    g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-0-0-0-0-0", self.ids[name])
            if t % 2 == 0:
                g.fire("UNIT_AURA", "player", {"isFullUpdate": False})
            g.fire("UNIT_POWER_UPDATE", "player", "MANA")
            g.advance(0.5)
        g.leave_combat()
        for i in (1, 2, 3):
            g.lua.execute(f'TestPlates["nameplate{i}"] = nil')
            g.fire("NAME_PLATE_UNIT_REMOVED", f"nameplate{i}")
        g.clearTarget()
        g.advance(2)
        g.leaveInstance()

    def repeated_pulls(self):
        for _ in range(5):
            self.g.enter_combat()
            self.g.advance(5)
            self.g.leave_combat()
            self.g.advance(2)

    def gap_with_a_drink(self):
        """A 5 s pull, then a 40 s gap in a dungeon: two moves, a 30 s drink with a power update a second, the
        next pull."""
        g = self.g
        g.setInstance()
        g.enter_combat()
        g.advance(5)
        g.leave_combat()
        g.fire("PLAYER_STARTED_MOVING")
        g.advance(3)
        g.fire("PLAYER_STOPPED_MOVING")
        g.addAura({"spellId": 1135, "name": "Drink", "duration": 30,
                   "desc": "Restores 2394 mana over 30 sec. Must remain seated while drinking."})
        for _ in range(30):
            g.advance(1)
            g.fire("UNIT_POWER_FREQUENT", "player", "MANA")
        g.removeAura(1135)
        g.fire("PLAYER_STARTED_MOVING")
        g.advance(3)
        g.fire("PLAYER_STOPPED_MOVING")
        g.advance(4)
        g.enter_combat()
        g.advance(1)
        g.leave_combat()
        g.advance(1)
        g.leaveInstance()

    def hover_20_tooltips(self):
        g = self.g
        G = g.G
        tip = G.GameTooltip
        worn = [G.GetInventoryItemLink("player", s) for s in range(1, 19)]
        links = [self.link] * 10 + [x for x in worn if x][:10]
        for link in links:
            tip.SetText(tip, "Native item")
            data = g.to_lua(dict(hyperlink=link, lines=[dict(leftText="Native item")]))
            G.FPLTestItemPostCall(tip, data)
            g.advance(0.5)
            tip.Hide(tip)

    def open_bags(self):
        g = self.g
        for _ in range(3):
            g.fire("BAG_UPDATE_DELAYED")
            g.fire("UNIT_INVENTORY_CHANGED", "player")
            g.advance(1)


SCENARIOS = [("idle in town, 60 s", Run.idle_town),
             ("dungeon out of combat, 60 s", Run.dungeon_out_of_combat),
             ("60 s pull, 3 mobs", Run.pull_3_mobs),
             ("five 5 s pulls with unchanged equipment and talents", Run.repeated_pulls),
             ("a 40 s gap with a 30 s drink", Run.gap_with_a_drink),
             ("hover 20 item tooltips", Run.hover_20_tooltips),
             ("bag updates x3", Run.open_bags)]


def session(run):
    """Ten minutes: 2 idle, then five pulls (60 s and 2 s after) with 30 s between, then the rest idle. KB after
    a full collection at the start and at the end. The run without the addon has no spell IDs,
    so it gets no casts."""
    g = run.g
    g.lua.execute("collectgarbage('collect'); CostStart = collectgarbage('count')")
    g.advance(120)
    for _ in range(5):
        Run.pull_3_mobs(run)
        g.advance(30)
    g.advance(600 - 120 - 5 * (60 + 2 + 30))
    g.lua.execute("collectgarbage('collect')")
    return g.lua.eval("CostStart"), g.lua.eval("collectgarbage('count')")


def prepared(play):
    run = Run()
    if play is Run.repeated_pulls:
        # The first scan has already completed when the player starts another pull.
        run.g.fire("PLAYER_EQUIPMENT_CHANGED", 6)
        run.g.advance(2)
    return run


def main():
    top = int(sys.argv[sys.argv.index("--top") + 1]) if "--top" in sys.argv else 0
    errors = []
    for name, play in SCENARIOS:
        run = prepared(play)
        files, funcs = run.measure(play, lines=True)
        errors += run.g.errors
        run = prepared(play)
        kb, runs = run.measure(play, lines=False)
        errors += run.g.errors
        print(f"== {name}")
        print(f"  addon Lua lines run: {sum(files.values())}")
        for f, n in sorted(files.items(), key=lambda kv: -kv[1]):
            print(f"    {f:24s} {n}")
        for key, n in funcs.most_common(top):
            print(f"      {key:34s} {n}")
        print(f"  KB allocated in addon handlers: {sum(kb.values()):.1f}")
        for key, v in sorted(kb.items(), key=lambda kv: -kv[1])[:top or 0]:
            print(f"      {key:44s} {v:8.1f} KB in {runs[key]} runs")
    run, base = Run(), Run(addon=False)
    start, end = session(run)
    bstart, bend = session(base)
    errors += run.g.errors + base.g.errors
    print("== ten-minute session (2 min idle, five 60 s pulls 30 s apart, then idle), after a full collection")
    print(f"  with the addon: {start:.0f} KB -> {end:.0f} KB ({end - start:+.1f}); "
          f"mock without the addon: {bstart:.0f} -> {bend:.0f} ({bend - bstart:+.1f})")
    print(f"  errors: {errors}")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
