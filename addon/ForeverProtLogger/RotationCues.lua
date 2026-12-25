-- Which recommendations were on screen, and when, in each pull. Nothing is shown. The PC compares the times with the
-- combat log to see whether a cue is followed.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
--
-- FPLRotationDB.cues holds one row per pull in two lists, "dungeon" and "world", so that outdoor play doesn't push the
-- dungeon pulls out. A row's `cues` maps each cue to the times it was on, "from to;from to", in seconds from the start of
-- the pull (negative: before it). Cue names:
--   "next <spell>"  the panel's big icon        "pair <spell>"  the ability beside it, after the plus sign
--   "note <kind>"   a line under the list       "button <name>" a button cue that the addon shows itself
--   "plate loose enemy"  the mark over the nameplate of the one enemy that attacks a party member. The marks at the
--                   left of nameplates aren't recorded: the client draws them and the addon never learns which show.
--   "stun caster"  Hammer of Justice, while an enemy in reach casts (StunCue.lua). "stun your target" is on while your
--                   target is one of them, "plate stun caster" while a nameplate carries the blue mark.
--   "armed <name>"  a cue that the client colours from health or mana the addon can't read. It was ready to show; the
--                   log's health or mana at that time says whether it was visible.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local C = {}
R.cues = C

-- Three dungeon runs of December 2026 held 117 pulls, so this keeps about four runs.
C.KEEP = { dungeon = 160, world = 30 }
C.BEFORE = 60            -- seconds kept before the pull: two seal durations, a judgement
C.SPANS = 60             -- times kept per cue between two pull ends, the newest: a bound on the row, a judgement

local since, spans = {}, {}          -- cue -> when it came on; cue -> { from, to, from, to, ... } since the last pull

-- Reports whether the cue `key` is on now. The same answer again costs one table read, so callers don't track changes.
function R.cue(key, on)
    local from = since[key]
    if on then
        if not from then since[key] = GetTime() end
        return
    end
    if not from then return end
    since[key] = nil
    local list = spans[key]
    if not list then list = {}; spans[key] = list end
    if #list >= 2 * C.SPANS then table.remove(list, 1); table.remove(list, 1) end
    list[#list + 1], list[#list + 2] = from, GetTime()
end

-- "next Judgement" and so on, joined once per spell.
local function named(kind)
    return setmetatable({}, { __index = function(t, name)
        local key = kind .. " " .. name
        t[name] = key
        return key
    end })
end
local NEXT, PAIR, ARMED = named("next"), named("pair"), named("armed")
local nextKey, pairKey, costlyKey
local NONE = {}

-- What the styled panel shows after a refresh; nil when it is hidden.
function C.panel(st)
    local view = st and R.view
    local key = view and view.action and NEXT[view.action] or nil
    if key ~= nextKey then
        if nextKey then R.cue(nextKey, false) end
        if key then R.cue(key, true) end
        nextKey = key
    end
    key = view and st.pair and PAIR[st.pair] or nil
    if key ~= pairKey then
        if pairKey then R.cue(pairKey, false) end
        if key then R.cue(key, true) end
        pairKey = key
    end
    -- A note counts only while the panel has room for it.
    local noted = view and view.noted or NONE
    R.cue("note not on you", noted.taunt)
    R.cue("note rebuff", noted.rebuff)
    R.cue("note seal before a pull", noted.seals)
    R.cue("note trinket", noted.trinket)
    R.cue("note aura", noted.aura)
    R.cue("armed Holy Shield cover", view and view.survivalShare)
    local armed = view and view.costlyShare and ARMED[st.costly] or nil
    if armed ~= costlyKey then
        if costlyKey then R.cue(costlyKey, false) end
        if armed then R.cue(armed, true) end
        costlyKey = armed
    end
    -- A worn item is gold only while the panel shows no other cast off the global cooldown.
    if R.itemCues then R.itemCues.companion(key ~= nil) end
    if R.targetMark then R.targetMark.update(view and st or nil) end
end

local function tenth(x) return math.floor(x * 10 + 0.5) / 10 end

-- The cue's times within the pull and the seconds before it, as text, or nil when it wasn't on.
local function timesOf(list, open, began, now)
    local out, first = {}, began - C.BEFORE
    for i = 1, #list, 2 do
        if list[i + 1] > first then
            out[#out + 1] = tenth(math.max(list[i], first) - began) .. " " .. tenth(list[i + 1] - began)
        end
    end
    if open then out[#out + 1] = tenth(math.max(open, first) - began) .. " " .. tenth(now - began) end
    return #out > 0 and table.concat(out, ";") or nil
end

-- Adds the pull's row; R.endPull calls it with the pull it ended.
function C.endPull(p, db, snapshot)
    local now, cues = GetTime(), {}
    for key, list in pairs(spans) do cues[key] = timesOf(list, since[key], p.began, now) end
    for key, from in pairs(since) do
        if not spans[key] then cues[key] = timesOf(NONE, from, p.began, now) end
        since[key] = now                  -- the next pull's row starts here
    end
    for key in pairs(spans) do spans[key] = nil end
    local core = ns.core or NONE
    if type(db.cues) ~= "table" then db.cues = {} end
    local kind = p.instance and "dungeon" or "world"
    if type(db.cues[kind]) ~= "table" then db.cues[kind] = {} end
    local rows = db.cues[kind]
    rows[#rows + 1] = { start = p.start, seconds = tenth(now - p.began), attackers = p.peak or p.attackers, boss = p.boss,
        snapshot = snapshot, version = core.VERSION, build = core.BUILD, seal = p.sealUp or "none", cues = cues,
        holders = p.holders }
    while #rows > C.KEEP[kind] do table.remove(rows, 1) end
end
