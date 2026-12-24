-- ForeverProtLogger: Hammer of Justice in blue while an enemy in reach casts a spell that the stun would stop. The panel
-- says whether it is your target or another enemy, a blue mark stands over that enemy's nameplate, and the spell's button
-- turns blue. No ability order lists the stun (live_encounters.LEFT_OUT), so this is the only place that names it.
-- The client says that an enemy began a cast and hides which spell it is, so the cue can't tell a heal from a weak bolt:
-- the enemy's own cast bar beside the mark shows the name. Enemies without mana are left out: half of their casts last
-- under a second, and a longer one did 68 damage and healing against 158 for an enemy with mana (13 logs of dungeons, 1 to
-- 22 December 2026, research/stun_uses.py). So are bosses: the logs of 20 November to 22 December 2026 have 23
-- immune results, all on named enemies, nearly all bosses. Display only: nothing is targeted or cast.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
local R = L and L.R
local E = R and R.emergency
if not E then return end
local S = {}
R.stunCue = S
local call, note, secret, plainString = L.call, L.note, L.secret, L.plainString

local STUN = "Hammer of Justice"
S.LONGEST = 5           -- seconds that a cast counts without a word of its end; the longest logged one took 4
local SIZE, GAP = 18, 2
local MANA = 0          -- Enum.PowerType.Mana
local KEY = "stun caster"
local CUE = { kind = "blue", title = STUN, order = 0 }           -- a cast lasts 1 to 4 s, so it goes above other blue cues
S.casting = {}          -- unit -> when its cast began
S.buttons = {}

local function plateOf(unit)
    local get = C_NamePlate and C_NamePlate.GetNamePlateForUnit
    if type(get) ~= "function" then return end
    local ok, plate = pcall(get, unit)
    if not ok or type(plate) ~= "table" then return end
    if type(plate.IsForbidden) == "function" and plate:IsForbidden() then return end
    return plate
end

-- Whether two units are the same enemy: true, false, or nil when the client hides it. Dungeons can hide UnitIsUnit's
-- answer, but one enemy has one nameplate.
local function same(unit, other)
    if unit == other then return true end
    local a, b = plateOf(unit), plateOf(other)
    if a and b then return a == b end
    return call("stun_unit", UnitIsUnit, unit, other)
end

local function notBoss(unit)
    if call("stun_class", UnitClassification, unit) == "worldboss" then return false end
    if not (R.pull and R.pull.boss) then return true end
    local known = false
    for i = 1, 4 do
        local boss = "boss" .. i
        if call("boss", UnitExists, boss) then
            known = true
            if same(unit, boss) ~= false then return false end
        end
    end
    return known            -- a boss without a boss unit could be this enemy
end

local function inReach(id, unit)
    local ok, answer = pcall(C_Spell and C_Spell.IsSpellInRange, id, unit)
    if not ok then return false end
    note("stun_range", secret(answer) and "secret" or "plain")
    return secret(answer) or answer == true or answer == 1
end

local function hasMana(unit)
    local kind = call("stun_power", UnitPowerType, unit)
    return kind == nil or kind == MANA and call("stun_power_max", UnitPowerMax, unit, MANA) ~= 0
end

local function worth(unit, id)
    return call("stun_enemy", UnitCanAttack, "player", unit) ~= false and hasMana(unit) and inReach(id, unit) and notBoss(unit)
end

-- The caster to stun: your target if it casts, else the enemy whose cast began last, which leaves the most time.
local function choose(now)
    local entry = R.book and R.book[STUN]
    local id = entry and entry.spell_id
    if not id or L.settings().stun_cue == false or not E.ready(STUN, now) then return end
    if call("stun_usable", C_Spell and C_Spell.IsSpellUsable, id) == false then return end
    local found, latest
    for unit, began in pairs(S.casting) do
        if now - began >= S.LONGEST then S.casting[unit] = nil
        elseif worth(unit, id) then
            if same(unit, "target") then return unit, true end
            if not latest or began > latest then found, latest = unit, began end
        end
    end
    return found, false
end

