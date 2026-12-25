-- ForeverProtLogger: Hammer of Justice in blue while an enemy in reach casts a spell that the stun would stop. The panel
-- says whether it is your target or another enemy, and a blue mark stands beside the nameplate of every such enemy. The
-- spell's button turns blue only while your target is one, because the button stuns your target: in the Sunken Temple run of
-- 24 December 2026, 4 of 21 stuns went to an enemy that wasn't casting while the cue was up for another one. No ability
-- order lists the stun (live_encounters.LEFT_OUT), so this is the only place that names it.
-- The client says that an enemy casts or channels and hides which spell it is, so the cue can't tell a heal from a weak
-- bolt: the enemy's own cast bar beside the mark shows the name. Enemies without mana are left out: half of their casts last
-- under a second, and a longer one did 68 damage and healing against 158 for an enemy with mana (13 logs of dungeons, 1 to
-- 22 December 2026, research/stun_uses.py). So are bosses: the logs of 20 November to 22 December 2026 have 23
-- immune results, all on named enemies, nearly all bosses. Display only: nothing is targeted or cast.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
local R = L and L.R
local E, P = R and R.emergency, R and R.plateMarks
if not (E and P) then return end
local S = {}
R.stunCue = S
local call, note, secret, plainString, plainNumber = L.call, L.note, L.secret, L.plainString, L.plainNumber

local STUN = "Hammer of Justice"
S.LONGEST = 5           -- seconds that a cast counts without a word of its end, on a client that can't be asked
S.EVERY = 0.2           -- seconds between looks while an enemy casts: your distance to it has no event. A judgement
local MANA = 0          -- Enum.PowerType.Mana
local KEY = "stun caster"
local CUE = { kind = "blue", title = STUN, order = 0 }           -- a cast lasts 1 to 4 s, so it goes above other blue cues
S.casting = {}          -- unit -> when its cast began, or was first seen
S.bar = {}              -- unit -> the client's number of that cast, which is never hidden
S.marks = {}            -- nameplate unit -> its mark
S.buttons = {}

-- Whether two units are the same enemy: true, false, or nil when the client hides it. Dungeons can hide UnitIsUnit's
-- answer, but one enemy has one nameplate.
local function same(unit, other)
    if unit == other then return true end
    local a, b = P.plate(unit), P.plate(other)
    if a and b then return a == b end
    return call("stun_unit", UnitIsUnit, unit, other)
end

local function notBoss(unit)
    if call("stun_class", UnitClassification, unit) == "worldboss" then return false end
    if not (R.pull and R.pull.boss) or R.pull.bossEnded then return true end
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

-- The reach comes first: most casters in a fight stand outside it. Creatures that wait for a fight can channel too.
local function worth(unit, id)
    return inReach(id, unit) and call("stun_enemy", UnitCanAttack, "player", unit) ~= false
        and call("stun_combat", UnitAffectingCombat, unit) ~= false and hasMana(unit) and notBoss(unit)
end

-- Whether the client says that the unit casts or channels, and the number of that cast. The spell's name is hidden, but its
-- type is not, and it is nil without a cast. Nil when the client can't be asked.
local function running(unit)
    if type(UnitCastingInfo) ~= "function" or type(UnitChannelInfo) ~= "function" then return end
    local ok, name, _, _, _, _, _, _, _, _, bar = pcall(UnitCastingInfo, unit)
    if not ok then return end
    if type(name) ~= "nil" then return true, bar end
    ok, name, _, _, _, _, _, _, _, _, _, bar = pcall(UnitChannelInfo, unit)
    if not ok then return end
    return type(name) ~= "nil", bar
end

local function begin(unit, bar) S.casting[unit], S.bar[unit] = GetTime(), plainNumber(bar) and bar or nil end
local function finish(unit) S.casting[unit], S.bar[unit] = nil, nil end

-- A unit that is new to us can be in the middle of a cast whose start no event told.
local function look(unit)
    local on, bar = running(unit)
    if on then begin(unit, bar) else finish(unit) end
end

local function stunReady(now)
    local entry = R.book and R.book[STUN]
    local id = entry and entry.spell_id
    if not id or L.settings().stun_cue == false or not E.ready(STUN, now) then return end
    if call("stun_usable", C_Spell and C_Spell.IsSpellUsable, id) == false then return end
    return id
end

local function markOf(unit)
    local f = S.marks[unit]
    if f then return f end
    local UI = ns.ui
    if not (UI and UI.icon and UI.GLOW) then return end
    f = P.frame(P.SIZE, P.SIZE)
    f.icon = P.icon(f, UI.GLOW.blue)
    f.icon:SetAllPoints(f)
    -- The button's moving border. It is set before the mark is anchored, because the client gives no sizes for a frame
    -- at a nameplate. A hidden animation can stop, so it starts again with the mark.
    if UI.glow then
        f.glow = UI.glow(f, P.SIZE)
        f.glow:Set("blue")
        local loop = f.glow.layers.blue and f.glow.layers.blue.anim
        if loop then f:SetScript("OnShow", function() loop:Play() end) end
    end
    S.marks[unit] = f
    return f
end

local LIT = {}          -- nameplate unit -> whether its enemy is one to stun, refilled in place
local function draw()
    local drawn = false
    for unit in pairs(LIT) do
        local f = markOf(unit)
        if f then
            f.icon:SetTexture(CUE.icon)
            drawn = P.put(f, unit, "RIGHT") or drawn
        end
    end
    for unit, f in pairs(S.marks) do
        if not LIT[unit] then P.hide(f) end
    end
    return drawn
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

