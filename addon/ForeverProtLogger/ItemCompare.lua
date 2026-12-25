-- Compares a scored item with the gear worn now. The score table compares with the gear worn when the PC built it;
-- this file moves those comparisons to the worn gear, and says when it can't. ItemScores.lua draws the rows and
-- ItemVerdicts.lua asks whether a Wear or Sell line still holds. Shared through ns.itemCompare.
local _, ns = ...
local E = ns.itemEstimate
local plain, read, approximate, unpackEntry = E.plain, E.read, E.approximate, E.unpackEntry
local readSlot = E.wornSlot
-- The table keeps one slot per candidate and pull size: the one it scores best in.
local PAIRED = { [11] = 12, [12] = 11, [13] = 14, [14] = 13 }
local SLOT_NAMES = { "head", "neck", "shoulder", nil, "chest", "waist", "legs", "feet", "wrist", "hands",
    "ring", "ring", "trinket", "trinket", "back", "main hand", "off hand", "ranged" }

-- Two margins of one comparison, taken as independent; nil when either is unknown.
local function addMargins(a, b)
    a, b = tonumber(a), tonumber(b)
    if a and b then return math.sqrt(a * a + b * b) end
end

local function finite(v)
    v = tonumber(v)
    if v and v == v and v > -math.huge and v < math.huge then return v end
end

-- Whether an answer of E.wornSlot means the item of a table key (nil: an empty slot): true, false, or nil when the client
-- doesn't say. An unreadable item with another item ID is another item, and one with any ID isn't an empty slot.
local function holds(wanted, state, key, id)
    if state ~= "unread" then return key == wanted end
    if id and id ~= (wanted and tonumber(wanted:match("^item:(%d+)"))) then return false end
end

-- Whether a worn slot holds what the table was built with: true, false, or nil when the client doesn't say. Two rings or
-- trinkets that changed places, or one moved to the empty slot, are the same gear, so each slot counts as unchanged.
-- Then the slot's state, key, link and item ID from E.wornSlot (after such a move, those of its pair slot, which has
-- what was in this one).
local function sameAsBuilt(cache, slot)
    local function builtKey(of)
        local built = cache.equipped[of]
        return type(built) == "table" and built.key or nil
    end
    local state, key, link, id = readSlot(slot)
    local mine, pair = builtKey(slot), PAIRED[slot]
    local same = holds(mine, state, key, id)
    if same == false and pair then
        local pairState, pairKey, pairLink, pairID = readSlot(pair)
        local here, there = holds(builtKey(pair), state, key, id), holds(mine, pairState, pairKey, pairID)
        if here and there then return true, pairState, pairKey, pairLink end
        if here ~= false and there ~= false then return nil, "unread" end      -- they may have changed places
    end
    return same, state, key, link, id
end

-- Whether the item the table was built with in a slot is worn now, there or (a ring or trinket) in its pair slot:
-- true, false, or nil when one of those slots can't be read.
local function stillWorn(key, builtSlot)
    local unknown = false
    local slot = builtSlot
    repeat
        local state, now, _, id = readSlot(slot)
        if now == key then return true end
        if state == "unread" and (not id or id == tonumber(key:match("^item:(%d+)"))) then unknown = true end
        slot = PAIRED[slot]
    until not slot or slot == builtSlot
    if unknown then return nil end
    return false
end

-- An item's row for one slot and pull size: a ring or trinket has one for each of its two slots, the better one under
-- scores and the other one under other.
local function rowIn(item, i, slot)
    local row = type(item.scores) == "table" and item.scores[i]
    if type(row) == "table" and row.slot == slot then return row end
    row = type(item.other) == "table" and item.other[i]
    if type(row) == "table" and row.slot == slot then return row end
end

-- The row of the other ring or trinket the table was built with, in this slot instead: the difference of the two items'
-- own values. nil when the key is another item, or one of the two has no value.
local function movedRow(cache, slot, key, i)
    local moved, here = cache.equipped[PAIRED[slot]], cache.equipped[slot]
    if type(moved) ~= "table" or moved.key ~= key or type(here) ~= "table" then return nil end
    local a, b = type(moved.scores) == "table" and moved.scores[i], type(here.scores) == "table" and here.scores[i]
    local va, vb = type(a) == "table" and finite(a.value), type(b) == "table" and finite(b.value)
    if not va or not vb then return nil end
    return { delta = va - vb, survival = tonumber(a.survival) and tonumber(b.survival) and a.survival - b.survival or nil,
        margin = addMargins(a.margin, b.margin), slot = slot }
