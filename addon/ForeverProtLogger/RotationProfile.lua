-- Pull size: the attackers counted from nameplates and threat, boss matching, the profile the panel follows,
-- and the seal for each pull size before a dungeon pull.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local secret, note, call, plainNumber, plainString = L.secret, L.note, L.call, L.plainNumber, L.plainString
local settings, hasTarget, targetGUID = L.settings, L.hasTarget, L.targetGUID
local FURY, CRUSADER = L.FURY, L.CRUSADER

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

local function onThreat(unit, key, ok, tanking, status)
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
local known, uncertain, party, loose, looseName, looseUnit, looseHealer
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

-- The party member who heals: the assigned role, else the only priest, because Chris groups with one. false when
-- neither names exactly one member. Kept for the pull; a member who joins in a fight is seen in the next one.
local function healerOf(p)
    if p.healer ~= nil then return p.healer end
    local n = call("raid", IsInRaid) == false and call("party_size", GetNumSubgroupMembers)
    local role, priest, roles, priests = nil, nil, 0, 0
    for i = 1, plainNumber(n) and n <= 4 and n or 0 do
        if call("healer_role", UnitGroupRolesAssigned, PARTY[i]) == "HEALER" then role, roles = PARTY[i], roles + 1 end
        local _, class = call("healer_class", UnitClass, PARTY[i])
        if class == "PRIEST" then priest, priests = PARTY[i], priests + 1 end
    end
    p.healer = roles == 1 and role or roles == 0 and priests == 1 and priest or false
    return p.healer
end
R.healerOf = healerOf

