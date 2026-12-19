-- ForeverProtLogger: events, login and the clock.
-- The .toc loads it after the files above it. The module tables, constants and DB come from
-- ForeverProtLogger.lua through the addon's private table (ns.core).
local ADDON_NAME, ns = ...
ADDON_NAME = ADDON_NAME or "ForeverProtLogger"
local C = ns.core
local VERSION, SCHEMA_VERSION, U, Ev, Clock, Autolog = C.VERSION, C.SCHEMA_VERSION, C.U, C.Ev, C.Clock, C.Autolog
local buildAPI = C.buildAPI
local DB
C.onDB(function(db) DB = db end)

-- =========================================================================
-- Events
-- =========================================================================
Ev.frame = CreateFrame("Frame", ADDON_NAME .. "Frame")
Ev.frame:RegisterEvent("PLAYER_LOGIN")
Ev.frame:RegisterEvent("ADDON_LOADED")
Ev.handlers, Ev.ok, Ev.count = {}, {}, {}
Ev.samples = { nameplate = {}, spellcast = {}, power = {}, threat = {} }
Ev.SAMPLE_CAP = 8

-- Counted for the probe's event table.  All registered OK in probe 0.1.3
-- (2026-12-08); BANKFRAME_CLOSED, which that probe didn't try, did in 0.2.0 (2026-12-09).
-- COMBAT_LOG_EVENT_UNFILTERED is never registered here: it is protected on this
-- client (ADDON_ACTION_FORBIDDEN, 2026-12-08, v0.1.0); only /fpl probe cleu tries it.
Ev.PROBE_EVENTS = {
    "PLAYER_LEVEL_UP", "PLAYER_EQUIPMENT_CHANGED", "CHARACTER_POINTS_CHANGED",
    "SPELLS_CHANGED", "LEARNED_SPELL_IN_SKILL_LINE", "PLAYER_TALENT_UPDATE",
    "COMBAT_RATING_UPDATE", "UNIT_STATS", "PLAYER_LEVEL_CHANGED", "SKILL_LINES_CHANGED",
    "ACTIVE_TALENT_GROUP_CHANGED", "TRAIT_CONFIG_UPDATED",
    "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_DEAD",
    "UNIT_SPELLCAST_SUCCEEDED",
    "UNIT_POWER_UPDATE", "UNIT_POWER_FREQUENT", "UNIT_MAXPOWER", "UNIT_AURA",
    "UNIT_INVENTORY_CHANGED", "BAG_UPDATE_DELAYED", "BANKFRAME_OPENED", "BANKFRAME_CLOSED",
    "NAME_PLATE_UNIT_ADDED", "NAME_PLATE_UNIT_REMOVED", "UPDATE_MOUSEOVER_UNIT",
    "PLAYER_TARGET_CHANGED", "PLAYER_FOCUS_CHANGED",
    "UNIT_THREAT_LIST_UPDATE", "UNIT_THREAT_SITUATION_UPDATE",
    "ZONE_CHANGED_NEW_AREA", "PLAYER_ENTERING_WORLD", "UPDATE_INSTANCE_INFO",
}

