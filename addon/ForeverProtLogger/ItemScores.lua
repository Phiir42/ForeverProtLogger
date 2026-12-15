-- The installed addon can include a local FPLGearScores table. Read it on demand.
-- The hover tooltip and the chat link window. The comparison tooltips (ShoppingTooltip1/2) get no lines: the
-- hovered item's rows already compare it with the worn item.
local shownTips = { GameTooltip = true, ItemRefTooltip = true }
local scoreHeader = "FPL upgrade score"
local valueHeader = "FPL item value"         -- a worn item, when the table holds its own value
-- Short names for the gear score profiles; a boss profile keeps the boss's name.
local SHORT = { ["1 attacker"] = "Single target", ["2-4 attackers"] = "2-4 mobs", ["5+ attackers"] = "5+ mobs" }
local rendered = setmetatable({}, { __mode = "k" })
-- baselineWhy is the first line of the note when baselineOK is false: what changed since the table was built.
local baselineOK, baselineWhy
-- The talent half of the check, kept apart: only a talent, level or login event can change it, while gear
-- events come with every bag change. talentsFor is the score table's talents it answered for; nil = ask again.
local talentsOK, talentsFor
local function plain(value, kind)
    return type(value) == kind and not (issecretvalue and issecretvalue(value))
end

local function read(fn, ...)
    if type(fn) ~= "function" then return nil end
    local ok, value = pcall(fn, ...)
    if ok and not (issecretvalue and issecretvalue(value)) then return value end
end

