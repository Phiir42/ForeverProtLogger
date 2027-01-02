-- Item links and estimated scores for items the score table does not hold.
-- ItemScores.lua shows the tooltip; this file reads an item link's key and, for an item outside the table,
-- estimates its score from the tooltip's stats and effects (approximate). Shared through ns.itemEstimate.
local _, ns = ...

local function plain(value, kind)
    return type(value) == kind and not (issecretvalue and issecretvalue(value))
end

local function read(fn, ...)
    if type(fn) ~= "function" then return nil end
    local ok, value = pcall(fn, ...)
    if ok and not (issecretvalue and issecretvalue(value)) then return value end
end

-- "|4one:many;" picks a word by the number before it. Tooltip data holds the code itself, "(5 |4Min:Min; Cooldown)",
-- and the client resolves it only when it draws the line (as U.strip in ForeverProtLogger.lua).
local function resolvePlurals(t)
    if not t:find("|4", 1, true) then return t end
    t = t:gsub("([%d%.,]*%d)(%s*)|4([^:;|]*):([^;|]*);", function(n, space, one, many)
        return n .. space .. (tonumber(n) == 1 and one or many)
    end)
    return (t:gsub("|4[^:;|]*:([^;|]*);", "%1"))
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

-- What the client says about one worn slot. An item's link can arrive after its item ID (its data still loading) or be
-- hidden, so a slot without a link is empty only when its item ID and icon are missing too and the client's own tooltip
-- of the slot names no item. Blizzard's character pane takes a slot without an icon as empty, and draws the background
-- that GetInventorySlotInfo names there; that background given as the slot's icon also means empty.
-- Returns "item", key, link; "empty"; or "unread" (occupied, or not known to be empty), nil, nil, the item ID when it
-- is readable. That an empty slot has no other icon on Forever is assumed until the self-check "Worn items readable"
-- shows it.
-- wornReads counts the answers since login for SelfCheck.lua: late = no link yet but an item ID, icon = only an icon
-- (or an unreadable icon), tooltip = only the slot's tooltip, hidden = an error or a secret value, unparsed = a link
-- without an item key, combat = unread answers in combat, recovered = slots read again after an unread answer, and
-- wait = the longest time in seconds until that read. The addon reads a slot only on an inventory event, a tooltip or a
-- command, so wait is an upper bound.
local wornReads = { item = 0, empty = 0, late = 0, icon = 0, tooltip = 0, hidden = 0,
    unparsed = 0, combat = 0, recovered = 0, wait = 0 }
local unreadSince = {}

local function slotCall(fn, slot)
    if type(fn) ~= "function" then return false end
    local ok, value = pcall(fn, "player", slot)
    if not ok or (issecretvalue and issecretvalue(value)) then return false end
    return true, value
end

local function unread(slot, kind, id)
    wornReads[kind] = wornReads[kind] + 1
    if read(InCombatLockdown) then wornReads.combat = wornReads.combat + 1 end
    unreadSince[slot] = unreadSince[slot] or read(GetTime) or 0
    return "unread", nil, nil, id
end

local function answered(slot, kind)
    wornReads[kind] = wornReads[kind] + 1
    local since = unreadSince[slot]
    if since then
        unreadSince[slot] = nil
        wornReads.recovered = wornReads.recovered + 1
        wornReads.wait = math.max(wornReads.wait, (read(GetTime) or since) - since)
    end
end

-- Whether an icon is the slot's own background, which holds no item.
local SLOT_FRAMES = { "HeadSlot", "NeckSlot", "ShoulderSlot", "ShirtSlot", "ChestSlot", "WaistSlot", "LegsSlot", "FeetSlot",
    "WristSlot", "HandsSlot", "Finger0Slot", "Finger1Slot", "Trinket0Slot", "Trinket1Slot", "BackSlot", "MainHandSlot",
    "SecondaryHandSlot", "RangedSlot", "TabardSlot" }
local function isBackground(slot, icon)
    if type(GetInventorySlotInfo) ~= "function" then return false end
    local ok, _, background = pcall(GetInventorySlotInfo, SLOT_FRAMES[slot])
    return ok and not (issecretvalue and issecretvalue(background)) and background == icon
end

-- Whether the client's tooltip of a slot names an item (a hidden name counts), and its item ID when readable. A tooltip
-- that is missing or fails says nothing.
local function tooltipItem(slot)
    if not (C_TooltipInfo and type(C_TooltipInfo.GetInventoryItem) == "function") then return false end
    local ok, data = pcall(C_TooltipInfo.GetInventoryItem, "player", slot)
    if not ok then return false end
    if issecretvalue and issecretvalue(data) then return true end
    if type(data) ~= "table" then return false end
    local link, id = data.hyperlink, data.id
    if issecretvalue and (issecretvalue(link) or issecretvalue(id)) then return true end
    link = type(link) == "string" and link:match("item:(%d+)")
    id = type(id) == "number" and id > 0 and id or tonumber(link)
    return id ~= nil, id
