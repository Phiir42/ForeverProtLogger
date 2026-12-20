--[[
    ForeverProtLogger
    =================
    The version is the .toc's ## Version, read at load.
    Records character snapshots and pull windows for the Protection
    Paladin stat-weight model (model/forever_prot_weights_model.py), samples threat
    through each pull, and switches combat logging on in all zones by default.  Per-pull combat numbers come from
    the native combat log (pipeline/parse_combatlog.py): on this client
    COMBAT_LOG_EVENT_UNFILTERED is protected and current mana is a secret value.

    Data reaches disk only on /reload, logout or disconnect
    (WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua).

    SLASH COMMANDS
      /fpl, /fpl status              status
      /fpl help                      list commands
      /fpl snapshot [force]          take a snapshot now (force: store it even if unchanged)
      /fpl pulls [n]                 the last n pulls, one line each (default 5)
      /fpl keep <n>                  keep the last n pulls (default 300)
      /fpl export [brief|pulls]      copy popup: the latest snapshot as JSON
                                     (brief: without tooltips and spellbook; pulls: stored pulls)
      /fpl reset [snapshots|pulls|all]   delete recorded data, after a confirm dialog
      /fpl reset <what> confirm      the same without the dialog, only if the dialog can't be
                                     shown (FPL then says to type it; within 30 s)
      /fpl autolog [on|instance|off]  combat logging in all zones (default), dungeons and raids only, or manual;
                                     no argument shows the setting and logging state
      /fpl threat [on|off]           threat samples in pulls (default on); no argument shows
                                     the state and what the last pull stored
      /fpl debug [on|off]            debug mode: verbose chat and the diagnostic commands;
                                     no argument toggles it
    Diagnostic commands (debug mode only):
      /fpl probe                     API probe, saved and shown in the copy popup
      /fpl probe show                reopen the last probe
      /fpl probe cleu                combat-log event capture test
      /fpl probe cleu stop           stop the capture and open the popup
      /fpl errors                    errors the addon recorded

    PROVENANCE
      "confirmed on Forever (date)": returned the expected data in a probe run on the
      Forever client.  "assumed": exists or is standard, not yet seen working there.
      docs/addon-design.md lists every API this file uses with its status.
]]

local ADDON_NAME = ...
ADDON_NAME = ADDON_NAME or "ForeverProtLogger"
local ns = select(2, ...)                 -- the addon's private table, shared by its files
-- The .toc's ## Version is the only place the version is written.
local getMetadata    = (C_AddOns and C_AddOns.GetAddOnMetadata) or GetAddOnMetadata
local VERSION        = getMetadata and getMetadata(ADDON_NAME, "Version") or "unknown"
-- The commit the addon was installed from: tools/deploy.ps1 writes ## X-Build into the installed .toc, so builds that
-- share a version stay apart in the self-check rows. Nil for a copy installed some other way. Reading an X- field is
-- standard in the client API but not yet seen in Forever ("assumed"): the next session row shows it.
local BUILD          = getMetadata and getMetadata(ADDON_NAME, "X-Build") or nil
local SCHEMA_VERSION = 3   -- 3: snapshot sections may be { same_as = id } (Snap.SHARED)

local DB                                  -- = ForeverProtLoggerDB, set at PLAYER_LOGIN
-- Module tables.  Lua 5.1 allows 200 locals per function and 60 upvalues, so the
-- code lives in a few tables instead of hundreds of file-level locals.
local U, API, API_CHOICE = {}, {}, {}     -- utilities; compatibility layer
local Tip, UI, Ev, Clock = {}, {}, {}, {} -- tooltips; popup; events; clock anchor
local P, Probe = {}, {}                   -- probe helpers; probe and CLEU capture
local Snap, Bank, Pulls, Autolog, Cmd = {}, {}, {}, {}, {}
local Threat = {}                         -- threat samples in pulls

-- =========================================================================
-- Utilities
-- =========================================================================
U.PREFIX = "|cff7fbfffFPL|r"
function U.say(msg) print(U.PREFIX .. " " .. tostring(msg)) end
function U.dbg(msg)
    if DB and DB.debug then print(U.PREFIX .. " |cff999999" .. tostring(msg) .. "|r") end