end

-- The item the table was built with, taken off since: a candidate whose rows are zero against itself, so
-- comparisonRows rebases them onto the item worn now (Chris, 2026-12-16: Dusty Mail Boots in the bags showed their
-- old worn value after he put on Gnomish Water Sinking Device).
local function takenOff(cache, slot)
    local built, pair = cache.equipped[slot], PAIRED[slot]
    local scores, other = {}, pair and {} or nil
    for i = 1, #cache.profiles do
        local row = type(built.scores) == "table" and built.scores[i]
        scores[i] = { delta = 0, survival = type(row) == "table" and tonumber(row.survival) and 0 or nil,
            slot = slot }
        if pair then other[i] = movedRow(cache, pair, built.key, i) end
    end
    return { name = built.name, scores = scores, other = other }
end

-- An item from the PC's item list (config/candidates, build_item_scores.py --candidates), scored by Wowhead id like a
-- bag item. Only for a variant without a random suffix: a suffix changes the stats.
local function catalogItem(cache, key)
    if type(cache.catalog) ~= "table" or type(key) ~= "string" then return nil end
    local id, suffix = key:match("^item:(%d+):[^:]*:[^:]*:[^:]*:[^:]*:[^:]*:([^:]*)")
    if not id or (suffix ~= "0" and suffix ~= "") then return nil end
    local entry = cache.catalog[tonumber(id)]
    entry = type(entry) == "table" and unpackEntry(cache, entry)
    if type(entry) == "table" and type(entry.scores) == "table" then return entry end
end

-- The stats estimate of the item worn now in a slot, against the item the table was built with there, for a worn
-- item the table never scored (a quest reward or drop equipped since the build). Kept per score table and item
-- variant; a failed read is not kept, because item info may still be loading.
local wornEstimates = setmetatable({}, { __mode = "k" })
local function wornEstimate(cache, slot, key)
    local known = wornEstimates[cache]
    if not known then
        known = {}
        wornEstimates[cache] = known
    end
    local id = key .. "@" .. slot
    if known[id] then return known[id] end
    local _, now, link = readSlot(slot)
    local data = C_TooltipInfo and read(C_TooltipInfo.GetInventoryItem, "player", slot)
    if now ~= key or not plain(data, "table") then return nil end
    local scores, _, warnings, _, twoHand = approximate(link, data, cache, slot)
    if type(scores) ~= "table" or twoHand then return nil end
    local name = C_Item and read(C_Item.GetItemInfo, link)
    known[id] = { scores = scores, warnings = warnings,
        name = plain(name, "string") and name or link:match("%[(.-)%]") or "worn item" }
    return known[id]
end

