-- The installed addon can include a local FPLGearScores table. Read it on demand.
-- The hover tooltip and the chat link window. The comparison tooltips (ShoppingTooltip1/2) get no lines: the
-- hovered item's rows already compare it with the worn item.
local _, ns = ...
local E = ns.itemEstimate
local plain, read, itemKey, approximate = E.plain, E.read, E.itemKey, E.approximate
local C = ns.itemCompare
local PAIRED, SLOT_NAMES, finite, sameAsBuilt, stillWorn = C.PAIRED, C.SLOT_NAMES, C.finite, C.sameAsBuilt, C.stillWorn
local takenOff, catalogItem, comparisonRows = C.takenOff, C.catalogItem, C.comparisonRows
local shownTips = { GameTooltip = true, ItemRefTooltip = true }
-- Every block starts with this heading: the comparison of a candidate, or a worn item's own value.
local HEADING, ETIQUETTE = "PROTECTION", "LOOT ETIQUETTE"
local HEADING_COLOR = { 0.86, 0.67, 0.49 }
local SHORT, within = C.SHORT, C.within
local rendered = setmetatable({}, { __mode = "k" })
-- baselineWhy is the first line of the note when baselineOK is false: what changed since the table was built.
local baselineOK, baselineWhy
-- The talent half of the check, kept apart: only a talent, level or login event can change it, while gear
-- events come with every bag change. talentsFor is the score table's talents it answered for; nil = ask again.
local talentsOK, talentsFor

-- Where the addon's saved data has this item variant: "newer" when a snapshot
-- or bank scan taken after the score table holds it, "same" when the table's
-- own snapshot or bank scan does (the build skipped it), else nil.
local function savedSince(cache, key)
    local db = ForeverProtLoggerDB
    if type(db) ~= "table" then return nil end
    local function holds(list)
        if type(list) ~= "table" then return false end
        for _, it in ipairs(list) do
            if type(it) == "table" and itemKey(it.item_string) == key then return true end
        end
        return false
    end
    local found
    local built = tonumber(cache.snapshot_id)
    if built and type(db.snapshots) == "table" then
        -- A snapshot whose bags equal the next one's holds { same_as = <newer id> } (see Snap.SHARED).
        local byId = {}
        for _, s in ipairs(db.snapshots) do
            if type(s) == "table" and s.id ~= nil then byId[s.id] = s end
        end
        local function bagsOf(s)
            local v, hops = s.bags, 0
            while type(v) == "table" and v.same_as ~= nil and hops < #db.snapshots do
                hops = hops + 1
                v = byId[v.same_as] and byId[v.same_as].bags
            end
            if type(v) == "table" and v.same_as == nil then return v end
        end
        for _, s in ipairs(db.snapshots) do
            local id = type(s) == "table" and tonumber(s.id)
            local bags = id and bagsOf(s)
            if id and id >= built and bags and holds(bags.gear) then
                if id > built then return "newer" end
                found = "same"
            end
        end
    end
    local bankBuilt, bank = tonumber(cache.bank_time), db.bank
    if bankBuilt and type(bank) == "table" and tonumber(bank.time) and holds(bank.gear) then
        if tonumber(bank.time) > bankBuilt then return "newer" end
        found = "same"
    end
    return found
end

-- Amber messages: one short line, and the steps with Shift held.
local REBUILD = "Rebuild the scores on your PC, then /reload."
local MSG = {
    stale = { "Not scored yet: the scores are older than this item.",
        "Type /reload, rebuild the scores on your PC, then /reload again." },
    unsaved = { "Not scored yet.",
        "Put it in your bags, type /fpl snapshot and /reload, then rebuild the scores on your PC and /reload." },
    full = { "Not scored: needs a full comparison on your PC.", REBUILD },
}
-- Under an out-of-date note. The refresh took about 6 minutes on the PC on 2026-12-14 (last-refresh.md), and the
-- game loads the new table only at the /reload after it finishes.
local RELOAD_AGAIN = "The PC rebuilds the scores after each /reload or logout. Type /reload again a few minutes"
    .. " later to load them."
local AMBER = { 1, 0.82, 0.4 }
local LISTED = "Scored on your PC from its Forever tooltip stats: not in your bags or bank"
local UNITS = "Values in Stamina equivalents"
local UNCERTAIN = " (uncertain)"
local UNCERTAIN_NOTE = "Uncertain: the difference is no larger than the scores' error on dungeon runs predicted in advance"
local PAIRED_NOTE = "A ring or trinket counts for the slot it scores best in"
local PAIR_NOTE = "Each column is one swap: the other ring or trinket stays on. The first is better over your usual mix of pulls"
local MARK_NOTE = "? marks a difference no larger than the scores' error on dungeon runs predicted in advance"
local WATER_NOTE = "Underwater rows: the score in a fight in water, where this swap changes your swim speed"
local HINT = "Hold Shift for details"
local NOT_CONFIRMED = "Can't read whether you still wear this: values from when the scores were built."
local UNKNOWN_PLAYER = "Your character can't be read right now: these scores may be for another one."
-- Armor of a lighter type than a paladin's, by C_Item.GetItemInfo's subclass for class 4 (armor): loot meant for
-- other classes, whatever its score (Chris, 2026-12-15). Mail is a paladin's own type below level 40, the level that
-- gives plate. Cloaks are cloth for every class.
local OFF_TYPE = {
    [1] = { "Cloth: meant for casters", 1, 0.35, 0.35 },
    [2] = { "Leather: meant for rogues and druids", 1, 0.55, 0.25 },
    [3] = { "Mail: meant for hunters and shamans", 1, 0.82, 0.4, plateLevel = 40 },
}

-- The off-type warning for a link, or nil. Off with /fpl armor off.
local function offType(link)
    local db = ForeverProtLoggerDB
    if type(db) == "table" and type(db.settings) == "table" and db.settings.armor_warning == false then return nil end
    if not (C_Item and C_Item.GetItemInfo) then return nil end
    local ok, _, _, _, _, _, _, _, _, loc, _, _, class, subclass = pcall(C_Item.GetItemInfo, link)
    if not ok or not plain(class, "number") or not plain(subclass, "number") or class ~= 4 then return nil end
    if not plain(loc, "string") or loc == "INVTYPE_CLOAK" then return nil end
    local warn = OFF_TYPE[subclass]
    if not warn then return nil end
    if warn.plateLevel then
        local level = read(UnitLevel, "player")
        if not plain(level, "number") or level < warn.plateLevel then return nil end
    end
    return warn
