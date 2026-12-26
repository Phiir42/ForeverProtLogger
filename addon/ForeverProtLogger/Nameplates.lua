-- ForeverProtLogger: the marks beside nameplates. At the left stands an enemy to bring back: the spell for it and an arrow, red
-- when the enemy is on your healer and gold when it is on another member. At the right stands an enemy whose cast Hammer of
-- Justice would stop (StunCue.lua). So one enemy can carry both.
-- The first part of this file places the marks. The second marks the enemy worth switching to outdoors and puts its name
-- under the panel's action. The only switch that the advice names is an enemy that attacks a party member while one of your
-- Judgements is ready (straying in RotationProfile.lua, "Not on you" in RotationPanel.lua). That mark needs the enemy to
-- be the only one, because with several the advice does not say which. It goes by the nameplate's unit, never by a name.
-- Inside dungeons the client hides your threat on nameplates, so no enemy is known there. The third part marks the enemies
-- on your party there.
-- A mark is our own frame anchored to the nameplate. The nameplate itself is never changed, and nothing is targeted.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R, call, plainString = L.R, L.call, L.plainString

-- Placing a mark ------------------------------------------------------------------------------------------------------
-- Sizes are in the nameplate's own units, in which EllesmereUI's health bar is 156 by 17 and its debuffs are 26. A frame
-- under UIParent is scaled by the UI scale as well (0.53 on Chris's PC), so the marks leave that scale out.
-- EllesmereUI draws its plates in the MEDIUM strata up to level 950. A mark in a lower strata lies behind the plate.
local P = { SIZE = 28, ARROW = 22, GAP = 4, LEVEL = 960 }
R.plateMarks = P

function P.plate(unit)
    local get = C_NamePlate and C_NamePlate.GetNamePlateForUnit
    if type(get) ~= "function" then return end
    local ok, plate = pcall(get, unit)
    if not ok or type(plate) ~= "table" then return end
    if type(plate.IsForbidden) == "function" and plate:IsForbidden() then return end
    return plate
end

-- EllesmereUI's health bar for this nameplate, else the nameplate. EllesmereUI can hold the unit's last plate for a moment
-- after a change, so its record counts only when it names the same nameplate.
local function barOf(unit, plate)
    local e = _G.EllesmereNameplates_NS
    local own = type(e) == "table" and type(e.plates) == "table" and e.plates[unit]
    if type(own) == "table" and own.nameplate == plate and type(own.health) == "table" then return own.health end
    return plate
end

function P.frame(width, height)
    local f = CreateFrame("Frame", nil, UIParent)
    f:SetIgnoreParentScale(true)
    f:SetScale(1)
    f:SetSize(width, height)
    f:SetFrameStrata("MEDIUM")
    f:SetFrameLevel(P.LEVEL)
    f:Hide()
    return f
end

-- A spell's icon in a frame of the mark's colour, 3 units wide.
function P.icon(f, color)
    local icon = ns.ui.icon(f, P.SIZE, true)
    icon.rim:ClearAllPoints()
    icon.rim:SetPoint("TOPLEFT", icon, "TOPLEFT", -3, 3)
    icon.rim:SetPoint("BOTTOMRIGHT", icon, "BOTTOMRIGHT", 3, -3)
    icon.rim:SetColorTexture(color[1], color[2], color[3], 1)
    return icon
end

-- Puts the mark beside the unit's nameplate, at its "LEFT" or "RIGHT", and shows it. False without a nameplate. The left one
-- ends at the bar's lower edge, above EllesmereUI's cast icon. The right one hangs from the upper edge beside the cast bar,
-- over the level.
function P.put(f, unit, side)
    local plate = P.plate(unit)
    if not plate then return false end
    local bar = barOf(unit, plate)
    if bar ~= f.bar then
        f.bar = bar
        f:ClearAllPoints()
        if side == "LEFT" then f:SetPoint("BOTTOMRIGHT", bar, "BOTTOMLEFT", -P.GAP, 0)
        else f:SetPoint("TOPLEFT", bar, "TOPRIGHT", P.GAP + 3, 0) end
        f:Show()
    end
    return true
end

function P.hide(f)
    if f and f.bar then
        f.bar = nil
        f:Hide()
    end
end

-- The arrow: one chevron that points at the nameplate, with a dark outline of even width so that it shows on any ground.
-- Line regions end square, which left a notch at the point and gaps in the outline, so each half is a texture whose four
-- corners are moved. These are the upper half's corners from the middle of the arrow's box, in the order upper left, upper
-- right, lower right, lower left. The lower half mirrors them. The arms lie at 45 degrees, so a wider edge moves each
-- corner straight along one axis (the last two numbers). The outline ends inside the box: corners never leave their texture.
local CORNERS = { { -5.9, 4.9, -1, 0 }, { -2.4, 8.4, 0, 1 }, { 6, 0, 1, 0 }, { -1, 0, -1, 0 } }
local VERTEX = { { 1, -1, 1 }, { 3, 1, 1 }, { 4, 1, -1 }, { 2, -1, -1 } }      -- the client's number for it, and its side
local OUTLINE, DARK = 1.6, { 0.04, 0.02, 0.02 }
-- The client draws slanted edges in steps. Three copies a third of a screen pixel apart, the largest the faintest, add up
-- to a smooth edge: together they cover 1/3, 2/3 and all of the ground.
local STEPS = 3

local function half(g, layer, step, wider, lower, bottom, top)
    local t = g:CreateTexture(nil, layer, nil, step)
    t:SetAllPoints(g)
    t:SetSnapToPixelGrid(false)
    t:SetTexelSnappingBias(0)
    ns.ui.gradient(t, bottom, top)
    local box, out = P.ARROW / 2, wider * math.sqrt(2)
    for i, side in ipairs(VERTEX) do
        local c = CORNERS[lower and 5 - i or i]
        local x, y = c[1] + c[3] * out, c[2] + c[4] * out
        t:SetVertexOffset(side[1], x - side[2] * box, (lower and -y or y) - side[3] * box)
    end
end

-- The colour mixed with white (above 0) or black (below 0) by this share.
local function shade(c, share, alpha)
    local to = share > 0 and 1 or 0
    share = math.abs(share)
    return { c[1] + (to - c[1]) * share, c[2] + (to - c[2]) * share, c[3] + (to - c[3]) * share, alpha }
end

local function arrow(f, color)
    local g = CreateFrame("Frame", nil, f)
    g:SetSize(P.ARROW, P.ARROW)
    g:SetPoint("RIGHT", f, "RIGHT")
    local factor = type(PixelUtil) == "table" and PixelUtil.GetPixelToUIUnitFactor
    local pixel = factor and factor() or 0.5            -- a screen pixel in the mark's units
    for step = 1, STEPS do
        local edge, alpha = pixel * ((STEPS + 1) / 2 - step) / STEPS, 1 / (STEPS + 1 - step)
        local dark = shade(DARK, 0, alpha)
        local top, middle, bottom = shade(color, 0.2, alpha), shade(color, 0, alpha), shade(color, -0.18, alpha)
        half(g, "BORDER", step, OUTLINE + edge, false, dark, dark)
        half(g, "BORDER", step, OUTLINE + edge, true, dark, dark)
        half(g, "ARTWORK", step, edge, false, middle, top)
        half(g, "ARTWORK", step, edge, true, bottom, middle)
    end
    return g
end

-- The mark at the left: the spell that brings the enemy back and an arrow to the nameplate.
local function threatMark(kind)
    local UI = ns.ui
    if not (UI and UI.gradient and UI.icon and UI.GLOW) then return end
    local f = P.frame(P.SIZE + 5 + P.ARROW, P.SIZE)
    f.icon = P.icon(f, UI.GLOW[kind])
    f.icon:SetPoint("LEFT", f, "LEFT")
    f.icon:Hide()                                -- until showSpell has a spell for it
    f.arrow = arrow(f, UI.GLOW[kind])
    return f
end

local function showSpell(f, texture)
    if texture == f.spell then return end
    f.spell = texture
    f.icon:SetShown(texture ~= nil)
    if texture ~= nil then f.icon:SetTexture(texture) end
end

-- The one enemy worth switching to, outdoors --------------------------------------------------------------------------
local M = {}
R.targetMark = M

local JUDGEMENTS = { "Swift Judgement", "Judgement" }
local PARTY = { "party1", "party2", "party3", "party4" }
local RECOVER = "Recover threat"        -- the mode in which the advice is to stay on this target
local secret, FURY = L.secret, L.FURY

-- The icon of the next cast that brings an enemy back, or nil while there is none.
local spell, texture
local function taunt(now)
    local name
    for _, judgement in ipairs(JUDGEMENTS) do
        if R.emergency and R.emergency.ready(judgement, now) then name = judgement end
    end
    if not name then return end
    if not (R.casts.seal_name == FURY and R.casts.seal and R.casts.seal > now) then name = FURY end
    if name ~= spell then
        local entry = R.book and R.book[name]
        local ok, icon = pcall(C_Spell and C_Spell.GetSpellTexture, entry and entry.spell_id)
        spell, texture = name, ok and not secret(icon) and icon or nil
    end
    return texture
end

-- Made on the first use.
local function mark()
    if M.frame then return M.frame end
    local f = threatMark("gold")
    if not f then return end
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
    M.unit = nil
    P.hide(M.frame)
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
    local now = GetTime()
    if not unit or not judgementReady(now) then
        if M.unit or M.name then M.clear() end
        return
    end
    local f = mark()
    if not (f and P.put(f, unit, "LEFT")) then M.clear(); return end
    showSpell(f, taunt(now))
    if not M.unit then
        f:RegisterEvent("NAME_PLATE_UNIT_REMOVED")
        R.cue("plate loose enemy", true)
    end
    M.unit = unit
    -- The name belongs under the action only when the action is the Judgement that the switch is for.
    focus((judging(st.pick) or judging(st.pair)) and soleName(unit) or nil)
end

-- Enemies on your party, in dungeons too ------------------------------------------------------------------------------
-- The same mark at the left of each nameplate whose enemy attacks a party member, with the spell that brings it back: a ready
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

function H.clear()
    for _, f in pairs(H.healer) do P.hide(f) end
    for _, f in pairs(H.others) do P.hide(f) end
end

-- Marks may show only while the panel does. RotationCues.lua reports the panel after each refresh.
function H.allow(on)
    H.on = on and true or false
    if not H.on then H.clear() end
end

-- Puts a mark at the nameplate. `draw` gives it the alpha from the client's answer; without its function none shows.
local function place(marks, unit, icon, draw, answer)
    local f = marks[unit]
    if not f then
        f = threatMark(marks == H.healer and "red" or "gold")
        if not f then return end
        marks[unit] = f
    end
    if not (pcall(draw, f, answer) and P.put(f, unit, "LEFT")) then return P.hide(f) end
    showSpell(f, icon)
end
local function byAnswer(f, answer) f:SetAlphaFromBoolean(answer) end
local function byAlpha(f, alpha) f:SetAlpha(alpha) end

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
        if secret(answer) or answer then place(H.healer, unit, icon, byAnswer, answer) else P.hide(H.healer[unit]) end
        local ok, alpha
        if evaluate then ok, alpha = pcall(othersAlpha, unit, healer, evaluate) end
        if ok and (secret(alpha) or alpha) then place(H.others, unit, icon, byAlpha, alpha) else P.hide(H.others[unit]) end
    end
end

-- The client gives a removed nameplate to another enemy.
local events = CreateFrame("Frame")
pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_REMOVED")
events:SetScript("OnEvent", function(_, _, unit)
    if not plainString(unit) then return end
    P.hide(H.healer[unit])
    P.hide(H.others[unit])
end)
