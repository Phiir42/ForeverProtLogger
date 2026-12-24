-- ForeverProtLogger: a small gold mark over the nameplate of the enemy worth switching to, and its name under the
-- panel's action. The only switch that the advice names is an enemy that attacks a party member while one of your
-- Judgements is ready (straying in RotationProfile.lua, "Not on you" in RotationPanel.lua). The mark needs that enemy to
-- be the only one, because with several the advice does not say which. It goes by the nameplate's unit, never by a name.
-- Inside dungeons the client hides your threat on nameplates, so no enemy is known there and the gold mark doesn't show.
-- The second half of this file marks the enemies on your party there.
-- The mark is our own frame anchored to the nameplate. The nameplate itself is never changed, and nothing is targeted.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R, call, plainString = L.R, L.call, L.plainString
local M = {}
R.targetMark = M

local JUDGEMENTS = { "Swift Judgement", "Judgement" }
local PARTY = { "party1", "party2", "party3", "party4" }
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
    R.partyMark.allow(st and p and not R.lost)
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

-- Enemies on your party, in dungeons too ------------------------------------------------------------------------------
-- A mark at the left of each nameplate whose enemy attacks a party member, with the spell that brings it back: a ready
-- Judgement while Seal of Fury is up, Seal of Fury while it isn't. Red is an enemy on your healer and stays while both
-- Judgements cool down, then without a spell. Gold is one on another member. It shows only in dungeons, where the mark
-- above can't, and only while a Judgement is ready.
-- A Judgement of Fury brings 98% of loose enemies back with their next swing, and any other hit 18% (config/facts.yaml,
-- threat.taunt). In four dungeon visits of 14 to 18 December 2026 an enemy that had been on the healer for 1 s stayed for
-- a median of 7 s more, and Chris went for 15% of them within 5 s (parser validation, "Enemies on the party").
-- In a dungeon the client hides from Lua who holds an enemy, but takes the hidden answer in SetAlphaFromBoolean and in
-- C_CurveUtil.EvaluateColorValueFromBoolean, and draws the mark by it. So the client shows the right marks and the addon
-- never learns which. Display only: nothing is targeted or cast.
local H = { healer = {}, others = {} }          -- per kind: nameplate unit -> its mark
R.partyMark = H
local secret, FURY = L.secret, L.FURY

local function hide(marks, unit)
    local f = marks[unit]
    if f and f.plate then
        f.plate = nil
        f:Hide()
    end
end

function H.clear()
    for unit in pairs(H.healer) do hide(H.healer, unit) end
    for unit in pairs(H.others) do hide(H.others, unit) end
end

-- Marks may show only while the panel does. RotationCues.lua reports the panel after each refresh.
function H.allow(on)
    H.on = on and true or false
    if not H.on then H.clear() end
end

local function markOf(marks, unit)
    local f = marks[unit]
    if f then return f end
    local UI = ns.ui
    if not (UI and UI.glyph) then return end
    f = CreateFrame("Frame", nil, UIParent)
    f:SetSize(2 * SIZE, SIZE)
    f:SetFrameStrata("LOW")
    f.glyph = UI.glyph(f, "right", SIZE, UI.C and (marks == H.healer and UI.C.bad or UI.C.gold))
    f.glyph:SetPoint("RIGHT", f, "RIGHT")
    f.icon = f:CreateTexture(nil, "ARTWORK")
    f.icon:SetSize(SIZE, SIZE)
    f.icon:SetPoint("LEFT", f, "LEFT")
    f:Hide()
    marks[unit] = f
    return f
end

-- Puts a mark at the nameplate. `draw` gives it the alpha from the client's answer; without its function none shows.
local function place(marks, unit, icon, draw, answer)
    local plate = plateOf(unit)
    local f = plate and markOf(marks, unit)
    if not (f and pcall(draw, f, answer)) then return hide(marks, unit) end
    if plate ~= f.plate then
        f.plate = plate
        f:ClearAllPoints()
        f:SetPoint("RIGHT", plate, "LEFT", -GAP, 0)
        f:Show()
    end
    if icon ~= f.shown then
        f.shown = icon
        f.icon:SetTexture(icon)
    end
end
local function byAnswer(f, answer) f:SetAlphaFromBoolean(answer) end
local function byAlpha(f, alpha) f:SetAlpha(alpha) end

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

-- Whether a party member holds the enemy: true or a hidden answer, else nil.
local function holds(member, unit)
    local ok, answer = pcall(UnitDetailedThreatSituation, member, unit)
    if ok and (secret(answer) or answer == true) then return answer end
end

-- The alpha of a gold mark: 1 when any member but the healer holds the enemy. At most one member does, and the client
-- takes a hidden alpha as the value for "no", so the answers chain. nil when no member is on the enemy's threat list.
local function othersAlpha(unit, healer, evaluate)
    local alpha, found = 0, false           -- a hidden alpha can't be tested, so `found` says whether there is one
    for i = 1, 4 do
        local member = PARTY[i]
        if member ~= healer then
            local answer = holds(member, unit)
            if secret(answer) or answer then alpha, found = evaluate(answer, 1, alpha), true end
        end
    end
    if found then return alpha end
end

-- From R.sample, twice a second in a pull.
function H.tick(now)
    local p = R.pull
    if not (H.on and p) or L.settings().target_mark == false or call("raid", IsInRaid) ~= false then H.clear(); return end
    local healer, icon = R.healerOf(p), taunt(now)
    local evaluate = p.instance and icon and C_CurveUtil and C_CurveUtil.EvaluateColorValueFromBoolean
    for unit in pairs(R.plates) do
        local answer = healer and holds(healer, unit)
        if secret(answer) or answer then place(H.healer, unit, icon, byAnswer, answer) else hide(H.healer, unit) end
        local ok, alpha
        if evaluate then ok, alpha = pcall(othersAlpha, unit, healer, evaluate) end
        if ok and (secret(alpha) or alpha) then place(H.others, unit, icon, byAlpha, alpha) else hide(H.others, unit) end
    end
end

-- The client gives a removed nameplate to another enemy.
local events = CreateFrame("Frame")
pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_REMOVED")
events:SetScript("OnEvent", function(_, _, unit)
    hide(H.healer, unit)
    hide(H.others, unit)
end)
