-- Out of combat: auras and blessings to cast, the prep list and the talent line.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local SEALS, secret, note, call, plainNumber = L.SEALS, L.secret, L.note, L.call, L.plainNumber
local plainString, settings, learnedName = L.plainString, L.settings, L.learnedName
local AURA_NAMES, formAura = L.AURA_NAMES, L.formAura

-- Self-buffs out of combat -------------------------------------------------------------------------------

-- Cast again when fewer than this many seconds remain (the reference's pre-pull rule: Righteous Fury with more
-- than 5 minutes left; blessings last an hour).
local REFRESH_S = 300
local BLESSINGS = { "Blessing of Kings", "Blessing of Might", "Blessing of Wisdom" }
local STATS = { "Strength", "Agility", "Stamina", "Intellect", "Spirit" }
-- Without the PC's stat weights: Kings, then Might, then Wisdom.
local FALLBACK = { ["Blessing of Kings"] = 3, ["Blessing of Might"] = 2, ["Blessing of Wisdom"] = 1 }

-- The player's helpful auras, readable out of combat: name, source is the player, seconds left (nil: no end),
-- tooltip text. Nil when any of it is hidden.
-- A buff's tooltip text, lower case, kept by spell ID for up to a minute and dropped at each change to your buffs
-- (UNIT_AURA): a tooltip still loading is read again soon. Only its "all stats" is used. Camp Benefits (1229741)
-- is one spell ID for whichever camp parts are up, so its text is read every time.
local TIP_TEXT, TIP_VARIES, TIP_KEEP_S = {}, { [1229741] = true }, 60
R.tip_text = TIP_TEXT
local function auraText(a)
    local id, now = plainNumber(a.spellId) and a.spellId or nil, GetTime()
    local kept = id and TIP_TEXT[id]
    if kept and now - kept.time < TIP_KEEP_S then return kept.text end
    local text, body = "", false
    local name = plainString(a.name) and a.name:lower() or nil
    if C_TooltipInfo and C_TooltipInfo.GetUnitBuffByAuraInstanceID and plainNumber(a.auraInstanceID) then
        local okT, tip = pcall(C_TooltipInfo.GetUnitBuffByAuraInstanceID, "player", a.auraInstanceID)
        if okT and type(tip) == "table" and type(tip.lines) == "table" then
            for _, line in ipairs(tip.lines) do
                if type(line) == "table" and plainString(line.leftText) then
                    local l = line.leftText:lower()
                    text = text .. " " .. l
                    -- a description line: not the name, not "<n> min remaining", not blank
                    if l ~= name and not l:find("remaining", 1, true) and l:match("%S") then body = true end
                end
            end
        end
    end
    -- a tooltip with no description line yet is still loading: not kept
    if id and body and not TIP_VARIES[id] then TIP_TEXT[id] = { text = text, time = now } end
    return text
end

local function myAuras(onlyAuras)
    if not (C_UnitAuras and C_UnitAuras.GetAuraDataByIndex) then return nil end
    local out, now = {}, GetTime()
    for i = 1, 40 do
        local ok, a = pcall(C_UnitAuras.GetAuraDataByIndex, "player", i, "HELPFUL")
        if not ok or secret(a) then return nil end
        if type(a) ~= "table" then break end
        local name = plainString(a.name) and a.name
        if not name and plainNumber(a.spellId) then name = learnedName(a.spellId) end
        if not name then return nil end
        local left
        if plainNumber(a.expirationTime) and plainNumber(a.duration) and a.duration > 0 then
            left = a.expirationTime - now
        end
        if not onlyAuras or AURA_NAMES[name] or SEALS[name] then
            if secret(a.isFromPlayerOrPlayerPet) or secret(a.sourceUnit) then return nil end
            table.insert(out, { name = name, mine = a.isFromPlayerOrPlayerPet == true or a.sourceUnit == "player",
                left = left, text = not onlyAuras and auraText(a) or nil, spell_id = plainNumber(a.spellId) and a.spellId or nil })
        end
    end
    return out
end

-- The first number after `pattern` in a spell's description.
local function described(name, pattern)
    local entry = R.book and R.book[name]
    local text = entry and C_Spell and C_Spell.GetSpellDescription and C_Spell.GetSpellDescription(entry.spell_id)
    if not plainString(text) then return nil end
    return tonumber(text:lower():match(pattern))
end

-- Paladin auras the model can value. Devotion: armor; a resistance aura: its school's resistance; Retribution:
-- its own value from the PC. Concentration and the rest have no modeled value and are never suggested.
local AURA_SCHOOL = { ["Fire Resistance Aura"] = "Fire", ["Frost Resistance Aura"] = "Frost",
    ["Shadow Resistance Aura"] = "Shadow", ["Nature Resistance Aura"] = "Nature", ["Arcane Resistance Aura"] = "Arcane" }
local AURAS = { "Devotion Aura", "Retribution Aura", "Fire Resistance Aura", "Frost Resistance Aura",
    "Shadow Resistance Aura", "Nature Resistance Aura", "Arcane Resistance Aura" }
local ALL_AURAS = { ["Concentration Aura"] = true, ["Sanctity Aura"] = true }
for _, n in ipairs(AURAS) do ALL_AURAS[n] = true end

