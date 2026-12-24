-- ForeverProtLogger: a small gold mark over the nameplate of the enemy worth switching to, and its name under the
-- panel's action. The only switch that the advice names is an enemy that attacks a party member while one of your
-- Judgements is ready (straying in RotationProfile.lua, "Not on you" in RotationPanel.lua). The mark needs that enemy to
-- be the only one, because with several the advice does not say which. It goes by the nameplate's unit, never by a name.
-- Inside dungeons the client hides your threat on nameplates, so no enemy is known there and the gold mark doesn't show.
-- The second half of this file marks the healer's enemies, in dungeons too.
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
    R.healerMark.allow(st and p and not R.lost)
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

-- The healer's enemies ------------------------------------------------------------------------------------------------
-- A red mark at the left of each nameplate whose enemy attacks your healer, with the spell that brings it back: a ready
-- Judgement while Seal of Fury is up, Seal of Fury while it isn't, and no spell while both Judgements cool down.
-- A Judgement of Fury brings 98% of loose enemies back with their next swing, and any other hit 18% (config/facts.yaml,
-- threat.taunt). In four dungeon visits of 14 to 18 December 2026 an enemy that had been on the healer for 1 s
-- stayed for a median of 7 s more, and Chris went for 15% of them within 5 s.
-- In a dungeon the client hides from Lua whether the healer holds an enemy, but takes the hidden answer in
-- SetAlphaFromBoolean and draws the mark by it. So every nameplate gets a mark, the client shows the right ones, and the
-- addon never learns which. Display only: nothing is targeted or cast.
local H = { marks = {} }
R.healerMark = H
local secret, FURY = L.secret, L.FURY

local function hide(unit)
    local f = H.marks[unit]
    if f and f.plate then
        f.plate = nil
        f:Hide()
    end
end

function H.clear()
    for unit in pairs(H.marks) do hide(unit) end
end

-- Marks may show only while the panel does. RotationCues.lua reports the panel after each refresh.
function H.allow(on)
    H.on = on and true or false
    if not H.on then H.clear() end
end

local function healerMark(unit)
    local f = H.marks[unit]
    if f then return f end
    local UI = ns.ui
    if not (UI and UI.glyph) then return end
    f = CreateFrame("Frame", nil, UIParent)
    if type(f.SetAlphaFromBoolean) ~= "function" then return end
    f:SetSize(2 * SIZE, SIZE)
    f:SetFrameStrata("LOW")
    f.glyph = UI.glyph(f, "right", SIZE, UI.C and UI.C.bad)
    f.glyph:SetPoint("RIGHT", f, "RIGHT")
    f.icon = f:CreateTexture(nil, "ARTWORK")
    f.icon:SetSize(SIZE, SIZE)
    f.icon:SetPoint("LEFT", f, "LEFT")
    f:Hide()
    H.marks[unit] = f
    return f
end

-- The icon of the next cast that brings an enemy back, or nil while there is none.
local function taunt(now)
    local name
    for _, judgement in ipairs(JUDGEMENTS) do
        if R.emergency and R.emergency.ready(judgement, now) then name = judgement end
    end
    if not name then return end
    if not (R.casts.seal_name == FURY and R.casts.seal and R.casts.seal > now) then name = FURY end
    if name ~= H.spell then
        local entry = R.book and R.book[name]
        local ok, icon = pcall(C_Spell and C_Spell.GetSpellTexture, entry and entry.spell_id)
        H.spell, H.icon = name, ok and not secret(icon) and icon or nil
    end
    return H.icon
end

-- From R.sample, twice a second in a pull.
function H.tick(now)
    local healer = H.on and R.pull and L.settings().target_mark ~= false and R.healerOf(R.pull)
    if not healer then H.clear(); return end
    local icon = taunt(now)
    for unit in pairs(R.plates) do
        local ok, holds = pcall(UnitDetailedThreatSituation, healer, unit)
        local f
        if ok and (secret(holds) or holds == true) then
            local plate = plateOf(unit)
            f = plate and healerMark(unit)
            if f then
                if plate ~= f.plate then
                    f.plate = plate
                    f:ClearAllPoints()
                    f:SetPoint("RIGHT", plate, "LEFT", -GAP, 0)
                end
                if icon ~= f.shown then
                    f.shown = icon
                    f.icon:SetTexture(icon)
                end
                if pcall(f.SetAlphaFromBoolean, f, holds) then f:Show() else f = nil end
            end
        end
        if not f then hide(unit) end
    end
end

-- The client gives a removed nameplate to another enemy.
local events = CreateFrame("Frame")
pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_REMOVED")
events:SetScript("OnEvent", function(_, _, unit) hide(unit) end)
