-- ForeverProtLogger: a small gold mark over the nameplate of the enemy worth switching to, and its name under the
-- panel's action. The only switch that the advice names is an enemy that attacks a party member while one of your
-- Judgements is ready (straying in RotationProfile.lua, "Not on you" in RotationPanel.lua). The mark needs that enemy to
-- be the only one, because with several the advice does not say which. It goes by the nameplate's unit, never by a name.
-- Inside dungeons the client hides your threat on nameplates, so no enemy is known there and nothing shows.
-- The mark is our own frame anchored to the nameplate. The nameplate itself is never changed, and nothing is targeted.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R, call, plainString = L.R, L.call, L.plainString
local M = {}
R.targetMark = M

local JUDGEMENTS = { "Swift Judgement", "Judgement" }
local SIZE, GAP = 18, 2
local RECOVER = "Recover threat"        -- the mode in which the advice is to stay on this target

local function plateOf(unit)
    local get = C_NamePlate and C_NamePlate.GetNamePlateForUnit
    if type(get) ~= "function" then return end
    local ok, plate = pcall(get, unit)
    if not ok or type(plate) ~= "table" then return end
    if type(plate.IsForbidden) == "function" and plate:IsForbidden() then return end
    return plate
end

-- Made on the first use.
local function mark()
    if M.frame then return M.frame end
    local UI = ns.ui
    if not (UI and UI.glyph) then return end
    local f = CreateFrame("Frame", nil, UIParent)
    f:SetSize(SIZE, SIZE)
    f:SetFrameStrata("LOW")
    f.glyph = UI.glyph(f, "down", SIZE, UI.C and UI.C.gold)
    f.glyph:SetPoint("CENTER", f, "CENTER")
    f:Hide()
    -- Only while the mark shows: the client gives a removed nameplate to another enemy.
    f:SetScript("OnEvent", function(_, _, unit)
        if unit == M.unit then M.clear() end
    end)
    M.frame = f
    return f
end

local function focus(name)
    if name == M.name then return end
    M.name = name
    local view = ns.rotationView
    if view and view.focus then view.focus(name) end
end

function M.clear()
    focus(nil)
    if not M.unit then return end
    M.unit, M.plate = nil, nil
    M.frame:Hide()
    M.frame:UnregisterEvent("NAME_PLATE_UNIT_REMOVED")
    R.cue("plate loose enemy", false)
end

local function judgementReady(now)
    local E = R.emergency
    for _, name in ipairs(JUDGEMENTS) do
        if E and E.ready(name, now) then return true end
    end
    return false
end

-- The enemy's name, unless another enemy with a nameplate has the same one.
local function soleName(unit)
    local name = call("mark_name", UnitName, unit)
    if not plainString(name) then return end
    for other in pairs(R.plates) do
        if other ~= unit and call("mark_name", UnitName, other) == name then return end
    end
    return name
end

local function judging(name) return name == JUDGEMENTS[1] or name == JUDGEMENTS[2] end

-- RotationCues.lua calls this after each refresh with what the panel shows, or nil while it is hidden.
function M.update(st)
    local p = R.pull
    local unit = st and p and not R.lost and L.settings().target_mark ~= false and R.mode ~= RECOVER and p.looseUnit or nil
    if not unit or not judgementReady(GetTime()) then
        if M.unit or M.name then M.clear() end
        return
    end
    local plate = plateOf(unit)
    local f = plate and mark()
    if not f then M.clear(); return end
    if unit ~= M.unit or plate ~= M.plate then
        f:ClearAllPoints()
        f:SetPoint("BOTTOM", plate, "TOP", 0, GAP)
        if not M.unit then f:RegisterEvent("NAME_PLATE_UNIT_REMOVED") end
        M.unit, M.plate = unit, plate
        f:Show()
        R.cue("plate loose enemy", true)
    end
    -- The name belongs under the action only when the action is the Judgement that the switch is for.
    focus((judging(st.pick) or judging(st.pair)) and soleName(unit) or nil)
end
