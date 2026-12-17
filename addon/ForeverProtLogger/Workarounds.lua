-- ForeverProtLogger: checks of client calls that could stand in for values the client hides in combat.
-- Each check records how a call answered ("missing", "error: ...", "nil", "secret <type>", or the plain value) and
-- changes nothing the rotation display uses. The results are saved in FPLRotationDB.workarounds for the PC to read.
-- A read runs once 3 s into each pull and on /fpl rotation workarounds. During a pull the file also counts three
-- events and samples one usable flag once a second for at most a minute; out of combat it listens to one event
-- (the target changing) and nothing else.
local _, ns = ...
local R = ns.rotation and ns.rotation.R
if not R then return end
local W = {}
R.workarounds = W

local secret = R.secret or function(v) return issecretvalue ~= nil and issecretvalue(v) end

-- Mana below this share of the maximum, and target health below this share, switch the markers on. The client's
-- percent calls answer on a 0 to 1 scale. 0.20 is Hammer of Wrath's health limit.
W.LOW_MANA, W.LOW_HEALTH = 0.30, 0.20
-- The global cooldown's own spell, which retail lists as never hidden.
W.GCD_SPELL = 61304
W.COOLDOWN_SPELLS = { "Judgement", "Holy Shield", "Consecration", "Hammer of Wrath" }
W.UNITS = { "target", "nameplate1", "nameplate2", "nameplate3", "nameplate4", "nameplate5" }
-- sound/interface/raidwarning.ogg on retail. Whether Forever has the same file ID is unchecked.
W.SOUND_FILE = 567397
local MAX_FLIPS, MAX_KEYS, SAMPLE_SECONDS = 8, 12, 60

local function scalar(v)
    if v == nil then return "nil" end
    if secret(v) then return "secret " .. type(v) end
    local t = type(v)
    if t == "number" or t == "boolean" then return t .. " " .. tostring(v) end
    if t == "string" then return "string " .. v:sub(1, 40) end
    return t
end

