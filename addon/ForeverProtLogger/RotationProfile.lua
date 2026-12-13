-- Pull size: the attackers counted from nameplates and threat, boss matching, and the profile the panel follows.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local secret, note, call, plainNumber, plainString = L.secret, L.note, L.call, L.plainNumber, L.plainString
local settings, hasTarget = L.settings, L.hasTarget

-- Pull size --------------------------------------------------------------------------------------------

-- The nameplate units shown now: kept from NAME_PLATE_UNIT_ADDED / _REMOVED, and filled by one look at all 40 when
-- a pull starts (plates shown before a /reload send no event).
R.plates = {}
local function seedPlates()
    R.plates = {}
    for i = 1, 40 do
        local unit = "nameplate" .. i
        if call("plates", UnitExists, unit) then R.plates[unit] = true end
    end
end

local function onThreat(unit, key)
    local ok, tanking, status = pcall(UnitDetailedThreatSituation, "player", unit)
    if not ok then note(key, "error")
    elseif secret(status) or secret(tanking) then note(key, "secret")
    else note(key, "plain") end
    if ok and (plainNumber(status) or (not secret(tanking) and tanking == true)) then return true end
    if ok and not secret(status) and not secret(tanking) then return false end
    if plainNumber(call("simple_threat", UnitThreatSituation, "player", unit)) then return true end
end

-- The count's working state. It is kept here, not in locals of `engaged`, so that `straying` and `observe` are
-- built once and the unit records are reused: the count runs twice a second in a pull.
local units, byGUID, records = {}, {}, {}     -- units seen this count, by position and by GUID; records to reuse
local unitCount = 0
local known, uncertain, party, loose, looseName
-- The read names per source ("plate_dead" and so on), joined once.
local KIND = {}
for _, source in ipairs({ "plate", "target", "party_target" }) do
    KIND[source] = { dead = source .. "_dead", threat = source .. "_threat", enemy = source .. "_enemy",
        combat = source .. "_combat", victim = source .. "_victim", guid = source .. "_guid" }
end
-- "nameplate3" -> "nameplate3target", joined once per unit token.
local TARGET_OF = setmetatable({}, { __index = function(t, unit)
    local v = unit .. "target"
    t[unit] = v
    return v
end })
local PARTY, PARTY_TARGET = {}, {}
for i = 1, 4 do PARTY[i], PARTY_TARGET[i] = "party" .. i, "party" .. i .. "target" end

-- An enemy with a plate, other than the target, that attacks a party member while the client says the
-- player is not tanking it. Judgement with Seal of Fury taunts it. Every reading can be hidden in a
-- dungeon; a hidden one counts nothing.
local function straying(unit)
    local ok, tanking = pcall(UnitDetailedThreatSituation, "player", unit)
    if not ok or secret(tanking) or tanking ~= false then return end
    if call("loose_target", UnitIsUnit, unit, "target") ~= false then return end
    if call("loose_combat", UnitAffectingCombat, unit) ~= true then return end
    for i = 1, party do
        if call("loose_victim", UnitIsUnit, TARGET_OF[unit], PARTY[i]) == true then
            loose = loose + 1
            local name = call("loose_name", UnitName, unit)
            if loose == 1 and plainString(name) then looseName = name end
            return
        end
    end
end

