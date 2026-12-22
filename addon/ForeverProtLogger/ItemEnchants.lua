-- Enchant lines in the item tooltips. Scores compare items without their enchants (Chris, 2026-12-16); the PC
-- scores each enchant on its own per profile (FPLGearScores.profiles[i].enchants, keyed by the enchant ID of an item
-- link as a string or, for an enchant read without one, its name; FPLGearScores.enchants holds each one's name and slots).
-- ItemScores.lua calls worn() under a worn item's value and candidate() under a candidate's rows.
local _, ns = ...
local E = ns.itemEstimate
local plain = E.plain
local NOTE = "Scores compare the items without enchants. An enchant line is its value on its own; enchant the new"
    .. " item to keep it."
local ALTERNATIVES = 3      -- catalogue enchants listed for a slot with Shift

-- The enchant field of an item link as the table's key (a string), or nil for none.
local function enchantOf(link)
    if not plain(link, "string") then return nil end
    local id = tonumber((link:match("item:%-?%d+:(%d*)")))
    if id and id > 0 then return tostring(id) end
end

local function finite(v)
    v = tonumber(v)
    if v and v == v and v > -math.huge and v < math.huge then return v end
end

-- One enchant's value in profile i, or nil.
local function value(cache, i, key)
    local p = cache.profiles[i]
    local row = key ~= nil and type(p) == "table" and type(p.enchants) == "table" and p.enchants[key]
    return type(row) == "table" and finite(row.value) or nil
end

local function nameOf(cache, key)
    local info = type(cache.enchants) == "table" and cache.enchants[key]
    if type(info) == "table" and type(info.name) == "string" then return info.name end
    return type(key) == "string" and key or "enchant"
end

-- lo, hi of f(i) over the profiles where it has a value.
local function span(cache, f)
    local lo, hi
    for i = 1, #cache.profiles do
        local v = f(i)
        if v then lo, hi = math.min(lo or v, v), math.max(hi or v, v) end
    end
    return lo, hi
end

-- The key of the enchant on an item: from its link, else (built) from the table's record of the item it was built with
-- in the slot. nil for no enchant and for an empty slot.
local function enchantKey(cache, slot, link, built)
    local id = enchantOf(link)
    if id or not built then return id end
    local record = cache.equipped[slot]
    return type(record) == "table" and record.enchant or nil
end

local function addRange(tooltip, label, lo, hi, signed, rangeText, unsure)
    local text, color = rangeText(lo, hi, signed, unsure)
    if not signed then color = { 1, 1, 1 } end
    tooltip:AddDoubleLine(label, text, 0.75, 0.75, 0.75, color[1], color[2], color[3])
end

-- The enchant of the item the table was built with in a slot, and its value; with Shift, the best catalogue enchants for
-- the slot, as the change from it.
local function worn(tooltip, cache, slot, shift, rangeText)
    if type(cache.enchants) ~= "table" then return end    -- a table built before enchants were scored apart
    -- the slot can hold another item now: a ring or trinket moved to its pair slot is still worn
    local _, now, link = E.wornSlot(slot)
    local built = cache.equipped[slot]
    local key = enchantKey(cache, slot, type(built) == "table" and now == built.key and link or nil, true)
    if key ~= nil then
        local lo, hi = span(cache, function(i) return value(cache, i, key) end)
        if lo then addRange(tooltip, "  Enchant: " .. nameOf(cache, key), lo, hi, false, rangeText)
        else tooltip:AddDoubleLine("  Enchant: " .. nameOf(cache, key), "not scored", 0.75, 0.75, 0.75, 0.6, 0.6, 0.6) end
    end
    if not shift then return end
    local options = {}
    for other, info in pairs(cache.enchants) do
        local fits = false
        for _, s in ipairs(type(info) == "table" and type(info.slots) == "table" and info.slots or {}) do
            if s == slot then fits = true end
        end
        if fits and other ~= key then
            local lo, hi = span(cache, function(i)
                local v = value(cache, i, other)
                return v and v - (value(cache, i, key) or 0)
            end)
            if lo then options[#options + 1] = { key = other, lo = lo, hi = hi } end
        end
    end
    table.sort(options, function(a, b) return a.lo + a.hi > b.lo + b.hi end)
    if not options[1] then return end
    tooltip:AddLine(key ~= nil and "Other enchants, change from yours" or "Enchants for this slot", 1, 0.82, 0)
    for n = 1, math.min(ALTERNATIVES, #options) do
        local o = options[n]
        addRange(tooltip, "  " .. nameOf(cache, o.key), o.lo, o.hi, true, rangeText)
    end
end

-- A candidate's enchant lines: each worn enchant left out of its rows, the candidate's own enchant, and with that the
-- total as enchanted (a row plus its enchant less the one on the item it compares with). rows[i] is ItemCompare.lua's
-- row per profile: built and link say which item it compares with, and unsure that it isn't the one worn now. Profiles
-- can compare different slots (rings, trinkets). Returns the note for the Shift details, or nil when no item in the
-- comparison has an enchant.
local function candidate(tooltip, cache, link, rows, rangeText)
    if type(cache.enchants) ~= "table" then return nil end
    local own, mine, order, unsure = enchantOf(link), {}, {}, false
    for i = 1, #cache.profiles do
        local key = rows[i] and enchantKey(cache, rows[i].slot, rows[i].link, rows[i].built)
        unsure = unsure or (rows[i] and rows[i].unsure) or false
        if key ~= nil then
            mine[i] = key
            if not order[key] then order[#order + 1], order[key] = key, true end
        end
    end
    if own == nil and not order[1] then return nil end
    for _, key in ipairs(order) do
        local lo, hi = span(cache, function(i) return mine[i] == key and value(cache, i, key) or nil end)
        if lo then addRange(tooltip, "  Your enchant: " .. nameOf(cache, key), lo, hi, false, rangeText) end
    end
    if own ~= nil then
        local lo, hi = span(cache, function(i) return rows[i] and value(cache, i, own) end)
        if lo then
            addRange(tooltip, "  Its enchant: " .. nameOf(cache, own), lo, hi, true, rangeText)
            lo, hi = span(cache, function(i)
                local v = rows[i] and value(cache, i, own)
                return v and rows[i].delta + v - (value(cache, i, mine[i]) or 0)
            end)
            addRange(tooltip, "  As enchanted", lo, hi, true, rangeText, unsure)
        else
            tooltip:AddDoubleLine("  Its enchant", "not scored", 0.75, 0.75, 0.75, 0.6, 0.6, 0.6)
        end
    end
    return NOTE
end

ns.itemEnchants = { worn = worn, candidate = candidate, enchantOf = enchantOf }
