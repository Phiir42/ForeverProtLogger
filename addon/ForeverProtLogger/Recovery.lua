-- ForeverProtLogger: what happens between pulls (drinking, eating, moving, the healer's drinking, mana thresholds).
-- The .toc loads it after Pulls.lua. The module tables and DB come from ForeverProtLogger.lua (ns.core).
--
-- The Forever combat log writes no Drink or Food aura and no drink mana for anyone, and the client hides the
-- player's current mana and health from addons even out of combat (UnitPower, UnitPowerPercent and UnitHealth are
-- secret; probe 0.1.3). What the client does show out of combat, and this file records per gap:
--   * helpful auras with their spell IDs, start (expirationTime - duration), length and first effect value, for the
--     player and the party: the Drink and Food auras, when they begin and end, and why they ended where that shows
--     (combat, moving, ran out);
--   * PLAYER_STARTED_MOVING and PLAYER_STOPPED_MOVING, so the gap splits into moving and standing time;
--   * C_Spell.IsSpellUsable's "not enough mana" answer for one spell at each distinct mana cost in the spellbook:
--     the highest cost the player can pay is a lower bound on current mana, and the time it changes is a measured
--     crossing of that cost (the ladder);
--   * the times of the player's power updates while drinking, which time the drink's ticks.
-- The combat log adds the mana readings around each gap. pipeline/recovery.py joins the two.
--
-- A gap opens when a pull ends and closes when the next begins (why = "pull"), after MAX_GAP_S ("cap"), at a
-- loading screen, /reload or logout ("left"), or at death ("dead"). The record is the ended pull's `recovery` field;
-- an "open" record is one the session ended without closing. All times are seconds after the pull ended.
local _, ns = ...
local C = ns.core
local U, API, Ev, Pulls, Snap = C.U, C.API, C.Ev, C.Pulls, C.Snap
local DB
C.onDB(function(db) DB = db end)

local Rec = {}
C.Recovery = Rec

-- Seconds a gap is recorded at most. A judgement: the gaps between pulls had a median of 19 s and an upper quartile
-- of 39 s over 32 runs (parser validation, 21 December 2026); ten minutes covers a long rest and stops recording a
-- break away from the game.
Rec.MAX_GAP_S = 600
-- Storage bounds per gap, judgements: a gap of a minute has a few movement changes and one or two drinks.
Rec.MAX_MOVES = 80
Rec.MAX_EPISODES = 24
Rec.MAX_TICKS = 120
Rec.MAX_STEPS = 120
Rec.MAX_LADDER = 48
-- Gaps between two full checks of the ladder's order, a judgement: a check costs one IsSpellUsable call a rung.
Rec.CHECK_EVERY = 20
-- A drink that ends within this many seconds of its full length ran out, and one that ends within this long of a
-- movement start was ended by moving. A judgement: one frame at 10 frames a second plus the event's own delay.
Rec.EDGE_S = 0.3

Rec.gap = nil           -- the open gap's working state
Rec.kinds = {}          -- spell ID -> recovery kind, or false (this session)
Rec.ladder = nil        -- { costs = {...}, ids = {...} } for this session's spellbook

local function num(x)
    if type(x) ~= "number" then return "?" end
    local s = string.format("%.2f", x)
    s = (s:gsub("0+$", ""))
    s = (s:gsub("%.$", ""))
    if s == "-0" then s = "0" end
    return s
end
Rec.num = num

local function plainNumber(v)
    if U.isSecret(v) or type(v) ~= "number" then return nil end
    return v
end

local function plainText(v)
    if U.isSecret(v) or type(v) ~= "string" then return nil end
    return v
end

-- ---- What counts as recovery ----------------------------------------------------------------------------------
-- By the aura's name first (the English client's names, seen in DB.buff_info: Drink 1135, Food 1127 and 1129,
-- Well Fed 1249521), then by the spell's description for drinks and food with other names.
Rec.NAMES = { Drink = "drink", Food = "food", Refreshment = "both", ["Food & Drink"] = "both", ["Well Fed"] = "fed",
              Cannibalize = "cannibalize", Innervate = "innervate" }