local function observe(unit, source)
    local kind = KIND[source]
    if call(kind.dead, UnitIsDead, unit) then return end
    if party and source == "plate" then straying(unit) end
    local active = onThreat(unit, kind.threat)
    if active ~= nil then known = true end
    local estimated = false
    if not active then
        local enemy = call(kind.enemy, UnitCanAttack, "player", unit)
        if enemy == false then return end
        local combat = call(kind.combat, UnitAffectingCombat, unit)
        if combat == false then return end
        if call(kind.victim, UnitIsUnit, TARGET_OF[unit], "player") then
            active = true
            note("count_source", "victim")
        elseif active == false then
            return
        elseif enemy and combat and call("grouped", IsInGroup) == false then
            active, estimated = true, true
            note("count_source", "combat")
        end
    end

    -- A target can also have a plate or be targeted by several party members.
    local id = call(kind.guid, UnitGUID, unit)
    if not plainString(id) or id == "" then id = nil end
    local match = byGUID[id]
    local ambiguous = false
    if source ~= "plate" and not match then
        for i = 1, unitCount do
            local other = units[i]
            if not id or not other.id then
                local same = call("plate_identity", UnitIsUnit, other.unit, unit)
                if same then
                    match = other
                    break
                end
                if same == nil and other.active then ambiguous = true end
            end
        end
    end
    if not match then
        if ambiguous then uncertain = true; return end
        unitCount = unitCount + 1
        match = records[unitCount]
        if not match then
            match = {}
            records[unitCount] = match
        end
        match.unit, match.id, match.active, match.estimated = unit, nil, nil, nil
        units[unitCount] = match
    end
    if id then match.id, byGUID[id] = id, match end
    -- Confirmed threat or a known victim overrides an estimate on another token.
    if active and (not match.active or not estimated) then
        match.active, match.estimated = true, estimated
    end
end

local function engaged()
    if not R.plate_events or R.plates_stale then
        R.plates_stale = nil
        seedPlates()
    end
    for id in pairs(byGUID) do byGUID[id] = nil end
    unitCount, known, uncertain = 0, false, false
    party = call("raid", IsInRaid) == false and call("party_size", GetNumSubgroupMembers)
    if not plainNumber(party) or party < 1 or party > 4 then party = nil end
    loose, looseName = 0, nil

    for unit in pairs(R.plates) do
        -- A plate event can supply the unit even when its existence check is hidden.
        if call("plates", UnitExists, unit) ~= false then observe(unit, "plate") end
    end
    if call("target", UnitExists, "target") ~= false then observe("target", "target") end
    if call("raid", IsInRaid) == false then
        local size = call("party_size", GetNumSubgroupMembers)
        if plainNumber(size) and size >= 1 and size <= 4 then
            for i = 1, size do
                local unit = PARTY_TARGET[i]
                if call("party_target", UnitExists, unit) then observe(unit, "party_target") end
            end
        end
    end
    local count = 0
    for i = 1, unitCount do
        local unit = units[i]
        if unit.active then count, known = count + 1, true end
        if not unit.active or unit.estimated then uncertain = true end
    end
    R.pull.uncertain = uncertain
    R.pull.partial = R.pull.partial or uncertain
    R.pull.loose, R.pull.looseName = loose > 0 and loose or nil, loose == 1 and looseName or nil
    if loose > 0 then note("loose", looseName and "named" or "counted") end
    if count > 1 then R.pull.hadPack = true end
    if uncertain then note("count_source", "partial") end
    return known and count or nil
end

local function isBoss()
    if call("boss", UnitExists, "boss1") then return true end
    local class = call("boss", UnitClassification, "target")
    return class == "worldboss"
end

-- The name /fpl rotation takes for a profile: boss, 1, 2-4 or 5+.
local function keyOf(p)
    if p.kind == "boss" then return "boss" end
    if p.max == p.min then return tostring(p.min) end
    return p.max >= 99 and p.min .. "+" or p.min .. "-" .. p.max
end

-- The pull sizes the installed data has, for the settings page: { key, label } pairs after "auto".
function R.choices()
    return { { "auto", "Auto (count mobs)" }, { "boss", "Single boss" },
        { "1", "Single trash" }, { "2-4", "2-4 mobs" }, { "5+", "5+ mobs" } }
end

-- Combat can hide an instance name that was readable before the pull.
function R.bossInstance()
    local zone, kind = call("boss_zone", GetInstanceInfo)
    if plainString(zone) and zone ~= "" then
        if kind == "none" then R.bossZone = nil else R.bossZone = zone end
    end
    return R.bossZone
end