-- The pull size's gear score profile, or nil. The table must be this character's and the profile this pull size's:
-- another encounter can favor a different blessing or aura. A table built at another level or in another zone still
-- counts: the PC rebuilds it at the next save, and its weights are a better guide than none.
local function scoreProfile(profile, forBuff)
    local scores = FPLGearScores
    if type(scores) ~= "table" or type(scores.profiles) ~= "table" then return nil end
    local read, guid = pcall(UnitGUID, "player")
    if not read then guid = nil end
    if not plainString(guid) or guid ~= scores.character_guid then return nil end
    for _, p in ipairs(scores.profiles) do
        if type(p) == "table" and p.label == profile.label then return p end
    end
    if forBuff and type(scores.extra_sets) == "table" then
        for _, p in ipairs(scores.extra_sets) do
            if type(p) == "table" and p.label == profile.label then return p end
        end
    end
    return nil
end

-- The model's value of each blessing with the stat weights of the pull size's gear score profile (Stamina = 1):
-- Kings is its percent of the five stats now, Might its attack power, Wisdom its mana per 5 seconds.
local function blessingValues(profile, missing)
    local p = scoreProfile(profile, true)
    local mode = settings().objective
    if p and type(p.blessing_effects) == "table" and (mode == "speed" or mode == "threat" or mode == "sustain") then
        local effects, complete, fresh, paid = {}, true, {}, missing
        local mana = missing and call("blessing_mana", UnitPower, "player", 0)
        for _, name in ipairs(BLESSINGS) do
            local known, row = R.book[name], p.blessing_effects[name]
            if known then
                if type(row) == "table" and row.spell_id == known.spell_id and plainNumber(row[mode]) then
                    effects[name] = row[mode]
                    local cast = row.fresh
                    if type(cast) == "table" and plainNumber(cast.cost) and plainNumber(cast[mode]) then
                        if not plainNumber(mana) or mana >= cast.cost then fresh[name] = cast[mode] end
                    else
                        paid = false
                    end
                else
                    complete = false
                end
            end
        end
        if complete and next(effects) then
            if paid then return fresh, mode end
            return effects, mode
        end
    end
    local weights = p and p.weights
    if type(weights) ~= "table" then return FALLBACK, "built in" end
    local value = {}
    local pct = described("Blessing of Kings", "by (%d+)%%")
    if pct then
        local total = 0
        for i, stat in ipairs(STATS) do
            local _, now = UnitStat("player", i)
            if plainNumber(now) then total = total + now * pct / 100 * (weights[stat] or 0) end
        end
        value["Blessing of Kings"] = total
    end
    local ap = described("Blessing of Might", "attack power by (%d+)")
    if ap then value["Blessing of Might"] = ap * (weights["Attack power"] or 0) end
    local mana = described("Blessing of Wisdom", "(%d+) mana every 5")
    if mana then value["Blessing of Wisdom"] = mana * (weights["MP5"] or 0) end
    return value, "model"
end

-- The PC's advice table (FPLAdvice, AdviceData.lua from pipeline/advice_data.py): the talent order and the
-- consumables by group. Nil unless it is this character's. It holds no level check: the talent order runs to 60.
local function advice()
    local a = FPLAdvice
    if type(a) ~= "table" then return nil end
    local read, guid = pcall(UnitGUID, "player")
    if not read then guid = nil end
    if not plainString(guid) or guid ~= a.character_guid then return nil end
    return a
end

-- Manual objectives use the learned rank's per-second effect. Auto and Sustain
-- use the balanced score so a transient change in priority cannot reverse a switch.
local function auraValues(p, phase)
    if not p then return {} end
    local value = {}
    local mode = settings().objective
    local effects = type(p.aura_effects) == "table" and p.aura_effects
    local ret = effects and effects["Retribution Aura"]
    local learned = R.book and R.book["Retribution Aura"]
    local staleRet = ret and learned and ret.spell_id ~= learned.spell_id
    if (mode == "speed" or mode == "survival" or mode == "threat") and effects then
        local stale
        for _, name in ipairs(AURAS) do
            local row, spell = effects[name], R.book and R.book[name]
            if spell and row and spell.spell_id == row.spell_id and plainNumber(row[mode]) then
                value[name] = row[mode]
            elseif spell and row and plainNumber(row[mode]) and row[mode] > 0 then
                stale = true
            end
        end
        if staleRet and plainNumber(ret[mode]) and ret[mode] > 0 then return {} end
        if next(value) and not stale then return value end
        -- Compare every candidate in the same units after a rank change.
        value = {}
    end
    -- The balanced score has no per-point damage conversion for a new Retribution rank.
    if staleRet or type(p.auras) ~= "table" or (not phase and type(p.weights) ~= "table") then return {} end
    -- a known aura whose numbers can't be read leaves no valid comparison: suggest nothing rather than the next best
    local function known(name) return R.book and R.book[name] and true or false end
    local armor = described("Devotion Aura", "(%d+) additional armor") or described("Devotion Aura", "armor by (%d+)")
    if not armor and known("Devotion Aura") then return {} end
    if armor then     -- the whole value for this rank's armor; per point only for a rank the PC didn't list
        local whole = p.auras["Devotion Aura +" .. armor]
        if plainNumber(whole) then value["Devotion Aura"] = whole
        elseif plainNumber(p.auras["Armor per point"]) then value["Devotion Aura"] = armor * p.auras["Armor per point"] end
    end
    if learned and plainNumber(p.auras["Retribution Aura"]) then
        value["Retribution Aura"] = p.auras["Retribution Aura"]
    end
    for name, school in pairs(AURA_SCHOOL) do
        local r = described(name, "(%d+) additional") or described(name, "resistance by (%d+)")
        if not r and known(name) then return {} end
        -- the whole aura against no aura, for its exact points: resistance stops counting at the cap
        local v = r and p.auras[school .. " resistance +" .. r]
        if plainNumber(v) then value[name] = v end
    end
    return value