function Rec.classify(name, desc)
    if name and Rec.NAMES[name] then return Rec.NAMES[name] end
    if not desc then return false end
    local d = desc:lower()
    local seated = d:find("seated", 1, true) ~= nil
    local drink = d:find("mana", 1, true) and (seated or d:find("drink", 1, true))
    local food = d:find("health", 1, true) and (seated or d:find("eat", 1, true))
    if drink and food then return "both" end
    if drink then return "drink" end
    if food then return "food" end
    return false
end

function Rec.kindOf(id, name)
    local k = Rec.kinds[id]
    if k ~= nil then return k end
    name = name or plainText(U.get("C_Spell.GetSpellName", id))
    local desc = plainText(U.get("C_Spell.GetSpellDescription", id))
    k = Rec.classify(name, desc)
    Rec.kinds[id] = k
    return k
end

-- ---- Mana ladder ----------------------------------------------------------------------------------------------
-- One spell per distinct mana cost from the spellbook (every rank is its own slot). Built out of combat, once per
-- session and again after SPELLS_CHANGED or a level up; costs carry the current modifiers.
function Rec.buildLadder()
    local byCost = {}
    local ok, whole = pcall(Snap.eachSpellSlot, function(what, _, sp)
        if what ~= "slot" or type(sp) ~= "table" then return end
        local id = plainNumber(sp.spellID)
        if not id or U.truthy(sp.passive) then return end
        local costs = Snap.spellCost(id)
        if type(costs) ~= "table" then return end
        for _, c in ipairs(costs) do
            local cost = plainNumber(c.cost)
            if (c.type == 0 or c.name == "MANA") and cost and cost > 0 and not byCost[cost] then byCost[cost] = id end
        end
    end)
    local costs = {}
    for cost in pairs(byCost) do costs[#costs + 1] = cost end
    table.sort(costs)
    -- Keep the cheapest and spread the rest evenly when there are more than the cap.
    if #costs > Rec.MAX_LADDER then
        local kept = {}
        for i = 1, Rec.MAX_LADDER do kept[i] = costs[math.floor(1 + (i - 1) * (#costs - 1) / (Rec.MAX_LADDER - 1))] end
        costs = kept
    end
    local ids, text = {}, {}
    for i, cost in ipairs(costs) do ids[i], text[i] = byCost[cost], num(cost) end
    Rec.ladder = { costs = costs, ids = ids, whole = ok and whole or false, text = table.concat(text, " ") }
    return Rec.ladder
end

-- C_Spell.IsSpellUsable's second answer for ladder rung i: true (short of mana), false (enough), nil (hidden or
-- unreadable). The first answer also covers range, cooldown and target, so only the mana answer is used.
local function shortOf(i, reads)
    local fn = C_Spell and C_Spell.IsSpellUsable
    if type(fn) ~= "function" then return nil end
    local ok, _, short = pcall(fn, Rec.ladder.ids[i])
    if not ok or U.isSecret(short) or type(short) ~= "boolean" then
        if reads then reads.ladder_hidden = reads.ladder_hidden + 1 end
        return nil
    end
    return short
end

-- The number of ladder rungs the player can pay for (0: not even the cheapest), or nil when unreadable. Paying is
-- monotone in cost, so a binary search reads about log2(rungs) spells.
function Rec.rung(reads)
    local L = Rec.ladder
    if not L or #L.costs == 0 then return nil end
    local lo, hi = 0, #L.costs
    while lo < hi do
        local mid = math.floor((lo + hi + 1) / 2)
        local short = shortOf(mid, reads)
        if short == nil then return nil end
        if short then hi = mid - 1 else lo = mid end
    end
    return lo
end

-- Every rung read once: whether the answers are monotone in cost (the binary search's assumption) and the rung.
function Rec.checkLadder(reads)
    local L = Rec.ladder
    if not L or #L.costs == 0 then return nil end
    local top, bad, seenShort = 0, 0, false
    for i = 1, #L.costs do
        local short = shortOf(i, reads)
        if short == nil then return nil end
        if short then seenShort = true
        else
            if seenShort then bad = bad + 1 end
            top = i
        end
    end
    reads.ladder_checked, reads.ladder_bad = reads.ladder_checked + 1, reads.ladder_bad + bad
    return top
end

-- ---- Aura scans -----------------------------------------------------------------------------------------------
-- The recovery auras on a unit: { key = { id, start, dur, pts } } (key: aura instance, else spell ID), or nil when
-- the unit's auras are unreadable. Reads are counted under aura_* for you and party_* for the party.
function Rec.scanUnit(unit, now, reads)
    local plain, hidden = "aura_plain", "aura_hidden"
    if unit ~= "player" then plain, hidden = "party_plain", "party_hidden" end
    local found = {}
    for i = 1, 40 do
        local ok, a = pcall(API.GetAura, unit, i, "HELPFUL")
        if not ok or U.isSecret(a) then reads[hidden] = reads[hidden] + 1; return nil end
        if type(a) ~= "table" then break end
        local id = a.spellID
        if id == nil then id = a.spellId end
        if U.isSecret(id) then reads[hidden] = reads[hidden] + 1; return nil end
        if type(id) == "number" then
            local kind = Rec.kindOf(id, plainText(a.name))
            if kind then
                local dur, exp = plainNumber(a.duration), plainNumber(a.expirationTime)
                local start = (dur and exp and dur > 0) and (exp - dur) or nil
                local pts = type(a.points) == "table" and not U.isSecret(a.points) and plainNumber(a.points[1]) or nil
                local inst = plainNumber(a.auraInstanceID)
                found[inst or id] = { id = id, start = start, dur = dur, pts = pts, kind = kind, index = i, inst = inst,
                                      name = plainText(a.name) }
            end
        end
    end
    reads[plain] = reads[plain] + 1
    return found
end

-- Adds the time since the last change of moving state to its total; counted apart from the stored changes, which
-- stop at MAX_MOVES. The time before the first change is unknown when IsPlayerMoving was unreadable at the open.
local function settle(g, t)
    if g.moving == true then g.moving_s = g.moving_s + (t - g.moveSince)
    elseif g.moving == false then g.still_s = g.still_s + (t - g.moveSince) end
    g.moveSince = t
end

local function movedAt(g, t)
    return g.moving or (g.lastMoveStart and t - g.lastMoveStart <= Rec.EDGE_S)
end

-- Ends an episode at gap time t; `why` is given when the gap itself closed.
local function closeEpisode(g, ep, t, why)
    ep.stop = t
    if why then ep.how = why
    elseif ep.dur and ep.start and t >= ep.start + ep.dur - Rec.EDGE_S then ep.how = "finished"
    elseif ep.member == 0 and movedAt(g, t) then ep.how = "moved"
    else ep.how = "stopped" end
end

-- Compares a scan with the unit's open episodes: new auras open one, missing ones close.
function Rec.update(g, member, found, t)
    local open = g.open[member]
    if not open then open = {}; g.open[member] = open end
    for key, ep in pairs(open) do
        if not found[key] then
            closeEpisode(g, ep, t)
            open[key] = nil
        end
    end
    for key, a in pairs(found) do
        if not open[key] and #g.episodes < Rec.MAX_EPISODES then
            local ep = { member = member, id = a.id, kind = a.kind, dur = a.dur, pts = a.pts,
                         start = a.start and (a.start - g.base) or t, seen = t }
            open[key] = ep
            g.episodes[#g.episodes + 1] = ep
            if member == 0 and DB and type(DB.buff_info) == "table" and DB.buff_info[a.id] == nil then
                local ok, err = pcall(Pulls.learnBuffs, { [a.id] = { index = a.index, instance = a.inst, name = a.name } })
                if not ok then U.error("recovery buff info", err) end
            end
        elseif not open[key] then
            g.reads.episodes_capped = true
        end
    end
end

local function drinkingNow(g)
    for _, ep in pairs(g.open[0]) do
        if ep.kind == "drink" or ep.kind == "both" then return true end
    end
    return false
end

-- ---- The gap --------------------------------------------------------------------------------------------------
local powerFrame

local function step(g, t)
    if Rec.ladder ~= g.ladder then return end   -- rungs of another spellbook's ladder would not match the saved one
    local r = Rec.rung(g.reads)
    if r == nil or r == g.rung then return end
    g.rung = r
    if #g.steps < Rec.MAX_STEPS then g.steps[#g.steps + 1] = num(t) .. " " .. r else g.reads.steps_capped = true end
end

local function scanPlayer(g, t)
    local found = Rec.scanUnit("player", GetTime(), g.reads)
    if found then Rec.update(g, 0, found, t) end
end

local function partyMembers(g)
    local list, index = {}, {}
    for i = 1, 4 do
        local unit = "party" .. i
        if U.get("UnitExists", unit) == true then
            local guid = plainText(U.get("UnitGUID", unit))
            local role = plainText(U.get("UnitGroupRolesAssigned", unit))
            local okC, _, c = U.pcallRaw("UnitClass", unit)
            local class = okC and plainText(c[2]) or nil
            local max = plainNumber(U.get("UnitPowerMax", unit, 0))
            list[#list + 1] = { unit = unit, guid = guid or "?", role = role or "?", class = class or "?", max = max }
            index[unit] = #list
            g.open[#list] = g.open[#list] or {}
        end
    end
    g.party, g.partyIndex = list, index
end

function Rec.open(p)
    if Rec.gap then Rec.close("pull") end
    if not (p and DB) then return end
    local now = GetTime()
    local rec = { v = 1, why = "open" }
    p.recovery = rec
    local g = { pull = p, rec = rec, base = now, open = { [0] = {} }, episodes = {}, moves = {}, ticks = {},
                steps = {}, power_events = 0,
                reads = { aura_plain = 0, aura_hidden = 0, party_plain = 0, party_hidden = 0, ladder_hidden = 0, ladder_checked = 0, ladder_bad = 0,
                          move_events = 0 } }
    Rec.gap = g
    local moving = U.get("IsPlayerMoving")
    if U.isSecret(moving) or type(moving) ~= "boolean" then moving = nil end
    g.moving, g.movingAtOpen = moving, moving
    g.moveSince, g.moving_s, g.still_s = 0, 0, 0
    if not Rec.ladder then pcall(Rec.buildLadder) end
    -- Every rung is read at the first gap after a ladder is built and every CHECK_EVERY gaps after it, to test the
    -- binary search's assumption that paying is monotone in cost; the other gaps search.
    Rec.gaps = (Rec.gaps or 0) + 1
    if Rec.ladder and (Rec.ladder.checked == nil or Rec.gaps - Rec.ladder.checked >= Rec.CHECK_EVERY) then
        Rec.ladder.checked = Rec.gaps
        g.rung = Rec.checkLadder(g.reads)
    else
        g.rung = Rec.rung(g.reads)
    end
    g.rungAtOpen = g.rung
    g.ladder = Rec.ladder        -- the ladder the steps count rungs of; a spellbook change in the gap clears Rec.ladder
    if g.rung then g.steps[1] = "0 " .. g.rung end
    partyMembers(g)
    scanPlayer(g, 0)
    for unit, m in pairs(g.partyIndex) do
        local found = Rec.scanUnit(unit, now, g.reads)
        if found then Rec.update(g, m, found, 0) end
    end
    if powerFrame then pcall(powerFrame.RegisterUnitEvent, powerFrame, "UNIT_POWER_FREQUENT", "player") end
    -- The timer holds a number, not the gap, so a closed gap is freed at once rather than after MAX_GAP_S.
    Rec.generation = (Rec.generation or 0) + 1
    g.generation = Rec.generation
    local token = Rec.generation
    U.after(Rec.MAX_GAP_S, function()
        if Rec.gap and Rec.gap.generation == token then Rec.close("cap") end
    end, "recovery cap")
end

-- why: "pull", "cap", "left" or "dead".
function Rec.close(why)
    local g = Rec.gap
    if not g then return end
    Rec.gap = nil
    if powerFrame then pcall(powerFrame.UnregisterEvent, powerFrame, "UNIT_POWER_FREQUENT") end
    local t = GetTime() - g.base
    step(g, t)        -- at a pull's start the answers may be hidden (counted in reads); the last one stands
    for _, open in pairs(g.open) do
        for key, ep in pairs(open) do closeEpisode(g, ep, t, why == "pull" and "combat" or why); open[key] = nil end
    end
    local rec = g.rec
    rec.why, rec.ended = why, U.round(t, 2)
    -- Moving time: the open's state is unknown when IsPlayerMoving was unreadable; the first event settles it.
    settle(g, t)
    rec.moving_s, rec.still_s = U.round(g.moving_s, 2), U.round(g.still_s, 2)
    rec.moving_at_open = g.movingAtOpen
    local mv = {}
    for i, m in ipairs(g.moves) do mv[i] = num(m.t) .. (m.on and " 1" or " 0") end
    rec.moves = table.concat(mv, ";")
    local eps = {}
    for i, ep in ipairs(g.episodes) do
        eps[i] = table.concat({ ep.member, ep.id, ep.kind, num(ep.start), ep.dur and num(ep.dur) or "?", num(ep.stop),
                                ep.how or "?", ep.pts and num(ep.pts) or "?" }, " ")
    end
    rec.auras = table.concat(eps, ";")
    rec.ticks = table.concat(g.ticks, " ")
    rec.power_events = g.power_events
    if g.ladder and #g.ladder.costs > 0 then rec.ladder = g.ladder.text end
    rec.mana = table.concat(g.steps, ";")
    local party = {}
    for i, m in ipairs(g.party or {}) do
        party[i] = table.concat({ m.guid, m.role, m.class, m.max and num(m.max) or "?" }, " ")
    end
    rec.party = table.concat(party, ";")
    rec.reads = g.reads
end

-- ---- Events ---------------------------------------------------------------------------------------------------
local function moved(on)
    local g = Rec.gap
    if not g then return end
    local t = GetTime() - g.base
    g.reads.move_events = g.reads.move_events + 1
    if on then g.lastMoveStart = t end
    if g.moving == on then return end
    settle(g, t)
    g.moving = on
    if #g.moves < Rec.MAX_MOVES then g.moves[#g.moves + 1] = { t = t, on = on } else g.reads.moves_capped = true end
end

Ev.on("PLAYER_STARTED_MOVING", function() moved(true) end)
Ev.on("PLAYER_STOPPED_MOVING", function() moved(false) end)

-- Pulls.lua's handlers run first (it loads first): the pull is stored before its gap opens.
Ev.on("PLAYER_REGEN_ENABLED", function()
    local p = DB and DB.pulls and DB.pulls[#DB.pulls]
    if p and Pulls.lastStopUp == GetTime() then Rec.open(p) end
end)
Ev.on("PLAYER_REGEN_DISABLED", function() Rec.close("pull") end)
Ev.on("PLAYER_DEAD", function() Rec.close("dead") end)
Ev.on("PLAYER_LEAVING_WORLD", function() Rec.close("left") end)
Ev.on("SPELLS_CHANGED", function() Rec.ladder = nil end)
Ev.on("PLAYER_LEVEL_UP", function() Rec.ladder = nil end)

-- Aura changes are scanned at the next frame, timed at the first event since the last scan.
local pending = {}
Ev.on("UNIT_AURA", function(_, unit)
    local g = Rec.gap
    if not g or U.isSecret(unit) or type(unit) ~= "string" then return end
    local member = unit == "player" and 0 or (g.partyIndex and g.partyIndex[unit])
    if not member or pending[unit] then return end
    pending[unit] = GetTime() - g.base
    U.after(0, function()
        local t = pending[unit]
        pending[unit] = nil
        if Rec.gap ~= g then return end
        if member == 0 then
            scanPlayer(g, t)
        else
            -- Another player in the slot is not this member: close the member's episodes and stop following the slot.
            local m = g.party[member]
            local now = plainText(U.get("UnitGUID", unit))
            if m.guid ~= "?" and now ~= m.guid then
                for key, ep in pairs(g.open[member] or {}) do closeEpisode(g, ep, t, "left"); g.open[member][key] = nil end
                g.partyIndex[unit] = nil
                g.reads.party_changed = (g.reads.party_changed or 0) + 1
                return
            end
            local found = Rec.scanUnit(unit, GetTime(), g.reads)
            if found then Rec.update(g, member, found, t) end
        end
    end, "recovery auras")
end)

if type(CreateFrame) == "function" then
    powerFrame = CreateFrame("Frame")
    powerFrame:SetScript("OnEvent", function(_, _, unit)
        local g = Rec.gap
        if not g or U.isSecret(unit) or unit ~= "player" then return end
        local ok, err = pcall(function()
            local t = GetTime() - g.base
            g.power_events = g.power_events + 1
            if drinkingNow(g) then
                if #g.ticks < Rec.MAX_TICKS then g.ticks[#g.ticks + 1] = num(t) else g.reads.ticks_capped = true end
            end
            step(g, t)
        end)
        if not ok then U.error("recovery power", err) end
    end)
end