end

-- SavedVariables reach disk at /reload or logout, and never in a session whose
-- file came from a newer version (see Ev.login).
function U.diskNote(what)
    if DB and DB.detached then return "Not saved: the SavedVariables file is from a newer version." end
    return "/reload or log out to write " .. (what or "it") .. " to disk."
end

-- True for a value other than nil and false.  A secret value counts as false:
-- comparing it would raise an error (and taint), so it is tested first.
function U.truthy(v) return not U.isSecret(v) and v ~= nil and v ~= false end

-- Secret values (confirmed on Forever 2026-12-08: UnitPower("player", 0) is secret
-- even out of combat).  Arithmetic, comparison or formatting on one raises an error
-- and taints execution, so every value read from the game is tested here first.
function U.isSecret(v)
    if issecretvalue == nil then return false end
    local ok, r = pcall(issecretvalue, v)
    return ok and r == true
end

-- Look up "C_Spell.GetSpellInfo" etc. without erroring on a missing namespace.
function U.resolve(path)
    local obj = _G
    for part in path:gmatch("[^%.]+") do
        if type(obj) ~= "table" then return nil end
        obj = obj[part]
    end
    return obj
end

-- Strip |cnIQ3: and |cAARRGGBB colours, |r, |T..|t textures, |A..|a atlases,
-- |K..|k, |H..|h links and |n (same rules as MidnightGatherLogger.stripMarkup).
function U.strip(s)
    if U.isSecret(s) then return "<secret>" end
    if type(s) ~= "string" then return s end
    s = s:gsub("|cn[^:|]*:", "")            -- |cnIQ3: quality colour (Forever item links)
    s = s:gsub("|c%x%x%x%x%x%x%x%x", "")
    s = s:gsub("|r", "")
    s = s:gsub("|T[^|]*|t", "")
    s = s:gsub("|A[^|]*|a", "")
    s = s:gsub("|K[^|]*|k", "")
    s = s:gsub("|H[^|]*|h", "")
    s = s:gsub("|h", "")
    s = s:gsub("|n", " ")
    -- |4one:many; picks a word by the number before it ("1 |4hour:hrs;" -> "1 hour").  The
    -- client resolves it when it draws a line; C_TooltipInfo hands it over as it is
    -- (confirmed on Forever 2026-12-09: "(1 |4Hr:Hr; Cooldown)", GameTooltip "(1 Hr Cooldown)").
    s = s:gsub("([%d%.,]*%d)(%s*)|4([^:;|]*):([^;|]*);", function(n, sp, one, many)
        return n .. sp .. (tonumber(n) == 1 and one or many)
    end)
    s = s:gsub("|4[^:;|]*:([^;|]*);", "%1")
    return (s:match("^%s*(.-)%s*$"))
end

-- An EditBox parses "|" as markup; doubling every pipe shows the raw text.
function U.escapePipes(s) return (tostring(s):gsub("|", "||")) end

-- A copy of v that is safe to store: secrets become "<secret>", functions and
-- userdata a "<type>" string, non-finite numbers a string, deep tables are cut.
function U.clean(v, depth)
    if U.isSecret(v) then return "<secret>" end
    local t = type(v)
    if t == "nil" or t == "boolean" or t == "string" then return v end
    if t == "number" then
        if v ~= v then return "nan" end
        if v == math.huge then return "inf" end
        if v == -math.huge then return "-inf" end
        return v
    end
    if t == "table" then
        depth = depth or 0
        if depth >= 5 then return "<table>" end
        local out, n = {}, 0
        for k, val in pairs(v) do
            n = n + 1
            if n > 200 then out["<truncated>"] = true; break end
            local ck = k
            if U.isSecret(k) then ck = "<secret>"
            elseif type(k) ~= "string" and type(k) ~= "number" then ck = tostring(k) end
            local cv = U.clean(val, depth + 1)
            if cv ~= nil then out[ck] = cv end
        end
        return out
    end
    return "<" .. t .. ">"