-- Whether an enemy with a plate is not on you: true, or nil when it is or the client hides it. No answer means that you
-- aren't on its threat list, as with an enemy that ran straight to someone else. In a dungeon the detailed threat
-- answer is hidden on nameplates. The simple status (0 and 1 not on you, 2 and 3 on you) seems to be readable there. On
-- another client it reads 3 for every enemy (EllesmereUI's notes), and then nothing counts as loose.
local function offYou(ok, tanking, unit)
    if ok and not secret(tanking) then return not tanking or nil end
    local status = call("plate_status", UnitThreatSituation, "player", unit)
    return plainNumber(status) and status < 2 or nil
end

-- The party member an enemy attacks, by the enemy's target or by the member's threat status, or nil.
local function victimOf(unit)
    for i = 1, party do
        if call("loose_victim", UnitIsUnit, TARGET_OF[unit], PARTY[i]) == true then return PARTY[i] end
        local status = call("party_status", UnitThreatSituation, PARTY[i], unit)
        if plainNumber(status) and status >= 2 then return PARTY[i] end
    end
end

-- An enemy with a plate, other than the target, that attacks a party member while the client says the
-- player is not tanking it. Judgement with Seal of Fury taunts it. Every reading can be hidden in a
-- dungeon; a hidden one counts nothing. In a dungeon only the healer's enemies count: 14 a visit against 69 on others,
-- of which one in six dies within 3 s (four visits, 14 to 18 December 2026).
local function straying(unit)
    if call("loose_target", UnitIsUnit, unit, "target") ~= false then return end
    if call("loose_combat", UnitAffectingCombat, unit) ~= true then return end
    local victim = victimOf(unit)
    if not victim then return end
    local healer = victim == healerOf(R.pull)
    if R.pull.instance and not healer then return end
    loose = loose + 1
    -- The healer's enemies have a mark of their own (Nameplates.lua).
    if healer then looseHealer = true else looseUnit = unit end
    local name = call("loose_name", UnitName, unit)
    if loose == 1 and plainString(name) then looseName = name end
end

-- What the simple threat status says in a dungeon, counted per nameplate for the PC: `loose` (not on you), `held` (on
-- you), `both` (on you and on a member at once, which shows that the status names nobody), `party` (on a member only),
-- `none` (no answer) and `hidden`. It settles whether the note above can be trusted there.
local ASK_EVERY = 2                  -- seconds between looks in a pull; a judgement that bounds the cost
local function askHolders(p, now)
    if not p.instance or now < (p.nextAsk or 0) then return end
    p.nextAsk = now + ASK_EVERY
    local seen = p.holders
    if not seen then
        seen = { loose = 0, held = 0, both = 0, party = 0, none = 0, hidden = 0 }
        p.holders = seen
    end
    for unit in pairs(R.plates) do
        local ok, mine = pcall(UnitThreatSituation, "player", unit)
        local answer = not ok and "none" or secret(mine) and "hidden" or type(mine) ~= "number" and "none"
            or mine >= 2 and "held" or "loose"
        seen[answer] = seen[answer] + 1
        for i = 1, party do
            local fine, theirs = pcall(UnitThreatSituation, PARTY[i], unit)
            if fine and plainNumber(theirs) and theirs >= 2 then
                local key = answer == "held" and "both" or "party"
                seen[key] = seen[key] + 1
                break
            end
        end
    end
end

local function observe(unit, source, alive)
    local kind = KIND[source]
    if not alive and call(kind.dead, UnitIsDead, unit) then return end
    -- The attacker count and party warning must describe the same threat reading.
    local ok, tanking, status = pcall(UnitDetailedThreatSituation, "player", unit)
    if party and source == "plate" and offYou(ok, tanking, unit) then straying(unit) end
    local active = onThreat(unit, kind.threat, ok, tanking, status)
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
    local id
    if source == "target" then id = targetGUID() else id = call(kind.guid, UnitGUID, unit) end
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

local function engaged(exists, alive)
    if not R.plate_events or R.plates_stale then
        R.plates_stale = nil
        seedPlates()
    end
    for id in pairs(byGUID) do byGUID[id] = nil end
    unitCount, known, uncertain = 0, false, false
    party = call("raid", IsInRaid) == false and call("party_size", GetNumSubgroupMembers)
    if not plainNumber(party) or party < 1 or party > 4 then party = nil end
    loose, looseName, looseUnit, looseHealer = 0, nil, nil, nil
    if party then askHolders(R.pull, GetTime()) end

    for unit in pairs(R.plates) do
        -- A plate event can supply the unit even when its existence check is hidden.
        if call("plates", UnitExists, unit) ~= false then observe(unit, "plate") end
    end
    if exists == nil then exists = call("target", UnitExists, "target") end
    if exists ~= false then observe("target", "target", alive) end
    if party then
        for i = 1, party do
            local unit = PARTY_TARGET[i]
            if call("party_target", UnitExists, unit) then observe(unit, "party_target") end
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
    R.pull.looseHealer = looseHealer
    R.pull.looseUnit = loose == 1 and looseUnit or nil          -- its nameplate, for the mark (Nameplates.lua)
    if loose > 0 then note("loose", looseName and "named" or "counted") end
    if count > 1 then R.pull.hadPack = true end
    if uncertain then note("count_source", "partial") end
    return known and count or nil
end

-- Dungeon bosses of level 40 to 63 by creature ID: the boss flag on Wowhead's WoW Forever zone pages plus
-- upcoming_dungeons.BOSS_NAMES and Blackmaw Hold's seven (config/dungeon_npcs.txt). Most of them are classed only
-- "elite", and boss1 exists only after the pull starts, so a targeted boss is found by its ID before the pull.
-- tests/test_rotation_display.py checks this list against the catalog.
local BOSS_NPCS = {}
for _, id in ipairs({
    1853, 2748, 4854, 4857, 5709, 5710, 5711, 5719, 5720, 5721, 5722, 6906, 6907, 6908, 6910, 7023, 7206, 7228, 7267,
    7271, 7272, 7273, 7274, 7275, 7291, 7795, 7796, 7797, 8127, 8580, 8923, 8929, 8983, 9017, 9018, 9024, 9025, 9027,
    9028, 9029, 9030, 9031, 9032, 9033, 9034, 9035, 9036, 9037, 9038, 9039, 9040, 9041, 9042, 9056, 9156, 9196, 9217,
    9218, 9219, 9236, 9237, 9319, 9437, 9438, 9439, 9441, 9442, 9443, 9476, 9537, 9543, 9568, 9596, 9718, 9736, 10080,
    10081, 10082, 10220, 10263, 10268, 10339, 10376, 10393, 10432, 10433, 10435, 10436, 10437, 10438, 10439, 10440,
    10502, 10503, 10504, 10505, 10506, 10507, 10508, 10516, 10584, 10596, 10808, 10809, 10811, 10901, 10997, 11032,
    11058, 11082, 11120, 11121, 11143, 11261, 11467, 11486, 11487, 11488, 11489, 11490, 11492, 11496, 11501, 11622,
    12201, 12203, 12225, 12236, 12237, 12258, 13280, 13282, 13596, 13601, 14308, 14324, 14325, 14327, 14349, 14506,
    16059, 16080, 247195, 247198, 247206, 247207, 247209, 247231, 247234, 255391, 255702, 255707,
    255997, 256236, 257016
}) do BOSS_NPCS[id] = true end

local function isBoss()
    if call("boss", UnitExists, "boss1") then return true end
    local class = call("boss", UnitClassification, "target")
    if class == "worldboss" then return true end
    if class ~= "elite" and class ~= "rareelite" then return false end
    local guid = L.targetGUID("boss_guid")
    if not plainString(guid) then return false end
    local kind, id = guid:match("^(%a+)%-[^-]+%-[^-]+%-[^-]+%-[^-]+%-(%d+)%-")
    return (kind == "Creature" or kind == "Vehicle") and BOSS_NPCS[tonumber(id)] == true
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
    local zone, kind = L.instance("boss_zone")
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
    local guid
    if unit == "target" then guid = L.targetGUID("boss_guid")
    else guid = call("boss_guid", UnitGUID, unit) end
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

-- A boss pull keeps the boss order up to this many enemies on you, then takes the 5+ order. The boss order holds
-- Consecration, which the order for 2-4 enemies leaves out: over eight recorded runs that makes 8.2 +/- 0.5% more threat
-- in boss pulls with adds at the same survival cost (research/whole_openers.py, 24 December 2026).
local BOSS_ORDER_MOST = 4

local function installedProfile(d, s)
    local want = (s or settings()).profile
    local generic
    for _, p in ipairs(d.profiles) do
        if p.generic then generic = p end
        if want ~= "auto" and want ~= "boss" and (want == keyOf(p) or want == p.label:lower()) then
            return p, "chosen"
        end
    end
    if not R.pull and hasTarget(true) then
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
    if (named or (pull and pull.boss and not ended)) and (not n or n <= BOSS_ORDER_MOST) then
        return named or generic, "boss"
    end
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

-- The profile that the panel follows and why, as "auto", "boss" and so on. Alone, and outdoors beside one priest, it is the solo
-- order for that pull size, where there is one (RotationSolo.lua), and R.solo is true. In a dungeon beside one priest it is the
-- installed profile with Consecration added for 2-4 enemies.
function R.profile(d, s)
    local profile, why = installedProfile(d, s)
    if R.soloPlay then profile = R.soloPlay.follow(profile, d) end
    R.solo = profile.solo == true
    return profile, why
end

-- Seals before a dungeon pull ------------------------------------------------------------------------------

-- Before a dungeon trash pull whose pull sizes the PC gave different seals (RotationData prepull_bands): the size
-- is unknown until the pull starts, so both seals are shown, each labelled with its sizes, and the player, who can
-- see the pack, picks. Returns {[seal] = label} or nil.
local SIZES = { { "1 attacker", "1" }, { "2-4 attackers", "2-4" }, { "5+ attackers", "5+" } }
local JOINED = { ["1,2-4"] = "1-4", ["2-4,5+"] = "2+", ["1,5+"] = "1,5+" }
local SPLIT = {}
function R.prepullSplit(d)
    local bands = d.prepull_bands
    if R.pull or type(bands) ~= "table" or not d.spells[CRUSADER] or not d.spells[FURY] then return nil end
    local inside, kind = call("prepull_instance", IsInInstance)
    if inside ~= true or kind == "none" then return nil end
    SPLIT[CRUSADER], SPLIT[FURY] = nil, nil
    for _, size in ipairs(SIZES) do
        local seal = bands[size[1]]
        if seal == CRUSADER or seal == FURY then
            SPLIT[seal] = SPLIT[seal] and (SPLIT[seal] .. "," .. size[2]) or size[2]
        end
    end
    if not SPLIT[CRUSADER] or not SPLIT[FURY] then return nil end
    SPLIT[CRUSADER] = JOINED[SPLIT[CRUSADER]] or SPLIT[CRUSADER]
    SPLIT[FURY] = JOINED[SPLIT[FURY]] or SPLIT[FURY]
    return SPLIT
end

-- The seal to put on between dungeon pulls, when the next pull's size isn't known yet: the PC's seal for 2-4 attackers,
-- or nil outside a dungeon. With the snapshot 321 table that is Crusader, which also covers 1 attacker and bosses:
-- 66 of the last 117 recorded dungeon pulls (23 December 2026). R.prepullSeals names every size's seal beside it.
function R.prepullSeal(d)
    local inside, kind = call("prepull_instance", IsInInstance)
    if inside ~= true or kind == "none" then return nil end
    local seal = d.prepull_bands and d.prepull_bands["2-4 attackers"] or d.prepull_seal or FURY
    return d.spells[seal] and seal or nil
end

-- The PC's seal for each kind of dungeon pull as text ("Crusader 1-4 and bosses, Fury 5+"), or nil outside a dungeon,
-- in a pull and when none takes Crusader. It names bosses because the game hides which target is one (30 of 30 reads
-- in Sunken Temple, 19 December 2026). Built once per installed table.
local sealsFor, sealsText
function R.prepullSeals(d)
    if R.pull or not d.spells[CRUSADER] or not d.spells[FURY] then return nil end
    local inside, kind = call("prepull_instance", IsInInstance)
    if inside ~= true or kind == "none" then return nil end
    if sealsFor == d then return sealsText end
    sealsFor, sealsText = d, nil
    local sizes, boss = { [CRUSADER] = {}, [FURY] = {} }, nil
    for _, size in ipairs(SIZES) do
        local list = sizes[d.prepull_bands and d.prepull_bands[size[1]] or d.prepull_seal or FURY]
        if list then list[#list + 1] = size[2] end
    end
    for _, p in ipairs(d.profiles) do
        if p.kind == "boss" and p.generic then boss = p.opening and p.opening.seal end
    end
    local parts = {}
    for _, seal in ipairs({ CRUSADER, FURY }) do
        local text = table.concat(sizes[seal], ",")
        text = #sizes[seal] == #SIZES and "trash" or JOINED[text] or text
        if boss == seal then text = text .. (text ~= "" and " and " or "") .. "bosses" end
        if text ~= "" then parts[#parts + 1] = (seal == CRUSADER and "Crusader " or "Fury ") .. text
        elseif seal == CRUSADER then return nil end
    end
    sealsText = table.concat(parts, ", ")
    return sealsText
end

L.seedPlates, L.engaged, L.isBoss, L.keyOf = seedPlates, engaged, isBoss, keyOf
L.bossMatch = bossMatch