-- A boss profile of the installed data, found by an encounter or creature ID (key "encounters" or "npcs"), by
-- name or alias with case, spaces and punctuation ignored, or by a unit's creature ID.
local function bossBy(d, key, value)
    if not value then return end
    for _, p in ipairs(d.profiles) do
        if p.kind == "boss" and not p.generic then
            for _, v in ipairs(p[key] or {}) do
                if v == value then return p end
            end
        end
    end
end
local function normalized(name)
    if plainString(name) then return (name:lower():gsub("[%s%p]", "")) end
end
local function bossByName(d, name)
    local key = normalized(name)
    if not key or key == "" then return end
    for _, p in ipairs(d.profiles) do
        if p.kind == "boss" and not p.generic then
            if key == normalized(p.label) then return p end
            for _, alias in ipairs(p.aliases or {}) do
                if key == normalized(alias) then return p end
            end
        end
    end
end
local function bossByUnit(d, unit)
    local guid = call("boss_guid", UnitGUID, unit)
    if plainString(guid) then
        local kind, id = guid:match("^(%a+)%-[^-]+%-[^-]+%-[^-]+%-[^-]+%-(%d+)%-")
        if kind == "Creature" or kind == "Vehicle" then return bossBy(d, "npcs", tonumber(id)) end
    end
end

local function bossMatch(d, pull)
    local zone = d.zone and R.bossInstance()
    if zone and zone ~= d.zone then return end
    local encounter = pull and pull.encounter
    local match = encounter and (bossBy(d, "encounters", encounter.id) or bossByName(d, encounter.name))
    if pull == R.pull then
        match = match or (pull and bossByUnit(d, "boss1")) or bossByUnit(d, "target")
            or (pull and bossByName(d, call("boss_name", UnitName, "boss1")))
            or (call("boss_player", UnitIsPlayer, "target") ~= true
                and bossByName(d, call("boss_name", UnitName, "target")))
        if pull and match then pull.named, pull.boss = match.label, true end
    end
    return match or bossByName(d, pull and pull.named)
end

function R.profile(d, s)
    local want = (s or settings()).profile
    local generic
    for _, p in ipairs(d.profiles) do
        if p.generic then generic = p end
        if want ~= "auto" and want ~= "boss" and (want == keyOf(p) or want == p.label:lower()) then
            return p, "chosen"
        end
    end
    if not R.pull and call("preview_target", UnitExists, "target") == true
        and call("preview_attack", UnitCanAttack, "player", "target") == true
        and not call("preview_dead", UnitIsDead, "target") then
        local named = bossMatch(d, nil)
        if named then return named, "target" end
        if want == "boss" or isBoss() then return generic, "target" end
        if d.reserve then
            for _, p in ipairs(d.profiles) do
                if p.kind == "pack" and p.max == 1 then return p, "target" end
            end
        end
    end
    local pull = R.pull or R.last
    local n = pull and pull.attackers or nil
    local ended = pull and pull.bossProfile
    local named = not ended and (pull or want == "boss") and bossMatch(d, pull)
    if want == "boss" then return named or generic, "chosen" end
    if (named or (pull and pull.boss and not ended)) and (not n or n <= 1) then return named or generic, "boss" end
    if R.pull and (not n or n == 0) and call("target", UnitExists, "target") and hasTarget() then
        for _, p in ipairs(d.profiles) do
            if p.kind == "pack" and p.max == 1 then return p, "inferred" end
        end
    end
    if n and n > 0 then
        for _, p in ipairs(d.profiles) do
            if p.kind == "pack" and n >= p.min and n <= p.max then return p, "auto" end
        end
    end
    -- A fallback supplies an order only. It cannot establish how many enemies joined the pull.
    if pull then
        for _, p in ipairs(d.profiles) do
            if p.kind == "pack" and p.max == 1 then return p, "default" end
        end
    end
    for _, p in ipairs(d.profiles) do if p.kind == "pack" and p.min <= 2 and p.max >= 2 then return p, "default" end end
    return d.profiles[1], "default"
end

L.seedPlates, L.engaged, L.isBoss, L.keyOf = seedPlates, engaged, isBoss, keyOf
L.bossMatch = bossMatch