end

-- A display string from the game, markup stripped; nil if it isn't a string.
function U.text(v)
    if U.isSecret(v) then return "<secret>" end
    if type(v) == "string" then return U.strip(v) end
    return nil
end

function U.round(x, places)
    local m = 10 ^ (places or 0)
    return math.floor(x * m + 0.5) / m
end

-- Return values as a list: each cleaned, an interior nil stored as "<nil>",
-- trailing nils dropped.
function U.pack(...)
    local n = select("#", ...)
    local t, last = {}, 0
    for i = 1, n do
        local v = U.clean((select(i, ...)))
        if v ~= nil then last = i; t[i] = v end
    end
    for i = 1, last do if t[i] == nil then t[i] = "<nil>" end end
    return t
end

local function captureCall(ok, ...) return ok, select("#", ...), { ... } end

-- pcall f (a function or a path such as "C_Item.GetItemInfo").
-- Returns ok, the number of returns, and the raw returns (error message on failure).
function U.pcallRaw(f, ...)
    if type(f) == "string" then f = U.resolve(f) end
    if type(f) ~= "function" then return false, 1, { "missing" } end
    return captureCall(pcall(f, ...))
end

-- First return value, cleaned; nil if the call is missing or fails.
function U.get(f, ...)
    local ok, _, r = U.pcallRaw(f, ...)
    if not ok then return nil end
    return U.clean(r[1])
end

-- Raw return list for SavedVariables: a scalar if there is one value, a list if
-- several, "<none>" if none, "<missing>" if the function doesn't exist.
function U.raw(f, ...)
    if type(f) == "string" then
        local fn = U.resolve(f)
        if type(fn) ~= "function" then return "<missing>" end
        f = fn
    end
    local ok, n, r = U.pcallRaw(f, ...)
    if not ok then return "<error: " .. tostring(r[1]) .. ">" end
    local list = U.pack(unpack(r, 1, n))
    if #list == 0 then return "<none>" end
    if #list == 1 then return list[1] end
    return list
end

-- Protected calls raise ADDON_ACTION_FORBIDDEN / ADDON_ACTION_BLOCKED instead of
-- a Lua error, so pcall reports success.  The label of the guarded call that was
-- running is recorded when the event fires (assumed: it fires inside the call).
Ev.blocked, Ev.currentCall = {}, nil
function U.guarded(label, f, ...)
    Ev.currentCall = label
    local ok, _, r = U.pcallRaw(f, ...)
    Ev.currentCall = nil
    return ok, r[1]
end

-- Warnings for the player that are not answers to a command. Chris (19 December 2026): the addon stays silent in
-- chat, so a warning goes to the addon's own status display instead: the minimap button turns red, and its tooltip
-- and /fpl status list the lines. One line per key; a later call with the same key replaces its text. Debug mode
-- also prints it.
U.notices, U.noticeAt = {}, {}

local function setNotice(key, text)
    local i = U.noticeAt[key]
    if not i then
        i = #U.notices + 1
        U.noticeAt[key] = i
    end
    U.notices[i] = tostring(text)
    local launcher = FPLLauncher
    if type(launcher) == "table" and launcher.refresh then pcall(launcher.refresh) end
end

function U.notice(key, text)
    setNotice(key, text)
    U.dbg(text)
end

-- Errors: kept in DB.errors (last 30) and counted in one status line. Debug mode prints each one.
U.errorCount = 0
function U.error(where, err)
    local msg = tostring(err)
    if DB then
        if type(DB.errors) ~= "table" then DB.errors = {} end
        local list = DB.errors
        list[#list + 1] = { time = time(), date = date("%Y-%m-%d %H:%M:%S"), where = where, msg = msg,
                            addon_version = VERSION, schema_version = SCHEMA_VERSION }
        while #list > 30 do table.remove(list, 1) end
    end
    if DB and DB.debug then U.say("|cffff6060error in " .. where .. ":|r " .. msg) end
    U.errorCount = U.errorCount + 1
    setNotice("errors", string.format("%d Lua error(s) this session, the last in %s. Details: /fpl debug on, then "
        .. "/fpl errors.", U.errorCount, tostring(where)))
