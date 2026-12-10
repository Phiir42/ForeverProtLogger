--[[
    ForeverProtLogger v0.5.3
    ========================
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
local VERSION        = "0.5.3"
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

-- Errors: kept in DB.errors (last 30) and reported once per place per session.
U.reported = {}
function U.error(where, err)
    local msg = tostring(err)
    if DB then
        if type(DB.errors) ~= "table" then DB.errors = {} end
        local list = DB.errors
        list[#list + 1] = { time = time(), date = date("%Y-%m-%d %H:%M:%S"), where = where, msg = msg,
                            addon_version = VERSION, schema_version = SCHEMA_VERSION }
        while #list > 30 do table.remove(list, 1) end
    end
    if DB and DB.debug then
        U.say("|cffff6060error in " .. where .. ":|r " .. msg)
    elseif not U.reported[where] then
        U.reported[where] = true
        U.say("|cffff6060error in " .. where .. ".|r Details: /fpl debug on, then /fpl errors.")
    end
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

-- Deep equality of plain values: the same keys and exactly equal leaves (no rounding, unlike U.json).
function U.same(a, b)
    if type(a) ~= "table" or type(b) ~= "table" then return a == b end
    for k, x in pairs(a) do
        if not U.same(x, b[k]) then return false end
    end
    for k in pairs(b) do
        if a[k] == nil then return false end
    end
    return true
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

local function buildAPI()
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

-- =========================================================================
-- Tooltips
-- =========================================================================
-- C_TooltipInfo first: it returns the tooltip's own lines (confirmed on Forever
-- 2026-12-08 for spells and equipped items).  The hidden GameTooltip is the
-- fallback; on this client another addon adds "ItemID"/"SpellID"/"IconID" lines
-- to it, which are dropped.
--
-- Lines marked v = true are stored but left out of the snapshot hash: they change
-- on their own (durability, sell price, cooldown or time left, the vendor-refund
-- timer) or say nothing about the character (transmog, equipment-manager sets).
Tip.VOLATILE = { "^Durability %d", "^Sell Price", "[Cc]ooldown remaining", "remaining$",
                 "for the next %d", "^Duration:", "for a full refund" }

-- Temporary weapon enchants (oils, stones) show as "<name> (27 min)".  The name is
-- kept in l; the countdown moves to v_left, which the hash ignores.  Patterns come
-- from the client's own format strings when it has them (assumed: not yet seen on
-- Forever), else from the English formats every client uses.
-- A format string such as "%s (%d |4hour:hrs;)" becomes one pattern per grammar
-- choice: "^(.+) %(%d+ hour%)$" and "^(.+) %(%d+ hrs%)$".
function Tip.addFmtPatterns(fmt, list)
    local a, b = fmt:match("|4([^:;]*):([^;]*);")
    if a then
        Tip.addFmtPatterns((fmt:gsub("|4[^;]*;", function() return a end, 1)), list)
        Tip.addFmtPatterns((fmt:gsub("|4[^;]*;", function() return b end, 1)), list)
        return
    end
    local p = fmt:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0")
    p = p:gsub("%%%%s", "(.+)"):gsub("%%%%d", "%%d+")
    list[#list + 1] = "^" .. p .. "$"
end

function Tip.timerPatterns()
    if Tip.timers then return Tip.timers end
    local list = {}
    for _, g in ipairs({ "ITEM_ENCHANT_TIME_LEFT_DAYS", "ITEM_ENCHANT_TIME_LEFT_HOURS",
                         "ITEM_ENCHANT_TIME_LEFT_MIN", "ITEM_ENCHANT_TIME_LEFT_SEC" }) do
        local fmt = _G[g]
        if type(fmt) == "string" and not U.isSecret(fmt) and fmt:find("%s", 1, true) then
            Tip.addFmtPatterns(fmt, list)
        end
    end
    for _, unit in ipairs({ "sec", "min", "hours?", "hrs?", "days?" }) do
        list[#list + 1] = "^(.+) %(%d+ " .. unit .. "%)$"
    end
    Tip.timers = list
    return list
end

-- Marks that need the line order, and the timer split (item tooltips only).
function Tip.finish(lines, kind)
    local item = kind == "inventory" or kind == "bag"
    local header = type(TRANSMOGRIFIED_HEADER) == "string" and U.strip(TRANSMOGRIFIED_HEADER) or nil
    local afterTransmog = false
    for _, ln in ipairs(lines) do
        if afterTransmog then
            ln.v, afterTransmog = true, false                       -- the appearance's name
        elseif ln.l:find("^Transmogrified to:") or (header and header ~= "" and ln.l == header) then
            ln.v = true
            afterTransmog = ln.l:find("^Transmogrified to:%s*$") ~= nil or ln.l == header
        elseif ln.l:find("^Equipment Sets:") then
            ln.v = true
        elseif item and not ln.r and not ln.v then
            for _, pat in ipairs(Tip.timerPatterns()) do
                local name = ln.l:match(pat)
                if name then
                    local s, e = ln.l:find(name, 1, true)
                    ln.v_left = ((ln.l:sub(1, s - 1) .. ln.l:sub(e + 1)):gsub("^%s+", ""):gsub("%s+$", ""))
                    ln.l = name
                    break
                end
            end
        end
    end
    return lines
end

function Tip.isVolatile(l, r)
    for _, pat in ipairs(Tip.VOLATILE) do
        if (l and l:find(pat)) or (r and r:find(pat)) then return true end
    end
    return false
end

function Tip.hex(r, g, b)
    if type(r) ~= "number" or type(g) ~= "number" or type(b) ~= "number" then return nil end
    if U.isSecret(r) or U.isSecret(g) or U.isSecret(b) then return nil end
    local function c(x) return math.max(0, math.min(255, math.floor(x * 255 + 0.5))) end
    return string.format("%02x%02x%02x", c(r), c(g), c(b))
end

function Tip.makeLine(l, r, c)
    l, r = U.text(l), U.text(r)
    if l == "" then l = nil end
    if r == "" then r = nil end
    if not l and not r then return nil end
    if l and r and l:match("^%a+ID$") and r:match("^%d+$") then return nil end   -- injected by another addon
    local line = { l = l or "" }
    if r then line.r = r end
    if c then line.c = c end
    if Tip.isVolatile(l, r) then line.v = true end
    return line
end

function Tip.fromData(data)
    if type(data) ~= "table" or type(data.lines) ~= "table" then return nil end
    local out = {}
    for _, ln in ipairs(data.lines) do
        if type(ln) == "table" then
            local c
            local col = ln.leftColor
            if type(col) == "table" then c = Tip.hex(col.r, col.g, col.b) end   -- leftColor: confirmed on Forever 2026-12-09
            local line = Tip.makeLine(ln.leftText, ln.rightText, c)
            if line then out[#out + 1] = line end
        end
    end
    return out
end

function Tip.scanner()
    if Tip.tip == nil then
        local ok, t = pcall(CreateFrame, "GameTooltip", "FPL_ScanTip", nil, "GameTooltipTemplate")
        Tip.tip = ok and t or false
    end
    return Tip.tip or nil
end

function Tip.scan(method, ...)
    local tip = Tip.scanner()
    if not tip or type(tip[method]) ~= "function" then return nil end
    tip:SetOwner(WorldFrame, "ANCHOR_NONE")
    tip:ClearLines()
    local ok = pcall(tip[method], tip, ...)
    if not ok then tip:Hide(); return nil end
    local out, name, n = {}, tip:GetName(), tip:NumLines()
    if U.isSecret(n) or type(n) ~= "number" then tip:Hide(); return nil end
    for i = 1, n do
        local L, R = _G[name .. "TextLeft" .. i], _G[name .. "TextRight" .. i]
        local lt = L and L:GetText()
        local rt = R and U.truthy(R:IsShown()) and R:GetText()
        local c
        if L and L.GetTextColor then
            local okc, r, g, b = pcall(L.GetTextColor, L)
            if okc then c = Tip.hex(r, g, b) end
        end
        local line = Tip.makeLine(lt, rt, c)
        if line then out[#out + 1] = line end
    end
    tip:Hide()
    return out
end

-- Variants per kind of tooltip, in order of preference.  a = named arguments.
Tip.VARIANTS = {
    spellbook = {
        { label = "C_TooltipInfo.GetSpellBookItem", info = "C_TooltipInfo.GetSpellBookItem",   -- confirmed
          args = function(a) return a.slot, a.bank end },
        { label = "GameTooltip:SetSpellBookItem", method = "SetSpellBookItem",                -- confirmed
          args = function(a) return a.slot, a.bank end },
        { label = "C_TooltipInfo.GetSpellByID", info = "C_TooltipInfo.GetSpellByID",           -- confirmed
          need = "spell_id", args = function(a) return a.spell_id end },
    },
    inventory = {
        { label = "C_TooltipInfo.GetInventoryItem", info = "C_TooltipInfo.GetInventoryItem",   -- confirmed
          args = function(a) return a.unit, a.slot end },
        { label = "GameTooltip:SetInventoryItem", method = "SetInventoryItem",                -- confirmed
          args = function(a) return a.unit, a.slot end },
    },
    bag = {
        { label = "C_TooltipInfo.GetBagItem", info = "C_TooltipInfo.GetBagItem",               -- confirmed 2026-12-09
          args = function(a) return a.bag, a.slot end },
        { label = "GameTooltip:SetBagItem", method = "SetBagItem",                            -- confirmed 2026-12-09
          args = function(a) return a.bag, a.slot end },
        { label = "C_TooltipInfo.GetHyperlink", info = "C_TooltipInfo.GetHyperlink",           -- confirmed 2026-12-09
          need = "link", args = function(a) return a.link end },
        { label = "GameTooltip:SetHyperlink", method = "SetHyperlink",                        -- assumed
          need = "link", args = function(a) return a.link end },
    },
    aura = {
        { label = "C_TooltipInfo.GetUnitBuffByAuraInstanceID", info = "C_TooltipInfo.GetUnitBuffByAuraInstanceID",
          need = "instance", only = "HELPFUL", args = function(a) return a.unit, a.instance, a.filter end },   -- confirmed 2026-12-09
        { label = "C_TooltipInfo.GetUnitDebuffByAuraInstanceID", info = "C_TooltipInfo.GetUnitDebuffByAuraInstanceID",
          need = "instance", only = "HARMFUL", args = function(a) return a.unit, a.instance, a.filter end },  -- assumed
        { label = "C_TooltipInfo.GetUnitAura", info = "C_TooltipInfo.GetUnitAura",                         -- confirmed 2026-12-09
          args = function(a) return a.unit, a.index, a.filter end },
        { label = "GameTooltip:SetUnitAura", method = "SetUnitAura",                                     -- confirmed 2026-12-09
          args = function(a) return a.unit, a.index, a.filter end },
    },
}

-- Returns the lines and the label of the variant that produced them, or nil, "none".
function Tip.get(kind, a)
    for _, v in ipairs(Tip.VARIANTS[kind] or {}) do
        local usable = (not v.need or (not U.isSecret(a[v.need]) and a[v.need] ~= nil))
                       and (not v.only or v.only == a.filter)
        if usable then
            local lines
            if v.info then
                local f = U.resolve(v.info)
                if type(f) == "function" then
                    local ok, data = pcall(f, v.args(a))
                    if ok then lines = Tip.fromData(data) end
                end
            else
                lines = Tip.scan(v.method, v.args(a))
            end
            if lines and #lines > 0 then return Tip.finish(lines, kind), v.label end
        end
    end
    return nil, "none"
end

-- =========================================================================
-- Copy popup: ScrollFrame + multi-line EditBox (from MidnightGatherLogger)
-- =========================================================================
-- CopyToClipboard is restricted, so the user selects all and copies.
-- The popup worked on Forever in 0.1.x (the probe output was copied from it); which
-- of the branches below built it was not recorded, so UI.template keeps it and
-- the probe prints it.
function UI.build()
    local f
    local ok = pcall(function()
        f = CreateFrame("Frame", "FPL_ExportFrame", UIParent, "BasicFrameTemplateWithInset")
    end)
    UI.template = "BasicFrameTemplateWithInset"
    if not ok or not f then
        ok = pcall(function()
            f = CreateFrame("Frame", "FPL_ExportFrame", UIParent, "BackdropTemplate")
        end)
        UI.template = "BackdropTemplate"
        if not ok or not f then f = CreateFrame("Frame", "FPL_ExportFrame", UIParent); UI.template = "plain frame" end
        if f.SetBackdrop then
            pcall(f.SetBackdrop, f, {
                bgFile = "Interface\\DialogFrame\\UI-DialogBox-Background",
                edgeFile = "Interface\\DialogFrame\\UI-DialogBox-Border",
                tile = true, tileSize = 32, edgeSize = 32,
                insets = { left = 8, right = 8, top = 8, bottom = 8 } })
        end
        local close = CreateFrame("Button", nil, f, "UIPanelCloseButton")
        close:SetPoint("TOPRIGHT", -4, -4)
    end
    f:SetSize(640, 460)
    f:SetPoint("CENTER")
    f:SetFrameStrata("DIALOG")
    f:SetMovable(true); f:EnableMouse(true); f:SetClampedToScreen(true)
    f:RegisterForDrag("LeftButton")
    f:SetScript("OnDragStart", f.StartMoving)
    f:SetScript("OnDragStop", f.StopMovingOrSizing)

    local title = f.TitleText
    if not title then
        title = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
        title:SetPoint("TOP", 0, -10)
    end
    f.title = title

    local instr = f:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
    instr:SetPoint("TOP", 0, -28)
    instr:SetText("Click the text, Ctrl+A to select all, Ctrl+C to copy. Esc closes.")

    local scroll = CreateFrame("ScrollFrame", "FPL_ExportScroll", f, "UIPanelScrollFrameTemplate")
    scroll:SetPoint("TOPLEFT", 14, -48)
    scroll:SetPoint("BOTTOMRIGHT", -34, 14)

    local edit = CreateFrame("EditBox", nil, scroll)
    edit:SetMultiLine(true)
    edit:SetFontObject("ChatFontNormal")
    edit:SetAutoFocus(false)
    edit:SetWidth(580)
    edit:SetMaxLetters(0)
    if edit.SetMaxBytes then edit:SetMaxBytes(0) end
    edit:SetScript("OnEscapePressed", function() f:Hide() end)
    scroll:SetScrollChild(edit)
    f.edit = edit
    if type(UISpecialFrames) == "table" then table.insert(UISpecialFrames, "FPL_ExportFrame") end   -- Esc closes it
    return f
end

-- Show text that is already safe for an EditBox (no "|" markup).
function UI.showText(titleText, text)
    local ok, err = pcall(function()
        if not UI.popup then UI.popup = UI.build() end
        UI.popup.title:SetText(titleText)
        UI.popup.edit:SetText(text)
        UI.popup.edit:HighlightText(0, -1)
        UI.popup.edit:SetCursorPosition(0)
        UI.popup.edit:SetFocus()
        UI.popup:Show()
    end)
    if not ok then U.say("|cffff6060popup failed:|r " .. tostring(err)) end
    return ok
end

-- Show lines of game text: every "|" is doubled so the popup shows it raw.
function UI.showLines(titleText, lines)
    local esc = {}
    for i, l in ipairs(lines) do esc[i] = U.escapePipes(l) end
    if not UI.showText(titleText, table.concat(esc, "\n")) then
        U.say("printing to chat instead.")
        for _, l in ipairs(lines) do print(l) end
    end
end

-- =========================================================================
-- Events
-- =========================================================================
Ev.frame = CreateFrame("Frame", ADDON_NAME .. "Frame")
Ev.frame:RegisterEvent("PLAYER_LOGIN")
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

Ev.DEFAULT_SETTINGS = { autolog = true, keep_pulls = 300, keep_full_snapshots = 20, keep_snapshots = 200,
                        keep_texts = 3000, threat = true, threat_max_samples = 600, keep_threat_pulls = 100 }

-- Schema 1 (0.1.x) held only debug, probe, probe_cleu, schema_version and
-- addon_version; those are kept and the rest is added with defaults.
function Ev.migrate(db)
    local from = tonumber(db.schema_version) or 0
    if type(db.settings) ~= "table" then db.settings = {} end
    for k, v in pairs(Ev.DEFAULT_SETTINGS) do
        if db.settings[k] == nil then db.settings[k] = v end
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
        U.say(string.format("|cffff6060SavedVariables are from a newer version (schema %d).|r "
            .. "Nothing will be saved this session; install the newer addon again.", from))
        DB = { debug = ForeverProtLoggerDB.debug == true, settings = {}, detached = true }
        if type(ForeverProtLoggerDB.settings) == "table" then
            for k, v in pairs(ForeverProtLoggerDB.settings) do DB.settings[k] = v end
        end
    else
        DB = ForeverProtLoggerDB
    end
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
    if event == "PLAYER_LOGIN" then
        local ok, err = pcall(Ev.login)
        if not ok then
            U.say("|cffff6060failed to start:|r " .. tostring(err))
            if DB then U.error("login", err) end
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

-- =========================================================================
-- Snapshots
-- =========================================================================
Snap.SECTIONS = { "header", "stats", "auras", "talents", "spellbook", "equipped", "bags" }
Snap.loginScheduled, Snap.loginDone = false, false
Snap.auto = {}             -- reasons waiting for the debounce timer
Snap.pending = nil         -- reasons queued during combat
Snap.pendingOpts = nil
Snap.unsaved = 0           -- snapshots stored since login (not on disk until /reload)
Snap.cur = nil             -- the snapshot being captured
Snap.retryWanted = false   -- set when item data or talents were not ready

function Snap.inCombat()
    if Pulls.cur then return true end                    -- between PLAYER_REGEN_DISABLED and _ENABLED
    local a = U.get("InCombatLockdown")                  -- confirmed on Forever 2026-12-09
    local b = U.get("UnitAffectingCombat", "player")     -- confirmed on Forever 2026-12-09
    return U.truthy(a) or U.truthy(b)
end

function Snap.note(msg)
    if Snap.cur then Snap.cur.missing[#Snap.cur.missing + 1] = msg end
end

function Snap.retry(msg)
    Snap.note(msg)
    Snap.retryWanted = true
end

function Snap.noteApi(kind, label)
    if not Snap.cur or not label then return end
    local m = Snap.cur.api[kind]
    if not m then m = {}; Snap.cur.api[kind] = m end
    m[label] = (m[label] or 0) + 1
end

function Snap.instanceInfo()
    local ok, _, r = U.pcallRaw("GetInstanceInfo")           -- confirmed on Forever 2026-12-08
    if not ok then return nil end
    local c = U.clean
    return { name = U.text(r[1]), type = c(r[2]), difficulty_id = c(r[3]), difficulty_name = U.text(r[4]),
             max_players = c(r[5]), map_id = c(r[8]) }
end

function Snap.header()
    local h = {}
    h.name = U.text(U.get("UnitName", "player"))             -- confirmed
    h.realm = U.text(U.get("GetRealmName"))                  -- confirmed 2026-12-09: "" on Forever
    h.guid = U.text(U.get("UnitGUID", "player"))             -- confirmed
    h.level = U.get("UnitLevel", "player")                   -- confirmed
    local okC, _, c = U.pcallRaw("UnitClass", "player")      -- confirmed
    if okC then h.class, h.class_file, h.class_id = U.text(c[1]), U.clean(c[2]), U.clean(c[3]) end
    h.race = U.text(U.get("UnitRace", "player"))             -- confirmed on Forever 2026-12-09
    h.faction = U.text(U.get("UnitFactionGroup", "player"))  -- confirmed on Forever 2026-12-09
    h.zone = U.text(U.get("GetRealZoneText"))                -- confirmed on Forever 2026-12-09
    h.subzone = U.text(U.get("GetSubZoneText"))              -- confirmed on Forever 2026-12-09
    h.map_id = U.get("C_Map.GetBestMapForUnit", "player")    -- confirmed 2026-12-09 (nil inside Zul'Farrak)
    local okI, _, inst = U.pcallRaw("IsInInstance")          -- confirmed
    h.in_instance = okI and U.truthy(inst[1]) or false       -- secret counts as false
    if h.in_instance then h.instance = Snap.instanceInfo() end
    h.out_of_combat = not Snap.inCombat()
    local hp, hpMax = U.get("UnitHealth", "player"), U.get("UnitHealthMax", "player")   -- UnitHealth: hidden on Forever, even out of combat (2026-12-09)
    h.health, h.health_max = hp, hpMax
    if type(hp) == "number" and type(hpMax) == "number" then h.full_health = hp >= hpMax
    else h.full_health = "unknown" end
    h.mana_max = U.get("UnitPowerMax", "player", 0)          -- confirmed
    local mp = U.get("UnitPower", "player", 0)               -- secret on Forever (confirmed 2026-12-08)
    if type(mp) == "number" and type(h.mana_max) == "number" then h.full_mana = mp >= h.mana_max
    else h.full_mana = "unknown" end
    h.mounted = U.truthy(U.get("IsMounted"))                 -- confirmed on Forever 2026-12-09
    h.resting = U.truthy(U.get("IsResting"))                 -- confirmed on Forever 2026-12-09
    local okB, _, b = U.pcallRaw("GetBuildInfo")             -- confirmed
    if okB then
        h.build = { version = U.clean(b[1]), build = U.clean(b[2]), date = U.clean(b[3]), interface = U.clean(b[4]) }
    end
    return h
end

-- CR_* constants by value (confirmed on Forever 2026-12-08: CR_DEFENSE_SKILL = 2,
-- CR_DODGE = 3, CR_PARRY = 4, CR_BLOCK = 5, CR_HIT_MELEE = 6, CR_HIT_SPELL = 8,
-- CR_CRIT_MELEE = 9, CR_CRIT_SPELL = 11, CR_HASTE_MELEE = 18, CR_EXPERTISE = 24).
Snap.CR_NAMES = {
    "CR_WEAPON_SKILL", "CR_DEFENSE_SKILL", "CR_DODGE", "CR_PARRY", "CR_BLOCK", "CR_HIT_MELEE",
    "CR_HIT_RANGED", "CR_HIT_SPELL", "CR_CRIT_MELEE", "CR_CRIT_RANGED", "CR_CRIT_SPELL",
    "CR_HIT_TAKEN_MELEE", "CR_HIT_TAKEN_RANGED", "CR_HIT_TAKEN_SPELL", "CR_CRIT_TAKEN_MELEE",
    "CR_CRIT_TAKEN_RANGED", "CR_CRIT_TAKEN_SPELL", "CR_HASTE_MELEE", "CR_HASTE_RANGED",
    "CR_HASTE_SPELL", "CR_WEAPON_SKILL_MAINHAND", "CR_WEAPON_SKILL_OFFHAND",
    "CR_WEAPON_SKILL_RANGED", "CR_EXPERTISE", "CR_ARMOR_PENETRATION", "CR_MASTERY",
}

function Snap.crNames()
    if not Snap.crMap then
        local m = {}
        for _, name in ipairs(Snap.CR_NAMES) do
            local v = _G[name]
            if type(v) == "number" and not U.isSecret(v) and m[v] == nil then m[v] = name end
        end
        Snap.crMap = m
    end
    return Snap.crMap
end

-- Sheet stats as the raw API returns (positions documented in the README).
-- All calls confirmed on Forever: 2026-12-08, or 2026-12-09 where marked.
function Snap.stats()
    local s = { UnitStat = {}, GetSpellCritChance = {}, GetSpellBonusDamage = {}, UnitResistance = {}, ratings = {} }
    for i = 1, 5 do s.UnitStat[i] = U.raw("UnitStat", "player", i) end
    s.UnitArmor = U.raw("UnitArmor", "player")
    s.UnitDefenseSkill = U.raw("UnitDefenseSkill", "player")            -- confirmed on Forever 2026-12-09: 234, 30
    s.UnitAttackPower = U.raw("UnitAttackPower", "player")
    s.UnitDamage = U.raw("UnitDamage", "player")
    s.UnitAttackSpeed = U.raw("UnitAttackSpeed", "player")
    s.UnitHealthMax = U.raw("UnitHealthMax", "player")
    s.UnitPowerMax = U.raw("UnitPowerMax", "player", 0)
    for _, name in ipairs({ "GetDodgeChance", "GetParryChance", "GetBlockChance", "GetShieldBlock",
                            "GetCritChance", "GetHitModifier", "GetSpellHitModifier",
                            "GetSpellBonusHealing", "GetManaRegen", "GetExpertise" }) do
        s[name] = U.raw(name)
    end
    s.GetExpertisePercent = U.raw("GetExpertisePercent")                 -- confirmed on Forever 2026-12-09: 0, 0, 0
    for school = 1, 7 do
        s.GetSpellCritChance[school] = U.raw("GetSpellCritChance", school)
        s.GetSpellBonusDamage[school] = U.raw("GetSpellBonusDamage", school)
    end
    for school = 0, 6 do s.UnitResistance[school + 1] = U.raw("UnitResistance", "player", school) end
    local names = Snap.crNames()
    for i = 1, 30 do
        local rating, bonus = U.get("GetCombatRating", i), U.get("GetCombatRatingBonus", i)
        local nz = (type(rating) == "number" and rating ~= 0) or (type(bonus) == "number" and bonus ~= 0)
                   or rating == "<secret>" or bonus == "<secret>"
        if nz then s.ratings[#s.ratings + 1] = { index = i, name = names[i], rating = rating, bonus = bonus } end
    end
    Snap.noteApi("defense", s.UnitDefenseSkill == "<missing>" and "UnitDefenseSkill missing" or "UnitDefenseSkill")
    return s
end

-- Auras on the player, helpful then harmful.  All 40 indexes are read: the list
-- can have nil holes.  Sorted by spell ID so the order doesn't change the hash.
function Snap.auras()
    local list, now = {}, GetTime()
    for _, filter in ipairs({ "HELPFUL", "HARMFUL" }) do
        for i = 1, 40 do
            local ok, a = pcall(API.GetAura, "player", i, filter)      -- confirmed on Forever 2026-12-08
            if ok and type(a) == "table" then
                local r = { filter = filter, v_index = i, spell_id = U.clean(a.spellID), name = U.text(a.name),
                            source = U.clean(a.sourceUnit), from_player = U.clean(a.fromPlayer),
                            stacks = U.clean(a.count), duration = U.clean(a.duration),
                            v_expiration = U.clean(a.expirationTime), v_instance = U.clean(a.auraInstanceID),
                            points = U.clean(a.points) }
                r.mine = (r.source == "player")
                if type(r.v_expiration) == "number" and r.v_expiration > 0 then
                    r.v_remaining = U.round(r.v_expiration - now, 1)
                end
                if type(r.spell_id) == "number" then
                    r.rank = U.text(U.get("C_Spell.GetSpellSubtext", r.spell_id))       -- confirmed
                    r.desc = U.text(U.get("C_Spell.GetSpellDescription", r.spell_id))   -- confirmed
                end
                local instance = (not U.isSecret(a.auraInstanceID)) and a.auraInstanceID or nil
                local lines, label = Tip.get("aura", { unit = "player", index = i, filter = filter,
                                                       instance = instance })
                r.tooltip = lines
                Snap.noteApi("aura_tooltip", label)
                list[#list + 1] = r
            end
        end
    end
    table.sort(list, function(x, y)
        if x.filter ~= y.filter then return x.filter > y.filter end        -- HELPFUL first
        local ix, iy = tonumber(x.spell_id) or 0, tonumber(y.spell_id) or 0
        if ix ~= iy then return ix < iy end
        return tostring(x.source) < tostring(y.source)
    end)
    return list
end

-- ---- Talents ------------------------------------------------------------------
-- Forever has one trait tree (1100, 51 nodes; confirmed 2026-12-08).  The chain
-- GetActiveConfigID > GetConfigInfo > GetTreeNodes > GetNodeInfo > GetEntryInfo >
-- GetDefinitionInfo > C_Spell.GetSpellInfo gave the names of the 14 ranked talents
-- in the probe; unranked nodes' names come the same way (2026-12-09: 51 of 51 named).
Snap.TAB_NAMES = { PALADIN = { "Holy", "Protection", "Retribution" } }

function Snap.talentNode(configID, nodeID)
    local ni = U.get("C_Traits.GetNodeInfo", configID, nodeID)
    if type(ni) ~= "table" then return nil end
    local n = { node_id = U.clean(nodeID), max_rank = ni.maxRanks, x = ni.posX, y = ni.posY,
                group_ids = ni.groupIDs, type = ni.type, visible = ni.isVisible }
    -- GetNodeInfo has several rank fields.  currentRank gave the right 37 points in
    -- probe 0.1.3; which field moves while a talent pick is staged but not applied
    -- is unknown, so all of them are kept whenever they disagree.
    local raw = { current = ni.currentRank, active = ni.activeRank, purchased = ni.ranksPurchased,
                  increased = ni.ranksIncreased,
                  entry = type(ni.activeEntry) == "table" and ni.activeEntry.rank or nil }
    local rank = raw.current
    if type(rank) ~= "number" then rank = raw.active end
    if type(rank) ~= "number" then rank = raw.purchased end
    if type(rank) == "number" then
        n.rank = rank
    else
        n.rank = 0
        Snap.note("talent node " .. tostring(n.node_id) .. ": rank unreadable (" .. tostring(rank) .. ")")
    end
    for k, v in pairs(raw) do
        if v ~= nil and v ~= n.rank and not (k == "increased" and v == 0) then n.rank_raw = raw; break end
    end
    local entryID = type(ni.activeEntry) == "table" and ni.activeEntry.entryID or nil
    if type(entryID) ~= "number" and type(ni.entryIDs) == "table" then entryID = ni.entryIDs[1] end
    n.entry_id = entryID
    if type(entryID) ~= "number" then return n end
    local ei = U.get("C_Traits.GetEntryInfo", configID, entryID)
    if type(ei) == "table" and type(ei.definitionID) == "number" then
        n.definition_id = ei.definitionID
        local di = U.get("C_Traits.GetDefinitionInfo", ei.definitionID)
        if type(di) == "table" then
            n.spell_id = di.spellID or di.overriddenSpellID
            local name
            if type(n.spell_id) == "number" then
                local si = U.get("C_Spell.GetSpellInfo", n.spell_id)
                name = type(si) == "table" and si.name or nil
                n.desc = U.text(U.get("C_Spell.GetSpellDescription", n.spell_id))
            end
            n.name = U.text(name or di.overrideName)
        end
    end
    -- Rank-specific text (confirmed on Forever 2026-12-09).  Tooltip numbers are parsed in Python.
    n.desc_rank = U.text(U.get("C_Traits.GetTraitDescription", entryID, math.max(n.rank, 1)))
    return n
end

-- Tabs: the client has no tab API, so tabs are taken to be the clusters of node
-- x positions (assumed; the probe's Prot nodes sit at x 5020-6820 and the Ret
-- nodes at 9080-10880).  Python can recompute them from x.
function Snap.talentTabs(t)
    local xs = {}
    for _, n in ipairs(t.nodes) do if type(n.x) == "number" then xs[#xs + 1] = n.x end end
    table.sort(xs)
    local bounds = {}
    for _, x in ipairs(xs) do
        local b = bounds[#bounds]
        if b and x - b.max <= 1200 then b.max = x else bounds[#bounds + 1] = { min = x, max = x } end
    end
    local names = Snap.TAB_NAMES[Snap.classFile or ""]
    if not names or #names ~= #bounds then names = nil end
    for i, b in ipairs(bounds) do
        t.tabs[i] = { index = i, name = names and names[i] or ("Tab " .. i), points = 0, min_x = b.min, max_x = b.max }
    end
    local total = 0
    for _, n in ipairs(t.nodes) do
        if type(n.x) == "number" then
            for i, b in ipairs(bounds) do
                if n.x >= b.min and n.x <= b.max then n.tab = i; break end
            end
        end
        if n.tab then t.tabs[n.tab].points = t.tabs[n.tab].points + n.rank end
        total = total + n.rank
    end
    t.points = total
    local parts = {}
    for i, tab in ipairs(t.tabs) do parts[i] = tostring(tab.points) end
    t.summary = table.concat(parts, "/")
    t.tab_source = "assumed: tabs are clusters of node x positions (gap > 1200), named left to right"
    table.sort(t.nodes, function(a, b)
        local ta, tb = a.tab or 99, b.tab or 99
        if ta ~= tb then return ta < tb end
        local ya, yb = tonumber(a.y) or 0, tonumber(b.y) or 0
        if ya ~= yb then return ya < yb end
        local xa, xb = tonumber(a.x) or 0, tonumber(b.x) or 0
        if xa ~= xb then return xa < xb end
        return (tonumber(a.node_id) or 0) < (tonumber(b.node_id) or 0)
    end)
end

function Snap.talents()
    local t = { nodes = {}, tabs = {}, tree_ids = {} }
    local okC, _, c = U.pcallRaw("UnitClass", "player")
    Snap.classFile = okC and U.clean(c[2]) or nil
    local configID = U.get("C_ClassTalents.GetActiveConfigID")         -- confirmed (268209)
    if type(configID) ~= "number" then Snap.retry("talents: no active trait config yet"); return t end
    t.config_id = configID
    t.spec_index = U.get("C_SpecializationInfo.GetSpecialization")     -- confirmed (1)
    t.unspent = U.raw("GetNumUnspentTalents")                          -- confirmed on Forever 2026-12-09: 0
    local ci = U.get("C_Traits.GetConfigInfo", configID)               -- confirmed
    if type(ci) ~= "table" or type(ci.treeIDs) ~= "table" then
        Snap.retry("talents: GetConfigInfo returned nothing"); return t
    end
    for _, treeID in ipairs(ci.treeIDs) do
        t.tree_ids[#t.tree_ids + 1] = treeID
        local g = U.get("C_Traits.GetGroupDisplayInfoByTreeID", treeID)   -- confirmed 2026-12-09; diagnostic only
        if g ~= nil then t.groups_raw = g end
        local nodes = U.get("C_Traits.GetTreeNodes", treeID)
        if type(nodes) == "table" then
            for _, nodeID in ipairs(nodes) do
                local n = Snap.talentNode(configID, nodeID)
                if n then t.nodes[#t.nodes + 1] = n end
            end
        end
    end
    if #t.nodes == 0 then Snap.retry("talents: no nodes"); return t end
    -- Picks made in the talent UI but not applied (confirmed on Forever 2026-12-09:
    -- false with none pending).  Such a snapshot is kept but marked incomplete.
    t.staged = U.get("C_Traits.ConfigHasStagedChanges", configID)
    if t.staged == true then Snap.note("talents: talent changes were pending (not applied)") end
    local unnamed, unnamedRanked = 0, 0
    for _, n in ipairs(t.nodes) do
        if n.name == nil then
            unnamed = unnamed + 1
            if n.rank > 0 then unnamedRanked = unnamedRanked + 1 end
        end
    end
    t.unnamed = unnamed
    if unnamedRanked > 0 then Snap.note("talents: " .. unnamedRanked .. " ranked node(s) without a name") end
    Snap.talentTabs(t)
    return t
end

-- ---- Spellbook ----------------------------------------------------------------
-- Every slot (each rank of a spell is its own slot; confirmed 2026-12-08: 4 skill
-- lines, 103 slots, Holy Shield Rank 1 = 20925 at slot 49).
-- Returns false if the spellbook couldn't be read whole (a skill line's offset or
-- size was secret, or the line count was unreadable).
function Snap.eachSpellSlot(fn)
    local okN, nTabs = pcall(API.GetNumSpellTabs)
    if not okN or U.isSecret(nTabs) or type(nTabs) ~= "number" then return false end
    local whole = true
    for tab = 1, nTabs do
        local okT, info = pcall(API.GetSpellTabInfo, tab)
        if not okT or type(info) ~= "table" then
            whole = false
            Snap.note("spellbook line " .. tab .. ": unreadable")
        elseif U.isSecret(info.offset) or U.isSecret(info.numSlots) then
            whole = false
            Snap.note("spellbook line " .. tab .. ": offset or size is secret")
        elseif type(info.offset) == "number" and type(info.numSlots) == "number" then
            fn("tab", tab, info)
            local bad = 0
            for slot = info.offset + 1, info.offset + info.numSlots do
                local okS, sp = pcall(API.GetSpellBookItem, slot)
                if not okS then bad = bad + 1
                elseif type(sp) == "table" then fn("slot", tab, sp, slot) end
            end
            if bad > 0 then
                whole = false
                Snap.note(string.format("spellbook line %d: %d slot(s) unreadable", tab, bad))
            end
        else
            whole = false
            Snap.note("spellbook line " .. tab .. ": no offset or size")
        end
    end
    return whole
end

-- The list of spellbook spell IDs, or "" if it couldn't be read whole.
function Snap.spellSig()
    local ids = {}
    local whole = Snap.eachSpellSlot(function(what, _, sp)
        if what == "slot" and type(sp.spellID) == "number" and not U.isSecret(sp.spellID) then
            ids[#ids + 1] = sp.spellID
        end
    end)
    if not whole then return "" end
    return table.concat(ids, ",")
end

function Snap.spellCost(id)
    local ok, costs = pcall(API.GetSpellPowerCost, id)                 -- confirmed
    if not ok or type(costs) ~= "table" then return nil end
    local out = {}
    for _, c in ipairs(costs) do
        if type(c) == "table" then
            out[#out + 1] = { type = U.clean(c.type), name = U.clean(c.name), cost = U.clean(c.cost),
                              min_cost = U.clean(c.minCost) }
        end
    end
    return out
end

function Snap.spellbook()
    local sb, ids, bank = { tabs = {}, spells = {} }, {}, Snap.spellBank()
    local whole = Snap.eachSpellSlot(function(what, tab, x, slot)
        if what == "tab" then
            sb.tabs[#sb.tabs + 1] = { index = tab, name = U.text(x.name), offset = U.clean(x.offset),
                                      count = U.clean(x.numSlots) }
            return
        end
        local r = { slot = slot, tab = tab, name = U.text(x.name), rank = U.text(x.rank), spell_id = U.clean(x.spellID),
                    type = U.clean(x.kind), passive = U.clean(x.passive) }
        if type(r.spell_id) == "number" then
            ids[#ids + 1] = r.spell_id
            r.cost = Snap.spellCost(r.spell_id)
            r.base_cd = U.raw("GetSpellBaseCooldown", r.spell_id)       -- confirmed on Forever 2026-12-09
            local okC, cd = pcall(API.GetSpellCooldown, r.spell_id)     -- confirmed
            if okC and type(cd) == "table" then
                r.v_cooldown = { start = U.clean(cd.start), duration = U.clean(cd.duration) }
            end
        end
        local lines, label = Tip.get("spellbook", { slot = slot, bank = bank, spell_id = r.spell_id })
        r.tooltip = lines
        Snap.noteApi("spell_tooltip", label)
        sb.spells[#sb.spells + 1] = r
    end)
    if not whole or #sb.spells == 0 then
        Snap.note(string.format("spellbook: %d spell(s) read%s", #sb.spells, whole and "" or ", not all lines readable"))
    end
    Snap.lastSpellSig = whole and table.concat(ids, ",") or nil
    return sb
end

-- ---- Items ----------------------------------------------------------------------
Snap.GEAR_CLASS = { [2] = true, [4] = true }                          -- Weapon, Armor
Snap.NOT_GEAR_LOC = { [""] = true, INVTYPE_NON_EQUIP = true, INVTYPE_NON_EQUIP_IGNORE = true,
                      INVTYPE_BAG = true, INVTYPE_QUIVER = true, INVTYPE_AMMO = true }

-- C_Item.GetItemInfo positional returns (confirmed on Forever 2026-12-08):
-- name, link, quality, itemLevel, reqLevel, class, subclass, maxStack, equipLoc,
-- icon, sellPrice, classID, subclassID, bindType, expansionID, setID, isCraftingReagent.
function Snap.itemInfo(link)
    local ok, _, r = U.pcallRaw(API.GetItemInfo, link)
    if not ok or U.isSecret(r[1]) or r[1] == nil then return nil end
    local c = U.clean
    return { name = U.text(r[1]), quality = c(r[3]), item_level = c(r[4]), req_level = c(r[5]),
             class = U.text(r[6]), subclass = U.text(r[7]), max_stack = c(r[8]), equip_loc = c(r[9]),
             icon = c(r[10]), sell_price = c(r[11]), class_id = c(r[12]), subclass_id = c(r[13]),
             bind_type = c(r[14]), expansion = c(r[15]), set_id = c(r[16]) }
end

Snap.RETRIEVING = "Retrieving item information"

function Snap.itemRecord(link, tipKind, tipArgs)
    local r = { link = U.clean(link) }
    local istr = U.itemString(link)
    r.item_string = istr
    if istr then
        for k, v in pairs(U.parseItemString(istr)) do r[k] = v end
    end
    local info = Snap.itemInfo(link)
    if info then
        for k, v in pairs(info) do r[k] = v end
    else
        r.name = type(link) == "string" and U.text(link:match("%[(.-)%]")) or nil
        Snap.retry("item " .. tostring(r.item_id) .. ": item info not cached")
        if type(r.item_id) == "number" then U.pcallRaw("C_Item.RequestLoadItemDataByID", r.item_id) end   -- exists on Forever (2026-12-09)
    end
    r.detailed_ilvl = U.get("C_Item.GetDetailedItemLevelInfo", link)       -- confirmed
    local okS, _, st = U.pcallRaw(API.GetItemStats, link)                   -- confirmed
    if okS and type(st[1]) == "table" then r.stats = U.clean(st[1]) end
    if tipKind then
        local lines, label = Tip.get(tipKind, tipArgs)
        r.tooltip = lines
        Snap.noteApi(tipKind .. "_tooltip", label)
        for _, ln in ipairs(lines or {}) do
            if ln.l == Snap.RETRIEVING or ln.l == RETRIEVING_ITEM_INFO then
                Snap.retry("item " .. tostring(r.item_id) .. ": tooltip not loaded")
                break
            end
        end
    end
    return r
end

-- Equipped items, slots 1-19 (GetInventoryItemLink: confirmed on Forever 2026-12-08).
function Snap.equipped()
    local list = {}
    for slot = 1, 19 do
        local link = U.get("GetInventoryItemLink", "player", slot)
        if type(link) == "string" and link ~= "<secret>" then
            local r = Snap.itemRecord(link, "inventory", { unit = "player", slot = slot })
            r.slot = slot
            local okD, _, d = U.pcallRaw("GetInventoryItemDurability", slot)    -- confirmed on Forever 2026-12-09
            local cur = okD and U.clean(d[1]) or nil
            if cur ~= nil then r.v_durability = { cur = cur, max = U.clean(d[2]) } end
            list[#list + 1] = r
        end
    end
    return list
end

-- One container slot: gear becomes an item record, consumables are counted by
-- item ID, junk and everything else is skipped.
function Snap.containerItem(res, cons, bag, slot, it)
    local link = it.link
    local info = Snap.itemInfo(link)
    local quality = info and info.quality or U.clean(it.quality)
    if quality == 0 then return end                                         -- junk
    local id = U.clean(it.itemID)
    if type(id) ~= "number" then
        local istr = U.itemString(link)
        id = istr and U.parseItemString(istr).item_id or nil
    end
    if not info then
        Snap.retry("bag item " .. tostring(id) .. ": item info not cached")
        if type(id) == "number" then U.pcallRaw("C_Item.RequestLoadItemDataByID", id) end
        return
    end
    if Snap.GEAR_CLASS[info.class_id] and not Snap.NOT_GEAR_LOC[info.equip_loc or ""] then
        local r = Snap.itemRecord(link, "bag", { bag = bag, slot = slot, link = link })
        r.bag, r.bag_slot, r.count = bag, slot, U.clean(it.count)
        res.gear[#res.gear + 1] = r
    elseif info.class_id == 0 and type(id) == "number" then                 -- consumable
        local c = cons[id]
        if not c then
            c = { item_id = id, name = info.name, count = 0, subclass_id = info.subclass_id, subclass = info.subclass }
            local lines = Tip.get("bag", { bag = bag, slot = slot, link = link })
            for _, ln in ipairs(lines or {}) do
                if ln.l:find("^Use:") then c.use = ln.l; break end
            end
            cons[id] = c
        end
        local n = U.clean(it.count)
        c.count = c.count + (type(n) == "number" and n or 1)
    end
end

-- bags: list of { bag = index, kind = name }.
function Snap.scanContainers(bags)
    local res, cons = { scanned = {}, gear = {}, consumables = {} }, {}
    for _, b in ipairs(bags) do
        local okN, n = pcall(API.GetContainerNumSlots, b.bag)               -- confirmed
        n = (okN and type(n) == "number" and not U.isSecret(n)) and n or 0
        if n > 0 then
            res.scanned[#res.scanned + 1] = { bag = b.bag, slots = n, kind = b.kind }
            for slot = 1, n do
                local okI, it = pcall(API.GetContainerItemInfo, b.bag, slot) -- confirmed
                if okI and type(it) == "table" and type(it.link) == "string" and not U.isSecret(it.link) then
                    Snap.containerItem(res, cons, b.bag, slot, it)
                end
            end
        end
    end
    local ids = {}
    for id in pairs(cons) do ids[#ids + 1] = id end
    table.sort(ids)
    for _, id in ipairs(ids) do res.consumables[#res.consumables + 1] = cons[id] end
    return res
end

-- Backpack 0, bags 1..NUM_BAG_SLOTS (4) and the reagent bag (Enum.BagIndex.ReagentBag
-- = 5); all confirmed on Forever 2026-12-08.
function Snap.bagList()
    local nb = type(NUM_BAG_SLOTS) == "number" and NUM_BAG_SLOTS or 4
    local list = {}
    for b = 0, nb do list[#list + 1] = { bag = b, kind = b == 0 and "Backpack" or ("Bag_" .. b) } end
    local rb = Enum and Enum.BagIndex and Enum.BagIndex.ReagentBag
    if type(rb) == "number" and rb > nb then list[#list + 1] = { bag = rb, kind = "ReagentBag" } end
    return list
end

function Snap.bags()
    return Snap.scanContainers(Snap.bagList())
end

-- ---- Capture, hash, store ------------------------------------------------------
-- The hash covers the character, not the moment: v_* keys, volatile tooltip
-- lines, consumable counts, bag positions and the header (except level) are out.
function Snap.hash(s)
    local gear = {}
    for _, it in ipairs(s.bags and s.bags.gear or {}) do gear[#gear + 1] = tostring(it.item_string) end
    table.sort(gear)
    local content = { level = s.header and s.header.level, stats = s.stats, auras = s.auras, talents = s.talents,
                      spellbook = s.spellbook, equipped = s.equipped, gear = gear }
    return U.hash(U.json(content, U.CANON))
end

function Snap.capture(reason)
    local s = { schema_version = SCHEMA_VERSION, addon_version = VERSION, reason = reason, time = time(),
                date = date("%Y-%m-%d %H:%M:%S"), complete = true, missing = {}, api = {} }
    Snap.cur, Snap.retryWanted = s, false
    for _, name in ipairs(Snap.SECTIONS) do
        local ok, res = pcall(Snap[name])
        if ok then
            s[name] = res
        else
            s.missing[#s.missing + 1] = name .. " failed: " .. tostring(res)
            U.error("snapshot " .. name, res)
        end
    end
    Snap.cur = nil
    s.complete = #s.missing == 0
    s.bank_seen = DB.bank and DB.bank.time or nil
    s.hash = Snap.hash(s)
    return s
end

-- ---- Text archive ------------------------------------------------------------
-- Every distinct text a stored snapshot holds (item and spell tooltips, talent
-- and buff descriptions) is also kept once in DB.texts, with the first and last
-- snapshot it was seen in.  Slimming old snapshots then loses no text: an old
-- snapshot's texts are found by item string or spell/entry ID and its id or time.
-- Volatile lines (v = true) and v_* fields are left out.
function Snap.stableLines(lines)
    if type(lines) ~= "table" then return nil end
    local out = {}
    for _, ln in ipairs(lines) do
        if type(ln) == "table" and not ln.v then out[#out + 1] = { l = ln.l, r = ln.r, c = ln.c } end
    end
    return out
end

function Snap.keepText(kind, idKey, rec, s)
    local key = tostring(idKey) .. "#" .. U.hash(U.json(rec, U.CANON)):sub(1, 8)
    local store = DB.texts[kind]
    local e = store[key]
    if e then
        if (tonumber(e.last) or 0) < s.id then e.last, e.last_time = s.id, s.time end
    else
        rec.first, rec.first_time, rec.last, rec.last_time = s.id, s.time, s.id, s.time
        store[key] = rec
    end
end

function Snap.archive(s)
    local function item(it)
        if it.item_string and it.tooltip then
            Snap.keepText("item", it.item_string, { item_string = it.item_string, name = it.name,
                                                     lines = Snap.stableLines(it.tooltip) }, s)
        end
    end
    for _, it in ipairs(s.equipped or {}) do item(it) end
    for _, it in ipairs(s.bags and s.bags.gear or {}) do item(it) end
    for _, sp in ipairs(s.spellbook and s.spellbook.spells or {}) do
        if type(sp.spell_id) == "number" and sp.tooltip then
            Snap.keepText("spell", sp.spell_id, { spell_id = sp.spell_id, name = sp.name, rank = sp.rank,
                                                  lines = Snap.stableLines(sp.tooltip) }, s)
        end
    end
    for _, n in ipairs(s.talents and s.talents.nodes or {}) do
        if type(n.entry_id) == "number" and (n.desc or n.desc_rank) then
            Snap.keepText("talent", n.entry_id .. ":" .. tostring(n.rank), { entry_id = n.entry_id,
                spell_id = n.spell_id, name = n.name, rank = n.rank, desc = n.desc, desc_rank = n.desc_rank }, s)
        end
    end
    for _, a in ipairs(s.auras or {}) do
        if type(a.spell_id) == "number" and (a.tooltip or a.desc) then
            Snap.keepText("aura", a.spell_id, { spell_id = a.spell_id, name = a.name, rank = a.rank, desc = a.desc,
                                                lines = Snap.stableLines(a.tooltip) }, s)
        end
    end
    local cap = math.max(math.floor(tonumber(DB.settings.keep_texts) or 3000), 1)
    for _, store in pairs(DB.texts) do Snap.pruneTexts(store, cap) end
end

-- Over the cap, the texts last seen longest ago go first.
function Snap.pruneTexts(store, cap)
    if type(store) ~= "table" then return end
    local keys = {}
    for k in pairs(store) do keys[#keys + 1] = k end
    if #keys <= cap then return end
    local function last(k) return type(store[k]) == "table" and tonumber(store[k].last) or 0 end
    table.sort(keys, function(a, b)
        local la, lb = last(a), last(b)
        if la ~= lb then return la < lb end
        return tostring(a) < tostring(b)
    end)
    for i = 1, #keys - cap do store[keys[i]] = nil end
end

-- Older snapshots keep header, stats, auras, ranked talents and equipped items
-- (item strings and stats), so gear and level history stay; tooltips, spellbook,
-- bags, raw links and unranked talent nodes go (the texts are in DB.texts).
-- Beyond settings.keep_snapshots the oldest are dropped.
function Snap.slimOld()
    local list = DB.snapshots
    -- At least the newest stays whole: its texts are archived after it is stored.
    local keep = math.max(math.floor(tonumber(DB.settings.keep_full_snapshots) or 20), 1)
    for i = 1, #list - keep do
        local s = list[i]
        if type(s) == "table" and not s.slim then
            s.spellbook, s.bags = nil, nil
            -- Shared with a whole snapshot: a copy of its own, slimmed below (a slim snapshot never points to a
            -- whole one, so slimming that one later can't change this one).
            for _, name in ipairs({ "equipped", "talents" }) do
                if type(s[name]) == "table" and s[name].same_as ~= nil then s[name] = U.copy(Snap.section(s, name)) end
            end
            for _, it in ipairs(s.equipped or {}) do it.tooltip, it.link = nil, nil end
            for _, a in ipairs(s.auras or {}) do a.tooltip, a.desc = nil, nil end
            if type(s.talents) == "table" then
                s.talents.groups_raw = nil
                local ranked = {}
                for _, n in ipairs(s.talents.nodes or {}) do
                    n.desc, n.desc_rank = nil, nil
                    if type(n.rank) == "number" and n.rank > 0 then ranked[#ranked + 1] = n end
                end
                s.talents.nodes = ranked
            end
            s.slim = true
            if i > 1 then Snap.share(list[i - 1], s) end      -- slim neighbours share their slimmed sections
        end
    end
    local cap = math.max(tonumber(DB.settings.keep_snapshots) or 200, keep, 1)
    while #list > cap do table.remove(list, 1) end
end

-- Shared sections: a large section equal to the next snapshot's is stored once, in the newer snapshot, and the
-- older one holds { same_as = <newer id> } (chains end at the snapshot holding the data, the newest always does).
-- Readers resolve it with Snap.section; the PC exporter resolves it when it loads the file. Lossless: the texts
-- are compared exactly (no canonical form), so a changed durability or tooltip line keeps its own copy.
Snap.SHARED = { "spellbook", "talents", "equipped", "bags" }

function Snap.section(s, name, list)
    local v, seen = s and s[name], 0
    list = list or (DB and DB.snapshots) or {}
    while type(v) == "table" and v.same_as ~= nil and seen < #list do
        seen = seen + 1
        local target
        for i = #list, 1, -1 do
            if type(list[i]) == "table" and list[i].id == v.same_as then target = list[i]; break end
        end
        v = target and target[name]
    end
    if type(v) == "table" and v.same_as ~= nil then return nil end
    return v
end

-- older's sections that equal newer's become references to newer.
function Snap.share(older, newer)
    if type(older) ~= "table" or type(newer) ~= "table" or newer.id == nil or older.slim ~= newer.slim then return end
    for _, name in ipairs(Snap.SHARED) do
        local a, b = older[name], Snap.section(newer, name)
        if type(a) == "table" and a.same_as == nil and type(b) == "table" and U.same(a, b) then
            older[name] = { same_as = newer.id }
        end
    end
end

-- older's references to `gone` (about to be replaced or dropped) take gone's own data back.
function Snap.unshare(older, gone)
    if type(older) ~= "table" or type(gone) ~= "table" then return end
    for _, name in ipairs(Snap.SHARED) do
        local a = older[name]
        if type(a) == "table" and a.same_as ~= nil and a.same_as == gone.id then
            older[name] = Snap.section(gone, name)
        end
    end
end

-- Once per file: share the sections of the snapshots stored before this format, newest first.
function Snap.shareAll()
    local list = DB.snapshots
    if DB.shared_sections then return end
    if Snap.inCombat() then                          -- try again once out of combat
        U.after(10, Snap.shareAll, "shared sections")
        return
    end
    for i = #list - 1, 1, -1 do Snap.share(list[i], list[i + 1]) end
    DB.shared_sections = 1
end

-- Returns "stored" | "replaced" | "removed" | "completed" | "duplicate", and the
-- latest record.  "completed": an incomplete latest snapshot is replaced in place
-- by a complete capture with the same hash.
function Snap.store(s, opts)
    local list = DB.snapshots
    local last = list[#list]
    if opts.replace and type(last) == "table" and last.complete == false then
        local prev = list[#list - 1]
        Snap.unshare(prev, last)
        if type(prev) == "table" and prev.hash == s.hash and not opts.force then
            list[#list] = nil                         -- the completed retry matches the one before
            return "removed", prev
        end
        s.id = last.id
        s.reason = (tostring(last.reason):gsub("%+retry$", "")) .. "+retry"
        list[#list] = s
        Snap.share(prev, s)
        return "replaced", s
    end
    if type(last) == "table" and last.hash == s.hash and not opts.force then
        if last.complete == false and s.complete then
            local prev = list[#list - 1]
            Snap.unshare(prev, last)
            s.id, s.reason = last.id, last.reason
            list[#list] = s
            Snap.share(prev, s)
            return "completed", s
        end
        return "duplicate", last
    end
    s.id = DB.next_id.snapshot
    DB.next_id.snapshot = s.id + 1
    list[#list + 1] = s
    Snap.share(last, s)
    Snap.slimOld()
    return "stored", s
end

-- opts: manual, force, attempt, replace.
function Snap.take(reason, opts)
    opts = opts or {}
    if not DB then return "not ready" end
    if Snap.inCombat() then
        -- Queued until combat ends.  A retry keeps its state, so it still replaces
        -- the incomplete snapshot it belongs to.
        Snap.pending = Snap.pending or {}
        Snap.pending[reason] = true
        local o = Snap.pendingOpts or {}
        Snap.pendingOpts = o
        if opts.manual then o.manual = true end
        if opts.force then o.force = true end
        if opts.replace then o.replace = true end
        o.attempt = math.max(o.attempt or 0, opts.attempt or 0)
        if opts.manual and not opts.replace then U.say("in combat: the snapshot is taken when combat ends.") end
        return "queued"
    end
    local s = Snap.capture(reason)
    local attempt = opts.attempt or 0
    local retry = Snap.retryWanted and attempt < 3
    local status, rec = Snap.store(s, opts)
    if status == "stored" then Snap.unsaved = Snap.unsaved + 1 end
    if status == "stored" or status == "replaced" or status == "completed" then
        local ok, err = pcall(Snap.archive, rec)
        if not ok then U.error("text archive", err) end
    end
    if status == "removed" then
        Snap.unsaved = math.max(0, Snap.unsaved - 1)
        status = "duplicate"
    end
    if status == "completed" then
        if opts.manual then U.say(string.format("snapshot #%d is complete now; nothing else changed.", rec.id))
        else U.dbg(string.format("snapshot #%d completed in place", rec.id)) end
    elseif status == "stored" or status == "replaced" then
        if retry then
            U.dbg(string.format("snapshot #%d incomplete (%d missing); retrying in 3 s", rec.id, #rec.missing))
            if opts.manual and attempt == 0 then
                U.say(string.format("snapshot #%d: some game data isn't loaded yet; retrying in 3 s.", rec.id))
            end
        else
            local extra = rec.complete and ""
                or string.format(" (incomplete: %d part(s) unreadable, listed under missing)", #rec.missing)
            local line = string.format("snapshot #%d saved (%s)%s. %s", rec.id, tostring(rec.reason), extra, U.diskNote())
            if opts.manual or DB.detached then U.say(line) else U.dbg(line) end   -- automatic ones stay out of chat
        end
    elseif status == "duplicate" then
        if opts.manual then
            U.say(string.format("no change since snapshot #%d (%s); nothing stored. /fpl snapshot force stores it anyway.",
                rec.id or 0, tostring(rec.date)))
        else
            U.dbg("snapshot unchanged (" .. tostring(reason) .. ")")
        end
    end
    if retry then
        U.after(3, function()
            Snap.take(reason, { attempt = attempt + 1, replace = true, manual = opts.manual, force = opts.force })
        end, "snapshot retry")
    end
    return status, rec
end

function Snap.joinReasons(set)
    local list = {}
    for k in pairs(set) do list[#list + 1] = k end
    table.sort(list)
    return table.concat(list, "+")
end

-- Automatic triggers share one debounce timer; reasons are joined with "+".
function Snap.request(reason, delay)
    Snap.auto[reason] = true
    U.debounce("snapshot", delay, function()
        local r = Snap.joinReasons(Snap.auto)
        Snap.auto = {}
        if r ~= "" then Snap.take(r) end
    end)
end

Ev.on("PLAYER_ENTERING_WORLD", function()
    if not Snap.loginScheduled then
        Snap.loginScheduled = true
        U.after(8, function()
            Snap.loginDone = true
            Snap.take("login")
            U.after(2, Snap.shareAll, "shared sections")     -- once per file: the snapshots stored before
        end, "login snapshot")
    end
end)
Ev.on("PLAYER_LEVEL_UP", function() if Snap.loginDone then Snap.request("level", 3) end end)
Ev.on("PLAYER_EQUIPMENT_CHANGED", function() if Snap.loginDone then Snap.request("equipment", 2) end end)
for _, ev in ipairs({ "CHARACTER_POINTS_CHANGED", "TRAIT_CONFIG_UPDATED", "PLAYER_TALENT_UPDATE",
                      "ACTIVE_TALENT_GROUP_CHANGED" }) do
    Ev.on(ev, function() if Snap.loginDone then Snap.request("talents", 2) end end)
end
Ev.on("LEARNED_SPELL_IN_SKILL_LINE", function() if Snap.loginDone then Snap.request("spells", 3) end end)
-- SPELLS_CHANGED fires often; only a change in the list of spell IDs counts.
Ev.on("SPELLS_CHANGED", function()
    if not Snap.loginDone then return end
    U.debounce("spellsig", 3, function()
        local sig = Snap.spellSig()
        if sig ~= "" and sig ~= Snap.lastSpellSig then Snap.request("spells", 0.5) end
    end)
end)
Ev.on("PLAYER_REGEN_ENABLED", function()
    if not Snap.pending then return end
    local r, o = Snap.joinReasons(Snap.pending), Snap.pendingOpts or {}
    Snap.pending, Snap.pendingOpts = nil, nil
    U.after(2, function()
        Snap.take(r, { manual = o.manual, force = o.force, replace = o.replace, attempt = o.attempt })
    end, "queued snapshot")
end)

-- =========================================================================
-- Bank (assumed layout until the user opens the bank with this version)
-- =========================================================================
-- Forever's Enum.BagIndex has CharacterBankTab_1..9 = 6..14 and AccountBankTab_1..9
-- = 15..23, and Keyring = -1 (confirmed 2026-12-08), so -1 is never taken to be
-- the bank.  Every enum entry whose key contains "bank" is scanned if it has slots.
Bank.open = false

function Bank.containers()
    local list, seen = {}, {}
    local function add(bag, kind)
        if type(bag) == "number" and not U.isSecret(bag) and not seen[bag] then
            seen[bag] = true
            list[#list + 1] = { bag = bag, kind = kind }
        end
    end
    if Enum and type(Enum.BagIndex) == "table" then
        for k, v in pairs(Enum.BagIndex) do
            if type(k) == "string" and k:lower():find("bank") then add(v, k) end
        end
    end
    if type(BANK_CONTAINER) == "number" and not (Enum and Enum.BagIndex and Enum.BagIndex.Keyring == BANK_CONTAINER) then
        add(BANK_CONTAINER, "BANK_CONTAINER")
    end
    table.sort(list, function(a, b) return a.bag < b.bag end)
    return list
end

function Bank.scan(announce)
    if not Bank.open or Snap.inCombat() then return end
    Snap.cur = { missing = {}, api = {} }          -- collects notes from the item code
    Snap.retryWanted = false
    local res = Snap.scanContainers(Bank.containers())
    local notes = Snap.cur.missing
    Snap.cur = nil
    if #res.scanned > 0 then
        DB.bank = { time = time(), date = date("%Y-%m-%d %H:%M:%S"), addon_version = VERSION,
                    schema_version = SCHEMA_VERSION, containers = res.scanned, gear = res.gear,
                    consumables = res.consumables, missing = notes,
                    layout_source = "assumed: Enum.BagIndex entries whose key contains 'Bank'" }
        if announce then
            U.say(string.format("bank scanned: %d gear item(s) in %d container(s). %s",
                #res.gear, #res.scanned, U.diskNote()))
        end
    else
        Snap.retryWanted = not Bank.retried
        if announce then U.say("no bank containers were readable; retrying once.") end
    end
    if Snap.retryWanted and Bank.open and not Bank.retried then
        Bank.retried = true
        U.after(3, function() if Bank.open then Bank.scan(false) end end, "bank rescan")
    end
    -- Without BANKFRAME_CLOSED (registers on Forever; not yet seen firing) nothing would say the bank closed,
    -- so bag changes would keep rescanning it.
    if Ev.ok.BANKFRAME_CLOSED ~= true and not Snap.retryWanted then Bank.open = false end
end

Ev.on("BANKFRAME_OPENED", function()
    Bank.open, Bank.retried = true, false
    U.debounce("bank-open", 1, function() Bank.scan(true) end)
end)
Ev.on("BANKFRAME_CLOSED", function() Bank.open = false end)                 -- registers on Forever (2026-12-09)
Ev.on("BAG_UPDATE_DELAYED", function()
    if Bank.open then U.debounce("bank", 1, function() if Bank.open then Bank.scan(false) end end) end
end)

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
    local me, guid = UnitName("player"), UnitGUID and UnitGUID("player")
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
    local rec, numericValue, tanking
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
        if numericValue and type(r[1]) == "boolean" then tanking = r[1] end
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
    end
    c.tankingSerial, c.tanking = c.serial, tanking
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

-- Called from Pulls.start (after Pulls.cur, curUp and the token are set).
function Threat.begin(p)
    Threat.cur = nil
    if not (DB.settings.threat and p and Pulls.cur == p) then return end
    local c = { pull = p, token = Pulls.token, up0 = Pulls.curUp or GetTime(), buf = {}, targets = {},
                reads = 0, stored = 0, serial = 0, valueSamples = 0, aggroLosses = 0 }
    Threat.cur = c
    Threat.markTarget(c)
    Threat.read(c)
    Threat.tick(c)
end

-- Called from Pulls.stop: the record goes on the pull.
function Threat.finish(p)
    local c = Threat.cur
    Threat.cur = nil
    if not c or c.pull ~= p then return end
    p.threat = { v = 1, reads = c.reads, stored = c.stored, stop = c.stop,
                 value_samples = c.valueSamples, aggro_losses = c.aggroLosses,
                 samples = table.concat(c.buf, ";"), targets = table.concat(c.targets, ";") }
end

Ev.on("UNIT_THREAT_LIST_UPDATE", function() Threat.request() end)
Ev.on("PLAYER_TARGET_CHANGED", function()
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

-- Both commands report a stopped sampler immediately, even if combat is still under way.
function Threat.describe()
    local text = "threat samples: " .. (DB.settings.threat and "on" or "off")
    local c = Threat.cur
    if c then
        return text .. string.format(", this pull: %d numeric samples, target aggro losses: %d; Righteous Fury at start: %s%s",
            c.valueSamples, c.aggroLosses, Threat.furyAtStart(c.pull), c.stop and (" (stopped: " .. c.stop .. ")") or "")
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
            text = text .. string.format(", %d numeric samples, target aggro losses: %d", t.value_samples, t.aggro_losses)
        end
        text = text .. "; Righteous Fury at start: " .. Threat.furyAtStart(last)
    else
        text = text .. "; no pull with samples yet"
    end
    return text
end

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
        U.say("advanced combat logging is off; the PC log parser needs it (System > Network > Advanced Combat Logging).")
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
            U.say("|cffff6060could not switch combat logging on|r (" .. tostring(why or "state unchanged")
                .. "). Type /combatlog yourself; FPL won't try again this session.")
        end
    elseif not want and DB.autolog_owned then
        if logging then
            local ok, why = Autolog.set(false)
            local now = Autolog.state()
            if ok and now == false then
                U.dbg("combat logging off.")
            elseif not ok or now == true then
                U.say("|cffff6060could not switch combat logging off|r (" .. tostring(why or "state unchanged")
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

-- =========================================================================
-- Probe (debug mode): what exists on this client, with sample returns
-- =========================================================================
function P.line(s) P.out[#P.out + 1] = s end
function P.section(s) P.line(""); P.line("== " .. s .. " ==") end

function P.fmtTable(t, depth)
    if depth > 2 then return "{...}" end
    local keys = sortedKeys(t)
    local parts = {}
    for i, k in ipairs(keys) do
        if i > 40 then parts[#parts + 1] = "...(" .. #keys .. " keys)"; break end
        parts[#parts + 1] = tostring(k) .. "=" .. P.fmtVal(t[k], depth + 1)
    end
    return "{" .. table.concat(parts, ", ") .. "}"
end

function P.fmtVal(v, depth)
    depth = depth or 0
    if U.isSecret(v) then
        local ok, s = pcall(tostring, v)
        if ok and type(s) == "string" and not U.isSecret(s) then return "<secret:" .. s .. ">" end
        return "<secret>"
    end
    local tv = type(v)
    if tv == "nil" then return "nil"
    elseif tv == "string" then return string.format("%q", v)
    elseif tv == "number" then
        if v == math.floor(v) and math.abs(v) < 1e15 then return string.format("%.0f", v) end
        return string.format("%.6g", v)
    elseif tv == "table" then return P.fmtTable(v, depth)
    elseif tv == "boolean" then return tostring(v)
    else return "<" .. tv .. ">" end
end

function P.fmtReturns(n, r)
    if n == 0 then return "(no return values)" end
    local parts = {}
    for i = 1, n do parts[i] = P.fmtVal(r[i]) end
    return table.concat(parts, ", ")
end

-- Call the function at path with the given args; print one line.
function P.call(label, path, ...)
    local fn = U.resolve(path)
    if fn == nil then P.line(label .. ": MISSING"); return nil end
    if type(fn) ~= "function" then P.line(label .. ": exists but is a " .. type(fn)); return nil end
    Ev.currentCall = label
    local ok, n, r = captureCall(pcall(fn, ...))
    Ev.currentCall = nil
    if not ok then P.line(label .. ": ERROR " .. tostring(r[1])); return nil end
    local okF, txt = pcall(P.fmtReturns, n, r)
    P.line(label .. ": " .. (okF and txt or ("FORMAT ERROR " .. tostring(txt))))
    return n, r
end

function P.exists(path)
    local v = U.resolve(path)
    P.line(path .. ": " .. (v == nil and "MISSING" or ("exists (" .. type(v) .. ")")))
    return v ~= nil
end

-- One section; an error ends that section only.
function P.sec(name, fn)
    P.section(name)
    local ok, err = pcall(fn)
    if not ok then P.line("SECTION CRASHED HERE: " .. tostring(err)) end
end

function P.dumpNamespace(nsName)
    local ns = U.resolve(nsName)
    if type(ns) ~= "table" then P.line(nsName .. ": MISSING"); return end
    local keys = {}
    for k, v in pairs(ns) do keys[#keys + 1] = tostring(k) .. (type(v) == "function" and "" or ("(" .. type(v) .. ")")) end
    table.sort(keys)
    P.line(nsName .. " (" .. #keys .. " keys): " .. table.concat(keys, ", "))
end

function P.searchGlobals(patterns)
    for _, pat in ipairs(patterns) do
        local hits = {}
        for k, v in pairs(_G) do
            if type(k) == "string" and type(v) == "function" and k:find(pat) then hits[#hits + 1] = k end
        end
        table.sort(hits)
        if #hits > 60 then
            local n = #hits
            for i = #hits, 61, -1 do hits[i] = nil end
            hits[#hits + 1] = "...(" .. n .. " in all)"
        end
        P.line("global functions matching '" .. pat .. "': " .. (#hits > 0 and table.concat(hits, ", ") or "none"))
    end
end

function P.tipLines(label, fnPath, ...)
    local fn = U.resolve(fnPath)
    if type(fn) ~= "function" then P.line(label .. ": MISSING"); return nil end
    local ok, data = pcall(fn, ...)
    if not ok then P.line(label .. ": ERROR " .. tostring(data)); return nil end
    if U.isSecret(data) or type(data) ~= "table" or U.isSecret(data.lines) or type(data.lines) ~= "table" then
        P.line(label .. ": " .. P.fmtVal(data)); return nil
    end
    P.line(label .. ": " .. #data.lines .. " lines")
    for _, l in ipairs(data.lines) do
        local okL, txt = pcall(function()
            local lt, rt = l.leftText, l.rightText
            if U.isSecret(lt) or U.isSecret(rt) then return "<secret line>" end
            return tostring(lt or "") .. ((rt and rt ~= "") and ("   >> " .. tostring(rt)) or "")
        end)
        P.line("      " .. (okL and txt or "<unreadable line>"))
    end
    return data
end

function P.scanLines(label, method, ...)
    local lines = Tip.scan(method, ...)
    P.line(label .. " -> " .. (lines and (#lines .. " lines (ID lines from other addons dropped)") or "nothing"))
    for _, l in ipairs(lines or {}) do P.line("    " .. l.l .. (l.r and ("   >> " .. l.r) or "")) end
end

function Probe.sections1()
    P.sec("Build", function()
        P.call("GetBuildInfo()", "GetBuildInfo")
        local okB, iface = pcall(function() return select(4, GetBuildInfo()) end)
        P.line("select(4, GetBuildInfo()) = " .. tostring(okB and U.clean(iface) or "ERROR") .. "   (use for ## Interface:)")
        P.line("_VERSION = " .. tostring(_VERSION))
        P.line("WOW_PROJECT_ID = " .. tostring(WOW_PROJECT_ID) .. ", WOW_PROJECT_CLASSIC = " .. tostring(WOW_PROJECT_CLASSIC))
        P.call("GetClassicExpansionLevel()", "GetClassicExpansionLevel")
        P.call("GetExpansionLevel()", "GetExpansionLevel")
    end)
    P.sec("Compatibility layer (confirmed on Forever 2026-12-08)", function()
        local names = {}
        for k in pairs(API_CHOICE) do names[#names + 1] = k end
        table.sort(names)
        for _, k in ipairs(names) do P.line("API." .. k .. " -> " .. API_CHOICE[k]) end
    end)
    P.sec("Stats", function()
        for i = 1, 5 do P.call("UnitStat(player," .. i .. ")", "UnitStat", "player", i) end
        P.call("UnitArmor(player)", "UnitArmor", "player")
        P.call("UnitDefenseSkill(player)", "UnitDefenseSkill", "player")
        P.call("UnitAttackPower(player)", "UnitAttackPower", "player")
        P.call("UnitDamage(player)", "UnitDamage", "player")
        P.call("UnitAttackSpeed(player)", "UnitAttackSpeed", "player")
        P.call("UnitHealthMax(player)", "UnitHealthMax", "player")
        P.call("UnitHealth(player)", "UnitHealth", "player")
        P.call("UnitPowerMax(player,0)", "UnitPowerMax", "player", 0)
        P.call("UnitPower(player,0)", "UnitPower", "player", 0)
        for _, f in ipairs({ "GetDodgeChance", "GetParryChance", "GetBlockChance", "GetShieldBlock", "GetCritChance" }) do
            P.call(f .. "()", f)
        end
        P.call("GetSpellCritChance(2)", "GetSpellCritChance", 2)
        for _, f in ipairs({ "GetHitModifier", "GetSpellHitModifier" }) do P.call(f .. "()", f) end
        P.call("GetSpellBonusDamage(2)", "GetSpellBonusDamage", 2)
        for _, f in ipairs({ "GetSpellBonusHealing", "GetManaRegen", "GetExpertise", "GetExpertisePercent" }) do
            P.call(f .. "()", f)
        end
        local names = Snap.crNames()
        local nz = {}
        for i = 1, 30 do
            local r, b = U.get("GetCombatRating", i), U.get("GetCombatRatingBonus", i)
            if (type(r) == "number" and r ~= 0) or (type(b) == "number" and b ~= 0) then
                nz[#nz + 1] = string.format("%d%s=%s/%s", i, names[i] and ("(" .. names[i] .. ")") or "", tostring(r), tostring(b))
            end
        end
        P.line("GetCombatRating/Bonus(1..30) non-zero: " .. (#nz > 0 and table.concat(nz, ", ") or "none"))
    end)
end

function Probe.sections2()
    P.sec("Talents", function()
        P.call("C_ClassTalents.GetActiveConfigID()", "C_ClassTalents.GetActiveConfigID")
        P.call("C_SpecializationInfo.GetSpecialization()", "C_SpecializationInfo.GetSpecialization")
        P.call("C_SpecializationInfo.GetSpecializationInfo(1)", "C_SpecializationInfo.GetSpecializationInfo", 1)
        P.call("GetNumUnspentTalents()", "GetNumUnspentTalents")
        Snap.cur = { missing = {}, api = {} }
        local okT, t = pcall(Snap.talents)
        Snap.cur = nil
        if not okT then P.line("Snap.talents ERROR " .. tostring(t)); return end
        P.line(string.format("talents: config %s, %d nodes, %s points, summary %s (%s)", tostring(t.config_id),
            #t.nodes, tostring(t.points), tostring(t.summary), tostring(t.tab_source)))
        for _, tab in ipairs(t.tabs) do
            P.line(string.format("  tab %d %s: %d points, x %s-%s", tab.index, tab.name, tab.points, tostring(tab.min_x), tostring(tab.max_x)))
        end
        local shown, named, ranked, rankedNamed, disagree, first = 0, 0, 0, 0, 0, nil
        for _, n in ipairs(t.nodes) do
            if n.name ~= nil then named = named + 1 end
            if n.rank > 0 then
                ranked = ranked + 1
                if n.name ~= nil then rankedNamed = rankedNamed + 1 end
                first = first or n
            end
            if n.rank_raw then disagree = disagree + 1 end
            if n.rank > 0 and shown < 3 then
                shown = shown + 1
                P.line(string.format("  %s %d/%s: desc=%s | desc_rank=%s", tostring(n.name), n.rank, tostring(n.max_rank),
                    P.fmtVal(n.desc), P.fmtVal(n.desc_rank)))
            end
        end
        P.line(string.format("  names: %d of %d nodes named, %d of %d ranked nodes named; rank fields disagree on %d node(s)",
            named, #t.nodes, rankedNamed, ranked, disagree))
        P.call("C_Traits.ConfigHasStagedChanges(config)", "C_Traits.ConfigHasStagedChanges", t.config_id)
        if first then
            -- Every field of one ranked node: which rank fields exist and agree.
            P.call("C_Traits.GetNodeInfo(config," .. tostring(first.node_id) .. ")", "C_Traits.GetNodeInfo",
                t.config_id, first.node_id)
        end
        P.line("  C_Traits.GetGroupDisplayInfoByTreeID: " .. P.fmtVal(t.groups_raw))
    end)
    P.sec("Spells", function()
        local slot, id
        Snap.eachSpellSlot(function(what, _, sp, s)
            if what == "slot" and not slot and U.strip(sp.name) == "Holy Shield" then slot, id = s, sp.spellID end
        end)
        local okN, n = pcall(API.GetNumSpellTabs)
        P.line("spellbook skill lines: " .. (okN and P.fmtVal(n) or "ERROR") .. ", signature length " .. #Snap.spellSig())
        P.line("spell bank used (Enum.SpellBookSpellBank.Player or \"spell\"): " .. P.fmtVal(Snap.spellBank()))
        if not slot then P.line("Holy Shield not found in the spellbook"); return end
        local idTxt = tostring(U.clean(id))
        P.line("Holy Shield: slot " .. slot .. ", spell " .. idTxt)
        P.call("GetSpellBaseCooldown(" .. idTxt .. ")", "GetSpellBaseCooldown", id)
        P.call("C_Spell.GetSpellCooldown(" .. idTxt .. ")", "C_Spell.GetSpellCooldown", id)
        P.tipLines("C_TooltipInfo.GetSpellBookItem(" .. slot .. ")", "C_TooltipInfo.GetSpellBookItem", slot, Snap.spellBank())
    end)
end

function Probe.sections3()
    P.sec("Items and bags", function()
        local link16 = U.get("GetInventoryItemLink", "player", 16)
        local link17 = U.get("GetInventoryItemLink", "player", 17)
        P.line("GetInventoryItemLink(player,17) = " .. P.fmtVal(link17))
        local data = P.tipLines("C_TooltipInfo.GetInventoryItem(player,16)", "C_TooltipInfo.GetInventoryItem", "player", 16)
        if type(data) == "table" and type(data.lines[1]) == "table" and not U.isSecret(data.lines[1]) then
            P.line("  line 1 leftColor = " .. P.fmtVal(data.lines[1].leftColor) .. ", type = " .. P.fmtVal(data.lines[1].type))
        end
        P.call("C_Item.IsEquippableItem(link17)", "C_Item.IsEquippableItem", link17)
        P.exists("C_Item.RequestLoadItemDataByID")
        P.call("GetInventoryItemDurability(17)", "GetInventoryItemDurability", 17)
        P.call("C_Item.GetItemInfo(link16) [reqLevel is the 5th]", "C_Item.GetItemInfo", link16)
        P.tipLines("C_TooltipInfo.GetBagItem(0,1)", "C_TooltipInfo.GetBagItem", 0, 1)
        P.scanLines("GameTooltip:SetBagItem(0,1)", "SetBagItem", 0, 1)
        P.tipLines("C_TooltipInfo.GetHyperlink(link17)", "C_TooltipInfo.GetHyperlink", link17)
        local bags = {}
        for _, b in ipairs(Snap.bagList()) do
            local ok, n = pcall(API.GetContainerNumSlots, b.bag)
            bags[#bags + 1] = b.bag .. "=" .. (ok and P.fmtVal(n) or "ERROR")
        end
        P.line("bag slots: " .. table.concat(bags, ", "))
        local bank = {}
        for _, b in ipairs(Bank.containers()) do
            local ok, n = pcall(API.GetContainerNumSlots, b.bag)
            bank[#bank + 1] = b.kind .. "(" .. b.bag .. ")=" .. (ok and P.fmtVal(n) or "ERROR")
        end
        P.line("bank containers (bank " .. (Bank.open and "open" or "closed") .. "): " .. table.concat(bank, ", "))
    end)
    P.sec("Auras", function()
        local okA, a = pcall(API.GetAura, "player", 1, "HELPFUL")
        if not okA or type(a) ~= "table" then P.line("no helpful aura at index 1"); return end
        P.line("aura 1: " .. P.fmtVal(a.name) .. " " .. P.fmtVal(a.spellID) .. " instance " .. P.fmtVal(a.auraInstanceID))
        P.tipLines("C_TooltipInfo.GetUnitBuffByAuraInstanceID(player,inst)", "C_TooltipInfo.GetUnitBuffByAuraInstanceID",
            "player", a.auraInstanceID, "HELPFUL")
        P.tipLines("C_TooltipInfo.GetUnitAura(player,1,HELPFUL)", "C_TooltipInfo.GetUnitAura", "player", 1, "HELPFUL")
        P.scanLines("GameTooltip:SetUnitAura(player,1,HELPFUL)", "SetUnitAura", "player", 1, "HELPFUL")
    end)
    P.sec("Unit, zone and combat state", function()
        for _, f in ipairs({ "IsMounted", "IsResting", "GetRealZoneText", "GetSubZoneText", "GetRealmName",
                             "InCombatLockdown", "LoggingCombat", "IsInInstance", "GetInstanceInfo" }) do
            P.call(f .. "()", f)
        end
        P.call("UnitRace(player)", "UnitRace", "player")
        P.call("UnitFactionGroup(player)", "UnitFactionGroup", "player")
        P.call("UnitAffectingCombat(player)", "UnitAffectingCombat", "player")
        P.call("C_Map.GetBestMapForUnit(player)", "C_Map.GetBestMapForUnit", "player")
        P.call("GetCVar(advancedCombatLogging)", "GetCVar", "advancedCombatLogging")
        P.exists("StaticPopup_Show")
        P.exists("StaticPopupDialogs")
        P.call("C_DamageMeter.IsDamageMeterAvailable()", "C_DamageMeter.IsDamageMeterAvailable")
        P.call("C_DamageMeter.GetAvailableCombatSessions()", "C_DamageMeter.GetAvailableCombatSessions")
        P.restrictions()
        P.call("C_Secrets.ShouldUnitPowerBeSecret(player)", "C_Secrets.ShouldUnitPowerBeSecret", "player")
        P.call("UnitDetailedThreatSituation(player,target)", "UnitDetailedThreatSituation", "player", "target")
        P.searchGlobals({ "Defense" })
    end)
end

function Probe.sections4()
    P.sec("Recorder state", function()
        if DB.detached then P.line("DETACHED: the SavedVariables file is from a newer schema; nothing is saved") end
        P.line("settings: " .. P.fmtVal(DB.settings))
        P.line("clock anchor: " .. P.fmtVal(Clock.anchor))
        if not UI.popup then                                    -- built now so the template shows
            local okB, f = pcall(UI.build)
            if okB and f then UI.popup = f; f:Hide() end
        end
        P.line("copy popup built with: " .. tostring(UI.template or "nothing (build failed)"))
        local counts = {}
        for _, kind in ipairs({ "item", "spell", "talent", "aura" }) do
            local c = 0
            for _ in pairs(DB.texts[kind] or {}) do c = c + 1 end
            counts[#counts + 1] = kind .. " " .. c
        end
        local b = 0
        for _ in pairs(DB.buff_info or {}) do b = b + 1 end
        P.line("text archive: " .. table.concat(counts, ", ") .. "; buff descriptions: " .. b)
        P.line(string.format("snapshots: %d stored, %d since login", #DB.snapshots, Snap.unsaved))
        local s = DB.snapshots[#DB.snapshots]
        if s then
            P.line(string.format("last snapshot #%s %s (%s), complete %s, hash %s", tostring(s.id), tostring(s.date),
                tostring(s.reason), tostring(s.complete), tostring(s.hash)))
            P.line("  api variants used: " .. P.fmtVal(s.api))
            for i, m in ipairs(s.missing or {}) do
                if i > 10 then P.line("  ...") break end
                P.line("  missing: " .. tostring(m))
            end
            if type(s.talents) == "table" then P.line("  talents " .. tostring(s.talents.summary)) end
        end
        P.line(string.format("pulls: %d stored (keep %s), %d since login", #DB.pulls, tostring(DB.settings.keep_pulls), Pulls.session))
        local p = DB.pulls[#DB.pulls]
        if p then
            P.line("  last pull: " .. Pulls.describe(p))
            P.line("  diag: " .. P.fmtVal(p.diag))
        end
        P.line(string.format("autolog: setting %s, owned %s, failed %s, logging now %s, advanced CVar %s",
            tostring(DB.settings.autolog), tostring(DB.autolog_owned), tostring(Autolog.failed),
            P.fmtVal((select(2, Autolog.read()))), P.fmtVal(Autolog.cvar())))
        P.line("bank: " .. (DB.bank and (DB.bank.date .. ", " .. #DB.bank.gear .. " gear item(s), containers "
            .. P.fmtVal(DB.bank.containers)) or "never scanned"))
        P.line("errors recorded: " .. #DB.errors)
    end)
    P.sec("Events (registered OK? fires since login)", function()
        P.line(string.format("%-30s %s", "COMBAT_LOG_EVENT_UNFILTERED", Ev.ok.COMBAT_LOG_EVENT_UNFILTERED == nil
            and "not tried (only by /fpl probe cleu)" or tostring(Ev.ok.COMBAT_LOG_EVENT_UNFILTERED)))
        local names = {}
        for ev in pairs(Ev.ok) do if ev ~= "COMBAT_LOG_EVENT_UNFILTERED" then names[#names + 1] = ev end end
        table.sort(names)
        for _, ev in ipairs(names) do
            local st = Ev.ok[ev]
            P.line(string.format("%-30s %s  fired %d", ev, st == true and "OK" or ("FAILED " .. tostring(st)), Ev.count[ev] or 0))
        end
    end)
    P.sec("Blocked (protected) calls since login", function()
        if #Ev.blocked == 0 then P.line("none") end
        for _, b in ipairs(Ev.blocked) do P.line(b) end
    end)
    P.sec("Samples since login", function()
        for _, kind in ipairs({ "nameplate", "spellcast", "power", "threat" }) do
            local list = Ev.samples[kind]
            P.line(kind .. ": " .. #list .. " sample(s)")
            for _, s in ipairs(list) do P.line("    " .. s) end
        end
    end)
end

-- C_RestrictedActions needs a type (confirmed on Forever 2026-12-09).  Lists the Enum
-- tables that could hold the types; calls per type when Pulls.restrictionTypes finds one.
function P.restrictions()
    local names = {}
    if type(Enum) == "table" then
        for k in pairs(Enum) do
            if type(k) == "string" and k:find("Restrict") then names[#names + 1] = k end
        end
    end
    table.sort(names)
    if #names == 0 then P.line("Enum tables matching 'Restrict': none") end
    for _, k in ipairs(names) do P.line("Enum." .. k .. " = " .. P.fmtVal(Enum[k])) end
    local okR, rt = pcall(Pulls.restrictionTypes)
    if not (okR and rt) then
        P.call("C_RestrictedActions.IsAddOnRestrictionActive()", "C_RestrictedActions.IsAddOnRestrictionActive")
        return
    end
    for _, name in ipairs(sortedKeys(rt.values)) do
        local v = rt.values[name]
        if type(name) == "string" and type(v) == "number" then
            P.call("C_RestrictedActions.IsAddOnRestrictionActive(" .. name .. ")",
                "C_RestrictedActions.IsAddOnRestrictionActive", v)
            P.call("C_RestrictedActions.GetAddOnRestrictionState(" .. name .. ")",
                "C_RestrictedActions.GetAddOnRestrictionState", v)
        end
    end
end

function Probe.run()
    P.out = {}
    P.line(string.format("ForeverProtLogger %s probe, schema %d, %s", VERSION, SCHEMA_VERSION, date("%Y-%m-%d %H:%M:%S")))
    local okC, _, c = U.pcallRaw("UnitClass", "player")
    P.line(string.format("%s, level %s %s", tostring(U.get("UnitName", "player")), tostring(U.get("UnitLevel", "player")),
        tostring(okC and U.clean(c[2]) or "?")))
    P.line("Note: game text is shown raw: | codes appear as text, not as colours or links.")
    Probe.sections1()
    Probe.sections2()
    Probe.sections3()
    Probe.sections4()
    DB.probe = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = P.out }
    return P.out
end

-- ---- CLEU capture test (debug) ------------------------------------------------
Probe.CLEU_PER_SUB, Probe.CLEU_TOTAL = 3, 80

function Probe.finishCleu(reason)
    local cap = Probe.cleuCap
    if not cap then return end
    Probe.cleuCap = nil
    local lines = cap.lines
    table.insert(lines, 1, string.format("ForeverProtLogger %s CLEU capture, %s, %d samples, stopped: %s",
        VERSION, date("%Y-%m-%d %H:%M:%S"), cap.total, reason))
    table.insert(lines, 2, "Source of args: " .. cap.source .. ". Note: | codes are shown raw.")
    local subs = {}
    for k, v in pairs(cap.perSub) do subs[#subs + 1] = k .. "=" .. v end
    table.sort(subs)
    table.insert(lines, 3, "Sub-events seen (captured count): " .. table.concat(subs, ", "))
    DB.probe_cleu = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = lines }
    pcall(Ev.frame.UnregisterEvent, Ev.frame, "COMBAT_LOG_EVENT_UNFILTERED")
    U.say("CLEU capture done (" .. reason .. "). /reload to save it to disk.")
    UI.showLines("ForeverProtLogger - CLEU capture", lines)
end

function Probe.onCLEU(_, ...)
    local cap = Probe.cleuCap
    if not cap then return end
    local n, r
    if type(CombatLogGetCurrentEventInfo) == "function" then
        local _
        _, n, r = captureCall(true, CombatLogGetCurrentEventInfo())
        cap.source = "CombatLogGetCurrentEventInfo()"
    else
        n, r = select("#", ...), { ... }
        cap.source = "event varargs"
    end
    local mine = false
    for i = 1, n do
        if not U.isSecret(r[i]) and r[i] == cap.guid then mine = true; break end
    end
    if not mine then return end
    local sub = "?"
    for i = 1, math.min(n, 3) do
        if not U.isSecret(r[i]) and type(r[i]) == "string" and r[i]:match("^[A-Z_]+$") then sub = r[i]; break end
    end
    local c = cap.perSub[sub] or 0
    if c >= Probe.CLEU_PER_SUB then return end
    cap.perSub[sub] = c + 1
    cap.total = cap.total + 1
    cap.lines[#cap.lines + 1] = string.format("[%d args] %s", n, P.fmtReturns(n, r))
    if cap.total >= Probe.CLEU_TOTAL then Probe.finishCleu("cap reached") end
end
Ev.on("COMBAT_LOG_EVENT_UNFILTERED", Probe.onCLEU)

function Probe.startCleu()
    if Ev.ok.COMBAT_LOG_EVENT_UNFILTERED == "FORBIDDEN" then
        U.say("|cffff6060the client blocks COMBAT_LOG_EVENT_UNFILTERED for addons, so there is nothing to capture.|r")
        return
    end
    -- Expect an error popup here if the event is protected; that is the test.
    local ok, err = U.guarded("RegisterEvent COMBAT_LOG_EVENT_UNFILTERED", Ev.frame.RegisterEvent, Ev.frame,
                              "COMBAT_LOG_EVENT_UNFILTERED")
    if Ev.ok.COMBAT_LOG_EVENT_UNFILTERED ~= "FORBIDDEN" then
        Ev.ok.COMBAT_LOG_EVENT_UNFILTERED = ok and true or tostring(err)
    end
    if Ev.ok.COMBAT_LOG_EVENT_UNFILTERED ~= true then
        U.say("|cffff6060COMBAT_LOG_EVENT_UNFILTERED: " .. tostring(Ev.ok.COMBAT_LOG_EVENT_UNFILTERED)
            .. ". No capture; the native combat log file is the only source.|r")
        pcall(Ev.frame.UnregisterEvent, Ev.frame, "COMBAT_LOG_EVENT_UNFILTERED")
        -- The refusal is the test's result: keep it like a capture, for /fpl probe cleu stop.
        local lines = { string.format("ForeverProtLogger %s CLEU capture, %s: not started", VERSION,
                            date("%Y-%m-%d %H:%M:%S")),
                        "RegisterEvent COMBAT_LOG_EVENT_UNFILTERED: " .. tostring(Ev.ok.COMBAT_LOG_EVENT_UNFILTERED) }
        for _, b in ipairs(Ev.blocked) do lines[#lines + 1] = "blocked: " .. b end
        DB.probe_cleu = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = lines }
        return
    end
    Probe.cleuCap = { guid = U.get("UnitGUID", "player"), perSub = {}, total = 0, lines = {}, source = "?" }
    U.say(string.format("CLEU capture started: up to %d per sub-event, %d in all. /fpl probe cleu stop ends it.",
        Probe.CLEU_PER_SUB, Probe.CLEU_TOTAL))
end

-- Diagnostic samples (shown by the probe).  Values go through P.fmtVal, which
-- never touches a secret value.
Ev.on("NAME_PLATE_UNIT_ADDED", function(_, unit)
    if #Ev.samples.nameplate >= Ev.SAMPLE_CAP then return end
    Ev.addSample("nameplate", string.format("unit=%s guid=%s name=%s level=%s class=%s", tostring(U.clean(unit)),
        P.fmtVal(U.get("UnitGUID", unit)), P.fmtVal(U.get("UnitName", unit)), P.fmtVal(U.get("UnitLevel", unit)),
        P.fmtVal(U.get("UnitClassification", unit))))
end)
Ev.on("UNIT_SPELLCAST_SUCCEEDED", function(_, unit, ...)
    if #Ev.samples.spellcast >= Ev.SAMPLE_CAP or U.isSecret(unit) or unit ~= "player" then return end
    local n, r = select("#", ...), { ... }
    Ev.addSample("spellcast", string.format("t=%.3f args=[%s] mana=%s", GetTime(), P.fmtReturns(n, r),
        P.fmtVal(U.get("UnitPower", "player", 0))))
end)
local function powerSample(event, unit, ...)
    if #Ev.samples.power >= Ev.SAMPLE_CAP or U.isSecret(unit) or unit ~= "player" then return end
    local n, r = select("#", ...), { ... }
    Ev.addSample("power", string.format("t=%.3f %s args=[%s] mana=%s", GetTime(), event, P.fmtReturns(n, r),
        P.fmtVal(U.get("UnitPower", "player", 0))))
end
Ev.on("UNIT_POWER_UPDATE", powerSample)
Ev.on("UNIT_POWER_FREQUENT", powerSample)

-- =========================================================================
-- Commands
-- =========================================================================
function Cmd.help()
    U.say("commands:")
    print("  /fpl                        status")
    print("  /fpl snapshot [force]       take a snapshot now")
    print("  /fpl pulls [n]              the last n pulls (default 5)")
    print("  /fpl keep <n>               keep the last n pulls (now " .. tostring(DB.settings.keep_pulls) .. ")")
    print("  /fpl export [brief|pulls]   copy popup with the latest snapshot (or pulls) as JSON")
    print("  /fpl reset [snapshots|pulls|all]   delete recorded data (asks first)")
    print("  /fpl autolog [on|instance|off]  all zones, dungeons and raids, or manual (now " .. Autolog.mode() .. ")")
    print("  /fpl threat [on|off]        threat samples in pulls (now " .. (DB.settings.threat and "on" or "off") .. ")")
    print("  /fpl rotation [help]        show or hide the rotation panel")
    print("  /fpl options                settings (also Esc > Options > AddOns)")
    print("  /fpl minimap [on|off]       show or hide the minimap button")
    print("  /fpl debug on|off           debug mode (now " .. (DB.debug and "on" or "off") .. ")")
    print("  debug mode only: /fpl probe, /fpl probe show, /fpl probe cleu [stop], /fpl errors")
end

function Cmd.status()
    U.say(string.format("v%s (schema %d), debug %s", VERSION, SCHEMA_VERSION, DB.debug and "on" or "off"))
    if DB.detached then
        print("  |cffff6060not saving this session:|r the SavedVariables file is from a newer version of FPL.")
    end
    local s = DB.snapshots[#DB.snapshots]
    print(string.format("  snapshots: %d stored%s", #DB.snapshots,
        s and string.format(", last #%s %s (%s)%s", tostring(s.id), tostring(s.date), tostring(s.reason),
            s.complete == false and ", incomplete" or "") or ""))
    print(string.format("  pulls: %d stored (keeping %s), %d this session%s", #DB.pulls,
        tostring(DB.settings.keep_pulls), Pulls.session, Pulls.cur and ", in a pull now" or ""))
    print(string.format("  autolog: %s. The game reports combat logging is %s%s", Autolog.mode(),
        Autolog.word(), DB.autolog_owned and " (switched on by FPL)" or ""))
    print("  bank: " .. (DB.bank and ("scanned " .. tostring(DB.bank.date)) or "not scanned yet (open the bank)"))
    print("  " .. Threat.describe())
    if not DB.detached and (Snap.unsaved > 0 or Pulls.session > 0) then
        print(string.format("  not on disk yet: %d snapshot(s), %d pull(s). %s",
            Snap.unsaved, math.min(Pulls.session, #DB.pulls), U.diskNote("them")))
    end
end

function Cmd.pulls(n)
    n = math.floor(math.max(1, math.min(tonumber(n) or 5, 100)))
    local list = DB.pulls
    if #list == 0 then U.say("no pulls recorded yet."); return end
    for i = math.max(1, #list - n + 1), #list do U.say(Pulls.describe(list[i])) end   -- one line per pull
end

function Cmd.keep(n)
    n = tonumber(n)
    if not n or n < 1 or n > 5000 or n ~= math.floor(n) then
        U.say("usage: /fpl keep <n>, n from 1 to 5000 (now " .. tostring(DB.settings.keep_pulls) .. ")")
        return
    end
    DB.settings.keep_pulls = n
    local before = #DB.pulls
    Pulls.trim()
    U.say(string.format("keeping the last %d pulls%s.", n,
        before > #DB.pulls and string.format(" (%d older ones dropped)", before - #DB.pulls) or ""))
end

Cmd.EXPORT = { pretty = 3, strip = true, dropKey = function(k) return k == "link" end }
-- The pulls export leaves the threat samples out (only the SavedVariables file has them).
Cmd.EXPORT_PULLS = { pretty = 3, strip = true,
                     dropKey = function(k) return k == "link" or k == "samples" or k == "targets" end }
Cmd.BRIEF_DROP = { link = true, tooltip = true, spellbook = true, desc = true, desc_rank = true, groups_raw = true }

function Cmd.export(arg)
    local text, title
    if arg == "pulls" then
        text = U.json({ addon_version = VERSION, schema_version = SCHEMA_VERSION, pulls = DB.pulls }, Cmd.EXPORT_PULLS)
        title = string.format("ForeverProtLogger - %d pulls (JSON)", #DB.pulls)
    else
        local s = DB.snapshots[#DB.snapshots]
        if not s then U.say("no snapshot yet: /fpl snapshot"); return end
        local o = Cmd.EXPORT
        if arg == "brief" then
            o = { pretty = 3, strip = true, dropKey = function(k) return Cmd.BRIEF_DROP[k] == true end }
        end
        text = U.json(s, o)
        title = string.format("ForeverProtLogger - snapshot #%s %s (JSON%s)", tostring(s.id), tostring(s.date),
            arg == "brief" and ", brief" or "")
    end
    UI.showText(string.format("%s, %.1f KB", title, #text / 1024), text)
end

Cmd.RESET_TEXT = { snapshots = "all snapshots and their text archive", pulls = "all pulls and the buff descriptions",
                   all = "all recorded data (snapshots, text archive, pulls, buff descriptions, bank scan, "
                         .. "probe output, errors)" }

-- Snapshot and pull IDs keep counting up after a reset, so exports never reuse one.
function Cmd.doReset(what)
    if not Cmd.RESET_TEXT[what] then return end
    if what == "snapshots" or what == "all" then
        DB.snapshots, Snap.unsaved = {}, 0
        DB.texts = { item = {}, spell = {}, talent = {}, aura = {} }
    end
    if what == "pulls" or what == "all" then
        DB.pulls, DB.buff_info = {}, {}
        Pulls.session, Pulls.instancePulls = 0, 0
    end
    if what == "all" then
        DB.bank, DB.probe, DB.probe_cleu, DB.errors = nil, nil, nil, {}
    end
    U.say("deleted " .. Cmd.RESET_TEXT[what] .. ". " .. U.diskNote("the change"))
end

-- The confirm dialog (StaticPopup: exists on Forever, not yet shown).  If it can't be shown, a typed
-- "/fpl reset <what> confirm" within 30 s does the same.
if type(StaticPopupDialogs) == "table" then
    StaticPopupDialogs["FPL_RESET_CONFIRM"] = {
        text = "ForeverProtLogger: delete %s? This cannot be undone.",
        button1 = YES or "Yes", button2 = NO or "No",
        OnAccept = function(self, data) Cmd.doReset(data or (self and self.data)) end,
        timeout = 0, whileDead = true, hideOnEscape = true, preferredIndex = 3,
    }
end

function Cmd.reset(what, confirm)
    what = what or "all"
    if not Cmd.RESET_TEXT[what] then U.say("usage: /fpl reset [snapshots|pulls|all]"); return end
    if confirm == "confirm" then
        local p = Cmd.pendingReset
        if p and p.what == what and GetTime() <= p.expires then Cmd.pendingReset = nil; Cmd.doReset(what)
        else U.say("nothing to confirm; type /fpl reset " .. what) end
        return
    end
    local shown = false
    if type(StaticPopup_Show) == "function" and type(StaticPopupDialogs) == "table" and StaticPopupDialogs.FPL_RESET_CONFIRM then
        local ok, dialog = pcall(StaticPopup_Show, "FPL_RESET_CONFIRM", Cmd.RESET_TEXT[what], nil, what)
        shown = ok and dialog ~= nil
        if shown and type(dialog) == "table" then dialog.data = what end
    end
    if not shown then
        Cmd.pendingReset = { what = what, expires = GetTime() + 30 }
        U.say("type /fpl reset " .. what .. " confirm within 30 s to delete " .. Cmd.RESET_TEXT[what] .. ".")
    end
end

function Cmd.threat(arg)
    if arg == "on" then
        DB.settings.threat = true
    elseif arg == "off" then
        DB.settings.threat = false
        if Threat.cur and not Threat.cur.stop then Threat.cur.stop = "off" end
    elseif arg ~= nil then
        U.say("/fpl threat on|off")
        return
    end
    U.say(Threat.describe())
    if not arg and not Pulls.cur and not Snap.inCombat() then
        local ids = Pulls.readBuffs()
        U.say("Righteous Fury now: " .. Threat.furyAtStart({ buffs = ids, buffs_source = "live" })
            .. "; combat logging: " .. Autolog.word() .. ".")
    end
end

-- Off hands any logging FPL started over to the user, who can stop it with /combatlog.
function Cmd.autolog(arg)
    local handed = false
    if arg == "on" or arg == "all" then
        DB.settings.autolog = true
    elseif arg == "instance" then
        DB.settings.autolog = "instance"
    elseif arg == "off" then
        handed = DB.autolog_owned and Autolog.isLogging()
        DB.settings.autolog, DB.autolog_owned = false, false
    elseif arg ~= nil then
        U.say("/fpl autolog on|instance|off")
        return
    end
    local mode = Autolog.mode()
    if mode == "off" then
        U.say(string.format("autolog off. Use /combatlog to control logging. Logging is %s now%s.",
            Autolog.word(), handed and " and stays on until you stop it" or ""))
    else
        if arg then Autolog.check() end
        U.say(string.format("autolog: %s. Logging is %s now%s.", mode,
            Autolog.word(), DB.autolog_owned and " (switched on by FPL)" or ""))
    end
end

function Cmd.errors()
    if #DB.errors == 0 then U.say("no errors recorded."); return end
    U.say(#DB.errors .. " error(s), newest last:")
    for i = math.max(1, #DB.errors - 9), #DB.errors do
        local e = DB.errors[i]
        print(string.format("  %s v%s %s: %s", tostring(e.date), tostring(e.addon_version), tostring(e.where), tostring(e.msg)))
    end
end

function Cmd.probe(sub, sub2)
    if sub == "show" then
        if DB.probe then UI.showLines("ForeverProtLogger - probe", DB.probe.lines) else U.say("no probe yet") end
    elseif sub == "cleu" then
        if sub2 == "stop" then
            if Probe.cleuCap then Probe.finishCleu("stopped by user")
            elseif DB.probe_cleu then UI.showLines("ForeverProtLogger - CLEU capture", DB.probe_cleu.lines)
            else U.say("no CLEU capture running") end
        else
            Probe.startCleu()
        end
    else
        local ok, res = pcall(Probe.run)
        if not ok then
            U.say("|cffff6060probe crashed:|r " .. tostring(res))
            if P.out and #P.out > 0 then
                P.out[#P.out + 1] = "PROBE CRASHED HERE: " .. tostring(res)
                DB.probe = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = P.out }
                UI.showLines("ForeverProtLogger - probe (partial)", P.out)
            end
            return
        end
        U.say(string.format("probe done: %d lines. Popup open; saved to SavedVariables after /reload.", #res))
        UI.showLines("ForeverProtLogger - probe", res)
    end
end

function Cmd.run(msg)
    local args = {}
    for w in (msg or ""):gmatch("%S+") do args[#args + 1] = w:lower() end
    local cmd = args[1] or "status"
    if cmd == "status" then Cmd.status()
    elseif cmd == "help" then Cmd.help()
    elseif cmd == "snapshot" then
        local force = args[2] == "force"
        Snap.take(force and "force" or "manual", { manual = true, force = force })
    elseif cmd == "pulls" then Cmd.pulls(args[2])
    elseif cmd == "keep" then Cmd.keep(args[2])
    elseif cmd == "export" then Cmd.export(args[2])
    elseif cmd == "reset" then Cmd.reset(args[2], args[3])
    elseif cmd == "autolog" then Cmd.autolog(args[2])
    elseif cmd == "threat" then Cmd.threat(args[2])
    elseif cmd == "rotation" then
        if type(FPLRotation) == "table" then FPLRotation.command(args[2], U.say, args[3])
        else U.say("the rotation panel (Rotation.lua) is not installed") end
    elseif cmd == "options" or cmd == "config" then
        if type(FPLOptions) == "table" then FPLOptions.open(U.say)
        else U.say("the settings page (Options.lua) is not installed") end
    elseif cmd == "minimap" then
        if type(FPLLauncher) == "table" then
            local on = args[2] == "on" or (args[2] ~= "off" and not FPLLauncher.shown())
            FPLLauncher.setShown(on)
            U.say("minimap button " .. (FPLLauncher.shown() and "shown" or "hidden"))
        else U.say("the minimap button (Launcher.lua) is not installed") end
    elseif cmd == "debug" then
        if args[2] == "on" then DB.debug = true elseif args[2] == "off" then DB.debug = false
        else DB.debug = not DB.debug end
        Ev.registerDebug()                        -- the probe's events, from now until the next /reload
        U.say("debug " .. (DB.debug and "on" or "off"))
    elseif cmd == "probe" or cmd == "errors" then
        if not DB.debug then
            U.say("/fpl " .. cmd .. " is a diagnostic command: turn on debug mode first with /fpl debug on.")
        elseif cmd == "probe" then Cmd.probe(args[2], args[3])
        else Cmd.errors() end
    else
        U.say("unknown command '" .. cmd .. "'; /fpl help lists the commands.")
    end
end

-- For Options.lua: the saved settings it shows. It changes them through /fpl itself.
FPLSettings = {
    get = function(key)
        if not DB then return nil end
        if key == "debug" then return DB.debug == true end
        return type(DB.settings) == "table" and DB.settings[key] or nil
    end,
}

SLASH_FPL1 = "/fpl"
SlashCmdList["FPL"] = function(msg)
    if not DB then U.say("still loading; try again in a moment."); return end
    local ok, err = pcall(Cmd.run, msg)
    if not ok then U.error("/fpl " .. tostring(msg), err) end
    -- An open settings page reads the changed setting again.
    if type(FPLOptions) == "table" and type(FPLOptions.refresh) == "function" then pcall(FPLOptions.refresh) end
end