end

local function wornSlot(slot)
    local linkOK, link = slotCall(GetInventoryItemLink, slot)
    local key = linkOK and itemKey(link)
    if key then
        answered(slot, "item")
        return "item", key, link
    end
    local idOK, id = slotCall(GetInventoryItemID, slot)
    id = idOK and type(id) == "number" and id > 0 and id or nil
    if not linkOK then return unread(slot, "hidden", id) end
    if link ~= nil then return unread(slot, "unparsed", id) end
    if id then return unread(slot, "late", id) end
    if not idOK then return unread(slot, "hidden") end
    if type(GetInventoryItemTexture) == "function" then
        local iconOK, icon = slotCall(GetInventoryItemTexture, slot)
        if not iconOK or icon ~= nil and not isBackground(slot, icon) then return unread(slot, "icon") end
    end
    local named, namedID = tooltipItem(slot)
    if named then return unread(slot, "tooltip", namedID) end
    answered(slot, "empty")
    return "empty"
end

-- The counts above and the number of slots whose last answer was unread.
local function wornReadCounts()
    local out = { open = 0 }
    for name, n in pairs(wornReads) do out[name] = n end
    for _ in pairs(unreadSince) do out.open = out.open + 1 end
    return out
end

-- Tooltip percentages override the rating for the same stat, as in fpl_items.py.
local equipPatterns = {
    { "Improves your chance to hit by ([%d.]+)%%", "Hit (1%)" },
    { "chance to [Pp]arry an attack by ([%d.]+)%%", "Parry (1%)" },
    { "chance to [Dd]odge an attack by ([%d.]+)%%", "Dodge (1%)" },
    { "chance to [Bb]lock attacks with a shield by ([%d.]+)%%", "Block (1%)" },
    { "chance to get a critical strike by ([%d.]+)%%", "Crit (1%)" },
    { "chance to get a critical strike with all spells and attacks by ([%d.]+)%%", "Crit (1%)" },
    { "to be dodged or parried by ([%d.]+)%%", "Expertise (1%)" },
    { "Increased Defense %+(%d+)", "Defense" },
    { "[Bb]lock [Vv]alue of your shield by (%d+)", "Block value" },
    { "damage and healing done by magical spells and effects by up to (%d+)", "Spell power" },
    { "damage done by up to (%d+) for all magical spells", "Spell power" },
    { "damage and healing done by up to (%d+) for all magical spells and effects", "Spell power" },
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
local RESISTANCES = { "Fire resistance", "Nature resistance", "Frost resistance", "Shadow resistance",
    "Arcane resistance" }
for _, stat in ipairs(RESISTANCES) do buffWords[stat:lower()] = stat end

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

-- A biome sentence ("This effect is tripled in Forest and Grassland areas.", "... in Haunted areas."): the line
-- without it and the factor for the table's zone (cache.biomes, from config/biomes.yaml): the multiple inside the
-- biome and 1 outside, or 1 inside and 0 outside for an effect that only works there (item_effects.equivalents).
local BIOME_MULT = { doubled = 2, tripled = 3, quadrupled = 4 }
-- Tooltip names for a biome other than the guide's (model/biomes.py ALIASES), and the guide's own names: a name
-- outside both ("Wasteland and Haunted") counts in either biome it joins.
local BIOME_ALIAS = { ["strongholds and cities"] = "stronghold or city", underground = "cavernous or underground",
    cavernous = "cavernous or underground" }
local BIOME_NAMES = { ["forest and grassland"] = true, ["marsh and swamp"] = true, wasteland = true, desert = true,
    snowy = true, mountainous = true, haunted = true, ["cavernous or underground"] = true,
    ["stronghold or city"] = true, volcanic = true }
local function inBiome(name, cache)
    name = name:lower():gsub("^the ", "")
    name = BIOME_ALIAS[name] or name
    local here = {}
    for _, b in ipairs(type(cache.biomes) == "table" and cache.biomes or {}) do here[tostring(b):lower()] = true end
    if here[name] or BIOME_NAMES[name] then return here[name] or false end
    for part in (name:gsub(" or ", " and ") .. " and "):gmatch("(.-) and ") do
        if here[BIOME_ALIAS[part] or part] then return true end
    end
    return false
end
local function biomeFactor(t, cache)
    -- "areas" is left out of some lines ("This effect is doubled in Strongholds and Cities.", Black Horn Necklace).
    -- The name holds only letters, so a line that goes on past the sentence ("(5 Min Cooldown)") is not read here.
    local base, how, biome = t:match("^(.-)%.? This [%a ]- is (%a+) in (%u[%a' ]-)%.?$")
    if biome then biome = biome:gsub(" areas$", "") end
    if base and BIOME_MULT[how] then
        local inside = inBiome(biome, cache)
        return base, inside and BIOME_MULT[how] or 1, biome, how, inside
    end
    base, biome = t:match("^(Equip: .-) in (%u[%a' ]-) areas%.?$")
    if base and not base:lower():find("speed") then
        local inside = inBiome(biome, cache)
        return base, inside and 1 or 0, biome, "only", inside
    end
    return t, 1
end

local function cooldownOf(t)
    local n, unit = t:match("%(([%d.]+) (%a+) [Cc]ooldown%)")
    if n then return tonumber(n) * (TIME_UNITS[unit:lower()] or 1), t:gsub("%s*%b()%s*$", "") end
    return 0, t
end

local function readEffect(t, id, cache)
    -- Steady healing: the PC's item catalog holds it as a stat (HP5), so no saved line value names it.
    local regen = tonumber(t:match("^Equip: Restores (%d+) [Hh]ealth per 5 sec%.?$"))
    if regen then return { kind = "regen", trigger = "equip", amount = regen, cooldown = 0, sd = 0, known = true } end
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
    -- "Grants Immunity to Fear for 30 sec", alone or after a buff joined by "and grants" (Glimmering Mithril
    -- Insignia): e.fear holds its seconds (item_effects.fear_immunity)
    local before, fn, funit = rest:match("^(.-) and grants [Ii]mmunity to [Ff]ear for (%d+) (%a+)$")
    if not fn then before, fn, funit = "", rest:match("^[Gg]rants [Ii]mmunity to [Ff]ear for (%d+) (%a+)$") end
    if fn and TIME_UNITS[funit] then
        e.fear = tonumber(fn) * TIME_UNITS[funit]
        if before == "" then
            e.kind = "fear"
            return e
        end
        rest = before .. " for " .. fn .. " " .. funit
    end
    local what, v, pct, n, unit = rest:match("^[Ii]ncreas%a* (.-) by ([%d.]+)(%%?) for (%d+) (%a+)")
    if what then
        what = what:lower():gsub("^your ", ""):gsub("^up to ", "")
        local stats = (what == "all stats" or what == "all attributes") and ALL_STATS or what == "all resistances" and RESISTANCES or { buffWords[what] }
        if not stats[1] or (pct == "%") ~= (stats[1]:find("(1%)", 1, true) ~= nil) or not TIME_UNITS[unit] then return end
        e.kind, e.stats, e.amount, e.seconds = "stats", stats, tonumber(v), tonumber(n) * TIME_UNITS[unit]
        return e
    end
    -- "Absorbs 442 to 538 physical damage" is not damage dealt, and "Restores 50 health every 3 sec" is not one heal of
    -- 50. The PC reads such lines (line_values); one it has no value for is named as not counted.
    if rest:lower():find("absorb", 1, true) or rest:find(" every ", 1, true) then return end
    local low, high, school = rest:match("(%d+) to (%d+) (%a+) damage")
    if not low then
        low, school = rest:match("(%d+) (%a+) damage")
        if not low then low = rest:match("for (%d+) damage"); school = "Physical" end
    end
    if low and not rest:find("every") then
        e.kind, e.school = "damage", school
        -- Damage on several enemies ("nearby enemies", "all enemies in a cone") is an area use, as item_effects
        -- gives those lines targets > 1.
        e.area = rest:lower():find("enemies", 1, true) ~= nil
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

-- Which row of the whole-run use table a use effect follows, as item_effects.use_kind: damage on several enemies is
-- an area use, other damage and buffs count as uses on your target.
local DEFENSIVE_STATS = { "Armor", "Stamina", "Health", "Dodge", "Parry", "Block", "Defense", "Resist", "resist",
    "damage taken" }
local function useKind(e)
    if e.kind == "damage" and e.area then return "area" end
    if e.kind == "heal" or e.kind == "fear" then return "defensive" end
    if e.kind == "stats" then
        for _, stat in ipairs(e.stats or {}) do
            for _, word in ipairs(DEFENSIVE_STATS) do
                if stat:find(word, 1, true) then return "defensive" end
            end
        end
    end
    return "target"
end

-- The profile's band for the table, as item_effects.use_band: the exported band wins over the mean attacker count
-- (the 5+ attackers profile has n_mobs near 4).
local function useBand(r)
    if (tonumber(r.boss) or 0) > 0 then return "boss" end
    local band = r.use_band
    if band == "1" or band == "2-4" or band == "5+" then return band end
    local n = tonumber(r.n_mobs) or 1
    return n < 1.5 and "1" or n < 4.5 and "2-4" or "5+"
end

-- Uses a pull from the table's rows ({cooldown, boss, ["1"], ["2-4"], ["5+"]}), linear between cooldowns, as
-- item_effects.policy_uses.
local function policyUses(rows, cooldown, band)
    local first, last = rows[1], rows[#rows]
    if cooldown <= first.cooldown then return tonumber(first[band]) or 0 end
    for i = 2, #rows do
        local a, b = rows[i - 1], rows[i]
        if cooldown <= b.cooldown then
            local x, y = tonumber(a[band]) or 0, tonumber(b[band]) or 0
            return x + (y - x) * (cooldown - a.cooldown) / (b.cooldown - a.cooldown)
        end
    end
    return tonumber(last[band]) or 0
end

-- Uses a pull, as item_effects.uses_per_pull: a long cooldown is spent where the whole-run rule spends it
-- (effect_defaults.use_policy, by the effect's kind and the profile's band), a shorter one is spread over the pulls.
-- A table without the policy keeps the older rule: ready on a boss profile and unused on trash.
local function usesPerPull(e, r, d, kind)
    if e.cooldown <= 0 then return 0 end
    local long = tonumber(d.long_use_s)
    if long and r.boss ~= nil and e.cooldown >= long then
        local rows = type(d.use_policy) == "table" and d.use_policy[kind or useKind(e)]
        if type(rows) == "table" and rows[1] then return policyUses(rows, e.cooldown, useBand(r)) end
        return (tonumber(r.boss) or 0) > 0 and 1 or 0
    end
    return math.min(1, (tonumber(r.interval) or 92) / e.cooldown)
end

-- How many of the seconds after a moment in combat are combat too, as item_effects.combat_seconds: a buff and a
-- cooldown keep running between pulls.
local function combatSeconds(seconds, r)
    local pull = tonumber(r.t_pull) or 0
    local pause = (tonumber(r.interval) or 0) - pull
    if pull <= 0 or pause <= 0 then return seconds end
    local share = pull / (pull + pause)
    local memory = share * pause
    return share * seconds + (1 - share) * memory * (1 - math.exp(-seconds / memory))
end

-- Procs (or uses) a second, as item_effects.proc_rate: a cooldown after each proc.
local function effectRate(e, r, d)
    if e.trigger == "use" then return usesPerPull(e, r, d) / (tonumber(r.t_pull) or 37) end
    local opportunity = tonumber(r[OPPORTUNITY[e.trigger]]) or 0
    local chance = e.chance
    if not chance and e.trigger == "struck" and e.kind == "damage" then chance = 1 end
    if not chance and e.ppm then chance = e.ppm * (tonumber(r.weapon_speed) or 2) / 60 end
    if not chance then
        if e.trigger == "hit" then chance = (tonumber(d.hit_ppm) or 1.95) * (tonumber(r.weapon_speed) or 2) / 60
        else chance = tonumber(d[FALLBACK[e.trigger]]) or 0 end
    end
    -- A proc does not roll on a swing that a block or an absorb took whole (item_effects.DEFAULTS).
    if e.trigger == "struck" and chance ~= 1 then opportunity = opportunity * (tonumber(d.struck_hurts) or 1) end
    local raw = opportunity * chance
    return raw / (1 + raw * combatSeconds(e.cooldown, r))
end

local function effectUptime(e, r, d)
    local secs = e.seconds or tonumber(d.buff_seconds) or 30
    local t = tonumber(r.t_pull) or 37
    if e.trigger == "use" then return usesPerPull(e, r, d) * math.min(secs, t) / t end
    local p = effectRate(e, r, d)
    if p <= 0 then return 0 end
    local fought = combatSeconds(secs, r)
    if e.cooldown >= secs then return math.min(1, p * fought) end
    return 1 - math.exp(-p / math.max(1e-9, 1 - p * combatSeconds(e.cooldown, r)) * fought)
end

-- Threat immunity to fear keeps, in Threat (%), as item_effects.fear_immunity: the profile's feared seconds per
-- pull that a use covers, on the pulls with a fear, times the share of threat a feared second loses.
local function fearThreat(e, r, d)
    local feared, share = tonumber(r.feared_s) or 0, tonumber(r.fear_pulls) or 0
    if feared <= 0 or share <= 0 or not e.fear or e.cooldown <= 0 then return 0 end
    local t = tonumber(r.t_pull) or 37
    local long = tonumber(d.long_use_s)
    local ready = long and r.boss ~= nil and e.cooldown >= long and usesPerPull(e, r, d, "defensive")
        or math.min(1, (tonumber(r.interval) or 92) / (e.cooldown * share))
    return 100 * (tonumber(d.fear_lost_share) or 0) * feared * ready * math.min(1, e.fear / t) / t
end

-- Adds the stats the effect gives to stats, and returns: its value through the item channels (Stamina equivalents),
-- whether it could be priced, its whole worth with those stats, the reason if it could not, and the value's expected
-- error besides that of the proc rate.
local CHANNEL = { Physical = "Item physical damage per s", Holy = "Item Holy damage per s" }
local function effectValue(e, profile, cache, stats)
    if e.kind == "known" then
        local v = type(profile.line_values) == "table" and tonumber(profile.line_values[e.key]) or nil
        local place = type(cache.line_index) == "table" and cache.line_index[e.key]
        return v or 0, v ~= nil, v or 0, "no saved effect value",
            place and type(profile.line_errors) == "table" and tonumber(profile.line_errors[place]) or 0
    end
    local errors = type(profile.weight_errors) == "table" and profile.weight_errors or {}
    local r = type(profile.effect_rates) == "table" and profile.effect_rates
    if not r then return 0, false, 0, "no recorded effect rates" end
    local d = type(cache.effect_defaults) == "table" and cache.effect_defaults or {}
    local w = type(profile.effect_weights) == "table" and profile.effect_weights or {}
    local weights = profile.weights or {}
    local fear, fearOk = 0, true
    if e.fear then
        local threat = fearThreat(e, r, d)
        local per = tonumber(w["Threat (%)"])
        if threat ~= 0 and not per then fearOk = false
        else fear = threat * (per or 0) end
    end
    if e.kind == "fear" then return fear, fearOk, fear, "no fear threat weight" end
    if e.kind == "regen" then
        local per = tonumber(w["Use healing per s"])
        if not per then return 0, false, 0, "no effect weight" end
        return e.amount / 5 * per, true, e.amount / 5 * per, nil,
            e.amount / 5 * (tonumber(errors["Use healing per s"]) or 0)
    end
    if e.kind == "stats" then
        local up, worth = effectUptime(e, r, d), 0
        for _, stat in ipairs(e.stats) do
            stats[stat] = (stats[stat] or 0) + e.amount * up
            worth = worth + e.amount * up * (tonumber(weights[stat]) or 0)
        end
        return fear, fearOk, worth + fear, "no fear threat weight"
    end
    local rate = effectRate(e, r, d)
    if e.kind == "mana" then
        stats.MP5 = (stats.MP5 or 0) + e.amount * rate * 5
        return 0, true, e.amount * rate * 5 * (tonumber(weights.MP5) or 0)
    end
    local channel, amount = nil, e.amount * rate
    if e.kind == "damage" then channel = CHANNEL[e.school] or "Item magic damage per s"
    elseif e.kind == "heal" then
        channel = "Proc healing per s"
        if not w[channel] then
            -- Older tables price net healing and supply the logged effective fraction separately.
            channel = "Use healing per s"
            amount = amount * (tonumber(d.heal_efficiency) or 1)
        end
    elseif e.kind == "extra" then
        local hits = tonumber(r.hits) or 0
        channel, amount = "Extra attack chance", hits > 0 and e.amount * rate / hits or 0
    end
    local per = tonumber(w[channel])
    if not per then return 0, false, 0, "no effect weight" end
    return amount * per, true, amount * per, nil, amount * (tonumber(errors[channel]) or 0)
end

local function note(notes, seen, t)
    if not seen[t] then notes[#notes+1], seen[t] = t, true end
end

local function previewEffect(t, id, cache, printed, added, effects, notes, seen)
    local found
    local line, mult, biome, how, inside = biomeFactor(t, cache)
    if biome and not inside then
        note(notes, seen, how == "only" and ("Only in " .. biome .. " areas, not " .. tostring(cache.zone))
            or ("Base value only: " .. how .. " in " .. biome .. " areas, not " .. tostring(cache.zone)))
    end
    -- "healing done by up to H and damage done by up to D": D is spell power, as model/item_effects.py reads it.
    -- The other H - D raises only heals you cast, and the simulated pulls behind every score cast none on
    -- yourself (the rotation orders hold no heal; recorded heals replay as recorded), so it is worth nothing in
    -- these scores. A multiplied line ("doubled in ...") replaces the item's listed D, as the stat patterns below
    -- do; a line that works only in a biome ("while in Mountainous areas") is spell power on top of the item's
    -- listed stats (Girdle of Living Granite lists 13 and adds 6).
    local heal, damage = line:match("^Equip: Increases healing done by [%a ]-up to (%d+) and damage done by "
        .. "[%a ]-up to (%d+) for all magical spells and effects%.?$")
    if not heal and how == "only" then
        heal, damage = line:match("^Equip: Increases healing done by [%a ]-up to (%d+) and damage done by "
            .. "[%a ]-up to (%d+) for all magical spells and effects while$")
    end
    if heal then
        heal, damage = tonumber(heal), tonumber(damage)
        local into = how == "only" and added or printed
        into["Spell power"] = (into["Spell power"] or 0) + damage * mult
        if heal > damage and mult > 0 then
            note(notes, seen, "No fight value: +" .. (heal - damage) * mult
                .. " healing beyond spell power (the scored pulls cast no heals on yourself)")
        end
        -- the item's healing stat token says the same thing as this line
        return true
    elseif line:find("^Equip:") then
        for _, pair in ipairs(equipPatterns) do
            local v = tonumber((line:match(pair[1] .. "%.?$")))
            if v then
                printed[pair[2]] = (printed[pair[2]] or 0) + v * mult
                found = true
                break
            end
        end
    end
    if not found then
        -- a line the PC's model reads (model/line_values.py): its value per profile
        local key = t:gsub("%s+", " ")
        for _, profile in ipairs(cache.profiles or {}) do
            if type(profile.line_values) == "table" and profile.line_values[key] ~= nil then
                effects[#effects + 1], found = { kind = "known", key = key, sd = 0, cooldown = 0 }, true
                break
            end
        end
    end
    if not found then
        local e = readEffect(line, tonumber(id), cache)
        if e and e.amount then e.amount = e.amount * mult end
        if e then
            effects[#effects + 1] = e
            if not e.chance and not e.known and e.trigger ~= "use" then
                note(notes, seen, "Assumed proc rate: " .. t:gsub("^Equip: ", ""):gsub("^Chance on hit:? ", ""):gsub("^to ", ""))
            end
            found = true
        end
    end
    if not found then
        -- a line the PC's model gives no fight value (model/line_values.py line_reasons): say why
        local why = type(cache.line_reasons) == "table" and cache.line_reasons[t:gsub("%s+", " ")]
        note(notes, seen, why and ("No fight value: " .. t:gsub("^%a+[%a ]*: ", "") .. " (" .. why .. ")")
            or ("Not counted: " .. t .. " (no matching effect rule)"))
    end
end

local function previewStats(link, data, cache)
    if not (C_Item and C_Item.GetItemInfo and C_Item.GetItemStats) then return end
    local ok, name, _, _, _, level, _, _, _, loc, _, _, _, _, _, _, setID = pcall(C_Item.GetItemInfo, link)
    if not ok or not plain(name, "string") or not plain(loc, "string") then return end
    local slots = cache.slots and cache.slots[loc]
    if loc == "INVTYPE_2HWEAPON" then slots = {16} end
    if type(slots) ~= "table" or not slots[1] then return end
    if not plain(data.lines, "table") or #data.lines == 0 then return nil, "unsaved" end
    local raw = read(C_Item.GetItemStats, link)
    if not plain(raw, "table") then return nil, "unsaved" end
    local id, _, g1, g2, g3, g4 = itemKey(link):match("^item:(%d+):(%d+):(%d+):(%d+):(%d+):(%d+):")
    local preview = cache.previews and cache.previews[tonumber(id)]
    local stats, printed, added, notes, seen, twice, effects = {}, {}, {}, {}, {}, {}, {}
    if plain(level, "number") and level > cache.level then note(notes, seen, "Requires level " .. level) end
    if plain(setID, "number") and setID > 0 then note(notes, seen, "Not counted: candidate set bonuses (requires a full set comparison)") end
    if g1 ~= "0" or g2 ~= "0" or g3 ~= "0" or g4 ~= "0" then note(notes, seen, "Gem stats may already be included in item totals") end
    -- A held item or a two-hander takes the shield off: its block and Holy Shield aren't in a stat estimate.
    if loc == "INVTYPE_HOLDABLE" or loc == "INVTYPE_2HWEAPON" then
        note(notes, seen, "Not counted: shield and hand effects (stat estimate only)")
    end
    local unique, matched, block, speed, dps
    for _, line in ipairs(data.lines) do
        if not plain(line, "table") then return nil, "unsaved" end
        if issecretvalue and (issecretvalue(line.leftText) or issecretvalue(line.rightText)) then return nil, "unsaved" end
        local t = plain(line.leftText, "string") and line.leftText:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "") or ""
        t = resolvePlurals(t)
        -- The tooltip is still loading: stats read now would count the item as having none.
        if t == "Retrieving item information" or t == RETRIEVING_ITEM_INFO then return nil, "unsaved" end
        local low, high = t:match("^(%d+) %- (%d+) Damage$")
        if low and loc:find("WEAPON") and plain(line.rightText, "string") then
            speed = tonumber((line.rightText:match("^Speed ([%d.]+)$")))
            if speed and speed > 0 then dps = (tonumber(low) + tonumber(high)) / (2 * speed) end
        end
        if t:find("^Unique") then
            unique = true
            if t:find(":") then note(notes, seen, "Check unique group limits") end
        elseif t:find("^Classes:") or (t:find("^Requires ") and not t:find("^Requires Level %d+$")) then
            note(notes, seen, t)
        elseif t:find("Set:") then note(notes, seen, "Not counted: candidate set bonuses (requires a full set comparison)")
        elseif t:find("^Enchanted:") then -- left out of item scores; ItemEnchants.lua shows its value
        elseif t:find("[Ss]ocket") then note(notes, seen, "Socket stats may already be in item totals: " .. t)
        elseif preview and t == preview.text then matched = true
        elseif t:find("^Equip:") or t:find("^Use:") or t:find("^Chance on") then
            if previewEffect(t, id, cache, printed, added, effects, notes, seen) then
                twice.ITEM_MOD_SPELL_HEALING_DONE_SHORT = true
            end
        elseif t:match("^%d+ Block$") then block = tonumber(t:match("^%d+")) end
        local c = line.leftColor
        if plain(c, "table") and plain(c.r, "number") and plain(c.g, "number") and plain(c.b, "number")
            and c.r > 0.85 and c.g < 0.25 and c.b < 0.25 then note(notes, seen, "Check equip requirements") end
    end
    for _, token in ipairs(cache.item_stats_twice or {}) do twice[token] = true end
    for token, v in pairs(raw) do
        if not plain(token, "string") or not plain(v, "number") then return nil, "unsaved" end
        local rating = cache.ratings and cache.ratings[token]
        local stat = (cache.item_stats or {})[token]
        if rating then stat, v = rating.stat, v / rating.per end
        if stat then stats[stat] = (stats[stat] or 0) + v
        elseif v ~= 0 and not twice[token] and not (dps and token == "ITEM_MOD_DAMAGE_PER_SECOND_SHORT") then
            local label = _G[token]
            note(notes, seen, "Not counted: " .. (plain(label, "string") and label or token) .. " " .. v .. " (unknown stat mapping)")
        end
    end
    for stat, v in pairs(printed) do stats[stat] = v end
    for stat, v in pairs(added) do stats[stat] = (stats[stat] or 0) + v end
    if block then stats["Block value"] = (stats["Block value"] or 0) + block end
    if matched and not next(stats) and not next(notes) then return { preview = preview } end
    if matched then note(notes, seen, "Not counted: " .. preview.text .. " (preview requires an exact match)") end
    if loc:find("WEAPON") and not dps then note(notes, seen, "Not counted: weapon damage and speed (incomplete tooltip)") end
    -- An item with nothing the scores read still gets a value: what you lose by taking the worn item off, with
    -- its effects named as not counted (Chris, 2026-12-14: never leave a score blank).
    return { slots = slots, stats = stats, notes = notes, seen = seen, twoHand = loc == "INVTYPE_2HWEAPON",
        unique = unique and id, speed = speed, dps = dps, effects = effects }
end

local function profileValue(item, profile, cache)
    local weights, value = profile.weights or {}, 0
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
        else note(item.notes, item.seen, "Not counted: weapon damage and speed (no weights for " .. profile.label .. ")") end
    end
    local stats, rateError = item.stats, 0
    if item.effects[1] then
        stats = {}
        for stat, v in pairs(item.stats) do stats[stat] = v end
        for _, e in ipairs(item.effects) do
            local v, ok, worth, reason, err = effectValue(e, profile, cache, stats)
            -- an effect this table can't price counts as nothing, with a note; the score still shows
            value = value + v
            if not ok then
                note(item.notes, item.seen, "Not counted: " .. (e.key or e.kind) .. " for " .. profile.label
                    .. " (" .. reason .. ")")
            end
            if v ~= 0 and not e.fear then surv = nil end  -- a fear counts no survival cost
            rateError = rateError + ((worth or 0) * e.sd) ^ 2 + (err or 0) ^ 2
        end
        -- The stats an effect gives carry the errors of their weights, as the item's own stats do in approximate.
        for stat, v in pairs(stats) do
            local gained = v - (item.stats[stat] or 0)
            rateError = rateError + (gained * (errors and tonumber(errors[stat]) or 0)) ^ 2
        end
    end
    for stat, v in pairs(stats) do
        if weights[stat] then value = value + v * weights[stat]
        else note(item.notes, item.seen, "Not counted: " .. stat .. " (no stat weight)") end
        if surv then surv = surv + v * (sw[stat] or 0) end
    end
    return weights, sw, errors, value, surv, weaponPart, rateError
end

-- Each point holds a percentage change from the equipped sheet, total value and survival value.
-- The PC simulates both sides of the cap. Clamp at the last reachable change in each direction.
local function curveValue(points, amount)
    local left = points[1]
    for i = 2, #points do
        local right = points[i]
        if amount <= right[1] then
            local share = math.max(0, (amount - left[1]) / (right[1] - left[1]))
            return left[2] + share * (right[2] - left[2]), left[3] + share * (right[3] - left[3])
        end
        left = right
    end
    return left[2], left[3]
end

local function adjustCaps(profile, net, priced, delta, survival)
    for stat, points in pairs(profile.stat_curves) do
        local linear = net[stat] or 0
        local included = priced and priced[stat] or 0
        if linear ~= 0 and type(points) == "table" and #points > 0 then
            -- A replacement proxy may already include the price of losing the worn item's hit.
            local old, oldSurv = curveValue(points, included)
            local full, fullSurv = curveValue(points, linear + included)
            delta = delta + full - old - linear * (profile.weights[stat] or 0)
            if survival then
                survival = survival + fullSurv - oldSurv - linear * (profile.survival_weights[stat] or 0)
            end
        end
    end
    return delta, survival
end

-- onlySlot limits the comparison to that slot: ItemScores.lua prices the item worn there now against the item the
-- table was built with in the same slot. Returns the rows for the item's best slot, why there are none, the warnings,
-- whether they come from a preview, whether it is a two-hander, and for a ring or trinket the rows for the other slot and
-- the slot that it can't take because it is unique with the item in the other one.
local function approximate(link, data, cache, onlySlot)
    local item, why, warnings = previewStats(link, data, cache)
    if not item then return nil, why, warnings end
    if item.preview then return item.preview.scores, nil, {}, true, false, item.preview.other, item.preview.barred end
    local slots = item.slots
    if onlySlot then
        slots = {}
        for _, slot in ipairs(item.slots) do if slot == onlySlot then slots[1] = slot end end
    end
    local scores, others, barred = {}, {}, nil
    local paired = item.slots[2] and item.slots[1] >= 11 and item.slots[1] <= 14
    for i, profile in ipairs(cache.profiles) do
        local best, other
        local weights, sw, errors, value, surv, weaponPart, rateError = profileValue(item, profile, cache)
        for _, slot in ipairs(slots) do
            local allowed = true
            if item.unique then
                for _, other in ipairs(item.slots) do
                    local keep = cache.equipped[other]
                    if other ~= slot and keep and keep.key:match("^item:(%d+):") == item.unique then allowed = false end
                end
                if not allowed and paired then barred = slot end
            end
            local delta, notes, scenarios, survival = value, {}, nil, surv
            local net, extra, priced = {}, errors and 0 or nil, nil
            for stat, v in pairs(item.stats) do net[stat] = v end
            for s = slot, item.twoHand and 17 or slot do
                local worn = cache.equipped[s]
                local replacement = profile.replacements and profile.replacements[s]
                local removal = worn and worn.scores and worn.scores[i]
                local hand = s == 16 or s == 17
                if profile.stat_curves and worn and worn.stats and not hand then
                    if replacement then
                        priced = { ["Hit (1%)"] = -(worn.stats["Hit (1%)"] or 0) }
                    elseif not worn.simple and removal then
                        priced = {}
                        for stat in pairs(profile.stat_curves) do priced[stat] = -(worn.stats[stat] or 0) end
                    end
                end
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
                    elseif not worn.simple and not worn.counted then   -- counted: a weapon with no special effects
                        note(item.notes, item.seen, "Not counted: special effects on " .. worn.name .. " (no replacement score)")
                    end
                    for stat, v in pairs(worn.stats) do
                        if not (replacement and stat == "Hit (1%)") then
                            if weights[stat] then delta = delta - v * weights[stat]
                            else note(item.notes, item.seen, "Not counted on equipped gear: " .. stat .. " (no stat weight)") end
                            if survival then survival = survival - v * (sw[stat] or 0) end
                            net[stat] = (net[stat] or 0) - v
                        end
                    end
                elseif worn then allowed = false end
            end
            if profile.stat_curves then
                delta, survival = adjustCaps(profile, net, priced, delta, survival)
            end
            local margin
            if extra then
                margin = extra + weaponPart ^ 2 + rateError
                for stat, v in pairs(net) do margin = margin + ((tonumber(errors[stat]) or 0) * v) ^ 2 end
                margin = math.sqrt(margin)
            end
            if allowed then
                local row = { delta = delta, slot = slot, caveats = notes, scenarios = scenarios, survival = survival,
                    margin = margin }
                if not best or delta > best.delta then best, other = row, best else other = row end
            end
        end
        scores[i], others[i] = best, paired and other or nil
    end
    if next(scores) then return scores, nil, item.notes, false, item.twoHand, others, barred end
    return nil, "full", item.notes
end

-- The PC stores each catalog row as an array in cache.catalog_fields order (pipeline/gear_payload.py pack_catalog);
-- a tooltip unpacks the entry it shows. Unpacked entries are kept while something uses them.
local unpackedEntries = setmetatable({}, { __mode = "v" })
local function unpackRow(cache, packed)
    local row, refs, shared = {}, cache.catalog_refs, cache.catalog_shared
    for f, name in ipairs(cache.catalog_fields) do
        local v = packed[f]
        if v ~= nil and v ~= false then
            if refs and refs[name] then v = shared[v] end
            row[name] = v
        end
    end
    return row
end

local function unpackEntry(cache, entry)
    if type(entry.packed) ~= "table" or type(cache.catalog_fields) ~= "table" then return entry end
    local memo = unpackedEntries[entry]
    if memo then return memo end
    memo = { scores = {} }
    for k, v in pairs(entry) do if k ~= "packed" and k ~= "packed_other" then memo[k] = v end end
    for i, packed in pairs(entry.packed) do
        if type(packed) == "table" then memo.scores[i] = unpackRow(cache, packed) end
    end
    if type(entry.packed_other) == "table" then
        memo.other = {}
        for i, packed in pairs(entry.packed_other) do
            if type(packed) == "table" then memo.other[i] = unpackRow(cache, packed) end
        end
    end
    unpackedEntries[entry] = memo
    return memo
end

-- The owner's profession-only rule applies before the next bag scan, including enchanted variants.
local function professionOnly(key)
    if plain(key, "string") and key:find("item:5199:", 1, true) == 1 then return "smelting" end
end

ns.itemEstimate = { professionOnly = professionOnly, plain = plain, read = read, itemKey = itemKey,
    approximate = approximate, unpackEntry = unpackEntry, wornSlot = wornSlot, wornReadCounts = wornReadCounts }