local function mark(plate)
    local f = S.frame
    if not f then
        local UI = plate and ns.ui
        if not (UI and UI.glyph) then return end
        f = CreateFrame("Frame", nil, UIParent)
        f:SetSize(SIZE, SIZE)
        f:SetFrameStrata("LOW")
        f.glyph = UI.glyph(f, "down", SIZE, UI.C and UI.C.blue)
        f.glyph:SetPoint("CENTER", f, "CENTER")
        S.frame = f
    end
    if plate ~= S.plate then
        S.plate = plate
        f:ClearAllPoints()
        -- Above the gold mark of Nameplates.lua when both are for this enemy.
        local gold = R.targetMark and R.targetMark.plate
        if plate then f:SetPoint("BOTTOM", plate, "TOP", 0, plate == gold and SIZE + 2 * GAP or GAP) end
        f:SetShown(plate ~= nil)
    end
end

local NONE = {}
local function light(on)
    local want = on and L.settings().buttons ~= false and R.buttonMap and R.buttonMap()[STUN] or NONE
    for button in pairs(S.buttons) do S.buttons[button] = false end
    for _, button in ipairs(want) do S.buttons[button] = true end
    for button, lit in pairs(S.buttons) do
        R.light(button, "stun", lit and "blue" or nil)
        if not lit then S.buttons[button] = nil end
    end
end

function S.refresh(now)
    local unit, mine
    if S.fighting and next(S.casting) then unit, mine = choose(now or GetTime()) end
    if not unit and not S.unit then return end
    S.unit = unit
    if unit and not CUE.icon then
        local ok, icon = pcall(C_Spell and C_Spell.GetSpellTexture, R.book[STUN].spell_id)
        CUE.icon = ok and not secret(icon) and icon or nil
    end
    local plate = unit and plateOf(unit) or nil
    if unit then
        CUE.sub = mine and "Your target is casting" or plate and "Marked enemy is casting" or "Another enemy is casting"
    end
    local view = ns.rotationView
    if view and view.offer then view.offer(KEY, unit and CUE or nil) end
    mark(plate)
    light(unit ~= nil)
    R.cue(KEY, unit ~= nil)
end

-- From R.sample, twice a second in a pull: your distance to the caster has no event.
function S.tick(now)
    if not next(S.casting) then return end
    local ok, err = pcall(S.refresh, now)
    if not ok then S.error = tostring(err); note("stun_cue", "error") end
end

local events = CreateFrame("Frame")
S.events = events
local IN_PULL = { "UNIT_SPELLCAST_START", "UNIT_SPELLCAST_STOP", "UNIT_SPELLCAST_INTERRUPTED", "SPELL_UPDATE_COOLDOWN",
    "NAME_PLATE_UNIT_REMOVED", "PLAYER_TARGET_CHANGED" }
-- The casts of others are heard only in a pull, so the cue costs nothing outside it.
local function fight(on)
    S.fighting = on
    for unit in pairs(S.casting) do S.casting[unit] = nil end
    for _, event in ipairs(IN_PULL) do
        pcall(on and events.RegisterEvent or events.UnregisterEvent, events, event)
    end
    S.refresh()
end

events:SetScript("OnEvent", function(_, event, unit)
    if event == "PLAYER_REGEN_DISABLED" then fight(true)
    elseif event == "PLAYER_REGEN_ENABLED" then fight(false)
    elseif event == "PLAYER_ENTERING_WORLD" then fight(InCombatLockdown ~= nil and InCombatLockdown() == true)   -- a /reload in a pull
    elseif event == "SPELL_UPDATE_COOLDOWN" then S.refresh()
    elseif event == "PLAYER_TARGET_CHANGED" then
        S.casting.target = nil
        S.refresh()
    elseif plainString(unit) and (unit == "target" or unit:find("^nameplate")) then
        if event == "UNIT_SPELLCAST_START" then S.casting[unit] = GetTime()
        elseif S.casting[unit] then S.casting[unit] = nil
        else return end
        S.refresh()
    end
end)
for _, event in ipairs({ "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_ENTERING_WORLD" }) do
    pcall(events.RegisterEvent, events, event)
end