-- Scenario adjustments of two rows added by label (b's times sign), in first-seen order. Only rows rebased onto
-- the item worn now come here, so the tables are built on hover and only while the score table is out of date.
local function combine(a, b, sign)
    local adjust, order, list = {}, {}, {}
    for pass, set in ipairs({ a, b }) do
        for _, sc in ipairs(type(set) == "table" and set or {}) do
            local v = type(sc) == "table" and type(sc.label) == "string" and tonumber(sc.value)
            if v then
                if not adjust[sc.label] then order[#order + 1] = sc.label end
                adjust[sc.label] = (adjust[sc.label] or 0) + (pass == 1 and v or sign * v)
            end
        end
    end
    for n, label in ipairs(order) do list[n] = { label = label, value = adjust[label] } end
    return list
end

-- One amber line for rows that don't compare with the gear worn now: slot when its item can't be read (false when
-- several can't), name the item they compare with ("" for several).
local function comparedWith(slot, name)
    local base = name == "" and "gear worn when the scores were built" or name == "empty slot"
        and "an empty slot, as when the scores were built" or name .. ", worn when the scores were built"
    if slot == nil then return (name == "" and "Some rows compare with " or "Compared with ") .. base .. "." end
    return (slot and "Your " .. SLOT_NAMES[slot] .. " item" or "Some worn gear") .. " can't be read right now: "
        .. (name == "" and "some rows compare with " or "compared with ") .. base .. "."
end

-- The scores always show; with Shift held, also what they rest on. Each row's delta is against the item the table was
-- built with. When another item is worn in that slot now and the table scored it too, both deltas share that base, so
-- their difference compares with the item worn now. A row that can't be moved to the item worn now (its slot can't be
-- read, or nothing prices the item) keeps the table's comparison, is marked unsure and is drawn without the upgrade
-- colors. The item worn in the slot itself keeps its colors: its row compares it with the item it replaced.
-- Returns the rows, whether they share one name and slot, that name, the amber line and the worn item's estimate.
local function comparisonRows(cache, key, scores, twoHand)
    local rows, firstName, firstSlot, sameName, wornGuess = {}, nil, nil, true, nil
    local oldName, unreadSlot
    local function keep(name, slot, state)
        oldName = oldName and oldName ~= name and "" or name
        if state == "unread" then
            if unreadSlot == nil then unreadSlot = slot elseif unreadSlot ~= slot then unreadSlot = false end
        end
    end
    local handsUnsure = false
    if twoHand then
        for slot = 16, 17 do
            local same, state, now = sameAsBuilt(cache, slot)
            if now == key then break end      -- the two-hander worn now, against the hands it replaced
            if not same then
                handsUnsure = true
                keep("both hand items", slot, state)
            end
        end
    end
    for i = 1, #cache.profiles do
        local row = scores[i]
        if row and type(row.delta) == "number" and row.delta == row.delta
            and row.delta > -math.huge and row.delta < math.huge then
            local built = not twoHand and cache.equipped[row.slot]
            local name = twoHand and "both hand slots" or built and built.name or "empty slot"
            local delta, list, survival = row.delta, row.scenarios, tonumber(row.survival)
            local margin, unsure = tonumber(row.margin), handsUnsure
            -- built: the row compares with the item the table was built with; link: that of the item worn now it
            -- compares with. Neither: with an empty slot. The enchant lines take the compared item's enchant.
            local same, state, now, link = true, nil, nil, nil
            local against, againstLink = true, nil
            if not twoHand then same, state, now, link = sameAsBuilt(cache, row.slot) end
            if same then againstLink = link end
            if state == "unread" then
                unsure = true
                keep(name, row.slot, state)
            elseif not same then
                local nowItem = now and now ~= key and (cache.items[now] or catalogItem(cache, now))
                local nowRow = type(nowItem) == "table" and rowIn(nowItem, i, row.slot)
                if not nowRow and now and now ~= key and PAIRED[row.slot] then
                    nowItem, nowRow = cache.equipped[PAIRED[row.slot]], movedRow(cache, row.slot, now, i)
                end
                local nd = type(nowRow) == "table" and tonumber(nowRow.delta)
                local wornRow = state == "empty" and built and type(built.scores) == "table" and built.scores[i]
                local wv = type(wornRow) == "table" and tonumber(wornRow.value)
                if nd and nd == nd and nd > -math.huge and nd < math.huge then
                    delta, name = delta - nd, type(nowItem.name) == "string" and nowItem.name or "worn item"
                    against, againstLink = false, link
                    survival = survival and tonumber(nowRow.survival) and survival - nowRow.survival
                    margin = addMargins(margin, nowRow.margin)
                    list = combine(row.scenarios, nowRow.scenarios, -1)
                elseif wv and wv == wv and wv > -math.huge and wv < math.huge then
                    -- the slot is empty now: add back the value of the item the table was built with
                    delta, name, against = delta + wv, "empty slot", false
                    survival = survival and tonumber(wornRow.survival) and survival + wornRow.survival
                    margin = addMargins(margin, wornRow.margin)
                    list = combine(row.scenarios, wornRow.scenarios, 1)
                else
                    -- the worn item is not in the table: subtract its own stats estimate against the same old item
                    local est = now and now ~= key and wornEstimate(cache, row.slot, now)
                    local er = est and est.scores[i]
                    local ed = type(er) == "table" and er.slot == row.slot and finite(er.delta)
                    if ed then
                        delta, name, wornGuess = delta - ed, est.name, est
                        against, againstLink = false, link
                        survival = survival and tonumber(er.survival) and survival - er.survival
                        margin = addMargins(margin, er.margin)
                        list = combine(row.scenarios, er.scenarios, -1)
                    else
                        unsure = now ~= key
                        keep(name, row.slot, state)
                    end
                end
            end
            if firstName and (firstName ~= name or firstSlot ~= row.slot) then sameName = false end
            firstName, firstSlot = firstName or name, firstSlot or row.slot
            rows[i] = { delta = delta, scenarios = list, name = name, slot = row.slot, survival = survival,
                margin = margin, unsure = unsure, built = against, link = againstLink }
        end
    end
    return rows, sameName, firstName, oldName and comparedWith(unreadSlot, oldName), wornGuess
end

-- Why a saved Wear or Sell verdict no longer rests on the gear worn now, or nil when it does. The PC compared the item
-- with the gear in the slots of its rows; a ring or trinket could also go in the pair slot, and a main hand item's rows
-- include what it does to the off hand. Second return: true when the item still loses to the gear worn now in every
-- row, so a Sell stands.
local function verdictDoubt(cache, key)
    local item = type(cache.items) == "table" and cache.items[key]
    local scores = type(item) == "table" and item.scores
    if type(scores) ~= "table" or type(cache.profiles) ~= "table" or type(cache.equipped) ~= "table" then return nil end
    local slots = {}
    for i = 1, #cache.profiles do
        local slot = type(scores[i]) == "table" and tonumber(scores[i].slot)
        if slot then
            slots[slot] = true
            local other = slot == 16 and 17 or PAIRED[slot]
            if other then slots[other] = true end
        end
    end
    local why, changed, unknown
    for slot = 1, 18 do
        if slots[slot] then
            local same, state, now = sameAsBuilt(cache, slot)
            if now == key and not same then return "worn now" end
            if not same then
                local label = SLOT_NAMES[slot] .. " item"
                if state == "unread" then
                    why, unknown = "can't read your " .. label .. " now", true
                elseif not unknown then
                    why = "scored before you changed your " .. label
                end
                changed = changed or {}
                changed[slot] = true
            end
        end
    end
    if not why or unknown then return why end
    local rows = comparisonRows(cache, key, scores)
    for i = 1, #cache.profiles do
        local row = rows[i]
        if not row or row.unsure or row.delta > 0 then return why end
        for slot in pairs(changed) do if slot ~= row.slot then return why end end
        for _, sc in ipairs(type(row.scenarios) == "table" and row.scenarios or {}) do
            if type(sc) == "table" and row.delta + (tonumber(sc.value) or 0) > 0 then return why end
        end
    end
    return why, true
end

-- Short names for the pull-size profiles; a boss profile keeps the boss's name.
local SHORT = { ["1 attacker"] = "Single target", ["2-4 attackers"] = "2-4 mobs", ["5+ attackers"] = "5+ mobs" }

-- Whether a score is no larger than its margin: the error of each stat's value measured on whole dungeon runs
-- predicted before they were played (model/encounter_scores.py WEIGHT_ERROR).
local function within(delta, margin)
    margin = tonumber(margin)
    return margin and margin >= 0.05 and math.abs(delta) <= margin or false
end

-- 1, -1 or 0 for a row that favours the item, the worn gear or neither, and whether the sign is beyond doubt.
local function favours(entry)
    if math.abs(entry.value) < 0.05 then return 0, false end
    return entry.value > 0 and 1 or -1, not entry.unsure and not within(entry.value, entry.margin)
end

-- A profile's name inside a sentence.
local function nameOf(entry)
    local short = SHORT[entry.profile.label]
    return short and short:lower() or tostring(entry.profile.label)
end

-- Which boss pulls clearly go against the verdict: the boss's name, or how many of them. nil for none.
local function bossesWith(bosses, sign)
    local count, first = 0, nil
    for _, entry in ipairs(bosses) do
        local way, sure = favours(entry)
        if way == sign and sure then count, first = count + 1, first or nameOf(entry) end
    end
    if count == 1 then return first end
    if count > 1 then return string.format("%d of %d boss pulls", count, #bosses) end
end

-- The first situation, such as underwater, in which an item that loses elsewhere clearly wins. nil for none.
local function wonSituation(entries)
    for _, entry in ipairs(entries) do
        for _, sc in ipairs(type(entry.scenarios) == "table" and entry.scenarios or {}) do
            local value = type(sc) == "table" and type(sc.label) == "string" and finite(sc.value)
            local total = value and value > 0 and entry.value + value
            if total and total >= 0.05 and not within(total, entry.margin) then
                return (sc.label:gsub("%s*%(.*%)$", ""))
            end
        end
    end
end

-- The rows that decide a verdict and the exceptions to it. The pull sizes decide, as they do for the PC's Wear
-- (pipeline/inventory_verdicts.py), and the bosses are named as exceptions; a table with only named pulls uses those.
local function deciding(entries)
    local sized, bosses = {}, {}
    for _, entry in ipairs(entries) do
        local list = SHORT[entry.profile.label] and sized or bosses
        list[#list + 1] = entry
    end
    if not sized[1] then sized, bosses = bosses, {} end
    return sized, bosses
end

-- The lowest and highest value (or survival part) of the deciding rows, or nil when none has one.
local function span(entries, survival)
    local lo, hi
    for _, entry in ipairs((deciding(entries))) do
        local v = finite(survival and entry.survival or not survival and entry.value)
        if v then lo, hi = math.min(lo or v, v), math.max(hi or v, v) end
    end
    return lo, hi
end

-- The verdict on a candidate's rows in one or two words, its tone, and a sentence that says why:
--   Clear upgrade or Clear downgrade ("up", "down"): no doubt and no exception.
--   Situational ("maybe"): better in some pulls or situations and worse in others.
--   Uncertain ("maybe"): no row beyond its margin supports the verdict, a row leans the other way, or something was left
--   out of the comparison (incomplete, or a row marked unsure).
--   About the same ("open").
local function verdict(entries, incomplete)
    local sized, bosses = deciding(entries)
    if not sized[1] then return nil end
    local names, clear, beyond, unsure = { [1] = {}, [-1] = {} }, {}, {}, incomplete or false
    for _, entry in ipairs(sized) do
        local way, sure = favours(entry)
        if way ~= 0 then
            names[way][#names[way] + 1] = nameOf(entry)
            clear[way] = clear[way] or sure
            beyond[way] = beyond[way] or not within(entry.value, entry.margin)
        end
        unsure = unsure or entry.unsure or false
    end
    local up, down = names[1][1] ~= nil, names[-1][1] ~= nil
    if up and down and clear[1] and clear[-1] then
        return unsure and "Uncertain" or "Situational", "maybe",
            "Better on " .. table.concat(names[1], ", ") .. "; worse on " .. table.concat(names[-1], ", ") .. "."
    end
    local way, small = up and 1 or down and -1 or 0, false
    if up and down then
        way, unsure = clear[1] and 1 or clear[-1] and -1 or 0, true
        small = not (beyond[1] or beyond[-1])
    elseif way ~= 0 and not clear[way] then
        unsure, small = true, not beyond[way]
    end
    local better, worse = way <= 0 and bossesWith(bosses, 1), way >= 0 and bossesWith(bosses, -1)
    local situation = way < 0 and wonSituation(sized)
    local why
    if way == 0 then
        why = "About the same as your item"
    else
        local count = #names[way]
        why = (unsure and "Leans " or "") .. (way > 0 and "better" or "worse") .. " on "
            .. (count < #sized and table.concat(names[way], ", ") or count == 1 and names[way][1]
                or bosses[1] == nil and not SHORT[sized[1].profile.label] and "every pull tested"
                or "every pull size tested")
        why = why:sub(1, 1):upper() .. why:sub(2)
    end
    if better then why = why .. ", but better on " .. better end
    if worse then why = why .. (better and " and worse on " or ", but worse on ") .. worse end
    if situation then why = why .. (better and " and " or ", but better ") .. situation end
    why = why .. (small and "; the difference is within the scores' error." or ".")
    if unsure then return "Uncertain", "maybe", why end
    if better or worse or situation then return "Situational", "maybe", why end
    if way == 0 then return "About the same", "open", nil end
    return way > 0 and "Clear upgrade" or "Clear downgrade", way > 0 and "up" or "down", why
end

-- One entry per pull size and boss from comparisonRows, as verdict, span and the drawing code read them.
local function entriesOf(cache, rows, sameName)
    local entries = {}
    for i, profile in ipairs(cache.profiles) do
        local row = rows[i]
        if row then
            entries[#entries + 1] = { profile = profile, value = row.delta, survival = row.survival,
                scenarios = row.scenarios, margin = row.margin, unsure = row.unsure, against = row.name,
                extra = not sameName and string.format("    Replaces %s (slot %d)", row.name, row.slot) or nil }
        end
    end
    return entries
end

-- The mean of one slot's rows over a run, with each pull size at its share of your pulls. A table without shares counts
-- the pull sizes equally.
local function runMean(entries)
    local sum, total = 0, 0
    for _, entry in ipairs(entries) do
        local share = tonumber(entry.profile.share) or 0
        sum, total = sum + share * entry.value, total + share
    end
    if total <= 0 then
        sum, total = 0, 0
        for _, entry in ipairs((deciding(entries))) do sum, total = sum + entry.value, total + 1 end
    end
    return total > 0 and sum / total or nil
end

-- A ring or trinket against each of the two items worn now. You keep the other one on, so each comparison is one of the
-- two pairs that you could wear with it. Returns the better swap over a whole run, then the other one:
--   { slot, name, scores, rows, entries, note, guess, mean, lo, hi }, with scores the table's rows behind rows, or
--   { slot, name, barred } when the item is unique with the one that would stay on.
-- Returns nil for any other item and for a table without the rows of both slots; the second is nil when only one swap
-- is possible, or when the item fills an empty slot.
local function bothSlots(cache, key, item)
    local n, first = #cache.profiles, nil
    for i = 1, n do
        local row = type(item.scores) == "table" and item.scores[i]
        if type(row) == "table" then
            if not PAIRED[row.slot] or not item.barred and not rowIn(item, i, PAIRED[row.slot]) then return nil end
            first = first or math.min(row.slot, PAIRED[row.slot])
        end
    end
    if not first then return nil end
    local function builtKey(slot)
        return type(cache.equipped[slot]) == "table" and cache.equipped[slot].key or nil
    end
    -- The item itself is worn now and wasn't then: only the swap that you made.
    local only
    if builtKey(first) ~= key and builtKey(first + 1) ~= key then
        for slot = first, first + 1 do
            local _, now = readSlot(slot)
            if now == key then only = slot end
        end
    end
    local best, rest
    for slot = first, first + 1 do
        local list, found = {}, false
        for i = 1, n do
            list[i] = rowIn(item, i, slot)
            found = found or list[i] ~= nil
        end
        if found and (not only or only == slot) then
            local rows, _, name, note, guess = comparisonRows(cache, key, list)
            local entries = entriesOf(cache, rows, true)
            local option = { slot = slot, name = name, scores = list, rows = rows, entries = entries, note = note,
                guess = guess, mean = runMean(entries) }
            if option.mean then
                option.lo, option.hi = span(entries)
                if not best or option.mean > best.mean then best, rest = option, best else rest = option end
            end
        end
    end
    if not best then return nil end
    -- Two copies of one item are one swap, and with an empty slot there is nothing to take off.
    if rest and (rest.name == best.name or best.name == "empty slot") then rest = nil end
    if not only and item.barred == PAIRED[best.slot] and sameAsBuilt(cache, best.slot) and sameAsBuilt(cache, item.barred) then
        local worn = cache.equipped[item.barred]
        if worn then rest = { slot = item.barred, name = worn.name, barred = true } end
    end
    return best, rest
end

-- What to do with a ring or trinket, in one sentence: which worn item it replaces, or that both stay on, and why.
local function pairAdvice(best, tone, why)
    local kind = best.slot > 12 and "trinket" or "ring"
    local empty = best.name == "empty slot"
    local reason = why and ": " .. why:sub(1, 1):lower() .. why:sub(2) or "."
    if best.mean > 0 and tone ~= "open" and tone ~= "down" then
        local act = empty and "Put it in your empty " .. kind .. " slot" or "Replace " .. best.name
        if tone == "up" then return act .. reason end
        return "If you wear it, " .. act:sub(1, 1):lower() .. act:sub(2) .. reason
    end
    if empty then return "Leave the " .. kind .. " slot empty" .. reason end
    if tone == "open" then return "Keep both " .. kind .. "s: no real difference." end
    return "Keep both " .. kind .. "s" .. reason
end

-- What the rows compare with, by name: one or two worn items, or "several worn items".
local PLACES = { ["empty slot"] = "an empty slot", ["both hand slots"] = "both hand items" }
local function comparedNames(entries)
    local names, seen = {}, {}
    for _, entry in ipairs(entries) do
        if entry.against and not seen[entry.against] then
            seen[entry.against] = true
            names[#names + 1] = PLACES[entry.against] or entry.against
        end
    end
    if #names > 2 then return "several worn items" end
    return table.concat(names, " or ")
end

-- Off with the settings page's "Item comparisons": then the addon adds no line to an item tooltip.
local function tooltipsOn()
    local db = FPLRotationDB
    return not (type(db) == "table" and type(db.settings) == "table" and db.settings.item_tooltips == false)
end

ns.itemCompare = { tooltipsOn = tooltipsOn, SHORT = SHORT, within = within, verdict = verdict, span = span, entriesOf = entriesOf,
    comparedNames = comparedNames, nameOf = nameOf, PAIRED = PAIRED, SLOT_NAMES = SLOT_NAMES,
    finite = finite, sameAsBuilt = sameAsBuilt,
    bothSlots = bothSlots, pairAdvice = pairAdvice, PLACES = PLACES,
    stillWorn = stillWorn, takenOff = takenOff, catalogItem = catalogItem, comparisonRows = comparisonRows,
    verdictDoubt = verdictDoubt }