-- A table lists its fields by name, so one saved line shows which fields of a result are plain.
local function describe(v)
    if type(v) ~= "table" or secret(v) then return scalar(v) end
    local keys = {}
    for k in pairs(v) do
        if type(k) == "string" and not secret(k) then keys[#keys + 1] = k end
    end
    table.sort(keys)
    local parts = {}
    for i = 1, math.min(#keys, MAX_KEYS) do parts[i] = keys[i] .. "=" .. scalar(v[keys[i]]) end
    return "table {" .. table.concat(parts, ", ") .. "}"
end
W.describe = describe

-- The first two results of a call, described. Two, because IsSpellUsable answers (usable, not enough power).
local function results(ok, ...) return ok, select("#", ...), { ... } end

local function try(fn, ...)
    if type(fn) ~= "function" then return "missing" end
    local ok, n, res = results(pcall(fn, ...))
    if not ok then return "error: " .. tostring(res[1]):sub(1, 80) end
    if n == 0 then return "nil" end
    local parts = {}
    for i = 1, math.min(n, 2) do parts[i] = describe(res[i]) end
    return table.concat(parts, " / ")
end

local function lib(name) local t = _G[name]; return type(t) == "table" and t or {} end

local function spellID(name)
    local entry = type(R.book) == "table" and R.book[name]
    local id = type(entry) == "table" and entry.spell_id
    if type(id) == "number" and not secret(id) then return id end
end

local function inCombat()
    local ok, v = pcall(UnitAffectingCombat, "player")
    return ok and not secret(v) and v == true
end

local lastKind = "world"
local function place()
    local ok, inside = pcall(IsInInstance)
    if ok and not secret(inside) then lastKind = inside and "instance" or "world" end
    return lastKind
end

local function db()
    if type(FPLRotationDB) ~= "table" then FPLRotationDB = {} end
    if type(FPLRotationDB.workarounds) ~= "table" then FPLRotationDB.workarounds = {} end
    return FPLRotationDB.workarounds
end

-- Percent curves ---------------------------------------------------------------------------------------

-- A two-step color curve: opaque `r, g, b` below `limit`, fully transparent from it. The client evaluates a
-- hidden percentage on the curve and the result goes to a texture, so the addon never holds the number.
local function stepCurve(limit, r, g, b)
    local util = lib("C_CurveUtil")
    if type(util.CreateColorCurve) ~= "function" or type(CreateColor) ~= "function" then return nil, "missing" end
    local ok, curve = pcall(function()
        local c = util.CreateColorCurve()
        local types = type(Enum) == "table" and Enum.LuaCurveType
        if type(types) == "table" and types.Step ~= nil and c.SetType then c:SetType(types.Step) end
        c:AddPoint(0, CreateColor(r, g, b, 1))
        c:AddPoint(limit, CreateColor(r, g, b, 0))
        return c
    end)
    if not ok then return nil, "error: " .. tostring(curve):sub(1, 80) end
    return curve
end

W.stepCurve = stepCurve

local function curves()
    if W.manaCurve == nil then
        local c, why = stepCurve(W.LOW_MANA, 1, 0.15, 0.15)
        W.manaCurve, W.curveState = c or false, why or "built"
        W.healthCurve = stepCurve(W.LOW_HEALTH, 1, 0.85, 0.1) or false
    end
    return W.manaCurve, W.healthCurve
end

-- Two 28-pixel squares left of the screen's centre, hidden unless /fpl rotation marker shows them: the left one is
-- drawn while mana is below LOW_MANA, the right one while the target's health is below LOW_HEALTH. They are also
-- where the read applies its colors, shown or not, so the whole path is tried on every read.
local function marker()
    if W.marker ~= nil then return W.marker end
    W.marker = false
    local ok, m = pcall(function()
        local f = CreateFrame("Frame", "FPLWorkaroundMarker", UIParent)
        f:SetSize(60, 28)
        f:SetPoint("CENTER", UIParent, "CENTER", -220, -120)
        local function square(x)
            local t = f:CreateTexture(nil, "OVERLAY")
            t:SetSize(28, 28)
            t:SetPoint("LEFT", f, "LEFT", x, 0)
            t:SetColorTexture(1, 1, 1, 1)
            t:SetVertexColor(1, 1, 1, 0)
            return t
        end
        f.mana, f.health = square(0), square(32)
        f:Hide()
        return f
    end)
    if ok then W.marker = m end
    return W.marker
end

local function manaType()
    local types = type(Enum) == "table" and Enum.PowerType
    return type(types) == "table" and types.Mana or 0
end

-- Evaluates one percentage on its curve and colors its square. "applied" means every step ran without an error;
-- only the eye can confirm that the square switched at the limit.
local function paint(which)
    local manaCurve, healthCurve = curves()
    local m = marker()
    local curve = which == "mana" and manaCurve or healthCurve
    if not curve then return W.curveState or "missing" end
    if not m then return "no marker frame" end
    local ok, err = pcall(function()
        local color
        if which == "mana" then color = UnitPowerPercent("player", manaType(), false, curve)
        else color = UnitHealthPercent("target", true, curve) end
        m[which]:SetVertexColor(color:GetRGBA())
    end)
    return ok and "applied" or ("error: " .. tostring(err):sub(1, 80))
end

local markerEvents
local function showMarker(on)
    local m = marker()
    if not m then return false end
    if not markerEvents then
        markerEvents = CreateFrame("Frame")
        markerEvents:SetScript("OnEvent", function(_, event)
            if event ~= "UNIT_HEALTH" then paint("mana") end
            if event ~= "UNIT_POWER_UPDATE" then paint("health") end
        end)
    end
    if on then
        pcall(markerEvents.RegisterUnitEvent, markerEvents, "UNIT_POWER_UPDATE", "player")
        pcall(markerEvents.RegisterUnitEvent, markerEvents, "UNIT_HEALTH", "target")
        pcall(markerEvents.RegisterEvent, markerEvents, "PLAYER_TARGET_CHANGED")
        m:Show()
        paint("mana"); paint("health")
    else
        markerEvents:UnregisterAllEvents()
        m:Hide()
    end
    return true
end

-- The read ---------------------------------------------------------------------------------------------

-- Spells whose answer on a target could tell a mob's kind apart without its name: Exorcism, Holy Wrath and Turn
-- Undead work only on Undead and Demons, Hammer of Wrath only below 20% health.
W.KIND_SPELLS = { "Exorcism", "Holy Wrath", "Turn Undead", "Hammer of Wrath" }

local function unitFacts(unit)
    local ok, there = pcall(UnitExists, unit)
    if not ok or secret(there) or not there then return nil end
    return { health_max = try(UnitHealthMax, unit), level = try(UnitLevel, unit),
             classification = try(UnitClassification, unit) }
end

-- Every read that could set one mob apart from another inside a dungeon, where its name, ID and kind are hidden.
-- Each answer is recorded as plain or hidden; nothing here feeds the display.
local function identity(unit)
    local facts = unitFacts(unit)
    if not facts then return nil end
    local spell = lib("C_Spell")
    facts.name, facts.guid = try(UnitName, unit), try(UnitGUID, unit)
    facts.creature_type, facts.family = try(UnitCreatureType, unit), try(UnitCreatureFamily, unit)
    facts.class, facts.sex = try(UnitClass, unit), try(UnitSex, unit)
    facts.power_type, facts.power_max = try(UnitPowerType, unit), try(UnitPowerMax, unit)
    facts.boss_mob, facts.lieutenant = try(UnitIsBossMob, unit), try(UnitIsLieutenant, unit)
    facts.casting, facts.channel = try(UnitCastingInfo, unit), try(UnitChannelInfo, unit)
    facts.raid_marker, facts.is_target = try(GetRaidTargetIndex, unit), try(UnitIsUnit, unit, "target")
    facts.threat = try(UnitDetailedThreatSituation, "player", unit)
    facts.in_combat = try(UnitAffectingCombat, unit)
    local probes = {}
    for _, name in ipairs(W.KIND_SPELLS) do
        local id = spellID(name)
        if id then
            probes[name] = { range = try(spell.IsSpellInRange, id, unit), usable = try(spell.IsSpellUsable, id),
                             legacy_range = try(IsSpellInRange, name, unit) }
        end
    end
    facts.spells = probes
    return facts
end
W.identity = identity

-- Where the player stands: the map, position on it and subzone could place a pull on the dungeon's known packs.
local function whereAmI()
    local map = lib("C_Map")
    local id = try(map.GetBestMapForUnit, "player")
    local ok, plainID = pcall(map.GetBestMapForUnit, "player")
    local position = ok and type(plainID) == "number" and not secret(plainID)
        and try(map.GetPlayerMapPosition, plainID, "player") or "no map"
    return { map = id, position = position, subzone = try(GetSubZoneText), minimap_zone = try(GetMinimapZoneText),
             instance = try(GetInstanceInfo), unit_position = try(UnitPosition, "player") }
end
W.whereAmI = whereAmI

function W.read()
    local spell, auras = lib("C_Spell"), lib("C_UnitAuras")
    local out = {}

    -- Whether "on cooldown" and "on the global cooldown" come back plain when the start and length are hidden,
    -- and whether the client hands out a duration object a cooldown frame can draw.
    local cooldowns = {}
    local ids = { gcd = W.GCD_SPELL }
    for _, name in ipairs(W.COOLDOWN_SPELLS) do ids[name] = spellID(name) end
    for name, id in pairs(ids) do
        cooldowns[name] = { info = try(spell.GetSpellCooldown, id), duration_object = try(spell.GetSpellCooldownDuration, id) }
    end
    out.cooldowns = cooldowns

    -- Hammer of Wrath is usable only on a target below 20% health in Classic, so a plain answer here is a plain
    -- "target is low".
    local hammer = spellID("Hammer of Wrath")
    out.hammer_usable = hammer and try(spell.IsSpellUsable, hammer) or "not learned"

    out.mana_percent = try(UnitPowerPercent, "player", manaType(), false)
    out.health_percent = try(UnitHealthPercent, "target", true)
    out.curve = (curves() and "built") or W.curveState or "missing"
    out.mana_marker, out.health_marker = paint("mana"), paint("health")

    -- A lookup by spell ID that answers a plain nil for an absent buff and something else for a present one
    -- would show which seal is up. seal_cast is the seal the player last cast, for comparison.
    local seals = {}
    if type(R.book) == "table" then
        for name in pairs(R.book) do
            if type(name) == "string" and name:find("^Seal of ") then
                seals[name] = try(auras.GetPlayerAuraBySpellID, spellID(name))
            end
        end
    end
    out.seal_auras = seals
    local cast = type(R.casts) == "table" and R.casts.seal_name
    out.seal_cast = type(cast) == "string" and not secret(cast) and cast or nil

    local units = {}
    for _, unit in ipairs(W.UNITS) do units[unit] = identity(unit) end
    out.units = units
    out.where = whereAmI()

    out.assisted_next = try(lib("C_AssistedCombat").GetNextCastSpell)
    return { time = time(), combat = inCombat(), place = place(), results = out }
end

local function keyOf(result) return (result.combat and "combat" or "idle") .. "_" .. result.place end

local function lines(prefix, v, say)
    if type(v) ~= "table" then say(prefix .. ": " .. tostring(v)); return end
    local keys = {}
    for k in pairs(v) do keys[#keys + 1] = tostring(k) end
    table.sort(keys)
    for _, k in ipairs(keys) do lines(prefix == "" and k or (prefix .. "." .. k), v[k], say) end
end

-- Saved as idle_world, idle_instance, combat_world or combat_instance: the last read of each kind.
function W.save(say)
    local ok, result = pcall(W.read)
    if not ok then result = { time = time(), combat = inCombat(), place = place(), error = tostring(result) } end
    local key = keyOf(result)
    db()[key] = result
    if say then
        lines("", result.results or { error = result.error }, say)
        say("Saved as workarounds." .. key .. ". /reload to write it to disk.")
    end
    return key
end

-- Events during a pull ---------------------------------------------------------------------------------

-- Counted per pull: the player's mana changes (the event carries no amount, only its timing), enemy deaths, and
-- "not enough mana" errors. hammer lists when Hammer of Wrath's usable answer changed, in seconds from the start.
local events = CreateFrame("Frame")
local pull, ticker

-- reach lists when Holy Strike's range answer on the target changed: a target under 20% health (Hammer usable)
-- that leaves melee range is likely fleeing, which no other plain read shows.
local function flip(list, key, answer)
    if #list >= MAX_FLIPS or answer == pull[key] then return end
    pull[key] = answer
    list[#list + 1] = { at = math.floor((GetTime() - pull.start) * 10 + 0.5) / 10, answer = answer }
end

local function sampleHammer()
    if not pull then return end
    local spell = lib("C_Spell")
    local id = spellID("Hammer of Wrath")
    if id then flip(pull.hammer, "lastHammer", try(spell.IsSpellUsable, id)) end
    local strike = spellID("Holy Strike")
    if strike then flip(pull.reach, "lastReach", try(spell.IsSpellInRange, strike, "target")) end
end

local function startPull()
    if db().auto == false then return end
    pull = { start = GetTime(), place = place(), power = 0, died = 0, no_mana = 0, hammer = {}, reach = {}, casts = 0 }
    pcall(events.RegisterUnitEvent, events, "UNIT_POWER_UPDATE", "player")
    pcall(events.RegisterEvent, events, "UNIT_SPELLCAST_START")
    pull.died_event = pcall(events.RegisterEvent, events, "UNIT_DIED")
    pcall(events.RegisterEvent, events, "UI_ERROR_MESSAGE")
    if C_Timer and C_Timer.After then
        local mine = pull
        C_Timer.After(3, function() if pull == mine and inCombat() then mine.read = W.save() end end)
    end
    if C_Timer and C_Timer.NewTicker then ticker = C_Timer.NewTicker(1, sampleHammer, SAMPLE_SECONDS) end
end

local function endPull()
    if ticker and ticker.Cancel then ticker:Cancel() end
    ticker = nil
    pcall(events.UnregisterEvent, events, "UNIT_POWER_UPDATE")
    pcall(events.UnregisterEvent, events, "UNIT_DIED")
    pcall(events.UnregisterEvent, events, "UI_ERROR_MESSAGE")
    pcall(events.UnregisterEvent, events, "UNIT_SPELLCAST_START")
    if not pull then return end
    local p = pull
    pull = nil
    db()["events_" .. p.place] = { time = time(), seconds = math.floor(GetTime() - p.start + 0.5), power_events = p.power,
        died_events = p.died, died_registered = p.died_event, died_guid = p.died_guid, no_mana_errors = p.no_mana,
        hammer = p.hammer, reach = p.reach, read = p.read, plate_casts = p.casts, plate_cast_unit = p.cast_unit,
        plate_cast_spell = p.cast_spell }
end

-- The target's reads before a pull. The last MAX_TARGETS of each place are kept, so several mobs of one dungeon can
-- be compared with what the combat log names at the same time.
W.MAX_TARGETS = 30
local function idleTarget()
    if inCombat() then return end
    local facts = identity("target")
    if not facts then return end
    local where = place()
    facts.time, facts.where = time(), whereAmI()
    db()["target_" .. where] = facts
    local list = db()["targets_" .. where]
    if type(list) ~= "table" then list = {}; db()["targets_" .. where] = list end
    list[#list + 1] = facts
    while #list > W.MAX_TARGETS do table.remove(list, 1) end
end

events:SetScript("OnEvent", function(_, event, a, b, ...)
    if event == "PLAYER_REGEN_DISABLED" then startPull()
    elseif event == "PLAYER_REGEN_ENABLED" then endPull()
    elseif event == "PLAYER_TARGET_CHANGED" then
        if db().auto ~= false then idleTarget() end
    elseif not pull then return
    elseif event == "UNIT_POWER_UPDATE" then pull.power = pull.power + 1
    elseif event == "UNIT_DIED" then
        pull.died = pull.died + 1
        if not pull.died_guid then pull.died_guid = scalar(a):sub(1, 14) end
    elseif event == "UNIT_SPELLCAST_START" then
        -- An enemy starting a cast on a nameplate: whether the unit token and spell ID come through plain.
        if type(a) == "string" and not secret(a) and a:find("^nameplate") then
            pull.casts = pull.casts + 1
            if not pull.cast_unit then pull.cast_unit, pull.cast_spell = a, scalar((...)) end
        end
    elseif event == "UI_ERROR_MESSAGE" then
        if type(b) == "string" and not secret(b) and b == ERR_OUT_OF_MANA then pull.no_mana = pull.no_mana + 1 end
    end
end)
for _, event in ipairs({ "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_TARGET_CHANGED" }) do
    pcall(events.RegisterEvent, events, event)
end

-- Commands ---------------------------------------------------------------------------------------------

-- Asks the client to play a sound when the last seal cast leaves the player. The client plays it; the addon
-- reads nothing. The registration lasts until /reload.
function W.sealSound(say)
    local auras, triggers = lib("C_UnitAuras"), type(Enum) == "table" and Enum.UnitAuraSoundTrigger
    local name = type(R.casts) == "table" and R.casts.seal_name
    local id = type(name) == "string" and not secret(name) and spellID(name)
    local answer
    if not id then answer = "no seal cast seen yet: cast a seal, then run this again"
    elseif type(triggers) ~= "table" or triggers.Removed == nil then answer = "missing: Enum.UnitAuraSoundTrigger"
    else
        answer = try(auras.AddAuraSound, triggers.Removed, { unitToken = "player", spellID = id, soundFileID = W.SOUND_FILE })
    end
    db().seal_sound = { time = time(), combat = inCombat(), seal = name, answer = answer }
    say("AddAuraSound for " .. tostring(name) .. ": " .. answer)
end

local command = R.command
function R.command(arg, say, value)
    say = say or print
    if arg == "workarounds" then
        if value == "off" or value == "on" then
            db().auto = value == "on"
            say("Workaround checks in pulls: " .. value)
        else W.save(say) end
    elseif arg == "marker" then
        local on = not (W.marker and W.marker:IsShown())
        if showMarker(on) then
            say(on and string.format("Markers shown: left while mana is below %d%%, right while the target is below %d%% health.",
                W.LOW_MANA * 100, W.LOW_HEALTH * 100) or "Markers hidden.")
        else say("The marker frame could not be made.") end
    elseif arg == "sealsound" then W.sealSound(say)
    elseif command then return command(arg, say, value) end
end