-- Keep the enchant, gem positions, suffix, instance context and bonus/modifier
-- fields. The unique ID, viewer level/spec and owner GUID are display metadata.
-- Keep this in step with the Python score generator's item key.
local function parseKey(link)
    local payload = link:match("|Hitem:([^|]+)|h") or link:match("^item:([^|]+)$")
    if not payload then return nil end
    local fields = {}
    for value in (payload .. ":"):gmatch("([^:]*):") do fields[#fields + 1] = value end
    local id = tonumber(fields[1])
    if not id or id <= 0 then return nil end
    local result = {}
    for i = 1, 7 do
        local value = fields[i]
        local n = value and value ~= "" and tonumber(value) or 0
        if value and value ~= "" and not tonumber(value) then return nil end
        result[i] = tostring(n)
    end
    local n = 7
    for i = 11, #fields do
        local value = fields[i]
        if not value:match("^Player%-") then
            n = n + 1
            result[n] = value == "" and "0" or value
        end
    end
    while n > 7 and result[n] == "0" do
        result[n], n = nil, n - 1
    end
    return "item:" .. table.concat(result, ":")
end

-- Each link's key, parsed once: the gear check runs over the 17 worn links after every inventory event, and a
-- tooltip asks for its link's key two or three times. false marks a link that has no key. Emptied at 256 links.
local keys, keyCount = {}, 0
local function itemKey(link)
    if not plain(link, "string") then return nil end
    local key = keys[link]
    if key == nil then
        if keyCount >= 256 then keys, keyCount = {}, 0 end
        key = parseKey(link) or false
        keys[link], keyCount = key, keyCount + 1
    end
    return key or nil
end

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
local UNITS = "Values in Stamina equivalents"
-- A score no larger than its margin is no real difference: the margin is the error of each stat's value measured on
-- whole dungeon runs predicted before they were played (model/encounter_scores.py WEIGHT_ERROR).
local WITHIN_NOTE = "Grey values with \194\177 are within the error measured on dungeon runs predicted in advance:"
    .. " no real difference"
local PLUS_MINUS = "\194\177"
-- Two margins of one comparison, taken as independent; nil when either is unknown.
local function addMargins(a, b)
    a, b = tonumber(a), tonumber(b)
    if a and b then return math.sqrt(a * a + b * b) end
end
local function within(delta, margin)
    margin = tonumber(margin)
    return margin and margin >= 0.05 and math.abs(delta) <= margin
end
-- The table keeps one slot per candidate and pull size: the one it scores best in.
local PAIRED = { [11] = true, [12] = true, [13] = true, [14] = true }
local PAIRED_NOTE = "A ring or trinket counts for the slot it scores best in"
local WATER_NOTE = "Underwater rows: the score in a fight in water, where this swap changes your swim speed"
local SLOT_NAMES = { "head", "neck", "shoulder", nil, "chest", "waist", "legs", "feet", "wrist", "hands",
    "ring", "ring", "trinket", "trinket", "back", "main hand", "off hand", "ranged" }
local HINT = "Hold Shift for details"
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

local function checkBaseline(cache)
    local guid = read(UnitGUID, "player")
    local level = read(UnitLevel, "player")
    if not plain(guid, "string") or not plain(level, "number") then return nil end
    if guid ~= cache.character_guid then return false, "Built for another character." end
    if level ~= cache.level then
        return false, string.format("Scored at level %s; you are level %d now.", tostring(cache.level), level)
    end
    if type(GetInventoryItemLink) ~= "function" then return nil end
    for slot = 1, 18 do
        if slot ~= 4 then -- shirt
            local ok, link = pcall(GetInventoryItemLink, "player", slot)
            if not ok or (issecretvalue and issecretvalue(link)) then return nil end
            local equipped = cache.equipped[slot]
            local key = itemKey(link)
            if link ~= nil and not key then return nil end
            if not link and equipped then
                local id = read(GetInventoryItemID, "player", slot)
                if id == tonumber(equipped.key:match("^item:(%d+)")) then return nil end
            end
            if key ~= (equipped and equipped.key or nil) then
                return false, "Scored before you changed your " .. SLOT_NAMES[slot] .. " item."
            end
        end
    end
    if talentsFor ~= cache.talents then talentsOK, talentsFor = nil, cache.talents end
    -- Check the active configuration before reusing a node scan. Staging can change without an event.
    local config = read(C_ClassTalents and C_ClassTalents.GetActiveConfigID)
    if not plain(config, "number") or not C_Traits or type(cache.talents) ~= "table" then return nil end
    local talentsWhy = "Scored before your talents changed."
    if config ~= cache.talents.config_id then talentsOK = nil; return false, talentsWhy end
    if read(C_Traits.ConfigHasStagedChanges, config) == true then return nil end
    if talentsOK == nil then talentsOK = talentsMatch(cache.talents, config) end
    return talentsOK, talentsOK == false and talentsWhy or nil
end

local function matchesBaseline(cache)
    if baselineOK == nil and not read(InCombatLockdown) then baselineOK, baselineWhy = checkBaseline(cache) end
    return baselineOK
end

function FPLShowGear(say, goal, encounter)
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
    if current == false then say(why .. " " .. RELOAD_AGAIN) end
    say(cache.zone .. " on land, " .. goal .. " sets from snapshot #" .. cache.snapshot_id
        .. (cache.bank_time and " and saved bank." or "."))
    if goal == "mana" then say("Most ending mana with at least 95% of equipped threat on average.") end
    local db = ForeverProtLoggerDB or {}
    local bank = db.bank or {}
    local snapshots = db.snapshots or {}
    local latest = snapshots[#snapshots]
    if (latest and tonumber(latest.id) and tonumber(latest.id) > cache.snapshot_id)
        or (tonumber(bank.time) or 0) > (cache.bank_time or 0) then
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

-- A chat link of a worn item: the first slot that holds this item variant.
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
    for _, item in pairs(cache.items) do
        local scores = type(item) == "table" and item.scores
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

-- Tooltip percentages override the rating for the same stat, as in fpl_items.py.
local equipPatterns = {
    { "Improves your chance to hit by ([%d.]+)%%", "Hit (1%)" },
    { "chance to [Pp]arry an attack by ([%d.]+)%%", "Parry (1%)" },
    { "chance to [Dd]odge an attack by ([%d.]+)%%", "Dodge (1%)" },
    { "chance to block attacks with a shield by ([%d.]+)%%", "Block (1%)" },
    { "chance to get a critical strike by ([%d.]+)%%", "Crit (1%)" },
    { "chance to get a critical strike with all spells and attacks by ([%d.]+)%%", "Crit (1%)" },
    { "to be dodged or parried by ([%d.]+)%%", "Expertise (1%)" },
    { "Increased Defense %+(%d+)", "Defense" },
    { "[Bb]lock [Vv]alue of your shield by (%d+)", "Block value" },
    { "damage and healing done by magical spells and effects by up to (%d+)", "Spell power" },
    { "damage done by up to (%d+) for all magical spells", "Spell power" },
    { "damage done by Holy spells and effects by up to (%d+)", "Spell power" },
    { "^Equip: Restores (%d+) [Mm]ana per 5 sec", "MP5" },
    { "Equip: %+(%d+) Attack Power", "Attack power" },
}

-- Buff words of proc and use lines, in the model's stat names (model/item_effects.py STAT_WORDS).
local buffWords = {
    ["attack power"] = "Attack power", strength = "Strength", agility = "Agility", stamina = "Stamina",
    intellect = "Intellect", spirit = "Spirit", armor = "Armor", defense = "Defense", ["block value"] = "Block value",
    ["chance to parry attacks"] = "Parry (1%)", ["chance to dodge attacks"] = "Dodge (1%)",
    ["chance to block attacks"] = "Block (1%)", ["spell damage and healing"] = "Spell power",
    ["spell damage"] = "Spell power", ["damage and healing done by magical spells and effects"] = "Spell power",
}
local POSITIVE, NEGATIVE, NEUTRAL = { 0.25, 1, 0.40 }, { 1, 0.45, 0.38 }, { 0.6, 0.6, 0.6 }
-- One "Best upgrade" row: green, or grey with its margin when the gain is within the measured error.
local function upgradeLine(tooltip, label, labelColor, up)
    local close = within(up.delta, up.margin)
    local text, color = string.format("+%.1f %s", up.delta, shortName(up.name)), POSITIVE
    if close then
        text = string.format("+%.1f %s%.1f %s", up.delta, PLUS_MINUS, up.margin, shortName(up.name))
        color = NEUTRAL
    end
    tooltip:AddDoubleLine(label, text, labelColor[1], labelColor[2], labelColor[3], color[1], color[2], color[3])
    return close
end

-- Item effects on items outside the table: the common forms of model/item_effects.py. A proc on your hits, harmful
-- spells, the swings that reach you or your blocks, or a use effect, that gives stats, deals damage, heals or returns
-- mana. Each profile carries its event rates (effect_rates, per second) and the Stamina-equivalent value of one unit
-- of each item channel (effect_weights); cache.effect_defaults holds the rates a tooltip without a number takes.
local ALL_STATS = { "Strength", "Agility", "Stamina", "Intellect", "Spirit" }
local TRIGGERS = {
    { "^Chance on hit to ", "hit" }, { "^Chance on hit:? ", "hit" }, { "^Equip: Chance on hit:? ", "hit" },
    { "^Equip: Chance on melee attack to ", "hit" },
    { "^Equip: Chance on melee autoattack and spellcast to ", "attack" },
    { "^Equip: Dealing damage has a chance to ", "attack" },
    { "^Equip: Chance on harmful spellcast to ", "spell" },
    { "^Equip: Has an? ([%d.]+)%% chance when struck in %a+ [ot][fo] ", "struck" },
    { "^Equip: When struck in combat,? has an? ([%d.]+)%% chance [ot][fo] ", "struck" },
    { "^Equip: When struck in combat,? has a chance to ", "struck" },
    { "^Equip: When struck in combat,? ", "struck" },
    { "^Equip: Chance on block to ", "block" },
    { "^Use: ", "use" },
}
local GERUNDS = { restoring = "restore", healing = "heal", dealing = "deal", causing = "cause",
    increasing = "increase", granting = "grant" }
local TIME_UNITS = { sec = 1, min = 60, hr = 3600, hrs = 3600 }

local function cooldownOf(t)
    local n, unit = t:match("%(([%d.]+) (%a+) [Cc]ooldown%)")
    if n then return tonumber(n) * (TIME_UNITS[unit:lower()] or 1), t:gsub("%s*%b()%s*$", "") end
    return 0, t
end

local function readEffect(t, id, cache)
    local cd
    cd, t = cooldownOf(t)
    local trigger, chance, rest
    for _, rule in ipairs(TRIGGERS) do
        local s, e, pct = t:find(rule[1])
        if s then
            trigger, chance, rest = rule[2], pct and tonumber(pct) / 100, t:sub(e + 1)
            break
        end
    end
    if not trigger then return end
    rest = rest:gsub("%.$", "")
    local word = rest:match("^(%a+) ")
    if word and GERUNDS[word] then rest = GERUNDS[word] .. rest:sub(#word + 1) end
    rest = rest:gsub("^giving you (%d+) [Mm]ana", "restore %1 mana")
    local cds = cache.struck_cooldowns
    if cd == 0 and type(cds) == "table" then cd = tonumber(cds[id]) or 0 end
    local e = { trigger = trigger, chance = chance, cooldown = cd, sd = 0 }
    -- No number on the tooltip: the item's known Forever rate (config/proc_rates.yaml), else the default rate
    -- with its wide error (item_effects.RATE_SD).
    local d = type(cache.effect_defaults) == "table" and cache.effect_defaults or {}
    local known = type(cache.proc_rates) == "table" and cache.proc_rates[id]
    if not chance and trigger ~= "use" then
        if type(known) == "table" and (tonumber(known.ppm) or tonumber(known.chance)) then
            e.ppm, e.chance, e.known = tonumber(known.ppm), tonumber(known.chance), true
            e.sd = tonumber(known.sd) or 0
        else
            e.sd = tonumber(d.default_rate_sd) or 0
        end
    end
    local what, v, pct, n, unit = rest:match("^[Ii]ncreas%a* (.-) by ([%d.]+)(%%?) for (%d+) (%a+)")
    if what then
        what = what:lower():gsub("^your ", ""):gsub("^up to ", "")
        local stats = what == "all stats" and ALL_STATS or { buffWords[what] }
        if not stats[1] or (pct == "%") ~= (stats[1]:find("(1%)", 1, true) ~= nil) or not TIME_UNITS[unit] then return end
        e.kind, e.stats, e.amount, e.seconds = "stats", stats, tonumber(v), tonumber(n) * TIME_UNITS[unit]
        return e
    end
    local low, high, school = rest:match("(%d+) to (%d+) (%a+) damage")
    if not low then
        low, school = rest:match("(%d+) (%a+) damage")
        if not low then low = rest:match("for (%d+) damage"); school = "Physical" end
    end
    if low and not rest:find("every") then
        e.kind, e.school = "damage", school
        e.amount = high and (tonumber(low) + tonumber(high)) / 2 or tonumber(low)
        return e
    end
    low, high = rest:match("[Hh]eals? [%a ]-for (%d+) to (%d+)")
    if not low then low = rest:match("[Hh]eals? [%a ]-for (%d+)") end
    if not low then low, high = rest:match("^[Rr]estores? (%d+) to (%d+) health") end
    if not low then low = rest:match("^[Rr]estores? (%d+) health") end
    if low then
        e.kind, e.amount = "heal", high and (tonumber(low) + tonumber(high)) / 2 or tonumber(low)
        return e
    end
    low, high = rest:match("^[Rr]estores? (%d+) to (%d+) [Mm]ana")
    if not low then low = rest:match("^[Rr]estores? (%d+) [Mm]ana$") or rest:match("^[Rr]estores? (%d+) [Mm]ana to you$") end
    if low then
        e.kind, e.amount = "mana", high and (tonumber(low) + tonumber(high)) / 2 or tonumber(low)
        return e
    end
    n = rest:match("(%d*) ?extra attacks?")
    if n and trigger ~= "use" then
        e.kind, e.amount = "extra", tonumber(n) or 1
        return e
    end
end

local OPPORTUNITY = { hit = "hits", attack = "attacks", spell = "spells", struck = "struck", block = "blocks" }
local FALLBACK = { attack = "attack_chance", spell = "spell_chance", struck = "struck_chance", block = "block_chance" }

-- Procs (or uses) a second, as item_effects.proc_rate: a cooldown after each proc.
local function effectRate(e, r, d)
    if e.trigger == "use" then
        if e.cooldown <= 0 then return 0 end
        return math.min(1, (tonumber(r.interval) or 92) / e.cooldown) / (tonumber(r.t_pull) or 37)
    end
    local opportunity = tonumber(r[OPPORTUNITY[e.trigger]]) or 0
    local chance = e.chance
    if not chance and e.trigger == "struck" and e.kind == "damage" then chance = 1 end
    if not chance and e.ppm then chance = e.ppm * (tonumber(r.weapon_speed) or 2) / 60 end
    if not chance then
        if e.trigger == "hit" then chance = (tonumber(d.hit_ppm) or 1.95) * (tonumber(r.weapon_speed) or 2) / 60
        else chance = tonumber(d[FALLBACK[e.trigger]]) or 0 end
    end
    local raw = opportunity * chance
    return raw / (1 + raw * e.cooldown)
end

local function effectUptime(e, r, d)
    local secs = e.seconds or tonumber(d.buff_seconds) or 30
    local t = tonumber(r.t_pull) or 37
    if e.trigger == "use" then
        if e.cooldown <= 0 then return 0 end
        return math.min(1, (tonumber(r.interval) or 92) / e.cooldown) * math.min(secs, t) / t
    end
    local p = effectRate(e, r, d)
    if p <= 0 then return 0 end
    if e.cooldown >= secs then return math.min(1, p * secs) end
    return 1 - math.exp(-p / math.max(1e-9, 1 - p * e.cooldown) * secs)
end

-- Stats the effect adds in this profile, and its value through the item channels (Stamina equivalents).
local CHANNEL = { Physical = "Item physical damage per s", Holy = "Item Holy damage per s" }
local function effectValue(e, profile, cache, stats)
    local r = type(profile.effect_rates) == "table" and profile.effect_rates
    if not r then return 0, false end
    local d = type(cache.effect_defaults) == "table" and cache.effect_defaults or {}
    local w = type(profile.effect_weights) == "table" and profile.effect_weights or {}
    local weights = profile.weights or {}
    if e.kind == "stats" then
        local up, worth = effectUptime(e, r, d), 0
        for _, stat in ipairs(e.stats) do
            stats[stat] = (stats[stat] or 0) + e.amount * up
            worth = worth + e.amount * up * (tonumber(weights[stat]) or 0)
        end
        return 0, true, worth
    end
    local rate = effectRate(e, r, d)
    if e.kind == "mana" then
        stats.MP5 = (stats.MP5 or 0) + e.amount * rate * 5
        return 0, true, e.amount * rate * 5 * (tonumber(weights.MP5) or 0)
    end
    local channel, amount = nil, e.amount * rate
    if e.kind == "damage" then channel = CHANNEL[e.school] or "Item magic damage per s"
    elseif e.kind == "heal" then
        channel, amount = "Use healing per s", amount * (tonumber(d.heal_efficiency) or 0.6)
    elseif e.kind == "extra" then
        local hits = tonumber(r.hits) or 0
        channel, amount = "Extra attack chance", hits > 0 and e.amount * rate / hits or 0
    end
    local per = tonumber(w[channel])
    if not per then return 0, false, 0 end
    return amount * per, true, amount * per
end

local function previewStats(link, data, cache)
    if not (C_Item and C_Item.GetItemInfo and C_Item.GetItemStats) then return end
    local ok, name, _, _, _, level, _, _, _, loc, _, _, _, _, _, _, setID = pcall(C_Item.GetItemInfo, link)
    if not ok or not plain(name, "string") or not plain(loc, "string") then return end
    local slots = cache.slots and cache.slots[loc]
    if loc == "INVTYPE_2HWEAPON" then slots = {16} end
    if type(slots) ~= "table" or not slots[1] then return end
    if not plain(data.lines, "table") or #data.lines == 0 then return nil, MSG.unsaved end
    local raw = read(C_Item.GetItemStats, link)
    if not plain(raw, "table") then return nil, MSG.unsaved end
    local id, ench, g1, g2, g3, g4 = itemKey(link):match("^item:(%d+):(%d+):(%d+):(%d+):(%d+):(%d+):")
    local preview = cache.previews and cache.previews[tonumber(id)]
    local stats, printed, notes, seen, twice, effects = {}, {}, {}, {}, {}, {}
    local function note(t)
        if not seen[t] then notes[#notes+1], seen[t] = t, true end
    end
    if plain(level, "number") and level > cache.level then note("Requires level " .. level) end
    if plain(setID, "number") and setID > 0 then note("Not counted: candidate set bonuses") end
    if ench ~= "0" then note("Enchant not evaluated separately") end
    if g1 ~= "0" or g2 ~= "0" or g3 ~= "0" or g4 ~= "0" then note("Gems not evaluated separately") end
    if loc == "INVTYPE_SHIELD" or loc == "INVTYPE_HOLDABLE" or loc == "INVTYPE_2HWEAPON" then
        note("Not counted: shield mechanics and special effects on worn hand gear")
    end
    local unique, matched, block, speed, dps
    for _, line in ipairs(data.lines) do
        if not plain(line, "table") then return nil, MSG.unsaved end
        if issecretvalue and (issecretvalue(line.leftText) or issecretvalue(line.rightText)) then return nil, MSG.unsaved end
        local t = plain(line.leftText, "string") and line.leftText:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "") or ""
        local low, high = t:match("^(%d+) %- (%d+) Damage$")
        if low and loc:find("WEAPON") and plain(line.rightText, "string") then
            speed = tonumber((line.rightText:match("^Speed ([%d.]+)$")))
            if speed and speed > 0 then dps = (tonumber(low) + tonumber(high)) / (2 * speed) end
        end
        if t:find("^Unique") then
            unique = true
            if t:find(":") then note("Check unique group limits") end
        elseif t:find("^Classes:") or (t:find("^Requires ") and not t:find("^Requires Level %d+$")) then
            note(t)
        elseif t:find("Set:") then note("Not counted: candidate set bonuses")
        elseif t:find("[Ss]ocket") or t:find("^Enchanted:") then note("Not evaluated separately: " .. t)
        elseif preview and t == preview.text then matched = true
        elseif t:find("^Equip:") or t:find("^Use:") or t:find("^Chance on") then
            local found
            if t:find("^Equip:") then
                for _, pair in ipairs(equipPatterns) do
                    local v = tonumber((t:match(pair[1] .. "%.?$")))
                    if v then
                        printed[pair[2]] = (printed[pair[2]] or 0) + v
                        found = true
                        break
                    end
                end
            end
            if not found then
                local e = readEffect(t, tonumber(id), cache)
                if e then
                    effects[#effects + 1] = e
                    if not e.chance and not e.known and e.trigger ~= "use" then
                        note("Assumed proc rate: " .. t:gsub("^Equip: ", ""):gsub("^Chance on hit:? ", ""):gsub("^to ", ""))
                    end
                    found = true
                end
            end
            if not found then note("Not counted: " .. t) end
        elseif t:match("^%d+ Block$") then block = tonumber(t:match("^%d+")) end
        local c = line.leftColor
        if plain(c, "table") and plain(c.r, "number") and plain(c.g, "number") and plain(c.b, "number")
            and c.r > 0.85 and c.g < 0.25 and c.b < 0.25 then note("Check equip requirements") end
    end
    for _, token in ipairs(cache.item_stats_twice or {}) do twice[token] = true end
    for token, v in pairs(raw) do
        if not plain(token, "string") or not plain(v, "number") then return nil, MSG.unsaved end
        local rating = cache.ratings and cache.ratings[token]
        local stat = (cache.item_stats or {})[token]
        if rating then stat, v = rating.stat, v / rating.per end
        if stat then stats[stat] = (stats[stat] or 0) + v
        elseif v ~= 0 and not twice[token] and not (dps and token == "ITEM_MOD_DAMAGE_PER_SECOND_SHORT") then
            local label = _G[token]
            note("Not counted: " .. (plain(label, "string") and label or token) .. " " .. v)
        end
    end
    for stat, v in pairs(printed) do stats[stat] = v end
    if block then stats["Block value"] = (stats["Block value"] or 0) + block end
    if matched and not next(stats) and not next(notes) then return { preview = preview.scores } end
    if matched then note("Not counted: " .. preview.text) end
    if loc:find("WEAPON") and not dps then note("Not counted: weapon damage and speed on both items") end
    -- An item with nothing the scores read still gets a value: what you lose by taking the worn item off, with
    -- its effects named as not counted (Chris, 2026-12-14: never leave a score blank).
    return { slots = slots, stats = stats, notes = notes, note = note, twoHand = loc == "INVTYPE_2HWEAPON",
        unique = unique and id, speed = speed, dps = dps, effects = effects,
        bare = not next(stats) and not dps and not effects[1] }
end

local function approximate(link, data, cache)
    local item, why, warnings = previewStats(link, data, cache)
    if not item then return nil, why, warnings end
    if item.preview then return item.preview, nil, {}, true end
    local scores = {}
    for i, profile in ipairs(cache.profiles) do
        local best
        local weights, value, counted = profile.weights or {}, 0, false
        -- The survival part alone, from the survival weights; nil when a part of the comparison has none (weapon
        -- damage and speed are scored as one blended value).
        local sw = type(profile.survival_weights) == "table" and profile.survival_weights or nil
        local surv = sw and 0 or nil
        -- The margin from the net stat change, the weapon part and any scored worn item; nil for an older table.
        local errors = type(profile.weight_errors) == "table" and profile.weight_errors or nil
        local weaponPart = 0
        if item.dps then
            surv = nil
            local w = profile.weapon
            if w then
                value = (item.dps - w.dps) * w.per_dps + (item.speed - w.speed) * w.per_second
                weaponPart = value * (tonumber(profile.weapon_error) or 0)
                counted = true
            else item.note("Not counted: weapon damage and speed for " .. profile.label) end
        end
        local stats, rateError = item.stats, 0
        if item.effects[1] then
            stats = {}
            for stat, v in pairs(item.stats) do stats[stat] = v end
            for _, e in ipairs(item.effects) do
                local v, ok, worth = effectValue(e, profile, cache, stats)
                -- an effect this table can't price counts as nothing, with a note; the score still shows
                value, counted = value + v, true
                if not ok then item.note("Not counted: an item effect for " .. profile.label) end
                if v ~= 0 then surv = nil end
                rateError = rateError + ((worth or 0) * e.sd) ^ 2
            end
        end
        for stat, v in pairs(stats) do
            if weights[stat] then value, counted = value + v * weights[stat], true
            else item.note("Not counted: " .. stat) end
            if surv then surv = surv + v * (sw[stat] or 0) end
        end
        if item.bare then counted = true end
        for _, slot in ipairs(item.slots) do
            local allowed = counted
            if item.unique then
                for _, other in ipairs(item.slots) do
                    local keep = cache.equipped[other]
                    if other ~= slot and keep and keep.key:match("^item:(%d+):") == item.unique then allowed = false end
                end
            end
            local delta, notes, scenarios, survival = value, {}, nil, surv
            local net, extra = {}, errors and 0 or nil
            for stat, v in pairs(item.stats) do net[stat] = v end
            for s = slot, item.twoHand and 17 or slot do
                local worn = cache.equipped[s]
                local replacement = profile.replacements and profile.replacements[s]
                local removal = worn and worn.scores and worn.scores[i]
                local hand = s == 16 or s == 17
                if worn and not hand and not replacement and not worn.simple and removal then
                    delta = delta - removal.value
                    notes = removal.caveats or {}
                    extra = extra and tonumber(removal.margin) and extra + removal.margin ^ 2
                    survival = survival and tonumber(removal.survival) and survival - removal.survival
                elseif worn and type(worn.stats) == "table" then
                    if replacement then
                        delta = delta + replacement.delta
                        notes, scenarios = replacement.caveats or {}, replacement.scenarios
                        extra = extra and tonumber(replacement.margin) and extra + replacement.margin ^ 2
                        survival = survival and tonumber(replacement.survival) and survival + replacement.survival
                    elseif not worn.simple then
                        item.note("Not counted: special effects on " .. worn.name)
                    end
                    for stat, v in pairs(worn.stats) do
                        if not (replacement and stat == "Hit (1%)") then
                            if weights[stat] then delta = delta - v * weights[stat]
                            else item.note("Not counted on equipped gear: " .. stat) end
                            if survival then survival = survival - v * (sw[stat] or 0) end
                            net[stat] = (net[stat] or 0) - v
                        end
                    end
                elseif worn then allowed = false end
            end
            local margin
            if extra then
                margin = extra + weaponPart ^ 2 + rateError
                for stat, v in pairs(net) do margin = margin + ((tonumber(errors[stat]) or 0) * v) ^ 2 end
                margin = math.sqrt(margin)
            end
            if allowed and (not best or delta > best.delta) then
                best = { delta = delta, slot = slot, caveats = notes, scenarios = scenarios, survival = survival,
                    margin = margin }
            end
        end
        scores[i] = best
    end
    if next(scores) then return scores, nil, item.notes, false, item.twoHand end
    return nil, MSG.full, item.notes
end

local function lineText(name, index)
    local label = _G[name .. "TextLeft" .. index]
    if label then return read(label.GetText, label) end
end

-- Saved-set lines shown with Shift; /fpl gear lists every set.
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
            tooltip:AddLine(string.format("%d more saved sets: /fpl gear", shown - MAX_SET_LINES), 0.6, 0.6, 0.6)
        end
    end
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

-- With this many named pulls (bosses and their packs) the compact view shows them as one range line. Chris's Maraudon
-- table had eight, and a row each with its survival and Stamina-stack lines filled the screen (2026-12-15).
local NAMED_RANGE = 3

local function finite(v)
    v = tonumber(v)
    if v and v == v and v > -math.huge and v < math.huge then return v end
end

local function fmt(v, signed)
    if math.abs(v) < 0.05 then return "0.0" end
    if signed then return string.format("%+.1f", v) end
    return math.abs(v) >= 10 and string.format("%.0f", v) or string.format("%.1f", v)
end

-- "low to high", or one value when they round the same. Colored by sign when both ends agree.
local function rangeText(lo, hi, signed)
    local a, b = fmt(lo, signed), fmt(hi, signed)
    local text = a == b and a or (a .. " to " .. b)
    local color = not signed and NEUTRAL or lo >= 0.05 and POSITIVE or hi <= -0.05 and NEGATIVE or NEUTRAL
    return text, color
end

local function onItem(tooltip, data)
    if not plain(tooltip, "table") or not plain(data, "table") or read(tooltip.IsForbidden, tooltip) then return end
    local name = read(tooltip.GetName, tooltip)
    if not shownTips[name] then return end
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
    if not key then return end
    -- The character pane names its slot; that wins over a bag copy of the same item in the table.
    local wornSlot = inventorySlot(tooltip)
    -- The pane shows what is worn now. When that is not the item the table was built with, score it as a
    -- candidate instead of showing the old item's own values under its name.
    if wornSlot and not (type(cache.equipped[wornSlot]) == "table" and cache.equipped[wornSlot].key == key) then
        wornSlot = nil
    end
    local item = not wornSlot and cache.items[key] or nil
    if not cache.profiles[1] and (wornSlot or type(cache.loadouts) ~= "table" or not cache.loadouts[key]) then return end
    if wornSlot == nil and not item then wornSlot = wornSlotOf(key, cache) end
    if wornSlot == false or wornSlot == 4 or wornSlot == 19 then return end -- shirt and tabard have no scores
    local shown = wornSlot and key .. "@" .. wornSlot or key
    -- A worn item's own values per profile (score tables built since worn values were added).
    local values = wornSlot and type(cache.equipped[wornSlot]) == "table" and cache.equipped[wornSlot].scores
    if type(values) ~= "table" or next(values) == nil then values = nil end
    local header = values and valueHeader or scoreHeader
    local old = rendered[tooltip]
    if old and old.key == shown and lineText(name, old.line) == header then return end
    -- Scores built for an earlier level, gear or talents still show, with a note: the PC rebuilds them at the next
    -- save, and an older score is more use than none.
    local guid = read(UnitGUID, "player")
    if plain(guid, "string") and guid ~= cache.character_guid then return end   -- another character's table
    local baseline = matchesBaseline(cache)
    local outdated = baseline == false
    local shift = read(IsShiftKeyDown) == true
    local function outdatedLine()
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
    local water = false
    local function scenarioLines(list, base)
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
    end
    -- The survival part of the value above it: the same comparison with no threat term (Chris, 2026-12-15: show
    -- survival beside the blended score, so a swap that trades survival for threat or mana is visible).
    local function survivalLine(value, signed)
        local v = tonumber(value)
        if not v or v ~= v or v == math.huge or v == -math.huge then return end
        local text = math.abs(v) < 0.05 and "0.0" or string.format(signed and "%+.1f" or "%.1f", v)
        local color = not signed and NEUTRAL or v >= 0.05 and POSITIVE or v <= -0.05 and NEGATIVE or NEUTRAL
        tooltip:AddDoubleLine("    Survival", text, 0.6, 0.6, 0.6, color[1], color[2], color[3])
    end
    -- One row per pull size. Without Shift: the blended score per row, named pulls as one range when there are
    -- NAMED_RANGE or more, and one Survival line for all rows (Chris, 2026-12-15: keep the blended score and a
    -- survival line; the tooltip must stay short). With Shift: every row with its survival and scenario lines;
    -- collapsed named rows keep their survival on the same line. Returns true when something was left out.
    local close = false     -- a row was within its margin, so the Shift notes explain the grey values
    local function drawRows(entries, signed)
        local named, lo, hi, slo, shi, sn = 0, nil, nil, nil, nil, 0
        for _, e in ipairs(entries) do
            local s = finite(e.survival)
            if s then
                slo, shi, sn = math.min(slo or s, s), math.max(shi or s, s), sn + 1
            end
            if not SHORT[e.profile.label] then
                named = named + 1
                lo, hi = math.min(lo or e.value, e.value), math.max(hi or e.value, e.value)
            end
        end
        local collapse = named >= NAMED_RANGE
        local hidden, ranged = collapse or sn > 1, false
        for _, e in ipairs(entries) do
            local label, shade = profileLabel(e.profile)
            local text = fmt(e.value, signed)
            local color = not signed and { 1, 1, 1 } or e.value >= 0.05 and POSITIVE or e.value <= -0.05 and NEGATIVE
                or NEUTRAL
            if signed and math.abs(e.value) >= 0.05 and within(e.value, e.margin) then
                text, color, close = string.format("%s %s%.1f", text, PLUS_MINUS, e.margin), NEUTRAL, true
            end
            local grouped = collapse and not SHORT[e.profile.label]
            if shift then
                if grouped then
                    local s = finite(e.survival)
                    if s then text = text .. "  (survival " .. fmt(s, signed) .. ")" end
                    tooltip:AddDoubleLine(label, text, shade, shade, shade, color[1], color[2], color[3])
                else
                    tooltip:AddDoubleLine(label, text, shade, shade, shade, color[1], color[2], color[3])
                    survivalLine(e.survival, signed)
                    scenarioLines(e.scenarios, e.value)
                end
                if e.extra then tooltip:AddLine(e.extra, 0.75, 0.75, 0.75, true) end
            else
                if grouped then
                    if not ranged then
                        ranged = true
                        local t, c = rangeText(lo, hi, signed)
                        if not signed then c = { 1, 1, 1 } end
                        tooltip:AddDoubleLine(string.format("  Boss pulls (%d)", named), t, 0.95, 0.95, 0.95,
                            c[1], c[2], c[3])
                    end
                else
                    tooltip:AddDoubleLine(label, text, shade, shade, shade, color[1], color[2], color[3])
                end
                if e.extra or type(e.scenarios) == "table" and next(e.scenarios) then hidden = true end
            end
        end
        if not shift and slo then
            local t, c = rangeText(slo, shi, signed)
            tooltip:AddDoubleLine("  Survival", t, 0.6, 0.6, 0.6, c[1], c[2], c[3])
        end
        return hidden
    end
    local function zoneLine()
        if type(cache.zone) == "string" and cache.combat_levels and #cache.combat_levels > 0 then
            return string.format("%s, level %s combat", cache.zone, table.concat(cache.combat_levels, "/"))
        end
    end
    if wornSlot and values then
        -- The worn item's own value per profile, then the best scored bag or bank upgrade where there is one.
        local count = read(tooltip.NumLines, tooltip)
        if not plain(count, "number") then return end
        tooltip:AddLine(" ")
        rendered[tooltip] = { key = shown, line = count + 2 }
        tooltip:AddDoubleLine(valueHeader, "equipped", 1, 0.82, 0, 0.6, 0.6, 0.6)
        outdatedLine()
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
        drawRows(entries, false)
        local best = bestUpgrades(cache, wornSlot)
        if next(best) and shift then
            tooltip:AddLine("Best upgrade", 1, 0.82, 0)
            for i, profile in ipairs(cache.profiles) do
                local up = best[i]
                if up then
                    local label, shade = profileLabel(profile)
                    close = upgradeLine(tooltip, label, { shade, shade, shade }, up) or close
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
            upgradeLine(tooltip, "Best upgrade (" .. where .. ")", { 1, 0.82, 0 }, top)
        elseif shift then
            tooltip:AddLine("No scored upgrade in your saved bags", 0.6, 0.6, 0.6)
        end
        if shift then
            local zone = zoneLine()
            if zone then tooltip:AddLine(zone, 0.75, 0.75, 0.75, true) end
            tooltip:AddLine(UNITS, 0.75, 0.75, 0.75, true)
            if close then tooltip:AddLine(WITHIN_NOTE, 0.75, 0.75, 0.75, true) end
            if PAIRED[wornSlot] then tooltip:AddLine(PAIRED_NOTE, 0.75, 0.75, 0.75, true) end
            if water then tooltip:AddLine(WATER_NOTE, 0.75, 0.75, 0.75, true) end
            for _, note in ipairs(notes) do tooltip:AddLine(note, 0.80, 0.80, 0.80, true) end
        else
            tooltip:AddLine(HINT, 0.5, 0.5, 0.5)
        end
        return
    end
    if wornSlot then
        -- An older table without worn values: the best scored upgrade from the bags and bank, per profile.
        if type(cache.equipped[wornSlot]) ~= "table" then return end
        local count = read(tooltip.NumLines, tooltip)
        if not plain(count, "number") then return end
        tooltip:AddLine(" ")
        rendered[tooltip] = { key = shown, line = count + 2 }
        tooltip:AddDoubleLine(scoreHeader, "equipped", 1, 0.82, 0, 0.6, 0.6, 0.6)
        outdatedLine()
        local best = bestUpgrades(cache, wornSlot)
        for i, profile in ipairs(cache.profiles) do
            local label, shade = profileLabel(profile)
            local up = best[i]
            if up then
                close = upgradeLine(tooltip, label, { shade, shade, shade }, up) or close
            else
                tooltip:AddDoubleLine(label, "no upgrade", shade, shade, shade, 0.6, 0.6, 0.6)
            end
        end
        if shift then
            local zone = zoneLine()
            if zone then tooltip:AddLine(zone, 0.75, 0.75, 0.75, true) end
            tooltip:AddLine(UNITS, 0.75, 0.75, 0.75, true)
            if close then tooltip:AddLine(WITHIN_NOTE, 0.75, 0.75, 0.75, true) end
            if PAIRED[wornSlot] then tooltip:AddLine(PAIRED_NOTE, 0.75, 0.75, 0.75, true) end
        else
            tooltip:AddLine(HINT, 0.5, 0.5, 0.5)
        end
        return
    end
    -- The PC indexes winning sets by the full variant key. A unique-equipped conflict
    -- can make one piece legal only when another slot changes in the same set.
    local uses = baseline == true and type(cache.loadouts) == "table" and cache.loadouts[key]
    if type(uses) ~= "table" or type(uses.summary) ~= "string" then uses = nil end
    if not cache.profiles[1] and not uses then return end
    local scores, why, estimated, stale, warnings, preview, twoHand
    if item then
        scores = item.scores
    elseif uses then
        why = { "No separate swap score for this item." }
    else
        scores, why, warnings, preview, twoHand = approximate(link, data, cache)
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
    local function omissions()
        for i, note in ipairs(warnings or {}) do
            if not shift and i > 1 then
                break
            end
            tooltip:AddLine(note, AMBER[1], AMBER[2], AMBER[3], true)
        end
    end
    local warn = offType(link)
    local function warnLine()
        if warn then tooltip:AddLine(warn[1], warn[2], warn[3], warn[4], true) end
    end
    if not scores then
        tooltip:AddLine(scoreHeader, 1, 0.82, 0)
        warnLine()
        showSets(tooltip, uses, shift)
        if uses and not shift then tooltip:AddLine(HINT, 0.5, 0.5, 0.5) end
        if why then addMessage(tooltip, why, shift)
        elseif not shift then tooltip:AddLine(HINT, 0.5, 0.5, 0.5) end
        omissions()
        return
    end
    -- The scores always show; with Shift held, also what they rest on. Each row's delta is against the item the
    -- table was built with. When another item is worn in that slot now and the table scored it too, both deltas
    -- share that base, so their difference compares with the item worn now.
    local rows, firstName, firstSlot, sameName, oldName = {}, nil, nil, true, nil
    for i = 1, #cache.profiles do
        local row = scores[i]
        if row and type(row.delta) == "number" and row.delta == row.delta
            and row.delta > -math.huge and row.delta < math.huge then
            local built = not twoHand and cache.equipped[row.slot]
            local name = twoHand and "both hand slots" or built and built.name or "empty slot"
            local delta, list, survival = row.delta, row.scenarios, tonumber(row.survival)
            local margin = tonumber(row.margin)
            local link = not twoHand and read(GetInventoryItemLink, "player", row.slot)
            local now = link and itemKey(link)
            local builtKey = built and built.key
            if twoHand or not plain(GetInventoryItemLink, "function") or (link and not now) then
                now = builtKey          -- unreadable: keep the table's comparison as it is
            elseif not link then now = false end
            if now ~= (builtKey or false) then
                local nowItem = now and now ~= key and cache.items[now]
                local nowRow = type(nowItem) == "table" and type(nowItem.scores) == "table" and nowItem.scores[i]
                local nd = type(nowRow) == "table" and nowRow.slot == row.slot and tonumber(nowRow.delta)
                local wornRow = not now and built and type(built.scores) == "table" and built.scores[i]
                local wv = type(wornRow) == "table" and tonumber(wornRow.value)
                if nd and nd == nd and nd > -math.huge and nd < math.huge then
                    delta, name = delta - nd, type(nowItem.name) == "string" and nowItem.name or "worn item"
                    survival = survival and tonumber(nowRow.survival) and survival - nowRow.survival
                    margin = addMargins(margin, nowRow.margin)
                    list = combine(row.scenarios, nowRow.scenarios, -1)
                elseif wv and wv == wv and wv > -math.huge and wv < math.huge then
                    -- the slot is empty now: add back the value of the item the table was built with
                    delta, name = delta + wv, "empty slot"
                    survival = survival and tonumber(wornRow.survival) and survival + wornRow.survival
                    margin = addMargins(margin, wornRow.margin)
                    list = combine(row.scenarios, wornRow.scenarios, 1)
                else
                    oldName = oldName and oldName ~= name and "" or name
                end
            end
            if firstName and (firstName ~= name or firstSlot ~= row.slot) then sameName = false end
            firstName, firstSlot = firstName or name, firstSlot or row.slot
            rows[i] = { delta = delta, scenarios = list, name = name, slot = row.slot, survival = survival,
                margin = margin }
        end
    end
    tooltip:AddDoubleLine(scoreHeader, sameName and firstName and ("vs " .. firstName) or "vs best slot",
        1, 0.82, 0, 0.6, 0.6, 0.6)
    warnLine()
    outdatedLine()
    if oldName then
        tooltip:AddLine(oldName ~= "" and ("Compared with " .. oldName .. ", worn when the scores were built.")
            or "Some rows compare with gear worn when the scores were built.", AMBER[1], AMBER[2], AMBER[3], true)
    end
    local entries = {}
    for i, profile in ipairs(cache.profiles) do
        local row = rows[i]
        if row then
            entries[#entries + 1] = { profile = profile, value = row.delta, survival = row.survival,
                scenarios = row.scenarios, margin = row.margin,
                extra = not sameName and string.format("    Replaces %s (slot %d)", row.name, row.slot) or nil }
        end
    end
    local details = drawRows(entries, true)
    showSets(tooltip, uses, shift)
    if stale then tooltip:AddLine(MSG.stale[1], AMBER[1], AMBER[2], AMBER[3], true) end
    local extra = {}
    if stale then extra[#extra + 1] = { MSG.stale[2], 0.8, 0.8, 0.8 } end
    local zone = zoneLine()
    if zone then extra[#extra + 1] = { zone, 0.75, 0.75, 0.75 } end
    if estimated then
        tooltip:AddLine(preview and "Modeled effect estimate" or "Estimate from stats only", AMBER[1], AMBER[2], AMBER[3])
        omissions()
    end
    extra[#extra + 1] = { UNITS, 0.75, 0.75, 0.75 }
    if close then extra[#extra + 1] = { WITHIN_NOTE, 0.75, 0.75, 0.75 } end
    if water then extra[#extra + 1] = { WATER_NOTE, 0.75, 0.75, 0.75 } end
    local seen = {}
    local function addNote(note)
        if type(note) == "string" and note ~= "" and not seen[note] then
            seen[note] = true
            extra[#extra + 1] = { note, 0.80, 0.80, 0.80 }
        end
    end
    for i = 1, #cache.profiles do
        local row = scores[i]
        if row then
            addNote(row.caveat)
            for _, note in ipairs(type(row.caveats) == "table" and row.caveats or {}) do addNote(note) end
        end
    end
    if shift then
        for _, line in ipairs(extra) do tooltip:AddLine(line[1], line[2], line[3], line[4], true) end
    elseif details or #extra > 0 then
        tooltip:AddLine(HINT, 0.5, 0.5, 0.5)
    end
end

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
