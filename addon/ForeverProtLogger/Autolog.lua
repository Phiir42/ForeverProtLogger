-- ForeverProtLogger: automatic combat logging.
-- The .toc loads it after the files above it. The module tables, constants and DB come from
-- ForeverProtLogger.lua through the addon's private table (ns.core).
local ADDON_NAME, ns = ...
local C = ns.core
local U, Ev, Snap, Pulls, Autolog = C.U, C.Ev, C.Snap, C.Pulls, C.Autolog
local DB
C.onDB(function(db) DB = db end)

-- =========================================================================
-- Automatic combat logging
-- =========================================================================
-- LoggingCombat() read and LoggingCombat(<same state>) were not blocked
-- (confirmed on Forever 2026-12-08).  Changing the state is assumed to work:
-- EllesmereUI calls LoggingCombat(true) on this client, but it hasn't been seen.
-- Only logging this addon switched on is ever switched off (DB.autolog_owned).
--
-- LoggingCombat() doesn't always answer cleanly.  On Forever 2026-12-09, right after a
-- reload, it didn't answer true at the first pull although the log file was being written
-- (what it did answer wasn't kept), and two other logging addons on this client treat nil
-- or a hidden value as "unknown".  So nothing is done on an answer that isn't a clean
-- true or false: the check looks again a little later.  Logging is switched on only after
-- two clean "off" answers a few seconds apart, which also lets other logging addons
-- (several are installed here) go first.
Autolog.failed = false      -- a state change failed this session: no more attempts
Autolog.deferred = false
Autolog.advWarned = false
Autolog.CONFIRM_S, Autolog.RETRY_S, Autolog.RETRIES = 3, 5, 3
Autolog.unread = 0          -- unusable answers in a row

-- true or false, or nil when the answer is unusable; then the answer itself, cleaned
-- (true, false, "nil", "<secret>", "<error: ...>"), for the pull diagnostics.
function Autolog.read()
    local ok, n, r = U.pcallRaw("LoggingCombat")
    if not ok then return nil, "<error: " .. tostring(r[1]) .. ">" end
    local v = r[1]
    if U.isSecret(v) then return nil, "<secret>" end
    if v == true or v == 1 then return true, v end
    if v == false or v == 0 then return false, v end
    if n == 0 or v == nil then return nil, "nil" end
    return nil, tostring(v)
end

function Autolog.state() return (Autolog.read()) end
function Autolog.isLogging() return Autolog.state() == true end

-- For chat: "on", "off", or "unknown" when the answer is unusable.
function Autolog.word()
    local st = Autolog.state()
    if st == nil then return "unknown (the game gave no clear answer)" end
    return st and "on" or "off"
end

-- Boolean settings from earlier versions still work. True now covers all zones.
function Autolog.mode()
    local setting = DB and DB.settings.autolog
    if setting == true then return "all zones" end
    if setting == "instance" then return "dungeons and raids" end
    return "off"
end

function Autolog.wanted(mode)
    if mode == "all zones" then return true end
    if mode == "off" then return false end
    local ok, _, r = U.pcallRaw("IsInInstance")
    if not ok or U.isSecret(r[1]) or r[1] == nil then return nil end
    if not U.truthy(r[1]) then return false end
    if U.isSecret(r[2]) or type(r[2]) ~= "string" then return nil end
    return r[2] == "party" or r[2] == "raid"
end

function Autolog.set(state)
    local before = #Ev.blocked
    local ok, err = U.guarded("LoggingCombat(" .. tostring(state) .. ")", "LoggingCombat", state)
    if #Ev.blocked > before then return false, "blocked by the client" end
    if not ok then return false, tostring(err) end
    return true
end

function Autolog.cvar()
    local v = U.get("GetCVar", "advancedCombatLogging")                    -- confirmed on Forever 2026-12-09: "1"
    if v == nil then v = U.get("C_CVar.GetCVar", "advancedCombatLogging") end   -- assumed
    return v
end

function Autolog.checkAdvanced()
    if Autolog.advWarned then return end
    local v = Autolog.cvar()
    if v ~= nil and tostring(v) ~= "1" then
        Autolog.advWarned = true
        U.notice("advanced logging", "Advanced combat logging is off; the PC log parser needs it (System > Network > "
            .. "Advanced Combat Logging).")
    end
end

-- confirm: the second look, CONFIRM_S after a clean "off" (see the note above Autolog.failed).
function Autolog.check(confirm)
    if not DB then return end
    if Snap.inCombat() then Autolog.deferred = true; return end   -- runs again when combat ends
    Autolog.deferred = false
    if not confirm then
        local okZ, errZ = pcall(Pulls.zoneCheck)
        if not okZ then U.error("zone check", errZ) end
    end
    local mode = Autolog.mode()
    local want, logging = Autolog.wanted(mode), Autolog.state()
    if logging == nil then                       -- unusable answer: do nothing now, look again
        Autolog.unread = Autolog.unread + 1
        if Autolog.unread <= Autolog.RETRIES then U.after(Autolog.RETRY_S, Autolog.check, "autolog") end
        return
    end
    Autolog.unread = 0
    if not logging then DB.autolog_owned = false end
    if logging then Autolog.checkAdvanced() end                     -- logging the user started, too
    if mode == "off" or want == nil then return end
    if want and not logging then
        if Autolog.failed then return end
        if not confirm then
            U.after(Autolog.CONFIRM_S, function() Autolog.check(true) end, "autolog")
            return
        end
        local ok, why = Autolog.set(true)
        local now = Autolog.state()
        if ok and now == true then
            DB.autolog_owned = true
            local where = mode == "all zones" and mode or (Pulls.instanceName or mode)
            U.dbg("combat logging on (" .. where .. ").")
            Autolog.checkAdvanced()
        elseif ok and now == nil then
            -- sent, but the answer is unusable: neither claim the log nor give up
        else
            Autolog.failed = true
            U.notice("logging on", "Could not switch combat logging on (" .. tostring(why or "state unchanged")
                .. "). Type /combatlog yourself; FPL won't try again this session.")
        end
    elseif not want and DB.autolog_owned then
        if logging then
            local ok, why = Autolog.set(false)
            local now = Autolog.state()
            if ok and now == false then
                U.dbg("combat logging off.")
            elseif not ok or now == true then
                U.notice("logging off", "Could not switch combat logging off (" .. tostring(why or "state unchanged")
                    .. "). Type /combatlog to stop it.")
            end
        end
        DB.autolog_owned = false
    end
end

Ev.on("PLAYER_ENTERING_WORLD", function() U.after(2, Autolog.check, "autolog") end)
Ev.on("ZONE_CHANGED_NEW_AREA", function() U.after(2, Autolog.check, "autolog") end)
Ev.on("PLAYER_REGEN_ENABLED", function()
    if Autolog.deferred then U.after(1, Autolog.check, "autolog") end
end)