end

-- Timers.  C_Timer.After exists on Forever (probe 2026-12-08) and its callbacks fire
-- (confirmed 2026-12-09: the 8 s login snapshot was taken).  Every callback runs under
-- pcall, so a failure is recorded and never breaks anything else.
function U.after(sec, fn, where)
    if not (C_Timer and C_Timer.After) then return end
    C_Timer.After(sec, function()
        local ok, err = pcall(fn)
        if not ok then U.error(where or "timer", err) end
    end)
end

U.tokens = {}
function U.debounce(key, sec, fn)
    local t = (U.tokens[key] or 0) + 1
    U.tokens[key] = t
    U.after(sec, function() if U.tokens[key] == t then fn() end end, key)
end

-- ---- JSON (export popup and the snapshot hash) ------------------------------
-- Output never contains "|": it is written as \u007c, so no item link or colour
-- code can survive into text the user copies out of the popup.
local JSON_ESC = { ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b', ['\f'] = '\\f',
                   ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t', ['|'] = '\\u007c' }
local function jsonEscape(s)
    return (s:gsub('[%c"\\|]', function(c) return JSON_ESC[c] or string.format("\\u%04x", c:byte()) end))
end

local function jsonNum(v)
    if v ~= v or v == math.huge or v == -math.huge then return "null" end
    if v == math.floor(v) and math.abs(v) < 2 ^ 53 then return string.format("%.0f", v) end
    -- Epoch times with milliseconds (pull start and stop, ~1.8e9) need more than
    -- 10 significant digits.  Nothing in a snapshot's hashed content is that large.
    if math.abs(v) >= 1e9 then return string.format("%.3f", v) end
    return string.format("%.10g", v)
end

local function isArray(t)
    local n = 0
    for k in pairs(t) do
        if type(k) ~= "number" or k < 1 or k ~= math.floor(k) then return false, 0 end
        n = n + 1
    end
    for i = 1, n do if t[i] == nil then return false, 0 end end
    return true, n
end

local function sortedKeys(t)
    local keys = {}
    for k in pairs(t) do keys[#keys + 1] = k end
    table.sort(keys, function(a, b)
        local ta, tb = type(a), type(b)
        if ta ~= tb then return ta < tb end
        if ta == "number" or ta == "string" then return a < b end
        return tostring(a) < tostring(b)
    end)
    return keys
end

-- o.dropKey(k), o.dropElem(e): leave out keys / array elements; o.strip: strip
-- markup from strings; o.pretty = n: children of containers above depth n on
-- their own lines.
function U.json(v, o, depth)
    o = o or {}
    depth = depth or 0
    if U.isSecret(v) then return '"<secret>"' end
    local tv = type(v)
    if tv == "string" then
        if o.strip then v = U.strip(v) end
        return '"' .. jsonEscape(v) .. '"'
    elseif tv == "number" then return jsonNum(v)
    elseif tv == "boolean" then return v and "true" or "false"
    elseif tv == "nil" then return "null"
    elseif tv ~= "table" then return '"<' .. tv .. '>"' end
    if depth > 14 then return '"<deep>"' end
    local arr, n = isArray(v)
    local parts = {}
    if arr then
        for i = 1, n do
            local e = v[i]
            if not (o.dropElem and o.dropElem(e)) then parts[#parts + 1] = U.json(e, o, depth + 1) end
        end
    else
        for _, k in ipairs(sortedKeys(v)) do
            if not (o.dropKey and o.dropKey(k)) then
                parts[#parts + 1] = '"' .. jsonEscape(tostring(k)) .. '":' .. U.json(v[k], o, depth + 1)
            end
        end
    end
    local open, close = "{", "}"
    if arr then open, close = "[", "]" end
    if #parts == 0 then return open .. close end
    if o.pretty and depth < o.pretty then
        local ind = "\n" .. string.rep(" ", depth + 1)
        return open .. ind .. table.concat(parts, "," .. ind) .. "\n" .. string.rep(" ", depth) .. close
    end
    return open .. table.concat(parts, ",") .. close
end

-- Canonical form for the snapshot hash: v_* keys and volatile tooltip lines left out.
U.CANON = {
    dropKey = function(k) return type(k) == "string" and k:sub(1, 2) == "v_" end,
    dropElem = function(e) return type(e) == "table" and e.v == true end,
}

-- Two 31-bit polynomial hashes (values stay below 2^31, so %08x is safe on
-- clients whose string.format("%x") uses a 32-bit long).
-- A deep copy of plain data (no metatables, no cycles).
function U.copy(v)
    if type(v) ~= "table" then return v end
    local out = {}
    for k, x in pairs(v) do out[k] = U.copy(x) end
    return out
end

-- The layout version of each table the PC writes (TABLE_FORMATS in pipeline/generated.py; the two must match,
-- tests/test_table_format.py). A table with another number was built for a different addon version and could be
-- misread, so U.checkTables sets it aside once the addon's files and the tables have loaded (ADDON_LOADED), and
-- /fpl status names it. A table with no format field predates the field and has format 1's layout.
U.TABLE_FORMATS = { { "FPLGearScores", 1 }, { "FPLRotationData", 1 }, { "FPLAdvice", 1 }, { "FPLRunReview", 1 },
    { "FPLServiceHealth", 1 } }
U.tableIssues = {}

function U.checkTables()
    U.loadedAt = time()
    for _, entry in ipairs(U.TABLE_FORMATS) do
        local name, want = entry[1], entry[2]
        local t = _G[name]
        if type(t) == "table" and t.format ~= nil and t.format ~= want then
            U.tableIssues[#U.tableIssues + 1] = string.format("%s set aside: it has format %s and this version "
                .. "reads format %d. The PC's next refresh or addon update fixes it; then /reload.",
                name, tostring(t.format), want)
            _G[name] = nil
        end
    end
end

-- The PC service's health (FPLServiceHealth, written by pipeline/service_health.py and read at each /reload): one
-- line per problem, empty when the last code update and table build worked, the tables are built from the latest
-- save, and the service ran recently. The minimap button's tooltip and /fpl status show the lines; nothing prints
-- on its own. The advice and scores stay in use either way: these lines only say they may be old.
-- The service writes a heartbeat every 10 minutes (HEARTBEAT_S); three missed beats at login mean it stopped.
U.SERVICE_SILENT_S = 1800

local function clock(t)
    return type(t) == "number" and date("%b %d %H:%M", t) or "an unknown time"
end

function U.serviceHealth()
    local h = FPLServiceHealth
    if type(h) ~= "table" then return {} end
    local lines = {}
    local function failed(part, what)
        local p = h[part]
        if type(p) == "table" and p.ok == false then
            lines[#lines + 1] = string.format("%s failed on the PC (%s): %s", what, clock(p.at), tostring(p.note or ""))
        end
    end
    failed("update", "Code update")
    failed("build", "Table build")
    local service = type(h.service) == "table" and h.service or nil
    if service and type(service.stale_save) == "number" then
        lines[#lines + 1] = "Tables not yet built from the game's save of " .. clock(service.stale_save)
            .. ": advice may be out of date."
    end
    local seen = service and service.at
    local loaded = U.loadedAt or time()
    if type(seen) == "number" and loaded - seen > U.SERVICE_SILENT_S then
        lines[#lines + 1] = "The PC service last ran " .. clock(seen) .. ": tables and code are not being updated."
    end
    return lines
end

-- Everything the status display lists: tables set aside, warnings from this session, then the PC service's health.
function U.problems()
    local lines = {}
    for _, line in ipairs(U.tableIssues) do lines[#lines + 1] = line end
    for _, line in ipairs(U.notices) do lines[#lines + 1] = line end
    local ok, health = pcall(U.serviceHealth)
    if ok then
        for _, line in ipairs(health) do lines[#lines + 1] = line end
    end
    return lines
end

function U.hash(s)
    local h1, h2 = 5381, 52711
    for i = 1, #s do
        local b = s:byte(i)
        h1 = (h1 * 33 + b) % 2147483647
        h2 = (h2 * 31 + b * 7 + i % 97) % 2147483629
    end
    return string.format("%08x%08x", h1, h2)
end

-- ---- Item strings -------------------------------------------------------------
-- Forever links look like |cnIQ3:|Hitem:279886:853:::::::46:1486::11:::::::|h[Name]|h|r
-- (confirmed on Forever 2026-12-08).  Fields, as on the retail engine:
-- item:itemID:enchantID:gem1:gem2:gem3:gem4:suffixID:uniqueID:linkLevel:specID:
--      modifiersMask:itemContext:numBonusIDs:bonusID...
function U.itemString(link)
    if type(link) ~= "string" or U.isSecret(link) then return nil end
    return link:match("|H(item:[^|]+)|h") or link:match("^(item:[%-%d:]+)")
end

function U.parseItemString(s)
    local f, i = {}, 1
    for field in (s:sub(6) .. ":"):gmatch("([^:]*):") do f[i] = field; i = i + 1 end
    local function n(x) return tonumber(x) end
    local r = { item_id = n(f[1]), enchant_id = n(f[2]) or 0, gem_ids = {}, suffix_id = n(f[7]) or 0,
                unique_id = n(f[8]) or 0, link_level = n(f[9]), spec_id = n(f[10]), context = n(f[12]),
                bonus_ids = {} }
    for g = 3, 6 do local x = n(f[g]); if x then r.gem_ids[#r.gem_ids + 1] = x end end
    local nb = n(f[13]) or 0
    for b = 1, nb do local x = n(f[13 + b]); if x then r.bonus_ids[#r.bonus_ids + 1] = x end end
    return r
end

-- =========================================================================
-- Compatibility layer: pick the working variant of each call once at login
-- =========================================================================
-- Probe 2026-12-08 (v0.1.2/0.1.3): every C_ variant below exists on Forever and
-- returned sensible data; every legacy global was MISSING.  The fallbacks stay
-- only in case a later client build changes this.  The rest of the addon calls
-- API.* and never branches on the client version.
local function choose(name, variants)
    for _, v in ipairs(variants) do
        local ok, fn = pcall(v.build)
        if ok and type(fn) == "function" then
            API[name] = fn
            API_CHOICE[name] = v.label
            return
        end
    end
    API[name] = function() return nil end
    API_CHOICE[name] = "NONE (no variant available)"
end

local function need(path)
    local fn = U.resolve(path)
    if type(fn) ~= "function" then error("missing " .. path) end
    return fn
end

function Snap.spellBank()
    -- Enum.SpellBookSpellBank.Player on the retail engine, "spell" on older clients.
    -- Inferred on Forever 2026-12-08: spellbook reads with this value worked; the
    -- value itself was not printed (the 0.2.0 probe prints it).
    if Enum and Enum.SpellBookSpellBank and Enum.SpellBookSpellBank.Player then
        return Enum.SpellBookSpellBank.Player
    end
    return BOOKTYPE_SPELL or "spell"
end

local function spellAPI()
    -- Spell info { name, rank, icon, castTime, spellID }  (confirmed on Forever 2026-12-08)
    choose("GetSpellInfo", {
        { label = "C_Spell.GetSpellInfo (table)", build = function()
            local f = need("C_Spell.GetSpellInfo")
            local sub = U.resolve("C_Spell.GetSpellSubtext") or U.resolve("GetSpellSubtext")
            return function(id)
                local t = f(id)
                if U.isSecret(t) or type(t) ~= "table" then return nil end
                return { name = t.name, rank = sub and sub(id), icon = t.iconID,
                         castTime = t.castTime, spellID = t.spellID }
            end
        end },
        { label = "GetSpellInfo (positional)", build = function()
            local f = need("GetSpellInfo")
            return function(id)
                local name, rank, icon, castTime, _, _, sid = f(id)
                if type(name) == "nil" then return nil end
                if type(sid) == "nil" then sid = id end
                return { name = name, rank = rank, icon = icon, castTime = castTime, spellID = sid }
            end
        end },
    })

    -- Spell power cost: list of { type, name, cost, minCost, ... }  (confirmed on Forever 2026-12-08)
    choose("GetSpellPowerCost", {
        { label = "C_Spell.GetSpellPowerCost", build = function() return need("C_Spell.GetSpellPowerCost") end },
        { label = "GetSpellPowerCost", build = function() return need("GetSpellPowerCost") end },
    })

    -- Cooldown state { start, duration, enabled }  (confirmed on Forever 2026-12-08)
    choose("GetSpellCooldown", {
        { label = "C_Spell.GetSpellCooldown (table)", build = function()
            local f = need("C_Spell.GetSpellCooldown")
            return function(id)
                local t = f(id)
                if U.isSecret(t) or type(t) ~= "table" then return nil end
                return { start = t.startTime, duration = t.duration, enabled = t.isEnabled }
            end
        end },
        { label = "GetSpellCooldown (positional)", build = function()
            local f = need("GetSpellCooldown")
            return function(id)
                local s, d, e = f(id)
                return { start = s, duration = d, enabled = e }
            end
        end },
    })

end

local function spellbookAPI()
    -- Spellbook tabs { name, offset, numSlots }  (confirmed on Forever 2026-12-08: 4 skill lines, 103 slots)
    choose("GetNumSpellTabs", {
        { label = "GetNumSpellTabs", build = function() return need("GetNumSpellTabs") end },
        { label = "C_SpellBook.GetNumSpellBookSkillLines", build = function()
            return need("C_SpellBook.GetNumSpellBookSkillLines") end },
    })
    choose("GetSpellTabInfo", {
        { label = "GetSpellTabInfo (positional)", build = function()
            local f = need("GetSpellTabInfo")
            return function(i)
                local name, _, offset, numSlots = f(i)
                if type(name) == "nil" then return nil end
                return { name = name, offset = offset, numSlots = numSlots }
            end
        end },
        { label = "C_SpellBook.GetSpellBookSkillLineInfo (table)", build = function()
            local f = need("C_SpellBook.GetSpellBookSkillLineInfo")
            return function(i)
                local t = f(i)
                if U.isSecret(t) or type(t) ~= "table" then return nil end
                return { name = t.name, offset = t.itemIndexOffset, numSlots = t.numSpellBookItems }
            end
        end },
    })

    -- Spellbook slot { name, rank, kind, spellID, passive }  (confirmed on Forever 2026-12-08;
    -- isPassive confirmed 2026-12-09: 9 of 103 slots passive)
    choose("GetSpellBookItem", {
        { label = "GetSpellBookItemName + GetSpellBookItemInfo", build = function()
            local fn, fi = need("GetSpellBookItemName"), need("GetSpellBookItemInfo")
            return function(slot)
                local bank = BOOKTYPE_SPELL or "spell"
                local name, sub = fn(slot, bank)
                if type(name) == "nil" then return nil end
                local kind, id = fi(slot, bank)
                return { name = name, rank = sub, kind = kind, spellID = id }
            end
        end },
        { label = "C_SpellBook.GetSpellBookItemName + Info", build = function()
            local fn, fi = need("C_SpellBook.GetSpellBookItemName"), need("C_SpellBook.GetSpellBookItemInfo")
            return function(slot)
                local bank = Snap.spellBank()
                local name, sub = fn(slot, bank)
                if type(name) == "nil" then return nil end
                local t = fi(slot, bank)
                if U.isSecret(t) or type(t) ~= "table" then t = {} end
                local sid = t.spellID
                if type(sid) == "nil" then sid = t.actionID end
                return { name = name, rank = sub, kind = t.itemType, spellID = sid, passive = t.isPassive }
            end
        end },
    })

end

local function buildAPI()
    spellAPI()
    spellbookAPI()
    -- Item info: the classic positional returns  (confirmed on Forever 2026-12-08: 18 values)
    choose("GetItemInfo", {
        { label = "C_Item.GetItemInfo", build = function() return need("C_Item.GetItemInfo") end },
        { label = "GetItemInfo", build = function() return need("GetItemInfo") end },
    })
    choose("GetItemStats", {
        { label = "C_Item.GetItemStats", build = function() return need("C_Item.GetItemStats") end },
        { label = "GetItemStats", build = function() return need("GetItemStats") end },
    })

    -- Containers  (confirmed on Forever 2026-12-08)
    choose("GetContainerNumSlots", {
        { label = "C_Container.GetContainerNumSlots", build = function() return need("C_Container.GetContainerNumSlots") end },
        { label = "GetContainerNumSlots", build = function() return need("GetContainerNumSlots") end },
    })
    choose("GetContainerItemLink", {
        { label = "C_Container.GetContainerItemLink", build = function() return need("C_Container.GetContainerItemLink") end },
        { label = "GetContainerItemLink", build = function() return need("GetContainerItemLink") end },
    })
    -- Slot contents { link, itemID, count, quality }  (confirmed on Forever 2026-12-08: table with
    -- hyperlink, itemID, stackCount, quality ...)
    choose("GetContainerItemInfo", {
        { label = "C_Container.GetContainerItemInfo (table)", build = function()
            local f = need("C_Container.GetContainerItemInfo")
            return function(bag, slot)
                local t = f(bag, slot)
                if U.isSecret(t) or type(t) ~= "table" then return nil end
                return { link = t.hyperlink, itemID = t.itemID, count = t.stackCount, quality = t.quality }
            end
        end },
        { label = "GetContainerItemInfo (positional)", build = function()
            local f = need("GetContainerItemInfo")
            return function(bag, slot)
                local icon, count, _, quality, _, _, link, _, _, itemID = f(bag, slot)
                if type(icon) == "nil" and type(link) == "nil" then return nil end
                return { link = link, itemID = itemID, count = count, quality = quality }
            end
        end },
    })

    -- Auras { name, count, duration, expirationTime, sourceUnit, spellID, auraInstanceID,
    -- fromPlayer, points }  (confirmed on Forever 2026-12-08: the C_ record has all these fields)
    choose("GetAura", {
        { label = "C_UnitAuras.GetAuraDataByIndex (table)", build = function()
            local f = need("C_UnitAuras.GetAuraDataByIndex")
            return function(unit, i, filter)
                local a = f(unit, i, filter)
                if U.isSecret(a) then error("aura record is secret") end
                if type(a) ~= "table" then return nil end
                return { name = a.name, count = a.applications, duration = a.duration,
                         expirationTime = a.expirationTime, sourceUnit = a.sourceUnit, spellID = a.spellId,
                         auraInstanceID = a.auraInstanceID, fromPlayer = a.isFromPlayerOrPlayerPet,
                         points = a.points }
            end
        end },
        { label = "UnitAura (positional)", build = function()
            local f = need("UnitAura")
            return function(unit, i, filter)
                local name, _, count, _, duration, expirationTime, source, _, _, spellID = f(unit, i, filter)
                if type(name) == "nil" then return nil end
                return { name = name, count = count, duration = duration, expirationTime = expirationTime,
                         sourceUnit = source, spellID = spellID }
            end
        end },
    })
end


-- The addon's other files read these through the private table, since Lua locals don't cross files. The
-- tables are shared by reference. DB is set at login, so each file keeps its own DB local and setDB updates
-- every one of them.
local dbSetters = {}
ns.core = {
    VERSION = VERSION, BUILD = BUILD, SCHEMA_VERSION = SCHEMA_VERSION, U = U, API = API, API_CHOICE = API_CHOICE, Tip = Tip, UI = UI,
    Ev = Ev, Clock = Clock, P = P, Probe = Probe, Snap = Snap, Bank = Bank, Pulls = Pulls, Autolog = Autolog,
    Cmd = Cmd, Threat = Threat, captureCall = captureCall, sortedKeys = sortedKeys, buildAPI = buildAPI,
    onDB = function(set) dbSetters[#dbSetters + 1] = set end,
    setDB = function(db) for i = 1, #dbSetters do dbSetters[i](db) end end,
}
ns.core.onDB(function(db) DB = db end)
