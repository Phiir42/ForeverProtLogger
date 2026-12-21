-- ForeverProtLogger: pull windows and threat samples.
-- The .toc loads it after the files above it. The module tables, constants and DB come from
-- ForeverProtLogger.lua through the addon's private table (ns.core).
local ADDON_NAME, ns = ...
local C = ns.core
local VERSION, SCHEMA_VERSION, U, API, Tip, Ev = C.VERSION, C.SCHEMA_VERSION, C.U, C.API, C.Tip, C.Ev
local Clock, Snap, Pulls, Autolog, Threat = C.Clock, C.Snap, C.Pulls, C.Autolog, C.Threat
local DB
C.onDB(function(db) DB = db end)

-- =========================================================================
-- Pull windows: combat start and end, which the combat log doesn't record
-- =========================================================================
Pulls.cur = nil
Pulls.cache = nil           -- helpful spell IDs from the last out-of-combat read
Pulls.cacheMine = nil       -- the ones of those the player cast
Pulls.session = 0           -- pulls stored since login
Pulls.inInstance = nil
Pulls.instanceName = nil
Pulls.instancePulls = 0

-- Helpful spell IDs on the player, the ones the player cast, and where each was
-- found (index and aura instance), or nil if any ID is secret (in combat).
function Pulls.readBuffs()
    local ids, mine, where = {}, {}, {}
    for i = 1, 40 do
        local ok, a = pcall(API.GetAura, "player", i, "HELPFUL")
        if not ok then return nil end                    -- unreadable (a secret record): use the cache
        if type(a) == "table" then
            local id = a.spellID
            if U.isSecret(id) then return nil end
            if type(id) == "number" then
                ids[#ids + 1] = id
                if U.clean(a.sourceUnit) == "player" then mine[#mine + 1] = id end
                if not where[id] then
                    where[id] = { index = i, instance = (not U.isSecret(a.auraInstanceID)) and a.auraInstanceID or nil,
                                  name = U.text(a.name) }
                end
            end
        end
    end
    table.sort(ids)
    table.sort(mine)
    return ids, mine, where
end

-- The first time a buff ID is seen out of combat, its name, rank, description and
-- tooltip go to DB.buff_info, so pulls store IDs only.
function Pulls.learnBuffs(where)
    if type(DB.buff_info) ~= "table" then return end
    for id, at in pairs(where) do
        if DB.buff_info[id] == nil then
            local si = U.get("C_Spell.GetSpellInfo", id)                          -- confirmed
            local lines = Tip.get("aura", { unit = "player", index = at.index, filter = "HELPFUL",
                                            instance = at.instance })
            DB.buff_info[id] = { name = (type(si) == "table" and U.text(si.name)) or at.name,
                                 rank = U.text(U.get("C_Spell.GetSpellSubtext", id)),
                                 desc = U.text(U.get("C_Spell.GetSpellDescription", id)),
                                 tooltip = Snap.stableLines(lines), first = date("%Y-%m-%d %H:%M:%S") }
        end
    end
end

function Pulls.cacheBuffs()
    if Pulls.cur or Snap.inCombat() then return end
    local sp = U.get("GetSpellBonusDamage", 2)       -- Holy school, confirmed out of combat
    if type(sp) == "number" then Pulls.cachedSP, Pulls.cachedSPTime = sp, GetTime() end
    local ids, mine, where = Pulls.readBuffs()
    if ids then
        Pulls.cache, Pulls.cacheMine, Pulls.cacheTime = ids, mine, GetTime()
        local ok, err = pcall(Pulls.learnBuffs, where)
        if not ok then U.error("buff info", err) end
    end
end

-- A target can change while nameplates and threat are unavailable. Only a readable
-- creature GUID can join the localized type to a particular enemy in the native log.
local function observeCreature(p)
    if not p or type(_G.UnitCreatureType) ~= "function" then return end
    local guid = U.get("UnitGUID", "target")
    if type(guid) ~= "string" or not (guid:match("^Creature%-") or guid:match("^Vehicle%-")) then return end
    local kind = U.get("UnitCreatureType", "target")
    if type(kind) ~= "string" or kind == "" or kind:sub(1, 1) == "<" or #kind > 64 then return end
    local types = p.creature_types
    if not types then types = {}; p.creature_types = types end
    if types[guid] ~= nil then
        if types[guid] ~= kind then types[guid] = false end
        return
    end
    -- Storage limits by judgement. Never discard a conflict to make room for a new target.
    if Pulls.typeCount >= 40 then p.creature_types_capped = true; return end
    Pulls.typeCount = Pulls.typeCount + 1
    types[guid] = kind
end

function Pulls.start()
    local now, clock, err = Clock.now()
    local p = { schema_version = SCHEMA_VERSION, addon_version = VERSION, start = U.round(now, 3), clock = clock,
                clock_err = err and U.round(err, 3) or nil,
                date = date("%Y-%m-%d %H:%M:%S"), level = U.get("UnitLevel", "player"),
                zone = U.text(U.get("GetRealZoneText")), subzone = U.text(U.get("GetSubZoneText")), died = false }
    local okI, _, inst = U.pcallRaw("IsInInstance")
    if okI and U.isSecret(inst[1]) then
        p.in_instance = Pulls.inInstance or false              -- unreadable: the last known state
    else
        p.in_instance = okI and U.truthy(inst[1]) or false
    end
    if p.in_instance then p.instance = Snap.instanceInfo() end
    local logging, loggingRaw = Autolog.read()                 -- read: confirmed on Forever 2026-12-08
    p.logging = logging                                        -- left out when the answer is unusable
    if logging == false then
        DB.autolog_owned = false
        if DB.settings.autolog == true then Autolog.deferred = true end
    end
    if p.logging then
        p.advanced = Autolog.cvar()
        Autolog.checkAdvanced()
    end
    local sp = U.get("GetSpellBonusDamage", 2)       -- readability at combat entry needs a live check
    if type(sp) == "number" then
        p.holy_sp, p.holy_sp_source = sp, "live"
    elseif Pulls.cachedSPTime then
        p.holy_sp, p.holy_sp_source = Pulls.cachedSP, "cache"
        p.holy_sp_age_s = U.round(GetTime() - Pulls.cachedSPTime, 3)
    end
    local ids, mine = Pulls.readBuffs()
    if ids then
        p.buffs, p.buffs_mine, p.buffs_source = ids, mine, "live"
    else
        p.buffs, p.buffs_mine, p.buffs_source = {}, {}, Pulls.cache and "cache" or "unknown"
        if Pulls.cacheTime then p.buffs_age_s = U.round(GetTime() - Pulls.cacheTime, 3) end
        for i, id in ipairs(Pulls.cache or {}) do p.buffs[i] = id end
        for i, id in ipairs(Pulls.cacheMine or {}) do p.buffs_mine[i] = id end
    end
    if U.get("UnitExists", "target") == true then
        p.target = { name = U.text(U.get("UnitName", "target")), level = U.get("UnitLevel", "target") }
    end
    Pulls.cur, Pulls.curUp = p, GetTime()
    Pulls.typeCount = 0
    observeCreature(p)
    Pulls.token = (Pulls.token or 0) + 1
    local token = Pulls.token
    U.after(2, function()
        if Pulls.cur and Pulls.token == token then Pulls.diag(Pulls.cur, loggingRaw) end
    end, "pull diagnostics")
    local okT, errT = pcall(Threat.begin, p)
    if not okT then U.error("threat samples", errT) end
end

function Pulls.stop()
    local p = Pulls.cur
    if not p then return end
    Pulls.cur = nil
    local now = Clock.now()
    p.stop = U.round(now, 3)
    p.duration = U.round(GetTime() - (Pulls.curUp or GetTime()), 3)
    local okT, errT = pcall(Threat.finish, p)
    if not okT then U.error("threat samples", errT) end
    p.id = DB.next_id.pull
    DB.next_id.pull = p.id + 1
    DB.pulls[#DB.pulls + 1] = p
    Pulls.trim()
    Pulls.session = Pulls.session + 1
    Pulls.lastStopUp = GetTime()
    if p.in_instance then Pulls.instancePulls = Pulls.instancePulls + 1 end
    if DB.debug then U.dbg(Pulls.describe(p)) end     -- the description is built only for debug output
    local session = Pulls.session
    U.after(0.5, function()
        if Pulls.session == session then Pulls.meter(p) end      -- no later pull ended in between
    end, "damage meter")
end

-- The built-in damage meter's totals for the fight that just ended: a fallback for pulls without a
-- combat log. Observed on Forever 2026-12-10: its amounts are secret in combat and plain out of it.
Pulls.METERS = { damage_done = "DamageDone", damage_taken = "DamageTaken", healing_done = "HealingDone",
                 absorbs = "Absorbs" }
function Pulls.meter(p)
    local dm, enums = _G.C_DamageMeter, _G.Enum
    if type(dm) ~= "table" or type(dm.GetCombatSessionFromType) ~= "function" or type(enums) ~= "table"
        or type(enums.DamageMeterSessionType) ~= "table" or type(enums.DamageMeterType) ~= "table" then return end
    local current = enums.DamageMeterSessionType.Current
    if current == nil or Snap.inCombat() then return end
    local me = UnitName("player")
    local read, guid = pcall(UnitGUID, "player")
    if not read then guid = nil end
    local out = {}
    local want = tonumber(p.duration)
    for key, meter in pairs(Pulls.METERS) do
        local mt = enums.DamageMeterType[meter]
        local ok, session = pcall(dm.GetCombatSessionFromType, current, mt)
        if mt ~= nil and ok and type(session) == "table" and not U.isSecret(session) then
            local row = {}
            if not U.isSecret(session.totalAmount) then row.total = session.totalAmount end
            if not U.isSecret(session.durationSeconds) then out.seconds = session.durationSeconds end
            local sources = session.combatSources
            if type(sources) == "table" and not U.isSecret(sources) then
                for _, src in ipairs(sources) do
                    if type(src) == "table" and not U.isSecret(src.name) and not U.isSecret(src.isLocalPlayer)
                        and (src.isLocalPlayer == true or src.name == me or (guid and src.sourceGUID == guid)) then
                        local amount = src.totalAmount
                        if amount == nil then amount = src.amount end
                        if not U.isSecret(amount) then row.mine = amount end
                        break
                    end
                end
            end
            if next(row) then out[key] = row end
        end
    end
    -- The current session must be this pull: the meter's fight length within 3 s of the pull's.
    if want and type(out.seconds) == "number" and math.abs(out.seconds - want) > 3 then return end
    if next(out) then p.meter = out end
end

function Pulls.trim()
    local keep = tonumber(DB.settings.keep_pulls) or 300
    while #DB.pulls > keep do table.remove(DB.pulls, 1) end
    local keepT = tonumber(DB.settings.keep_threat_pulls) or 100
    for i = 1, #DB.pulls - keepT do
        if type(DB.pulls[i]) == "table" then DB.pulls[i].threat = nil end
    end
    -- Saves written before 0.5.123 hold a mana recorder trace (mana_probe) in each pull; nothing reads it.
    for i = 1, #DB.pulls do
        if type(DB.pulls[i]) == "table" then DB.pulls[i].mana_probe = nil end
    end
end

-- What can be read 2 s into a pull.  Decides whether in-combat sampling (threat,
-- mana) is possible later; the threat values are kept as a diagnostic only.
-- C_RestrictedActions.IsAddOnRestrictionActive(type) and GetAddOnRestrictionState(type) need
-- a type: called bare they raise "Usage: ...(type)" (confirmed on Forever 2026-12-09).  The
-- types are read from the one Enum table whose name contains "Restrict" or, of several, the
-- one of them whose name ends in "Type" (a "...State" table may sit beside it) (assumed: none
-- seen yet; /fpl probe lists the candidates).  No single such table: the check is left out.
function Pulls.restrictionTypes()
    if Pulls.rtypes ~= nil then return Pulls.rtypes or nil end
    Pulls.rtypes = false
    if type(Enum) ~= "table" then return nil end
    local all, typed = {}, {}
    for k, v in pairs(Enum) do
        if type(k) == "string" and k:find("Restrict") and type(v) == "table" then
            all[#all + 1] = { name = k, values = v }
            if k:find("Type$") then typed[#typed + 1] = all[#all] end
        end
    end
    local found = (#all == 1 and all[1]) or (#typed == 1 and typed[1]) or nil
    Pulls.rtypes = found or false
    return found
end

-- loggingAtStart: LoggingCombat()'s answer at the start, as Autolog.read() cleaned it.
function Pulls.diag(p, loggingAtStart)
    local d = { secrets = {} }
    local okH, _, hp = U.pcallRaw("UnitHealth", "player")
    if okH then d.secrets.health = U.isSecret(hp[1]) else d.secrets.health = "n/a" end
    local okP, _, mp = U.pcallRaw("UnitPower", "player", 0)
    if okP then d.secrets.power = U.isSecret(mp[1]) else d.secrets.power = "n/a" end
    local okA, nA, a = U.pcallRaw("C_UnitAuras.GetAuraDataByIndex", "player", 1, "HELPFUL")
    if not okA then
        d.secrets.aura = "error: " .. tostring(U.clean(a[1])):sub(1, 120)
    elseif U.isSecret(a[1]) then
        d.secrets.aura = "secret record"
    elseif type(a[1]) == "table" then
        local okS, sec = pcall(function() return U.isSecret(a[1].spellId) end)
        if okS then d.secrets.aura = sec else d.secrets.aura = "error" end
    else
        d.secrets.aura = (nA == 0 or a[1] == nil) and "nil" or type(a[1])
    end
    if U.get("UnitExists", "target") == true then
        local okT, nT, th = U.pcallRaw("UnitDetailedThreatSituation", "player", "target")
        if okT and nT == 0 then
            d.secrets.threat = "no values"
        elseif okT then
            local any = false
            for i = 1, nT do if U.isSecret(th[i]) then any = true end end
            d.secrets.threat = any
            d.threat = U.pack(unpack(th, 1, nT))
        else
            d.secrets.threat, d.threat = "n/a", "<error>"
        end
    else
        d.secrets.threat = "no target"
    end
    local okR, rt = pcall(Pulls.restrictionTypes)
    if okR and rt then
        local r = { enum = rt.name }
        for name, v in pairs(rt.values) do
            if type(name) == "string" and type(v) == "number" then
                r[name] = { active = U.raw("C_RestrictedActions.IsAddOnRestrictionActive", v),
                            state = U.raw("C_RestrictedActions.GetAddOnRestrictionState", v) }
            end
        end
        d.restricted = r
    end
    local _, loggingNow = Autolog.read()
    d.logging = { start = loggingAtStart, at_2s = loggingNow }
    p.diag = d
    Ev.addSample("threat", "2 s into a pull: " .. U.json(d))
end

function Pulls.describe(p)
    local where = (type(p.instance) == "table" and p.instance.name) or p.zone or "?"
    local sub = (type(p.subzone) == "string" and p.subzone ~= "") and (" / " .. p.subzone) or ""
    local vs = (type(p.target) == "table" and p.target.name) and ("  vs " .. tostring(p.target.name)) or ""
    return string.format("#%s %s  %.1f s  %s%s%s  buffs %d%s%s", tostring(p.id), tostring(p.date or "?"):sub(6, 16),
        tonumber(p.duration) or 0, tostring(where), sub, vs, type(p.buffs) == "table" and #p.buffs or 0,
        p.logging and "  logged" or "", p.died and "  died" or "")
end

-- Reminder when leaving an instance where pulls were recorded.
function Pulls.zoneCheck()
    local okI, _, r = U.pcallRaw("IsInInstance")
    if not okI or U.isSecret(r[1]) then return end            -- unreadable: keep the last state
    local inInst = U.truthy(r[1])
    if Pulls.inInstance and not inInst and Pulls.instancePulls > 0 then
        U.dbg(string.format("%d pull(s) recorded in %s, %d not yet on disk. %s", Pulls.instancePulls,
            Pulls.instanceName or "the instance", math.min(Pulls.session, #DB.pulls), U.diskNote("them")))
        Pulls.instancePulls = 0
    end
    if inInst and not Pulls.inInstance then
        Pulls.instancePulls = 0
        local info = Snap.instanceInfo()
        Pulls.instanceName = info and info.name or nil
    end
    Pulls.inInstance = inInst
end

Ev.on("PLAYER_REGEN_DISABLED", function() Pulls.start() end)
Ev.on("PLAYER_REGEN_ENABLED", function() Pulls.stop() end)
Ev.on("PLAYER_DEAD", function()
    if Pulls.cur then
        Pulls.cur.died = true
    elseif Pulls.lastStopUp and GetTime() - Pulls.lastStopUp < 3 then
        local last = DB.pulls[#DB.pulls]
        if last then last.died = true end
    end
end)
Ev.on("UNIT_AURA", function(_, unit)
    if not Pulls.cur and not U.isSecret(unit) and unit == "player" then
        U.debounce("buffcache", 0.5, Pulls.cacheBuffs)
    end
end)
Ev.on("PLAYER_EQUIPMENT_CHANGED", function()
    Pulls.cachedSP, Pulls.cachedSPTime = nil, nil
    U.debounce("buffcache", 0.5, Pulls.cacheBuffs)
end)
Ev.on("PLAYER_ENTERING_WORLD", function()
    Pulls.cache, Pulls.cacheMine, Pulls.cacheTime = nil, nil, nil
    Pulls.cachedSP, Pulls.cachedSPTime = nil, nil
    U.after(1, Pulls.cacheBuffs, "buff cache")
end)

-- =========================================================================
-- Threat samples
-- =========================================================================
-- UnitDetailedThreatSituation(player, target) through each pull, stored only when it
-- changes, so the companion script can line threat up with the combat log (design doc,
-- "Threat samples").  Seen plain once per pull, 2 s in, in all 18 Zul'Farrak pulls
-- (confirmed on Forever 2026-12-09); read repeatedly through a pull: assumed.
-- UNIT_THREAT_LIST_UPDATE fired 97 times in the 0.2.0 session (when: assumed); its
-- argument is never read.  UnitGUID("target") in combat: assumed (stored as "<secret>"
-- if hidden).
Threat.MIN_GAP = 0.1         -- seconds between reads
Threat.TICK = 1.0            -- and a read at least this often
Threat.MAX_TARGETS = 200     -- target markers per pull

-- At most 2 decimals, trailing zeros dropped: 1099, 196.15, 0.
function Threat.num(x)
    if type(x) ~= "number" then return "?" end
    if x ~= x then return "nan" end
    if x == math.huge or x == -math.huge then return x > 0 and "inf" or "-inf" end
    local s = string.format("%.2f", x)
    s = (s:gsub("0+$", ""))
    s = (s:gsub("%.$", ""))
    if s == "-0" then s = "0" end
    return s
end

-- One of the five returns as text; the caller has checked it isn't hidden.
function Threat.field(v)
    if v == nil then return "nil" end
    if type(v) == "boolean" then return v and "1" or "0" end
    if type(v) == "number" then return Threat.num(v) end
    return "?"
end

-- Records the target for a new serial: time, GUID ("<secret>" if hidden, "-" with no
-- target) and level ("-" if none or hidden).
function Threat.markTarget(c)
    if #c.targets >= Threat.MAX_TARGETS then
        c.stop = c.stop or "cap"
        return
    end
    local guid, level = "-", "-"
    if U.get("UnitExists", "target") == true then
        local g = U.get("UnitGUID", "target")
        if type(g) == "string" and g ~= "" then guid = (g:gsub("[%s;]", "_")) end
        local l = U.get("UnitLevel", "target")
        if type(l) == "number" then level = Threat.num(l) end
    end
    c.targets[#c.targets + 1] = string.format("%d %.3f %s %s", c.serial, GetTime() - c.up0, guid, level)
end

function Threat.live(c)
    return c ~= nil and c == Threat.cur and not c.stop and Pulls.cur ~= nil and Pulls.token == c.token
end

-- One read.  Every return is tested before it is compared or formatted: a hidden one
-- ends the sampling for this pull, as does an error from the call.
function Threat.read(c)
    if not Threat.live(c) then return end
    if not DB.settings.threat then c.stop = "off"; return end
    local now = GetTime()
    c.lastRead = now
    c.reads = c.reads + 1
    local rec, numericValue, tanking, positive
    if U.get("UnitExists", "target") == true then
        local ok, n, r = U.pcallRaw("UnitDetailedThreatSituation", "player", "target")
        if not ok then
            c.stop = "error: " .. tostring(U.clean(r[1])):sub(1, 120)
            return
        end
        for i = 1, n do
            if U.isSecret(r[i]) then c.stop = "secret"; return end
        end
        -- Most reads repeat the last result. Compare the plain fields before formatting them.
        local prev = c.lastRaw
        if prev and c.lastSerial == c.serial and prev[1] == r[1] and prev[2] == r[2]
           and prev[3] == r[3] and prev[4] == r[4] and prev[5] == r[5] then return end
        c.lastRaw, c.lastSerial = r, c.serial
        numericValue = type(r[5]) == "number" and r[5] >= 0 and r[5] < math.huge
        if numericValue and type(r[1]) == "boolean" then
            tanking, positive = r[1], r[5] > 0
        end
        local parts, any = {}, false
        for i = 1, 5 do
            if r[i] ~= nil then any = true end
            parts[i] = Threat.field(r[i])
        end
        if n > 0 and any then rec = table.concat(parts, " ") end
    else
        c.lastRaw = nil
    end
    local key = (rec or "-") .. " " .. c.serial
    if key == c.lastKey then return end
    if c.stored >= (tonumber(DB.settings.threat_max_samples) or 600) then c.stop = "cap"; return end
    if numericValue then c.valueSamples = c.valueSamples + 1 end
    if c.tankingSerial == c.serial and c.tanking == true and tanking == false then
        c.aggroLosses = c.aggroLosses + 1
        if not (c.positiveThreat and positive) then c.zeroThreatLosses = c.zeroThreatLosses + 1 end
    end
    c.tankingSerial, c.tanking, c.positiveThreat = c.serial, tanking, positive
    c.lastKey = key
    c.stored = c.stored + 1
    c.buf[#c.buf + 1] = string.format("%.3f %s", now - c.up0, key)
end

-- A read now, or at the end of the 0.1 s gap after the last one (one pending at most).
function Threat.request()
    local c = Threat.cur
    if not Threat.live(c) or c.pending then return end
    local wait = c.lastRead and (c.lastRead + Threat.MIN_GAP - GetTime()) or 0
    if wait <= 0 then Threat.read(c); return end
    c.pending = true
    U.after(wait, function()
        c.pending = false
        Threat.read(c)
    end, "threat samples")
end

function Threat.tick(c)
    U.after(Threat.TICK, function()
        if not Threat.live(c) then return end
        Threat.request()
        Threat.tick(c)
    end, "threat samples")
end

-- Independent of target sampling and the rotation display. One scan per second is a
-- recording cost judgement. Up to 40 plates as in RotationProfile, plus direct tokens.
local actors = { "player", "party1", "party2", "party3", "party4" }
local enemies = { "target", "focus", "mouseover", "party1target", "party2target", "party3target", "party4target" }
for i = 1, 40 do enemies[#enemies + 1] = "nameplate" .. i end

local function identity(unit, out)
    local ok, id = pcall(UnitGUID, unit)
    if ok and type(id) == "string" and not U.isSecret(id) and id ~= "" then return id end
    if not ok or (type(id) ~= "nil" and U.isSecret(id)) then out.unknown_ids = out.unknown_ids + 1 end
end

local function indexOf(s, id)
    if not s.index[id] then
        -- Bound dictionary growth even with repeated party replacements.
        if #s.ids >= 256 then s.out.stop = "identities"; return nil end
        s.ids[#s.ids + 1] = id
        s.index[id] = #s.ids
    end
    return s.index[id]
end

local function number(v)
    if type(v) == "number" and v >= 0 and v < math.huge then return v end
end

-- Protect the API read and all three secret checks with one pcall per pair.
local function readPair(actor, unit)
    local tank, rank, _, _, amount = UnitDetailedThreatSituation(actor, unit)
    local hidden = false
    if issecretvalue then
        if issecretvalue(tank) then tank, hidden = nil, true end
        if issecretvalue(rank) then rank, hidden = nil, true end
        if issecretvalue(amount) then amount, hidden = nil, true end
    end
    if type(tank) == "boolean" then tank = tank and 1 or 0 else tank = nil end
    return tank, number(rank), number(amount), hidden
end

local function observePackUnit(s, unit, id)
    local ok, dead = pcall(UnitIsDead, unit)
    if ok and not U.isSecret(dead) and dead then return end
    local previous = s.active[id]
    local changed, engaged = not previous, false
    local raw = s.raw
    for i, actor in ipairs(actors) do
        local who = s.members[i]
        local tank, status, value
        if who then
            local success, t, rank, amount, hidden = pcall(readPair, actor, unit)
            if success then
                tank, status, value = t, rank, amount
                if hidden then s.out.hidden = s.out.hidden + 1 end
            else
                s.out.errors = s.out.errors + 1
            end
            -- A false tank flag alone doesn't establish a threat list entry.
            if tank == 1 or status or value then engaged = true end
        end
        local k = (i - 1) * 4
        raw[k+1], raw[k+2], raw[k+3], raw[k+4] = who, tank, status, value
    end
    if not engaged then return end
    s.seen[id] = s.out.scans
    if previous then
        for i = 1, 20 do
            if previous[i] ~= raw[i] then changed = true; break end
        end
    end
    if not changed then return end
    local mob = indexOf(s, id)
    if not mob then return end
    local parts = s.parts
    parts[1], parts[2] = s.time, mob
    local n = 2
    for k = 0, 16, 4 do
        if raw[k+1] then
            parts[n+1], parts[n+2] = raw[k+1], raw[k+2] or "?"
            parts[n+3], parts[n+4] = raw[k+3] or "?", raw[k+4] or "?"
            n = n + 4
        end
    end
    s.active[id], s.raw = raw, previous or {}
    s.append(table.concat(parts, " ", 1, n))
end

function Threat.beginPack(c)
    local out = { v = 1, scans = 0, stored = 0, errors = 0, hidden = 0, unknown_ids = 0, last = 0 }
    local s = { out = out, ids = {}, index = {}, active = {}, seen = {}, members = {}, parts = {}, raw = {}, rows = {} }
    c.pack = s
    local limit = math.min(600, tonumber(DB.settings.threat_max_samples) or 600)
    function s.append(row)
        if out.stored >= limit then out.stop = "cap"; return end
        out.stored = out.stored + 1
        s.rows[out.stored] = row
    end
    local function scan()
        if out.stop or Threat.cur ~= c or Pulls.cur ~= c.pull then return end
        if not DB.settings.threat then out.stop = "off"; return end
        out.scans, out.last = out.scans + 1, U.round(GetTime() - c.up0, 3)
        s.time = tostring(out.last)
        for i, unit in ipairs(actors) do
            local id = identity(unit, out)
            s.members[i] = id and indexOf(s, id)
            if i == 1 and id then out.player = s.members[i] end
            if out.stop then return end
        end
        for _, unit in ipairs(enemies) do
            local id = identity(unit, out)
            if id and s.seen[id] ~= out.scans then observePackUnit(s, unit, id) end
            if out.stop then return end
        end
        for id in pairs(s.active) do
            if s.seen[id] ~= out.scans then
                s.append(s.time .. " " .. s.index[id])
                s.active[id] = nil
                if out.stop then return end
            end
        end
        U.after(Threat.TICK, scan, "pack threat")
    end
    scan()
end

function Threat.begin(p)
    Threat.cur = nil
    if not (DB.settings.threat and p and Pulls.cur == p) then return end
    local c = { pull = p, token = Pulls.token, up0 = Pulls.curUp or GetTime(), buf = {}, targets = {},
                reads = 0, stored = 0, serial = 0, valueSamples = 0, aggroLosses = 0, zeroThreatLosses = 0 }
    Threat.cur = c
    Threat.markTarget(c)
    Threat.read(c)
    Threat.tick(c)
    local ok, err = pcall(Threat.beginPack, c)
    if not ok then U.error("pack threat", err) end
end

-- Called from Pulls.stop: the record goes on the pull.
function Threat.finish(p)
    local c = Threat.cur
    Threat.cur = nil
    if not c or c.pull ~= p then return end
    p.threat = { v = 1, reads = c.reads, stored = c.stored, stop = c.stop,
                 value_samples = c.valueSamples, aggro_losses = c.aggroLosses, zero_threat_losses = c.zeroThreatLosses,
                 samples = table.concat(c.buf, ";"), targets = table.concat(c.targets, ";") }
    local s = c.pack
    if s then
        s.out.ids, s.out.samples = table.concat(s.ids, " "), table.concat(s.rows, ";")
        p.threat.pack = s.out
    end
end

Ev.on("UNIT_THREAT_LIST_UPDATE", function() Threat.request() end)
Ev.on("PLAYER_TARGET_CHANGED", function()
    observeCreature(Pulls.cur)
    local c = Threat.cur
    if not Threat.live(c) then return end
    c.serial = c.serial + 1
    Threat.markTarget(c)
    Threat.request()
end)

-- 25780 is Righteous Fury in the Forever spellbook and the recorded pull buffs.
function Threat.furyAtStart(p)
    if type(p.buffs) ~= "table" or p.buffs_source == "unknown" then return "unknown" end
    local source = p.buffs_source == "cache" and " (cached)" or ""
    if p.buffs_source == "cache" and type(p.buffs_age_s) == "number" then
        source = string.format(" (cached %.1f s before pull)", p.buffs_age_s)
    end
    for _, id in ipairs(p.buffs) do if id == 25780 then return "on" .. source end end
    if p.buffs_source == "live" or (p.buffs_source == "cache" and (#p.buffs > 0 or p.buffs_age_s)) then
        return "off" .. source
    end
    return "unknown"
end

local function lossText(total, zero)
    if zero == nil then return string.format("tanking flag losses (legacy): %d", total) end
    return string.format("target aggro losses: %d, uncertain with zero threat: %d", total - zero, zero)
end

-- Both commands report a stopped sampler immediately, even if combat is still under way.
function Threat.describe()
    local text = "threat samples: " .. (DB.settings.threat and "on" or "off")
    local c = Threat.cur
    if c then
        return text .. string.format(", this pull: %d numeric samples, %s, Righteous Fury at start: %s%s",
            c.valueSamples, lossText(c.aggroLosses, c.zeroThreatLosses), Threat.furyAtStart(c.pull),
            c.stop and (" (stopped: " .. c.stop .. ")") or "")
    end
    local last
    for i = #DB.pulls, 1, -1 do
        local p = DB.pulls[i]
        if type(p) == "table" and type(p.threat) == "table" then last = p; break end
    end
    if last then
        local t = last.threat
        text = text .. string.format("; pull #%s: %s samples from %s reads%s", tostring(last.id), tostring(t.stored),
            tostring(t.reads), t.stop and (" (stopped: " .. tostring(t.stop) .. ")") or "")
        if t.value_samples ~= nil then
            text = text .. string.format(", %d numeric samples, %s", t.value_samples, lossText(t.aggro_losses, t.zero_threat_losses))
        end
        text = text .. "; Righteous Fury at start: " .. Threat.furyAtStart(last)
    else
        text = text .. "; no pull with samples yet"
    end
    return text
end