end

-- Hidden buff fields can leave the previous aura cached after toggling it off.
-- Only a complete, readable aura bar can confirm that no form is selected.
local function stanceAuras(previous)
    if type(GetShapeshiftFormInfo) ~= "function" then return end
    local count = call("stance_count", GetNumShapeshiftForms)
    if not plainNumber(count) or count < 1 or count > 10 then
        note("stance_forms", count == 0 and "zero" or "unknown")
        return
    end
    local result = {}
    for _, a in ipairs(previous or {}) do
        if not a.mine then result[#result + 1] = a end
    end
    for i = 1, count do
        local ok, icon, active, _, id = pcall(GetShapeshiftFormInfo, i)
        if not ok or secret(active) or type(active) ~= "boolean" then note("stance_forms", "hidden"); return end
        local name = formAura(icon, id)
        if not name then note("stance_forms", "unrecognized"); return end
        if active then
            result[#result + 1] = { name = name, mine = true, spell_id = R.book[name].spell_id }
        end
    end
    note("stance_forms", "read")
    return result
end

-- One aura before a pull. Out of combat the panel's profile follows your target and the last pull's size, and the
-- event simulator's picks for different pull sizes can differ on a few percent of healer mana (parser validation,
-- "Pre-pull aura"), so following the profile asked for a swap each time the target or the last pull changed.
-- Your running aura stands while any pull size picks it.
-- A lower rank of it stands for its name, and the spellbook rank is then suggested. Otherwise the pick with the most
-- recorded pulls behind it is suggested; equal counts go to Retribution, as aura_check breaks its ties.
local function prePullAura(running, taken)
    local d = R.d
    if type(d) ~= "table" or type(d.profiles) ~= "table" or not R.book then return end
    local weight, any = {}, false
    for _, p in ipairs(d.profiles) do
        local name = type(p) == "table" and p.kind == "pack" and p.aura
        if plainString(name) and R.book[name] and not taken[name] then
            weight[name] = (weight[name] or 0) + (plainNumber(p.pulls) and p.pulls or 1)
            any = true
        end
    end
    if not any then return end
    if running and weight[running] then return running end
    local best = weight["Retribution Aura"] and "Retribution Aura"
    for _, name in ipairs(AURAS) do
        if weight[name] and (not best or weight[name] > weight[best]) then best = name end
    end
    return best
end

-- The event simulator's aura for each pull size, for the panel before a pull ("Retribution 1;  Devotion 2-4, 5+"),
-- or nil when every size takes the same one. A change in combat costs a global cooldown, so the choice is made before
-- the pull. A new aura scan replaces R.lastAuras even when the installed profiles stay the same.
local splitFor, splitAuras, splitText
function R.auraSplit(d)
    if type(d) ~= "table" or type(d.profiles) ~= "table" then return nil end
    if splitFor == d and splitAuras == R.lastAuras then return splitText end
    splitFor, splitAuras, splitText = d, R.lastAuras, nil
    local taken
    if splitAuras then
        for _, a in ipairs(splitAuras) do
            if not a.mine and ALL_AURAS[a.name] then
                taken = taken or {}
                taken[a.name] = true
            end
        end
    end
    local sizes, order = {}, {}
    for _, p in ipairs(d.profiles) do
        local name = type(p) == "table" and p.kind == "pack" and p.aura
        if plainString(name) and not (taken and taken[name]) and plainNumber(p.min) and plainNumber(p.max) then
            local size = p.min == p.max and tostring(p.min) or p.max >= 99 and p.min .. "+" or p.min .. "-" .. p.max
            if not sizes[name] then sizes[name], order[#order + 1] = {}, name end
            sizes[name][#sizes[name] + 1] = size
        end
    end
    if #order < 2 then return nil end
    for i, name in ipairs(order) do order[i] = name:gsub(" Aura$", "") .. " " .. table.concat(sizes[name], ", ") end
    splitText = table.concat(order, ";  ")
    return splitText
end

function R.bestAura(profile, auras, boss, attackers)
    local taken, mine, active, running = {}, nil, false, nil
    for _, a in ipairs(auras) do
        if ALL_AURAS[a.name] then
            -- a lower rank of your own aura than the spellbook's counts as not running it
            local book = R.book and R.book[a.name]
            local lower = a.mine and book and a.spell_id and book.spell_id and a.spell_id ~= book.spell_id
            if a.mine then
                active, running = true, a.name
                mine = (not lower) and a.name or nil
            else taken[a.name] = true end
        end
    end
    -- The event simulator's pick for the pull size (RotationData "aura", live_encounters.aura_check) decides under
    -- the objectives that put damage taken first. Speed and Threat keep their per-mode values below.
    local mode = settings().objective or "auto"
    local picked = type(profile) == "table" and profile.aura
    if not R.pull and (mode == "auto" or mode == "sustain" or mode == "survival") then
        picked = type(profile) == "table" and profile.solo and profile.aura or prePullAura(running, taken) or picked
    end
    if plainString(picked) and (mode == "auto" or mode == "sustain" or mode == "survival") and R.book
        and R.book[picked] and not taken[picked] then
        note("aura_source", "event")
        R.aura = { name = picked, running = mine }
        if picked ~= mine then return picked end
        return
    end
    local value
    if attackers and type(FPLGearScores) == "table" and FPLGearScores.zone and FPLGearScores.zone == R.d.zone then
        local mixed = scoreProfile(boss and {label = boss .. " with adds"} or profile, true)
        local window = mixed and type(mixed.add_auras) == "table" and mixed.add_auras[attackers]
        if type(window) == "table" then
            local specific = auraValues(window, true)
            if next(specific) then
                value = specific
                note("aura_source", boss and "boss with adds" or "pack " .. attackers)
            end
        end
    end
    if not value then value = auraValues(scoreProfile(profile, true)) end
    local best, bestValue
    for _, name in ipairs(AURAS) do
        local v = value[name]
        if v and v > 0 and not taken[name] and (not bestValue or v > bestValue) then best, bestValue = name, v end
    end
    if not best and not active and R.book then
        for _, name in ipairs({ "Retribution Aura", "Devotion Aura" }) do
            if R.book[name] and not taken[name] then best = name; break end
        end
    end
    R.aura = best and { name = best, value = bestValue, running = mine } or nil
    if best and best ~= mine then return best end
end

-- Self-buffs to cast now: Righteous Fury when it is missing or near its end, and the best known blessing when
-- the player's own is missing or near its end. A blessing type already on the player from someone else is out,
-- and so is Kings under another percent-to-all-stats buff (a camp's Fish Bowl).
function R.buffs(profile, current)
    local now = GetTime()
    if R.need and not R.retryAura and not R.auras_changed and R.need_profile == profile and R.need_scores == FPLGearScores
        and now - R.need_time < 5 then return R.need end
    local ok, need = pcall(R.checkBuffs, profile, current)
    if not ok then      -- a failed read: suggest nothing rather than keep the last suggestion
        R.need, R.aura, R.prep = nil, nil, nil
        return {}
    end
    R.auras_changed, R.need_profile, R.need_scores, R.need_time = nil, profile, FPLGearScores, now
    R.need = need
    return R.need
end

function R.checkBuffs(profile, current)
    R.blessing, R.furyMissing = nil, nil
    -- False means the full read failed this refresh. Only the narrower read can help.
    local auras = current
    if current == nil then auras = myAuras() end
    R.retryAura = nil
    if not auras and R.book then
        local seen = myAuras(true) or stanceAuras(R.lastAuras)
        if seen then
            R.lastAuraTime = GetTime()
        elseif R.lastAuraTime and GetTime() - R.lastAuraTime < 2.5 then
            seen, R.retryAura = R.lastAuras, true
        end
        R.lastAuras = seen
        R.aura, R.prep = nil, nil
        local name = R.lastAuras and R.bestAura(profile, R.lastAuras)
        return name and { name } or {}
    end
    R.lastAuras = auras
    if auras then R.lastAuraTime = GetTime() end
    if not auras or not R.book then R.aura, R.prep = nil, nil; return {} end
    local okP, prep = pcall(R.prepList, profile, auras)
    R.prep = okP and prep or nil
    local need = {}
    local function have(name, mineOnly)
        for _, a in ipairs(auras) do
            if a.name == name and (a.mine or not mineOnly) then return a end
        end
    end
    if R.book["Righteous Fury"] then
        local rf = have("Righteous Fury", true)
        if not rf or (rf.left and rf.left < REFRESH_S) then table.insert(need, "Righteous Fury") end
        R.furyMissing = not rf
    end
    local okA, aura = pcall(R.bestAura, profile, auras)
    if not okA then R.aura, aura = nil, nil end     -- a failed aura read leaves the other buffs' checks standing
    if aura then table.insert(need, aura) end
    local taken, mine, allStats = {}, nil, false
    for _, a in ipairs(auras) do
        local kind = a.name:gsub("^Greater ", "")
        if FALLBACK[kind] then
            if a.mine then mine = a else taken[kind] = true end
        elseif a.text:find("all stats", 1, true) then
            allStats = true
        end
    end
    if mine and not (mine.left and mine.left < REFRESH_S) then return need end
    if allStats then taken["Blessing of Kings"] = true end
    local value, source = blessingValues(profile, not mine)
    local best, bestValue
    for _, name in ipairs(BLESSINGS) do
        local v = value[name]
        if R.book[name] and not taken[name] and v and (not bestValue or v > bestValue) then best, bestValue = name, v end
    end
    R.blessing = best and { name = best, value = bestValue, source = source } or nil
    if best then table.insert(need, best) end
    return need
end

-- Consumables and armor kits worth having before a pull, from Wowhead's Forever tooltips (item and buff spell IDs).
-- Spell power on each: all your threat is Holy, so Holy-only spell damage counts the same.
-- group: the PC table's name for the effect (config/consumables.yaml), under which a reminder is chosen.
local ELIXIRS = {
    { name = "Elixir of Holy Power", item = 21546, buff = 1310077, buff_name = "Holy Power", level = 40, sp = 40,
        group = "holy power" },
    { name = "Greater Arcane Elixir", item = 13454, buff = 17539, level = 47, sp = 35, group = "spell power" },
}
-- These also work before the next PC refresh or when an older advice table omits a carried item.
local FOODS = {
    { name = "Baked Salmon", item = 13935, level = 45, sp = 28 },
    { name = "Lobster Stew", item = 13933, level = 45, sp = 28 },
    { name = "Mithril Head Trout", item = 8364, level = 25, ap = 20 },
}
local OILS = {
    { name = "Brilliant Wizard Oil", item = 20749, level = 45 },
    { name = "Wizard Oil", item = 20750, level = 40 },
    { name = "Lesser Wizard Oil", item = 20746, level = 30 },
    { name = "Brilliant Mana Oil", item = 20748, level = 45 },
    { name = "Lesser Mana Oil", item = 20747, level = 40 },
    { name = "Shadow Oil", item = 3824, level = 24 },
    { name = "Frost Oil", item = 3829, level = 30 },
}
local KIT = { name = "Mystic Thick Armor Kit", item = 252462, enchant = 8489, level = 40, item_level = 25,
    slots = { 5, 7, 10, 8 }, sp = 5, armor = 32 }
-- the client's own slot names (INVTYPE_CHEST and so on), English when a global is missing
local SLOT_GLOBALS = { [5] = { "INVTYPE_CHEST", "Chest" }, [7] = { "INVTYPE_LEGS", "Legs" },
    [8] = { "INVTYPE_FEET", "Feet" }, [10] = { "INVTYPE_HAND", "Hands" } }
local function slotName(slot)
    local g = SLOT_GLOBALS[slot]
    local text = g and _G[g[1]]
    return plainString(text) and text or (g and g[2])
end

-- The item IDs the bag pass counts: the built-in list's, and the PC's consumables when its table is installed.
-- Built once per table.
local BUILT_IN_ITEMS = { [KIT.item] = true }
for _, list in ipairs({ ELIXIRS, FOODS, OILS }) do
    for _, e in ipairs(list) do BUILT_IN_ITEMS[e.item] = true end
end
local prepItems, prepItemsFor = BUILT_IN_ITEMS, nil
local function countedItems()
    local a = advice()
    local groups = a and type(a.consumables) == "table" and a.consumables or nil
    if groups == prepItemsFor then return prepItems end
    prepItems, prepItemsFor = BUILT_IN_ITEMS, groups
    if groups then
        prepItems = {}
        for id in pairs(BUILT_IN_ITEMS) do prepItems[id] = true end
        for _, g in ipairs(groups) do
            for _, e in ipairs(type(g) == "table" and type(g.items) == "table" and g.items or {}) do
                if type(e) == "table" and type(e.item) == "number" then prepItems[e.item] = true end
            end
        end
    end
    return prepItems
end

-- For foods outside the PC catalogue, require an explicit Well Fed effect. A health restore alone
-- is not a buff. Only inspect Food & Drink tooltips, once per item ID after the client loads them.
local foodInfo = {}
local function extraFood(id, bag, slot)
    if foodInfo[id] ~= nil then return foodInfo[id] end
    if not (C_Item and C_Item.GetItemInfo and ns.core and ns.core.Tip) then return false end
    local ok, name, _, _, _, level, _, _, _, _, _, _, class, sub = pcall(C_Item.GetItemInfo, id)
    if not ok or not plainNumber(class) or not plainNumber(sub) then return nil end
    if class ~= 0 or sub ~= 5 then foodInfo[id] = false; return false end
    if not plainString(name) or not plainNumber(level) then return nil end
    local lines = ns.core.Tip.get("bag", { bag = bag, slot = slot })
    for _, line in ipairs(lines or {}) do
        if plainString(line.l) and line.l:find("^Use:") then
            foodInfo[id] = line.l:lower():find("well fed", 1, true) and { item = id, name = name, level = level } or false
            return foodInfo[id]
        end
    end
    return false
end

-- The prep items in the bags: itemID -> { count, icon }, from one pass over the bags. Nil when the bags can't be read.
local function bagScan()
    if not (C_Container and C_Container.GetContainerNumSlots and C_Container.GetContainerItemInfo) then return nil end
    local found, complete = {}, true
    local PREP_ITEMS = countedItems()
    for bag = 0, NUM_BAG_SLOTS or 4 do
        local okN, n = pcall(C_Container.GetContainerNumSlots, bag)
        if not okN or not plainNumber(n) then
            complete = false
        else
            for slot = 1, n do
                local ok, info = pcall(C_Container.GetContainerItemInfo, bag, slot)
                if not ok or secret(info) then
                    complete = false
                elseif type(info) == "table" then
                    local id = info.itemID
                    local item = plainNumber(id) and (PREP_ITEMS[id] or extraFood(id, bag, slot))
                    if not plainNumber(id) or item == nil or (item and not plainNumber(info.stackCount)) then
                        complete = false
                    elseif item and info.stackCount > 0 then
                        local f = found[id] or { count = 0, food = type(item) == "table" and item or nil }
                        f.count = f.count + info.stackCount
                        if plainNumber(info.iconFileID) then f.icon = info.iconFileID end
                        found[id] = f
                    end
                end
            end
        end
    end
    return found, complete
end

-- How many of an item are in the bags (nil when unreadable), and its icon.
local function bagCount(bags, itemID)
    if not bags then return nil end
    local f = bags[itemID]
    local count, icon = f and f.count or 0, f and f.icon
    if not icon and C_Item and C_Item.GetItemInfo then
        local ok, _, _, _, _, _, _, _, _, _, tex = pcall(C_Item.GetItemInfo, itemID)
        if ok and plainNumber(tex) then icon = tex end
    end
    return count, icon
end

-- The enchant field of an equipped item's link: a number, 0 for none, nil when the link can't be read.
local function slotEnchant(slot)
    local ok, link = pcall(GetInventoryItemLink, "player", slot)
    if not ok or not plainString(link) then return nil, nil end
    return tonumber(link:match("item:%d+:(%d*)")) or 0, link
end

-- A temporary enchant of any kind rules out applying oil. Hidden reads cannot establish an empty slot. The second
-- result is whether an enchant was seen.
local function needsOil()
    if type(GetWeaponEnchantInfo) ~= "function" then return false, false end
    local ok, oiled = pcall(GetWeaponEnchantInfo)
    if not ok or secret(oiled) then return false, false end
    return oiled == false, oiled == true
end

-- The groups ticked in the consumables checklist (ConsumablesView.lua): group -> true. Reminders between pulls are
-- opt-in, so a group that isn't there gives none.
local NONE = {}
local function reminders()
    local chosen = settings().reminders
    return type(chosen) == "table" and chosen or NONE
end

-- One row per group. The PC's values decide between carried items. Its budget choice applies only when none is
-- carried. Without a budget choice, the best alternative is labelled separately. mode: nil for the reminders (the
-- chosen groups that are missing), "missing" for every group that is missing, "all" for every group, `up` on those
-- that are active.
local function advisedPrep(groups, level, has, fed, oil, bags, out, mode, chosen)
    for _, g in ipairs(groups) do
        local key = type(g) == "table" and (g.group or g.kind)
        if key and type(g.items) == "table" and (mode or chosen[key]) then
            local up = (g.kind == "food" and fed) or (g.kind == "weapon" and not oil)
            local active, best, buy, alternative
            for _, e in ipairs(g.items) do
                if type(e) == "table" and type(e.item) == "number" and type(e.name) == "string" then
                    if e.buff and has[e.buff] then up, active = true, e; break end
                    if type(e.level) == "number" and level >= e.level then
                        local f = bags[e.item]
                        if f and f.count > 0 and (not best or (tonumber(e.value) or 0) > (tonumber(best.value) or 0)) then
                            best = e
                        end
                        if e.item == g.buy then buy = e end
                        if mode and not alternative then alternative = e end
                    end
                end
            end
            local e = active or best or buy or alternative
            if e and (not up or mode == "all") then
                local count, icon = bagCount(bags, e.item)
                out[#out + 1] = { kind = g.kind, group = key, item = e.item, name = e.name, icon = icon, count = count,
                    value = tonumber(e.value), budget = e == buy and not best, up = up or nil }
            end
        end
    end
end

local function fallbackGroup(out, kind, items, bags, level, weights, mode, up)
    local at = #out + 1
    for i, row in ipairs(out) do
        if row.kind == kind then
            if row.count > 0 then return end
            at = i
            break
        end
    end
    local choice
    for _, e in ipairs(items) do
        if level >= e.level then
            choice = choice or e
            if bags[e.item] then choice = e; break end
        end
    end
    if kind == "food" and not (choice and bags[choice.item]) then
        for _, f in pairs(bags) do
            local e = f.food
            if e and level >= e.level and (not choice or not bags[choice.item] or e.item < choice.item) then
                choice = e
            end
        end
    end
    if not choice then return end
    local f = bags[choice.item]
    if not f and (out[at] or not mode) then return end
    local weight = weights and weights[choice.ap and "Attack power" or "Spell power"]
    local amount = choice.ap or choice.sp
    out[at] = { kind = kind, group = kind, item = choice.item, name = choice.name, count = f and f.count or 0,
        icon = f and f.icon, value = amount and plainNumber(weight) and amount * weight or nil, up = up or nil }
end

-- What is missing for the next pull: { kind, name, icon, count, slot, slot_name, value, known }, what the bags
-- hold first, then best value first. The consumables are the PC's groups when its advice table is installed, and
-- the built-in elixirs, oils and food otherwise. A built-in value is in Stamina equivalents with the pull size's weights
-- (nil without them). A kit's value is net of the enchant it replaces, from the PC's table when the enchant is
-- still the one it saw (nil otherwise). mode: as in advisedPrep. Without one, only the groups ticked in the
-- consumables checklist count, and nothing is read when none is.
function R.prepList(profile, auras, mode)
    local chosen = reminders()
    if not mode and (R.savedSettings().prep == false or next(chosen) == nil) then return nil end
    local level = UnitLevel("player")
    if not plainNumber(level) then return nil end
    local p = scoreProfile(profile)
    local w = p and type(p.weights) == "table" and p.weights or nil
    local sp = w and plainNumber(w["Spell power"]) and w["Spell power"] or nil
    local has = {}
    local fed = false
    for _, a in ipairs(auras) do
        local key = a.spell_id or a.name
        if key then has[key] = true end
        if a.name == "Well Fed" or a.spell_id == 1249519 or a.spell_id == 1249520 then fed = true end
    end
    -- the bag pass is kept until a bag event, when the client sends them (BAG_UPDATE_DELAYED, seen on Forever)
    -- a pass with a failed read is used once and not kept
    local bags, complete = mode ~= "missing" and R.bag_events and R.bags, true
    if not bags then bags, complete = bagScan() end
    if not bags or (mode and not complete) then return nil end
    if R.bag_events and complete then R.bags = bags end
    local out = {}
    local a = advice()
    local groups = a and type(a.consumables) == "table" and a.consumables or nil
    local oil = needsOil()
    if groups then
        advisedPrep(groups, level, has, fed, oil, bags, out, mode, chosen)
    else
        for _, e in ipairs(ELIXIRS) do
            local up = has[e.buff] or has[e.buff_name or e.name]
            if level >= e.level and (mode or chosen[e.group]) and (not up or mode == "all") then
                local count, icon = bagCount(bags, e.item)
                table.insert(out, { kind = "elixir", group = e.group, item = e.item, name = e.name, icon = icon,
                    count = count or 0, value = sp and e.sp * sp, up = up })
            end
        end
    end
    if (mode or chosen.food) and (not fed or mode == "all") then
        fallbackGroup(out, "food", FOODS, bags, level, w, mode, fed)
    end
    if (mode or chosen.weapon) and (oil or mode == "all") then
        fallbackGroup(out, "weapon", OILS, bags, level, w, mode, not oil)
    end
    if level >= KIT.level and (mode or chosen.kit) then
        local count, icon = bagCount(bags, KIT.item)
        local kits = p and type(p.kits) == "table" and p.kits or {}
        for _, slot in ipairs(KIT.slots) do
            local enchant, link = slotEnchant(slot)
            local ilvl = link and C_Item and C_Item.GetDetailedItemLevelInfo and select(2, pcall(C_Item.GetDetailedItemLevelInfo, link))
            local pc = kits[slot]
            local value = type(pc) == "table" and pc.enchant == enchant and plainNumber(pc.value) and pc.value or nil
            -- a kit worth no more than the enchant it would replace isn't listed; another enchant the PC hasn't
            -- valued is listed as unknown, so the panel says to check it rather than to replace it
            if link and enchant ~= KIT.enchant and (not plainNumber(ilvl) or ilvl >= KIT.item_level)
                and not (value and value <= 0) then
                local known = plainNumber(ilvl) and (enchant == 0 or value ~= nil) or false
                table.insert(out, { kind = "kit", group = "kit", item = KIT.item, name = KIT.name, icon = icon,
                    count = count or 0, slot = slot, slot_name = slotName(slot), value = value, known = known })
            end
        end
    end
    table.sort(out, function(a, b)
        local ia, ib = (a.count or 0) > 0, (b.count or 0) > 0
        if ia ~= ib then return ia end          -- what can be used now comes first
        if (a.value ~= nil) ~= (b.value ~= nil) then return a.value ~= nil end
        if a.value and b.value and a.value ~= b.value then return a.value > b.value end
        if (a.slot or 0) ~= (b.slot or 0) then return (a.slot or 0) < (b.slot or 0) end
        return tostring(a.name) < tostring(b.name)
    end)
    if mode then return out end
    return #out > 0 and out or nil
end

-- Every consumable group for the checklist, out of combat: { group, kind, item, name, count, budget, up, on, slots }.
-- `up` is an effect that is active, `on` a reminder you ticked, `slots` the armor slots a kit would go on. Or nil and
-- the reason, "combat" or "hidden".
function R.consumables()
    if R.pull or InCombatLockdown() then return nil, "combat" end
    local auras, d = myAuras(), L.data()
    local rows = auras and R.prepList(d and R.profile(d) or {}, auras, "all")
    if not rows then return nil, "hidden" end
    local chosen, out, kit = reminders(), {}, nil
    local _, oiled = needsOil()
    for _, e in ipairs(rows) do
        if e.kind == "weapon" then e.up = oiled or nil end          -- hidden is not the same as active
        if e.kind ~= "kit" then
            out[#out + 1] = e
        elseif kit then
            kit.slots = kit.slots .. ", " .. e.slot_name
        else
            kit, e.slots = e, e.slot_name
            out[#out + 1] = e
        end
        e.on = chosen[e.group] == true
    end
    return out
end

-- Ticks or clears one group's reminder. The next buff check, at once, reads the list again.
function R.remind(group, on)
    local s = settings()
    if type(s.reminders) ~= "table" then s.reminders = {} end
    s.reminders[group] = on and true or nil
    R.prep, R.need, R.dirty = nil, nil, true
end

function R.missingConsumables()
    if R.pull or InCombatLockdown() then return { "Check missing consumables out of combat." } end
    local auras, d = myAuras(), L.data()
    local rows = auras and R.prepList(d and R.profile(d) or {}, auras, "missing")
    if not rows then return { "Could not read bags or buffs. Try again in a moment." } end
    local budget, other = {}, {}
    for _, e in ipairs(rows) do
        if e.count == 0 then
            local list = e.budget and budget or other
            local name = e.name
            if e.kind == "kit" then
                name = name .. " (" .. e.slot_name .. (e.known and "" or ", check enchant") .. ")"
            end
            list[#list + 1] = name
        end
    end
    if #budget == 0 and #other == 0 then return { "No missing consumables to recommend." } end
    if #budget > 0 then table.insert(budget, 1, "Within the PC buying budget") end
    if #other > 0 then
        if #budget > 0 then budget[#budget + 1] = "" end
        budget[#budget + 1] = "Other options outside the buying plan"
        for _, name in ipairs(other) do budget[#budget + 1] = name end
    end
    return budget
end

-- The next talent of the PC's order while a point it expects by this level is unspent, such as "Iron Creed 2/3";
-- nil otherwise. The ranks are the newest snapshot's (one is taken a few seconds after a level-up and after each
-- talent change), so this calls no talent API. Nil too when the saved build has left the order: a point went
-- elsewhere, and the PC searches a new order at its next refresh.
function R.talentHint()
    local a = advice()
    local plan = a and a.talents
    local db = ForeverProtLoggerDB
    local snaps = type(db) == "table" and db.snapshots
    local snap = type(snaps) == "table" and snaps[#snaps]
    local level = UnitLevel("player")
    if type(plan) ~= "table" or type(plan.steps) ~= "table" or type(plan.points) ~= "number"
        or type(snap) ~= "table" or not plainNumber(level) then return nil end
    -- kept until the table, the newest snapshot or the level changes
    if R.hint_plan == plan and R.hint_snap == snap and R.hint_level == level then return R.hint end
    R.hint_plan, R.hint_snap, R.hint_level, R.hint = plan, snap, level, nil
    local talents = snap.talents
    local nodes = type(talents) == "table" and talents.nodes
    if type(nodes) ~= "table" or talents.staged == true then return nil end
    if type(snap.header) ~= "table" or snap.header.guid ~= a.character_guid then return nil end
    local rank, spent = {}, 0
    for _, n in ipairs(nodes) do
        if type(n) == "table" and type(n.name) == "string" and type(n.rank) == "number" then
            rank[n.name] = n.rank
            spent = spent + n.rank
        end
    end
    local due = plan.points
    for _, step in ipairs(plan.steps) do
        if type(step) ~= "table" or type(step.level) ~= "number" or type(step.rank) ~= "number"
            or type(step.name) ~= "string" then return nil end
        if step.level <= level then due = due + 1 end
    end
    local taken = spent - plan.points
    if taken < 0 or spent >= due then return nil end
    for i, step in ipairs(plan.steps) do
        local have = rank[step.name] or 0
        if i <= taken then
            if have < step.rank then return nil end             -- a point went elsewhere
        else
            if have ~= step.rank - 1 then return nil end        -- a later step was taken first
            R.hint = step.name .. " " .. step.rank .. (type(step.max) == "number" and ("/" .. step.max) or "")
            return R.hint
        end
    end
    return nil
end

-- Blessings cast for a moment in a fight. They say nothing about a member's lasting blessing.
local BRIEF = { ["Blessing of Freedom"] = true, ["Blessing of Protection"] = true, ["Blessing of Sacrifice"] = true }

-- Your lasting blessing on a party member, out of combat: its name, spell ID and seconds left (nil: no end), false for
-- none, or nil when the client hides the member's buffs. The filter leaves only the buffs that you cast;
-- isFromPlayerOrPlayerPet would not tell yours from another paladin's.
function R.partyBlessing(unit)
    if not (C_UnitAuras and C_UnitAuras.GetAuraDataByIndex) then return nil end
    for i = 1, 40 do
        local ok, a = pcall(C_UnitAuras.GetAuraDataByIndex, unit, i, "HELPFUL|PLAYER")
        if not ok or secret(a) then return nil end
        if type(a) ~= "table" then return false end
        if secret(a.name) or secret(a.sourceUnit) then return nil end
        if (a.sourceUnit == nil or a.sourceUnit == "player") and plainString(a.name)
            and a.name:find("Blessing of ", 1, true) and not BRIEF[a.name] then
            local left = plainNumber(a.expirationTime) and plainNumber(a.duration) and a.duration > 0
                and a.expirationTime - GetTime() or nil
            return a.name, plainNumber(a.spellId) and a.spellId or nil, left
        end
    end
    return false
end

-- What to cast on a party member who has no blessing of yours, best first (config/facts.yaml, blessing.healer and
-- blessing.others). Priests get the healer's order without an assigned role too. Might adds melee attack power only.
local KINGS, MIGHT, WISDOM = BLESSINGS[1], BLESSINGS[2], BLESSINGS[3]
local HEALER, MELEE, OTHER = { WISDOM, KINGS }, { KINGS, MIGHT }, { KINGS, WISDOM }
local ORDER = { PRIEST = HEALER, WARRIOR = MELEE, ROGUE = MELEE, DRUID = MELEE, SHAMAN = MELEE, PALADIN = MELEE }

-- The blessing for a party member, out of combat: the first of the order that you know and no other paladin has put
-- there. nil when none is left.
function R.memberBlessing(unit, class, role)
    local taken = {}
    for i = 1, 40 do
        local ok, a = pcall(C_UnitAuras.GetAuraDataByIndex, unit, i, "HELPFUL")
        if not ok or secret(a) or type(a) ~= "table" then break end
        if plainString(a.name) then taken[a.name:gsub("^Greater ", "")] = true end
    end
    for _, name in ipairs(role == "HEALER" and HEALER or ORDER[class] or OTHER) do
        if R.book and R.book[name] and not taken[name] then return name end
    end
end

R.REFRESH_S = REFRESH_S
L.myAuras, L.ALL_AURAS, L.stanceAuras = myAuras, ALL_AURAS, stanceAuras