-- The nameplate unit of your target, when it has one that the client names.
local function targetPlate()
    local plate = P.plate("target")
    local unit = plate and plate.namePlateUnitToken
    return plainString(unit) and unit or nil
end

-- Finds the enemies to stun: how many have a nameplate, whether your target is one, and whether there is any.
local function find(now)
    local id = stunReady(now)
    if not id then return 0, false, false end
    local plates, mine, any = 0, false, false
    for unit in pairs(S.casting) do
        if worth(unit, id) then
            any = true
            if unit == "target" then
                mine, unit = true, targetPlate()
            elseif not mine and same(unit, "target") then mine = true end
            if unit and not LIT[unit] then plates, LIT[unit] = plates + 1, true end
        end
    end
    return plates, mine, any
end

function S.refresh(now)
    local plates, mine, any = 0, false, false
    for unit in pairs(LIT) do LIT[unit] = nil end
    if S.fighting and next(S.casting) then plates, mine, any = find(now or GetTime()) end
    if not any and not S.on then return end
    S.on = any
    if any and not CUE.icon then
        local ok, icon = pcall(C_Spell and C_Spell.GetSpellTexture, R.book[STUN].spell_id)
        CUE.icon = ok and not secret(icon) and icon or nil
    end
    if any then
        CUE.sub = mine and "Your target is casting" or plates > 1 and "Switch to a marked enemy"
            or plates == 1 and "Switch to the marked enemy" or "Another enemy is casting"
    end
    local view = ns.rotationView
    if view and view.offer then view.offer(KEY, any and CUE or nil) end
    local drawn = draw()
    light(mine)
    R.cue(KEY, any)
    R.cue("stun your target", mine)
    R.cue("plate stun caster", drawn)
end

-- While an enemy casts: your distance to it has no event, and a cast can end without one.
function S.tick(now)
    for unit, began in pairs(S.casting) do
        local on = running(unit)
        if on == false or on == nil and now - began >= S.LONGEST then finish(unit) end
    end
    S.refresh(now)
end

local events = CreateFrame("Frame")
S.events = events
local elapsed = 0
local function onUpdate(_, dt)
    elapsed = elapsed + dt
    if elapsed < S.EVERY then return end
    elapsed = 0
    local ok, err = pcall(S.tick, GetTime())
    if not ok then S.error = tostring(err); note("stun_cue", "error") end
end
local watching = false
local function watch()
    local on = S.fighting and next(S.casting) ~= nil or false
    if on == watching then return end
    watching, elapsed = on, 0
    events:SetScript("OnUpdate", on and onUpdate or nil)
end

local BEGINS = { UNIT_SPELLCAST_START = true, UNIT_SPELLCAST_CHANNEL_START = true }
local IN_PULL = { "UNIT_SPELLCAST_START", "UNIT_SPELLCAST_STOP", "UNIT_SPELLCAST_CHANNEL_START", "UNIT_SPELLCAST_CHANNEL_STOP",
    "UNIT_SPELLCAST_INTERRUPTED", "SPELL_UPDATE_COOLDOWN", "NAME_PLATE_UNIT_ADDED", "NAME_PLATE_UNIT_REMOVED",
    "PLAYER_TARGET_CHANGED" }
-- The casts of others are heard only in a pull, so the cue costs nothing outside it.
local function fight(on)
    S.fighting = on
    for unit in pairs(S.casting) do finish(unit) end
    for _, event in ipairs(IN_PULL) do
        pcall(on and events.RegisterEvent or events.UnregisterEvent, events, event)
    end
    -- An enemy can open the fight with a cast: 7 of 76 casts in the Sunken Temple run of 24 December 2026.
    if on then
        look("target")
        for unit in pairs(R.plates) do look(unit) end
    end
    S.refresh()
end

local function onUnit(event, unit, bar)
    if not plainString(unit) or not (unit == "target" or unit:find("^nameplate")) then return end
    if BEGINS[event] then begin(unit, bar)
    elseif event == "NAME_PLATE_UNIT_ADDED" then look(unit)
    elseif event == "NAME_PLATE_UNIT_REMOVED" then finish(unit)
    elseif S.casting[unit] and not (plainNumber(bar) and S.bar[unit] and bar ~= S.bar[unit]) then finish(unit)
    else return end                             -- no cast known, or the end of an earlier one
    S.refresh()
end

-- The cast's number is the fourth value of most of these events and the fifth where the interrupter comes before it.
events:SetScript("OnEvent", function(_, event, unit, _, _, bar, later)
    if event == "PLAYER_REGEN_DISABLED" then fight(true)
    elseif event == "PLAYER_REGEN_ENABLED" then fight(false)
    elseif event == "PLAYER_ENTERING_WORLD" then fight(InCombatLockdown ~= nil and InCombatLockdown() == true)   -- a /reload in a pull
    elseif event == "SPELL_UPDATE_COOLDOWN" then S.refresh()
    elseif event == "PLAYER_TARGET_CHANGED" then
        look("target")
        S.refresh()
    else onUnit(event, unit, plainNumber(later) and later or bar) end
    watch()
end)
for _, event in ipairs({ "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_ENTERING_WORLD" }) do
    pcall(events.RegisterEvent, events, event)
end
