--[[
tests/wowmock.lua -- a simulated WoW: Forever client ("the mock") for testing
ForeverProtLogger outside the game. Lua 5.1 (lupa's lua51 runtime).

Load it into a FRESH runtime before the addon. It defines one global control
table, Mock, and a WoW-like global environment.

Provenance labels used in the comments below:
  LITERAL    the value or behaviour is shown verbatim in docs/probe/probe-0.1.3.txt
             or docs/probe/probe-0.1.2.txt (the real client's answers, 2026-12-08)
  SYNTHETIC  not shown by the probe: invented, but shaped like the retail API
             (or like the probe's records), so the addon can be exercised
  ASSUMED    an API the design doc (docs/addon-design.md) lists as "assumed";
             every one of them is in Mock.UNVERIFIED and Mock.removeUnverified()
             takes it away

Rules the mock follows:
  * Anything the probe printed as MISSING is nil here.
  * Return arity is the probe's (e.g. UnitAttackSpeed returns 1.9, nil, nil).
  * Secret values (Forever returns them, e.g. UnitPower("player", 0)) are
    sentinels that raise errors containing "secret" when used.

Lua 5.1 limits apply to this file too (200 locals, 60 upvalues per function),
so internals live in a few tables: P (private helpers), T (clock), F (frames),
D (game data), S (mutable game state).
]]

-------------------------------------------------------------------------------
-- 0. Private captures, taken before the sandbox removes os/io/debug/...
-------------------------------------------------------------------------------
local P = {}
P.type, P.tostring, P.tonumber = type, tostring, tonumber
P.pcall, P.xpcall, P.error, P.select = pcall, xpcall, error, select
P.next, P.pairs, P.ipairs, P.unpack = next, pairs, ipairs, unpack
P.rawget, P.rawset, P.rawequal = rawget, rawset, rawequal
P.setmetatable, P.getmetatable, P.newproxy = setmetatable, getmetatable, newproxy
P.loadstring, P.setfenv = loadstring, setfenv
P.osdate, P.ostime = os.date, os.time
P.traceback = debug and debug.traceback
P.iowrite = io and io.write
P.sformat, P.sfind, P.ssub, P.sgsub = string.format, string.find, string.sub, string.gsub
P.smatch, P.sbyte, P.schar, P.srep = string.match, string.byte, string.char, string.rep
P.slen, P.slower, P.supper, P.sgmatch = string.len, string.lower, string.upper, string.gmatch
P.sreverse = string.reverse
P.tconcat, P.tinsert, P.tremove, P.tsort = table.concat, table.insert, table.remove, table.sort
P.floor, P.ceil, P.abs, P.fmod, P.huge = math.floor, math.ceil, math.abs, math.fmod, math.huge
P.max, P.min = math.max, math.min

local type, pairs, ipairs, next, unpack, select = P.type, P.pairs, P.ipairs, P.next, P.unpack, P.select
local setmetatable, getmetatable, rawget = P.setmetatable, P.getmetatable, P.rawget
local tostring, tonumber, error = P.tostring, P.tonumber, P.error

local _G = _G

-- The WoW-like sandbox: no os, io, require, package, debug, dofile, loadfile.
-- (module depends on package; python is lupa's bridge module.)
os, io, require, package, debug, dofile, loadfile, module, python = nil, nil, nil, nil, nil, nil, nil, nil, nil

Mock = {}
local M = Mock

M.addonName = "ForeverProtLogger"   -- the addon being tested (set by the harness)
M.chat = {}            -- every line printed or added to DEFAULT_CHAT_FRAME
M.errors = {}          -- uncaught Lua errors: { where, msg, traceback }
M.forbidden = {}       -- ADDON_ACTION_FORBIDDEN the client raised: { addon, func, time }
M.warnings = {}        -- mock-side notes (unknown templates, unknown events fired, ...)
M.editboxTexts = {}    -- every text set into an EditBox: { name, text }
M.popups = {}          -- every StaticPopup shown: { which, text, data }
M.loggingCalls = {}    -- every LoggingCombat call: { nargs, arg, result, forbidden }
M.uiErrors = {}        -- UIErrorsFrame:AddMessage
M.echo = false         -- harness may set true to also write chat to stdout

local function warn(msg)
  M.warnings[#M.warnings + 1] = msg
end
P.warn = warn

-------------------------------------------------------------------------------
-- 1. Virtual clock
-------------------------------------------------------------------------------
-- Time is kept in integer microseconds since the mock started.
--   time()    = EPOCH0 + whole seconds elapsed   (ticks over at whole virtual seconds)
--   GetTime() = 12345.678 + elapsed, millisecond resolution like the client
-- EPOCH0 (SYNTHETIC) is 2026-12-08 22:00:00 local, after both probe runs in docs/probe.
-- TZ (derived from LITERAL data): tests/fixtures/sv_v1_real.lua stores time 1796784041
-- for the probe dated "2026-12-08 21:40:41", i.e. local time is UTC-5.
local T = {
  now_us = 0,
  EPOCH0 = 1796785200,
  UPTIME0_MS = 12345678,
  TZ = -5 * 3600,
  profile_us = 0,
}
M.T = T

function M.now() return T.now_us / 1e6 end                       -- seconds since mock start
function M.epochNow() return T.EPOCH0 + T.now_us / 1e6 end       -- exact epoch, with fraction
function M.uptimeNow() return (T.UPTIME0_MS + P.floor(T.now_us / 1000)) / 1000 end

function GetTime()
  return (T.UPTIME0_MS + P.floor(T.now_us / 1000)) / 1000
end

local function epochSeconds()
  return T.EPOCH0 + P.floor(T.now_us / 1e6)
end

function GetServerTime()
  return epochSeconds()
end

-- days from 1970-01-01 to y-m-d (proleptic Gregorian), Howard Hinnant's algorithm
local function daysFromCivil(y, m, d)
  if m <= 2 then y = y - 1 end
  local era = P.floor(y / 400)
  local yoe = y - era * 400
  local mp = (m + 9) % 12
  local doy = P.floor((153 * mp + 2) / 5) + d - 1
  local doe = yoe * 365 + P.floor(yoe / 4) - P.floor(yoe / 100) + doy
  return era * 146097 + doe - 719468
end

function time(t)
  if t == nil then return epochSeconds() end
  if type(t) ~= "table" then error("bad argument #1 to 'time' (table expected, got " .. type(t) .. ")", 2) end
  local year, month, day = t.year, t.month, t.day
  if not (year and month and day) then error("field 'day' missing in date table", 2) end
  local hour, min, sec = t.hour or 12, t.min or 0, t.sec or 0
  year = year + P.floor((month - 1) / 12)
  month = (month - 1) % 12 + 1
  local days = daysFromCivil(year, month, 1) + day - 1
  return days * 86400 + hour * 3600 + min * 60 + sec - T.TZ
end

function date(fmt, t)
  fmt = fmt or "%c"
  t = t or epochSeconds()
  if P.ssub(fmt, 1, 1) == "!" then
    return P.osdate(fmt, t)
  end
  local r = P.osdate("!" .. fmt, t + T.TZ)
  if type(r) == "table" then r.isdst = false end
  return r
end

function debugprofilestart()
  T.profile_us = T.now_us
end

function debugprofilestop()
  return (T.now_us - T.profile_us) / 1000 + 0.0
end

function GetTimePreciseSec()
  return T.now_us / 1e6 + 1000
end

-------------------------------------------------------------------------------
-- 2. Error capture
-------------------------------------------------------------------------------
-- Lua 5.1 never calls __lt/__le when a userdata is compared with a number, so the
-- VM's own message ("attempt to compare userdata with number") cannot mention the
-- secret. In this mock the only userdata the addon can see are secret sentinels, so
-- every catch site (pcall, xpcall, event dispatch, timers, scripts, slash commands,
-- the harness) appends a note that names it.
function P.secretizeMsg(msg)
  if type(msg) == "string" and not P.sfind(msg, "secret", 1, true) then
    if P.sfind(msg, "attempt to compare", 1, true) and P.sfind(msg, "userdata", 1, true) then
      return msg .. " (the userdata is a secret value)"
    end
    if P.sfind(msg, "got userdata", 1, true) or P.sfind(msg, "must be a number", 1, true) then
      return msg .. " (if the userdata is a secret value: secret values cannot be used here)"
    end
  end
  return msg
end
M.secretizeMsg = P.secretizeMsg

local function errHandler(msg)
  msg = P.secretizeMsg(msg)
  local tb = P.traceback and P.traceback("", 2) or ""
  return { msg = msg, traceback = tb }
end

function P.recordError(where, msg, tb)
  local e = { where = where, msg = P.secretizeMsg(tostring(msg)), traceback = tb or "" }
  M.errors[#M.errors + 1] = e
  if M.echo and P.iowrite then P.iowrite("[mock error] " .. where .. ": " .. e.msg .. "\n") end
  if P.customErrorHandler then
    local ok, herr = P.pcall(P.customErrorHandler, e.msg)
    if not ok then   -- recorded too, never swallowed (and not passed to the handler again)
      M.errors[#M.errors + 1] = { where = "error handler (seterrorhandler)", msg = P.secretizeMsg(P.tostring(herr)),
        traceback = "" }
    end
  end
  return e
end

-- Calls f(...) like the client calls a script handler: an error is recorded in
-- Mock.errors (and passed to a custom error handler, if the addon set one) and
-- does not propagate.
function P.protectedCall(where, f, ...)
  local n = select("#", ...)
  local args = { ... }
  local res = { P.xpcall(function() return f(unpack(args, 1, n)) end, errHandler) }
  if not res[1] then
    local e = res[2]
    if type(e) == "table" then
      P.recordError(where, e.msg, e.traceback)
    else
      P.recordError(where, e, "")
    end
    return false
  end
  return true, unpack(res, 2, table.maxn(res))
end

-- pcall/xpcall seen by the addon: identical, except that compare-errors on secret
-- values carry the word "secret" (see P.secretizeMsg).
local function fixPcall(ok, ...)
  if ok then return true, ... end
  return false, P.secretizeMsg((...))
end
function pcall(f, ...)
  return fixPcall(P.pcall(f, ...))
end
function xpcall(f, handler)
  return P.xpcall(f, function(msg) return handler(P.secretizeMsg(msg)) end)
end

local defaultErrorHandler = function(msg)
  P.recordError("errorhandler", msg, P.traceback and P.traceback("", 2) or "")
end
function geterrorhandler()
  return P.customErrorHandler or defaultErrorHandler
end
function seterrorhandler(fn)
  if type(fn) ~= "function" then error("Usage: seterrorhandler(errfunc)", 2) end
  P.customErrorHandler = fn
end

-------------------------------------------------------------------------------
-- 3. Secret values
-------------------------------------------------------------------------------
-- A secret is a newproxy userdata. type(v) reports its kind ("number", "string" or
-- "boolean"), issecretvalue(v) is true, and arithmetic, unary minus, concatenation,
-- comparison, #, indexing and calling raise errors naming the secret.
local SECRET = setmetatable({}, { __mode = "k" })   -- proxy -> { kind, label }
P.SECRET = SECRET
local secretProto = P.newproxy(true)
local SMT = getmetatable(secretProto)

local function secretOf(a, b)
  return SECRET[a] or SECRET[b] or { kind = "number" }
end
local function arith(a, b)
  error("attempt to perform arithmetic on a secret " .. secretOf(a, b).kind .. " value", 2)
end
SMT.__add, SMT.__sub, SMT.__mul, SMT.__div, SMT.__mod, SMT.__pow = arith, arith, arith, arith, arith, arith
SMT.__unm = function(a) error("attempt to perform arithmetic on a secret " .. secretOf(a).kind .. " value", 2) end
SMT.__concat = function(a, b) error("attempt to concatenate a secret " .. secretOf(a, b).kind .. " value", 2) end
SMT.__lt = function(a, b) error("attempt to compare a secret " .. secretOf(a, b).kind .. " value", 2) end
SMT.__le = SMT.__lt
SMT.__eq = function(a, b) error("attempt to compare a secret " .. secretOf(a, b).kind .. " value", 2) end
SMT.__len = function(a) error("attempt to get length of a secret " .. secretOf(a).kind .. " value", 2) end
SMT.__index = function(a) error("attempt to index a secret " .. secretOf(a).kind .. " value", 2) end
SMT.__newindex = function(a) error("attempt to index a secret " .. secretOf(a).kind .. " value", 2) end
SMT.__call = function(a) error("attempt to call a secret " .. secretOf(a).kind .. " value", 2) end
SMT.__tostring = function() return "<secret>" end   -- only reachable through the private tostring
SMT.__metatable = "secret"

function P.newSecret(kind, label)
  local p = P.newproxy(secretProto)
  SECRET[p] = { kind = kind or "number", label = label }
  return p
end
function M.secret(kind, label) return P.newSecret(kind, label) end
function M.isSecret(v) return SECRET[v] ~= nil end
function M.secretKind(v) local s = SECRET[v]; return s and s.kind end
function M.secretLabel(v) local s = SECRET[v]; return s and s.label end

-- LITERAL: issecretvalue exists (probe 0.1.2/0.1.3 "issecretvalue: exists (function)")
function issecretvalue(v)
  return SECRET[v] ~= nil
end

local function numConvError(level)
  error("attempt to perform numeric conversion on a secret number value", (level or 1) + 1)
end
P.numConvError = numConvError

-- The addon's type/tostring/tonumber (globals; this file keeps the raw ones as locals).
-- type() reports a secret's kind, so code cannot branch around a secret with type().
_G.type = function(...)
  local s = SECRET[(...)]
  if s then return s.kind end
  return P.type(...)
end

-- tostring() of a secret is a secret string.
_G.tostring = function(...)
  local v = ...
  local s = SECRET[v]
  if s then
    if s.kind == "string" then return v end
    return P.newSecret("string", s.label)
  end
  return P.tostring(...)
end

_G.tonumber = function(...)
  if SECRET[(...)] then numConvError(2) end
  return P.tonumber(...)
end

-- Walks a table (keys and values, recursively) and returns the path of the first
-- secret value found, or nil.
function M.isSecretAnywhere(root, rootName)
  local seen = {}
  local function keyText(k)
    if P.type(k) == "string" then
      if P.smatch(k, "^[%a_][%w_]*$") then return "." .. k end
      return "[" .. P.sformat("%q", k) .. "]"
    elseif P.type(k) == "number" then
      return "[" .. P.tostring(k) .. "]"
    end
    return "[" .. P.type(k) .. "]"
  end
  local function walk(t, path)
    if seen[t] then return nil end
    seen[t] = true
    for k, v in P.next, t do
      if SECRET[k] then return path .. "[<secret key>]" end
      if P.type(k) == "table" then
        local r = walk(k, path .. "[<table key>]")
        if r then return r end
      end
      local p = path .. keyText(k)
      if SECRET[v] then return p end
      if P.type(v) == "table" then
        local r = walk(v, p)
        if r then return r end
      end
    end
    return nil
  end
  if SECRET[root] then return rootName or "<root>" end
  if P.type(root) ~= "table" then return nil end
  return walk(root, rootName or "DB")
end

-------------------------------------------------------------------------------
-- 4. Lua library as the addon sees it
-------------------------------------------------------------------------------
local function hasSecretArg(...)
  local n = select("#", ...)
  if n <= 4 then
    local a, b, c, d = ...
    return SECRET[a] or SECRET[b] or SECRET[c] or SECRET[d]
  end
  local t = { ... }
  for i = 1, n do
    if SECRET[t[i]] then return true end
  end
  return false
end
P.hasSecretArg = hasSecretArg

-- string.* refuse secret arguments.
for _, fname in ipairs({ "byte", "char", "find", "gmatch", "gsub", "len", "lower", "match", "rep",
  "reverse", "sub", "upper" }) do
  local orig = string[fname]
  string[fname] = function(...)
    if hasSecretArg(...) then
      error("attempt to pass a secret value to string." .. fname, 2)
    end
    return orig(...)
  end
end

-- string.format: secret arguments raise; integer conversions are done here for
-- values outside the 32-bit range. (On this host Lua 5.1 formats %d through a
-- 32-bit C long, so format("%d", 3000000000) gave -2147483648. The real client
-- formats such numbers correctly.)
local INT32_MIN, INT32_MAX = -2147483648, 2147483647
local function padSpec(s, flags, width, isNumeric, negative)
  local w = tonumber(width) or 0
  local left = P.sfind(flags, "-", 1, true)
  local zero = P.sfind(flags, "0", 1, true) and not left and isNumeric
  local sign = ""
  if negative then sign = "-"
  elseif isNumeric and P.sfind(flags, "+", 1, true) then sign = "+"
  elseif isNumeric and P.sfind(flags, " ", 1, true) then sign = " " end
  local body = s
  local len = #sign + #body
  if len >= w then return sign .. body end
  if left then return sign .. body .. P.srep(" ", w - len) end
  if zero then return sign .. P.srep("0", w - len) .. body end
  return P.srep(" ", w - len) .. sign .. body
end
local function u64Digits(hi, lo, base, upper)
  -- hi, lo: non-negative integers < 2^32 forming hi*2^32 + lo
  local digits = upper and "0123456789ABCDEF" or "0123456789abcdef"
  local out = {}
  if hi == 0 and lo == 0 then return "0" end
  while hi > 0 or lo > 0 do
    local rhi = hi % base
    hi = (hi - rhi) / base
    local cur = rhi * 4294967296 + lo
    local r = cur % base
    lo = (cur - r) / base
    out[#out + 1] = P.ssub(digits, r + 1, r + 1)
  end
  return P.sreverse(P.tconcat(out))
end
local function formatBigInt(flags, width, precision, conv, v)
  -- truncate toward zero like a C cast
  if v >= 0 then v = P.floor(v) else v = -P.floor(-v) end
  local negative = v < 0
  local digits
  if conv == "d" or conv == "i" then
    digits = P.sformat("%.0f", P.abs(v))
  else
    local hi, lo
    if v >= 0 then
      hi = P.floor(v / 4294967296); lo = v - hi * 4294967296
    else
      hi = P.floor(v / 4294967296); lo = v - hi * 4294967296; hi = hi + 4294967296
    end
    local base = (conv == "o") and 8 or ((conv == "u") and 10 or 16)
    digits = u64Digits(hi, lo, base, conv == "X")
    negative = false
  end
  if precision ~= "" then
    local p = tonumber(precision)
    if #digits < p then digits = P.srep("0", p - #digits) .. digits end
  end
  return padSpec(digits, flags, width, true, negative)
end
P.rawFormat = P.sformat
local function mockFormat(fmt, ...)
  if hasSecretArg(fmt, ...) then numConvError(2) end
  if type(fmt) ~= "string" or not P.sfind(fmt, "%", 1, true) then
    return P.sformat(fmt, ...)
  end
  -- fast path: no integer conversion of a big number
  local nargs = select("#", ...)
  local args = { ... }
  local needSlow = false
  for i = 1, nargs do
    local a = args[i]
    if P.type(a) == "number" and (a > INT32_MAX or a < INT32_MIN) then needSlow = true; break end
  end
  if not needSlow then return P.sformat(fmt, ...) end
  local out, argi, pos = {}, 1, 1
  local flen = #fmt
  while pos <= flen do
    local s = P.sfind(fmt, "%", pos, true)
    if not s then out[#out + 1] = P.ssub(fmt, pos); break end
    out[#out + 1] = P.ssub(fmt, pos, s - 1)
    local flags, width, precision, conv, e
    local i = s + 1
    if P.ssub(fmt, i, i) == "%" then
      out[#out + 1] = "%"; pos = i + 1
    else
      flags = P.smatch(fmt, "^[-+ #0]*", i); i = i + #flags
      width = P.smatch(fmt, "^%d*", i); i = i + #width
      precision = ""
      local hasPrecision = P.ssub(fmt, i, i) == "."
      if hasPrecision then
        i = i + 1
        precision = P.smatch(fmt, "^%d*", i); i = i + #precision
        if precision == "" then precision = "0" end
      end
      conv = P.ssub(fmt, i, i)
      e = i
      local spec = P.ssub(fmt, s, e)
      local a = args[argi]
      if P.sfind("diouxX", conv, 1, true) and P.type(a) == "number" and (a > INT32_MAX or a < INT32_MIN) then
        out[#out + 1] = formatBigInt(flags, width, precision, conv, a)
      else
        out[#out + 1] = P.sformat(spec, a)
      end
      argi = argi + 1
      pos = e + 1
    end
  end
  return P.tconcat(out)
end
string.format = mockFormat
format = mockFormat

-- table.concat refuses secret elements.
local rawConcat = table.concat
table.concat = function(t, sep, i, j)
  if P.type(t) == "table" then
    local last = j or #t
    for k = i or 1, last do
      if SECRET[t[k]] then error("attempt to concatenate a secret value (table.concat)", 2) end
    end
  end
  return rawConcat(t, sep, i, j)
end

-- math.* refuse secret arguments.
for fname, orig in pairs(math) do
  if P.type(orig) == "function" then
    math[fname] = function(...)
      if hasSecretArg(...) then numConvError(2) end
      return orig(...)
    end
  end
end

-- WoW's global aliases.
strmatch, strfind, strsub, strlen = string.match, string.find, string.sub, string.len
strlower, strupper, strrep, strbyte = string.lower, string.upper, string.rep, string.byte
strchar, strrev, gsub, gmatch = string.char, string.reverse, string.gsub, string.gmatch
tinsert, tremove, sort, getn = table.insert, table.remove, table.sort, table.getn
floor, ceil, abs, max, min = math.floor, math.ceil, math.abs, math.max, math.min
mod, sqrt, exp, log, log10 = math.fmod, math.sqrt, math.exp, math.log, math.log10
frexp, ldexp, random = math.frexp, math.ldexp, math.random
PI = math.pi
function sin(d) return math.sin(math.rad(d)) end
function cos(d) return math.cos(math.rad(d)) end
function tan(d) return math.tan(math.rad(d)) end

local function patternEscape(s)
  return (P.sgsub(s, "[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0"))
end

function strsplit(delimiter, str, pieces)
  if hasSecretArg(delimiter, str, pieces) then error("attempt to pass a secret value to strsplit", 2) end
  if type(delimiter) ~= "string" or type(str) ~= "string" then
    if type(str) == "number" then str = P.tostring(str)
    else error("Usage: strsplit(delimiter, str[, pieces])", 2) end
  end
  local set = "[" .. patternEscape(delimiter) .. "]"
  local out = {}
  local pos = 1
  pieces = pieces or 0
  while true do
    if pieces > 0 and #out == pieces - 1 then
      out[#out + 1] = P.ssub(str, pos)
      break
    end
    local s, e = P.sfind(str, set, pos)
    if not s then
      out[#out + 1] = P.ssub(str, pos)
      break
    end
    out[#out + 1] = P.ssub(str, pos, s - 1)
    pos = e + 1
  end
  return unpack(out)
end

function strtrim(str, chars)
  if hasSecretArg(str, chars) then error("attempt to pass a secret value to strtrim", 2) end
  chars = chars or " \t\r\n"
  local set = "[" .. patternEscape(chars) .. "]"
  str = P.sgsub(str, "^" .. set .. "+", "")
  str = P.sgsub(str, set .. "+$", "")
  return str
end

function strjoin(delimiter, ...)
  if hasSecretArg(delimiter, ...) then error("attempt to pass a secret value to strjoin", 2) end
  return rawConcat({ ... }, delimiter)
end

function strconcat(...)
  if hasSecretArg(...) then error("attempt to pass a secret value to strconcat", 2) end
  return rawConcat({ ... })
end

function strlenutf8(s)
  local _, n = P.sgsub(s, "[^\128-\191]", "")
  return n
end

function tostringall(...)
  local n = select("#", ...)
  local t = { ... }
  for i = 1, n do t[i] = _G.tostring(t[i]) end
  return unpack(t, 1, n)
end

string.split, string.trim, string.join = strsplit, strtrim, strjoin

function wipe(t)
  for k in P.next, t do t[k] = nil end
  return t
end
table.wipe = wipe

function tContains(t, v)
  for _, x in P.ipairs(t) do if x == v then return true end end
  return false
end
function tInvert(t)
  local r = {}
  for k, v in P.pairs(t) do r[v] = k end
  return r
end
function tDeleteItem(t, item)
  local i = 1
  while t[i] ~= nil do
    if t[i] == item then P.tremove(t, i) else i = i + 1 end
  end
end
function tIndexOf(t, v)
  for i, x in P.ipairs(t) do if x == v then return i end end
  return nil
end
function CopyTable(t, seen)
  if P.type(t) ~= "table" then return t end
  seen = seen or {}
  if seen[t] then return seen[t] end
  local r = {}
  seen[t] = r
  for k, v in P.pairs(t) do r[CopyTable(k, seen)] = CopyTable(v, seen) end
  return r
end
function Mixin(object, ...)
  for i = 1, select("#", ...) do
    local mixin = select(i, ...)
    for k, v in P.pairs(mixin) do object[k] = v end
  end
  return object
end
function CreateFromMixins(...)
  return Mixin({}, ...)
end

-- bit library (WoW has one; lupa's Lua 5.1 has none). Results are unsigned 32-bit,
-- like WoW's bitlib (bit.bnot(0) == 4294967295). SYNTHETIC with respect to the probe.
do
  local MOD = 4294967296
  local function u32(x)
    if SECRET[x] then numConvError(3) end
    x = P.tonumber(x)
    if not x then error("bad argument to bit function (number expected)", 3) end
    if x >= 0 then x = P.floor(x) else x = -P.floor(-x) end
    return x % MOD
  end
  local function bitop(a, b, op)
    local r, p = 0, 1
    for _ = 1, 32 do
      local x, y = a % 2, b % 2
      if op(x, y) then r = r + p end
      a = (a - x) / 2; b = (b - y) / 2; p = p * 2
    end
    return r
  end
  local AND = function(x, y) return x == 1 and y == 1 end
  local OR = function(x, y) return x == 1 or y == 1 end
  local XOR = function(x, y) return x ~= y end
  local function fold(op, ...)
    local n = select("#", ...)
    local r = u32((...))
    for i = 2, n do r = bitop(r, u32((select(i, ...))), op) end
    return r
  end
  bit = {
    band = function(...) return fold(AND, ...) end,
    bor = function(...) return fold(OR, ...) end,
    bxor = function(...) return fold(XOR, ...) end,
    bnot = function(a) return MOD - 1 - u32(a) end,
    lshift = function(a, n) return (u32(a) * 2 ^ (u32(n) % 32)) % MOD end,
    rshift = function(a, n) return P.floor(u32(a) / 2 ^ (u32(n) % 32)) end,
    arshift = function(a, n)
      a = u32(a); n = u32(n) % 32
      local r = P.floor(a / 2 ^ n)
      if a >= 2147483648 and n > 0 then r = r + (MOD - 2 ^ (32 - n)) end
      return r
    end,
    mod = function(a, b) return P.fmod(a, b) end,
  }
end

-- print and the chat frame: captured in Mock.chat.
local function chatText(v)
  if SECRET[v] then return "<secret>" end
  return P.tostring(v)
end
function P.addChat(text)
  M.chat[#M.chat + 1] = text
  if M.echo and P.iowrite then P.iowrite("[chat] " .. text .. "\n") end
end
function print(...)
  local n = select("#", ...)
  local parts = {}
  for i = 1, n do parts[i] = chatText((select(i, ...))) end
  P.addChat(rawConcat(parts, " "))
end

function securecall(f, ...)
  if P.type(f) == "string" then f = _G[f] end
  return P.protectedCallReturn(f, ...)
end
function P.protectedCallReturn(f, ...)
  local r = { P.protectedCall("securecall", f, ...) }
  return unpack(r, 2, table.maxn(r))
end
function issecure() return false end
function issecurevariable() return false, M.addonName end
function hooksecurefunc(tbl, name, hook)
  if P.type(tbl) == "string" then tbl, name, hook = _G, tbl, name end
  local orig = tbl[name]
  if P.type(orig) ~= "function" then error("hooksecurefunc(): " .. P.tostring(name) .. " is not a function", 2) end
  tbl[name] = function(...)
    local r = { orig(...) }
    hook(...)
    return unpack(r, 1, table.maxn(r))
  end
end

-------------------------------------------------------------------------------
-- 5. Frames, regions, scripts, events
-------------------------------------------------------------------------------
local F = {
  state = setmetatable({}, { __mode = "k" }),   -- object -> internal state
  all = {},            -- Frame-like objects in creation order (OnUpdate scan)
  events = {},         -- event -> ordered list of frames registered for it
  methods = {},        -- object type -> method table
  mts = {},            -- object type -> metatable
  parentType = {},     -- object type -> parent type
  removed = {},        -- method names taken away by Mock.removeUnverified
  templates = {},      -- template name -> function(obj, st)
  lowerType = {},      -- lower-case frame type -> canonical name
}
M.F = F
local NOOP = function() end
P.NOOP = NOOP

-- Method lookup has three tiers:
--   1. implemented here (the method tables below);
--   2. a real widget method the mock does not model (F.REAL_METHODS, SYNTHETIC list of the
--      retail widget API): a no-op returning nothing, noted once in Mock.warnings;
--   3. anything else: nil, like on the client ("attempt to call method 'X' (a nil value)"),
--      noted once in Mock.warnings so a mock gap can be told from an addon bug.
-- Lower-case keys are data and simply nil. SetBackdrop & co. exist only on frames built
-- with BackdropTemplate, as on every client since 9.0.
F.warned = {}
local function noteOnce(key, msg)
  if not F.warned[key] then F.warned[key] = true; warn(msg) end
end
function F.realMethod(typeName, key)
  local t = typeName
  while t do
    local set = F.REAL_METHODS[t]
    if set and set[key] then return t end
    t = F.parentType[t]
  end
  return nil
end
local function defineType(name, parentName, creatable)
  local methods = {}
  if parentName then setmetatable(methods, { __index = F.methods[parentName] }) end
  F.methods[name] = methods
  F.parentType[name] = parentName
  F.mts[name] = {
    __index = function(_, key)
      local m = methods[key]
      if m ~= nil then return m end
      if F.removed[key] then return nil end
      if P.type(key) == "string" and P.sfind(key, "^[A-Z]") then
        if F.realMethod(name, key) then
          noteOnce(name .. ":" .. key, name .. ":" .. key .. "() is a real widget method the mock does not model: "
            .. "it does nothing and returns nothing")
          return NOOP
        end
        noteOnce(name .. "." .. key, name .. " has no method or field '" .. key .. "' (nil, as on the client; "
          .. "if it is a real widget method, the mock is missing it)")
      end
      return nil
    end,
  }
  if creatable then F.lowerType[P.slower(name)] = name end
  return methods
end

local R = defineType("Region")
local FS = defineType("FontString", "Region")
local TX = defineType("Texture", "Region")
defineType("Line", "Texture")
defineType("MaskTexture", "Texture")
defineType("Font")
local AG = defineType("AnimationGroup")
defineType("Animation")
local FR = defineType("Frame", "Region", true)
local BT = defineType("Button", "Frame", true)
local CB = defineType("CheckButton", "Button", true)
local EB = defineType("EditBox", "Frame", true)
local SF = defineType("ScrollFrame", "Frame", true)
local SL = defineType("Slider", "Frame", true)
local SB = defineType("StatusBar", "Frame", true)
local GT = defineType("GameTooltip", "Frame", true)
defineType("Cooldown", "Frame", true)
local SMF = defineType("ScrollingMessageFrame", "Frame", true)
local MF = defineType("MessageFrame", "Frame", true)
defineType("ColorSelect", "Frame", true)
defineType("Model", "Frame", true)
defineType("PlayerModel", "Model", true)
defineType("DressUpModel", "PlayerModel", true)
defineType("SimpleHTML", "Frame", true)
defineType("MovieFrame", "Frame", true)
defineType("Minimap", "Frame", false)
F.GT = GT

-- SYNTHETIC: names of the retail widget API (methods of each type, without the parent
-- type's), the tier-2 list above. Not a property of Forever: only the methods the 0.1.3
-- addon called (fixture, fidelity test) are known to work there.
do
  local fontInstance = { "GetFont", "GetFontObject", "GetIndentedWordWrap", "GetJustifyH", "GetJustifyV",
    "GetShadowColor", "GetShadowOffset", "GetSpacing", "GetTextColor", "SetFont", "SetFontObject",
    "SetIndentedWordWrap", "SetJustifyH", "SetJustifyV", "SetShadowColor", "SetShadowOffset", "SetSpacing",
    "SetTextColor" }
  local lists = {
    Region = { "GetParentKey", "SetParentKey", "ClearParentKey", "SetForbidden", "EnableMouseMotion",
      "EnableMouseWheel", "GetScaledRect", "GetSourceLocation", "IsAnchoringRestricted", "IsCollapsed", "IsDragging",
      "IsMouseClickEnabled", "IsMouseMotionEnabled", "IsMouseMotionFocus", "IsMouseWheelEnabled", "IsRectValid",
      "SetMouseClickEnabled", "SetMouseMotionEnabled", "SetPassThroughButtons", "AdjustPointsOffset", "ClearPoint",
      "ClearPointsOffset", "GetPointByName", "GetDrawLayer", "GetVertexColor", "IsIgnoringParentAlpha",
      "IsIgnoringParentScale", "IsObjectLoaded", "SetDrawLayer", "SetIgnoreParentAlpha", "SetIgnoreParentScale",
      "SetVertexColor", "CreateAnimationGroup", "GetAnimationGroups", "StopAnimating", "GetEffectiveAlpha" },
    Frame = { "AbortDrag", "CanChangeAttribute", "DesaturateHierarchy", "DisableDrawLayer", "DoesClipChildren",
      "EnableDrawLayer", "EnableGamePadButton", "EnableGamePadStick", "EnableKeyboard", "ExecuteAttribute",
      "GetBoundsRect", "GetClampRectInsets", "GetDontSavePosition", "GetEffectivelyFlattensRenderLayers",
      "GetFlattensRenderLayers", "GetHitRectInsets", "GetHyperlinksEnabled", "GetPropagateKeyboardInput",
      "GetRaisedFrameLevel", "GetResizeBounds", "GetWindow", "HasFixedFrameLevel", "HasFixedFrameStrata",
      "InterceptStartDrag", "IsClampedToScreen", "IsGamePadButtonEnabled", "IsGamePadStickEnabled",
      "IsKeyboardEnabled", "IsResizable", "IsToplevel", "Lower", "Raise", "RegisterForDrag", "RotateTextures",
      "SetAttributeNoHandler", "SetClampRectInsets", "SetClampedToScreen", "SetClipsChildren",
      "SetDontSavePosition", "SetDrawLayerEnabled", "SetFixedFrameLevel", "SetFixedFrameStrata",
      "SetFlattensRenderLayers", "SetHitRectInsets", "SetHyperlinksEnabled", "SetIsFrameBuffer",
      "SetPropagateKeyboardInput", "SetResizable", "SetResizeBounds", "SetToplevel", "SetUserPlaced", "SetWindow",
      "StartMoving", "StartSizing", "StopMovingOrSizing" },
    Button = { "GetButtonState", "GetDisabledFontObject", "GetHighlightFontObject", "GetMotionScriptsWhileDisabled",
      "GetNormalFontObject", "GetPushedTextOffset", "GetTextHeight", "GetTextWidth", "LockHighlight",
      "RegisterForClicks", "RegisterForMouse", "SetButtonState", "SetDisabledAtlas", "SetDisabledFontObject",
      "SetHighlightAtlas", "SetHighlightFontObject", "SetMotionScriptsWhileDisabled", "SetNormalAtlas",
      "SetNormalFontObject", "SetPushedAtlas", "SetPushedTextOffset", "UnlockHighlight", "ClearNormalTexture",
      "ClearPushedTexture", "ClearHighlightTexture", "ClearDisabledTexture", "SetHighlightLocked",
      "IsHighlightLocked" },
    CheckButton = { "GetCheckedTexture", "SetCheckedTexture", "GetDisabledCheckedTexture",
      "SetDisabledCheckedTexture" },
    EditBox = { "AddHistoryLine", "ClearHighlightText", "ClearHistory", "Disable", "Enable", "GetAltArrowKeyMode",
      "GetBlinkSpeed", "GetDisplayText", "GetHighlightColor", "GetHistoryLines", "GetInputLanguage", "GetMaxBytes",
      "GetTextInsets", "GetUTF8CursorPosition", "GetVisibleTextByteLimit", "HasText", "IsAlphabeticOnly",
      "IsAutoFocus", "IsCountInvisibleLetters", "IsEnabled", "IsInIMECompositionMode", "IsNumericFullRange",
      "IsPassword", "IsSecureText", "ResetInputMode", "SetAlphabeticOnly", "SetAltArrowKeyMode", "SetBlinkSpeed",
      "SetCountInvisibleLetters", "SetEnabled", "SetHighlightColor", "SetHistoryLines", "SetMaxBytes",
      "SetNumericFullRange", "SetPassword", "SetSecureText", "SetSecurityDisablePaste", "SetSecurityDisableSetText",
      "SetTextInsets", "SetVisibleTextByteLimit", "ToggleInputLanguage" },
    FontString = { "CalculateScreenAreaFromCharacterSpan", "CanNonSpaceWrap", "CanWordWrap",
      "FindCharacterIndexAtCoordinate", "GetFieldSize", "GetLineHeight", "GetMaxLines", "GetRotation",
      "GetTextScale", "GetUnboundedStringWidth", "GetWrappedWidth", "SetAlphaGradient", "SetFixedColor",
      "SetMaxLines", "SetNonSpaceWrap", "SetRotation", "SetTextHeight", "SetTextScale", "SetWordWrap", "ClearText" },
    Texture = { "AddMaskTexture", "GetBlendMode", "GetDesaturation", "GetHorizTile", "GetMaskTexture",
      "GetNumMaskTextures", "GetRotation", "GetTexCoord", "GetTexelSnappingBias", "GetTextureFileID",
      "GetTextureFilePath", "GetVertTile", "GetVertexOffset", "IsBlockingLoadRequested", "IsDesaturated",
      "IsSnappingToPixelGrid", "RemoveMaskTexture", "ResetTexCoord", "SetBlendMode", "SetBlockingLoadsRequested",
      "SetDesaturated", "SetDesaturation", "SetGradient", "SetHorizTile", "SetMask", "SetRotation",
      "SetSnapToPixelGrid", "SetTexCoord", "SetTexelSnappingBias", "SetVertTile", "SetVertexOffset",
      "SetTextureSliceMargins", "SetTextureSliceMode", "ClearTextureSlice", "GetTextureSliceMargins",
      "GetTextureSliceMode" },
    Line = { "GetEndPoint", "GetStartPoint", "GetThickness", "SetEndPoint", "SetStartPoint", "SetThickness" },
    ScrollFrame = { "UpdateScrollChildRect" },
    Slider = { "Disable", "Enable", "GetMinMaxValues", "GetObeyStepOnDrag", "GetOrientation", "GetStepsPerPage",
      "GetValue", "IsDraggingThumb", "IsEnabled", "SetEnabled", "SetMinMaxValues", "SetObeyStepOnDrag",
      "SetOrientation", "SetStepsPerPage", "SetThumbTexture", "SetValue" },
    StatusBar = { "GetFillStyle", "GetMinMaxValues", "GetOrientation", "GetReverseFill", "GetRotatesTexture",
      "GetStatusBarColor", "GetStatusBarTexture", "GetValue", "SetColorFill", "SetFillStyle", "SetMinMaxValues",
      "SetOrientation", "SetReverseFill", "SetRotatesTexture", "SetStatusBarColor", "SetStatusBarTexture",
      "SetValue", "IsStatusBarDesaturated", "SetStatusBarDesaturated" },
    GameTooltip = { "AddAtlas", "AddFontStrings", "AddSpellByID", "AddTexture", "AdvanceSecondaryCompareItem",
      "AppendText", "CopyTooltip", "FadeOut", "GetAnchorType", "GetCustomLineSpacing", "GetMinimumWidth",
      "GetPadding", "GetUnit", "IsEquippedItem", "IsUnit", "ResetSecondaryCompareItem", "SetAction",
      "SetAnchorType", "SetBackpackToken", "SetBuybackItem", "SetCompareItem", "SetCurrencyByID",
      "SetCurrencyToken", "SetCustomLineSpacing", "SetEquipmentSet", "SetInventoryItemByID", "SetItemByID",
      "SetLootItem", "SetMerchantItem", "SetMinimumWidth", "SetPadding", "SetPetAction", "SetQuestItem",
      "SetQuestLogItem", "SetTalent", "SetTotem", "SetTradeTargetItem", "SetUnit", "SetUnitBuff",
      "SetUnitBuffByAuraInstanceID", "SetUnitDebuff", "SetUnitDebuffByAuraInstanceID", "SetWorldCursor" },
    ScrollingMessageFrame = { "Clear", "SetFading", "SetTimeVisible", "SetMaxLines", "GetMaxLines", "SetInsertMode",
      "ScrollUp", "ScrollDown", "ScrollToTop", "ScrollToBottom", "GetNumMessages", "SetFadeDuration" },
    MessageFrame = { "Clear", "SetFading", "SetTimeVisible", "SetInsertMode", "SetFadeDuration" },
    Cooldown = { "SetCooldown", "Clear", "SetDrawEdge", "SetDrawSwipe", "SetSwipeColor", "SetReverse",
      "SetHideCountdownNumbers", "Pause", "Resume", "GetCooldownTimes", "GetCooldownDuration" },
    AnimationGroup = { "Play", "Stop", "Pause", "Finish", "Restart", "IsPaused", "IsDone", "SetLooping", "GetLooping",
      "GetAnimations", "SetToFinalAlpha", "GetDuration", "GetProgress", "SetScript", "GetScript", "HookScript" },
    Animation = { "Play", "Stop", "Pause", "IsPlaying", "SetDuration", "GetDuration", "SetStartDelay", "SetEndDelay",
      "SetOrder", "SetSmoothing", "SetFromAlpha", "SetToAlpha", "SetChange", "SetOffset", "SetScale", "SetDegrees",
      "SetOrigin", "SetTarget", "SetTargetKey", "SetChildKey", "GetProgress", "SetScript", "GetScript", "HookScript",
      -- SYNTHETIC stubs: FlipBook animation setters (retail API; the Forever client has the atlas per EllesmereUI)
      "SetFlipBookRows", "SetFlipBookColumns", "SetFlipBookFrames", "SetFlipBookFrameWidth",
      "SetFlipBookFrameHeight" },
    Font = { "CopyFontObject" },
  }
  F.REAL_METHODS = {}
  for t, names in pairs(lists) do
    local set = {}
    for _, n in ipairs(names) do set[n] = true end
    F.REAL_METHODS[t] = set
  end
  for _, t in ipairs({ "EditBox", "FontString", "Font", "MessageFrame", "ScrollingMessageFrame" }) do
    for _, n in ipairs(fontInstance) do F.REAL_METHODS[t][n] = true end
  end
end

local function st(obj) return F.state[obj] end

function F.new(otype, name, parent)
  local obj = {}
  local s = {
    otype = otype, name = name, parent = parent, shown = true, scripts = {}, events = {},
    points = {}, width = 0, height = 0, alpha = 1, scale = 1, children = {}, regions = {},
    level = 1, strata = "MEDIUM", id = 0, addon = M.loadingAddon or M.addonName,
    seq = #F.all + 1,
  }
  F.state[obj] = s
  setmetatable(obj, F.mts[otype])
  if name then _G[name] = obj end
  if parent and F.state[parent] then
    local ps = F.state[parent]
    if otype == "FontString" or otype == "Texture" or otype == "Line" or otype == "MaskTexture" then
      ps.regions[#ps.regions + 1] = obj
    else
      ps.children[#ps.children + 1] = obj
    end
  end
  if FR == F.methods[otype] or (F.methods[otype] and F.isFrameType(otype)) then
    F.all[#F.all + 1] = obj
  end
  return obj
end

function F.isFrameType(otype)
  local t = otype
  while t do
    if t == "Frame" then return true end
    t = F.parentType[t]
  end
  return false
end

function F.isVisible(obj)
  local s = F.state[obj]
  while s do
    if not s.shown then return false end
    if not s.parent then return true end
    s = F.state[s.parent]
  end
  return true
end

function F.callScript(obj, script, ...)
  local s = F.state[obj]
  local h = s and s.scripts[script]
  if h then
    return P.protectedCall("script " .. script .. " of " .. (s.name or s.otype), h, obj, ...)
  end
end

-- Region ----------------------------------------------------------------------
function R:GetObjectType() return st(self).otype end
function R:IsObjectType(t)
  local o = st(self).otype
  while o do
    if o == t then return true end
    o = F.parentType[o]
  end
  return false
end
function R:GetName() return st(self).name end
function R:GetDebugName() return st(self).name or ("<anonymous " .. st(self).otype .. ">") end
function R:GetParent() return st(self).parent end
function R:SetParent(p) st(self).parent = p end
function R:IsShown() return st(self).shown and true or false end
function R:IsVisible() return F.isVisible(self) end
function R:Show()
  local s = st(self)
  if not s.shown then
    s.shown = true
    if F.isVisible(self) then F.callScript(self, "OnShow") end
  end
end
function R:Hide()
  local s = st(self)
  if s.shown then
    local wasVisible = F.isVisible(self)
    s.shown = false
    if s.otype == "GameTooltip" then s.owner = nil end
    if wasVisible then F.callScript(self, "OnHide") end
  elseif s.otype == "GameTooltip" then
    s.owner = nil
  end
end
function R:SetShown(v) if v then self:Show() else self:Hide() end end
function R:SetPoint(...) local s = st(self); s.points[#s.points + 1] = { ... } end
function R:ClearAllPoints() st(self).points = {} end
function R:GetNumPoints() return #st(self).points end
function R:GetPoint(i) local p = st(self).points[i or 1]; if p then return unpack(p, 1, 5) end end
function R:SetAllPoints(rel)
  local s = st(self)
  s.points = { { "TOPLEFT", rel }, { "BOTTOMRIGHT", rel } }
end
function R:SetSize(w, h) local s = st(self); s.width = w or 0; s.height = h or s.width end
function R:SetWidth(w) st(self).width = w or 0 end
function R:SetHeight(h) st(self).height = h or 0 end
function R:GetWidth() return st(self).width end
function R:GetHeight() return st(self).height end
function R:GetSize() local s = st(self); return s.width, s.height end
function R:GetRect() local s = st(self); return 0, 0, s.width, s.height end
function R:GetLeft() return 0 end
function R:GetRight() return st(self).width end
function R:GetTop() return st(self).height end
function R:GetBottom() return 0 end
function R:GetCenter() local s = st(self); return s.width / 2, s.height / 2 end
function R:SetAlpha(a) st(self).alpha = a end
function R:GetAlpha() return st(self).alpha end
-- LITERAL (Forever 1.60.1 API documentation): takes a secret boolean; true draws the region, false hides it. The secret
-- alpha that comes back keeps the boolean's label.
function R:SetAlphaFromBoolean(v, yes, no)
  local s = SECRET[v]
  if s then st(self).alpha = P.newSecret("number", s.label) else st(self).alpha = v and (yes or 1) or (no or 0) end
end
function R:SetScale(x) st(self).scale = x end
function R:GetScale() return st(self).scale end
function R:GetEffectiveScale() return st(self).scale end
function R:SetID(id) st(self).id = id end
function R:GetID() return st(self).id end
function R:IsProtected() return false end
function R:IsForbidden() return false end
function R:CanChangeProtectedState() return true end
function R:IsMouseOver() return false end

-- FontString --------------------------------------------------------------------
function FS:SetText(text)
  if text ~= nil and not SECRET[text] and P.type(text) == "number" then text = P.tostring(text) end
  st(self).text = text
end
function FS:GetText() return st(self).text end
function FS:SetFormattedText(fmt, ...) st(self).text = format(fmt, ...) end
function FS:SetTextColor(r, g, b, a) st(self).color = { r or 1, g or 1, b or 1, a or 1 } end
function FS:GetTextColor()
  local c = st(self).color or { 1, 1, 1, 1 }
  return c[1], c[2], c[3], c[4]
end
function FS:SetFont(font, size, flags) local s = st(self); s.font = { font, size, flags }; return true end
-- SetFont overrides the font object; SetFontObject clears that, so GetFont reports the object's font again.
function FS:GetFont()
  local s = st(self)
  local o = s.fontObject
  if P.type(o) == "string" then o = _G[o] end           -- CreateFontString's template is a font object's name
  local f = s.font or (o and st(o) and st(o).font)
  if f then return f[1], f[2], f[3] end
  return "Fonts\\FRIZQT__.TTF", 12, ""
end
function FS:SetFontObject(o) local s = st(self); s.fontObject = o; s.font = nil end
function FS:GetFontObject() return st(self).fontObject end
function FS:GetStringWidth()
  local t = st(self).text
  if P.type(t) ~= "string" then return 0 end
  return #t * 6
end
function FS:GetStringHeight() return 12 end
function FS:GetNumLines() return 1 end
function FS:IsTruncated() return false end

-- Texture ----------------------------------------------------------------------
function TX:SetTexture(tex) st(self).texture = tex; return true end
function TX:GetTexture() return st(self).texture end
function TX:SetColorTexture(r, g, b, a) st(self).texture = { r, g, b, a } end
function TX:SetAtlas(atlas) st(self).atlas = atlas; return true end
function TX:GetAtlas() return st(self).atlas end
-- SYNTHETIC: a texture's animation group, as a frame's
function TX:CreateAnimationGroup(name) return F.new("AnimationGroup", name, nil) end
function TX:SetVertexColor(r, g, b, a) st(self).vertex = { r, g, b, a } end
function TX:SetVertexOffset(i, x, y)
  local s = st(self)
  s.corners = s.corners or {}
  s.corners[i] = { x, y }
end

-- AnimationGroup -----------------------------------------------------------------
function AG:CreateAnimation(atype, name)
  return F.new("Animation", name, nil)
end
function AG:IsPlaying() return false end

-- Frame --------------------------------------------------------------------------
F.KNOWN_EVENTS = {}
local function addEvents(list) for _, e in ipairs(list) do F.KNOWN_EVENTS[e] = true end end
-- LITERAL: every event probe 0.1.3 registered with "OK" (0.1.2 adds no other; there
-- LEARNED_SPELL_IN_TAB FAILED: unknown event).
addEvents({
  "PLAYER_LEVEL_UP", "PLAYER_EQUIPMENT_CHANGED", "CHARACTER_POINTS_CHANGED", "SPELLS_CHANGED",
  "LEARNED_SPELL_IN_SKILL_LINE", "PLAYER_TALENT_UPDATE", "COMBAT_RATING_UPDATE", "UNIT_STATS",
  "PLAYER_LEVEL_CHANGED", "SKILL_LINES_CHANGED", "ACTIVE_TALENT_GROUP_CHANGED", "TRAIT_CONFIG_UPDATED",
  "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_DEAD", "UNIT_SPELLCAST_SUCCEEDED",
  "UNIT_POWER_UPDATE", "UNIT_POWER_FREQUENT", "UNIT_MAXPOWER", "UNIT_AURA", "UNIT_INVENTORY_CHANGED",
  "BAG_UPDATE_DELAYED", "BANKFRAME_OPENED", "NAME_PLATE_UNIT_ADDED", "NAME_PLATE_UNIT_REMOVED",
  "UPDATE_MOUSEOVER_UNIT", "PLAYER_TARGET_CHANGED", "PLAYER_FOCUS_CHANGED", "UNIT_THREAT_LIST_UPDATE",
  "UNIT_THREAT_SITUATION_UPDATE", "ZONE_CHANGED_NEW_AREA", "PLAYER_ENTERING_WORLD", "UPDATE_INSTANCE_INFO",
})
-- LITERAL by use: the 0.1.3 addon (tests/fixtures) registered PLAYER_LOGIN without pcall on
-- the client that printed the probe. ADDON_ACTION_FORBIDDEN fired on that client (CHANGELOG
-- 0.1.1: "/reload raised ADDON_ACTION_FORBIDDEN"); the design names it and ..._BLOCKED.
addEvents({ "PLAYER_LOGIN", "ADDON_ACTION_FORBIDDEN", "ADDON_ACTION_BLOCKED" })
-- SYNTHETIC: load/unload events every client version has (the probe never registered them).
addEvents({ "ADDON_LOADED", "VARIABLES_LOADED", "PLAYER_LOGOUT", "PLAYER_LEAVING_WORLD" })
-- ASSUMED (design "Assumed" list; Mock.removeUnverified() makes it unknown).
addEvents({ "BANKFRAME_CLOSED" })
-- ASSUMED: in the Forever client's own API documentation, not registered by the probe.
addEvents({ "UNIT_SPELLCAST_SENT" })
-- Every other event is UNKNOWN by default: registering it raises the client's
-- unknown-event error, as LEARNED_SPELL_IN_TAB did on Forever (probe 0.1.2 l.205), and
-- Mock.fire refuses it. Neither probe nor the design shows that the events below exist on
-- Forever, although retail clients have them. Mock.allowSyntheticEvents() (all of them) or
-- Mock.allowEvents({ ... }) makes them registrable, for tests that need a richer client.
F.SYNTHETIC_EVENTS = {
  "GET_ITEM_INFO_RECEIVED", "PLAYERBANKSLOTS_CHANGED", "BAG_UPDATE",
  "ZONE_CHANGED", "ZONE_CHANGED_INDOORS", "PLAYER_ALIVE",
  "PLAYER_UNGHOST", "UNIT_HEALTH", "UNIT_MAXHEALTH", "LOADING_SCREEN_ENABLED", "LOADING_SCREEN_DISABLED",
  "PLAYER_MONEY", "PLAYER_XP_UPDATE", "UI_ERROR_MESSAGE", "PLAYER_FLAGS_CHANGED", "PLAYER_UPDATE_RESTING",
  "GROUP_ROSTER_UPDATE", "ENCOUNTER_START", "ENCOUNTER_END", "ITEM_DATA_LOAD_RESULT", "SPELL_DATA_LOAD_RESULT",
  "TRAIT_TREE_CHANGED", "TRAIT_NODE_CHANGED", "UNIT_TARGET", "BAG_UPDATE_COOLDOWN", "SPELL_UPDATE_COOLDOWN",
  "CHAT_MSG_SYSTEM", "CHAT_MSG_ADDON", "CVAR_UPDATE", "PLAYER_STARTED_MOVING", "PLAYER_STOPPED_MOVING",
  "UPDATE_INVENTORY_DURABILITY", "BAG_CONTAINER_UPDATE", "ITEM_LOCK_CHANGED", "PLAYER_MOUNT_DISPLAY_CHANGED",
  "TRAIT_CONFIG_LIST_UPDATED", "PLAYER_SPECIALIZATION_CHANGED", "UNIT_SPELLCAST_START", "UNIT_SPELLCAST_STOP",
  "UNIT_SPELLCAST_FAILED", "UNIT_SPELLCAST_INTERRUPTED", "UNIT_RESISTANCES", "UNIT_ATTACK_POWER",
  "UNIT_ATTACK_SPEED", "UNIT_DAMAGE", "SPELL_UPDATE_USABLE", "UNIT_NAME_UPDATE", "UNIT_LEVEL",
  "MERCHANT_SHOW", "MERCHANT_CLOSED", "LOOT_OPENED", "LOOT_CLOSED",
}
F.isSyntheticEvent = {}
for _, e in ipairs(F.SYNTHETIC_EVENTS) do F.isSyntheticEvent[e] = true end
function M.allowEvents(list)
  for _, e in ipairs(list) do
    if P.type(e) ~= "string" then error("Mock.allowEvents: event names must be strings", 2) end
    F.KNOWN_EVENTS[e] = true
  end
end
function M.allowSyntheticEvents() M.allowEvents(F.SYNTHETIC_EVENTS) end
function M.isKnownEvent(e) return F.KNOWN_EVENTS[e] == true end
-- Exists on the client but is protected: registering it raises ADDON_ACTION_FORBIDDEN.
F.FORBIDDEN_EVENTS = { COMBAT_LOG_EVENT_UNFILTERED = true }

function P.forbid(addon, func)
  local rec = { addon = addon or M.addonName, func = func, time = GetTime() }
  M.forbidden[#M.forbidden + 1] = rec
  P.dispatch("ADDON_ACTION_FORBIDDEN", rec.addon, func)
  return rec
end

local function registerEvent(self, event, units)
  local s = st(self)
  if F.FORBIDDEN_EVENTS[event] then
    -- What the real client did (CHANGELOG 0.1.1): ADDON_ACTION_FORBIDDEN, and "a blocked
    -- call doesn't raise a Lua error". SYNTHETIC: the event fires at once, the frame stays
    -- unregistered, RegisterEvent returns false, and the function name passed with the
    -- event is "UNKNOWN()" (what Forever passes was not recorded; do not test for it).
    P.forbid(s.addon, "UNKNOWN()")
    return false
  end
  if not F.KNOWN_EVENTS[event] then
    -- LITERAL (probe 0.1.2 l.205): the client's message for LEARNED_SPELL_IN_TAB was
    -- 'ForeverProtLoggerFrame:RegisterEvent(): ForeverProtLoggerFrame:RegisterEvent():
    -- Attempt to register unknown event "LEARNED_SPELL_IN_TAB"' (no file:line prefix).
    -- The mock's reason goes to Mock.warnings, not into the client's message.
    if F.isSyntheticEvent[event] then
      warn("RegisterEvent('" .. P.tostring(event) .. "'): a retail event, but neither probe 0.1.2/0.1.3 nor "
        .. "docs/addon-design.md shows it exists on Forever, so it is unknown here (Mock.allowEvents)")
    else
      warn("RegisterEvent('" .. P.tostring(event) .. "'): unknown event (not in the probe's event list or the design)")
    end
    local nm = s.name or "Frame"
    error(nm .. ":RegisterEvent(): " .. nm .. ":RegisterEvent(): Attempt to register unknown event \""
      .. P.tostring(event) .. "\"", 0)
  end
  local list = F.events[event]
  if not list then list = {}; F.events[event] = list end
  if not s.events[event] then list[#list + 1] = self end
  s.events[event] = { units = units }
  return true
end
function FR:RegisterEvent(event) return registerEvent(self, event, nil) end
function FR:RegisterUnitEvent(event, ...)
  local units = {}
  for i = 1, select("#", ...) do
    local u = select(i, ...)
    if u then units[u] = true end
  end
  return registerEvent(self, event, units)
end
function FR:UnregisterEvent(event)
  local s = st(self)
  if s.events[event] then
    s.events[event] = nil
    local list = F.events[event]
    for i = #list, 1, -1 do if list[i] == self then P.tremove(list, i) end end
  end
end
function FR:UnregisterAllEvents()
  local s = st(self)
  for event in pairs(s.events) do self:UnregisterEvent(event) end
end
function FR:IsEventRegistered(event)
  local r = st(self).events[event]
  if r then return true end
  return false
end
function FR:RegisterAllEvents() warn("RegisterAllEvents called (not modelled)") end

function FR:SetScript(script, fn)
  if fn ~= nil and P.type(fn) ~= "function" then
    error((st(self).name or "Frame") .. ":SetScript(): Usage: SetScript(\"type\", function)", 2)
  end
  st(self).scripts[script] = fn
end
function FR:GetScript(script) return st(self).scripts[script] end
function FR:HasScript(script) return P.type(script) == "string" and P.sfind(script, "^On") ~= nil end
function FR:HookScript(script, fn)
  local s = st(self)
  local old = s.scripts[script]
  if old then
    s.scripts[script] = function(...) old(...); return fn(...) end
  else
    s.scripts[script] = fn
  end
  return true
end
function FR:CreateFontString(name, layer, template)
  if name and P.sfind(name, "$parent", 1, true) then name = P.sgsub(name, "%$parent", st(self).name or "") end
  local fs = F.new("FontString", name, self)
  if template then st(fs).fontObject = template end
  return fs
end
function FR:CreateTexture(name, layer, template, sublevel)
  if name and P.sfind(name, "$parent", 1, true) then name = P.sgsub(name, "%$parent", st(self).name or "") end
  local t = F.new("Texture", name, self)
  st(t).layer, st(t).sublevel = layer, sublevel
  return t
end
function FR:CreateLine(name) return F.new("Line", name, self) end
function FR:CreateMaskTexture(name) return F.new("MaskTexture", name, self) end
function FR:CreateAnimationGroup(name) return F.new("AnimationGroup", name, nil) end
function FR:GetChildren() return unpack(st(self).children) end
function FR:GetNumChildren() return #st(self).children end
function FR:GetRegions() return unpack(st(self).regions) end
function FR:GetNumRegions() return #st(self).regions end
function FR:SetFrameStrata(x) st(self).strata = x end
function FR:GetFrameStrata() return st(self).strata end
function FR:SetFrameLevel(x) st(self).level = x end
function FR:GetFrameLevel() return st(self).level end
function FR:IsMouseEnabled() return st(self).mouse or false end
function FR:EnableMouse(v) st(self).mouse = v and true or false end
function FR:IsMovable() return st(self).movable or false end
function FR:SetMovable(v) st(self).movable = v and true or false end
function FR:IsUserPlaced() return false end
-- LITERAL by use: the 0.1.x copy popup (tests/fixtures, buildPopup) called these on Forever
-- and showed (design, "Inferred"). Behaviour SYNTHETIC: stored, nothing moves.
function FR:SetClampedToScreen(v) st(self).clamped = v and true or false end
function FR:IsClampedToScreen() return st(self).clamped or false end
function FR:RegisterForDrag(...) st(self).dragButtons = { ... } end
function FR:StartMoving() st(self).moving = true end
function FR:StopMovingOrSizing() st(self).moving = false end
function FR:SetAttribute(k, v) local s = st(self); s.attrs = s.attrs or {}; s.attrs[k] = v end
function FR:GetAttribute(k) local s = st(self); return s.attrs and s.attrs[k] end

-- Button -----------------------------------------------------------------------
local function buttonFontString(self)
  local s = st(self)
  if not s.fontString then s.fontString = F.new("FontString", nil, self) end
  return s.fontString
end
function BT:SetText(t) buttonFontString(self):SetText(t) end
function BT:GetText() return buttonFontString(self):GetText() end
function BT:SetFormattedText(fmt, ...) buttonFontString(self):SetText(format(fmt, ...)) end
function BT:GetFontString() return buttonFontString(self) end
function BT:SetFontString(fs) st(self).fontString = fs end
function BT:Enable() st(self).disabled = false end
function BT:Disable() st(self).disabled = true end
function BT:SetEnabled(v) st(self).disabled = not v end
function BT:IsEnabled() return not st(self).disabled end
function BT:Click(button, down)
  if st(self).disabled then return end
  F.callScript(self, "PreClick", button or "LeftButton", down or false)
  F.callScript(self, "OnClick", button or "LeftButton", down or false)
  F.callScript(self, "PostClick", button or "LeftButton", down or false)
end
local function buttonTexture(key)
  return function(self, tex)
    local s = st(self)
    if not s[key] then s[key] = F.new("Texture", nil, self) end
    if tex ~= nil and P.type(tex) ~= "table" then s[key]:SetTexture(tex) end
    return s[key]
  end
end
BT.SetNormalTexture = buttonTexture("normalTexture")
BT.GetNormalTexture = buttonTexture("normalTexture")
BT.SetPushedTexture = buttonTexture("pushedTexture")
BT.GetPushedTexture = buttonTexture("pushedTexture")
BT.SetHighlightTexture = buttonTexture("highlightTexture")
BT.GetHighlightTexture = buttonTexture("highlightTexture")
BT.SetDisabledTexture = buttonTexture("disabledTexture")
BT.GetDisabledTexture = buttonTexture("disabledTexture")
function CB:SetChecked(v) st(self).checked = v and true or false end
function CB:GetChecked() return st(self).checked or false end

-- EditBox ------------------------------------------------------------------------
local function recordEditText(self)
  local s = st(self)
  local t = s.text
  M.editboxTexts[#M.editboxTexts + 1] = { name = s.name, text = SECRET[t] and "<secret>" or t }
end
function EB:SetText(text)
  if text == nil then error((st(self).name or "EditBox") .. ":SetText(): Usage: SetText(\"text\")", 2) end
  if P.type(text) == "number" then text = P.tostring(text) end
  local s = st(self)
  if P.type(text) == "string" and (s.maxLetters or 0) > 0 and #text > s.maxLetters then
    text = P.ssub(text, 1, s.maxLetters)
  end
  s.text = text
  s.cursor = P.type(text) == "string" and #text or 0
  recordEditText(self)
  F.callScript(self, "OnTextChanged", false)
end
function EB:GetText() return st(self).text or "" end
function EB:Insert(text)
  local s = st(self)
  if P.type(text) == "number" then text = P.tostring(text) end
  local cur = s.text or ""
  s.text = cur .. (text or "")
  recordEditText(self)
  F.callScript(self, "OnTextChanged", false)
end
function EB:SetMultiLine(v) st(self).multiLine = v and true or false end
function EB:IsMultiLine() return st(self).multiLine or false end
function EB:SetMaxLetters(n) st(self).maxLetters = n end
function EB:GetMaxLetters() return st(self).maxLetters or 0 end
-- LITERAL by use (the 0.1.x copy popup, as above).
function EB:SetMaxBytes(n) st(self).maxBytes = n end
function EB:GetMaxBytes() return st(self).maxBytes or 0 end
function EB:SetFontObject(font) st(self).fontObject = font end
function EB:GetFontObject() return st(self).fontObject end
function EB:GetNumLetters() local t = st(self).text; return P.type(t) == "string" and #t or 0 end
function EB:SetCursorPosition(n) st(self).cursor = n end
function EB:GetCursorPosition() return st(self).cursor or 0 end
function EB:HighlightText(a, b) st(self).highlight = { a or 0, b or -1 } end
function EB:SetFocus() st(self).focus = true end
function EB:ClearFocus() st(self).focus = false end
function EB:HasFocus() return st(self).focus or false end
function EB:SetAutoFocus(v) st(self).autoFocus = v and true or false end
function EB:SetNumeric(v) st(self).numeric = v and true or false end
function EB:IsNumeric() return st(self).numeric or false end
function EB:GetNumber() return P.tonumber(st(self).text or "") or 0 end
function EB:SetNumber(n) self:SetText(P.tostring(n)) end

-- ScrollFrame ----------------------------------------------------------------------
function SF:SetScrollChild(child)
  local s = st(self)
  s.scrollChild = child
  if child and st(child) then st(child).parent = self end
end
function SF:GetScrollChild() return st(self).scrollChild end
function SF:SetVerticalScroll(v) st(self).vscroll = v end
function SF:GetVerticalScroll() return st(self).vscroll or 0 end
function SF:GetVerticalScrollRange() return 0 end
function SF:SetHorizontalScroll(v) st(self).hscroll = v end
function SF:GetHorizontalScroll() return st(self).hscroll or 0 end
function SF:GetHorizontalScrollRange() return 0 end

-- Slider / StatusBar -------------------------------------------------------------
local function valueMethods(m)
  function m:SetMinMaxValues(a, b) local s = st(self); s.minv = a; s.maxv = b end
  function m:GetMinMaxValues() local s = st(self); return s.minv or 0, s.maxv or 0 end
  function m:SetValue(v)
    local s = st(self)
    if s.value ~= v then
      s.value = v
      F.callScript(self, "OnValueChanged", v, false)
    end
  end
  function m:GetValue() return st(self).value or 0 end
end
valueMethods(SL)
valueMethods(SB)
function SL:SetValueStep(v) st(self).step = v end
function SL:GetValueStep() return st(self).step or 0 end
function SL:GetThumbTexture() local s = st(self); s.thumb = s.thumb or F.new("Texture", nil, self); return s.thumb end

-- Message frames ---------------------------------------------------------------------
function SMF:AddMessage(text, r, g, b, ...)
  local s = st(self)
  local line = SECRET[text] and "<secret>" or P.tostring(text)
  s.messages = s.messages or {}
  s.messages[#s.messages + 1] = line
  if s.isChat then P.addChat(line) end
end
SMF.AddMsg = SMF.AddMessage
function MF:AddMessage(text, ...)
  local s = st(self)
  local line = SECRET[text] and "<secret>" or P.tostring(text)
  s.messages = s.messages or {}
  s.messages[#s.messages + 1] = line
  if s.isUIErrors then M.uiErrors[#M.uiErrors + 1] = line end
end

-- CreateFrame and templates ---------------------------------------------------------
function CreateFrame(frameType, name, parent, template, id)
  if P.type(frameType) ~= "string" then error("CreateFrame(): frameType must be a string", 2) end
  local otype = F.lowerType[P.slower(frameType)]
  if not otype then error("CreateFrame(): Unknown frame type '" .. frameType .. "'", 2) end
  if name ~= nil and P.type(name) ~= "string" then error("CreateFrame(): name must be a string or nil", 2) end
  if name and P.sfind(name, "$parent", 1, true) then
    local pn = parent and st(parent) and st(parent).name or ""
    name = P.sgsub(name, "%$parent", pn)
  end
  if parent ~= nil and not (P.type(parent) == "table" and st(parent)) then
    error("CreateFrame(): parent must be a frame or nil", 2)
  end
  local obj = F.new(otype, name, parent)
  if id then st(obj).id = id end
  if template ~= nil then
    if P.type(template) ~= "string" then error("CreateFrame(): template must be a string", 2) end
    for tname in P.sgmatch(template, "[^,]+") do
      tname = P.sgsub(P.sgsub(tname, "^%s+", ""), "%s+$", "")
      local apply = F.templates[tname]
      if apply then
        apply(obj, st(obj))
      else
        warn("CreateFrame: template '" .. tname .. "' is not modelled (accepted as a plain " .. otype .. ")")
      end
    end
  end
  return obj
end

local function closeButton(parent, name)
  local b = F.new("Button", name, parent)
  st(b).scripts.OnClick = function(self) local p = st(self).parent; if p then p:Hide() end end
  return b
end
-- Templates. INFERRED (design "API inventory" > Inferred): the 0.1.x copy popup showed on
-- Forever, built from BasicFrameTemplateWithInset, BackdropTemplate or a plain frame (which
-- one was not recorded); UIPanelScrollFrameTemplate likewise. CONFIRMED: GameTooltipTemplate
-- (the probe's scan tooltip, probe 0.1.3 l.128-151). The children each template adds are
-- SYNTHETIC (retail): BasicFrameTemplate(WithInset) has TitleText, CloseButton (hides the
-- parent), Bg, TitleBg (and Inset, InsetBg) and, like on retail, no SetBackdrop.
F.templates.BasicFrameTemplate = function(obj, s)
  rawset(obj, "TitleText", F.new("FontString", nil, obj))
  rawset(obj, "CloseButton", closeButton(obj, s.name and (s.name .. "CloseButton") or nil))
  rawset(obj, "Bg", F.new("Texture", nil, obj))
  rawset(obj, "TitleBg", F.new("Texture", nil, obj))
end
F.templates.BasicFrameTemplateWithInset = function(obj, s)
  F.templates.BasicFrameTemplate(obj, s)
  rawset(obj, "Inset", F.new("Frame", nil, obj))
  rawset(obj, "InsetBg", F.new("Texture", nil, obj))
end
-- UIPanelScrollFrameTemplate: a ScrollBar slider with up/down buttons.
F.templates.UIPanelScrollFrameTemplate = function(obj, s)
  local n = s.name
  local bar = F.new("Slider", n and (n .. "ScrollBar") or nil, obj)
  rawset(obj, "ScrollBar", bar)
  rawset(bar, "ScrollUpButton", F.new("Button", n and (n .. "ScrollBarScrollUpButton") or nil, bar))
  rawset(bar, "ScrollDownButton", F.new("Button", n and (n .. "ScrollBarScrollDownButton") or nil, bar))
end
-- BackdropTemplate: BackdropTemplateMixin's methods on the frame (SYNTHETIC: stores the
-- values, draws nothing). Without this template a frame has no SetBackdrop.
F.templates.BackdropTemplate = function(obj, s)
  rawset(obj, "SetBackdrop", function(self, info) s.backdrop = info end)
  rawset(obj, "GetBackdrop", function(self) return s.backdrop end)
  rawset(obj, "ApplyBackdrop", function(self) end)
  rawset(obj, "ClearBackdrop", function(self) s.backdrop = nil end)
  rawset(obj, "HasBackdropInfo", function(self, info) return s.backdrop == info end)
  rawset(obj, "SetBackdropColor", function(self, r, g, b, a) s.backdropColor = { r, g, b, a } end)
  rawset(obj, "GetBackdropColor", function(self)
    local c = s.backdropColor or { 1, 1, 1, 1 }
    return c[1], c[2], c[3], c[4]
  end)
  rawset(obj, "SetBackdropBorderColor", function(self, r, g, b, a) s.backdropBorder = { r, g, b, a } end)
  rawset(obj, "GetBackdropBorderColor", function(self)
    local c = s.backdropBorder or { 1, 1, 1, 1 }
    return c[1], c[2], c[3], c[4]
  end)
end
F.templates.UIPanelCloseButton = function(obj)
  st(obj).scripts.OnClick = function(self) local p = st(self).parent; if p then p:Hide() end end
end
F.templates.UIPanelCloseButtonNoScripts = function() end
F.templates.UIPanelCloseButtonDefaultAnchors = F.templates.UIPanelCloseButton
F.templates.UIPanelButtonTemplate = function() end
F.templates.InputBoxTemplate = function() end
F.templates.UICheckButtonTemplate = function() end
F.templates.GameTooltipTemplate = function(obj, s)
  s.tipLines = {}
  s.tipStrings = {}
  s.shown = false   -- tooltips start hidden
  for i = 1, 8 do F.tipEnsure(obj, i) end
end

-- UIParent, chat frames, fonts ---------------------------------------------------------
UIParent = F.new("Frame", "UIParent", nil)
WorldFrame = F.new("Frame", "WorldFrame", nil)
DEFAULT_CHAT_FRAME = F.new("ScrollingMessageFrame", "ChatFrame1", UIParent)
st(DEFAULT_CHAT_FRAME).isChat = true
SELECTED_CHAT_FRAME = DEFAULT_CHAT_FRAME
UIErrorsFrame = F.new("MessageFrame", "UIErrorsFrame", UIParent)
st(UIErrorsFrame).isUIErrors = true
UISpecialFrames = {}
SlashCmdList = {}
for _, fname in ipairs({ "GameFontNormal", "GameFontNormalSmall", "GameFontNormalLarge", "GameFontHighlight",
  "GameFontHighlightSmall", "GameFontHighlightLarge", "GameFontDisable", "GameFontDisableSmall", "GameFontRed",
  "GameFontGreen", "GameFontWhite", "ChatFontNormal", "ChatFontSmall", "NumberFontNormal", "GameTooltipText",
  "GameTooltipTextSmall", "GameTooltipHeaderText", "SystemFont_Small", "SystemFont_Med1" }) do
  _G[fname] = F.new("Font", fname, nil)
  -- Each font object has its own size, so a test can tell them apart through FontString:GetFont().
  local size = P.sfind(fname, "Small", 1, true) and 10 or P.sfind(fname, "Large", 1, true) and 16 or 12
  st(_G[fname]).font = { "Fonts\\FRIZQT__.TTF", size, "" }
end
function CreateFont(name) return F.new("Font", name, nil) end

-------------------------------------------------------------------------------
-- 6. Event dispatch, timers, slash commands
-------------------------------------------------------------------------------
function P.dispatch(event, ...)
  local list = F.events[event]
  if not list or #list == 0 then return 0 end
  local copy = {}
  for i = 1, #list do copy[i] = list[i] end
  local unit = ...
  local n = 0
  for i = 1, #copy do
    local f = copy[i]
    local s = st(f)
    local reg = s.events[event]
    if reg and (not reg.units or (unit ~= nil and reg.units[unit])) then
      local h = s.scripts.OnEvent
      if h then
        n = n + 1
        P.protectedCall("event " .. event, h, f, event, ...)
      end
    end
  end
  return n
end

-- Fires an event to every frame registered for it, in registration order, each under
-- its own protected call. Returns the number of handlers called.
function M.fire(event, ...)
  if not F.KNOWN_EVENTS[event] then
    error("Mock.fire: '" .. P.tostring(event) .. "' is not an event of this client (see F.KNOWN_EVENTS; "
      .. "Mock.allowEvents adds one)", 2)
  end
  return P.dispatch(event, ...)
end

function M.registeredFrames(event)
  local out = {}
  for i, f in ipairs(F.events[event] or {}) do out[i] = f end
  return out
end

local TM = { list = {}, seq = 0 }
M.TM = TM

-- Timers (SYNTHETIC model; the probe shows only that C_Timer.After/NewTicker exist).
-- Time advances in frames. In each frame GetTime() is the frame's time (constant during
-- the frame). A frame first runs the timers that are due by its time and were created
-- before the frame began (by due time, then creation order), then the OnUpdate scripts of
-- the visible frames (creation order) with the elapsed time. So a timer created during a
-- frame (C_Timer.After(0, f) included) runs in a later frame, never in the same one.
-- Every callback runs under its own protected call; errors go to Mock.errors.
T.frameNo = 0
function P.schedule(delay, fn, kind)
  if P.type(delay) ~= "number" then error("bad delay", 3) end
  local d = delay
  if d < 0.001 then d = 0.001 end
  TM.seq = TM.seq + 1
  local rec = { due = T.now_us + P.floor(d * 1e6 + 0.5), seq = TM.seq, fn = fn, kind = kind or "timer",
    frame = T.frameNo }
  TM.list[#TM.list + 1] = rec
  return rec
end

local function nextDue(limit, frameNo)
  local best, bi
  for i, r in ipairs(TM.list) do
    if not r.cancelled and r.due <= limit and r.frame < frameNo then
      if not best or r.due < best.due or (r.due == best.due and r.seq < best.seq) then best, bi = r, i end
    end
  end
  return best, bi
end

function P.runDueTimers(limit, frameNo)
  while true do
    local r, i = nextDue(limit, frameNo)
    if not r then break end
    P.tremove(TM.list, i)
    if r.kind == "ticker" then
      local h = r.handle
      h._calls = h._calls + 1
      if h._iterations and h._calls >= h._iterations then
        h._cancelled = true
      else
        local again = P.schedule(h._interval, r.fn, "ticker")
        again.handle = h
        h._rec = again
      end
      P.protectedCall("C_Timer ticker", r.fn, h)
    elseif r.kind == "newtimer" then
      r.handle._cancelled = true
      P.protectedCall("C_Timer timer", r.fn, r.handle)
    elseif r.kind == "internal" then
      P.protectedCall("mock " .. (r.label or "internal"), r.fn)
    else
      P.protectedCall("C_Timer.After", r.fn)
    end
  end
  -- drop cancelled records
  for i = #TM.list, 1, -1 do if TM.list[i].cancelled then P.tremove(TM.list, i) end end
end

T.frame_us = 0
function P.runOnUpdate(elapsed)
  local list = {}
  for i = 1, #F.all do list[i] = F.all[i] end
  for i = 1, #list do
    local f = list[i]
    local s = F.state[f]
    if s and s.scripts.OnUpdate and F.isVisible(f) then
      P.protectedCall("script OnUpdate of " .. (s.name or s.otype), s.scripts.OnUpdate, f, elapsed)
    end
  end
end

-- Moves the virtual clock forward by `seconds` in frames of `step` seconds (default 0.025,
-- i.e. 40 frames per second; the last frame may be shorter). See the timer model above.
-- SYNTHETIC frame rate. Not 0.05: the design takes a time() tick as the clock anchor at
-- once only if it was seen in a frame of 50 ms or less, and GetTime() differences of 50 ms
-- frames are 0.05 +- 1e-12 (about 40% of them are above 0.05), so a 50 ms default would sit
-- exactly on that bound. Pass a larger step to model a slow client (e.g. 0.4).
M.DEFAULT_STEP = 0.025
function M.advance(seconds, step)
  seconds = seconds or 0
  step = step or M.DEFAULT_STEP
  local total = P.floor(seconds * 1e6 + 0.5)
  local stepUs = P.floor(step * 1e6 + 0.5)
  if stepUs < 1 then stepUs = 1 end
  local stop = T.now_us + total
  while T.now_us < stop do
    local nxt = T.now_us + stepUs
    if nxt > stop then nxt = stop end
    T.now_us = nxt
    T.frameNo = T.frameNo + 1
    P.runDueTimers(nxt, T.frameNo)
    local elapsed = (nxt - T.frame_us) / 1e6
    T.frame_us = nxt
    P.runOnUpdate(elapsed)
  end
end

local function makeTimerHandle(interval, iterations)
  local h = { _interval = interval, _iterations = iterations, _calls = 0, _cancelled = false }
  function h:Cancel()
    self._cancelled = true
    if self._rec then self._rec.cancelled = true end
  end
  function h:IsCancelled() return self._cancelled end
  return h
end

-- C_Timer: After and NewTicker exist (LITERAL, probe 0.1.3 l.258-259: "exists (function)");
-- NewTimer comes from the same Blizzard file and is SYNTHETIC here. That a callback fires
-- at all is ASSUMED (design: "a C_Timer.After callback firing"); after
-- Mock.removeUnverified() the functions still exist but no callback ever runs.
C_Timer = {}
function C_Timer.After(seconds, callback)
  if P.type(seconds) ~= "number" or P.type(callback) ~= "function" then
    error("Usage: C_Timer.After(seconds, callback)", 2)
  end
  if P.timerCallbacksRemoved then return end
  P.schedule(seconds, callback, "after")
end
function C_Timer.NewTimer(seconds, callback)
  if P.type(seconds) ~= "number" or P.type(callback) ~= "function" then
    error("Usage: C_Timer.NewTimer(seconds, callback)", 2)
  end
  local h = makeTimerHandle(seconds, 1)
  if P.timerCallbacksRemoved then return h end
  local r = P.schedule(seconds, callback, "newtimer")
  r.handle = h
  h._rec = r
  return h
end
function C_Timer.NewTicker(seconds, callback, iterations)
  if P.type(seconds) ~= "number" or P.type(callback) ~= "function" then
    error("Usage: C_Timer.NewTicker(seconds, callback[, iterations])", 2)
  end
  local h = makeTimerHandle(seconds, iterations)
  if P.timerCallbacksRemoved then return h end
  local r = P.schedule(seconds, callback, "ticker")
  r.handle = h
  h._rec = r
  return h
end

function P.after(seconds, fn, label)
  local r = P.schedule(seconds, fn, "internal")
  r.label = label
  return r
end

-- Runs a slash command line like the chat edit box does. Returns true if a handler
-- was found and ran without error.
function M.runSlash(text)
  local cmd, rest = P.smatch(text, "^%s*(/%S+)%s*(.-)%s*$")
  if not cmd then return false, "not a slash command" end
  local lcmd = P.slower(cmd)
  for key, handler in pairs(SlashCmdList) do
    for i = 1, 20 do
      local v = _G["SLASH_" .. key .. i]
      if v == nil then break end
      if P.type(v) == "string" and P.slower(v) == lcmd then
        local ok = P.protectedCall("slash " .. text, handler, rest, DEFAULT_CHAT_FRAME)
        return ok, key
      end
    end
  end
  warn("runSlash: no handler for " .. cmd)
  return false, "no handler for " .. cmd
end

-- StaticPopup (ASSUMED in the design: StaticPopupDialogs / StaticPopup_Show).
StaticPopupDialogs = {}
P.popup = nil
function StaticPopup_Show(which, text1, text2, data, insertedFrame)
  local info = StaticPopupDialogs and StaticPopupDialogs[which]
  if not info then return nil end
  local dialog = st(_G.StaticPopup1 or {}) and _G.StaticPopup1
  if not dialog then
    dialog = F.new("Frame", "StaticPopup1", UIParent)
    rawset(dialog, "text", F.new("FontString", "StaticPopup1Text", dialog))
    rawset(dialog, "button1", F.new("Button", "StaticPopup1Button1", dialog))
    rawset(dialog, "button2", F.new("Button", "StaticPopup1Button2", dialog))
  end
  -- Like the client's dialog:SetFormattedText(info.text, text1, text2): a bad format or
  -- argument (a secret value, a nil for %s) raises in the caller.
  local text = info.text or ""
  if P.type(text) == "string" then
    text = format(text, text1, text2)
  end
  dialog.which = which
  dialog.data = data
  dialog.text:SetText(text)
  P.popup = { which = which, info = info, dialog = dialog, text = text, data = data }
  M.popups[#M.popups + 1] = { which = which, text = text }
  st(dialog).shown = true
  if info.OnShow then P.protectedCall("StaticPopup OnShow " .. which, info.OnShow, dialog, data) end
  return dialog
end
function StaticPopup_Hide(which, data)
  local p = P.popup
  if p and p.which == which then
    P.popup = nil
    st(p.dialog).shown = false
    if p.info.OnHide then P.protectedCall("StaticPopup OnHide " .. which, p.info.OnHide, p.dialog, p.data) end
  end
end
function StaticPopup_Visible(which)
  local p = P.popup
  if p and p.which == which then return "StaticPopup1", p.dialog end
  return nil
end
function M.popupShown()
  local p = P.popup
  if p then return p.which, p.text end
  return nil
end
function M.acceptPopup()
  local p = P.popup
  if not p then error("Mock.acceptPopup: no StaticPopup is shown", 2) end
  local keep = false
  if p.info.OnAccept then
    local ok, r = P.protectedCall("StaticPopup OnAccept " .. p.which, p.info.OnAccept, p.dialog, p.data, p.dialog.data2)
    keep = ok and r and true or false
  end
  if not keep then StaticPopup_Hide(p.which) end
  return true
end
function M.cancelPopup()
  local p = P.popup
  if not p then error("Mock.cancelPopup: no StaticPopup is shown", 2) end
  if p.info.OnCancel then
    P.protectedCall("StaticPopup OnCancel " .. p.which, p.info.OnCancel, p.dialog, p.data, "clicked")
  end
  StaticPopup_Hide(p.which)
  return true
end

function M.lastEditBoxText()
  local e = M.editboxTexts[#M.editboxTexts]
  return e and e.text
end

-------------------------------------------------------------------------------
-- 7. Game data and state
-------------------------------------------------------------------------------
local D = {}   -- static data
local S = {}   -- mutable state (the Mock.* controls change it)
M.D, M.S = D, S

-- 7.1 Build -------------------------------------------------------------------------
-- LITERAL (probe 0.1.3 "== Build =="):
function GetBuildInfo() return "1.60.1", "71346", "Dec  7 2026", 16001, "", " " end
WOW_PROJECT_ID = 18
WOW_PROJECT_CLASSIC = 2
function GetClassicExpansionLevel() return 0 end
function GetExpansionLevel() return 0 end

-- 7.2 Character -----------------------------------------------------------------------
-- LITERAL: name, level, class file, GUID ("Phiir, level 46 PALADIN", UnitGUID(player)).
-- classID 2: LITERAL (the probe called GetNumSpecializationsForClassID(2)).
-- SYNTHETIC: localized class name, realm (from config/constants.yaml log_name), race,
-- faction (Alliance per docs/prompt.md), sex.
D.player = {
  name = "Phiir", classLocal = "Paladin", classFile = "PALADIN", classID = 2,
  guid = "Player-6925-003DB1F8", realm = "Gravesworn",
  race = "Human", raceFile = "Human", raceID = 1, faction = "Alliance", factionLocal = "Alliance", sex = 2,
}
S.level = 46

-- 7.3 Stats (LITERAL: probe 0.1.3 "== Stats ==" except where marked) ---------------------
D.stats = {
  UnitStat = { { 147, 147, 69, 0 }, { 63, 63, 14, 0 }, { 228, 228, 151, 0 }, { 71, 71, 19, 0 }, { 91, 91, 28, 0 } },
  UnitArmor = { 537, 4273, 4273, 3736 },
  UnitAttackPower = { 412, 0, 0 },
  UnitDamage = { 80.9143, 102.914, 0, 0, 0, 0, 1 },
  UnitHealthMax = 3956,
  UnitPowerMax = 1949,
  GetDodgeChance = 5.6306, GetParryChance = 6.69125, GetBlockChance = 5.76, GetShieldBlock = 58,
  GetCritChance = 10.8306, GetHitModifier = 3, GetSpellHitModifier = 3, GetSpellBonusHealing = 73,
  -- school 2 LITERAL; schools 1, 3..7 SYNTHETIC
  GetSpellCritChance = { 11.0691, 11.0691, 11.0691, 11.0691, 11.0691, 11.0691, 11.0691 },
  GetSpellBonusDamage = { 0, 67, 48, 48, 48, 48, 48 },
  GetManaRegen = { 17.626, 0.001 },
  GetExpertise = { 0, 0, 0 },
  UnitResistance = {
    [0] = { 537, 4273, 4273, 3736 }, [1] = { 0, 0, 0, 0 }, [2] = { 0, 0, 0, 0 }, [3] = { 0, 0, 0, 0 },
    [4] = { 0, 0, 0, 0 }, [5] = { 5, 5, 5, 0 }, [6] = { 0, 0, 0, 0 },
  },
  -- GetCombatRating(1..30) non-zero: 4=15, 6=15, 7=15, 8=15 (LITERAL). Bonuses 4 -> 1,
  -- 6 -> 1.5, 8 -> 1.5 LITERAL; 7's bonus was not printed: 1.5 SYNTHETIC.
  ratings = { [4] = { 15, 1 }, [6] = { 15, 1.5 }, [7] = { 15, 1.5 }, [8] = { 15, 1.5 } },
  UnitDefenseSkill = { 230, 0 },       -- ASSUMED API, SYNTHETIC values (level 46: 230 max skill)
  GetExpertisePercent = { 0, 0 },      -- ASSUMED API, SYNTHETIC values
}
M.stats = D.stats   -- tests may change values here

-- CR_* constants. LITERAL: the ten printed by probe 0.1.3. SYNTHETIC: 1, 7, 10 (retail values).
CR_WEAPON_SKILL = 1
CR_DEFENSE_SKILL = 2
CR_DODGE = 3
CR_PARRY = 4
CR_BLOCK = 5
CR_HIT_MELEE = 6
CR_HIT_RANGED = 7
CR_HIT_SPELL = 8
CR_CRIT_MELEE = 9
CR_CRIT_RANGED = 10
CR_CRIT_SPELL = 11
CR_HASTE_MELEE = 18
CR_EXPERTISE = 24

local function isPlayer(unit)
  return unit == "player" or (P.type(unit) == "string" and P.slower(unit) == "player")
end
P.isPlayer = isPlayer

-- Stats of a unit other than the player: SYNTHETIC zeros (the probe only asked for "player").
function UnitStat(unit, i)
  if not isPlayer(unit) then return 0, 0, 0, 0 end
  local s = D.stats.UnitStat[i]
  if not s then return nil end
  return s[1], s[2], s[3], s[4]
end
function UnitArmor(unit)
  if not isPlayer(unit) then return 0, 0, 0, 0 end
  local a = D.stats.UnitArmor
  return a[1], a[2], a[3], a[4]
end
function UnitAttackPower(unit)
  if not isPlayer(unit) then return 0, 0, 0 end
  local a = D.stats.UnitAttackPower
  return a[1], a[2], a[3]
end
-- LITERAL returns for "player" (D.stats); other units SYNTHETIC.
function UnitDamage(unit)
  if not isPlayer(unit) then return 0, 0, 0, 0, 0, 0, 1 end
  local a = D.stats.UnitDamage
  return a[1], a[2], a[3], a[4], a[5], a[6], a[7]
end
-- LITERAL arity: "UnitAttackSpeed(player): 1.9, nil, nil"
function UnitAttackSpeed(unit)
  if not isPlayer(unit) then return 2, nil, nil end
  return 1.9, nil, nil
end
function UnitHealthMax(unit)
  if isPlayer(unit) then return D.stats.UnitHealthMax end
  if unit == "target" and S.target then return S.target.healthMax end
  return 0
end
function UnitPowerMax(unit, powerType)
  if isPlayer(unit) and (powerType == nil or powerType == 0) then return D.stats.UnitPowerMax end
  return 0
end
function UnitPowerType(unit) return 0, "MANA" end   -- SYNTHETIC
-- LITERAL: current mana is secret even out of combat ("UnitPower(player,0): <secret>",
-- "UnitPowerPercent(player,0): <secret>", C_Secrets.ShouldUnitPowerBeSecret(player) = true;
-- probe 0.1.3 l.39, l.240, l.239). SYNTHETIC: the same for every unit and power type
-- (the probe only asked about the player's mana), so UnitPower is always secret.
function UnitPower(unit, powerType)
  return P.newSecret("number", "UnitPower")
end
function UnitPowerPercent(unit, powerType)
  return P.newSecret("number", "UnitPowerPercent")
end
C_Secrets = {
  ShouldUnitPowerBeSecret = function(unit) return true end,
}
-- LITERAL values (D.stats, probe 0.1.3 Stats section); SYNTHETIC: school 2 when none is given.
function GetDodgeChance() return D.stats.GetDodgeChance end
function GetParryChance() return D.stats.GetParryChance end
function GetBlockChance() return D.stats.GetBlockChance end
function GetShieldBlock() return D.stats.GetShieldBlock end
function GetCritChance() return D.stats.GetCritChance end
function GetSpellCritChance(school) return D.stats.GetSpellCritChance[school or 2] or 0 end
function GetHitModifier() return D.stats.GetHitModifier end
function GetSpellHitModifier() return D.stats.GetSpellHitModifier end
function GetSpellBonusDamage(school) return D.stats.GetSpellBonusDamage[school or 2] or 0 end
function GetSpellBonusHealing() return D.stats.GetSpellBonusHealing end
function GetManaRegen() return D.stats.GetManaRegen[1], D.stats.GetManaRegen[2] end
function GetPowerRegen() return D.stats.GetManaRegen[1], D.stats.GetManaRegen[2] end   -- SYNTHETIC alias
function GetExpertise() local e = D.stats.GetExpertise; return e[1], e[2], e[3] end
function UnitResistance(unit, school)
  local r = D.stats.UnitResistance[school or 0]
  if not isPlayer(unit) or not r then return 0, 0, 0, 0 end
  return r[1], r[2], r[3], r[4]
end
function GetCombatRating(index)
  local r = D.stats.ratings[index]
  return r and r[1] or 0
end
function GetCombatRatingBonus(index)
  local r = D.stats.ratings[index]
  return r and r[2] or 0
end
-- name LITERAL (probe 'Rating' search, l.247), behaviour SYNTHETIC
function GetCombatRatingBonusForCombatRatingValue(index, value)
  local r = D.stats.ratings[index]
  if r and r[1] > 0 then return value * r[2] / r[1] end
  return 0
end
-- ASSUMED (design doc): exist (probe 0.1.3 global-name searches) but never called.
function UnitDefenseSkill(unit)
  local v = D.stats.UnitDefenseSkill
  return v[1], v[2]
end
function GetExpertisePercent()
  local v = D.stats.GetExpertisePercent
  return v[1], v[2]
end

-- 7.4 Spells ------------------------------------------------------------------------------
-- D.spells[spellID] = { name, rank (subtext), icon, cost, cast (ms), cd (ms), range (yd),
--   passive, desc, tip (literal C_TooltipInfo lines, optional) }
-- LITERAL: Holy Shield rank 1 (20925): GetSpellInfo table, cost 90 MANA, cooldown table,
-- description, the four tooltip lines; "Attack" with subName "". Everything else SYNTHETIC.
D.spells = {}
local HOLY_SHIELD_DESC = "Increases chance to block by 30% for 10 sec, and deals 66 Holy damage for each attack "
  .. "blocked while active.  Damage caused by Holy Shield causes 20% additional threat. Each block expends a "
  .. "charge. 4 charges."
local function defSpell(id, name, rank, icon, cost, cast, cd, range, desc, extra)
  local s = { id = id, name = name, rank = rank or "", icon = icon, cost = cost or 0, cast = cast or 0,
    cd = cd or 0, range = range or 0, desc = desc or "" }
  if extra then for k, v in pairs(extra) do s[k] = v end end
  D.spells[id] = s
  return id
end
local function passive(id, name, rank, icon, desc)
  return defSpell(id, name, rank or "Passive", icon, 0, 0, 0, 0, desc, { passive = true })
end

-- General tab
local GENERAL = {
  defSpell(6603, "Attack", "", 135641, 0, 0, 0, 0, "Starts attacking your target."),
  defSpell(20600, "Perception", "Racial", 136090, 0, 0, 180000, 0,
    "Dramatically increases stealth detection for 20 sec."),
  passive(20599, "Diplomacy", "Racial Passive", 134328, "Reputation gains increased by 10%."),
  passive(20598, "The Human Spirit", "Racial Passive", 132874, "Spirit increased by 5%."),
  passive(20597, "Sword Specialization", "Racial Passive", 135328, "Skill with Swords and Two-Handed Swords increased by 5."),
  passive(20864, "Mace Specialization", "Racial Passive", 133476, "Skill with Maces and Two-Handed Maces increased by 5."),
  defSpell(3564, "Mining", "Expert", 136248, 0, 0, 0, 0, "Mining skill."),
  defSpell(2580, "Find Minerals", "", 136025, 0, 0, 0, 0, "Shows the location of all nearby mineral deposits on the minimap."),
  defSpell(2656, "Smelting", "", 135811, 0, 0, 0, 0, "Smelt ores into bars."),
  defSpell(3274, "First Aid", "Journeyman", 135966, 0, 0, 0, 0, "First Aid skill."),
  defSpell(1279399, "Summon Warhorse", "", 136103, 0, 1500, 0, 0, "Summons a Warhorse, which serves as a mount."),
  passive(750, "Plate Mail", "Passive", 132741, "Allows the wearing of plate armor."),
  passive(107, "Block", "Passive", 132110, "Allows you to block attacks with a shield."),
  passive(3127, "Parry", "Passive", 132269, "Allows you to parry melee attacks."),
}

local function ranks(name, icon, list, fmt, extra)
  local out = {}
  for i, r in ipairs(list) do
    -- r = { id, cost, a, b }  (a, b fill the description)
    local desc = P.sformat(fmt, r[3] or 0, r[4] or 0)
    out[i] = defSpell(r[1], name, "Rank " .. i, icon, r[2], extra and extra.cast or 0, extra and extra.cd or 0,
      extra and extra.range or 0, desc, extra and extra.more)
  end
  return out
end
local function append(dst, src) for _, v in ipairs(src) do dst[#dst + 1] = v end return dst end

local HOLY = {}
append(HOLY, ranks("Holy Light", 135920, {
  { 635, 35, 42, 51 }, { 639, 60, 81, 96 }, { 647, 110, 167, 196 }, { 1026, 190, 322, 368 },
  { 1042, 275, 506, 569 }, { 3472, 365, 717, 799 }, { 10328, 465, 968, 1076 } },
  "Heals a friendly target for %d to %d.", { cast = 2500, range = 40 }))
append(HOLY, ranks("Flash of Light", 135907, {
  { 19750, 35, 67, 77 }, { 19939, 50, 102, 117 }, { 19940, 70, 153, 171 }, { 19941, 90, 206, 231 } },
  "Heals a friendly target for %d to %d.", { cast = 1500, range = 40 }))
append(HOLY, ranks("Seal of Righteousness", 132325, {
  { 20154, 20, 7, 0 }, { 20287, 40, 11, 0 }, { 20288, 60, 18, 0 }, { 20289, 90, 26, 0 },
  { 20290, 120, 34, 0 }, { 20291, 140, 43, 0 } },
  "Fills the Paladin with holy spirit for 30 sec, granting each melee attack %d additional Holy damage.", nil))
append(HOLY, {
  defSpell(1152, "Purify", "", 135949, 47, 0, 0, 30, "Cleanses a friendly target, removing 1 poison effect and 1 disease effect."),
  defSpell(4987, "Cleanse", "", 135953, 60, 0, 0, 30,
    "Cleanses a friendly target, removing 1 poison effect, 1 disease effect, and 1 magic effect."),
})
append(HOLY, ranks("Lay on Hands", 135928, { { 633, 0, 0, 0 }, { 2800, 0, 250, 0 } },
  "Heals a friendly target for an amount equal to the Paladin's maximum health and restores %d of their mana.",
  { cd = 3600000, range = 40 }))
append(HOLY, ranks("Redemption", 135955, { { 7328, 125, 65, 90 }, { 10322, 235, 160, 240 }, { 10324, 345, 300, 300 } },
  "Brings a dead player back to life with %d health and %d mana.", { cast = 10000, range = 30 }))
append(HOLY, {
  defSpell(20166, "Seal of Wisdom", "Rank 1", 135960, 120, 0, 0, 0,
    "Fills the Paladin with divine wisdom for 30 sec, giving each melee attack a chance to restore 25 mana."),
})
append(HOLY, ranks("Seal of Light", 135917, { { 20165, 110, 25, 0 }, { 20347, 140, 34, 0 } },
  "Fills the Paladin with divine light for 30 sec, giving each melee attack a chance to heal the Paladin for %d.", nil))
append(HOLY, ranks("Consecration", 135926, { { 26573, 135, 64, 0 }, { 20116, 235, 120, 0 }, { 20922, 320, 192, 0 } },
  "Consecrates the land beneath the Paladin, doing %d Holy damage over 8 sec to enemies who enter the area.",
  { cd = 8000 }))

local PROT = {}
append(PROT, ranks("Devotion Aura", 135893, { { 465, 0, 55 }, { 10290, 0, 115 }, { 643, 0, 205 }, { 10291, 0, 305 } },
  "Gives %d additional armor to party members within 30 yards. Players can only have one Aura on them per Paladin at any one time.",
  nil))
-- slot 49 (the 5th Protection slot): LITERAL Holy Shield rank 1
PROT[#PROT + 1] = defSpell(20925, "Holy Shield", "Rank 1", 135880, 90, 0, 10000, 0, HOLY_SHIELD_DESC, {
  tip = {
    { "Holy Shield" }, { "90 Mana" }, { "Instant", "10 sec cooldown" }, { HOLY_SHIELD_DESC, nil, "gold" },
  },
})
PROT[#PROT + 1] = defSpell(1032, "Devotion Aura", "Rank 5", 135893, 0, 0, 0, 0,
  "Gives 505 additional armor to party members within 30 yards. Players can only have one Aura on them per Paladin at any one time.")
PROT[#PROT + 1] = defSpell(20927, "Holy Shield", "Rank 2", 135880, 135, 0, 10000, 0,
  "Increases chance to block by 30% for 10 sec, and deals 91 Holy damage for each attack blocked while active.  "
  .. "Damage caused by Holy Shield causes 20% additional threat. Each block expends a charge. 4 charges.")
PROT[#PROT + 1] = defSpell(25780, "Righteous Fury", "", 135962, 307, 0, 0, 0,
  "Increases the threat generated by your Holy spells by 60%. Lasts 30 min.")
append(PROT, ranks("Blessing of Kings", 135995, { { 20217, 75 }, { 1279412, 100 }, { 1279413, 125 } },
  "Places a Blessing on the friendly target, increasing total stats by 10%% for 1 hour.", { range = 30 }))
append(PROT, ranks("Divine Protection", 135954, { { 498, 15, 6 }, { 5573, 35, 8 } },
  "You are protected from all physical attacks and spells for %d sec, but during that time you cannot attack or use physical abilities.",
  { cd = 300000 }))
append(PROT, ranks("Hammer of Justice", 135963, { { 853, 30, 3 }, { 5588, 45, 4 }, { 5589, 50, 5 } },
  "Stuns the target for %d sec.", { cd = 60000, range = 10 }))
append(PROT, ranks("Blessing of Protection", 135964, { { 1022, 25, 6 }, { 5599, 50, 8 }, { 10278, 75, 10 } },
  "A targeted party member is protected from all physical attacks for %d sec.", { cd = 300000, range = 30 }))
append(PROT, {
  defSpell(1044, "Blessing of Freedom", "", 135968, 60, 0, 0, 30,
    "Places a Blessing on a party member, granting immunity to movement impairing effects for 10 sec."),
  defSpell(1038, "Blessing of Salvation", "", 135967, 60, 0, 0, 30,
    "Places a Blessing on the party member, reducing their total threat by 30% for 5 min."),
  defSpell(19752, "Divine Intervention", "", 136106, 0, 0, 3600000, 30,
    "The paladin sacrifices himself to remove the targeted party member from harm's way."),
  defSpell(19746, "Concentration Aura", "", 135933, 0, 0, 0, 0,
    "All party members within 30 yards lose 35% less casting or channeling time when damaged."),
})
append(PROT, ranks("Shadow Resistance Aura", 136192, { { 19876, 0, 30 }, { 19895, 0, 45 } },
  "Gives %d additional Shadow resistance to all party members within 30 yards.", nil))
append(PROT, ranks("Frost Resistance Aura", 135865, { { 19888, 0, 30 }, { 19897, 0, 45 } },
  "Gives %d additional Frost resistance to all party members within 30 yards.", nil))
PROT[#PROT + 1] = defSpell(19891, "Fire Resistance Aura", "Rank 1", 135824, 0, 0, 0, 0,
  "Gives 30 additional Fire resistance to all party members within 30 yards.")
PROT[#PROT + 1] = defSpell(1279431, "Templar's Bulwark", "", 135058, 0, 0, 240000, 0,
  "Surrounds you with a barrier that absorbs damage equal to your maximum health for 8 sec.")

local RET = {}
append(RET, ranks("Judgement", 135959, { { 20271, 50 }, { 1279421, 60 }, { 1279422, 67 } },
  "Unleashes the energy of a Seal spell to judge an enemy for 20 sec.", { cd = 8000, range = 10 }))
append(RET, ranks("Seal of the Crusader", 135924, {
  { 21082, 25, 36, 23 }, { 20162, 40, 52, 34 }, { 20305, 65, 79, 51 }, { 20306, 90, 106, 79 }, { 20307, 112, 142, 127 } },
  "Fills the Paladin with the spirit of a crusader for 30 sec, granting %d melee attack power. Judgement increases Holy damage taken by up to %d.",
  nil))
append(RET, ranks("Blessing of Might", 135906, {
  { 19740, 20, 20 }, { 19834, 30, 35 }, { 19835, 45, 55 }, { 19836, 60, 85 }, { 19837, 85, 115 } },
  "Places a Blessing on the friendly target, increasing melee attack power by %d for 5 min.", { range = 30 }))
append(RET, ranks("Retribution Aura", 135873, { { 7294, 0, 5 }, { 10298, 0, 8 }, { 10299, 0, 12 }, { 10300, 0, 20 } },
  "Causes %d Holy damage to any enemy that strikes a party member within 30 yards.", nil))
append(RET, ranks("Exorcism", 135903, {
  { 879, 85, 90, 102 }, { 5614, 135, 160, 180 }, { 5615, 180, 227, 255 }, { 10312, 212, 308, 343 } },
  "Causes %d to %d Holy damage to an Undead or Demon target.", { cd = 15000, range = 30 }))
RET[#RET + 1] = defSpell(24275, "Hammer of Wrath", "Rank 1", 132326, 295, 1000, 6000, 30,
  "Hurls a hammer that strikes an enemy for 308 to 337 Holy damage. Only usable on enemies that have 20% or less health.")
append(RET, ranks("Holy Strike", 135891, { { 1279440, 10, 21 }, { 1279441, 12, 32 }, { 1279442, 15, 44 }, { 1279443, 17, 57 } },
  "A powerful strike that deals %d additional Holy damage.", { cd = 10000, range = 5 }))
RET[#RET + 1] = defSpell(1279450, "Seal of Fury", "", 135964, 140, 0, 0, 0,
  "Fills the Paladin with holy fury for 30 sec, giving each melee attack 29 additional Holy damage and causing additional threat.")
RET[#RET + 1] = defSpell(1279433, "Swift Judgement", "", 135959, 0, 0, 60000, 0, "Finishes the cooldown of your Judgement.")
RET[#RET + 1] = defSpell(5502, "Sense Undead", "", 135974, 0, 0, 0, 0, "Shows the location of all nearby undead on the minimap.")
RET[#RET + 1] = defSpell(2878, "Turn Undead", "Rank 1", 135983, 50, 1500, 30000, 20,
  "The targeted undead enemy will be compelled to flee for up to 10 sec.")

-- Auras-only spells (not in the spellbook)
defSpell(1283391, "Campfire Nearby", "", 135805, 0, 0, 0, 0, "A warm campfire is nearby.")

-- LITERAL: 4 skill lines, 103 slots, slot 1 "Attack" with subName "", slot 49 Holy Shield
-- rank 1. Tab names, sizes and every other slot SYNTHETIC.
D.tabs = {
  { name = "General", icon = 136243, spells = GENERAL },
  { name = "Holy", icon = 135920, spells = HOLY },
  { name = "Protection", icon = 135893, spells = PROT },
  { name = "Retribution", icon = 135873, spells = RET },
}
function P.rebuildSpellbook()
  D.slots = {}
  local off = 0
  for ti, tab in ipairs(D.tabs) do
    tab.offset = off
    for _, id in ipairs(tab.spells) do
      off = off + 1
      D.slots[off] = { id = id, tab = ti }
    end
  end
end
P.rebuildSpellbook()
M.spellbookSize = function() return #D.slots end

-- Spell cooldowns set by Mock.setCooldown: spellID -> { start, duration }
S.cooldowns = {}

local function spellByAny(spell)
  if P.type(spell) == "number" then return D.spells[spell] end
  if P.type(spell) == "string" then
    local best
    for _, slot in ipairs(D.slots) do
      local s = D.spells[slot.id]
      if s.name == spell then best = s end
    end
    return best
  end
  return nil
end
P.spellByAny = spellByAny

-- 7.5 Talents ------------------------------------------------------------------------------
-- LITERAL: config 268209 {ID, name "Paladin", treeIDs {1100}, type 4, usesSharedActionBars false};
-- tree 1100 with 51 nodes; the first node (105320) exactly as printed; the 14 nodes with
-- points (name, rank/max, posX, posY) and their order. SYNTHETIC: the other 36 nodes (rank
-- 0, in three x clusters), names and spell IDs of the first node and of the 36, entry and
-- definition IDs other than 130014, group and condition IDs other than the first node's,
-- every description.
D.configID = 268209
D.treeID = 1100
S.talentsReady = true
local GROUPS = { { 11480, 11486 }, { 11480, 11487 }, { 11480, 11488 } }
-- { nodeID, name, maxRanks, rank, x, y, spellID, tab, descFormat, values, active }
D.talentRows = {
  { 105320, "Holy Shock", 1, 0, 1620, 5730, 20473, 1,
    "Blasts the target with Holy energy, causing 204 to 220 Holy damage to an enemy, or 204 to 220 healing to an ally.", nil, true },
  { 105321, "Divine Strength", 5, 0, 2220, 1530, 20262, 1, "Increases your Strength by %d%%.", { 2, 4, 6, 8, 10 } },
  { 105322, "Divine Intellect", 5, 0, 2820, 1530, 20257, 1, "Increases your total Intellect by %d%%.", { 2, 4, 6, 8, 10 } },
  { 105323, "Spiritual Focus", 5, 0, 1620, 2130, 20205, 1,
    "Gives your Flash of Light and Holy Light spells a %d%% chance to not lose casting time when you take damage.", { 14, 28, 42, 56, 70 } },
  { 105324, "Improved Seal of Righteousness", 5, 0, 2220, 2130, 20224, 1,
    "Increases the damage done by your Seal of Righteousness by %d%%.", { 3, 6, 9, 12, 15 } },
  { 105325, "Healing Light", 3, 0, 2820, 2130, 20237, 1,
    "Increases the amount healed by your Holy Light and Flash of Light spells by %d%%.", { 4, 8, 12 } },
  { 105326, "Sanctified Light", 3, 0, 3420, 2130, 20359, 1,
    "Increases the critical effect chance of your Holy Light spell by %d%%.", { 2, 4, 6 } },
  { 105327, "Improved Lay on Hands", 2, 0, 1620, 2730, 20234, 1,
    "Gives the target of your Lay on Hands spell a %d%% bonus to their armor value from items for 2 min.", { 15, 30 } },
  { 105328, "Unyielding Faith", 2, 0, 2220, 2730, 9453, 1,
    "Increases your chance to resist Fear and Disorient effects by an additional %d%%.", { 5, 10 } },
  { 105329, "Illumination", 5, 0, 2820, 2730, 20210, 1,
    "After getting a critical effect from your Flash of Light or Holy Light, gives you a %d%% chance to gain mana equal to the base cost of the spell.",
    { 20, 40, 60, 80, 100 } },
  { 105330, "Improved Blessing of Wisdom", 2, 0, 2220, 3330, 20244, 1,
    "Increases the effect of your Blessing of Wisdom spell by %d%%.", { 10, 20 } },
  { 105331, "Divine Favor", 1, 0, 2820, 3330, 20216, 1,
    "When activated, gives your next Flash of Light or Holy Light spell a 100% critical effect chance.", nil, true },
  { 105332, "Lasting Judgement", 3, 0, 2220, 3930, 20361, 1,
    "Increases the duration of your Judgement of Light and Judgement of Wisdom by %d sec.", { 10, 20, 30 } },
  { 105333, "Holy Power", 5, 0, 2820, 4530, 5923, 1,
    "Increases the critical effect chance of your Holy spells by %d%%.", { 1, 2, 3, 4, 5 } },
  { 105334, "Blessed Life", 3, 0, 2220, 5130, 31828, 1,
    "All attacks against you have a %d%% chance to cause half damage.", { 4, 7, 10 } },
  { 105335, "Improved Devotion Aura", 5, 0, 5620, 1530, 20138, 2,
    "Increases the armor bonus of your Devotion Aura by %d%%.", { 5, 10, 15, 20, 25 } },
  { 105336, "Templar's Bulwark", 1, 1, 5020, 3330, 1279431, 2,
    "Surrounds you with a barrier that absorbs damage equal to your maximum health for 8 sec.", nil, true },
  { 105337, "Redoubt", 5, 5, 6220, 2130, 20127, 2,
    "Increases your chance to block attacks with your shield by %d%% after being the victim of a critical strike. Lasts 10 sec or 5 blocks.",
    { 6, 12, 18, 24, 30 } },
  { 105338, "Guardian's Favor", 2, 0, 6220, 1530, 20174, 2,
    "Reduces the cooldown of your Blessing of Protection by %d sec.", { 60, 120 } },
  { 105339, "Reckoning", 5, 4, 6220, 4530, 20177, 2,
    "Gives you a %d%% chance to gain an extra attack after being the victim of a critical strike.", { 2, 4, 6, 8, 10 } },
  { 105340, "Holy Shield", 1, 1, 5620, 4530, 20925, 2, HOLY_SHIELD_DESC, nil, true },
  { 105341, "Anticipation", 5, 0, 5620, 2130, 20096, 2, "Increases your Defense skill by %d.", { 2, 4, 6, 8, 10 } },
  { 105342, "Toughness", 5, 3, 6820, 3330, 20143, 2, "Increases your armor value from items by %d%%.", { 2, 4, 6, 8, 10 } },
  { 105343, "Sacred Duty", 2, 2, 6820, 2730, 1279432, 2, "Increases your total Stamina by %d%%.", { 3, 6 } },
  { 105344, "Improved Righteous Fury", 3, 3, 5620, 3930, 20468, 2,
    "Increases the amount of threat generated by your Righteous Fury by %d%%.", { 16, 33, 50 } },
  { 105345, "Precision", 3, 3, 5020, 2730, 20189, 2,
    "Increases your chance to hit with melee weapons and spells by %d%%.", { 1, 2, 3 } },
  { 105346, "Improved Hammer of Justice", 3, 0, 6820, 3930, 20487, 2,
    "Decreases the cooldown of your Hammer of Justice by %d sec.", { 5, 10, 15 } },
  { 105347, "Improved Blessing of Might", 5, 0, 9680, 1530, 20042, 3,
    "Increases the melee attack power bonus of your Blessing of Might by %d%%.", { 4, 8, 12, 16, 20 } },
  { 105348, "Pursuit of Justice", 2, 2, 10880, 3330, 26022, 3,
    "Increases movement and mounted movement speed by %d%%.", { 5, 10 } },
  { 105349, "Conviction", 3, 3, 9680, 2730, 20117, 3,
    "Increases your chance to get a critical strike with melee weapons by %d%%.", { 1, 2, 3 } },
  { 105350, "Deflection", 5, 0, 9080, 2130, 20060, 3, "Increases your Parry chance by %d%%.", { 1, 2, 3, 4, 5 } },
  { 105351, "Improved Judgement", 2, 2, 9080, 2730, 25956, 3,
    "Decreases the cooldown of your Judgement spell by %d sec.", { 1, 2 } },
  { 105352, "Benediction", 5, 5, 10280, 2130, 20101, 3,
    "Reduces the Mana cost of your Judgement and Seal spells by %d%%.", { 3, 6, 9, 12, 15 } },
  { 105353, "Improved Seal of the Crusader", 3, 0, 10280, 1530, 20335, 3,
    "Increases the melee attack power bonus of your Seal of the Crusader and the Holy damage increase of your Judgement of the Crusader by %d%%.",
    { 5, 10, 15 } },
  { 105354, "Shield Specialization", 2, 2, 6220, 3330, 20148, 2,
    "Increases the amount of damage absorbed by your shield by %d%% and gives your blocks a chance to restore 4%% of your maximum mana.",
    { 10, 20 } },
  { 105355, "Swift Judgement", 1, 1, 5020, 3930, 1279433, 2, "Finishes the cooldown of your Judgement.", nil, true },
  { 105356, "Improved Concentration Aura", 3, 0, 5020, 4530, 20254, 2,
    "Increases the effect of your Concentration Aura by an additional %d%%.", { 5, 10, 15 } },
  { 105357, "Blessing of Sanctuary", 1, 0, 6820, 4530, 20911, 2,
    "Places a Blessing on the friendly target, reducing damage dealt from all sources by up to 10 for 5 min.", nil, true },
  { 105358, "One-Handed Weapon Specialization", 5, 0, 5620, 5130, 20196, 2,
    "Increases the damage you deal with one-handed melee weapons by %d%%.", { 2, 4, 6, 8, 10 } },
  { 105359, "Shieldsworn", 3, 0, 6220, 5130, 1279434, 2, "Increases the block value of your shield by %d%%.", { 10, 20, 30 } },
  { 105360, "Vindication", 3, 0, 9680, 2130, 9452, 3,
    "Gives the Paladin's damaging melee attacks a chance to reduce the target's Strength and Agility by %d%% for 10 sec.", { 5, 10, 15 } },
  { 105361, "Seal of Command", 1, 0, 9680, 3330, 20375, 3,
    "Gives the Paladin a chance to deal additional Holy damage equal to 70% of normal weapon damage. Lasts 30 sec.", nil, true },
  { 105362, "Eye for an Eye", 2, 0, 9080, 3330, 9799, 3,
    "All spell criticals against you cause %d%% of the damage taken to the caster as well.", { 15, 30 } },
  { 105363, "Improved Retribution Aura", 2, 0, 10280, 3330, 20091, 3,
    "Increases the damage done by your Retribution Aura by %d%%.", { 25, 50 } },
  { 105364, "Two-Handed Weapon Specialization", 3, 0, 10280, 2730, 20111, 3,
    "Increases the damage you deal with two-handed melee weapons by %d%%.", { 2, 4, 6 } },
  { 105365, "Sanctity Aura", 1, 0, 9680, 3930, 20218, 3,
    "Increases Holy damage done by party members within 30 yards by 10%.", nil, true },
  { 105366, "Vengeance", 5, 0, 10280, 3930, 20049, 3,
    "Gives you a %d%% bonus to Physical and Holy damage you deal for 8 sec after dealing a critical strike.", { 3, 6, 9, 12, 15 } },
  { 105367, "Repentance", 1, 0, 9680, 4530, 20066, 3,
    "Puts the enemy target in a state of meditation, incapacitating them for up to 6 sec.", nil, true },
  { 105368, "Crusade", 3, 0, 10280, 4530, 31866, 3, "Increases all damage caused by %d%%.", { 1, 2, 3 } },
  { 105369, "Sanctified Seals", 3, 0, 9680, 5130, 32043, 3,
    "Increases your chance to critically hit with all spells and melee attacks by %d%%.", { 1, 2, 3 } },
  { 105370, "Divine Purpose", 3, 0, 10880, 2730, 31871, 3,
    "Reduces your chance to be hit by spells and ranged attacks by %d%%.", { 1, 2, 3 } },
}
D.nodes, D.nodeOrder, D.entries, D.defs = {}, {}, {}, {}
for i, row in ipairs(D.talentRows) do
  local node = {
    id = row[1], name = row[2], maxRanks = row[3], rank = row[4], x = row[5], y = row[6], spellID = row[7],
    tab = row[8], descFmt = row[9], values = row[10], active = row[11],
    entry = 130013 + i, def = 140013 + i,
    groups = GROUPS[row[8]],
    conds = (i == 1) and { 43327 } or ((row[6] > 1530) and { 43327 + i } or {}),
  }
  D.nodes[node.id] = node
  D.nodeOrder[i] = node.id
  D.entries[node.entry] = node
  D.defs[node.def] = node
  if not D.spells[node.spellID] then
    local desc = node.descFmt
    if node.values then desc = P.sformat(node.descFmt, node.values[1]) end
    defSpell(node.spellID, node.name, node.maxRanks > 1 and "Rank 1" or "", 136243, 0, 0, 0, 0, desc,
      { passive = not node.active, talent = true })
  end
end

function P.talentDesc(node, rank)
  if node.values then
    local r = rank
    if not r or r < 1 then r = 1 end
    if r > #node.values then r = #node.values end
    return P.sformat(node.descFmt, node.values[r])
  end
  if node.spellID == 20925 then return HOLY_SHIELD_DESC end
  return node.descFmt
end

local function copyList(t)
  local r = {}
  for i, v in ipairs(t or {}) do r[i] = v end
  return r
end
P.copyList = copyList

function P.talentPoints()
  local spent, byTab = 0, { 0, 0, 0 }
  for _, id in ipairs(D.nodeOrder) do
    local n = D.nodes[id]
    spent = spent + n.rank
    byTab[n.tab] = byTab[n.tab] + n.rank
  end
  local total = S.level >= 10 and (S.level - 9) or 0
  return spent, total, byTab
end

local function nodeInfo(node)
  local rank, maxR = node.rank, node.maxRanks
  -- Exactly the 25 keys probe 0.1.3 printed for the first node.
  return {
    ID = node.id,
    activeEntry = { entryID = node.entry, rank = rank },
    activeRank = rank,
    canPurchaseRank = false,
    canRefundRank = false,
    conditionIDs = copyList(node.conds),
    currentRank = rank,
    entryIDs = { node.entry },
    entryIDsWithCommittedRanks = rank > 0 and { node.entry } or {},
    flags = 0,
    groupIDs = copyList(node.groups),
    isAvailable = rank > 0,
    isCascadeRepurchasable = false,
    isDisplayError = false,
    isVisible = true,
    maxRanks = maxR,
    meetsEdgeRequirements = rank > 0,
    nextEntry = rank < maxR and { entryID = node.entry, rank = rank + 1 } or nil,
    posX = node.x,
    posY = node.y,
    ranksIncreased = 0,
    ranksPurchased = rank,
    totalMaxRanks = maxR,
    type = 0,
    visibleEdges = {},
  }
end

-- Namespaces whose key lists probe 0.1.3 printed: exactly those keys (LITERAL), each a
-- function. Functions the addon needs are filled in below; the rest are stubs that
-- return nothing.
local function namespace(keys)
  local t = {}
  for _, k in ipairs(keys) do t[k] = function() end end
  return t
end

C_ClassTalents = namespace({ "CanChangeTalents", "CanCreateNewConfig", "CanEditTalents", "CommitConfig",
  "DeleteConfig", "GetActiveConfigID", "GetActiveHeroTalentSpec", "GetConfigIDsBySpecID", "GetHasStarterBuild",
  "GetHeroTalentSpecsForClassSpec", "GetLastSelectedSavedConfigID", "GetNextStarterBuildPurchase",
  "GetStarterBuildActive", "GetTraitTreeForSpec", "HasUnspentHeroTalentPoints", "HasUnspentTalentPoints",
  "ImportLoadout", "InitializeViewLoadout", "IsConfigPopulated", "LoadConfig", "RenameConfig", "RequestNewConfig",
  "SaveConfig", "SetStarterBuildActive", "SetUsesSharedActionBars", "SwitchToLoadoutByIndex",
  "SwitchToLoadoutByName", "SwitchToSpecializationByIndex", "SwitchToSpecializationByName",
  "UpdateLastSelectedSavedConfigID", "ViewLoadout" })
C_SpecializationInfo = namespace({ "CanPlayerUsePVPTalentUI", "CanPlayerUseTalentSpecUI", "CanPlayerUseTalentUI",
  "GetActiveSpecGroup", "GetAllClassIDs", "GetAllSelectedPvpTalentIDs", "GetClassIDFromSpecID",
  "GetCombatConfigIDForSpecGroup", "GetInspectSelectedPvpTalent", "GetInspectSpecialization",
  "GetNumSpecializationsForClassID", "GetPvpTalentAlertStatus", "GetPvpTalentInfo", "GetPvpTalentSlotInfo",
  "GetPvpTalentSlotUnlockLevel", "GetPvpTalentUnlockLevel", "GetSpecIDs", "GetSpecialization",
  "GetSpecializationInfo", "GetSpecializationMasterySpells", "GetSpellsDisplay", "GetTalentInfo",
  "HasPlayerEarnedATalentPoint", "IsInitialized", "IsPvpTalentLocked", "IsSpecSelectionEnabled",
  "MatchesCurrentSpecSet", "SetActiveSpecGroup", "SetPetSpecialization", "SetPvpTalentLocked", "SetSpecialization" })
C_Traits = namespace({ "CanEditConfig", "CanPurchaseRank", "CanRefundRank", "CascadeRepurchaseRanks",
  "ClearCascadeRepurchaseHistory", "CloseTraitSystemInteraction", "CommitConfig", "ConfigHasStagedChanges",
  "GenerateImportString", "GenerateInspectImportString", "GetConditionInfo", "GetConfigIDBySystemID",
  "GetConfigIDByTreeID", "GetConfigInfo", "GetConfigVariationID", "GetConfigsByType", "GetDefinitionInfo",
  "GetEntryInfo", "GetGroupCurrencyInfo", "GetGroupDisplayInfoByTreeID", "GetIncreasedTraitData",
  "GetLoadoutSerializationVersion", "GetMaxAvailableTraitCurrency", "GetNodeCost", "GetNodeInfo",
  "GetStagedChanges", "GetStagedChangesCost", "GetSubTreeInfo", "GetSystemIDByTreeID",
  "GetTraitCurrencyForAchievement", "GetTraitCurrencyInfo", "GetTraitDescription", "GetTraitSystemFlags",
  "GetTraitSystemWidgetSetID", "GetTreeCurrencyInfo", "GetTreeHash", "GetTreeInfo", "GetTreeNodes",
  "HasValidInspectData", "IsReadyForCommit", "PurchaseAllRanks", "PurchaseRank", "RefundAllRanks", "RefundRank",
  "ResetTree", "ResetTreeByCurrency", "RollbackConfig", "SetSelection", "StageConfig", "TalentTestUnlearnSpells",
  "TryPurchaseAllRanks", "TryPurchaseToNode", "TryRefundToNode" })

-- LITERAL: 268209 ("C_ClassTalents.GetActiveConfigID(): 268209"). Mock.setTalentsReady(false)
-- makes it nil, like a client whose talent data has not loaded yet.
function C_ClassTalents.GetActiveConfigID()
  if not S.talentsReady then return nil end
  return D.configID
end
-- SYNTHETIC behaviour of the other C_ClassTalents keys (the probe printed only the names, l.91).
function C_ClassTalents.HasUnspentTalentPoints()
  local spent, total = P.talentPoints()
  return total > spent
end
function C_ClassTalents.CanChangeTalents() return true end
function C_ClassTalents.CanEditTalents() return true end
function C_ClassTalents.GetHasStarterBuild() return false end
function C_ClassTalents.GetStarterBuildActive() return false end
function C_ClassTalents.GetConfigIDsBySpecID() return {} end
function C_ClassTalents.GetTraitTreeForSpec() return D.treeID end
function C_ClassTalents.IsConfigPopulated(configID) return configID == D.configID end
function C_ClassTalents.HasUnspentHeroTalentPoints() return false end

-- LITERAL: GetSpecialization() = 1, GetTalentInfo({tier=1,column=1}) = nil,
-- GetNumSpecializationsForClassID(2) = 1. The rest SYNTHETIC.
function C_SpecializationInfo.GetSpecialization() return 1 end
function C_SpecializationInfo.GetTalentInfo() return nil end
function C_SpecializationInfo.GetNumSpecializationsForClassID(classID)
  if P.type(classID) == "number" and classID >= 1 and classID <= 12 then return 1 end
  return 0
end
-- ASSUMED API. SYNTHETIC values; spec ID 1486 is field 10 of the LITERAL item links.
function C_SpecializationInfo.GetSpecializationInfo(index)
  if index ~= 1 then return nil end
  return 1486, "Paladin", "", 135920, "TANK", 1
end
-- SYNTHETIC behaviour of the other C_SpecializationInfo keys (names LITERAL, probe 0.1.3 l.92).
function C_SpecializationInfo.GetActiveSpecGroup() return 1 end
function C_SpecializationInfo.IsInitialized() return true end
function C_SpecializationInfo.GetSpecIDs(classID) if classID == 2 then return { 1486 } end return {} end
function C_SpecializationInfo.GetClassIDFromSpecID(specID) if specID == 1486 then return 2 end return nil end
function C_SpecializationInfo.CanPlayerUseTalentUI() return true end
function C_SpecializationInfo.CanPlayerUseTalentSpecUI() return false end
function C_SpecializationInfo.CanPlayerUsePVPTalentUI() return false end
function C_SpecializationInfo.HasPlayerEarnedATalentPoint() return S.level >= 10 end
function C_SpecializationInfo.IsSpecSelectionEnabled() return false end
function C_SpecializationInfo.GetSpellsDisplay() return {} end

-- LITERAL: {ID=268209, name="Paladin", treeIDs={1=1100}, type=4, usesSharedActionBars=false}
function C_Traits.GetConfigInfo(configID)
  if not S.talentsReady or configID ~= D.configID then return nil end
  return { ID = D.configID, name = "Paladin", treeIDs = { D.treeID }, type = 4, usesSharedActionBars = false }
end
-- LITERAL: 51 nodes, first 105320.
function C_Traits.GetTreeNodes(treeID)
  if treeID ~= D.treeID then return {} end
  return copyList(D.nodeOrder)
end
-- SYNTHETIC: nil for an unknown node or config, and while the talent data has not loaded
-- (Mock.setTalentsReady(false)).
function C_Traits.GetNodeInfo(configID, nodeID)
  local node = D.nodes[nodeID]
  if not node or not S.talentsReady or configID ~= D.configID then return nil end
  return nodeInfo(node)
end
-- SYNTHETIC shape (task spec): { definitionID, maxRanks, type }
function C_Traits.GetEntryInfo(configID, entryID)
  local node = D.entries[entryID]
  if not node then return nil end
  return { definitionID = node.def, maxRanks = node.maxRanks, type = 0 }
end
-- SYNTHETIC shape (task spec): { spellID }
function C_Traits.GetDefinitionInfo(definitionID)
  local node = D.defs[definitionID]
  if not node then return nil end
  return { spellID = node.spellID }
end
-- ASSUMED API (exists: probe key list). SYNTHETIC text: the description at that rank.
function C_Traits.GetTraitDescription(entryID, rank)
  local node = D.entries[entryID]
  if not node then return nil end
  return P.talentDesc(node, rank)
end
-- ASSUMED API (exists: probe key list). SYNTHETIC return: one record per talent group.
function C_Traits.GetGroupDisplayInfoByTreeID(treeID)
  if treeID ~= D.treeID then return {} end
  return {
    { groupID = 11486, name = "Holy", iconFileID = 135920 },
    { groupID = 11487, name = "Protection", iconFileID = 135893 },
    { groupID = 11488, name = "Retribution", iconFileID = 135873 },
  }
end
-- SYNTHETIC behaviour of the other C_Traits keys (the probe printed only the names, l.93).
function C_Traits.GetTreeInfo(configID, treeID)
  if treeID ~= D.treeID then return nil end
  return { ID = D.treeID, gates = {}, hideSingleRankNumbers = false }
end
function C_Traits.GetConfigIDByTreeID(treeID) if treeID == D.treeID then return D.configID end return nil end
function C_Traits.GetTreeCurrencyInfo(configID, treeID)
  local spent, total = P.talentPoints()
  return { { traitCurrencyID = 1, quantity = total - spent, maxQuantity = total, spent = spent } }
end
function C_Traits.GetConditionInfo(configID, conditionID)
  return { condID = conditionID, isMet = true, isGate = false, isSufficient = true, isAlwaysMet = false }
end
-- SYNTHETIC (names LITERAL, probe 0.1.3 l.93)
function C_Traits.GetConfigsByType() return { D.configID } end
function C_Traits.CanEditConfig() return true end
-- ASSUMED (design; it exists: probe l.93). SYNTHETIC: nothing staged unless Mock.stagedTalents.
M.stagedTalents = false
function C_Traits.ConfigHasStagedChanges() return M.stagedTalents and true or false end

-- ASSUMED (exists: the probe's 'Talent' name search lists it).
function GetNumUnspentTalents()
  local spent, total = P.talentPoints()
  if total > spent then return total - spent end
  return 0
end

-- 7.6 Spellbook and C_Spell ----------------------------------------------------------------
Enum = {}
-- INFERRED (design): spellbook reads with Enum.SpellBookSpellBank.Player worked on Forever; its
-- value 0 and Pet are SYNTHETIC (retail values).
Enum.SpellBookSpellBank = { Player = 0, Pet = 1 }
Enum.SpellBookItemType = { None = 0, Spell = 1, FutureSpell = 2, PetAction = 3, Flyout = 4 }  -- Spell = 1 LITERAL (kind=1)
-- LITERAL (probe 0.1.3 printed the whole table)
Enum.BagIndex = {
  AccountBankTab_1 = 15, AccountBankTab_2 = 16, AccountBankTab_3 = 17, AccountBankTab_4 = 18, AccountBankTab_5 = 19,
  AccountBankTab_6 = 20, AccountBankTab_7 = 21, AccountBankTab_8 = 22, AccountBankTab_9 = 23, Accountbanktab = -3,
  Backpack = 0, Bag_1 = 1, Bag_2 = 2, Bag_3 = 3, Bag_4 = 4,
  CharacterBankTab_1 = 6, CharacterBankTab_2 = 7, CharacterBankTab_3 = 8, CharacterBankTab_4 = 9,
  CharacterBankTab_5 = 10, CharacterBankTab_6 = 11, CharacterBankTab_7 = 12, CharacterBankTab_8 = 13,
  CharacterBankTab_9 = 14, Characterbanktab = -2, Keyring = -1, ReagentBag = 5,
}
-- SYNTHETIC (retail values)
Enum.TooltipDataType = { Item = 0, Spell = 1, Unit = 2, Corpse = 3, Object = 4, Currency = 5, UnitAura = 7 }
Enum.TooltipDataLineType = { None = 0, Blank = 1, UnitName = 2, SellPrice = 11, SpellName = 13, ItemBinding = 20,
  EquipSlot = 28, ItemName = 29 }
Enum.ItemClass = { Consumable = 0, Container = 1, Weapon = 2, Gem = 3, Armor = 4, Reagent = 5, Projectile = 6,
  Tradegoods = 7, ItemEnhancement = 8, Recipe = 9, Quiver = 11, Questitem = 12, Key = 13, Miscellaneous = 15 }
Enum.ItemQuality = { Poor = 0, Common = 1, Uncommon = 2, Rare = 3, Epic = 4, Legendary = 5, Artifact = 6, Heirloom = 7 }
Enum.PowerType = { Mana = 0, Rage = 1, Focus = 2, Energy = 3 }

local function bankArg(fname, bank)
  if P.type(bank) ~= "number" then
    error("bad argument #2 to '" .. fname .. "' (Usage: C_SpellBook." .. fname
      .. "(index, spellBank); spellBank must be an Enum.SpellBookSpellBank value)", 3)
  end
  return bank
end

local function slotSpell(slot, bank)
  if bank ~= 0 or P.type(slot) ~= "number" then return nil end
  local e = D.slots[slot]
  if not e then return nil end
  return D.spells[e.id], e
end
P.slotSpell = slotSpell

C_SpellBook = {}
-- LITERAL: 4
function C_SpellBook.GetNumSpellBookSkillLines() return #D.tabs end
-- SYNTHETIC values (retail shape)
function C_SpellBook.GetSpellBookSkillLineInfo(index)
  local tab = D.tabs[index]
  if not tab then return nil end
  return { name = tab.name, iconID = tab.icon, itemIndexOffset = tab.offset, numSpellBookItems = #tab.spells,
    isGuild = false, shouldHide = false }
end
-- LITERAL: slot 1 -> "Attack", ""
function C_SpellBook.GetSpellBookItemName(index, bank)
  bank = bankArg("GetSpellBookItemName", bank)
  local sp = slotSpell(index, bank)
  if not sp then return nil end
  return sp.name, sp.rank
end
-- SYNTHETIC shape (retail SpellBookItemInfo); slot 49 = Holy Shield rank 1, itemType 1 LITERAL.
function C_SpellBook.GetSpellBookItemInfo(index, bank)
  bank = bankArg("GetSpellBookItemInfo", bank)
  local sp, e = slotSpell(index, bank)
  if not sp then return nil end
  return { actionID = sp.id, spellID = sp.id, itemType = 1, isPassive = sp.passive and true or false,
    isOffSpec = false, skillLineIndex = e.tab, name = sp.name, subName = sp.rank, iconID = sp.icon }
end
-- SYNTHETIC (not in the probe): GetSpellBookItemType, GetSpellBookItemTexture,
-- FindSpellBookSlotForSpell, IsSpellKnown, HasPetSpells.
function C_SpellBook.GetSpellBookItemType(index, bank)
  bank = bankArg("GetSpellBookItemType", bank)
  local sp = slotSpell(index, bank)
  if not sp then return 0 end
  return 1, sp.id, sp.id
end
function C_SpellBook.GetSpellBookItemTexture(index, bank)
  bank = bankArg("GetSpellBookItemTexture", bank)
  local sp = slotSpell(index, bank)
  return sp and sp.icon
end
-- SYNTHETIC (not in the probe)
function C_SpellBook.FindSpellBookSlotForSpell(spell)
  local sp = spellByAny(spell)
  if not sp then return nil end
  for i, e in ipairs(D.slots) do if e.id == sp.id then return i, 0 end end
  return nil
end
function C_SpellBook.IsSpellKnown(spellID)
  for _, e in ipairs(D.slots) do if e.id == spellID then return true end end
  return false
end
function C_SpellBook.HasPetSpells() return nil end

C_Spell = {}
-- LITERAL shape and Holy Shield values: {castTime, iconID, maxRange, minRange, name, originalIconID, spellID}
function C_Spell.GetSpellInfo(spell)
  local sp = spellByAny(spell)
  if not sp then return nil end
  return { castTime = sp.cast, iconID = sp.icon, maxRange = sp.range, minRange = 0, name = sp.name,
    originalIconID = sp.icon, spellID = sp.id }
end
function C_Spell.GetSpellName(spell) local sp = spellByAny(spell); return sp and sp.name end
function C_Spell.GetSpellTexture(spell) local sp = spellByAny(spell); if sp then return sp.icon, sp.icon end end
-- LITERAL for 20925: "Rank 1"
function C_Spell.GetSpellSubtext(spell) local sp = spellByAny(spell); return sp and sp.rank end
-- LITERAL shape and Holy Shield values.
function C_Spell.GetSpellPowerCost(spell)
  local sp = spellByAny(spell)
  if not sp then return nil end
  if sp.cost <= 0 then return {} end
  return { { cost = sp.cost, costPerSec = 0, costPercent = 0, hasRequiredAura = false, minCost = sp.cost,
    name = "MANA", requiredAuraID = 0, type = 0 } }
end
-- LITERAL shape: {duration=0, isActive=false, isEnabled=true, modRate=1, startTime=0}.
-- Mock.setCooldown(spellID, start, duration) puts a spell on cooldown (SYNTHETIC).
function C_Spell.GetSpellCooldown(spell)
  local sp = spellByAny(spell)
  if not sp then return nil end
  local cd = S.cooldowns[sp.id]
  if cd and GetTime() < cd.start + cd.duration then
    return { duration = cd.duration, isActive = true, isEnabled = true, modRate = 1, startTime = cd.start }
  end
  return { duration = 0, isActive = false, isEnabled = true, modRate = 1, startTime = 0 }
end
-- LITERAL for 20925 (note the double space)
function C_Spell.GetSpellDescription(spell) local sp = spellByAny(spell); return sp and sp.desc end
function C_Spell.GetSpellLink(spell)
  local sp = spellByAny(spell)
  if not sp then return nil end
  return "|cff71d5ff|Hspell:" .. sp.id .. ":0|h[" .. sp.name .. "]|h|r"
end
function C_Spell.DoesSpellExist(spell) return spellByAny(spell) ~= nil end
function C_Spell.IsSpellPassive(spell) local sp = spellByAny(spell); return sp and sp.passive or false end
function C_Spell.IsSpellDataCached() return true end
function C_Spell.RequestLoadSpellData() end

-- ASSUMED API. SYNTHETIC: cooldown and GCD in milliseconds.
function GetSpellBaseCooldown(spell)
  local sp = spellByAny(spell)
  if not sp then return nil end
  return sp.cd, sp.passive and 0 or 1500
end

-- 7.7 Colors and tooltip content ---------------------------------------------------------------
-- SYNTHETIC: retail's ColorMixin / CreateColor (tooltip line colours).
ColorMixin = {}
function ColorMixin:GetRGB() return self.r, self.g, self.b end
function ColorMixin:GetRGBA() return self.r, self.g, self.b, self.a end
function ColorMixin:GetRGBAsBytes()
  return P.floor(self.r * 255 + 0.5), P.floor(self.g * 255 + 0.5), P.floor(self.b * 255 + 0.5)
end
function ColorMixin:GenerateHexColor() return P.sformat("ff%02x%02x%02x", self:GetRGBAsBytes()) end
function ColorMixin:GenerateHexColorMarkup() return "|c" .. self:GenerateHexColor() end
function ColorMixin:WrapTextInColorCode(text) return "|c" .. self:GenerateHexColor() .. text .. "|r" end
function ColorMixin:IsEqualTo(o) return self.r == o.r and self.g == o.g and self.b == o.b and self.a == o.a end
local colorMT = { __index = ColorMixin }
function CreateColor(r, g, b, a)
  return setmetatable({ r = r or 1, g = g or 1, b = b or 1, a = a or 1 }, colorMT)
end
-- SYNTHETIC tooltip colours (retail values)
D.colors = {
  white = { 1, 1, 1 }, gold = { 1, 0.82, 0 }, green = { 0, 1, 0 }, red = { 1, 0.125, 0.125 },
  gray = { 0.5, 0.5, 0.5 }, transmog = { 1, 0.5, 1 },
  q0 = { 0.62, 0.62, 0.62 }, q1 = { 1, 1, 1 }, q2 = { 0.12, 1, 0 }, q3 = { 0, 0.44, 0.87 }, q4 = { 0.64, 0.21, 0.93 },
}
local function colorOf(c)
  if P.type(c) == "string" then c = D.colors[c] end
  return c or D.colors.white
end
P.colorOf = colorOf

local function secText(ms)
  local s = ms / 1000
  if s == P.floor(s) then return P.sformat("%d", s) end
  return P.sformat("%.1f", s)
end
local function cooldownText(ms)
  if ms >= 3600000 then return secText(ms / 3600) .. " hr cooldown" end
  if ms >= 60000 then return secText(ms / 60) .. " min cooldown" end
  return secText(ms) .. " sec cooldown"
end

-- Tooltip lines of a spell: { l = left, r = right, lc = colour, rc = colour, t = line type }.
-- LITERAL for Holy Shield rank 1 (the four lines both tooltip APIs returned); the same
-- layout, SYNTHETIC, for every other spell.
function P.spellTipLines(sp)
  local lines = {}
  if sp.tip then
    for i, t in ipairs(sp.tip) do lines[i] = { l = t[1], r = t[2], lc = colorOf(t[3]) } end
  else
    lines[1] = { l = sp.name }
    if sp.cost > 0 then
      lines[#lines + 1] = { l = sp.cost .. " Mana", r = sp.range > 0 and (sp.range .. " yd range") or nil }
    elseif sp.range > 0 then
      lines[#lines + 1] = { l = sp.range .. " yd range" }
    end
    if sp.passive then
      lines[#lines + 1] = { l = "Passive" }
    else
      lines[#lines + 1] = { l = sp.cast > 0 and (secText(sp.cast) .. " sec cast") or "Instant",
        r = sp.cd > 0 and cooldownText(sp.cd) or nil }
    end
    if sp.desc ~= "" then lines[#lines + 1] = { l = sp.desc, lc = D.colors.gold, wrap = true } end
  end
  -- SYNTHETIC: a spell on cooldown gets a "Cooldown remaining" line, like retail.
  local cd = S.cooldowns[sp.id]
  if cd then
    local left = cd.start + cd.duration - GetTime()
    if left > 0 then
      local pos = #lines
      if sp.desc == "" then pos = pos + 1 end
      P.tinsert(lines, pos, { l = "Cooldown remaining: " .. P.ceil(left) .. " sec" })
    end
  end
  return lines
end

-- "Sell Price: 1|A:coin-gold:14:14:2:0|a 47|A:coin-silver:14:14:2:0|a 43|A:coin-copper:14:14:2:0|a"
-- (LITERAL format, probe 0.1.3 slot 16)
function P.moneyText(c)
  local g = P.floor(c / 10000)
  local s = P.floor((c % 10000) / 100)
  local cp = c % 100
  local parts = {}
  if g > 0 then parts[#parts + 1] = g .. "|A:coin-gold:14:14:2:0|a" end
  if s > 0 then parts[#parts + 1] = s .. "|A:coin-silver:14:14:2:0|a" end
  if cp > 0 or #parts == 0 then parts[#parts + 1] = cp .. "|A:coin-copper:14:14:2:0|a" end
  return rawConcat(parts, " ")
end

-- 7.8 Items ---------------------------------------------------------------------------------------
-- D.items[itemID] = item definition:
--   id, name, q (quality), ilvl, req (min level), classID, subID, typeName, subName, stack, loc
--   (equip location), icon, sell (copper), bind (0 none, 1 BoP, 2 BoE, 4 quest), exp, setID,
--   reagent, extra18 (Forever's 18th GetItemInfo value), stats (C_Item.GetItemStats), detailed
--   (GetDetailedItemLevelInfo), dur (max durability), armor, block, dmg {min, max, speed}, dps,
--   equips/uses/hits (green lines), unique, questItem, tip (literal tooltip body).
-- Tooltip body markers: "BIND", "ENCHANT", "DURABILITY", "SELLPRICE" (C_TooltipInfo: an empty
-- line of type 11 with .price, like slot 17 in probe 0.1.3 l.201-213; GameTooltip: the
-- "Sell Price: ..." text with |A:coin-...|a atlases, LITERAL l.171 and l.188), and the
-- per-instance lines "TRANSMOG" (header + appearance name, LITERAL for slot 17 l.185-186),
-- "EQUIPSET" ("Equipment Sets: |cFFFFFFFF<name>|r", LITERAL for slot 16 l.170) and
-- "TEMPENCHANT" (a temporary enchant and its time left, SYNTHETIC: never seen on Forever;
-- text from the ITEM_ENCHANT_TIME_LEFT_* formats). For slot 16, C_TooltipInfo was not
-- probed: its lines are the GameTooltip's without the injected ItemID/IconID lines and
-- with the sell price as the empty line slot 17 shows (SYNTHETIC by analogy).
D.items = {}
-- ASSUMED (design: "the ITEM_ENCHANT_TIME_LEFT_* and TRANSMOGRIFIED_HEADER strings", never
-- read on Forever). SYNTHETIC values: retail's enUS GlobalStrings. TRANSMOGRIFIED_HEADER
-- reads like the LITERAL tooltip line "Transmogrified to:" (probe 0.1.3 l.185, l.203).
-- The tooltip text does not depend on them: Mock.removeUnverified() nils them and the
-- tooltips stay the same (D.enchantTimeLeft keeps the formats the tooltips use).
TRANSMOGRIFIED_HEADER = "Transmogrified to:"
ITEM_ENCHANT_TIME_LEFT_DAYS = "%s (%d |4day:days;)"
ITEM_ENCHANT_TIME_LEFT_HOURS = "%s (%d |4hour:hrs;)"
ITEM_ENCHANT_TIME_LEFT_MIN = "%s (%d min)"
ITEM_ENCHANT_TIME_LEFT_SEC = "%s (%d sec)"
D.enchantTimeLeft = { { 86400, ITEM_ENCHANT_TIME_LEFT_DAYS }, { 3600, ITEM_ENCHANT_TIME_LEFT_HOURS },
  { 60, ITEM_ENCHANT_TIME_LEFT_MIN }, { 1, ITEM_ENCHANT_TIME_LEFT_SEC } }
D.transmogHeader = TRANSMOGRIFIED_HEADER
D.enchants = {
  [853] = "Beastslaying +6",         -- LITERAL (slot 16 link field 2 + tooltip line)
  [463] = "Mithril Spike (16-20)",   -- LITERAL (slot 17)
  [850] = "+35 Health",              -- SYNTHETIC
}
D.classNames = { [0] = "Consumable", [2] = "Weapon", [4] = "Armor", [7] = "Tradeskill", [12] = "Quest",
  [15] = "Miscellaneous" }
D.subNames = {
  [0] = { [1] = "Potion", [2] = "Elixir", [5] = "Food & Drink", [7] = "Bandage" },
  [2] = { [0] = "One-Handed Axes", [1] = "Two-Handed Axes", [7] = "One-Handed Swords" },
  [4] = { [0] = "Miscellaneous", [1] = "Cloth", [3] = "Mail", [4] = "Plate", [6] = "Shields", [7] = "Librams" },
  [7] = { [7] = "Metal & Stone" },
  [12] = { [0] = "Quest" },
  [15] = { [0] = "Junk" },
}
D.slotText = {
  INVTYPE_HEAD = "Head", INVTYPE_NECK = "Neck", INVTYPE_SHOULDER = "Shoulder", INVTYPE_CHEST = "Chest",
  INVTYPE_WAIST = "Waist", INVTYPE_LEGS = "Legs", INVTYPE_FEET = "Feet", INVTYPE_WRIST = "Wrist",
  INVTYPE_HAND = "Hands", INVTYPE_FINGER = "Finger", INVTYPE_TRINKET = "Trinket", INVTYPE_CLOAK = "Back",
  INVTYPE_WEAPONMAINHAND = "Main Hand", INVTYPE_WEAPON = "One-Hand", INVTYPE_2HWEAPON = "Two-Hand",
  INVTYPE_SHIELD = "Off Hand", INVTYPE_RELIC = "Relic",
}
D.subTipText = { [2] = { [0] = "Axe", [1] = "Axe", [7] = "Sword" },
  [4] = { [1] = "Cloth", [3] = "Mail", [4] = "Plate", [6] = "Shield", [7] = "Libram" } }
D.statKey = { STR = "ITEM_MOD_STRENGTH_SHORT", AGI = "ITEM_MOD_AGILITY_SHORT", STA = "ITEM_MOD_STAMINA_SHORT",
  INT = "ITEM_MOD_INTELLECT_SHORT", SPI = "ITEM_MOD_SPIRIT_SHORT", PARRY = "ITEM_MOD_PARRY_RATING_SHORT",
  HIT = "ITEM_MOD_HIT_RATING_SHORT", DEF = "ITEM_MOD_DEFENSE_SKILL_RATING_SHORT", SP = "ITEM_MOD_SPELL_POWER_SHORT",
  DPS = "ITEM_MOD_DAMAGE_PER_SECOND_SHORT", ARMOR = "RESISTANCE0_NAME" }
D.statLines = { { "ITEM_MOD_STRENGTH_SHORT", "Strength" }, { "ITEM_MOD_AGILITY_SHORT", "Agility" },
  { "ITEM_MOD_STAMINA_SHORT", "Stamina" }, { "ITEM_MOD_INTELLECT_SHORT", "Intellect" },
  { "ITEM_MOD_SPIRIT_SHORT", "Spirit" } }
D.ratingLines = {
  { "ITEM_MOD_DEFENSE_SKILL_RATING_SHORT", "Equip: Increases defense rating by %d." },
  { "ITEM_MOD_PARRY_RATING_SHORT", "Equip: Increases your parry rating by %d." },
  { "ITEM_MOD_HIT_RATING_SHORT", "Equip: Improves hit rating by %d." },
  { "ITEM_MOD_SPELL_POWER_SHORT", "Equip: Increases damage and healing done by magical spells and effects by up to %d." },
}

-- Registers an item definition (SYNTHETIC unless the entry says LITERAL). `s` uses short
-- stat names (STR, STA, ...); armor and weapon DPS are added to the stats like
-- C_Item.GetItemStats reports them (RESISTANCE0_NAME, ITEM_MOD_DAMAGE_PER_SECOND_SHORT).
local function defItem(t)
  t.exp = t.exp or 0
  t.reagent = t.reagent or false
  t.extra18 = t.extra18 or ""
  t.stack = t.stack or 1
  t.req = t.req or 0
  t.loc = t.loc or ""
  t.bind = t.bind or 0
  t.typeName = t.typeName or D.classNames[t.classID]
  t.subName = t.subName or (D.subNames[t.classID] and D.subNames[t.classID][t.subID])
  if not t.stats then
    local stats = {}
    for k, v in pairs(t.s or {}) do stats[D.statKey[k]] = v end
    if t.armor then stats.RESISTANCE0_NAME = t.armor end
    if t.dmg then
      t.dps = t.dps or ((t.dmg[1] + t.dmg[2]) / 2 / t.dmg[3])
      stats.ITEM_MOD_DAMAGE_PER_SECOND_SHORT = P.floor(t.dps * 10000 + 0.5) / 10000
    end
    t.stats = stats
  end
  t.detailed = t.detailed or { t.ilvl, false, t.ilvl }
  D.items[t.id] = t
  return t
end
P.defItem = defItem

-- LITERAL (probe 0.1.3 "== Items =="): slot 16 and 17 items, their GetItemInfo returns,
-- GetItemStats tables, detailed item levels and tooltip lines.
defItem({ id = 279886, name = "Sacrificial Sword", q = 3, ilvl = 42, req = 1, typeName = "Weapon",
  subName = "One-Handed Swords", stack = 1, loc = "INVTYPE_WEAPONMAINHAND", icon = 135350, sell = 14743,
  classID = 2, subID = 7, bind = 1, exp = 0, reagent = false, extra18 = "", dur = 90,
  stats = { ITEM_MOD_DAMAGE_PER_SECOND_SHORT = 18.9474, ITEM_MOD_SPELL_POWER_SHORT = 48, ITEM_MOD_SPIRIT_SHORT = 5,
    ITEM_MOD_STAMINA_SHORT = 8 },
  detailed = { 42, false, 42 },
  tip = {
    { "Sacrificial Sword", nil, "q3" }, "TRANSMOG", { "Soulbound" }, { "Main Hand", "Sword" },
    { "25 - 47 Damage", "Speed 1.90" },
    { "(18.9 damage per second)" }, { "+8 Stamina" }, { "+5 Spirit" },
    { "Equip: Increases damage and healing done by magical spells and effects by up to 48.", nil, "green" },
    { "Enchanted: Beastslaying +6", nil, "green" }, "TEMPENCHANT", "DURABILITY", "EQUIPSET", "SELLPRICE",
  },
})
defItem({ id = 275051, name = "Twilight Barrier", q = 2, ilvl = 46, req = 0, typeName = "Armor", subName = "Shields",
  stack = 1, loc = "INVTYPE_SHIELD", icon = 134949, sell = 11685, classID = 4, subID = 6, bind = 1, exp = 0,
  reagent = false, extra18 = "", dur = 85,
  stats = { ITEM_MOD_STAMINA_SHORT = 5, ITEM_MOD_STRENGTH_SHORT = 9, RESISTANCE0_NAME = 1436 },
  detailed = { 46, false, 46 },
  tip = {
    { "Twilight Barrier", nil, "q2" }, "TRANSMOG",
    { "Soulbound" }, { "Off Hand", "Shield" }, { "1,436 Armor" }, { "21 Block" }, { "+9 Strength" }, { "+5 Stamina" },
    { "Enchanted: Mithril Spike (16-20)", nil, "green" }, "TEMPENCHANT", "DURABILITY", "EQUIPSET", "SELLPRICE",
  },
})
-- Hearthstone: name, quality, icon, link (context 75), container record LITERAL; the use line
-- LITERAL from probe 0.2.0 (C_TooltipInfo.GetBagItem(0,1), Forever 2026-12-09), with the raw
-- "|4Hr:Hr;" the data lines carry (GameTooltip draws it as "Hr"); the rest SYNTHETIC.
defItem({ id = 6948, name = "Hearthstone", q = 1, ilvl = 1, req = 0, classID = 15, subID = 0, stack = 1,
  icon = 134414, sell = 0, bind = 1, unique = true,
  uses = { "Use: Returns you to Orgrimmar.  Speak to an Innkeeper in a different place to change your home location. (1 |4Hr:Hr; Cooldown)" } })

-- SYNTHETIC equipped gear (level-40ish plate)
defItem({ id = 276110, name = "Scarlet Crusader's Helm", q = 3, ilvl = 40, req = 35, classID = 4, subID = 4,
  loc = "INVTYPE_HEAD", icon = 133073, sell = 4382, bind = 1, armor = 398, s = { STR = 12, STA = 14, INT = 6 }, dur = 80 })
defItem({ id = 276211, name = "Pendant of the Bulwark", q = 2, ilvl = 41, req = 36, classID = 4, subID = 0,
  loc = "INVTYPE_NECK", icon = 133292, sell = 2540, bind = 2, s = { STR = 6, STA = 7 } })
defItem({ id = 276312, name = "Ironbark Pauldrons", q = 2, ilvl = 39, req = 34, classID = 4, subID = 4,
  loc = "INVTYPE_SHOULDER", icon = 135060, sell = 3010, bind = 2, armor = 340, s = { STR = 8, STA = 8 }, dur = 80 })
defItem({ id = 276513, name = "Breastplate of the Lost Vanguard", q = 3, ilvl = 44, req = 39, classID = 4, subID = 4,
  loc = "INVTYPE_CHEST", icon = 132738, sell = 6215, bind = 1, armor = 520, s = { STR = 14, STA = 16 }, dur = 135 })
defItem({ id = 276614, name = "Girdle of the Steadfast", q = 2, ilvl = 40, req = 35, classID = 4, subID = 4,
  loc = "INVTYPE_WAIST", icon = 132517, sell = 2196, bind = 2, armor = 240, s = { STR = 7, STA = 9 }, dur = 45 })
defItem({ id = 276715, name = "Legguards of the Vigilant", q = 3, ilvl = 43, req = 38, classID = 4, subID = 4,
  loc = "INVTYPE_LEGS", icon = 134586, sell = 5790, bind = 1, armor = 450, s = { STR = 11, STA = 13, HIT = 15 }, dur = 100 })
defItem({ id = 276816, name = "Sabatons of the Crusade", q = 2, ilvl = 40, req = 35, classID = 4, subID = 4,
  loc = "INVTYPE_FEET", icon = 132589, sell = 3302, bind = 2, armor = 300, s = { AGI = 5, STA = 8 }, dur = 65 })
defItem({ id = 276917, name = "Bracers of Valor", q = 2, ilvl = 38, req = 33, classID = 4, subID = 4,
  loc = "INVTYPE_WRIST", icon = 132617, sell = 1884, bind = 2, armor = 190, s = { STR = 5, STA = 5 }, dur = 45 })
defItem({ id = 277018, name = "Gauntlets of Steadfast Faith", q = 2, ilvl = 41, req = 36, classID = 4, subID = 4,
  loc = "INVTYPE_HAND", icon = 132960, sell = 2316, bind = 2, armor = 280, s = { STR = 7, INT = 5 }, dur = 45 })
defItem({ id = 277119, name = "Band of the Stalwart", q = 3, ilvl = 42, req = 37, classID = 4, subID = 0,
  loc = "INVTYPE_FINGER", icon = 133345, sell = 3750, bind = 1, s = { STA = 8, PARRY = 15 } })
defItem({ id = 277220, name = "Signet of Resolve", q = 2, ilvl = 40, req = 35, classID = 4, subID = 0,
  loc = "INVTYPE_FINGER", icon = 133354, sell = 2490, bind = 2, s = { STR = 6, SPI = 4 } })
defItem({ id = 277321, name = "Smoldering Emberstone", q = 2, ilvl = 40, req = 35, classID = 4, subID = 0,
  loc = "INVTYPE_TRINKET", icon = 134085, sell = 2500, bind = 1,
  uses = { "Use: Increases your armor by 400 for 20 sec. (2 Min Cooldown)" } })
defItem({ id = 277422, name = "Vanguard's Insignia", q = 2, ilvl = 40, req = 35, classID = 4, subID = 0,
  loc = "INVTYPE_TRINKET", icon = 133440, sell = 2500, bind = 1, s = { STA = 7 } })
defItem({ id = 277523, name = "Cloak of the Iron Wall", q = 2, ilvl = 41, req = 36, classID = 4, subID = 1,
  loc = "INVTYPE_CLOAK", icon = 133762, sell = 2810, bind = 2, armor = 40, s = { AGI = 4, STA = 6 } })
defItem({ id = 277826, name = "Libram of Fervor", q = 2, ilvl = 40, req = 35, classID = 4, subID = 7,
  loc = "INVTYPE_RELIC", icon = 134915, sell = 2000, bind = 1,
  equips = { "Equip: Increases the damage of your Holy Strike by 10." } })

-- SYNTHETIC bag and bank items
defItem({ id = 8766, name = "Morning Glory Dew", q = 1, ilvl = 45, req = 35, classID = 0, subID = 5, stack = 20,
  icon = 132794, sell = 200, uses = { "Use: Restores 2934 mana over 30 sec. Must remain seated while drinking." } })
defItem({ id = 3928, name = "Superior Healing Potion", q = 1, ilvl = 45, req = 35, classID = 0, subID = 1, stack = 5,
  icon = 134833, sell = 250, uses = { "Use: Restores 700 to 900 health. (2 Min Cooldown)" } })
defItem({ id = 8952, name = "Roasted Quail", q = 1, ilvl = 55, req = 45, classID = 0, subID = 5, stack = 20,
  icon = 133971, sell = 200, uses = { "Use: Restores 2148 health over 30 sec. Must remain seated while eating." } })
defItem({ id = 6451, name = "Heavy Silk Bandage", q = 1, ilvl = 36, req = 0, classID = 0, subID = 7, stack = 20,
  icon = 133688, sell = 400, uses = { "Use: Heals 640 damage over 8 sec." } })
defItem({ id = 3825, name = "Elixir of Fortitude", q = 1, ilvl = 35, req = 25, classID = 0, subID = 2, stack = 5,
  icon = 134823, sell = 110, uses = { "Use: Increases the player's maximum health by 120 for 1 hour." } })
defItem({ id = 3858, name = "Mithril Ore", q = 1, ilvl = 40, req = 0, classID = 7, subID = 7, stack = 20,
  icon = 134579, sell = 250, reagent = true })
defItem({ id = 4865, name = "Ruined Pelt", q = 0, ilvl = 1, req = 0, classID = 15, subID = 0, stack = 10,
  icon = 134353, sell = 5 })
defItem({ id = 7847, name = "Buzzard Gizzard", q = 1, ilvl = 1, req = 0, classID = 12, subID = 0, stack = 20,
  icon = 133972, sell = 0, bind = 4, questItem = true })
defItem({ id = 7726, name = "Aegis of the Scarlet Commander", q = 3, ilvl = 44, req = 39, classID = 4, subID = 6,
  loc = "INVTYPE_SHIELD", icon = 134952, sell = 9500, bind = 1, armor = 1578, block = 26, s = { STR = 6, STA = 8 }, dur = 100 })
defItem({ id = 7717, name = "Ravager", q = 3, ilvl = 43, req = 38, classID = 2, subID = 1,
  loc = "INVTYPE_2HWEAPON", icon = 132395, sell = 17500, bind = 1, dmg = { 101, 153, 3.5 }, dur = 120,
  hits = { "Chance on hit: You attack all nearby enemies for 9 sec causing weapon damage to each." } })
defItem({ id = 1156, name = "Lavishly Jeweled Ring", q = 3, ilvl = 37, req = 32, classID = 4, subID = 0,
  loc = "INVTYPE_FINGER", icon = 133345, sell = 2862, bind = 2, s = { INT = 7, SPI = 3 } })
defItem({ id = 7719, name = "Raging Berserker's Helm", q = 3, ilvl = 42, req = 37, classID = 4, subID = 4,
  loc = "INVTYPE_HEAD", icon = 133123, sell = 4000, bind = 1, armor = 392, s = { STR = 13, STA = 8 }, dur = 80 })
defItem({ id = 277930, name = "Old Guardian Shield", q = 2, ilvl = 30, req = 25, classID = 4, subID = 6,
  loc = "INVTYPE_SHIELD", icon = 134955, sell = 1200, bind = 2, armor = 1050, block = 16, s = { STA = 4 }, dur = 85 })

local function commas(n)
  local s = P.tostring(n)
  local out = P.sgsub(P.sreverse(s), "(%d%d%d)", "%1,")
  out = P.sreverse(out)
  if P.ssub(out, 1, 1) == "," then out = P.ssub(out, 2) end
  return out
end

-- Tooltip body of an item (list of lines and markers), generated unless literal.
function P.itemTipBody(item)
  if item.tip then return item.tip end
  local L = {}
  L[#L + 1] = { item.name, nil, "q" .. item.q }
  L[#L + 1] = "TRANSMOG"
  L[#L + 1] = "BIND"
  if item.unique then L[#L + 1] = { "Unique" } end
  if item.questItem then L[#L + 1] = { "Quest Item" } end
  local slotText = D.slotText[item.loc]
  if slotText then
    L[#L + 1] = { slotText, D.subTipText[item.classID] and D.subTipText[item.classID][item.subID] or nil }
  end
  if item.dmg then
    L[#L + 1] = { item.dmg[1] .. " - " .. item.dmg[2] .. " Damage", P.sformat("Speed %.2f", item.dmg[3]) }
    L[#L + 1] = { P.sformat("(%.1f damage per second)", item.dps) }
  end
  if item.armor then L[#L + 1] = { commas(item.armor) .. " Armor" } end
  if item.block then L[#L + 1] = { item.block .. " Block" } end
  for _, sl in ipairs(D.statLines) do
    local v = item.stats[sl[1]]
    if v then L[#L + 1] = { "+" .. v .. " " .. sl[2] } end
  end
  for _, rl in ipairs(D.ratingLines) do
    local v = item.stats[rl[1]]
    if v then L[#L + 1] = { P.sformat(rl[2], v), nil, "green" } end
  end
  for _, e in ipairs(item.equips or {}) do L[#L + 1] = { e, nil, "green" } end
  L[#L + 1] = "ENCHANT"
  L[#L + 1] = "TEMPENCHANT"
  if item.dur then L[#L + 1] = "DURABILITY" end
  if item.req and item.req > 1 then L[#L + 1] = { "Requires Level " .. item.req } end
  for _, u in ipairs(item.uses or {}) do L[#L + 1] = { u, nil, "green" } end
  for _, h in ipairs(item.hits or {}) do L[#L + 1] = { h, nil, "green" } end
  L[#L + 1] = "EQUIPSET"
  L[#L + 1] = "SELLPRICE"
  return L
end

-- "<name> (<n> min)" etc.: the ITEM_ENCHANT_TIME_LEFT_* format for the largest unit that
-- fits, n rounded up, |4singular:plural; resolved like the client's text renderer.
function P.enchantTimeLeftText(name, left)
  for _, u in ipairs(D.enchantTimeLeft) do
    if left >= u[1] or u[1] == 1 then
      local n = P.ceil(left / u[1])
      local s = P.sformat(u[2], name, n)
      return (P.sgsub(s, "(%d+)(%s*)|4([^:;]*):([^;]*);", function(num, sp, one, many)
        if P.tonumber(num) == 1 then return num .. sp .. one end
        return num .. sp .. many
      end))
    end
  end
end

-- Item state: equipped instances, durability, uncached items.
S.uncached, S.loading = {}, {}
S.equipped, S.durability = {}, {}
S.linkLevel = 46   -- LITERAL: field 9 of every item link the probe printed

function P.instLink(inst)
  if inst.link then return inst.link end
  local item = D.items[inst.id]
  if not item then return nil end
  inst.link = P.sformat("|cnIQ%d:|Hitem:%d:%s:::::::%d:1486::%s:::::::|h[%s]|h|r", item.q, item.id,
    inst.enchant and P.tostring(inst.enchant) or "", inst.linkLevel or S.linkLevel, inst.context or "", item.name)
  return inst.link
end
function P.genericLink(item)
  return P.sformat("|cnIQ%d:|Hitem:%d::::::::%d:1486:::::::::|h[%s]|h|r", item.q, item.id, S.linkLevel, item.name)
end

-- Uncached items: Mock.setUncached(itemID). The first request (GetItemInfo,
-- RequestLoadItemDataByID or a tooltip) loads the item 1 s later and fires
-- GET_ITEM_INFO_RECEIVED(itemID, true) (a SYNTHETIC event: unknown unless a test allows it).
-- Mock.setUncached(itemID, "never"): requests never load it (a server that doesn't answer).
-- Every request for an uncached item is logged in Mock.itemRequests as
-- { id, time = Mock.now(), frame }; tests count captures by their distinct frames.
M.itemRequests = {}
function P.requestItem(itemID)
  if not S.uncached[itemID] then return end
  M.itemRequests[#M.itemRequests + 1] = { id = itemID, time = M.now(), frame = T.frameNo }
  if S.loading[itemID] or S.uncached[itemID] == "never" then return end
  S.loading[itemID] = true
  P.after(1, function()
    S.uncached[itemID] = nil
    S.loading[itemID] = nil
    if F.KNOWN_EVENTS.GET_ITEM_INFO_RECEIVED then P.dispatch("GET_ITEM_INFO_RECEIVED", itemID, true) end
  end, "item load " .. itemID)
end

function P.itemFromArg(item)
  if P.type(item) == "number" then return item, nil end
  if P.type(item) == "string" then
    local id = P.smatch(item, "item:(%-?%d+)")
    if id then return P.tonumber(id), item end
    local n = P.tonumber(item)
    if n then return n, nil end
    for iid, def in pairs(D.items) do
      if def.name == item then return iid, nil end
    end
  end
  return nil
end

function P.durabilityOf(inst, ctx)
  local item = D.items[inst.id]
  if not item or not item.dur then return nil end
  if ctx and ctx.slot then
    local d = S.durability[ctx.slot]
    if d then return d[1], d[2] end
  end
  return item.dur, item.dur
end

-- Tooltip lines of an item instance; ctx = { mode = "data" | "game", slot = equipped slot }.
function P.itemTipLines(inst, ctx)
  ctx = ctx or {}
  local item = D.items[inst.id]
  if not item then return {} end
  if S.uncached[inst.id] then
    P.requestItem(inst.id)
    return { { l = "Retrieving item information", lc = D.colors.red } }
  end
  local out = {}
  local count = inst.count or 1
  for _, e in ipairs(P.itemTipBody(item)) do
    if e == "DURABILITY" then
      local cur, max = P.durabilityOf(inst, ctx)
      if max then out[#out + 1] = { l = P.sformat("Durability %d / %d", cur, max) } end
    elseif e == "SELLPRICE" then
      local price = item.sell * count
      if price > 0 then
        if ctx.mode == "game" then
          out[#out + 1] = { l = "Sell Price: " .. P.moneyText(price) }
        else
          out[#out + 1] = { l = "", t = 11, price = price }
        end
      end
    elseif e == "TRANSMOG" then
      if inst.transmog then
        out[#out + 1] = { l = D.transmogHeader, lc = D.colors.transmog }
        out[#out + 1] = { l = inst.transmog, lc = D.colors.transmog }
      end
    elseif e == "EQUIPSET" then
      if inst.equipSet then
        out[#out + 1] = { l = "Equipment Sets: |cFFFFFFFF" .. inst.equipSet .. "|r", lc = D.colors.gold }
      end
    elseif e == "TEMPENCHANT" then
      local te = inst.tempEnchant
      local left = te and (te.expires - GetTime())
      if left and left > 0 then out[#out + 1] = { l = P.enchantTimeLeftText(te.name, left), lc = D.colors.green } end
    elseif e == "BIND" then
      if item.bind == 1 or item.bind == 4 or ctx.slot then
        out[#out + 1] = { l = "Soulbound" }
      elseif item.bind == 2 then
        out[#out + 1] = { l = "Binds when equipped" }
      end
    elseif e == "ENCHANT" then
      local text = inst.enchant and D.enchants[inst.enchant]
      if text then out[#out + 1] = { l = "Enchanted: " .. text, lc = D.colors.green } end
    else
      out[#out + 1] = { l = e[1], r = e[2], lc = colorOf(e[3]), rc = colorOf(e[4]) }
    end
  end
  return out
end

-- Equipped items. LITERAL: slots 16 and 17 (links exactly as printed), slot 17's item ID.
-- SYNTHETIC: every other slot; 4 (shirt) and 19 (tabard) are empty.
function P.equipInstance(slot, inst)
  S.equipped[slot] = inst
  local item = inst and D.items[inst.id]
  if item and item.dur then
    local d = inst.dur or item.dur
    S.durability[slot] = { d, item.dur }
  else
    S.durability[slot] = nil
  end
end
P.equipInstance(16, { id = 279886, enchant = 853, equipSet = "Protection",
  link = "|cnIQ3:|Hitem:279886:853:::::::46:1486::11:::::::|h[Sacrificial Sword]|h|r" })
P.equipInstance(17, { id = 275051, enchant = 463, transmog = "Warrior's Shield",
  link = "|cnIQ2:|Hitem:275051:463:::::::46:1486::11:::::::|h[Twilight Barrier]|h|r" })
for slot, id in pairs({ [1] = 276110, [2] = 276211, [3] = 276312, [5] = 276513, [6] = 276614, [7] = 276715,
  [8] = 276816, [9] = 276917, [10] = 277018, [11] = 277119, [12] = 277220, [13] = 277321, [14] = 277422,
  [15] = 277523, [18] = 277826 }) do
  P.equipInstance(slot, { id = id, enchant = (slot == 5) and 850 or nil, context = 11 })
end

-- SYNTHETIC standard slot constants
INVSLOT_AMMO, INVSLOT_HEAD, INVSLOT_NECK, INVSLOT_SHOULDER, INVSLOT_BODY = 0, 1, 2, 3, 4
INVSLOT_CHEST, INVSLOT_WAIST, INVSLOT_LEGS, INVSLOT_FEET, INVSLOT_WRIST = 5, 6, 7, 8, 9
INVSLOT_HAND, INVSLOT_FINGER1, INVSLOT_FINGER2, INVSLOT_TRINKET1, INVSLOT_TRINKET2 = 10, 11, 12, 13, 14
INVSLOT_BACK, INVSLOT_MAINHAND, INVSLOT_OFFHAND, INVSLOT_RANGED, INVSLOT_TABARD = 15, 16, 17, 18, 19
INVSLOT_FIRST_EQUIPPED, INVSLOT_LAST_EQUIPPED = 1, 19
D.slotNames = { HeadSlot = 1, NeckSlot = 2, ShoulderSlot = 3, ShirtSlot = 4, ChestSlot = 5, WaistSlot = 6,
  LegsSlot = 7, FeetSlot = 8, WristSlot = 9, HandsSlot = 10, Finger0Slot = 11, Finger1Slot = 12,
  Trinket0Slot = 13, Trinket1Slot = 14, BackSlot = 15, MainHandSlot = 16, SecondaryHandSlot = 17,
  RangedSlot = 18, TabardSlot = 19 }
function GetInventorySlotInfo(name)
  local id = D.slotNames[name]
  if not id then error("GetInventorySlotInfo(): Invalid inventory slot name", 2) end
  return id, 136516
end

local function equippedInst(unit, slot)
  if not isPlayer(unit) or P.type(slot) ~= "number" then return nil end
  return S.equipped[slot]
end
P.equippedInst = equippedInst
-- LITERAL for 16 and 17
function GetInventoryItemLink(unit, slot)
  local inst = equippedInst(unit, slot)
  return inst and P.instLink(inst)
end
-- LITERAL for 17: 275051
function GetInventoryItemID(unit, slot)
  local inst = equippedInst(unit, slot)
  return inst and inst.id
end
function GetInventoryItemTexture(unit, slot)
  local inst = equippedInst(unit, slot)
  return inst and D.items[inst.id] and D.items[inst.id].icon
end
-- ASSUMED API. Durability 90/90 (16) and 85/85 (17) LITERAL (tooltip lines).
function GetInventoryItemDurability(slot)
  local inst = S.equipped[slot]
  if not inst then return nil end
  local d = S.durability[slot]
  if not d then return nil end
  return d[1], d[2]
end

C_Item = {}
-- LITERAL: 18 positional values (retail's 17 plus a trailing "").
function C_Item.GetItemInfo(item)
  local id, link = P.itemFromArg(item)
  local def = id and D.items[id]
  if not def then return nil end
  if S.uncached[id] then
    P.requestItem(id)
    return nil
  end
  return def.name, link or P.genericLink(def), def.q, def.ilvl, def.req, def.typeName, def.subName, def.stack,
    def.loc, def.icon, def.sell, def.classID, def.subID, def.bind, def.exp, def.setID, def.reagent, def.extra18
end
-- LITERAL tables for 16 and 17 ("21 Block" is only in the tooltip).
function C_Item.GetItemStats(item)
  local id = P.itemFromArg(item)
  local def = id and D.items[id]
  if not def or S.uncached[id] then return nil end
  local r = {}
  for k, v in pairs(def.stats) do r[k] = v end
  return r
end
-- LITERAL: 42, false, 42 (16) and 46, false, 46 (17)
function C_Item.GetDetailedItemLevelInfo(item)
  local id = P.itemFromArg(item)
  local def = id and D.items[id]
  if not def or S.uncached[id] then return nil end
  return def.detailed[1], def.detailed[2], def.detailed[3]
end
-- ASSUMED API
function C_Item.IsEquippableItem(item)
  local id = P.itemFromArg(item)
  local def = id and D.items[id]
  return def ~= nil and def.loc ~= "" and def.loc ~= "INVTYPE_NON_EQUIP_IGNORE"
end
-- ASSUMED API
function C_Item.RequestLoadItemDataByID(item)
  local id = P.itemFromArg(item)
  if id then P.requestItem(id) end
end

-- 7.9 Bags and bank --------------------------------------------------------------------------------
-- LITERAL: NUM_BAG_SLOTS = 4; BANK_CONTAINER and NUM_BANKBAGSLOTS are nil; backpack has 20
-- slots and (0,1) is the Hearthstone. SYNTHETIC: bags 1-4 (16 slots each), the reagent
-- bag (0 slots), every other item, and the bank: Enum.BagIndex.CharacterBankTab_1 (6) has 98
-- slots while the bank is open (Mock.openBank) and 0 otherwise.
NUM_BAG_SLOTS = 4
BACKPACK_CONTAINER = 0
S.bags = {
  [0] = { size = 20, items = {} }, [1] = { size = 16, items = {} }, [2] = { size = 16, items = {} },
  [3] = { size = 16, items = {} }, [4] = { size = 16, items = {} }, [5] = { size = 0, items = {} },
  [-1] = { size = 0, items = {} }, [6] = { size = 98, items = {}, bank = true },
}
S.bankOpen = false
local function bagPut(bag, slot, id, count, extra)
  local inst = { id = id, count = count or 1 }
  if extra then for k, v in pairs(extra) do inst[k] = v end end
  S.bags[bag].items[slot] = inst
end
bagPut(0, 1, 6948, 1, { link = "|cnIQ1:|Hitem:6948::::::::46:1486::75:::::::|h[Hearthstone]|h|r" })
bagPut(0, 2, 8766, 20)
bagPut(0, 3, 8766, 6)
bagPut(0, 4, 3928, 5)
bagPut(0, 5, 8952, 12)
bagPut(0, 6, 7726, 1, { context = 11 })
bagPut(0, 7, 7717, 1, { context = 11 })
bagPut(0, 8, 1156, 1)
bagPut(0, 9, 4865, 3)
bagPut(0, 10, 7847, 1)
bagPut(1, 1, 3858, 14)
bagPut(1, 2, 6451, 10)
bagPut(2, 1, 3928, 2)
bagPut(6, 1, 3825, 5)
bagPut(6, 2, 3928, 10)
bagPut(6, 3, 8766, 20)
bagPut(6, 4, 7719, 1, { context = 11 })
bagPut(6, 5, 277930, 1)
bagPut(6, 6, 3858, 20)

local function bagRec(bag)
  local b = S.bags[bag]
  if not b then return nil end
  if b.bank and not S.bankOpen then return nil end
  return b
end
P.bagRec = bagRec
local function bagInst(bag, slot)
  local b = bagRec(bag)
  return b and P.type(slot) == "number" and slot >= 1 and slot <= b.size and b.items[slot] or nil
end
P.bagInst = bagInst

C_Container = {}
function C_Container.GetContainerNumSlots(bag)
  local b = bagRec(bag)
  return b and b.size or 0
end
-- LITERAL record shape (Hearthstone printed by probe 0.1.3)
function C_Container.GetContainerItemInfo(bag, slot)
  local inst = bagInst(bag, slot)
  if not inst then return nil end
  local item = D.items[inst.id]
  return { hasLoot = false, hasNoValue = item.sell == 0, hyperlink = P.instLink(inst), iconFileID = item.icon,
    isBound = item.bind == 1 or item.bind == 4, isFiltered = false, isLocked = false, isReadable = false,
    itemID = item.id, itemName = item.name, quality = item.q, stackCount = inst.count or 1 }
end
function C_Container.GetContainerItemLink(bag, slot)
  local inst = bagInst(bag, slot)
  return inst and P.instLink(inst)
end
-- SYNTHETIC (not in the probe): GetContainerItemID, GetContainerNumFreeSlots.
function C_Container.GetContainerItemID(bag, slot)
  local inst = bagInst(bag, slot)
  return inst and inst.id
end
function C_Container.GetContainerNumFreeSlots(bag)
  local b = bagRec(bag)
  if not b then return 0, 0 end
  local used = 0
  for s in pairs(b.items) do if s <= b.size then used = used + 1 end end
  return b.size - used, 0
end

-- 7.10 Auras ------------------------------------------------------------------------------------------
-- LITERAL: the six helpful auras and their order, spell IDs, names, source units (Campfire
-- Nearby has none), and the record shape (Find Minerals printed in full: auraInstanceID 5,
-- icon 136025). Blessing of Kings: icon 135995, dispelName "Magic", duration 3600 (probe 0.1.2).
-- SYNTHETIC: the other instance IDs and icons, durations of Righteous Fury (30 min), time
-- left (moves with the clock; an expired aura is recast), descriptions. No harmful auras.
M.secretAurasInCombat = true
S.auraSlots = {}       -- array; false marks a nil hole (Mock.auraHole)
S.nextAuraId = 11
local function addAuraRec(a)
  a.applied = a.applied or GetTime()
  a.duration = a.duration or 0
  S.auraSlots[#S.auraSlots + 1] = a
  return a
end
addAuraRec({ spellId = 2580, name = "Find Minerals", icon = 136025, id = 5, src = "player",
  desc = "Shows the location of all nearby mineral deposits on the minimap." })
addAuraRec({ spellId = 10300, name = "Retribution Aura", icon = 135873, id = 6, src = "player",
  desc = "Causes 20 Holy damage to any enemy that strikes a party member within 30 yards." })
addAuraRec({ spellId = 25780, name = "Righteous Fury", icon = 135962, id = 7, src = "player", duration = 1800,
  applied = GetTime() - 600, desc = "Increases threat generated by your Holy spells by 60%." })
addAuraRec({ spellId = 20217, name = "Blessing of Kings", icon = 135995, id = 8, src = "player", duration = 3600,
  applied = GetTime() - 1200, dispelName = "Magic", desc = "Increases total stats by 10%." })
addAuraRec({ spellId = 1279399, name = "Summon Warhorse", icon = 136103, id = 9, src = "player",
  desc = "Increases speed by 60%." })
addAuraRec({ spellId = 1283391, name = "Campfire Nearby", icon = 135805, id = 10, src = nil,
  desc = "Spirit increased by 4." })

local function auraExpiration(a)
  if a.duration <= 0 then return 0 end
  local now = GetTime()
  local exp = a.applied + a.duration
  while exp <= now do
    a.applied = a.applied + a.duration   -- recast when it runs out
    exp = a.applied + a.duration
  end
  return exp
end
P.auraExpiration = auraExpiration

-- The record C_UnitAuras returns (LITERAL shape and field values: probe 0.1.3 l.223).
-- In combat (while Mock.secretAurasInCombat, the default) every field except
-- auraInstanceID is secret, and the points list holds secrets (SYNTHETIC: the task's model
-- of Forever in combat; whether the real client keeps some fields readable is unknown).
P.auraSecretKinds = { applications = "number", canActivePlayerDispel = "boolean", canApplyAura = "boolean",
  dispelName = "string", duration = "number", expirationTime = "number", hideOnPartyFrames = "boolean",
  icon = "number", isBossAura = "boolean", isDPSRoleAura = "boolean", isFromPlayerOrPlayerPet = "boolean",
  isHarmful = "boolean", isHealerRoleAura = "boolean", isHelpful = "boolean", isNameplateOnly = "boolean",
  isRaid = "boolean", isStealable = "boolean", isTankRoleAura = "boolean", name = "string",
  nameplateShowAll = "boolean", nameplateShowPersonal = "boolean", sourceUnit = "string", spellId = "number",
  timeMod = "number" }
function P.auraRecord(a)
  local fromPlayer = a.src == "player"
  local r = {
    applications = a.stacks or 0, auraInstanceID = a.id, canActivePlayerDispel = false, canApplyAura = fromPlayer,
    dispelName = a.dispelName, duration = a.duration, expirationTime = auraExpiration(a), hideOnPartyFrames = false,
    icon = a.icon, isBossAura = false, isDPSRoleAura = false, isFromPlayerOrPlayerPet = fromPlayer,
    isHarmful = a.harmful and true or false, isHealerRoleAura = false, isHelpful = not a.harmful,
    isNameplateOnly = false, isRaid = false, isStealable = false, isTankRoleAura = false, name = a.name,
    nameplateShowAll = false, nameplateShowPersonal = false, points = {}, sourceUnit = a.src, spellId = a.spellId,
    timeMod = 1,
  }
  if M.combat and M.secretAurasInCombat then
    for k, kind in pairs(P.auraSecretKinds) do
      if r[k] ~= nil then r[k] = P.newSecret(kind, "aura " .. k) end
    end
    local pts = {}
    for i, v in ipairs(r.points) do pts[i] = P.newSecret("number", "aura points") end
    r.points = pts
  end
  return r
end

-- The auras (and holes) a filter selects, in index order.
function P.auraList(unit, filter)
  if not isPlayer(unit) then return {} end
  filter = P.type(filter) == "string" and P.supper(filter) or "HELPFUL"
  local harmful = P.sfind(filter, "HARMFUL", 1, true) ~= nil
  local mine = P.sfind(filter, "PLAYER", 1, true) ~= nil
  local out = {}
  for _, a in ipairs(S.auraSlots) do
    if a == false then
      if not harmful then out[#out + 1] = false end
    elseif (a.harmful and true or false) == harmful and (not mine or a.src == "player") then
      out[#out + 1] = a
    end
  end
  return out
end

C_UnitAuras = {}
-- LITERAL shape. Index 1..n in order; nil after the last aura and for a hole.
function C_UnitAuras.GetAuraDataByIndex(unit, index, filter)
  local a = P.auraList(unit, filter)[index]
  if not a then return nil end
  return P.auraRecord(a)
end
-- LITERAL: exists
function C_UnitAuras.GetBuffDataByIndex(unit, index, filter)
  return C_UnitAuras.GetAuraDataByIndex(unit, index, "HELPFUL" .. (filter and (" " .. filter) or ""))
end
function C_UnitAuras.GetDebuffDataByIndex(unit, index, filter)
  return C_UnitAuras.GetAuraDataByIndex(unit, index, "HARMFUL" .. (filter and (" " .. filter) or ""))
end
function C_UnitAuras.GetAuraDataByAuraInstanceID(unit, id)
  if not isPlayer(unit) then return nil end
  for _, a in ipairs(S.auraSlots) do
    if a and a.id == id then return P.auraRecord(a) end
  end
  return nil
end
function P.auraByInstance(unit, id)
  if not isPlayer(unit) then return nil end
  for _, a in ipairs(S.auraSlots) do
    if a and a.id == id then return a end
  end
  return nil
end

-- LITERAL: AuraUtil.ForEachAura exists. Visits every aura (all 40 indexes, holes skipped).
AuraUtil = {}
function AuraUtil.UnpackAuraData(a)
  if not a then return nil end
  return a.name, a.icon, a.applications, a.dispelName, a.duration, a.expirationTime, a.sourceUnit, a.isStealable,
    a.nameplateShowPersonal, a.spellId, a.canApplyAura, a.isBossAura, a.isFromPlayerOrPlayerPet,
    a.nameplateShowAll, a.timeMod
end
function AuraUtil.ForEachAura(unit, filter, maxCount, func, usePackedAura)
  local count = 0
  for i = 1, 40 do
    local a = C_UnitAuras.GetAuraDataByIndex(unit, i, filter)
    if a then
      count = count + 1
      local done
      if usePackedAura then done = func(a) else done = func(AuraUtil.UnpackAuraData(a)) end
      if done then return end
      if maxCount and count >= maxCount then return end
    end
  end
end

-- Aura tooltip lines: name, description, time left.  LITERAL (tooltips 0.2.0 saved on Forever
-- 2026-12-09): name gold, description white, then a gold "56 |4minute:minutes; remaining" or
-- "25 |4second:seconds; remaining", the |4 code raw as the data lines carry it.  Minutes were
-- seen up to 72 (hours never: ASSUMED minutes beyond that too).  Rounding up: SYNTHETIC.
-- Not modelled: a "Spell ID: n" line some auras showed (another addon's, it seems).
function P.auraTipLines(a)
  local lines = { { l = a.name, lc = D.colors.gold }, { l = a.desc or "", lc = D.colors.white, wrap = true } }
  if a.duration > 0 then
    local left = auraExpiration(a) - GetTime()
    local text
    if left >= 60 then text = P.ceil(left / 60) .. " |4minute:minutes; remaining"
    else text = P.ceil(left) .. " |4second:seconds; remaining" end
    lines[#lines + 1] = { l = text, lc = D.colors.gold }
  end
  return lines
end

-- 7.11 Units, combat, threat ------------------------------------------------------------------------
M.combat, S.lockdown, S.dead, S.resting = false, false, false, false
S.health = nil     -- nil = hidden, as on Forever; a number = that health, readable
S.target = nil
local function isTarget(unit) return unit == "target" and S.target ~= nil end

-- LITERAL: "Phiir"
function UnitName(unit)
  if isPlayer(unit) then return D.player.name, nil end
  if isTarget(unit) then return S.target.name, nil end
  return nil
end
-- LITERAL: player GUID; target nil without a target
function UnitGUID(unit)
  if isPlayer(unit) then return D.player.guid end
  if isTarget(unit) then return S.target.guid end
  return nil
end
-- LITERAL: player 46, target 0 without a target
function UnitLevel(unit)
  if isPlayer(unit) then return S.level end
  if isTarget(unit) then return S.target.level or 0 end
  return 0
end
-- class file and level LITERAL, localized name and class ID SYNTHETIC/derived; a target is a
-- SYNTHETIC warrior
function UnitClass(unit)
  if isPlayer(unit) then return D.player.classLocal, D.player.classFile, D.player.classID end
  if isTarget(unit) then return "Warrior", "WARRIOR", 1 end
  return nil
end
-- ASSUMED
function UnitRace(unit)
  if isPlayer(unit) then return D.player.race, D.player.raceFile, D.player.raceID end
  return nil
end
-- ASSUMED
function UnitFactionGroup(unit)
  if isPlayer(unit) then return D.player.faction, D.player.factionLocal end
  return nil
end
-- SYNTHETIC (not in the probe or the design): UnitSex, UnitExists, UnitIsUnit, UnitIsPlayer,
-- UnitIsDeadOrGhost, UnitIsDead, UnitCanAttack.
function UnitSex(unit)
  if isPlayer(unit) then return D.player.sex end
  if isTarget(unit) then return 1 end
  return nil
end
-- ASSUMED
function GetRealmName() return D.player.realm end
function UnitExists(unit)
  if isPlayer(unit) then return true end
  if isTarget(unit) then return true end
  return false
end
function UnitIsUnit(a, b)
  if isPlayer(a) and isPlayer(b) then return true end
  if a == "target" and b == "target" and S.target then return true end
  return false
end
-- SYNTHETIC unit state (player and target only)
function UnitIsPlayer(unit) return isPlayer(unit) end
function UnitIsDeadOrGhost(unit) if isPlayer(unit) then return S.dead end return false end
function UnitIsDead(unit) if isPlayer(unit) then return S.dead end return false end
function UnitCanAttack(a, b) return isPlayer(a) and isTarget(b) end
-- LITERAL: "normal" (also with no target)
function UnitClassification(unit)
  if isTarget(unit) and S.target.classification then return S.target.classification end
  return "normal"
end
-- Assumed by 0.2.0's design. LITERAL (Forever 2026-12-09): the player's is secret even out of
-- combat, in Zul'Farrak (probe 0.2.0 and two snapshots) and in Tanaris (a snapshot after
-- leaving), and 2 s into every pull. SYNTHETIC: Mock.setHealth(n) makes it plain out of
-- combat (the code path that can read it); a target's is secret in combat only.
function UnitHealth(unit)
  if isPlayer(unit) then
    if M.combat or S.health == nil then return P.newSecret("number", "UnitHealth") end
    return S.health
  end
  if isTarget(unit) then
    if M.combat then return P.newSecret("number", "UnitHealth") end
    return S.target.health or S.target.healthMax
  end
  return 0
end
-- ASSUMED
function UnitAffectingCombat(unit)
  if isPlayer(unit) then return M.combat end
  if isTarget(unit) then return M.combat end
  return false
end
-- ASSUMED. False during PLAYER_REGEN_DISABLED handlers, true after, like the client.
function InCombatLockdown() return S.lockdown end

-- LITERAL: out of combat no return values, even with a target (probe 0.1.2 had one).
-- LITERAL (Forever 2026-12-09, 2 s into 18 pulls in Zul'Farrak): in combat, with a target, five
-- plain values, e.g. true, 3, 100, 255, 1099 (the last went from 0 to 2601 between pulls).
-- Listed as assumed in the design doc; the removal (Mock.removeUnverified) returns nothing.
function UnitDetailedThreatSituation(unit, mob)
  if not (M.combat and isPlayer(unit) and isTarget(mob)) or P.udtsCombatRemoved then return end
  local spec = S.threatSpec
  if spec == nil then return true, 3, 100, 255, 1099 end
  if spec == "none" then return end
  if spec == "error" then error("UnitDetailedThreatSituation failed (Mock.setThreat)") end
  if spec == "secret" then
    return P.newSecret("boolean", "threat isTanking"), P.newSecret("number", "threat status"),
      P.newSecret("number", "threat scaled"), P.newSecret("number", "threat raw"), P.newSecret("number", "threat value")
  end
  return unpack(spec, 1, spec.n or 5)
end
-- SYNTHETIC (tests): what UnitDetailedThreatSituation returns in combat with a target.
-- nil = the literal default above; "none" = no return values; "error" = it raises;
-- "secret" = five hidden values; a table = its entries 1..(n or 5), e.g. { true, 3, 100, 255, 40 }.
function M.setThreat(spec) S.threatSpec = spec end
-- LITERAL: nil out of combat. SYNTHETIC: secret in combat with a target.
function UnitThreatSituation(unit, mob)
  if M.combat and isPlayer(unit) and (mob == nil or isTarget(mob)) and S.target then
    return P.newSecret("number", "UnitThreatSituation")
  end
  return nil
end
-- names LITERAL (probe 'Threat' search, l.243), behaviour SYNTHETIC
function GetThreatStatusColor(status)
  local c = ({ [0] = { 0.69, 0.69, 0.69 }, [1] = { 1, 1, 0.47 }, [2] = { 1, 0.6, 0 }, [3] = { 1, 0, 0 } })[status or 0]
  if not c then return nil end
  return c[1], c[2], c[3]
end
function IsThreatWarningEnabled() return false end
function ShowNumericThreat() return false end

-- ASSUMED: mounted while the Summon Warhorse aura is up (it is, in the probe's aura list).
function IsMounted()
  for _, a in ipairs(S.auraSlots) do
    if a and a.spellId == 1279399 then return true end
  end
  return false
end
-- ASSUMED, SYNTHETIC false
function IsResting() return S.resting end

-- LITERAL (probe 0.1.3 C_NamePlate.GetNamePlates() count = 0)
C_NamePlate = {}
function C_NamePlate.GetNamePlates() return {} end
function C_NamePlate.GetNamePlateForUnit() return nil end

-- 7.12 World, instance, logging --------------------------------------------------------------------
-- LITERAL: GetInstanceInfo() and IsInInstance() in the open world. SYNTHETIC: zone "Badlands",
-- uiMapID 1418, the Krol'dok Stronghold instance (Mock.setInstance).
S.world = { zone = "Badlands", subzone = "", mapID = 1418 }
S.instance = nil
function GetInstanceInfo()
  local i = S.instance
  if not i then return "Eastern Kingdoms", "none", 0, "", 0, 0, false, 0, 0, nil, false end
  return i.name, i.type, i.difficultyID, i.difficultyName, i.maxPlayers, 0, false, i.instanceID, 1, nil, false
end
-- Out of combat LITERAL (probe 0.1.3 l.249). In combat unknown: Mock.secretInstanceInCombat
-- (default false) makes both returns secret there, for the design's "if IsInInstance()
-- is secret" fallback.
M.secretInstanceInCombat = false
function IsInInstance()
  if M.combat and M.secretInstanceInCombat then
    return P.newSecret("boolean", "IsInInstance"), P.newSecret("string", "IsInInstance type")
  end
  local i = S.instance
  if not i then return false, "none" end
  return true, i.type
end
-- ASSUMED
function GetRealZoneText() if S.instance then return S.instance.name end return S.world.zone end
function GetZoneText() if S.instance then return S.instance.name end return S.world.zone end   -- SYNTHETIC
-- ASSUMED
function GetSubZoneText() if S.instance then return "" end return S.world.subzone end
-- ASSUMED
C_Map = {}
function C_Map.GetBestMapForUnit(unit)
  if not isPlayer(unit) then return nil end
  if S.instance then return S.instance.mapID end
  return S.world.mapID
end

-- LoggingCombat. LITERAL: reading works (false), setting the same state works (probe 0.1.3).
-- ASSUMED: setting a different state changes it. While Mock.loggingAllowed is false the
-- call is blocked instead: ADDON_ACTION_FORBIDDEN(addon, "LoggingCombat()") fires, nothing
-- is returned and the state stays. Every call is recorded in Mock.loggingCalls.
-- Not modelled: right after a reload on Forever (2026-12-09) the read didn't answer true while
-- the log file was being written; what it answered (nil, false or a hidden value) wasn't
-- kept. Tests that need an unusable answer override LoggingCombat in a prelude.
S.logging = false
M.loggingAllowed = true
function LoggingCombat(...)
  local n = select("#", ...)
  local arg = ...
  local rec = { nargs = n, arg = arg, before = S.logging }
  M.loggingCalls[#M.loggingCalls + 1] = rec
  if n == 0 or arg == nil then
    rec.result = S.logging
    return S.logging
  end
  local want = arg and true or false
  if want == S.logging then
    rec.result = S.logging
    return S.logging
  end
  if P.loggingSetRemoved then
    rec.result = S.logging
    rec.noop = true
    return S.logging
  end
  if not M.loggingAllowed then
    rec.forbidden = true
    P.forbid(M.addonName, "LoggingCombat()")
    return
  end
  S.logging = want
  rec.result = want
  return want
end
function LoggingChat() return false end   -- name LITERAL (probe 'Logging' search, l.245), behaviour SYNTHETIC

-- ASSUMED: GetCVar. Mock.cvars holds the values.
M.cvars = { advancedCombatLogging = "1" }
function GetCVar(name)
  local v = M.cvars[name]
  if v == nil then return nil end
  return P.tostring(v)
end

-- LITERAL key lists (probe 0.1.3); behaviour SYNTHETIC.
C_CombatLog = namespace({ "ApplyFilterSettings", "AreFilteredEventsEnabled", "ClearEntries", "DoesObjectMatchFilter",
  "GetEntryRetentionTime", "GetMessageLimit", "IsCombatLogRestricted", "RefilterEntries", "SetEntryRetentionTime",
  "SetFilteredEventsEnabled", "SetMessageLimit" })
function C_CombatLog.IsCombatLogRestricted() return false end
function C_CombatLog.GetEntryRetentionTime() return 300 end
function C_CombatLog.GetMessageLimit() return 300 end
function C_CombatLog.AreFilteredEventsEnabled() return false end
C_DamageMeter = namespace({ "GetAvailableCombatSessions", "GetCombatSessionFromID", "GetCombatSessionFromType",
  "GetCombatSessionSourceFromID", "GetCombatSessionSourceFromType", "GetSessionDurationSeconds",
  "IsDamageMeterAvailable", "ResetAllCombatSessions" })
function C_DamageMeter.IsDamageMeterAvailable() return false end
function C_DamageMeter.GetAvailableCombatSessions() return {} end
-- LITERAL (probe 0.2.0, Forever 2026-12-09): IsAddOnRestrictionActive and
-- GetAddOnRestrictionState raise without a type, with these messages. Which types exist is
-- not known (no Enum table for them in the mock). ASSUMED, given a type: restrictions are
-- active in combat (SYNTHETIC values). CheckAllowProtectedFunctions: ASSUMED.
C_RestrictedActions = namespace({ "CheckAllowProtectedFunctions", "GetAddOnRestrictionState",
  "IsAddOnRestrictionActive" })
function C_RestrictedActions.IsAddOnRestrictionActive(kind)
  if kind == nil then
    error("bad argument #1 to '?' (Usage: local active = C_RestrictedActions.IsAddOnRestrictionActive(type))", 0)
  end
  return M.combat
end
function C_RestrictedActions.GetAddOnRestrictionState(kind)
  if kind == nil then
    error("bad argument #1 to '?' (Usage: local state = C_RestrictedActions.GetAddOnRestrictionState(type))", 0)
  end
  if M.combat then return 2 end
  return 0
end
function C_RestrictedActions.CheckAllowProtectedFunctions() return not M.combat end

-- 7.13 Global functions the probe's name searches listed --------------------------------------------
-- LITERAL names (probe 0.1.3 "global functions matching ..."): they exist on the client.
-- The mock implements the ones the addon may call (above); the rest are stubs returning
-- nothing, so the probe's name searches find the same names here.
for _, name in ipairs({
  -- 'Talent'
  "AddSpecAndTalentTutorials", "AreTalentsLocked", "CheckTalentMasterDist", "ClearFailedPVPTalentIDs",
  "ClearFailedTalentIDs", "ConfirmTalentWipe", "ConfirmTalentWipeDialog_Show", "GarrisonTalentAlertFrame_SetUp",
  "GetFailedPVPTalentIDs", "GetFailedTalentIDs", "GetGarrisonTalentCostString", "GetInspectTalent",
  "GetMaxTalentTier", "GetNumUnspentPvpTalents", "GetPvpTalentInfoByID", "GetPvpTalentInfoBySpecialization",
  "GetPvpTalentLink", "GetTalentInfoByID", "GetTalentInfoBySpecialization", "GetTalentLink",
  "GetTalentMicroButton", "GetTalentTierInfo", "IsStarterTalentTutorialEnabled", "IsTalentTutorialEnabled",
  "LearnPvpTalent", "LearnPvpTalents", "LearnTalent", "LearnTalents", "OpenOrderHallTalentUI", "PickupPvpTalent",
  "PickupTalent", "RemovePvpTalent", "RemoveTalent", "TalentFrame_Clear", "TalentFrame_Load", "TalentFrame_Update",
  "TalentFrame_UpdateRowGlow", "TalentFrame_UpdateSpecInfoCache", "ToggleOrderHallTalentUI",
  -- 'Defense'
  "CharacterDefenseFrame_OnEnter", "PaperDollFrame_SetDefense",
  -- 'Expertise'
  "Expertise_OnEnter", "PaperDollFrame_ExpertiseOnEnter", "PaperDollFrame_SetExpertise",
  -- 'Threat'
  "CompactUnitFrame_IsOnThreatListWithPlayer", "UnitFrameThreatIndicator_Initialize",
  "UnitFrameThreatIndicator_OnEvent", "UnitFrame_UpdateThreatIndicator", "UnitThreatLeadSituation",
  "UnitThreatPercentageOfLead",
  -- 'CombatLog'
  "Blizzard_CombatLog_BitToBraceCode", "Blizzard_CombatLog_CreateActionMenu", "Blizzard_CombatLog_CreateFilterMenu",
  "Blizzard_CombatLog_CreateSpellMenu", "Blizzard_CombatLog_CreateUnitMenu", "Blizzard_CombatLog_DisableEvent",
  "Blizzard_CombatLog_EnableEvent", "Blizzard_CombatLog_FormattingMenu", "Blizzard_CombatLog_GenerateFullEventList",
  "Blizzard_CombatLog_GenerateFullFlagList", "Blizzard_CombatLog_HasEvent", "Blizzard_CombatLog_InitializeFilters",
  "Blizzard_CombatLog_MenuHelper", "Blizzard_CombatLog_MessageTypesMenu",
  "Blizzard_CombatLog_QuickButtonFrame_OnEvent", "Blizzard_CombatLog_QuickButtonFrame_OnLoad",
  "Blizzard_CombatLog_QuickButtonRightClick", "Blizzard_CombatLog_QuickButton_OnClick",
  "Blizzard_CombatLog_RefreshGlobalLinks", "Blizzard_CombatLog_SpellMenuClick", "Blizzard_CombatLog_UnitMenuClick",
  "Blizzard_CombatLog_Update_QuickButtons", "CombatLogClearEntries", "CombatLogGetRetentionTime",
  "CombatLogSetRetentionTime", "CombatLog_Color_ColorArrayByEventType", "CombatLog_Color_ColorArrayBySchool",
  "CombatLog_Color_ColorArrayByUnitType", "CombatLog_Color_ColorStringByEventType",
  "CombatLog_Color_ColorStringBySchool", "CombatLog_Color_ColorStringByUnitType", "CombatLog_Color_FloatToText",
  "CombatLog_Color_HighlightColorArray", "CombatLog_LoadUI", "CombatLog_Object_IsA",
  "CombatLog_String_DamageResultString", "CombatLog_String_GetIcon", "CombatLog_String_PowerType",
  "CombatLog_String_SchoolString", "CreateCombatLogContextMenu", "IsCombatLog",
  -- 'Logging' (LoggingCombat and LoggingChat above)
  "_EUI_AutoLogging_Check",
  -- 'Rating'
  "AddPvpRatingsToTable", "DisplayPvpRatingLink", "GetPvpRatingLink",
}) do
  _G[name] = function() end
end

-- 7.14 Tooltips: C_TooltipInfo and GameTooltip ------------------------------------------------------
-- C_TooltipInfo returns the lines without the ones another addon injects (LITERAL: 4 lines
-- for Holy Shield, 12 for slot 17 with an empty last line). GameTooltip shows the same lines
-- plus "SpellID"/"IconID" or "ItemID"/"IconID" (LITERAL: 6 and 14 lines), and the sell
-- price as text.
S.dataInstance = 1000
local function tipData(dtype, id, lines, extra)
  S.dataInstance = S.dataInstance + 1
  local out = { type = dtype, id = id, dataInstanceID = S.dataInstance, lines = {} }
  for i, l in ipairs(lines) do
    local lc = colorOf(l.lc)
    local rec = { type = l.t or 0, leftText = l.l or "", leftColor = CreateColor(lc[1], lc[2], lc[3], 1),
      wrapText = l.wrap or false }
    if l.r ~= nil then
      local rc = colorOf(l.rc)
      rec.rightText = l.r
      rec.rightColor = CreateColor(rc[1], rc[2], rc[3], 1)
    end
    if l.price then rec.price = l.price end
    out.lines[i] = rec
  end
  if extra then for k, v in pairs(extra) do out[k] = v end end
  return out
end
P.tipData = tipData

C_TooltipInfo = {}
-- LITERAL (4 lines for 20925)
function C_TooltipInfo.GetSpellByID(spellID)
  local sp = D.spells[spellID]
  if not sp then return nil end
  return tipData(1, sp.id, P.spellTipLines(sp))
end
-- LITERAL (4 lines for slot 49)
function C_TooltipInfo.GetSpellBookItem(slot, bank)
  local sp = slotSpell(slot, bank)
  if not sp then return nil end
  return tipData(1, sp.id, P.spellTipLines(sp))
end
-- LITERAL (slot 17: 12 lines, the last one empty)
function C_TooltipInfo.GetInventoryItem(unit, slot)
  local inst = equippedInst(unit, slot)
  if not inst then return nil end
  return tipData(0, inst.id, P.itemTipLines(inst, { mode = "data", slot = slot }), { hyperlink = P.instLink(inst) })
end
-- ASSUMED
function C_TooltipInfo.GetBagItem(bag, slot)
  local inst = bagInst(bag, slot)
  if not inst then return nil end
  return tipData(0, inst.id, P.itemTipLines(inst, { mode = "data" }), { hyperlink = P.instLink(inst) })
end
function P.hyperlinkLines(link, mode)
  if P.type(link) ~= "string" then return nil end
  local iid = P.smatch(link, "item:(%d+)")
  if iid then
    iid = P.tonumber(iid)
    if not D.items[iid] then return nil end
    local enchant = P.tonumber(P.smatch(link, "item:%d+:(%d+)") or "")
    return 0, iid, P.itemTipLines({ id = iid, enchant = enchant }, { mode = mode })
  end
  local sid = P.smatch(link, "spell:(%d+)")
  if sid then
    local sp = D.spells[P.tonumber(sid)]
    if not sp then return nil end
    return 1, sp.id, P.spellTipLines(sp)
  end
  return nil
end
-- ASSUMED
function C_TooltipInfo.GetHyperlink(link)
  local dtype, id, lines = P.hyperlinkLines(link, "data")
  if not dtype then return nil end
  return tipData(dtype, id, lines, { hyperlink = link })
end
-- ASSUMED
function C_TooltipInfo.GetUnitAura(unit, index, filter)
  local a = P.auraList(unit, filter)[index]
  if not a then return nil end
  return tipData(7, a.spellId, P.auraTipLines(a))
end
-- ASSUMED
function C_TooltipInfo.GetUnitBuffByAuraInstanceID(unit, auraInstanceID)
  local a = P.auraByInstance(unit, auraInstanceID)
  if not a or a.harmful then return nil end
  return tipData(7, a.spellId, P.auraTipLines(a))
end

-- GameTooltip objects. Set* needs an owner (SetOwner); Hide() drops the owner, like the
-- client, so a hidden tooltip without SetOwner stays empty. Lines are FontStrings named
-- <name>TextLeft<i> / <name>TextRight<i> (also fields TextLeft<i> / TextRight<i>).
function F.tipState(obj)
  local s = st(obj)
  if not s.tipLines then s.tipLines = {}; s.tipStrings = {} end
  return s
end
function F.tipEnsure(obj, i)
  local s = F.tipState(obj)
  local pair = s.tipStrings[i]
  if not pair then
    local n = s.name
    local left = F.new("FontString", n and (n .. "TextLeft" .. i) or nil, obj)
    local right = F.new("FontString", n and (n .. "TextRight" .. i) or nil, obj)
    st(left).shown = false
    st(right).shown = false
    rawset(obj, "TextLeft" .. i, left)
    rawset(obj, "TextRight" .. i, right)
    pair = { left, right }
    s.tipStrings[i] = pair
  end
  return pair
end
function F.tipRender(obj)
  local s = F.tipState(obj)
  local n = #s.tipLines
  for i, pair in ipairs(s.tipStrings) do
    if i > n then
      local ls, rs = st(pair[1]), st(pair[2])
      ls.text, ls.shown, rs.text, rs.shown = nil, false, nil, false
    end
  end
  for i, line in ipairs(s.tipLines) do
    local pair = F.tipEnsure(obj, i)
    local ls, rs = st(pair[1]), st(pair[2])
    local lc = colorOf(line.lc)
    ls.text, ls.shown, ls.color = line.l, true, { lc[1], lc[2], lc[3], 1 }
    if line.r ~= nil then
      local rc = colorOf(line.rc)
      rs.text, rs.shown, rs.color = line.r, true, { rc[1], rc[2], rc[3], 1 }
    else
      rs.text, rs.shown = nil, false
    end
  end
end
-- Fills the tooltip (only if it has an owner) and shows it. `inject` are the lines another
-- addon adds on the real client.
-- The client resolves "|4one:many;" when it draws a line: the Hearthstone's data line
-- "(1 |4Hr:Hr; Cooldown)" drew as "(1 Hr Cooldown)" (LITERAL, probe 0.2.0, Forever 2026-12-09).
-- The data lines (C_TooltipInfo) keep the code.
function F.drawText(t)
  if type(t) ~= "string" or not t:find("|4", 1, true) then return t end
  t = t:gsub("([%d%.,]*%d)(%s*)|4([^:;|]*):([^;|]*);", function(n, sp, one, many)
    return n .. sp .. (tonumber(n) == 1 and one or many)
  end)
  return (t:gsub("|4[^:;|]*:([^;|]*);", "%1"))
end
function F.tipFill(obj, lines, inject, info)
  local s = F.tipState(obj)
  s.tipLines, s.tipInfo = {}, nil
  if not s.owner then
    F.tipRender(obj)
    return false
  end
  for _, l in ipairs(lines or {}) do
    if l.t == 11 and l.l == "" and l.price then
      s.tipLines[#s.tipLines + 1] = { l = "Sell Price: " .. P.moneyText(l.price) }
    else
      local d = {}
      for k, v in pairs(l) do d[k] = v end
      d.l, d.r = F.drawText(d.l), F.drawText(d.r)
      s.tipLines[#s.tipLines + 1] = d
    end
  end
  for _, l in ipairs(inject or {}) do s.tipLines[#s.tipLines + 1] = l end
  s.tipInfo = info
  if not s.shown then s.shown = true end
  F.tipRender(obj)
  return true
end
local function injectIDs(kind, id, icon)
  return { { l = kind, r = P.tostring(id), lc = D.colors.white, rc = D.colors.white },
    { l = "IconID", r = P.tostring(icon), lc = D.colors.white, rc = D.colors.white } }
end

-- GameTooltip methods: retail behaviour (SYNTHETIC); the lines they fill are LITERAL where the
-- probe printed them (spell 20925, slots 16 and 17) and SYNTHETIC otherwise.
function GT:SetOwner(owner, anchor)
  local s = F.tipState(self)
  s.owner, s.anchor = owner, anchor
  s.tipLines, s.tipInfo = {}, nil
  F.tipRender(self)
end
function GT:GetOwner() return F.tipState(self).owner end
function GT:IsOwned(f) return F.tipState(self).owner == f end
function GT:ClearLines()
  local s = F.tipState(self)
  s.tipLines, s.tipInfo = {}, nil
  F.tipRender(self)
end
function GT:NumLines() return #F.tipState(self).tipLines end
function GT:AddLine(text, r, g, b)
  local s = F.tipState(self)
  s.tipLines[#s.tipLines + 1] = { l = text, lc = { r or 1, g or 0.82, b or 0 } }
  F.tipRender(self)
end
function GT:AddDoubleLine(left, right, lr, lg, lb, rr, rg, rb)
  local s = F.tipState(self)
  s.tipLines[#s.tipLines + 1] = { l = left, r = right, lc = { lr or 1, lg or 0.82, lb or 0 },
    rc = { rr or 1, rg or 0.82, rb or 0 } }
  F.tipRender(self)
end
function GT:SetText(text, r, g, b)
  local s = F.tipState(self)
  s.tipLines = { { l = text, lc = { r or 1, g or 1, b or 1 } } }
  F.tipRender(self)
end
-- LITERAL: SetSpellBookItem(49, Player bank) -> 6 lines. A bank argument other than
-- Enum.SpellBookSpellBank.Player/Pet gives 0 lines and no error (probe 0.1.2 got 0 lines
-- with a wrong argument).
function GT:SetSpellBookItem(slot, bank)
  local sp = slotSpell(slot, bank)
  if not sp then F.tipFill(self, {}); return end
  F.tipFill(self, P.spellTipLines(sp), injectIDs("SpellID", sp.id, sp.icon), { spell = sp.id })
end
-- LITERAL: 6 lines for 20925
function GT:SetSpellByID(spellID)
  local sp = D.spells[spellID]
  if not sp then F.tipFill(self, {}); return end
  F.tipFill(self, P.spellTipLines(sp), injectIDs("SpellID", sp.id, sp.icon), { spell = sp.id })
end
-- LITERAL: 14 lines for slots 16 and 17
function GT:SetInventoryItem(unit, slot)
  local inst = equippedInst(unit, slot)
  if not inst then F.tipFill(self, {}); return false, false, 0 end
  local item = D.items[inst.id]
  local inject = (not S.uncached[inst.id]) and injectIDs("ItemID", inst.id, item.icon) or nil
  F.tipFill(self, P.itemTipLines(inst, { mode = "game", slot = slot }), inject, { item = inst.id, link = P.instLink(inst) })
  return true, false, 0
end
-- ASSUMED
function GT:SetBagItem(bag, slot)
  local inst = bagInst(bag, slot)
  if not inst then F.tipFill(self, {}); return false, 0 end
  local item = D.items[inst.id]
  local inject = (not S.uncached[inst.id]) and injectIDs("ItemID", inst.id, item.icon) or nil
  F.tipFill(self, P.itemTipLines(inst, { mode = "game" }), inject, { item = inst.id, link = P.instLink(inst) })
  return false, 0
end
-- ASSUMED
function GT:SetUnitAura(unit, index, filter)
  local a = P.auraList(unit, filter)[index]
  if not a then F.tipFill(self, {}); return end
  F.tipFill(self, P.auraTipLines(a), injectIDs("SpellID", a.spellId, a.icon), { spell = a.spellId })
end
function GT:SetHyperlink(link)
  local dtype, id, lines = P.hyperlinkLines(link, "game")
  if not dtype then F.tipFill(self, {}); return end
  local inject
  if dtype == 0 then inject = injectIDs("ItemID", id, D.items[id].icon) else inject = injectIDs("SpellID", id, D.spells[id].icon) end
  F.tipFill(self, lines, inject, dtype == 0 and { item = id, link = link } or { spell = id })
end
function GT:GetItem()
  local info = F.tipState(self).tipInfo
  if info and info.item then return D.items[info.item].name, info.link, info.item end
  return nil
end
function GT:GetSpell()
  local info = F.tipState(self).tipInfo
  if info and info.spell then return D.spells[info.spell] and D.spells[info.spell].name, info.spell end
  return nil
end
function GT:GetRegions()
  local s = F.tipState(self)
  local out = {}
  for _, pair in ipairs(s.tipStrings) do out[#out + 1] = pair[1]; out[#out + 1] = pair[2] end
  return unpack(out)
end

-- the client's own tooltip
GameTooltip = CreateFrame("GameTooltip", "GameTooltip", UIParent, "GameTooltipTemplate")
st(GameTooltip).shown = false

-- 7.15 Odds and ends (SYNTHETIC standard client functions) ------------------------------------------
function GetLocale() return "enUS" end
function PlaySound() end
SOUNDKIT = setmetatable({}, { __index = function() return 0 end })
function IsShiftKeyDown() return false end
function IsControlKeyDown() return false end
function IsAltKeyDown() return false end
function ReloadUI() M.reloadRequested = true end
M.addonMeta = {}   -- harness fills it from the .toc
-- SYNTHETIC (retail API): metadata from the addon's .toc, filled by the harness.
C_AddOns = {}
function C_AddOns.GetAddOnMetadata(addon, field)
  local meta = M.addonMeta[addon]
  return meta and meta[field]
end
function C_AddOns.IsAddOnLoaded(addon) return M.addonMeta[addon] ~= nil end

-------------------------------------------------------------------------------
-- 8. Mock controls (what the tests do to the simulated world)
-------------------------------------------------------------------------------
local function resolveItem(def, who)
  if P.type(def) == "number" then
    if not D.items[def] then error(who .. ": unknown item " .. def, 3) end
    return def
  end
  if P.type(def) == "table" then
    if def.name and not D.items[def.id] then defItem(def) end
    if not D.items[def.id] then error(who .. ": unknown item " .. P.tostring(def.id), 3) end
    return def.id
  end
  error(who .. ": item must be an item ID or a definition table", 3)
end

-- Combat. PLAYER_REGEN_DISABLED runs with InCombatLockdown() still false (like the
-- client); lockdown starts right after it.
M.combat = false
function M.enterCombat()
  if M.combat then return end
  M.combat = true
  P.dispatch("PLAYER_REGEN_DISABLED")
  S.lockdown = true
end
function M.leaveCombat()
  if not M.combat then return end
  M.combat = false
  S.lockdown = false
  P.dispatch("PLAYER_REGEN_ENABLED")
end
function M.inCombat() return M.combat end

-- Target: { name, level, guid, classification, health, healthMax }
function M.setTarget(t)
  t = t or {}
  S.target = {
    name = t.name or "Shadowforge Warrior", level = t.level or 41,
    guid = t.guid or "Creature-0-3657-0-2229222-2734-F46CCDB5F0",   -- format LITERAL (probe 0.1.2)
    classification = t.classification or "normal", health = t.health, healthMax = t.healthMax or 2800,
  }
  P.dispatch("PLAYER_TARGET_CHANGED")
end
function M.clearTarget()
  S.target = nil
  P.dispatch("PLAYER_TARGET_CHANGED")
end

-- Instances: Mock.setInstance(def) / Mock.leaveInstance() fire PLAYER_ENTERING_WORLD(false,
-- false) and then ZONE_CHANGED_NEW_AREA, like zoning through a loading screen.
function M.setInstance(def)
  def = def or {}
  S.instance = {
    name = def.name or "Krol'dok Stronghold", type = def.type or "party", difficultyID = def.difficultyID or 1,
    difficultyName = def.difficultyName or "Normal", maxPlayers = def.maxPlayers or 5,
    instanceID = def.instanceID or 2820, mapID = def.mapID or 2821,
  }
  P.dispatch("PLAYER_ENTERING_WORLD", false, false)
  P.dispatch("ZONE_CHANGED_NEW_AREA")
end
function M.leaveInstance()
  S.instance = nil
  P.dispatch("PLAYER_ENTERING_WORLD", false, false)
  P.dispatch("ZONE_CHANGED_NEW_AREA")
end
function M.setZone(zone, subzone, mapID)
  S.world.zone = zone or S.world.zone
  S.world.subzone = subzone or ""
  S.world.mapID = mapID or S.world.mapID
  if not S.instance then P.dispatch("ZONE_CHANGED_NEW_AREA") end
end

-- Combat logging switched by something other than the addon (e.g. /combatlog).
function M.setLogging(v) S.logging = v and true or false end
function M.isLogging() return S.logging end

-- Spell cooldown: start (GetTime() value, default now) and duration in seconds.
function M.setCooldown(spellID, start, duration)
  if not duration or duration <= 0 then
    S.cooldowns[spellID] = nil
  else
    S.cooldowns[spellID] = { start = start or GetTime(), duration = duration }
  end
  P.dispatch("SPELL_UPDATE_COOLDOWN")
end

function M.setDurability(slot, cur, max)
  local d = S.durability[slot]
  if not d and not max then error("Mock.setDurability: slot " .. P.tostring(slot) .. " has no durability", 2) end
  S.durability[slot] = { cur, max or d[2] }
  P.dispatch("UPDATE_INVENTORY_DURABILITY")
end

-- Uncached item: info functions return nil until it has been requested and 1 s has passed.
-- flag false: cached again at once; "never": every request is ignored (see P.requestItem).
function M.setUncached(itemID, flag)
  if flag == false then
    S.uncached[itemID] = nil
  elseif flag == "never" then
    S.uncached[itemID] = "never"
  elseif flag == nil or flag == true then
    S.uncached[itemID] = true
  else
    error("Mock.setUncached(itemID[, false | \"never\"])", 2)
  end
  S.loading[itemID] = nil
end

-- Equip (itemDef = item ID or a definition table; nil empties the slot). Fires
-- PLAYER_EQUIPMENT_CHANGED(slot, isEmpty) and UNIT_INVENTORY_CHANGED("player").
function M.equip(slot, itemDef, enchant)
  local inst
  if itemDef ~= nil then
    inst = { id = resolveItem(itemDef, "Mock.equip"), enchant = enchant, context = 11 }
  end
  P.equipInstance(slot, inst)
  P.dispatch("PLAYER_EQUIPMENT_CHANGED", slot, inst == nil)
  P.dispatch("UNIT_INVENTORY_CHANGED", "player")
end

-- Cosmetic and temporary state of an equipped item (SYNTHETIC controls; each fires
-- UNIT_INVENTORY_CHANGED("player")):
--   Mock.setTransmog(slot, appearanceName or nil)   "Transmogrified to:" + name lines
--   Mock.setEquipmentSet(slot, setName or nil)       "Equipment Sets: <name>" line
--   Mock.setTempEnchant(slot, name or nil, seconds)  "<name> (<n> min)" line, counts down
local function equippedInst(slot, who)
  local inst = S.equipped[slot]
  if not inst then error(who .. ": slot " .. P.tostring(slot) .. " is empty", 3) end
  return inst
end
function M.setTransmog(slot, name)
  equippedInst(slot, "Mock.setTransmog").transmog = name
  P.dispatch("UNIT_INVENTORY_CHANGED", "player")
end
function M.setEquipmentSet(slot, name)
  equippedInst(slot, "Mock.setEquipmentSet").equipSet = name
  P.dispatch("UNIT_INVENTORY_CHANGED", "player")
end
function M.setTempEnchant(slot, name, seconds)
  local inst = equippedInst(slot, "Mock.setTempEnchant")
  if name == nil then
    inst.tempEnchant = nil
  else
    inst.tempEnchant = { name = name, expires = GetTime() + (seconds or 1800) }
  end
  P.dispatch("UNIT_INVENTORY_CHANGED", "player")
end

-- Put an item stack in a bag slot (nil empties it). Fires BAG_UPDATE(bag), BAG_UPDATE_DELAYED.
function M.setBagItem(bag, slot, itemDef, count)
  local b = S.bags[bag]
  if not b then error("Mock.setBagItem: no bag " .. P.tostring(bag), 2) end
  if itemDef == nil then
    b.items[slot] = nil
  else
    b.items[slot] = { id = resolveItem(itemDef, "Mock.setBagItem"), count = count or 1 }
  end
  P.dispatch("BAG_UPDATE", bag)
  P.dispatch("BAG_UPDATE_DELAYED")
end

function M.openBank()
  S.bankOpen = true
  P.dispatch("BANKFRAME_OPENED")
end
function M.closeBank()
  S.bankOpen = false
  if F.KNOWN_EVENTS.BANKFRAME_CLOSED then P.dispatch("BANKFRAME_CLOSED") end
end

-- Auras: def = { spellId, name, icon, duration, src ("player" default; false = no source),
-- harmful, stacks, dispelName, desc }. Fire UNIT_AURA("player", updateInfo).
function M.addAura(def)
  local src = def.src
  if src == nil then src = "player" elseif src == false then src = nil end
  local a = { spellId = def.spellId or def.spellID, name = def.name, icon = def.icon or 136243,
    duration = def.duration or 0, applied = def.applied or GetTime(), src = src, harmful = def.harmful,
    stacks = def.stacks, dispelName = def.dispelName, desc = def.desc, id = S.nextAuraId }
  S.nextAuraId = S.nextAuraId + 1
  S.auraSlots[#S.auraSlots + 1] = a
  P.dispatch("UNIT_AURA", "player", { isFullUpdate = false, addedAuras = { P.auraRecord(a) } })
  return a.id
end
function M.removeAura(spellId)
  for i, a in ipairs(S.auraSlots) do
    if a and a.spellId == spellId then
      P.tremove(S.auraSlots, i)
      P.dispatch("UNIT_AURA", "player", { isFullUpdate = false, removedAuraInstanceIDs = { a.id } })
      return true
    end
  end
  return false
end
-- Inserts a nil hole at `index` (the aura there and later ones move up by one).
function M.auraHole(index)
  P.tinsert(S.auraSlots, index, false)
end

-- Talents: node ID or name. Fires TRAIT_CONFIG_UPDATED(configID).
function M.setTalentRank(node, rank)
  local n = P.type(node) == "number" and D.nodes[node] or nil
  if not n then
    for _, id in ipairs(D.nodeOrder) do
      if D.nodes[id].name == node then n = D.nodes[id] end
    end
  end
  if not n then error("Mock.setTalentRank: unknown node " .. P.tostring(node), 2) end
  n.rank = rank
  P.dispatch("TRAIT_CONFIG_UPDATED", D.configID)
end
function M.setTalentsReady(v) S.talentsReady = v and true or false end

-- Learn a spell: def = { id, name, rank, icon, cost, cast (ms), cd (ms), range, desc, passive };
-- added at the end of tab `tab` (default 3, Protection). Fires LEARNED_SPELL_IN_SKILL_LINE
-- and SPELLS_CHANGED.
function M.learnSpell(def, tab)
  tab = tab or 3
  defSpell(def.id, def.name, def.rank or "", def.icon or 136243, def.cost or 0, def.cast or 0, def.cd or 0,
    def.range or 0, def.desc or "", { passive = def.passive })
  local list = D.tabs[tab].spells
  list[#list + 1] = def.id
  P.rebuildSpellbook()
  P.dispatch("LEARNED_SPELL_IN_SKILL_LINE", def.id, tab, false)
  P.dispatch("SPELLS_CHANGED")
end

function M.setLevel(n) S.level = n end
function M.levelUp()
  local old = S.level
  S.level = old + 1
  P.dispatch("PLAYER_LEVEL_UP", S.level, 0, 0, 1, 0, 0, 0, 0, 0)
  P.dispatch("PLAYER_LEVEL_CHANGED", old, S.level)
end
function M.die()
  S.dead = true
  P.dispatch("PLAYER_DEAD")
  if M.combat then M.leaveCombat() end
end
function M.revive()
  S.dead = false
  P.dispatch("PLAYER_ALIVE")
end
function M.setHealth(v) S.health = v end
function M.setResting(v) S.resting = v and true or false end
function M.logout() P.dispatch("PLAYER_LOGOUT") end

-- Loading (used by the harness).
-- Runs an addon file like the client: chunk name "@<Addon>/<file>", called with
-- (addonName, namespace). Returns true, or false and the error with a traceback.
function M.loadChunk(src, chunkName, addonName, ns)
  local f, err = P.loadstring(src, chunkName)
  if not f then return false, P.tostring(err) end
  local prev = M.loadingAddon
  M.loadingAddon = addonName
  local ok, e = P.xpcall(function() return f(addonName, ns) end, function(m)
    return P.secretizeMsg(P.tostring(m)) .. "\n" .. (P.traceback and P.traceback("", 2) or "")
  end)
  M.loadingAddon = prev
  if not ok then return false, e end
  return true
end
-- Runs a SavedVariables file (plain assignments to globals).
function M.runSavedVariables(src, chunkName)
  local f, err = P.loadstring(src, chunkName or "@SavedVariables")
  if not f then return false, P.tostring(err) end
  local ok, e = P.pcall(f)
  if not ok then return false, P.tostring(e) end
  return true
end

-------------------------------------------------------------------------------
-- 9. Assumed APIs (design doc "Assumed" list) and missing globals
-------------------------------------------------------------------------------
-- Mock.UNVERIFIED has one entry for each thing 0.2.0's design assumed (docs/addon-design.md,
-- "API inventory and provenance"), and nothing else. 0.2.0 confirmed most of them on Forever
-- (2026-12-09: the doc's "Confirmed by 0.2.0"); they stay here so the fallbacks keep being
-- tested. The mock provides all of them (SYNTHETIC behaviour unless marked LITERAL). Mock.removeUnverified() takes them away, so the addon can be tested against
-- a client where none of them works:
--   * not in the probe at all: the global or field becomes nil, the GameTooltip method
--     disappears, the event becomes unknown, the string constant becomes nil;
--   * shown to EXIST by the probe but never called (UnitDefenseSkill: probe 0.1.3 l.241;
--     GetExpertisePercent l.242; GetNumUnspentTalents l.102; C_SpecializationInfo.
--     GetSpecializationInfo l.92; C_Traits.GetTraitDescription, GetGroupDisplayInfoByTreeID,
--     ConfigHasStagedChanges l.93; C_RestrictedActions.* l.236): the name stays, so the
--     probe's key dumps and name searches print the same, but every call raises an error;
--   * behaviours: C_Timer callbacks never fire (C_Timer.After and NewTicker still exist,
--     l.258-259; the mock's own item-load timer still runs), LoggingCombat(true/false)
--     leaves the state unchanged, UnitDetailedThreatSituation returns nothing in combat too.
-- Mock.removeUnverified({ name, ... }) removes all but the named entries.
M.UNVERIFIED = {}
P.removers = {}
do
  local function unverified(name, remover)
    M.UNVERIFIED[#M.UNVERIFIED + 1] = name
    P.removers[name] = remover
  end
  local function nilGlobal(...)
    local names = { ... }
    return function() for _, n in ipairs(names) do _G[n] = nil end end
  end
  local function nilField(tname, key) return function() local t = _G[tname]; if t then t[key] = nil end end end
  local function nilMethod(key) return function() GT[key] = nil; F.removed[key] = true end end
  local function failing(label)
    return function() error(label .. "(): assumed API made to fail by Mock.removeUnverified()", 2) end
  end
  local function failGlobal(name) return function() _G[name] = failing(name) end end
  local function failField(tname, key)
    return function() local t = _G[tname]; if t then t[key] = failing(tname .. "." .. key) end end
  end

  unverified("C_Timer.After callback firing", function()
    P.timerCallbacksRemoved = true
    for _, r in ipairs(M.TM.list) do if r.kind ~= "internal" then r.cancelled = true end end
  end)
  unverified("UnitDefenseSkill", failGlobal("UnitDefenseSkill"))
  unverified("GetExpertisePercent", failGlobal("GetExpertisePercent"))
  unverified("GetNumUnspentTalents", failGlobal("GetNumUnspentTalents"))
  unverified("C_Traits.GetTraitDescription", failField("C_Traits", "GetTraitDescription"))
  unverified("C_Traits.GetGroupDisplayInfoByTreeID", failField("C_Traits", "GetGroupDisplayInfoByTreeID"))
  unverified("C_Traits.ConfigHasStagedChanges", failField("C_Traits", "ConfigHasStagedChanges"))
  unverified("C_SpecializationInfo.GetSpecializationInfo", failField("C_SpecializationInfo", "GetSpecializationInfo"))
  unverified("ITEM_ENCHANT_TIME_LEFT_*", nilGlobal("ITEM_ENCHANT_TIME_LEFT_DAYS", "ITEM_ENCHANT_TIME_LEFT_HOURS",
    "ITEM_ENCHANT_TIME_LEFT_MIN", "ITEM_ENCHANT_TIME_LEFT_SEC"))
  unverified("TRANSMOGRIFIED_HEADER", nilGlobal("TRANSMOGRIFIED_HEADER"))
  unverified("GetSpellBaseCooldown", nilGlobal("GetSpellBaseCooldown"))
  unverified("C_TooltipInfo.GetUnitBuffByAuraInstanceID", nilField("C_TooltipInfo", "GetUnitBuffByAuraInstanceID"))
  unverified("C_TooltipInfo.GetUnitAura", nilField("C_TooltipInfo", "GetUnitAura"))
  unverified("C_TooltipInfo.GetBagItem", nilField("C_TooltipInfo", "GetBagItem"))
  unverified("C_TooltipInfo.GetHyperlink", nilField("C_TooltipInfo", "GetHyperlink"))
  unverified("GameTooltip:SetUnitAura", nilMethod("SetUnitAura"))
  unverified("GameTooltip:SetBagItem", nilMethod("SetBagItem"))
  unverified("C_Item.IsEquippableItem", nilField("C_Item", "IsEquippableItem"))
  unverified("C_Item.RequestLoadItemDataByID", nilField("C_Item", "RequestLoadItemDataByID"))
  unverified("GetInventoryItemDurability", nilGlobal("GetInventoryItemDurability"))
  unverified("UnitHealth", nilGlobal("UnitHealth"))
  unverified("IsMounted", nilGlobal("IsMounted"))
  unverified("IsResting", nilGlobal("IsResting"))
  unverified("GetRealZoneText", nilGlobal("GetRealZoneText"))
  unverified("GetSubZoneText", nilGlobal("GetSubZoneText"))
  unverified("C_Map.GetBestMapForUnit", nilField("C_Map", "GetBestMapForUnit"))
  unverified("UnitRace", nilGlobal("UnitRace"))
  unverified("UnitFactionGroup", nilGlobal("UnitFactionGroup"))
  unverified("GetRealmName", nilGlobal("GetRealmName"))
  -- LoggingCombat itself is confirmed (read, same-state set: probe 0.1.3 l.237-238); a set
  -- to the other state becomes a no-op that returns the unchanged state.
  unverified("LoggingCombat(true/false) changing state", function() P.loggingSetRemoved = true end)
  unverified("GetCVar", nilGlobal("GetCVar"))
  unverified("InCombatLockdown", nilGlobal("InCombatLockdown"))
  unverified("UnitAffectingCombat", nilGlobal("UnitAffectingCombat"))
  unverified("StaticPopupDialogs", nilGlobal("StaticPopupDialogs"))
  unverified("StaticPopup_Show", nilGlobal("StaticPopup_Show"))
  -- Out of combat the client returned nothing (LITERAL, probe 0.1.2 l.192, 0.1.3 l.254);
  -- with this removed it returns nothing in combat too.
  unverified("UnitDetailedThreatSituation in combat", function() P.udtsCombatRemoved = true end)
  unverified("C_RestrictedActions.CheckAllowProtectedFunctions",
    failField("C_RestrictedActions", "CheckAllowProtectedFunctions"))
  unverified("C_RestrictedActions.GetAddOnRestrictionState", failField("C_RestrictedActions", "GetAddOnRestrictionState"))
  unverified("C_RestrictedActions.IsAddOnRestrictionActive", failField("C_RestrictedActions", "IsAddOnRestrictionActive"))
  unverified("event BANKFRAME_CLOSED", function() F.KNOWN_EVENTS.BANKFRAME_CLOSED = nil end)
end

M.unverifiedRemoved = false
M.unverifiedKept = {}
function M.removeUnverified(keep)
  if M.unverifiedRemoved then error("Mock.removeUnverified: already called", 2) end
  local skip = {}
  if keep ~= nil then
    for _, name in ipairs(keep) do
      if not P.removers[name] then error("Mock.removeUnverified: '" .. P.tostring(name) .. "' is not in Mock.UNVERIFIED", 2) end
      skip[name] = true
      M.unverifiedKept[#M.unverifiedKept + 1] = name
    end
  end
  for _, name in ipairs(M.UNVERIFIED) do
    if not skip[name] then P.removers[name]() end
  end
  M.unverifiedRemoved = true
end

-- LITERAL: everything probe 0.1.2/0.1.3 printed as MISSING (or nil) is nil here.
M.MISSING = { "UnitDefense", "GetSpellInfo", "GetItemInfo", "GetItemStats", "GetDetailedItemLevelInfo", "UnitAura",
  "UnitBuff", "GetContainerNumSlots", "GetContainerItemInfo", "GetNumSpellTabs", "GetSpellTabInfo",
  "GetSpellBookItemName", "GetSpellBookItemInfo", "GetSpellSubtext", "GetSpellPowerCost", "GetSpellCooldown",
  "GetSpellDescription", "GetSpellLink", "GetNumTalentTabs", "GetTalentInfo", "UnitCharacterPoints",
  "CombatLogGetCurrentEventInfo", "BANK_CONTAINER", "NUM_BANKBAGSLOTS" }
for _, name in ipairs(M.MISSING) do _G[name] = nil end

return Mock