-- Events with a handler that are registered only on request, never at login.
Ev.ON_DEMAND = { COMBAT_LOG_EVENT_UNFILTERED = true }
-- Events whose only use is the probe's samples and counts: registered in debug mode only, since some fire many
-- times a second (every unit's power, every nameplate). The probe's event table lists them after /fpl debug on.
Ev.DEBUG_ONLY = { UNIT_POWER_UPDATE = true, UNIT_POWER_FREQUENT = true, NAME_PLATE_UNIT_ADDED = true,
                  UNIT_SPELLCAST_SUCCEEDED = true }

-- The probe's events: in debug mode the counted ones and the sample handlers; out of it, none of them.
function Ev.registerDebug()
    if not DB or not DB.debug then return end
    for event in pairs(Ev.DEBUG_ONLY) do Ev.register(event) end
    for _, event in ipairs(Ev.PROBE_EVENTS) do Ev.register(event) end
end

function Ev.on(event, fn)
    local list = Ev.handlers[event]
    if not list then list = {}; Ev.handlers[event] = list end
    list[#list + 1] = fn
end

-- Registering an unknown event raises an error on this engine, so each one is
-- guarded; the result shows in the probe's event table.
function Ev.register(event)
    if Ev.ok[event] ~= nil then return end
    local ok, err = U.guarded("RegisterEvent " .. event, Ev.frame.RegisterEvent, Ev.frame, event)
    Ev.ok[event] = ok and true or tostring(err)
end

function Ev.addSample(kind, text)
    local list = Ev.samples[kind]
    if list and #list < Ev.SAMPLE_CAP then list[#list + 1] = text end
end

Ev.DEFAULT_SETTINGS = { autolog = true, keep_pulls = 300, keep_full_snapshots = 3, keep_snapshots = 30,
                        keep_texts = 3000, threat = true, threat_max_samples = 600, keep_threat_pulls = 100 }

-- Schema 1 (0.1.x) held only debug, probe, probe_cleu, schema_version and
-- addon_version; those are kept and the rest is added with defaults.
function Ev.migrate(db)
    local from = tonumber(db.schema_version) or 0
    if type(db.settings) ~= "table" then db.settings = {} end
    for k, v in pairs(Ev.DEFAULT_SETTINGS) do
        if db.settings[k] == nil then db.settings[k] = v end
    end
    -- 200 was the default before 0.5.123; the PC now archives every snapshot it reads (snapshot_archive.py).
    if db.settings.keep_snapshots == 200 then db.settings.keep_snapshots = Ev.DEFAULT_SETTINGS.keep_snapshots end
    -- 20 was the default before 0.5.133; snapshots the PC has archived are slimmed from the 4th newest on.
    if db.settings.keep_full_snapshots == 20 then
        db.settings.keep_full_snapshots = Ev.DEFAULT_SETTINGS.keep_full_snapshots
    end
    if type(db.snapshots) ~= "table" then db.snapshots = {} end
    if type(db.pulls) ~= "table" then db.pulls = {} end
    if type(db.errors) ~= "table" then db.errors = {} end
    if type(db.texts) ~= "table" then db.texts = {} end
    for _, kind in ipairs({ "item", "spell", "talent", "aura" }) do
        if type(db.texts[kind]) ~= "table" then db.texts[kind] = {} end
    end
    if type(db.buff_info) ~= "table" then db.buff_info = {} end
    if type(db.next_id) ~= "table" then db.next_id = {} end
    local lastS, lastP = db.snapshots[#db.snapshots], db.pulls[#db.pulls]
    if type(db.next_id.snapshot) ~= "number" then db.next_id.snapshot = (lastS and tonumber(lastS.id) or 0) + 1 end
    if type(db.next_id.pull) ~= "number" then db.next_id.pull = (lastP and tonumber(lastP.id) or 0) + 1 end
    if db.debug == nil then db.debug = false end
    if db.autolog_owned == nil or db.settings.autolog == false then db.autolog_owned = false end
    if from < SCHEMA_VERSION then
        if from > 0 then db.migrated_from = from end
        db.schema_version = SCHEMA_VERSION
    end
    db.addon_version = VERSION
end

function Ev.login()
    if type(ForeverProtLoggerDB) ~= "table" then ForeverProtLoggerDB = {} end
    local from = tonumber(ForeverProtLoggerDB.schema_version) or 0
    if from > SCHEMA_VERSION then
        -- A file from a newer version is left exactly as it is: this session records
        -- into a table that is never saved.  Its settings are copied, so autolog off
        -- stays off.
        U.notice("detached", string.format("SavedVariables are from a newer version (schema %d): not saving this "
            .. "session. Install the newer addon again.", from))
        DB = { debug = ForeverProtLoggerDB.debug == true, settings = {}, detached = true }
        if type(ForeverProtLoggerDB.settings) == "table" then
            for k, v in pairs(ForeverProtLoggerDB.settings) do DB.settings[k] = v end
        end
    else
        DB = ForeverProtLoggerDB
    end
    C.setDB(DB)
    Ev.migrate(DB)
    buildAPI()
    Ev.register("ADDON_ACTION_FORBIDDEN")
    Ev.register("ADDON_ACTION_BLOCKED")
    local names = {}
    for event in pairs(Ev.handlers) do
        if not Ev.ON_DEMAND[event] and not Ev.DEBUG_ONLY[event] then names[#names + 1] = event end
    end
    table.sort(names)
    for _, event in ipairs(names) do Ev.register(event) end
    Ev.registerDebug()
    Clock.start()
    U.dbg(string.format("v%s loaded. /fpl for status, /fpl help for commands.", VERSION))
end

Ev.frame:SetScript("OnEvent", function(self, event, ...)
    if event == "ADDON_LOADED" then
        -- The generated tables are the last files the .toc lists, so they have loaded by now.
        if ... == ADDON_NAME then U.checkTables() end
        return
    end
    if event == "PLAYER_LOGIN" then
        local ok, err = pcall(Ev.login)
        if not ok then
            U.notice("start", "Failed to start: " .. tostring(err))
            if DB then U.error("login", err) end
            U.after(Ev.START_CHECK_S, Ev.startFailed, "start check")
        end
        return
    end
    if not DB then return end
    Ev.count[event] = (Ev.count[event] or 0) + 1
    local list = Ev.handlers[event]
    if not list then return end
    for i = 1, #list do
        local ok, err = pcall(list[i], event, ...)
        if not ok then U.error(event, err) end
    end
end)

-- The one chat line outside debug mode (Chris, 19 December 2026): when the addon failed to start and its own status
-- display can't show it, because the minimap button was not built or is hidden. The launcher builds at PLAYER_LOGIN
-- after this file's handler, so the check waits START_CHECK_S.
Ev.START_CHECK_S = 1
function Ev.startFailed()
    local launcher = FPLLauncher
    local shown = type(launcher) == "table" and launcher.built and not launcher.error and launcher.shown
        and launcher.shown()
    if not shown then U.say("|cffff6060failed to start:|r " .. tostring(U.notices[U.noticeAt.start])) end
end

local function onForbidden(event, addon, func)
    if U.isSecret(addon) or addon ~= ADDON_NAME then return end
    local rec = string.format("%s -> %s (%s)", Ev.currentCall or "(outside a guarded call)", tostring(U.clean(func)), event)
    Ev.blocked[#Ev.blocked + 1] = rec
    if Ev.currentCall and Ev.currentCall:find("COMBAT_LOG_EVENT_UNFILTERED", 1, true) then
        Ev.ok.COMBAT_LOG_EVENT_UNFILTERED = "FORBIDDEN"
    end
    if rec:find("LoggingCombat", 1, true) then Autolog.failed = true end   -- no more attempts this session
    U.dbg("blocked: " .. rec)
end
Ev.on("ADDON_ACTION_FORBIDDEN", onForbidden)
Ev.on("ADDON_ACTION_BLOCKED", onForbidden)

-- =========================================================================
-- Clock: epoch time with milliseconds
-- =========================================================================
-- time() has whole seconds; GetTime() has milliseconds but counts from client
-- start.  At login an OnUpdate watches for time() to tick and pairs the two, so
-- pull times can be lined up with the combat log's millisecond timestamps.  The
-- tick happened between the last two frames; the midpoint is taken, so the
-- anchor is good to half a frame (`frame` holds the frame length).  A tick seen
-- in a frame of 50 ms or less is used at once.  Otherwise the best tick of the
-- next 10 s is used if its frame was 250 ms or less; if not, watching goes on.
-- At most 250 ms of a frame counts toward the 10 s, so one long stall can't
-- end the wait.  Until then pulls are "coarse" (whole seconds).
function Clock.start()
    local t0, prev, waited, best
    local f = CreateFrame("Frame")
    f:SetScript("OnUpdate", function(self)
        local t, now = time(), GetTime()
        if t0 == nil then t0, prev, waited = t, now, 0; return end   -- first frame: start watching
        waited = waited + math.min(now - prev, 0.25)                  -- this frame's length
        if t ~= t0 then
            local a = { epoch = t, uptime = (prev + now) / 2, frame = now - prev }
            if not best or a.frame < best.frame then best = a end
            t0 = t
        end
        prev = now
        if best and (best.frame <= 0.05 or (waited > 10 and best.frame <= 0.25)) then
            Clock.anchor = best
            self:SetScript("OnUpdate", nil)
            self:Hide()
        elseif waited > 10 then
            best, waited = nil, 0                    -- only slow frames so far: keep watching
        end
    end)
end

-- Epoch seconds now, "anchored" or "coarse", and the anchor's error bound (s).
function Clock.now()
    if Clock.anchor then
        return Clock.anchor.epoch + (GetTime() - Clock.anchor.uptime), "anchored", Clock.anchor.frame / 2
    end
    return time(), "coarse", nil
end

