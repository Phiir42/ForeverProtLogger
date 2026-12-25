-- The equipment page: which owned items to swap in, what the sets count on, and what to do with the gear in the bags and
-- bank. Everything comes from the installed score table (FPLGearScores) and the tooltip's comparison (ItemCompare.lua);
-- nothing here scores an item or equips one. The page is built on its first opening and does nothing while closed.
-- ns.gear.swaps(goal) serves the preparation page.
local _, ns = ...
local E, C, S = ns.itemEstimate, ns.itemCompare, ns.itemScores
local plain, read, itemKey = E.plain, E.read, E.itemKey
local G = {}
ns.gear = G

local GOALS = { balanced = "Balanced", survival = "Survival", threat = "Threat", damage = "Damage", mana = "Mana" }
local NO_TABLE = "No gear scores yet. Use /reload to send your gear for scoring. Once the scores are ready, use /reload again."
local IN_COMBAT = "Equipment advice shows out of combat."

-- The bags and the bank -----------------------------------------------------------------------------------------

-- Where each owned item is: key -> { link, where, bag, slot }. found.complete is false when a bag slot could not be read,
-- so an item that is missing may still be there. The bank is the one saved at its last visit. Read again only when the
-- clock has moved, because one page asks several times in one frame.
local found, foundAt
local function owned()
    local now = read(GetTime)
    if found and now and foundAt == now then return found end
    found, foundAt = { items = {}, bags = {}, complete = false }, now
    local count, link = C_Container and C_Container.GetContainerNumSlots, C_Container and C_Container.GetContainerItemLink
    if type(count) == "function" and type(link) == "function" then
        found.complete = true
        for bag = 0, NUM_BAG_SLOTS or 4 do
            local size = read(count, bag)
            if not plain(size, "number") then size, found.complete = 0, false end
            for slot = 1, size do
                local ok, got = pcall(link, bag, slot)
                local key = ok and itemKey(got)
                if key then
                    local item = { key = key, link = got, bag = bag, slot = slot,
                        where = bag == 0 and "Backpack" or "Bag " .. bag }
                    found.items[key] = found.items[key] or item
                    found.bags[#found.bags + 1] = item
                elseif not ok or got ~= nil then found.complete = false end
            end
        end
    end
    local db = ForeverProtLoggerDB
    local bank = type(db) == "table" and type(db.bank) == "table" and db.bank.gear
    for _, it in ipairs(type(bank) == "table" and bank or {}) do
        local key = type(it) == "table" and itemKey(it.item_string)
        if key and not found.items[key] then
            found.items[key] = { key = key, link = it.link or it.item_string, where = "Bank", bank = true }
        end
    end
    return found
end

-- The best sets -------------------------------------------------------------------------------------------------

local function gearTable()
    local cache = FPLGearScores
    if type(cache) ~= "table" or cache.schema ~= 1 or type(cache.profiles) ~= "table"
        or type(cache.equipped) ~= "table" then return nil, NO_TABLE end
    local guid = read(UnitGUID, "player")
    if plain(guid, "string") and guid ~= cache.character_guid then
        return nil, "These gear scores are for another character."
    end
    return cache
end

-- The key of an owned item by name: false when two variants share the name.
local function keyOf(cache, names, name)
    if not next(names) then
        for _, group in ipairs({ cache.items or {}, cache.verdicts or {} }) do
            for key, item in pairs(group) do
                local n = type(item) == "table" and item.name
                if type(n) == "string" then
                    if names[n] == nil then names[n] = key elseif names[n] ~= key then names[n] = false end
                end
            end
        end
    end
    return names[name]
end

-- One set line of the PC: "trinket 14: <old> -> <new> (bags 4, slot 2)" (model/gear_sets.py _swap_lines).
local function swapLine(line)
    local slot, from, to, where = line:match("^%a[%a ]* (%d+): (.-) %-> (.+) %(([^()]*)%)$")
    if slot then return tonumber(slot), from, to, where end
end

-- The set lines that are totals: the page shows those as a swap's range or not at all.
local TOTALS = { "^[+-][%d.]+ Stamina equivalents", "^Damage [+-]", "^No net damage on ", "^Time to death ",
    "^Threat [+-]", "^Keep equipped gear", "^No eligible swaps" }

-- The sets of one goal over the pull sizes and bosses, read once per score table: swaps (a swap that several sets share
-- is one entry), the sets' other lines as notes, and the pulls whose best set is the gear worn at the build.
local parsed = setmetatable({}, { __mode = "k" })
local function parse(cache, goal)
    local known = parsed[cache]
    if not known then
        known = {}
        parsed[cache] = known
    end
    if known[goal] then return known[goal] end
    local out = { swaps = {}, notes = {}, uses = {}, keep = {}, pulls = 0 }
    local byKey, seen, names = {}, {}, {}
    for group = 1, 2 do
        for i, profile in ipairs((group == 1 and cache.profiles) or cache.extra_sets or {}) do
            local plan = type(profile) == "table" and type(profile.gear) == "table" and profile.gear
            local choice = plan and (plan.objectives or { balanced = plan })[goal]
            -- a balanced set without a finite score says nothing (ItemScores.lua showGear)
            local none = goal == "balanced" and plan and (tonumber(plan.excluded) or 0) > 0 and plan.excluded == plan.tested
            if type(choice) == "table" and type(choice.lines) == "table" and not none then
                out.pulls = out.pulls + 1
                local total, own = nil, {}
                for _, line in ipairs(choice.lines) do
                    local slot, from, to, where = swapLine(line)
                    total = total or tonumber(line:match("^([+-][%d.]+) Stamina equivalents"))
                    if slot then
                        local id = slot .. "|" .. from .. "|" .. to
                        local swap = byKey[id]
                        if not swap then
                            local worn = cache.equipped[slot]
                            local key = keyOf(cache, names, to)
                            local bag, place = where:match("(%d+), slot (%d+)$")
                            swap = { slot = slot, from = { name = from ~= "empty" and from or nil,
                                    key = type(worn) == "table" and worn.key or nil },
                                to = { name = to, key = key or nil, bag = tonumber(bag), place = tonumber(place),
                                    saved = where:find("^bank") and "Bank" or "Bags" }, pulls = {}, clear = false }
                            byKey[id] = swap
                            out.swaps[#out.swaps + 1] = swap
                        end
                        swap.pulls[#swap.pulls + 1] = profile.label
                        own[#own + 1] = swap
                    else
                        local matched = false
                        for _, pattern in ipairs(TOTALS) do matched = matched or line:find(pattern) ~= nil end
                        local item, one = line:match("^Counts on using (.+) in about 1 in (%d+) of these pulls")
                        if item then
                            local use = out.uses[item]
                            if not use then
                                use = { name = item, lo = tonumber(one), hi = tonumber(one) }
                                out.uses[item] = use
                                out.uses[#out.uses + 1] = use
                            end
                            use.lo, use.hi = math.min(use.lo, one), math.max(use.hi, one)
                        elseif not matched and not seen[line] then
                            seen[line] = true
                            out.notes[#out.notes + 1] = line
                        end
                    end
                end
                if not own[1] then out.keep[#out.keep + 1] = profile.label end
                for _, swap in ipairs(own) do
                    -- a set's total is one swap's gain only when the set has no other swap
                    if own[2] or not total then swap.shared = true
                    else swap.lo, swap.hi = math.min(swap.lo or total, total), math.max(swap.hi or total, total) end
                    local item = swap.to.key and type(cache.items) == "table" and cache.items[swap.to.key]
                    local row = group == 1 and type(item) == "table" and type(item.scores) == "table" and item.scores[i]
                    local delta = type(row) == "table" and C.finite(row.delta)
                    swap.clear = swap.clear or (delta and not C.within(delta, row.margin)) or false
                end
            end
        end
    end
    table.sort(out.swaps, function(a, b)
        if #a.pulls ~= #b.pulls then return #a.pulls > #b.pulls end
        return a.slot < b.slot
    end)
    known[goal] = out
    return out
end

-- The parts of a swap that change while you play: the links, where the item is, and whether you wear it already.
local function refresh(cache, swap)
    local to, from = swap.to, swap.from
    local have = owned()
    local item = to.key and have.items[to.key]
    if not item then        -- two variants of one name: the bag slot the PC read says which
        for _, it in ipairs(have.bags) do
            if it.bag == to.bag and it.slot == to.place and it.link:find("[" .. to.name .. "]", 1, true) then item = it end
        end
    end
    local key = item and item.key or to.key
    swap.worn = key and C.stillWorn(key, swap.slot) == true or false
    local _, wornKey, wornLink = E.wornSlot(swap.slot)
    to.link = item and item.link or key and key:match("^item:%d+") or nil
    to.where = item and item.where or swap.worn and "Worn" or to.saved
    from.link = from.key and (from.key == wornKey and wornLink or have.items[from.key] and have.items[from.key].link
        or from.key:match("^item:%d+")) or nil
    swap.gain, swap.gainHigh = not swap.shared and swap.lo or nil, not swap.shared and swap.hi or nil
    -- the PC compared the item with other gear than the slot holds now
    swap.changed = not swap.worn and C.sameAsBuilt(cache, swap.slot) ~= true
    swap.uncertain = swap.changed or not swap.clear
end

local function idOf(key) return key and tonumber(key:match("^item:(%d+)")) end

-- The swaps of the best owned sets for a goal, those for the most pulls first, including the ones you have made. Then the
-- trinket change to make now (TrinketPlan.lua). Or nil and why there are none.
local function allSwaps(goal)
    local cache, why = gearTable()
    if not cache then return nil, why end
    if read(InCombatLockdown) then return nil, IN_COMBAT end
    if not GOALS[goal] then return nil, "No such set." end
    local sets = parse(cache, goal)
    if sets.pulls == 0 then return nil, "No set has been scored for " .. goal .. " yet." end
    local now, waiting, plan
    if ns.trinkets then
        now, waiting = ns.trinkets.due(goal)
        plan = ns.trinkets.plan(goal)
    end
    for _, swap in ipairs(sets.swaps) do
        refresh(cache, swap)
        -- its use cools and the third trinket is on, as planned
        swap.waiting = waiting and not swap.worn and idOf(swap.to.key) == plan.use.item or false
    end
    return sets.swaps, now
end

-- The swaps left to make for a goal (default balanced); an empty list when there are none. Each: { slot, from = { name,
-- link } (no name for an empty slot), to = { name, link, where }, pulls = { profile labels }, gain, gainHigh (Stamina
-- equivalents over those pulls; nil when a set changes several slots at once), uncertain }. nil and the reason when
-- there is nothing to show. The swaps are the same tables on the next call. The planned change of a trinket while another
-- one cools (TrinketPlan.lua) comes first, with the reason in `when`, and a swap that waits for a cooldown is left out.
local exchange = { to = {}, from = {} }
function G.swaps(goal)
    local every, now = allSwaps(goal or "balanced")
    if not every then return nil, now end
    local left = {}
    if now then
        local to = exchange.to
        exchange.slot, exchange.from.name, to.name = now.slot, now.from.name, now.to.name
        to.link, to.where = "item:" .. now.to.item, "Bags"
        for _, item in ipairs(owned().bags) do
            if idOf(item.key) == now.to.item then to.link, to.where = item.link, item.where; break end
        end
        exchange.when = now.back and "Its cooldown is almost over" or "While " .. now.from.name .. " cools down"
        left[1] = exchange
    end
    for _, swap in ipairs(every) do
        if not swap.worn and not swap.waiting and not (now and idOf(swap.to.key) == now.to.item) then left[#left + 1] = swap end
    end
    return left
end

-- "5+ mobs and bosses" for a list of profile labels, or nil when it is every pull in the table.
function G.pullNames(labels)
    local cache = gearTable()
    local bosses, total, first, names, listed = 0, 0, nil, {}, {}
    for _, label in ipairs(labels) do listed[label] = true end
    local every = true
    for group = 1, 2 do
        for _, profile in ipairs(cache and ((group == 1 and cache.profiles) or cache.extra_sets) or {}) do
            local short = C.SHORT[profile.label]
            if not short then total = total + 1 end
            if listed[profile.label] then
                if short then names[#names + 1] = short:lower() == "single target" and "one enemy" or short:lower()
                else bosses, first = bosses + 1, first or tostring(profile.label) end
            else every = false end
        end
    end
    if every then return nil end
    if bosses > 0 then
        names[#names + 1] = bosses == 1 and first or bosses == total and "bosses"
            or string.format("%d of %d bosses", bosses, total)
    end
    if not names[2] then return names[1] end
    return table.concat(names, ", ", 1, #names - 1) .. " and " .. names[#names]
end

-- What the sets count on and lose, in plain sentences.
function G.notes(goal)
    local cache = gearTable()
    if not cache then return {} end
    local sets, out = parse(cache, goal or "balanced"), {}
    local plan = ns.trinkets and ns.trinkets.plan(goal or "balanced")
    if plan then
        out[1] = "After you use " .. plan.use.name .. ", wear " .. plan.fill.name .. " until " .. ns.trinkets.BACK
            .. " seconds of the cooldown are left. In a dungeon, the panel tells you when."
    end
    for _, use in ipairs(sets.uses) do
        local interval = use.lo == use.hi and tostring(use.lo) or use.lo .. " to " .. use.hi
        local when = interval == "1" and "every pull" or "about once every " .. interval .. " pulls"
        out[#out + 1] = "This score assumes you use " .. use.name .. " " .. when
            .. ". If you use it less often, it's worth less."
    end
    for _, line in ipairs(sets.notes) do out[#out + 1] = line:find("[.!?]$") and line or line .. "." end
    if sets.swaps[1] and sets.keep[1] then
        out[#out + 1] = "Keep your current gear for " .. (G.pullNames(sets.keep) or "every pull") .. "."
    end
    return out
end

-- The list of gear in the bags and bank: the saved verdicts for what is still there, and gear picked up since the scores
-- were built. word is Wear, Keep, Sell or Check; Check marks an item without a verdict you can act on yet.
local ORDER = { Wear = 1, Check = 2, Keep = 3, Sell = 4 }
local NOT_SCORED = "not scored yet"     -- pipeline/inventory_verdicts.py verdict

local function kindOf(link)
    local ok, _, _, quality, _, _, _, _, _, loc = pcall(C_Item and C_Item.GetItemInfo or error, link)
    if not ok or not plain(loc, "string") or loc == "" then return nil end
    if loc == "INVTYPE_SHIELD" then return "Shield", loc, quality end
    return plain(_G[loc], "string") and _G[loc] or nil, loc, quality
end

function G.inventory()
    local cache, why = gearTable()
    if not cache then return nil, why end
    if read(InCombatLockdown) then return nil, IN_COMBAT end
    local saved
    saved, why = ns.itemVerdicts.list()
    if not saved then return nil, why end
    local have, rows, listed = owned(), {}, {}
    for _, row in ipairs(saved) do
        listed[row.key] = true
        local item = have.items[row.key]
        -- an item gone from a readable bag was sold, banked or put on
        if item or row.where == "bank" or not have.complete then
            row.link = item and item.link or row.key:match("^item:%d+")
            row.place = item and item.where or row.where == "bank" and "Bank" or "Bags"
            row.word = (row.doubt or row.why == NOT_SCORED) and "Check" or row.verdict
            row.kind = kindOf(row.link)
            rows[#rows + 1] = row
        end
    end
    for _, item in ipairs(have.bags) do
        if not listed[item.key] then
            listed[item.key] = true
            local kind, loc, quality = kindOf(item.link)
            if loc and type(cache.slots) == "table" and cache.slots[loc] and quality ~= 0 then
                local plan = ns.trinkets and ns.trinkets.plan("balanced")
                local id = plan and idOf(item.key)
                local keep = E.professionOnly(item.key)
                    or plan and id == plan.fill.item and "wear it while " .. plan.use.name .. " cools down"
                    or plan and id == plan.use.item and "one of the two trinkets for a whole run"
                rows[#rows + 1] = { key = item.key, name = item.link:match("%[(.-)%]") or "Unknown item", link = item.link,
                    place = item.where, kind = kind, word = keep and "Keep" or "Check",
                    why = keep or "picked up since the scores were built" }
            end
        end
    end
    table.sort(rows, function(a, b)
        if a.word ~= b.word then return ORDER[a.word] < ORDER[b.word] end
        if a.name ~= b.name then return a.name < b.name end
        return a.key < b.key
    end)
    return rows
end

-- One item against the gear worn now, as its tooltip compares it: { word, tone, why, lo, hi, against, entries, note,
-- estimated, warnings, unread, instead }, or nil and the reason. For a ring or trinket it is the better swap of the two,
-- and instead says what the other one would give.
function G.compare(key, link)
    local cache, why = gearTable()
    if not cache then return nil, why end
    if read(InCombatLockdown) then return nil, IN_COMBAT end
    local item = type(cache.items) == "table" and cache.items[key] or C.catalogItem(cache, key)
    local other, barred
    local scores, warnings, twoHand = type(item) == "table" and item.scores, nil, nil
    local estimated = false
    if type(scores) ~= "table" then
        local data = C_TooltipInfo and read(C_TooltipInfo.GetHyperlink, link)
        if plain(data, "table") then
            local _
            scores, _, warnings, _, twoHand, other, barred = E.approximate(link, data, cache)
            item = { scores = scores, other = other, barred = barred }
            estimated = scores ~= nil
        end
    end
    if type(scores) ~= "table" then return nil, "This item has no score yet." end
    local best, rest = C.bothSlots(cache, key, item)
    local entries, unread, instead
    if best then
        entries, unread = best.entries, best.note
        if rest then
            instead = "Instead of " .. (C.PLACES[rest.name] or rest.name) .. ": " .. (rest.barred
                and "can't be worn with " .. best.name or (S.rangeText(rest.lo, rest.hi, true))) .. "."
        end
    else
        local rows, sameName, _, note = C.comparisonRows(cache, key, scores, twoHand)
        entries, unread = C.entriesOf(cache, rows, sameName), note
    end
    if not entries[1] then return nil, "This item has no score yet." end
    local word, tone, reason = C.verdict(entries, estimated and warnings and warnings[1] ~= nil)
    if best then reason = C.pairAdvice(best, tone, reason) end
    local lo, hi = C.span(entries)
    return { word = word, tone = tone, why = reason, lo = lo, hi = hi, against = C.comparedNames(entries),
        entries = entries, unread = unread, instead = instead, estimated = estimated, warnings = warnings }
end

-- The page ------------------------------------------------------------------------------------------------------

local UI = ns.ui
if not UI then return end

-- The body is 8 narrower than the window; LEFT lines up with the band's text.
local W, H, HERO, LEFT, GUTTER = 820, 520, 104, UI.PAD - 4, 20
local MIDDLE = (W - 8) / 2
local COLUMN = MIDDLE - LEFT - GUTTER
local SWAP_ROW, ITEM_ROW, ICON = 60, 48, 34
local WORDS = { Wear = "ok", Keep = "todo", Check = "todo", Sell = "bad" }
local V = { goal = "balanced" }
ns.gearPage = V
local win, detail

local function color(fs, c) fs:SetTextColor(c[1], c[2], c[3], c[4] or 1) end

local function range(lo, hi) return (S.rangeText(lo, hi, true)) end

local function place(fs, width)
    fs:SetJustifyH("LEFT")
    fs:SetWidth(width)
    return fs
end

-- A clickable row with an icon, a name, up to two lines below it and a word on the right.
local function makeRow(list)
    local row = CreateFrame("Button", nil, list)
    row.hover = row:CreateTexture(nil, "BACKGROUND")
    row.hover:SetAllPoints(row)
    row.hover:SetColorTexture(1, 1, 1, 0.05)
    row.hover:Hide()
    row.icon = UI.icon(row, ICON)
    row.icon:SetPoint("LEFT", 3, 0)
    row.word = UI.text(row, "body")
    row.word:SetPoint("RIGHT", -4, 0)
    row.name = UI.text(row, "body")
    row.sub = UI.text(row, "small", UI.C.muted)
    row.more = UI.text(row, "small", UI.C.muted)
    for _, fs in ipairs({ row.name, row.sub, row.more }) do
        fs:SetWordWrap(false)
        place(fs, COLUMN - ICON - 76)
    end
    row.line = row:CreateTexture(nil, "BORDER")
    row.line:SetColorTexture(1, 1, 1, 0.05)
    row.line:SetHeight(1)
    row.line:SetPoint("TOPLEFT")
    row.line:SetPoint("TOPRIGHT")
    row:SetScript("OnEnter", function(self) self.hover:Show() end)
    row:SetScript("OnLeave", function(self) self.hover:Hide() end)
    local function open() if row.item then UI.open("gearItem", row.item) end end
    row:SetScript("OnClick", open)
    row.icon:SetScript("OnMouseUp", open)       -- the icon takes the mouse for the game's tooltip
    return row
end

local function paintRow(row, i, item, name, sub, more, height)
    row.item = item
    row.icon:SetItem(item.link)
    row.name:SetText(name)
    row.sub:SetText(sub)
    row.more:SetText(more or "")
    local top = more and -8 or -9
    row.name:ClearAllPoints()
    row.name:SetPoint("TOPLEFT", ICON + 14, top)
    row.sub:ClearAllPoints()
    row.sub:SetPoint("TOPLEFT", ICON + 14, top - 16)
    row.more:ClearAllPoints()
    row.more:SetPoint("TOPLEFT", ICON + 14, top - 30)
    row.line:SetShown(i > 1)
    return height
end

local function paintSwap(row, swap, i)
    swap.item = swap.item or {}
    local item = swap.item
    item.key, item.link, item.name, item.swap = swap.to.key, swap.to.link, swap.to.name, swap
    local pulls = "On " .. (G.pullNames(swap.pulls) or "every pull")
    if swap.gain then pulls = pulls .. "  ·  " .. range(swap.gain, swap.gainHigh) end
    color(row.name, UI.C.item)
    row.word:SetText(swap.worn and "Worn" or swap.waiting and "Cooling" or swap.uncertain and "Uncertain" or "Swap")
    color(row.word, swap.worn and UI.C.ok or UI.C.todo)
    return paintRow(row, i, item, swap.to.name,
        (swap.from.name and "Replace " .. swap.from.name
            or "For the empty " .. (C.SLOT_NAMES[swap.slot] or "") .. " slot") .. "  ·  " .. swap.to.where, pulls, SWAP_ROW)
end

local function paintItem(row, item, i)
    color(row.name, UI.C.text)
    row.word:SetText(item.word)
    color(row.word, UI.C[WORDS[item.word]])
    local sub = item.place .. (item.kind and "  ·  " .. item.kind or "")
    if item.word == "Keep" and item.why and #item.why <= 32 then sub = sub .. "  ·  " .. item.why end
    return paintRow(row, i, item, item.name, sub, nil, ITEM_ROW)
end

-- The sentences under a heading as one text.
local function sentences(list, limit)
    local out = {}
    for i, line in ipairs(list) do
        if i > limit then break end
        out[i] = line
    end
    return table.concat(out, "\n")
end

local function height(fs) return UI.textHeight(fs, fs:GetWidth()) end

-- Places a frame or text below y in a column and returns the next free y.
local function below(what, x, y, h, gap)
    what:ClearAllPoints()
    what:SetPoint("TOPLEFT", x, -y)
    return y + h + (gap or 0)
end

local function paint()
    local cache, why = gearTable()
    local swaps, items, goal = nil, nil, V.goal
    if cache then
        local other
        swaps, other = allSwaps(goal)
        if not swaps then why = other end
        items = G.inventory()
    end
    -- in combat an open page keeps what it shows
    if why == IN_COMBAT and win.painted then return end
    win.painted = why ~= IN_COMBAT
    win:SetCount(GOALS[goal])
    win.menu:Refresh()
    win.hero:SetZone(cache and cache.zone)
    win.hero.sub:SetText(cache and string.format("%s  ·  Scored at level %s", tostring(cache.zone or "No zone"),
        tostring(cache.level or "?")) or "")

    local y = 16
    y = below(win.menuLabel, LEFT, y + 6, 0)
    win.menu:ClearAllPoints()
    win.menu:SetPoint("TOPLEFT", LEFT + 76, -(y - 6))
    y = below(win.swapHead, LEFT, y + 28, 28, 4)
    local shown = swaps and swaps[1]
    local h = win.swaps:Fill(swaps or {}, paintSwap)
    y = below(win.swaps, LEFT, y, h)
    win.none:SetShown(not shown)
    if not shown then
        win.none:SetText(why or "Your worn gear is the best owned set on every pull.")
        y = below(win.none, LEFT, y + 4, height(win.none), 4)
    end
    local warn
    if swaps then
        local current, changed = S.baseline(cache)
        warn = (current == false or changed) and changed
            and changed .. (current == false and " " .. S.RELOAD_AGAIN or "")
            or S.newerRecords(cache) and "Your bags or bank have changed since your gear was scored." or nil
    end
    local notes = swaps and sentences(G.notes(goal), 6) or ""
    win.noteHead:SetShown(warn ~= nil or notes ~= "")
    if warn or notes ~= "" then y = below(win.noteHead, LEFT, y + 14, 28, 6) end
    win.warn:SetShown(warn ~= nil)
    win.warn:SetText(warn or "")
    if warn then y = below(win.warn, LEFT, y, height(win.warn), 6) end
    win.notes:SetText(notes)
    y = below(win.notes, LEFT, y, height(win.notes), 18)

    local x, right = MIDDLE + GUTTER, 16
    right = below(win.bagHead, x, right, 28, 4)
    h = win.items:Fill(items or {}, paintItem)
    right = below(win.items, x, right, h)
    local total = 0
    for _, item in ipairs(items or {}) do if item.word == "Sell" then total = total + (item.sell or 0) end end
    local empty = not (items and items[1])
    win.total:SetText(empty and (cache and why == nil and "No gear in your bags or bank." or "")
        or total > 0 and "The Sell items bring " .. ns.itemVerdicts.money(total) .. " at a vendor." or "")
    right = below(win.total, x, right + 8, height(win.total), 18)
    win:SetBodyHeight(math.max(y, right))
end

local WATCHED = { "PLAYER_EQUIPMENT_CHANGED", "BAG_UPDATE_DELAYED", "PLAYER_REGEN_ENABLED" }

-- One repaint per frame however many events arrive, and none while the page is closed.
local pending = false
local function repaint()
    pending = false
    if win and win:IsShown() then paint() end
end
local function changed()
    if pending then return end
    pending = true
    C_Timer.After(0, repaint)
end

local function goals()
    return { { value = "balanced", text = GOALS.balanced }, { value = "survival", text = GOALS.survival },
        { value = "threat", text = GOALS.threat }, { value = "damage", text = GOALS.damage },
        { value = "mana", text = GOALS.mana } }
end

local function build()
    win = UI.window("gear", { title = "Equipment", glyph = "gear", width = W, height = H })
    V.frame = win
    local body = win.body
    UI.hero(win, HERO, "gear")
    win.hero.label:SetText("OWNED EQUIPMENT")
    win.hero.title:SetText("Group tanking")
    win.menuLabel = UI.text(body, "body", UI.C.muted)
    win.menuLabel:SetText("Best set for")
    win.menu = UI.menu(body, goals(), function() return V.goal end, function(value)
        V.goal = value
        paint()
    end)
    win.swapHead = UI.section(body, "gear", "Suggested swaps")
    win.noteHead = UI.section(body, "notes", "Set notes")
    win.bagHead = UI.section(body, "loot", "Bags and bank")
    for _, head in ipairs({ win.swapHead, win.noteHead, win.bagHead }) do head:SetWidth(COLUMN) end
    win.swaps, win.items = UI.list(body, makeRow), UI.list(body, makeRow)
    win.swaps:SetWidth(COLUMN)
    win.items:SetWidth(COLUMN)
    win.none = place(UI.text(body, "body", UI.C.muted), COLUMN)
    win.warn = place(UI.text(body, "body", UI.C.todo), COLUMN)
    win.notes = place(UI.text(body, "body", UI.C.muted), COLUMN)
    win.total = place(UI.text(body, "small", UI.C.muted), COLUMN)
    win.notes:SetSpacing(4)
    win.split = body:CreateTexture(nil, "BORDER")
    win.split:SetColorTexture(1, 1, 1, 0.1)
    win.split:SetWidth(1)
    win.split:SetPoint("TOP")
    win.split:SetPoint("BOTTOM")
    win:SetFooter(40)
    win.prep = UI.link(win.footer, "Preparation", function() UI.open("prep") end)
    win.prep:SetPoint("LEFT", LEFT, 0)
    win.hint = UI.text(win.footer, "small", UI.C.muted)
    win.hint:SetPoint("RIGHT", -LEFT, 0)
    win.hint:SetText("Equipment changes are manual.")
    win:SetScript("OnEvent", changed)
    win:HookScript("OnShow", function(self)
        for _, event in ipairs(WATCHED) do pcall(self.RegisterEvent, self, event) end
    end)
    win:HookScript("OnHide", function(self) self:UnregisterAllEvents() end)
    win.OnOpen = function(goal)
        if GOALS[goal] then V.goal = goal end
        win.painted = false
        paint()
    end
    return win
end

-- One item against what it would replace: opened by a click on a row.
local D_WIDTH, D_GAP, ROW = 400, 18, 18
local D_INNER = D_WIDTH - 8 - 2 * D_GAP

local function makeLine(list)
    local row = CreateFrame("Frame", nil, list)
    row.left = UI.text(row, "body", UI.C.muted)
    row.left:SetPoint("LEFT")
    row.right = UI.text(row, "body")
    row.right:SetPoint("RIGHT")
    return row
end

local function paintLine(row, entry)
    local name = C.nameOf(entry)
    row.left:SetText(name:sub(1, 1):upper() .. name:sub(2))
    local text, c = S.rangeText(entry.value, entry.value, true, entry.unsure or C.within(entry.value, entry.margin))
    row.right:SetText(text .. (C.within(entry.value, entry.margin) and S.UNCERTAIN or ""))
    color(row.right, c)
    return ROW
end

local function paintDetail(item)
    local seen, why = nil, "This item has no score yet."
    if item.key then seen, why = G.compare(item.key, item.link) end
    detail.icon:SetItem(item.link)
    detail.name:SetText(item.name)
    local swap = item.swap
    detail.against:SetText(swap and swap.worn and "You wear it now" or seen and "Compared with " .. seen.against or "")
    local y = math.max(72, below(detail.against, D_GAP + 54, 40, height(detail.against), 12))
    detail.verdict:SetText(seen and range(seen.lo, seen.hi) .. "  " .. seen.word or "Not scored")
    color(detail.verdict, seen and S.TONES[seen.tone] or UI.C.muted)
    y = below(detail.verdict, D_GAP, y, height(detail.verdict), 6)
    detail.why:SetText(seen and (seen.why or "No difference beyond a rounding error.") or why)
    y = below(detail.why, D_GAP, y, height(detail.why), 10)
    local h = detail.rows:Fill(seen and seen.entries or {}, paintLine)
    y = below(detail.rows, D_GAP, y, h, 10)
    local notes = {}
    if seen and seen.instead then notes[#notes + 1] = seen.instead end
    if seen and seen.unread then notes[#notes + 1] = seen.unread end
    if seen and seen.estimated then notes[#notes + 1] = "A rough estimate from the item's stats." end
    if seen and seen.warnings and seen.warnings[1] then notes[#notes + 1] = seen.warnings[1] .. "." end
    if swap and swap.shared then
        notes[#notes + 1] = "The best set changes several slots at once; the values above are this item's alone."
    end
    if item.word then
        notes[#notes + 1] = item.word .. (item.why and item.why ~= "" and ": " .. item.why or "") .. "."
    end
    if seen then notes[#notes + 1] = "Values in Stamina equivalents." end
    detail.notes:SetText(sentences(notes, 5))
    y = below(detail.notes, D_GAP, y, height(detail.notes), 18)
    detail:SetBodyHeight(y)
end

local function buildDetail()
    detail = UI.window("gearItem", { title = "Equipment comparison", glyph = "gear", width = D_WIDTH, height = 300 })
    V.detail = detail
    local body, width = detail.body, D_INNER
    detail.icon = UI.icon(body, 40)
    detail.icon:SetPoint("TOPLEFT", D_GAP, -16)
    detail.name = place(UI.text(body, "head", UI.C.item), width - 54)
    detail.name:SetPoint("TOPLEFT", D_GAP + 54, -18)
    detail.against = place(UI.text(body, "small", UI.C.muted), width - 54)
    detail.verdict = place(UI.text(body, "head"), width)
    detail.why = place(UI.text(body, "body", UI.C.text), width)
    detail.rows = UI.list(body, makeLine)
    detail.rows:SetWidth(width)
    detail.notes = place(UI.text(body, "small", UI.C.muted), width)
    detail.notes:SetSpacing(3)
    detail.OnOpen = paintDetail
    return detail
end

UI.register("gear", function(goal)
    win = win or build()
    win:Open(goal)
    return win
end)
UI.register("gearItem", function(item)
    if type(item) ~= "table" then return nil end
    detail = detail or buildDetail()
    detail:Open(item)
    return detail
end)