end

local function addMessage(tooltip, msg, shift)
    tooltip:AddLine(msg[1], AMBER[1], AMBER[2], AMBER[3], true)
    if not msg[2] then return end
    if shift then tooltip:AddLine(msg[2], 0.8, 0.8, 0.8, true) else tooltip:AddLine(HINT, 0.5, 0.5, 0.5) end
end

local function talentsMatch(expected, config)
    if type(expected) ~= "table" or type(expected.nodes) ~= "table" then return nil end
    local info = read(C_Traits.GetConfigInfo, config)
    if not plain(info, "table") or not plain(info.treeIDs, "table") or #info.treeIDs == 0 then return nil end
    local seen = {}
    for _, treeID in ipairs(info.treeIDs) do
        if not plain(treeID, "number") then return nil end
        local nodes = read(C_Traits.GetTreeNodes, treeID)
        if not plain(nodes, "table") or #nodes == 0 then return nil end
        for _, nodeID in ipairs(nodes) do
            if not plain(nodeID, "number") then return nil end
            local node = read(C_Traits.GetNodeInfo, config, nodeID)
            if not plain(node, "table") then return nil end
            local rank = node.currentRank
            if not plain(rank, "number") then rank = node.activeRank end
            if not plain(rank, "number") then rank = node.ranksPurchased end
            if not plain(rank, "number") then return nil end
            if rank > 0 then
                local entry = plain(node.activeEntry, "table") and node.activeEntry.entryID or nil
                if not plain(entry, "number") and plain(node.entryIDs, "table") then entry = node.entryIDs[1] end
                if not plain(entry, "number") then return nil end
                local scored = expected.nodes[nodeID]
                if not scored or scored.rank ~= rank or scored.entry_id ~= entry then return false end
                seen[nodeID] = true
            end
        end
    end
    for nodeID in pairs(expected.nodes) do if not seen[nodeID] then return false end end
    return true
end

-- true, false and what changed, or nil and, when a worn slot is the cause, what can't be read.
local function checkBaseline(cache)
    local guid = read(UnitGUID, "player")
    local level = read(UnitLevel, "player")
    if not plain(guid, "string") or not plain(level, "number") then return nil end
    if guid ~= cache.character_guid then return false, "Built for another character." end
    if level ~= cache.level then
        return false, string.format("Scored at level %s; you are level %d now.", tostring(cache.level), level)
    end
    local unreadWhy
    for slot = 1, 18 do
        if slot ~= 4 then -- shirt
            local same = sameAsBuilt(cache, slot)
            -- the planned change of a trinket while another one cools isn't new gear
            if same == false and (slot == 13 or slot == 14) and ns.trinkets and ns.trinkets.exchanged(cache) then same = true end
            if same == false then return false, "Scored before you changed your " .. SLOT_NAMES[slot] .. " item." end
            if same == nil then unreadWhy = unreadWhy or "Your " .. SLOT_NAMES[slot] .. " item can't be read right now." end
        end
    end
    if talentsFor ~= cache.talents then talentsOK, talentsFor = nil, cache.talents end
    -- Check the active configuration before reusing a node scan. Staging can change without an event.
    local config = read(C_ClassTalents and C_ClassTalents.GetActiveConfigID)
    if not plain(config, "number") or not C_Traits or type(cache.talents) ~= "table" then return nil, unreadWhy end
    local talentsWhy = "Scored before your talents changed."
    if config ~= cache.talents.config_id then talentsOK = nil; return false, talentsWhy end
    if read(C_Traits.ConfigHasStagedChanges, config) == true then return nil, unreadWhy end
    if talentsOK == nil then talentsOK = talentsMatch(cache.talents, config) end
    if talentsOK == false then return false, talentsWhy end
    if unreadWhy then return nil, unreadWhy end
    return talentsOK
end

local function matchesBaseline(cache)
    if baselineOK == nil and not read(InCombatLockdown) then baselineOK, baselineWhy = checkBaseline(cache) end
    return baselineOK
end

