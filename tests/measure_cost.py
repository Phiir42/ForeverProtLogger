"""Count the in-game work the addon does per minute in the mock client (a relative measure, not frame time).

Run from the repository root: .venv\\Scripts\\python.exe tests\\measure_cost.py
It loads both modules with the rotation display shown and its data installed, then plays one minute out of
combat and one minute in combat, and prints how often each costly client function was called and how many
Lua instructions ran (per minute).
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import test_rotation_display as trd  # noqa: E402
from harness import Game  # noqa: E402

_load = Game._load_mock


def _keep_debug(self):
    self.lua.execute("CostDebug = debug")      # taken before the mock's sandbox removes it
    _load(self)


Game._load_mock = _keep_debug

WATCHED = ["GetActionInfo", "C_Spell.GetSpellInfo", "C_UnitAuras.GetAuraDataByIndex",
           "C_TooltipInfo.GetUnitBuffByAuraInstanceID", "C_Spell.GetSpellDescription", "EnumerateFrames",
           "C_Spell.GetSpellCooldown", "C_Spell.IsSpellUsable", "UnitDetailedThreatSituation", "UnitStat"]


# Four bars of 12 buttons, 48 slots, and 300 frames of other addons for the frame scan.
BAR = """
    TestSlots = {}
    GetActionInfo = function(slot) if TestSlots[slot] then return "spell", TestSlots[slot] end end
    for i = 1, 48 do
        local b = CreateFrame("Button", "EABButton" .. i, UIParent)
        b:SetAttribute("action", i)
    end
    for i = 1, 300 do CreateFrame("Frame", nil, UIParent) end
"""


TEXT_COUNTER = """
    CostSetText = 0

        local fs = UIParent:CreateFontString()
        local target, set = fs.SetText, nil
        local function search(fn, depth)
            if depth > 3 then return end
            for i = 1, 60 do
                local name, v = CostDebug.getupvalue(fn, i)
                if not name then break end
                if type(v) == "table" and rawget(v, "SetText") == target then return v end
                if type(v) == "function" then local t = search(v, depth + 1); if t then return t end end
            end
        end
        local proto = search(getmetatable(fs).__index, 0)
        set = proto.SetText
        proto.SetText = function(self, ...) CostSetText = CostSetText + 1; return set(self, ...) end
"""


def wrap(g):
    lines = ["CostCalls = {}"]
    for name in WATCHED:
        lines.append(f"""do local f = {name}
            if type(f) == "function" then {name} = function(...) CostCalls["{name}"] = (CostCalls["{name}"] or 0) + 1
                return f(...) end end end""")
    g.lua.execute("\n".join(lines))


def counts(g):
    out = {k: v for k, v in g.G.CostCalls.items()}
    out["FontString:SetText"] = g.G.CostSetText
    return out


def reset(g):
    g.lua.execute("CostCalls = {}; CostSetText = 0")


def main():
    # --panel adds RotationFrame.lua, the styled panel the game shows; without it the plain text display runs.
    if "--panel" in sys.argv:
        frame = os.path.join(os.path.dirname(trd.ROTATION), "RotationFrame.lua")
        start = trd.RotationDisplay.start

        def start_with_panel(self, prelude="", **kw):
            files = [trd.MAIN, trd.ROTATION, frame]
            real = trd.Game
            trd.Game = lambda addon_files=None, **k: real(addon_files=files, **k)
            try:
                return start(self, prelude, **kw)
            finally:
                trd.Game = real
        trd.RotationDisplay.start = start_with_panel
    case = trd.RotationDisplay("run")
    g = case.start(BAR + TEXT_COUNTER)
    g.lua.execute(f"TestSlots[1] = {case.ids['Consecration']}; TestSlots[2] = {case.ids['Seal of Fury']}; "
                  f"TestSlots[3] = {case.ids['Holy Strike']}; TestSlots[4] = 25780; TestSlots[5] = 20217")
    wrap(g)
    g.slash("/fpl rotation hide")
    g.slash("/fpl rotation show")
    g.advance(10)
    # Samples every 100 Lua instructions, counted when the running function is the addon's own (the mock's
    # functions stand for the client's C code and its frame loop).
    hook = """local d = CostDebug; local n = 0
        d.sethook(function()
            local info = d.getinfo(2, "S")
            if info and info.short_src:find("ForeverProtLogger", 1, true) then n = n + 1 end
        end, '', 100)
        CostHook = function() return n end"""
    g.lua.execute(hook)
    results = {}
    for phase in ("out of combat", "in combat"):
        reset(g)
        start_n = g.lua.eval("CostHook()")
        t0 = time.perf_counter()
        if phase == "in combat":
            g.enter_combat()
        for _ in range(60):
            g.advance(1.0)
        if phase == "in combat":
            g.leave_combat()
        results[phase] = dict(counts(g), addon_lua_hundreds_of_instructions=g.lua.eval("CostHook()") - start_n,
                              wall_ms=round((time.perf_counter() - t0) * 1000))
    for phase, row in results.items():
        print(f"== {phase}, per minute")
        for k, v in sorted(row.items()):
            print(f"  {k:45s} {v}")


if __name__ == "__main__":
    main()