-- Whether a bag or bank scan newer than the score table exists.
local function newerRecords(cache)
    local db = ForeverProtLoggerDB or {}
    local bank, snapshots = db.bank or {}, db.snapshots or {}
    local latest = snapshots[#snapshots]
    return (latest and tonumber(latest.id) and tonumber(latest.id) > (tonumber(cache.snapshot_id) or math.huge)
        or (tonumber(bank.time) or 0) > (tonumber(cache.bank_time) or 0)) and true or false
end

function ns.showGear(say, goal, encounter)
    goal = goal or "balanced"
    local goals = { balanced = true, survival = true, damage = true, threat = true, mana = true }
    if not goals[goal] then
        say("Use /fpl gear balanced|survival|damage|threat|mana")
        return
    end
    local cache = FPLGearScores
    local profiles = {}
    if type(cache) == "table" and cache.schema == 1 and type(cache.profiles) == "table" then
        for _, group in ipairs({ cache.profiles, cache.extra_sets or {} }) do
            for _, profile in ipairs(group) do
                if type(profile.gear) == "table" then profiles[#profiles + 1] = profile end
            end
        end
    end
    if #profiles == 0 or type(cache.equipped) ~= "table" then
        say("Rebuild the gear scores on your PC, then /reload.")
        return
    end
    if read(InCombatLockdown) then
        say("Use /fpl gear out of combat.")
        return
    end
    local guid = read(UnitGUID, "player")
    if plain(guid, "string") and guid ~= cache.character_guid then
        say("These gear scores are for another character.")
        return
    end
    -- Staged talents can change without invalidating the tooltip's cached check.
    local current, why = checkBaseline(cache)
    if current == false then say(why .. " " .. RELOAD_AGAIN)
    elseif why then say(why .. " The sets compare with the gear worn when the scores were built.") end
    say(cache.zone .. " on land, " .. goal .. " sets from snapshot #" .. cache.snapshot_id
        .. (cache.bank_time and " and saved bank." or "."))
    if goal == "mana" then say("Most ending mana within survival and threat limits (2% and 1% loss).") end
    if newerRecords(cache) then
        say("Newer records exist. Rebuild the scores to include inventory changes.")
    end
    local function normalize(name)
        return (name:lower():gsub("[%s%p]", ""))
    end
    local aliases = { ["1"] = "1 attacker", ["2-4"] = "2-4 attackers", ["5+"] = "5+ attackers" }
    local wanted = normalize(aliases[encounter] or encounter or "")
    local function selected(label)
        local boss = label:match("^(.-) with adds$") or label:match("^(.-) %(other pulls%)$")
        return wanted == "" or normalize(label) == wanted or normalize(SHORT[label] or "") == wanted
            or (boss and normalize(boss) == wanted)
    end
    local matched = false
    local function show(profile)
        if not selected(profile.label) then return end
        matched = true
        local count, plan = profile.samples, profile.gear
        local choices = plan.objectives or { balanced = plan }
        local choice = choices[goal]
        if not choice then
            local other = choices.damage and "damage" or choices.balanced and "balanced"
            local hint = other and ("Try /fpl gear " .. other .. " " .. profile.label .. ".") or REBUILD
            say(profile.label .. " has no " .. goal .. " score. " .. hint)
            return
        end
        say(profile.label .. " (" .. count .. (count == 1 and " pull)" or " pulls)")
            .. ", loadouts scored: " .. plan.tested .. (plan.exact == false and " (limited search)" or ""))
        -- Exclusions count missing balanced scores. Survival still ranks sets with zero net damage.
        local excluded = goal == "balanced" and plan.excluded or 0
        if excluded > 0 and excluded == plan.tested then
            say("  No tested loadout has a finite balanced score.")
        else
            for _, line in ipairs(choice.lines) do say("  " .. line) end
            if excluded > 0 then
                say("  " .. excluded .. " of " .. plan.tested .. " loadouts had no finite balanced score.")
            end
        end
        if excluded > 0 and choices.survival and choices.survival.covered_pulls then
            say("  To see the survival set, use /fpl gear survival " .. profile.label .. ".")
        end
    end
    for _, profile in ipairs(profiles) do show(profile) end
    if not cache.extra_sets then
        for label, reason in pairs(cache.omitted or {}) do
            if selected(label) then
                matched = true
                say(label .. " unavailable. " .. reason)
            end
        end
    end
    if not matched then say("No recorded encounter matches " .. encounter .. ".") end
end

local checkPending = false
local function checkAfterEvent()
    checkPending = false
    local cache = FPLGearScores
    if type(cache) == "table" and cache.schema == 1 and type(cache.equipped) == "table" then
        matchesBaseline(cache)
    end
end

local function markDirty(gearOnly)
    baselineOK, baselineWhy = nil, nil
    if not gearOnly then talentsOK = nil end
    if checkPending or not (C_Timer and C_Timer.After) then return end
    checkPending = true
    C_Timer.After(0, checkAfterEvent)
end

local function displayedLink(tooltip, data)
    if plain(data, "table") and plain(data.hyperlink, "string") then return data.hyperlink end
    local fn = TooltipUtil and TooltipUtil.GetDisplayedItem or tooltip.GetItem
    if type(fn) ~= "function" then return nil end
    local ok, _, link = pcall(fn, tooltip)
    if ok and plain(link, "string") then return link end
    if fn ~= tooltip.GetItem and type(tooltip.GetItem) == "function" then
        ok, _, link = pcall(tooltip.GetItem, tooltip)
        if ok and plain(link, "string") then return link end
    end
end

-- The slot a character-pane tooltip names: a number, false when the slot can't be read,
-- nil for any other tooltip.
local function inventorySlot(tooltip)
    local info = read(tooltip.GetPrimaryTooltipInfo, tooltip)
    if plain(info, "table") and plain(info.getterName, "string") and info.getterName == "GetInventoryItem"
        and plain(info.getterArgs, "table") and plain(info.getterArgs[1], "string") and info.getterArgs[1] == "player" then
        local slot = info.getterArgs[2]
        return plain(slot, "number") and slot or false
    end
end

-- A chat link or bag copy of an item the table was built with: the first slot that holds this item variant.
local function wornSlotOf(key, cache)
    for slot = 1, 19 do
        local worn = cache.equipped[slot]
        if type(worn) == "table" and worn.key == key then return slot end
    end
end

-- The best scored bag or bank upgrade for one slot, per profile. Built once per
-- score table and slot, on the first equipped-item tooltip that needs it.
local upgradeIndex = setmetatable({}, { __mode = "k" })
local function bestUpgrades(cache, slot)
    local index = upgradeIndex[cache]
    if not index then
        index = {}
        upgradeIndex[cache] = index
    end
    if index[slot] then return index[slot] end
    local best = {}
    for key, item in pairs(cache.items) do
        -- A table built before the profession rule can still score profession-only items; skip them here too.
        local scores = type(item) == "table" and not E.professionOnly(key) and item.scores
        if type(scores) == "table" then
            for i = 1, #cache.profiles do
                local row = scores[i]
                local delta = type(row) == "table" and row.slot == slot and tonumber(row.delta)
                if delta and delta >= 0.05 and delta < math.huge and (not best[i] or delta > best[i].delta) then
                    best[i] = { delta = delta, name = item.name, margin = tonumber(row.margin) }
                end
            end
        end
    end
    index[slot] = best
    return best
end

local function shortName(name)
    if type(name) ~= "string" or name == "" then return "unnamed item" end
    if #name <= 24 then return name end
    -- Cut on a byte boundary, then drop a partial UTF-8 character.
    return (name:sub(1, 22):gsub("[\192-\255][\128-\191]*$", "")) .. "..."
end

local POSITIVE, NEGATIVE, NEUTRAL = { 0.51, 0.86, 0.71 }, { 1, 0.58, 0.52 }, { 0.6, 0.6, 0.6 }
local TONES = { up = POSITIVE, down = NEGATIVE, maybe = { 1, 0.77, 0.46 }, open = { 0.95, 0.95, 0.95 } }
-- One "Best upgrade" row: green, or grey and marked uncertain when the gain is within the measured error.
local function upgradeLine(tooltip, label, labelColor, up, unsure)
    local close = within(up.delta, up.margin)
    local text, color = string.format("+%.1f %s", up.delta, shortName(up.name)), POSITIVE
    if close then text, color = text .. UNCERTAIN, NEUTRAL end
    if unsure then color = NEUTRAL end
    tooltip:AddDoubleLine(label, text, labelColor[1], labelColor[2], labelColor[3], color[1], color[2], color[3])
    return close
end

local function lineText(name, index)
    local label = _G[name .. "TextLeft" .. index]
    if label then return read(label.GetText, label) end
end

-- Saved-set lines shown with Shift; /fpl gear balanced lists every set.
local MAX_SET_LINES = 4

local function showSets(tooltip, uses, shift)
    if not uses then return end
    -- The PC appends sentences after the first (gains over sets without this copy); those wait for Shift.
    local summary = shift and uses.summary or uses.summary:match("^(.-%.)%s") or uses.summary
    tooltip:AddLine(summary, 0.6, 0.85, 1, true)
    if shift and type(uses.details) == "table" then
        local shown = 0
        for _, line in ipairs(uses.details) do
            if type(line) == "string" then
                shown = shown + 1
                if shown <= MAX_SET_LINES then tooltip:AddLine(line, 0.8, 0.8, 0.8, true) end
            end
        end
        if shown > MAX_SET_LINES then
            tooltip:AddLine(string.format("%d more saved sets: /fpl gear balanced", shown - MAX_SET_LINES), 0.6, 0.6, 0.6)
        end
    end
end

-- With this many named pulls (bosses and their packs) each takes one line. Chris's Maraudon table had eight, and a row
-- each with its survival and Stamina-stack lines filled the screen (2026-12-15).
local NAMED_RANGE = 3

local function fmt(v, signed)
    if math.abs(v) < 0.05 then return "0.0" end
    if signed then return string.format("%+.1f", v) end
    return math.abs(v) >= 10 and string.format("%.0f", v) or string.format("%.1f", v)
end

-- "low to high", or one value when they round the same. Colored by sign when both ends agree, and never when the
-- comparison is unsure (see ItemCompare.lua comparisonRows).
local function rangeText(lo, hi, signed, unsure)
    local a, b = fmt(lo, signed), fmt(hi, signed)
    local text = a == b and a or (a .. " to " .. b)
    local color = (unsure or not signed) and NEUTRAL or lo >= 0.05 and POSITIVE or hi <= -0.05 and NEGATIVE or NEUTRAL
    return text, color
end

local function heading(tooltip, text, right)
    tooltip:AddDoubleLine(text, right or " ", HEADING_COLOR[1], HEADING_COLOR[2], HEADING_COLOR[3], 0.6, 0.6, 0.6)
end

local function outdatedLine(tooltip, outdated, shift)
    if not outdated then return end
    tooltip:AddLine(baselineWhy or "Scored before your level, gear or talents changed.",
        AMBER[1], AMBER[2], AMBER[3], true)
    if shift then tooltip:AddLine(RELOAD_AGAIN, 0.8, 0.8, 0.8, true) end
end
local function profileLabel(profile)
    local label, shade = "  " .. (SHORT[profile.label] or tostring(profile.label)), 0.95
    local n = tonumber(profile.samples)
    if n and n < 3 then
        label, shade = string.format("%s (%d pull%s)", label, n, n == 1 and "" or "s"), 0.6
    end
    return label, shade
end
-- Each scenario value is an adjustment to the row's base value; the line shows the sum. A positive swim bonus
-- can still leave a downgrade. An adjustment under 0.05 would repeat the base value, so it gets no line.

local function scenarioLines(tooltip, list, base)
    local water = false
    if type(list) ~= "table" then return end
    for _, sc in ipairs(list) do
        local sv = type(sc) == "table" and tonumber(sc.value)
        if sv and sv == sv and sv > -math.huge and sv < math.huge and math.abs(sv) >= 0.05
            and type(sc.label) == "string" then
            local total = base + sv
            local text = math.abs(total) < 0.05 and "0.0" or string.format("%+.1f", total)
            if sc.label:find("^underwater") then water = true end
            local label = sc.label:find("^vs ") and sc.label or sc.label:gsub("^%l", string.upper)
            tooltip:AddDoubleLine("    " .. label, text, 0.6, 0.6, 0.6, 0.6, 0.6, 0.6)
        end
    end
    return water
end
-- The survival part of the value above it: the same comparison with no threat term (Chris, 2026-12-15: show
-- survival beside the blended score, so a swap that trades survival for threat or mana is visible).

local function survivalLine(tooltip, value, signed, unsure)
    local v = tonumber(value)
    if not v or v ~= v or v == math.huge or v == -math.huge then return end
    local text = math.abs(v) < 0.05 and "0.0" or string.format(signed and "%+.1f" or "%.1f", v)
    local color = (unsure or not signed) and NEUTRAL or v >= 0.05 and POSITIVE or v <= -0.05 and NEGATIVE or NEUTRAL
    tooltip:AddDoubleLine("    Survival", text, 0.6, 0.6, 0.6, color[1], color[2], color[3])
end
-- The rows behind the first lines, with Shift: every pull size with its survival and situations. With NAMED_RANGE or more
-- named pulls, each keeps its survival on its own line. Without Shift only the survival range shows (Chris, 2026-12-15:
-- keep the blended score and a survival line; the tooltip must stay short).
local function drawRows(tooltip, entries, signed, shift)
    local close, water = false, false
    local named, unsure = 0, false
    for _, e in ipairs(entries) do
        unsure = unsure or e.unsure or false
        if not SHORT[e.profile.label] then named = named + 1 end
    end
    if not shift then
        local slo, shi = C.span(entries, true)
        if slo then
            local t, c = rangeText(slo, shi, signed, unsure)
            tooltip:AddDoubleLine("  Survival", t, 0.6, 0.6, 0.6, c[1], c[2], c[3])
        end
        return close, water
    end
    for _, e in ipairs(entries) do
        local label, shade = profileLabel(e.profile)
        local text = fmt(e.value, signed)
        local color = not signed and { 1, 1, 1 } or e.unsure and NEUTRAL
            or e.value >= 0.05 and POSITIVE or e.value <= -0.05 and NEGATIVE or NEUTRAL
        if signed and math.abs(e.value) >= 0.05 and within(e.value, e.margin) then
            text, color, close = text .. UNCERTAIN, NEUTRAL, true
        end
        if named >= NAMED_RANGE and not SHORT[e.profile.label] then
            local s = finite(e.survival)
            if s then text = text .. "  (survival " .. fmt(s, signed) .. ")" end
            tooltip:AddDoubleLine(label, text, shade, shade, shade, color[1], color[2], color[3])
        else
            tooltip:AddDoubleLine(label, text, shade, shade, shade, color[1], color[2], color[3])
            survivalLine(tooltip, e.survival, signed, e.unsure)
            water = scenarioLines(tooltip, e.scenarios, e.value) or water
        end
        if e.extra then tooltip:AddLine(e.extra, 0.75, 0.75, 0.75, true) end
    end
    return close, water
end

-- A ring or trinket against both worn items (ItemCompare.lua bothSlots), without Shift: for each swap the range over the
-- pull sizes and its survival, the better swap first.
local function insteadOf(option)
    return "  Instead of " .. (C.PLACES[option.name] or option.name)
end
local function drawSwaps(tooltip, best, rest)
    for _, option in ipairs({ best, rest }) do
        if option.barred then
            tooltip:AddDoubleLine(insteadOf(option), "can't be worn with " .. best.name, 0.95, 0.95, 0.95, 0.6, 0.6, 0.6)
        else
            local unsure = false
            for _, e in ipairs(option.entries) do unsure = unsure or e.unsure or false end
            local text, c = rangeText(option.lo, option.hi, true, unsure)
            tooltip:AddDoubleLine(insteadOf(option), text, 0.95, 0.95, 0.95, c[1], c[2], c[3])
            local lo, hi = C.span(option.entries, true)
            if lo then
                text, c = rangeText(lo, hi, true, unsure)
                tooltip:AddDoubleLine("    Survival", text, 0.6, 0.6, 0.6, c[1], c[2], c[3])
            end
        end
    end
end

-- One value of a column, in its color; margin is nil for a value that has none of its own.
local function cell(v, margin, unsure)
    if not finite(v) then return "-" end
    local close = math.abs(v) >= 0.05 and within(v, margin)
    local c = (unsure or close) and NEUTRAL or v >= 0.05 and POSITIVE or v <= -0.05 and NEGATIVE or NEUTRAL
    return string.format("|cff%02x%02x%02x%s%s|r", c[1] * 255, c[2] * 255, c[3] * 255, fmt(v, true), close and "?" or ""), close
end

-- What a situation such as "underwater" adds to a row: 0 when the row has no line for it.
local function situation(entry, label)
    for _, sc in ipairs(type(entry.scenarios) == "table" and entry.scenarios or {}) do
        if type(sc) == "table" and sc.label == label then return finite(sc.value) or 0 end
    end
    return 0
end

-- The same with Shift: one line per pull size and boss with a column for each swap, then survival and the situations.
-- Returns whether a value is within its margin and whether an underwater line shows.
local function drawColumns(tooltip, cache, best, rest)
    local close, water, named, byProfile = false, false, 0, {}
    for _, e in ipairs(rest.entries) do byProfile[e.profile] = e end
    for _, profile in ipairs(cache.profiles) do if not SHORT[profile.label] then named = named + 1 end end
    tooltip:AddDoubleLine("  Instead of", shortName(best.name) .. " / " .. shortName(rest.name),
        0.95, 0.95, 0.95, 0.95, 0.95, 0.95)
    for _, a in ipairs(best.entries) do
        local b = byProfile[a.profile] or {}
        local function both(va, vb, ma, mb)
            local left, closeA = cell(va, ma, a.unsure)
            local right, closeB = cell(vb, mb, b.unsure)
            close = close or closeA or closeB or false
            return left .. " / " .. right
        end
        local label, shade = profileLabel(a.profile)
        local text, survival = both(a.value, b.value, a.margin, b.margin), both(a.survival, b.survival)
        local safe = finite(a.survival) or finite(b.survival)
        if named >= NAMED_RANGE and not SHORT[a.profile.label] then
            if safe then text = text .. "  (survival " .. survival .. ")" end
            tooltip:AddDoubleLine(label, text, shade, shade, shade, 0.6, 0.6, 0.6)
        else
            tooltip:AddDoubleLine(label, text, shade, shade, shade, 0.6, 0.6, 0.6)
            if safe then tooltip:AddDoubleLine("    Survival", survival, 0.6, 0.6, 0.6, 0.6, 0.6, 0.6) end
            local seen = {}
            for _, e in ipairs({ a, b }) do
                for _, sc in ipairs(type(e.scenarios) == "table" and e.scenarios or {}) do
                    local name = type(sc) == "table" and type(sc.label) == "string" and sc.label
                    if name and not seen[name] then
                        seen[name] = true
                        local va, vb = situation(a, name), b.value and situation(b, name) or 0
                        if math.abs(va) >= 0.05 or math.abs(vb) >= 0.05 then
                            if name:find("^underwater") then water = true end
                            tooltip:AddDoubleLine("    " .. (name:find("^vs ") and name or name:gsub("^%l", string.upper)),
                                both(a.value + va, b.value and b.value + vb), 0.6, 0.6, 0.6, 0.6, 0.6, 0.6)
                        end
                    end
                end
            end
        end
    end
    return close, water
end

local function zoneLine(cache)
    if type(cache.zone) == "string" and cache.combat_levels and #cache.combat_levels > 0 then
        return string.format("%s, level %s combat", cache.zone, table.concat(cache.combat_levels, "/"))
    end
end

local function showWorn(tooltip, cache, wornSlot, values, shown, outdated, shift, unsure)
    -- The worn item's own value per profile, then the best scored bag or bank upgrade where there is one.
    local count = read(tooltip.NumLines, tooltip)
    if not plain(count, "number") then return end
    tooltip:AddLine(" ")
    rendered[tooltip] = { key = shown, line = count + 2 }
    heading(tooltip, HEADING, unsure and "not confirmed" or "equipped")
    outdatedLine(tooltip, outdated, shift)
    if unsure then tooltip:AddLine(unsure, AMBER[1], AMBER[2], AMBER[3], true) end
    local notes, seen, rows, entries = {}, {}, 0, {}
    for i, profile in ipairs(cache.profiles) do
        local row = values[i]
        if type(row) == "table" then rows = rows + 1 end
        local v = type(row) == "table" and finite(row.value)
        if v then
            entries[#entries + 1] = { profile = profile, value = v, survival = row.survival,
                scenarios = row.scenarios }
        end
        for _, note in ipairs(type(row) == "table" and type(row.caveats) == "table" and row.caveats or {}) do
            if type(note) == "string" and note ~= "" then
                if not seen[note] then
                    seen[note] = {}
                    notes[#notes + 1] = note
                end
                local short = SHORT[profile.label] or tostring(profile.label)
                seen[note][#seen[note] + 1] = short
            end
        end
    end
    -- a caveat that holds for some pull sizes only names them
    for n, note in ipairs(notes) do
        if #seen[note] < rows then notes[n] = note .. " (" .. table.concat(seen[note], ", ") .. ")" end
    end
    local lo, hi = C.span(entries)
    if lo then tooltip:AddDoubleLine("  Item value", (rangeText(lo, hi)), 0.95, 0.95, 0.95, 1, 1, 1) end
    local close, water = drawRows(tooltip, entries, false, shift)
    ns.itemEnchants.worn(tooltip, cache, wornSlot, shift, rangeText)
    local best = bestUpgrades(cache, wornSlot)
    if next(best) and shift then
        tooltip:AddLine("Best upgrade", 1, 0.82, 0)
        for i, profile in ipairs(cache.profiles) do
            local up = best[i]
            if up then
                local label, shade = profileLabel(profile)
                close = upgradeLine(tooltip, label, { shade, shade, shade }, up, unsure) or close
            end
        end
    elseif next(best) then
        -- the largest gain over all pull sizes, and where
        local top, where
        for i, profile in ipairs(cache.profiles) do
            if best[i] and (not top or best[i].delta > top.delta) then
                top, where = best[i], SHORT[profile.label] or tostring(profile.label)
            end
        end
        upgradeLine(tooltip, "Best upgrade (" .. where .. ")", { 1, 0.82, 0 }, top, unsure)
    elseif shift then
        tooltip:AddLine("No scored upgrade in your saved bags", 0.6, 0.6, 0.6)
    end
    if shift then
        local zone = zoneLine(cache)
        if zone then tooltip:AddLine(zone, 0.75, 0.75, 0.75, true) end
        tooltip:AddLine(UNITS, 0.75, 0.75, 0.75, true)
        if close then tooltip:AddLine(UNCERTAIN_NOTE, 0.75, 0.75, 0.75, true) end
        if PAIRED[wornSlot] then tooltip:AddLine(PAIRED_NOTE, 0.75, 0.75, 0.75, true) end
        if water then tooltip:AddLine(WATER_NOTE, 0.75, 0.75, 0.75, true) end
        for _, note in ipairs(notes) do tooltip:AddLine(note, 0.80, 0.80, 0.80, true) end
    else
        tooltip:AddLine(HINT, 0.5, 0.5, 0.5)
    end
end

local function showLegacy(tooltip, cache, wornSlot, shown, outdated, shift, unsure)
    local close = false
    -- An older table without worn values: the best scored upgrade from the bags and bank, per profile.
    if type(cache.equipped[wornSlot]) ~= "table" then return end
    local count = read(tooltip.NumLines, tooltip)
    if not plain(count, "number") then return end
    tooltip:AddLine(" ")
    rendered[tooltip] = { key = shown, line = count + 2 }
    heading(tooltip, HEADING, unsure and "not confirmed" or "equipped")
    outdatedLine(tooltip, outdated, shift)
    if unsure then tooltip:AddLine(unsure, AMBER[1], AMBER[2], AMBER[3], true) end
    local best = bestUpgrades(cache, wornSlot)
    for i, profile in ipairs(cache.profiles) do
        local label, shade = profileLabel(profile)
        local up = best[i]
        if up then
            close = upgradeLine(tooltip, label, { shade, shade, shade }, up, unsure) or close
        else
            tooltip:AddDoubleLine(label, "no upgrade", shade, shade, shade, 0.6, 0.6, 0.6)
        end
    end
    if shift then
        local zone = zoneLine(cache)
        if zone then tooltip:AddLine(zone, 0.75, 0.75, 0.75, true) end
        tooltip:AddLine(UNITS, 0.75, 0.75, 0.75, true)
        if close then tooltip:AddLine(UNCERTAIN_NOTE, 0.75, 0.75, 0.75, true) end
        if PAIRED[wornSlot] then tooltip:AddLine(PAIRED_NOTE, 0.75, 0.75, 0.75, true) end
    else
        tooltip:AddLine(HINT, 0.5, 0.5, 0.5)
    end
end

local function omissions(tooltip, warnings, shift)
    for i, note in ipairs(warnings or {}) do
        if not shift and i > 1 then
            break
        end
        tooltip:AddLine(note, AMBER[1], AMBER[2], AMBER[3], true)
    end
end

-- The rating and the verdict on a candidate's rows, why, and what it compares with. Armor for another class never gets
-- the colour of an upgrade. compared is false when an amber line below already says what the rows compare with. best is
-- the better swap of a ring or trinket: the reason then says which item to replace.
local function verdictLines(tooltip, entries, incomplete, warn, compared, best)
    local word, tone, why = C.verdict(entries, incomplete)
    if word then
        if best then why = C.pairAdvice(best, tone, why) end
        local color = TONES[warn and tone == "up" and "open" or tone]
        local lo, hi = C.span(entries)
        tooltip:AddLine((rangeText(lo, hi, true)) .. "  " .. word, color[1], color[2], color[3], true)
        if why then tooltip:AddLine(why, 0.81, 0.77, 0.73, true) end
    end
    if compared then tooltip:AddLine("Compared with " .. C.comparedNames(entries), 0.6, 0.6, 0.6, true) end
end

-- Whether the tooltip shows an item that a group can still share out: a roll, or loot in an open corpse or chest.
local function onGroupLoot(tooltip)
    local info = read(tooltip.GetPrimaryTooltipInfo, tooltip)
    local getter = plain(info, "table") and plain(info.getterName, "string") and info.getterName
    return getter == "GetLootRollItem" or getter == "GetLootItem" and read(IsInGroup) == true
end

-- Whose loot it is, kept apart from how good it is: armor meant for another class, or on a roll the group's agreement.
local function etiquette(tooltip, warn)
    if not warn and not onGroupLoot(tooltip) then return end
    heading(tooltip, ETIQUETTE)
    if warn then tooltip:AddLine(warn[1], warn[2], warn[3], warn[4], true)
    else tooltip:AddLine("Follow your group's loot agreement.", 0.81, 0.77, 0.73, true) end
end

local function addNote(extra, seen, note)
    if type(note) == "string" and note ~= "" and not seen[note] then
        seen[note] = true
        extra[#extra + 1] = { note, 0.80, 0.80, 0.80 }
    end
end

local function showCandidate(tooltip, data, cache, link, key, shown, item, listed, baseline, shift, unknownPlayer)
    -- The PC indexes winning sets by the full variant key. A unique-equipped conflict
    -- can make one piece legal only when another slot changes in the same set.
    local uses = baseline == true and type(cache.loadouts) == "table" and cache.loadouts[key]
    if type(uses) ~= "table" or type(uses.summary) ~= "string" then uses = nil end
    if not cache.profiles[1] and not uses then return end
    local scores, why, estimated, stale, warnings, preview, twoHand, other, barred
    if item then
        scores = item.scores
    elseif uses then
        why = { "No separate swap score for this item." }
    else
        scores, why, warnings, preview, twoHand, other, barred = approximate(link, data, cache)
        why = why and MSG[why]
        estimated = scores ~= nil
        local saved = savedSince(cache, key)
        if saved == "newer" then
            if scores then stale = true else why = MSG.stale end
        elseif saved == "same" then
            if why == MSG.unsaved then why = nil end   -- saved, but the build skipped it
        end
    end
    if not (scores or why or (warnings and warnings[1])) then return end
    local count = read(tooltip.NumLines, tooltip)
    if not plain(count, "number") then return end
    tooltip:AddLine(" ")
    rendered[tooltip] = { key = shown, line = count + 2 }
    local warn = offType(link)
    if not scores then
        heading(tooltip, HEADING, "FPL")
        showSets(tooltip, uses, shift)
        if uses and not shift then tooltip:AddLine(HINT, 0.5, 0.5, 0.5) end
        if why then addMessage(tooltip, why, shift)
        elseif not shift then tooltip:AddLine(HINT, 0.5, 0.5, 0.5) end
        omissions(tooltip, warnings, shift)
        etiquette(tooltip, warn)
        return
    end
    local best, rest = C.bothSlots(cache, key, item or { scores = scores, other = other, barred = barred })
    local rows, sameName, _, oldNote, wornGuess
    if best then rows, sameName, oldNote, wornGuess = best.rows, true, best.note, best.guess
    else rows, sameName, _, oldNote, wornGuess = comparisonRows(cache, key, scores, twoHand) end
    local restNote = rest and rest.note ~= oldNote and rest.note or nil
    if unknownPlayer then
        oldNote, restNote = unknownPlayer, nil
        for _, option in ipairs({ { rows = rows }, rest }) do
            for _, row in pairs(option.rows or {}) do row.unsure = true end
            for _, entry in ipairs(option.entries or {}) do entry.unsure = true end
        end
        for _, entry in ipairs(best and best.entries or {}) do entry.unsure = true end
    end
    heading(tooltip, HEADING, "FPL")
    local entries = best and best.entries or C.entriesOf(cache, rows, sameName)
    verdictLines(tooltip, entries, estimated and warnings and warnings[1] ~= nil, warn,
        not best and entries[1] and not (oldNote and oldNote:find("ompared with", 1, true)), best)
    outdatedLine(tooltip, baseline == false, shift)
    if oldNote then tooltip:AddLine(oldNote, AMBER[1], AMBER[2], AMBER[3], true) end
    if restNote then tooltip:AddLine(restNote, AMBER[1], AMBER[2], AMBER[3], true) end
    local close, water, columns = false, false, shift and rest and not rest.barred
    if columns then close, water = drawColumns(tooltip, cache, best, rest)
    else
        if best then drawSwaps(tooltip, best, rest) end
        if shift or not best then close, water = drawRows(tooltip, entries, true, shift) end
    end
    local enchantNote = not twoHand and ns.itemEnchants.candidate(tooltip, cache, link, rows, rangeText)
    showSets(tooltip, uses, shift)
    if stale then tooltip:AddLine(MSG.stale[1], AMBER[1], AMBER[2], AMBER[3], true) end
    if estimated then
        tooltip:AddLine(preview and "Modeled effect estimate" or "Estimate from stats only", AMBER[1], AMBER[2], AMBER[3])
        omissions(tooltip, warnings, shift)
    end
    if not shift then
        etiquette(tooltip, warn)
        tooltip:AddLine(HINT, 0.5, 0.5, 0.5)
        return
    end
    local extra = {}
    if enchantNote then extra[#extra + 1] = { enchantNote, 0.75, 0.75, 0.75 } end
    if listed then extra[#extra + 1] = { LISTED, 0.75, 0.75, 0.75 } end
    for _, guess in ipairs({ wornGuess or rest and rest.guess, wornGuess and rest and rest.guess }) do
        extra[#extra + 1] = { guess.name .. " is not in the score table: its value is estimated from its stats.",
            0.75, 0.75, 0.75 }
        for _, note in ipairs(guess.warnings or {}) do
            extra[#extra + 1] = { guess.name .. " - " .. note, AMBER[1], AMBER[2], AMBER[3] }
        end
    end
    if stale then extra[#extra + 1] = { MSG.stale[2], 0.8, 0.8, 0.8 } end
    local zone = zoneLine(cache)
    if zone then extra[#extra + 1] = { zone, 0.75, 0.75, 0.75 } end
    extra[#extra + 1] = { UNITS, 0.75, 0.75, 0.75 }
    if columns then extra[#extra + 1] = { PAIR_NOTE, 0.75, 0.75, 0.75 } end
    if close then extra[#extra + 1] = { columns and MARK_NOTE or UNCERTAIN_NOTE, 0.75, 0.75, 0.75 } end
    if water then extra[#extra + 1] = { WATER_NOTE, 0.75, 0.75, 0.75 } end
    local seen = {}
    for _, list in ipairs({ best and best.scores or scores, rest and rest.scores }) do
        for i = 1, #cache.profiles do
            local row = list[i]
            if row then
                addNote(extra, seen, row.caveat)
                for _, note in ipairs(type(row.caveats) == "table" and row.caveats or {}) do addNote(extra, seen, note) end
            end
        end
    end
    for _, line in ipairs(extra) do tooltip:AddLine(line[1], line[2], line[3], line[4], true) end
    etiquette(tooltip, warn)
end

local function onItem(tooltip, data)
    if not plain(tooltip, "table") or not plain(data, "table") or read(tooltip.IsForbidden, tooltip) then return end
    local name = read(tooltip.GetName, tooltip)
    if not shownTips[name] or not C.tooltipsOn() then return end
    local primary = read(tooltip.GetPrimaryTooltipData, tooltip)
    if plain(primary, "table") and not rawequal(primary, data) then
        if plain(primary.id, "number") and plain(data.id, "number") and primary.id ~= data.id then return end
        if plain(primary.hyperlink, "string") and plain(data.hyperlink, "string")
            and itemKey(primary.hyperlink) ~= itemKey(data.hyperlink) then return end
    end
    local cache = FPLGearScores
    if type(cache) ~= "table" or cache.schema ~= 1 or type(cache.items) ~= "table"
        or type(cache.profiles) ~= "table" or type(cache.equipped) ~= "table" then return end
    local link = displayedLink(tooltip, data)
    local key = itemKey(link)
    if not key or E.professionOnly(key) then return end
    -- The character pane names its slot; that wins over a bag copy of the same item in the table.
    local wornSlot = inventorySlot(tooltip)
    -- The pane shows what is worn now. When that is not the item the table was built with, score it as a
    -- candidate instead of showing the old item's own values under its name.
    if wornSlot and not (type(cache.equipped[wornSlot]) == "table" and cache.equipped[wornSlot].key == key) then
        wornSlot = nil
    end
    local item = not wornSlot and cache.items[key] or nil
    if not cache.profiles[1] and (wornSlot or type(cache.loadouts) ~= "table" or not cache.loadouts[key]) then return end
    -- unsure: why the scores can't be tied to what is worn now, as the amber line that says so.
    local unsure
    if wornSlot == nil and not item then
        wornSlot = wornSlotOf(key, cache)
        local worn = wornSlot and stillWorn(key, wornSlot)
        if worn == false then wornSlot, item = nil, takenOff(cache, wornSlot)
        elseif wornSlot and worn == nil then unsure = NOT_CONFIRMED end
    end
    local listed = not wornSlot and not item and catalogItem(cache, key)
    if listed then item = listed end
    if wornSlot == false or wornSlot == 4 or wornSlot == 19 then return end -- shirt and tabard have no scores
    local shown = wornSlot and key .. "@" .. wornSlot or key
    -- A worn item's own values per profile (score tables built since worn values were added).
    local values = wornSlot and type(cache.equipped[wornSlot]) == "table" and cache.equipped[wornSlot].scores
    if type(values) ~= "table" or next(values) == nil then values = nil end
    local old = rendered[tooltip]
    if old and old.key == shown and lineText(name, old.line) == HEADING then return end
    -- Scores built for an earlier level, gear or talents still show, with a note: the PC rebuilds them at the next
    -- save, and an older score is more use than none.
    local guid = read(UnitGUID, "player")
    if plain(guid, "string") and guid ~= cache.character_guid then return end   -- another character's table
    if not plain(guid, "string") then unsure = UNKNOWN_PLAYER end
    local baseline = matchesBaseline(cache)
    local outdated = baseline == false
    local shift = read(IsShiftKeyDown) == true
    if values then
        showWorn(tooltip, cache, wornSlot, values, shown, outdated, shift, unsure)
    elseif wornSlot then
        showLegacy(tooltip, cache, wornSlot, shown, outdated, shift, unsure)
    else
        showCandidate(tooltip, data, cache, link, key, shown, item, listed, baseline, shift, unsure)
    end
end

-- For the equipment page (GearView.lua).
ns.itemScores = { baseline = checkBaseline, newerRecords = newerRecords, rangeText = rangeText, TONES = TONES,
    RELOAD_AGAIN = RELOAD_AGAIN, UNCERTAIN = UNCERTAIN }

local processor = TooltipDataProcessor
local itemType = Enum and Enum.TooltipDataType and Enum.TooltipDataType.Item
if processor and type(processor.AddTooltipPostCall) == "function" and itemType ~= nil then
    processor.AddTooltipPostCall(itemType, onItem)
    local frame = CreateFrame("Frame")
    for _, event in ipairs({ "PLAYER_LOGIN", "PLAYER_ENTERING_WORLD", "PLAYER_LEVEL_UP", "PLAYER_EQUIPMENT_CHANGED",
        "TRAIT_CONFIG_UPDATED", "PLAYER_TALENT_UPDATE", "CHARACTER_POINTS_CHANGED", "ACTIVE_TALENT_GROUP_CHANGED",
        "PLAYER_SPECIALIZATION_CHANGED", "SPELLS_CHANGED", "PLAYER_REGEN_ENABLED", "UNIT_INVENTORY_CHANGED" }) do
        pcall(frame.RegisterEvent, frame, event)
    end
    frame:SetScript("OnEvent", function(_, event, unit)
        -- No redraw on Shift: calling RefreshData from addon code can taint Blizzard's tooltip. The game
        -- rebuilds the tooltip on the next hover, and the Shift lines show then.
        -- Leaving combat retries deferred reads. Any talent event during combat already cleared talentsOK.
        if event == "PLAYER_EQUIPMENT_CHANGED" or event == "PLAYER_REGEN_ENABLED" then markDirty(true)
        elseif event == "UNIT_INVENTORY_CHANGED" then if unit == "player" then markDirty(true) end
        else markDirty() end
    end)
end
