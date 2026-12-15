-- ForeverProtLogger: snapshots and the bank.
-- The .toc loads it after the files above it. The module tables, constants and DB come from
-- ForeverProtLogger.lua through the addon's private table (ns.core).
local ADDON_NAME, ns = ...
local C = ns.core
local VERSION, SCHEMA_VERSION, U, API, Tip, Ev = C.VERSION, C.SCHEMA_VERSION, C.U, C.API, C.Tip, C.Ev
local Snap, Bank, Pulls = C.Snap, C.Bank, C.Pulls
local DB
C.onDB(function(db) DB = db end)

-- =========================================================================
-- Snapshots
-- =========================================================================
Snap.SECTIONS = { "header", "stats", "auras", "talents", "spellbook", "equipped", "bags" }
Snap.loginScheduled, Snap.loginDone = false, false
Snap.auto = {}             -- reasons waiting for the debounce timer
Snap.pending = nil         -- reasons queued during combat
Snap.pendingOpts = nil
Snap.unsaved = 0           -- snapshots stored since login (not on disk until /reload)
Snap.cur = nil             -- the snapshot being captured
Snap.retryWanted = false   -- set when item data or talents were not ready

function Snap.inCombat()
    if Pulls.cur then return true end                    -- between PLAYER_REGEN_DISABLED and _ENABLED
    local a = U.get("InCombatLockdown")                  -- confirmed on Forever 2026-12-09
    local b = U.get("UnitAffectingCombat", "player")     -- confirmed on Forever 2026-12-09
    return U.truthy(a) or U.truthy(b)
end

function Snap.note(msg)
    if Snap.cur then Snap.cur.missing[#Snap.cur.missing + 1] = msg end
end

function Snap.retry(msg)
    Snap.note(msg)
    Snap.retryWanted = true
end

function Snap.noteApi(kind, label)
    if not Snap.cur or not label then return end
    local m = Snap.cur.api[kind]
    if not m then m = {}; Snap.cur.api[kind] = m end
    m[label] = (m[label] or 0) + 1
end

function Snap.instanceInfo()
    local ok, _, r = U.pcallRaw("GetInstanceInfo")           -- confirmed on Forever 2026-12-08
    if not ok then return nil end
    local c = U.clean
    return { name = U.text(r[1]), type = c(r[2]), difficulty_id = c(r[3]), difficulty_name = U.text(r[4]),
             max_players = c(r[5]), map_id = c(r[8]) }
end

function Snap.header()
    local h = {}
    h.name = U.text(U.get("UnitName", "player"))             -- confirmed
    h.realm = U.text(U.get("GetRealmName"))                  -- confirmed 2026-12-09: "" on Forever
    h.guid = U.text(U.get("UnitGUID", "player"))             -- confirmed
    h.level = U.get("UnitLevel", "player")                   -- confirmed
    local okC, _, c = U.pcallRaw("UnitClass", "player")      -- confirmed
    if okC then h.class, h.class_file, h.class_id = U.text(c[1]), U.clean(c[2]), U.clean(c[3]) end
    h.race = U.text(U.get("UnitRace", "player"))             -- confirmed on Forever 2026-12-09
    h.faction = U.text(U.get("UnitFactionGroup", "player"))  -- confirmed on Forever 2026-12-09
    h.zone = U.text(U.get("GetRealZoneText"))                -- confirmed on Forever 2026-12-09
    h.subzone = U.text(U.get("GetSubZoneText"))              -- confirmed on Forever 2026-12-09
    h.map_id = U.get("C_Map.GetBestMapForUnit", "player")    -- confirmed 2026-12-09 (nil inside Zul'Farrak)
    local okI, _, inst = U.pcallRaw("IsInInstance")          -- confirmed
    h.in_instance = okI and U.truthy(inst[1]) or false       -- secret counts as false
    if h.in_instance then h.instance = Snap.instanceInfo() end
    h.out_of_combat = not Snap.inCombat()
    local hp, hpMax = U.get("UnitHealth", "player"), U.get("UnitHealthMax", "player")   -- UnitHealth: hidden on Forever, even out of combat (2026-12-09)
    h.health, h.health_max = hp, hpMax
    if type(hp) == "number" and type(hpMax) == "number" then h.full_health = hp >= hpMax
    else h.full_health = "unknown" end
    h.mana_max = U.get("UnitPowerMax", "player", 0)          -- confirmed
    local mp = U.get("UnitPower", "player", 0)               -- secret on Forever (confirmed 2026-12-08)
    if type(mp) == "number" and type(h.mana_max) == "number" then h.full_mana = mp >= h.mana_max
    else h.full_mana = "unknown" end
    h.mounted = U.truthy(U.get("IsMounted"))                 -- confirmed on Forever 2026-12-09
    h.resting = U.truthy(U.get("IsResting"))                 -- confirmed on Forever 2026-12-09
    local okB, _, b = U.pcallRaw("GetBuildInfo")             -- confirmed
    if okB then
        h.build = { version = U.clean(b[1]), build = U.clean(b[2]), date = U.clean(b[3]), interface = U.clean(b[4]) }
    end
    return h
end

-- CR_* constants by value (confirmed on Forever 2026-12-08: CR_DEFENSE_SKILL = 2,
-- CR_DODGE = 3, CR_PARRY = 4, CR_BLOCK = 5, CR_HIT_MELEE = 6, CR_HIT_SPELL = 8,
-- CR_CRIT_MELEE = 9, CR_CRIT_SPELL = 11, CR_HASTE_MELEE = 18, CR_EXPERTISE = 24).
Snap.CR_NAMES = {
    "CR_WEAPON_SKILL", "CR_DEFENSE_SKILL", "CR_DODGE", "CR_PARRY", "CR_BLOCK", "CR_HIT_MELEE",
    "CR_HIT_RANGED", "CR_HIT_SPELL", "CR_CRIT_MELEE", "CR_CRIT_RANGED", "CR_CRIT_SPELL",
    "CR_HIT_TAKEN_MELEE", "CR_HIT_TAKEN_RANGED", "CR_HIT_TAKEN_SPELL", "CR_CRIT_TAKEN_MELEE",
    "CR_CRIT_TAKEN_RANGED", "CR_CRIT_TAKEN_SPELL", "CR_HASTE_MELEE", "CR_HASTE_RANGED",
    "CR_HASTE_SPELL", "CR_WEAPON_SKILL_MAINHAND", "CR_WEAPON_SKILL_OFFHAND",
    "CR_WEAPON_SKILL_RANGED", "CR_EXPERTISE", "CR_ARMOR_PENETRATION", "CR_MASTERY",
}

function Snap.crNames()
    if not Snap.crMap then
        local m = {}
        for _, name in ipairs(Snap.CR_NAMES) do
            local v = _G[name]
            if type(v) == "number" and not U.isSecret(v) and m[v] == nil then m[v] = name end
        end
        Snap.crMap = m
    end
    return Snap.crMap
end

-- Sheet stats as the raw API returns (positions documented in the README).
-- All calls confirmed on Forever: 2026-12-08, or 2026-12-09 where marked.
function Snap.stats()
    local s = { UnitStat = {}, GetSpellCritChance = {}, GetSpellBonusDamage = {}, UnitResistance = {}, ratings = {} }
    for i = 1, 5 do s.UnitStat[i] = U.raw("UnitStat", "player", i) end
    s.UnitArmor = U.raw("UnitArmor", "player")
    s.UnitDefenseSkill = U.raw("UnitDefenseSkill", "player")            -- confirmed on Forever 2026-12-09: 234, 30
    s.UnitAttackPower = U.raw("UnitAttackPower", "player")
    s.UnitDamage = U.raw("UnitDamage", "player")
    s.UnitAttackSpeed = U.raw("UnitAttackSpeed", "player")
    s.UnitHealthMax = U.raw("UnitHealthMax", "player")
    s.UnitPowerMax = U.raw("UnitPowerMax", "player", 0)
    for _, name in ipairs({ "GetDodgeChance", "GetParryChance", "GetBlockChance", "GetShieldBlock",
                            "GetCritChance", "GetHitModifier", "GetSpellHitModifier",
                            "GetSpellBonusHealing", "GetManaRegen", "GetExpertise" }) do
        s[name] = U.raw(name)
    end
    s.GetExpertisePercent = U.raw("GetExpertisePercent")                 -- confirmed on Forever 2026-12-09: 0, 0, 0
    for school = 1, 7 do
        s.GetSpellCritChance[school] = U.raw("GetSpellCritChance", school)
        s.GetSpellBonusDamage[school] = U.raw("GetSpellBonusDamage", school)
    end
    for school = 0, 6 do s.UnitResistance[school + 1] = U.raw("UnitResistance", "player", school) end
    local names = Snap.crNames()
    for i = 1, 30 do
        local rating, bonus = U.get("GetCombatRating", i), U.get("GetCombatRatingBonus", i)
        local nz = (type(rating) == "number" and rating ~= 0) or (type(bonus) == "number" and bonus ~= 0)
                   or rating == "<secret>" or bonus == "<secret>"
        if nz then s.ratings[#s.ratings + 1] = { index = i, name = names[i], rating = rating, bonus = bonus } end
    end
    Snap.noteApi("defense", s.UnitDefenseSkill == "<missing>" and "UnitDefenseSkill missing" or "UnitDefenseSkill")
    return s
end

-- Auras on the player, helpful then harmful.  All 40 indexes are read: the list
-- can have nil holes.  Sorted by spell ID so the order doesn't change the hash.
function Snap.auras()
    local list, now = {}, GetTime()
    for _, filter in ipairs({ "HELPFUL", "HARMFUL" }) do
        for i = 1, 40 do
            local ok, a = pcall(API.GetAura, "player", i, filter)      -- confirmed on Forever 2026-12-08
            if ok and type(a) == "table" then
                local r = { filter = filter, v_index = i, spell_id = U.clean(a.spellID), name = U.text(a.name),
                            source = U.clean(a.sourceUnit), from_player = U.clean(a.fromPlayer),
                            stacks = U.clean(a.count), duration = U.clean(a.duration),
                            v_expiration = U.clean(a.expirationTime), v_instance = U.clean(a.auraInstanceID),
                            points = U.clean(a.points) }
                r.mine = (r.source == "player")
                if type(r.v_expiration) == "number" and r.v_expiration > 0 then
                    r.v_remaining = U.round(r.v_expiration - now, 1)
                end
                if type(r.spell_id) == "number" then
                    r.rank = U.text(U.get("C_Spell.GetSpellSubtext", r.spell_id))       -- confirmed
                    r.desc = U.text(U.get("C_Spell.GetSpellDescription", r.spell_id))   -- confirmed
                end
                local instance = (not U.isSecret(a.auraInstanceID)) and a.auraInstanceID or nil
                local lines, label = Tip.get("aura", { unit = "player", index = i, filter = filter,
                                                       instance = instance })
                r.tooltip = lines
                Snap.noteApi("aura_tooltip", label)
                list[#list + 1] = r
            end
        end
    end
    table.sort(list, function(x, y)
        if x.filter ~= y.filter then return x.filter > y.filter end        -- HELPFUL first
        local ix, iy = tonumber(x.spell_id) or 0, tonumber(y.spell_id) or 0
        if ix ~= iy then return ix < iy end
        return tostring(x.source) < tostring(y.source)
    end)
    return list
end

-- ---- Talents ------------------------------------------------------------------
-- Forever has one trait tree (1100, 51 nodes; confirmed 2026-12-08).  The chain
-- GetActiveConfigID > GetConfigInfo > GetTreeNodes > GetNodeInfo > GetEntryInfo >
-- GetDefinitionInfo > C_Spell.GetSpellInfo gave the names of the 14 ranked talents
-- in the probe; unranked nodes' names come the same way (2026-12-09: 51 of 51 named).
Snap.TAB_NAMES = { PALADIN = { "Holy", "Protection", "Retribution" } }

function Snap.talentNode(configID, nodeID)
    local ni = U.get("C_Traits.GetNodeInfo", configID, nodeID)
    if type(ni) ~= "table" then return nil end
    local n = { node_id = U.clean(nodeID), max_rank = ni.maxRanks, x = ni.posX, y = ni.posY,
                group_ids = ni.groupIDs, type = ni.type, visible = ni.isVisible }
    -- GetNodeInfo has several rank fields.  currentRank gave the right 37 points in
    -- probe 0.1.3; which field moves while a talent pick is staged but not applied
    -- is unknown, so all of them are kept whenever they disagree.
    local raw = { current = ni.currentRank, active = ni.activeRank, purchased = ni.ranksPurchased,
                  increased = ni.ranksIncreased,
                  entry = type(ni.activeEntry) == "table" and ni.activeEntry.rank or nil }
    local rank = raw.current
    if type(rank) ~= "number" then rank = raw.active end
    if type(rank) ~= "number" then rank = raw.purchased end
    if type(rank) == "number" then
        n.rank = rank
    else
        n.rank = 0
        Snap.note("talent node " .. tostring(n.node_id) .. ": rank unreadable (" .. tostring(rank) .. ")")
    end
    for k, v in pairs(raw) do
        if v ~= nil and v ~= n.rank and not (k == "increased" and v == 0) then n.rank_raw = raw; break end
    end
    local entryID = type(ni.activeEntry) == "table" and ni.activeEntry.entryID or nil
    if type(entryID) ~= "number" and type(ni.entryIDs) == "table" then entryID = ni.entryIDs[1] end
    n.entry_id = entryID
    if type(entryID) ~= "number" then return n end
    local ei = U.get("C_Traits.GetEntryInfo", configID, entryID)
    if type(ei) == "table" and type(ei.definitionID) == "number" then
        n.definition_id = ei.definitionID
        local di = U.get("C_Traits.GetDefinitionInfo", ei.definitionID)
        if type(di) == "table" then
            n.spell_id = di.spellID or di.overriddenSpellID
            local name
            if type(n.spell_id) == "number" then
                local si = U.get("C_Spell.GetSpellInfo", n.spell_id)
                name = type(si) == "table" and si.name or nil
                n.desc = U.text(U.get("C_Spell.GetSpellDescription", n.spell_id))
            end
            n.name = U.text(name or di.overrideName)
        end
    end
    -- Rank-specific text (confirmed on Forever 2026-12-09).  Tooltip numbers are parsed in Python.
    n.desc_rank = U.text(U.get("C_Traits.GetTraitDescription", entryID, math.max(n.rank, 1)))
    return n
end

-- Tabs: the client has no tab API, so tabs are taken to be the clusters of node
-- x positions (assumed; the probe's Prot nodes sit at x 5020-6820 and the Ret
-- nodes at 9080-10880).  Python can recompute them from x.
function Snap.talentTabs(t)
    local xs = {}
    for _, n in ipairs(t.nodes) do if type(n.x) == "number" then xs[#xs + 1] = n.x end end
    table.sort(xs)
    local bounds = {}
    for _, x in ipairs(xs) do
        local b = bounds[#bounds]
        if b and x - b.max <= 1200 then b.max = x else bounds[#bounds + 1] = { min = x, max = x } end
    end
    local names = Snap.TAB_NAMES[Snap.classFile or ""]
    if not names or #names ~= #bounds then names = nil end
    for i, b in ipairs(bounds) do
        t.tabs[i] = { index = i, name = names and names[i] or ("Tab " .. i), points = 0, min_x = b.min, max_x = b.max }
    end
    local total = 0
    for _, n in ipairs(t.nodes) do
        if type(n.x) == "number" then
            for i, b in ipairs(bounds) do
                if n.x >= b.min and n.x <= b.max then n.tab = i; break end
            end
        end
        if n.tab then t.tabs[n.tab].points = t.tabs[n.tab].points + n.rank end
        total = total + n.rank
    end
    t.points = total
    local parts = {}
    for i, tab in ipairs(t.tabs) do parts[i] = tostring(tab.points) end
    t.summary = table.concat(parts, "/")
    t.tab_source = "assumed: tabs are clusters of node x positions (gap > 1200), named left to right"
    table.sort(t.nodes, function(a, b)
        local ta, tb = a.tab or 99, b.tab or 99
        if ta ~= tb then return ta < tb end
        local ya, yb = tonumber(a.y) or 0, tonumber(b.y) or 0
        if ya ~= yb then return ya < yb end
        local xa, xb = tonumber(a.x) or 0, tonumber(b.x) or 0
        if xa ~= xb then return xa < xb end
        return (tonumber(a.node_id) or 0) < (tonumber(b.node_id) or 0)
    end)
end

function Snap.talents()
    local t = { nodes = {}, tabs = {}, tree_ids = {} }
    local okC, _, c = U.pcallRaw("UnitClass", "player")
    Snap.classFile = okC and U.clean(c[2]) or nil
    local configID = U.get("C_ClassTalents.GetActiveConfigID")         -- confirmed (268209)
    if type(configID) ~= "number" then Snap.retry("talents: no active trait config yet"); return t end
    t.config_id = configID
    t.spec_index = U.get("C_SpecializationInfo.GetSpecialization")     -- confirmed (1)
    t.unspent = U.raw("GetNumUnspentTalents")                          -- confirmed on Forever 2026-12-09: 0
    local ci = U.get("C_Traits.GetConfigInfo", configID)               -- confirmed
    if type(ci) ~= "table" or type(ci.treeIDs) ~= "table" then
        Snap.retry("talents: GetConfigInfo returned nothing"); return t
    end
    for _, treeID in ipairs(ci.treeIDs) do
        t.tree_ids[#t.tree_ids + 1] = treeID
        local g = U.get("C_Traits.GetGroupDisplayInfoByTreeID", treeID)   -- confirmed 2026-12-09; diagnostic only
        if g ~= nil then t.groups_raw = g end
        local nodes = U.get("C_Traits.GetTreeNodes", treeID)
        if type(nodes) == "table" then
            for _, nodeID in ipairs(nodes) do
                local n = Snap.talentNode(configID, nodeID)
                if n then t.nodes[#t.nodes + 1] = n end
            end
        end
    end
    if #t.nodes == 0 then Snap.retry("talents: no nodes"); return t end
    -- Picks made in the talent UI but not applied (confirmed on Forever 2026-12-09:
    -- false with none pending).  Such a snapshot is kept but marked incomplete.
    t.staged = U.get("C_Traits.ConfigHasStagedChanges", configID)
    if t.staged == true then Snap.note("talents: talent changes were pending (not applied)") end
    local unnamed, unnamedRanked = 0, 0
    for _, n in ipairs(t.nodes) do
        if n.name == nil then
            unnamed = unnamed + 1
            if n.rank > 0 then unnamedRanked = unnamedRanked + 1 end
        end
    end
    t.unnamed = unnamed
    if unnamedRanked > 0 then Snap.note("talents: " .. unnamedRanked .. " ranked node(s) without a name") end
    Snap.talentTabs(t)
    return t
end

-- ---- Spellbook ----------------------------------------------------------------
-- Every slot (each rank of a spell is its own slot; confirmed 2026-12-08: 4 skill
-- lines, 103 slots, Holy Shield Rank 1 = 20925 at slot 49).
-- Returns false if the spellbook couldn't be read whole (a skill line's offset or
-- size was secret, or the line count was unreadable).
function Snap.eachSpellSlot(fn)
    local okN, nTabs = pcall(API.GetNumSpellTabs)
    if not okN or U.isSecret(nTabs) or type(nTabs) ~= "number" then return false end
    local whole = true
    for tab = 1, nTabs do
        local okT, info = pcall(API.GetSpellTabInfo, tab)
        if not okT or type(info) ~= "table" then
            whole = false
            Snap.note("spellbook line " .. tab .. ": unreadable")
        elseif U.isSecret(info.offset) or U.isSecret(info.numSlots) then
            whole = false
            Snap.note("spellbook line " .. tab .. ": offset or size is secret")
        elseif type(info.offset) == "number" and type(info.numSlots) == "number" then
            fn("tab", tab, info)
            local bad = 0
            for slot = info.offset + 1, info.offset + info.numSlots do
                local okS, sp = pcall(API.GetSpellBookItem, slot)
                if not okS then bad = bad + 1
                elseif type(sp) == "table" then fn("slot", tab, sp, slot) end
            end
            if bad > 0 then
                whole = false
                Snap.note(string.format("spellbook line %d: %d slot(s) unreadable", tab, bad))
            end
        else
            whole = false
            Snap.note("spellbook line " .. tab .. ": no offset or size")
        end
    end
    return whole
end

-- The list of spellbook spell IDs, or "" if it couldn't be read whole.
function Snap.spellSig()
    local ids = {}
    local whole = Snap.eachSpellSlot(function(what, _, sp)
        if what == "slot" and type(sp.spellID) == "number" and not U.isSecret(sp.spellID) then
            ids[#ids + 1] = sp.spellID
        end
    end)
    if not whole then return "" end
    return table.concat(ids, ",")
end

function Snap.spellCost(id)
    local ok, costs = pcall(API.GetSpellPowerCost, id)                 -- confirmed
    if not ok or type(costs) ~= "table" then return nil end
    local out = {}
    for _, c in ipairs(costs) do
        if type(c) == "table" then
            out[#out + 1] = { type = U.clean(c.type), name = U.clean(c.name), cost = U.clean(c.cost),
                              min_cost = U.clean(c.minCost) }
        end
    end
    return out
end

function Snap.spellbook()
    local sb, ids, bank = { tabs = {}, spells = {} }, {}, Snap.spellBank()
    local whole = Snap.eachSpellSlot(function(what, tab, x, slot)
        if what == "tab" then
            sb.tabs[#sb.tabs + 1] = { index = tab, name = U.text(x.name), offset = U.clean(x.offset),
                                      count = U.clean(x.numSlots) }
            return
        end
        local r = { slot = slot, tab = tab, name = U.text(x.name), rank = U.text(x.rank), spell_id = U.clean(x.spellID),
                    type = U.clean(x.kind), passive = U.clean(x.passive) }
        if type(r.spell_id) == "number" then
            ids[#ids + 1] = r.spell_id
            r.cost = Snap.spellCost(r.spell_id)
            r.base_cd = U.raw("GetSpellBaseCooldown", r.spell_id)       -- confirmed on Forever 2026-12-09
            local okC, cd = pcall(API.GetSpellCooldown, r.spell_id)     -- confirmed
            if okC and type(cd) == "table" then
                r.v_cooldown = { start = U.clean(cd.start), duration = U.clean(cd.duration) }
            end
        end
        local lines, label = Tip.get("spellbook", { slot = slot, bank = bank, spell_id = r.spell_id })
        r.tooltip = lines
        Snap.noteApi("spell_tooltip", label)
        sb.spells[#sb.spells + 1] = r
    end)
    if not whole or #sb.spells == 0 then
        Snap.note(string.format("spellbook: %d spell(s) read%s", #sb.spells, whole and "" or ", not all lines readable"))
    end
    Snap.lastSpellSig = whole and table.concat(ids, ",") or nil
    return sb
end

-- ---- Items ----------------------------------------------------------------------
Snap.GEAR_CLASS = { [2] = true, [4] = true }                          -- Weapon, Armor
Snap.NOT_GEAR_LOC = { [""] = true, INVTYPE_NON_EQUIP = true, INVTYPE_NON_EQUIP_IGNORE = true,
                      INVTYPE_BAG = true, INVTYPE_QUIVER = true, INVTYPE_AMMO = true }

-- C_Item.GetItemInfo positional returns (confirmed on Forever 2026-12-08):
-- name, link, quality, itemLevel, reqLevel, class, subclass, maxStack, equipLoc,
-- icon, sellPrice, classID, subclassID, bindType, expansionID, setID, isCraftingReagent.
function Snap.itemInfo(link)
    local ok, _, r = U.pcallRaw(API.GetItemInfo, link)
    if not ok or U.isSecret(r[1]) or r[1] == nil then return nil end
    local c = U.clean
    return { name = U.text(r[1]), quality = c(r[3]), item_level = c(r[4]), req_level = c(r[5]),
             class = U.text(r[6]), subclass = U.text(r[7]), max_stack = c(r[8]), equip_loc = c(r[9]),
             icon = c(r[10]), sell_price = c(r[11]), class_id = c(r[12]), subclass_id = c(r[13]),
             bind_type = c(r[14]), expansion = c(r[15]), set_id = c(r[16]) }
end

Snap.RETRIEVING = "Retrieving item information"

function Snap.itemRecord(link, tipKind, tipArgs)
    local r = { link = U.clean(link) }
    local istr = U.itemString(link)
    r.item_string = istr
    if istr then
        for k, v in pairs(U.parseItemString(istr)) do r[k] = v end
    end
    local info = Snap.itemInfo(link)
    if info then
        for k, v in pairs(info) do r[k] = v end
    else
        r.name = type(link) == "string" and U.text(link:match("%[(.-)%]")) or nil
        Snap.retry("item " .. tostring(r.item_id) .. ": item info not cached")
        if type(r.item_id) == "number" then U.pcallRaw("C_Item.RequestLoadItemDataByID", r.item_id) end   -- exists on Forever (2026-12-09)
    end
    r.detailed_ilvl = U.get("C_Item.GetDetailedItemLevelInfo", link)       -- confirmed
    local okS, _, st = U.pcallRaw(API.GetItemStats, link)                   -- confirmed
    if okS and type(st[1]) == "table" then r.stats = U.clean(st[1]) end
    if tipKind then
        local lines, label = Tip.get(tipKind, tipArgs)
        r.tooltip = lines
        Snap.noteApi(tipKind .. "_tooltip", label)
        for _, ln in ipairs(lines or {}) do
            if ln.l == Snap.RETRIEVING or ln.l == RETRIEVING_ITEM_INFO then
                Snap.retry("item " .. tostring(r.item_id) .. ": tooltip not loaded")
                break
            end
        end
    end
    return r
end

-- Equipped items, slots 1-19 (GetInventoryItemLink: confirmed on Forever 2026-12-08).
function Snap.equipped()
    local list = {}
    for slot = 1, 19 do
        local link = U.get("GetInventoryItemLink", "player", slot)
        if type(link) == "string" and link ~= "<secret>" then
            local r = Snap.itemRecord(link, "inventory", { unit = "player", slot = slot })
            r.slot = slot
            local okD, _, d = U.pcallRaw("GetInventoryItemDurability", slot)    -- confirmed on Forever 2026-12-09
            local cur = okD and U.clean(d[1]) or nil
            if cur ~= nil then r.v_durability = { cur = cur, max = U.clean(d[2]) } end
            list[#list + 1] = r
        end
    end
    return list
end

-- One container slot: gear becomes an item record, consumables are counted by
-- item ID, junk and everything else is skipped.
function Snap.containerItem(res, cons, bag, slot, it)
    local link = it.link
    local info = Snap.itemInfo(link)
    local quality = info and info.quality or U.clean(it.quality)
    if quality == 0 then return end                                         -- junk
    local id = U.clean(it.itemID)
    if type(id) ~= "number" then
        local istr = U.itemString(link)
        id = istr and U.parseItemString(istr).item_id or nil
    end
    if not info then
        Snap.retry("bag item " .. tostring(id) .. ": item info not cached")
        if type(id) == "number" then U.pcallRaw("C_Item.RequestLoadItemDataByID", id) end
        return
    end
    if Snap.GEAR_CLASS[info.class_id] and not Snap.NOT_GEAR_LOC[info.equip_loc or ""] then
        local r = Snap.itemRecord(link, "bag", { bag = bag, slot = slot, link = link })
        r.bag, r.bag_slot, r.count = bag, slot, U.clean(it.count)
        res.gear[#res.gear + 1] = r
    elseif info.class_id == 0 and type(id) == "number" then                 -- consumable
        local c = cons[id]
        if not c then
            c = { item_id = id, name = info.name, count = 0, subclass_id = info.subclass_id, subclass = info.subclass }
            local lines = Tip.get("bag", { bag = bag, slot = slot, link = link })
            for _, ln in ipairs(lines or {}) do
                if ln.l:find("^Use:") then c.use = ln.l; break end
            end
            cons[id] = c
        end
        local n = U.clean(it.count)
        c.count = c.count + (type(n) == "number" and n or 1)
    end
end

-- bags: list of { bag = index, kind = name }.
function Snap.scanContainers(bags)
    local res, cons = { scanned = {}, gear = {}, consumables = {} }, {}
    for _, b in ipairs(bags) do
        local okN, n = pcall(API.GetContainerNumSlots, b.bag)               -- confirmed
        n = (okN and type(n) == "number" and not U.isSecret(n)) and n or 0
        if n > 0 then
            res.scanned[#res.scanned + 1] = { bag = b.bag, slots = n, kind = b.kind }
            for slot = 1, n do
                local okI, it = pcall(API.GetContainerItemInfo, b.bag, slot) -- confirmed
                if okI and type(it) == "table" and type(it.link) == "string" and not U.isSecret(it.link) then
                    Snap.containerItem(res, cons, b.bag, slot, it)
                end
            end
        end
    end
    local ids = {}
    for id in pairs(cons) do ids[#ids + 1] = id end
    table.sort(ids)
    for _, id in ipairs(ids) do res.consumables[#res.consumables + 1] = cons[id] end
    return res
end

-- Backpack 0, bags 1..NUM_BAG_SLOTS (4) and the reagent bag (Enum.BagIndex.ReagentBag
-- = 5); all confirmed on Forever 2026-12-08.
function Snap.bagList()
    local nb = type(NUM_BAG_SLOTS) == "number" and NUM_BAG_SLOTS or 4
    local list = {}
    for b = 0, nb do list[#list + 1] = { bag = b, kind = b == 0 and "Backpack" or ("Bag_" .. b) } end
    local rb = Enum and Enum.BagIndex and Enum.BagIndex.ReagentBag
    if type(rb) == "number" and rb > nb then list[#list + 1] = { bag = rb, kind = "ReagentBag" } end
    return list
end

function Snap.bags()
    return Snap.scanContainers(Snap.bagList())
end

-- ---- Capture, hash, store ------------------------------------------------------
-- The hash covers the character, not the moment: v_* keys, volatile tooltip
-- lines, consumable counts, bag positions and the header (except level) are out.
function Snap.hash(s)
    local gear = {}
    for _, it in ipairs(s.bags and s.bags.gear or {}) do gear[#gear + 1] = tostring(it.item_string) end
    table.sort(gear)
    local content = { level = s.header and s.header.level, stats = s.stats, auras = s.auras, talents = s.talents,
                      spellbook = s.spellbook, equipped = s.equipped, gear = gear }
    return U.hash(U.json(content, U.CANON))
end

function Snap.capture(reason)
    local s = { schema_version = SCHEMA_VERSION, addon_version = VERSION, reason = reason, time = time(),
                date = date("%Y-%m-%d %H:%M:%S"), complete = true, missing = {}, api = {} }
    Snap.cur, Snap.retryWanted = s, false
    for _, name in ipairs(Snap.SECTIONS) do
        local ok, res = pcall(Snap[name])
        if ok then
            s[name] = res
        else
            s.missing[#s.missing + 1] = name .. " failed: " .. tostring(res)
            U.error("snapshot " .. name, res)
        end
    end
    Snap.cur = nil
    s.complete = #s.missing == 0
    s.bank_seen = DB.bank and DB.bank.time or nil
    s.hash = Snap.hash(s)
    return s
end

-- ---- Text archive ------------------------------------------------------------
-- Every distinct text a stored snapshot holds (item and spell tooltips, talent
-- and buff descriptions) is also kept once in DB.texts, with the first and last
-- snapshot it was seen in.  Slimming old snapshots then loses no text: an old
-- snapshot's texts are found by item string or spell/entry ID and its id or time.
-- Volatile lines (v = true) and v_* fields are left out.
function Snap.stableLines(lines)
    if type(lines) ~= "table" then return nil end
    local out = {}
    for _, ln in ipairs(lines) do
        if type(ln) == "table" and not ln.v then out[#out + 1] = { l = ln.l, r = ln.r, c = ln.c } end
    end
    return out
end

function Snap.keepText(kind, idKey, rec, s)
    local key = tostring(idKey) .. "#" .. U.hash(U.json(rec, U.CANON)):sub(1, 8)
    local store = DB.texts[kind]
    local e = store[key]
    if e then
        if (tonumber(e.last) or 0) < s.id then e.last, e.last_time = s.id, s.time end
    else
        rec.first, rec.first_time, rec.last, rec.last_time = s.id, s.time, s.id, s.time
        store[key] = rec
    end
end

function Snap.archive(s)
    local function item(it)
        if it.item_string and it.tooltip then
            Snap.keepText("item", it.item_string, { item_string = it.item_string, name = it.name,
                                                     lines = Snap.stableLines(it.tooltip) }, s)
        end
    end
    for _, it in ipairs(s.equipped or {}) do item(it) end
    for _, it in ipairs(s.bags and s.bags.gear or {}) do item(it) end
    for _, sp in ipairs(s.spellbook and s.spellbook.spells or {}) do
        if type(sp.spell_id) == "number" and sp.tooltip then
            Snap.keepText("spell", sp.spell_id, { spell_id = sp.spell_id, name = sp.name, rank = sp.rank,
                                                  lines = Snap.stableLines(sp.tooltip) }, s)
        end
    end
    for _, n in ipairs(s.talents and s.talents.nodes or {}) do
        if type(n.entry_id) == "number" and (n.desc or n.desc_rank) then
            Snap.keepText("talent", n.entry_id .. ":" .. tostring(n.rank), { entry_id = n.entry_id,
                spell_id = n.spell_id, name = n.name, rank = n.rank, desc = n.desc, desc_rank = n.desc_rank }, s)
        end
    end
    for _, a in ipairs(s.auras or {}) do
        if type(a.spell_id) == "number" and (a.tooltip or a.desc) then
            Snap.keepText("aura", a.spell_id, { spell_id = a.spell_id, name = a.name, rank = a.rank, desc = a.desc,
                                                lines = Snap.stableLines(a.tooltip) }, s)
        end
    end
    local cap = math.max(math.floor(tonumber(DB.settings.keep_texts) or 3000), 1)
    for _, store in pairs(DB.texts) do Snap.pruneTexts(store, cap) end
end

-- Over the cap, the texts last seen longest ago go first.
function Snap.pruneTexts(store, cap)
    if type(store) ~= "table" then return end
    local keys = {}
    for k in pairs(store) do keys[#keys + 1] = k end
    if #keys <= cap then return end
    local function last(k) return type(store[k]) == "table" and tonumber(store[k].last) or 0 end
    table.sort(keys, function(a, b)
        local la, lb = last(a), last(b)
        if la ~= lb then return la < lb end
        return tostring(a) < tostring(b)
    end)
    for i = 1, #keys - cap do store[keys[i]] = nil end
end

-- Older snapshots keep header, stats, auras, ranked talents and equipped items
-- (item strings and stats), so gear and level history stay; tooltips, spellbook,
-- bags, raw links and unranked talent nodes go (the texts are in DB.texts).
-- Beyond settings.keep_snapshots the oldest are dropped.
function Snap.slimOld()
    local list = DB.snapshots
    -- At least the newest stays whole: its texts are archived after it is stored.
    local keep = math.max(math.floor(tonumber(DB.settings.keep_full_snapshots) or 20), 1)
    for i = 1, #list - keep do
        local s = list[i]
        if type(s) == "table" and not s.slim then
            -- Archived tooltips can span a respec. Keep the observed ranks
            -- separately so the exporter can exclude spells lost in between.
            local book, ids = Snap.section(s, "spellbook"), {}
            for _, spell in ipairs(book and book.spells or {}) do
                if type(spell.spell_id) == "number" then ids[#ids + 1] = spell.spell_id end
            end
            if book then s.spell_ids = table.concat(ids, ",") end
            s.spellbook, s.bags = nil, nil
            -- Shared with a whole snapshot: a copy of its own, slimmed below (a slim snapshot never points to a
            -- whole one, so slimming that one later can't change this one).
            for _, name in ipairs({ "equipped", "talents" }) do
                if type(s[name]) == "table" and s[name].same_as ~= nil then s[name] = U.copy(Snap.section(s, name)) end
            end
            for _, it in ipairs(s.equipped or {}) do it.tooltip, it.link = nil, nil end
            for _, a in ipairs(s.auras or {}) do a.tooltip, a.desc = nil, nil end
            if type(s.talents) == "table" then
                s.talents.groups_raw = nil
                local ranked = {}
                for _, n in ipairs(s.talents.nodes or {}) do
                    n.desc, n.desc_rank = nil, nil
                    if type(n.rank) == "number" and n.rank > 0 then ranked[#ranked + 1] = n end
                end
                s.talents.nodes = ranked
            end
            s.slim = true
            if i > 1 then Snap.share(list[i - 1], s) end      -- slim neighbours share their slimmed sections
        end
    end
    local cap = math.max(tonumber(DB.settings.keep_snapshots) or 200, keep, 1)
    while #list > cap do table.remove(list, 1) end
end

-- Shared sections: a large section equal to the next snapshot's is stored once, in the newer snapshot, and the
-- older one holds { same_as = <newer id> } (chains end at the snapshot holding the data, the newest always does).
-- Readers resolve it with Snap.section; the PC exporter resolves it when it loads the file. The comparison leaves
-- out a spell's cooldown state (v_cooldown), an item's durability (v_durability) and tooltip lines marked v = true
-- (durability, sell price, cooldown remaining and the rest of Tip.VOLATILE), so an older snapshot that differs only
-- in those reads the newer one's. No PC script reads them; the snapshot hash leaves them out too. Everything else,
-- a weapon oil's time left (v_left) included, is compared exactly.
-- On the 15 December 2026 save (200 snapshots, 6.9 MB) exact comparison kept 4.2 MB of these sections and this one
-- keeps 2.7 MB.
Snap.SHARED = { "spellbook", "talents", "equipped", "bags" }
Snap.SHARE_VERSION = 2          -- DB.shared_sections below this: share the stored snapshots again at login

local IGNORED = { v_cooldown = true, v_durability = true }

-- The next index from i whose element is not a volatile tooltip line.
local function kept(t, i)
    while type(t[i]) == "table" and t[i].v == true do i = i + 1 end
    return i
end

-- a and b equal apart from the parts named above. The array part is walked with volatile lines skipped; other
-- keys are compared one by one.
function Snap.sameContent(a, b)
    if type(a) ~= "table" or type(b) ~= "table" then return a == b end
    local i, j = kept(a, 1), kept(b, 1)
    while a[i] ~= nil and b[j] ~= nil do
        if not Snap.sameContent(a[i], b[j]) then return false end
        i, j = kept(a, i + 1), kept(b, j + 1)
    end
    if a[i] ~= nil or b[j] ~= nil then return false end
    for k, x in pairs(a) do
        local walked = type(k) == "number" and k >= 1 and k < i and k == math.floor(k)
        if not walked and not IGNORED[k] and not Snap.sameContent(x, b[k]) then return false end
    end
    for k in pairs(b) do
        local walked = type(k) == "number" and k >= 1 and k < j and k == math.floor(k)
        if not walked and not IGNORED[k] and a[k] == nil then return false end
    end
    return true
end

function Snap.section(s, name, list)
    local v, seen = s and s[name], 0
    list = list or (DB and DB.snapshots) or {}
    while type(v) == "table" and v.same_as ~= nil and seen < #list do
        seen = seen + 1
        local target
        for i = #list, 1, -1 do
            if type(list[i]) == "table" and list[i].id == v.same_as then target = list[i]; break end
        end
        v = target and target[name]
    end
    if type(v) == "table" and v.same_as ~= nil then return nil end
    return v
end

-- older's sections that equal newer's become references to newer.
function Snap.share(older, newer)
    if type(older) ~= "table" or type(newer) ~= "table" or newer.id == nil or older.slim ~= newer.slim then return end
    for _, name in ipairs(Snap.SHARED) do
        local a, b = older[name], Snap.section(newer, name)
        if type(a) == "table" and a.same_as == nil and type(b) == "table" and Snap.sameContent(a, b) then
            older[name] = { same_as = newer.id }
        end
    end
end

-- older's references to `gone` (about to be replaced or dropped) take gone's own data back.
function Snap.unshare(older, gone)
    if type(older) ~= "table" or type(gone) ~= "table" then return end
    for _, name in ipairs(Snap.SHARED) do
        local a = older[name]
        if type(a) == "table" and a.same_as ~= nil and a.same_as == gone.id then
            older[name] = Snap.section(gone, name)
        end
    end
end

-- Once per comparison rule: share the sections of the snapshots stored before it, newest first.
function Snap.shareAll()
    local list = DB.snapshots
    if (tonumber(DB.shared_sections) or 0) >= Snap.SHARE_VERSION then return end
    if Snap.inCombat() then                          -- try again once out of combat
        U.after(10, Snap.shareAll, "shared sections")
        return
    end
    for i = #list - 1, 1, -1 do Snap.share(list[i], list[i + 1]) end
    DB.shared_sections = Snap.SHARE_VERSION
end

-- Returns "stored" | "replaced" | "removed" | "completed" | "duplicate", and the
-- latest record.  "completed": an incomplete latest snapshot is replaced in place
-- by a complete capture with the same hash.
function Snap.store(s, opts)
    local list = DB.snapshots
    local last = list[#list]
    if opts.replace and type(last) == "table" and last.complete == false then
        local prev = list[#list - 1]
        Snap.unshare(prev, last)
        if type(prev) == "table" and prev.hash == s.hash and not opts.force then
            list[#list] = nil                         -- the completed retry matches the one before
            return "removed", prev
        end
        s.id = last.id
        s.reason = (tostring(last.reason):gsub("%+retry$", "")) .. "+retry"
        list[#list] = s
        Snap.share(prev, s)
        return "replaced", s
    end
    if type(last) == "table" and last.hash == s.hash and not opts.force then
        if last.complete == false and s.complete then
            local prev = list[#list - 1]
            Snap.unshare(prev, last)
            s.id, s.reason = last.id, last.reason
            list[#list] = s
            Snap.share(prev, s)
            return "completed", s
        end
        return "duplicate", last
    end
    s.id = DB.next_id.snapshot
    DB.next_id.snapshot = s.id + 1
    list[#list + 1] = s
    Snap.share(last, s)
    Snap.slimOld()
    return "stored", s
end

-- opts: manual, force, attempt, replace.
function Snap.take(reason, opts)
    opts = opts or {}
    if not DB then return "not ready" end
    if Snap.inCombat() then
        -- Queued until combat ends.  A retry keeps its state, so it still replaces
        -- the incomplete snapshot it belongs to.
        Snap.pending = Snap.pending or {}
        Snap.pending[reason] = true
        local o = Snap.pendingOpts or {}
        Snap.pendingOpts = o
        if opts.manual then o.manual = true end
        if opts.force then o.force = true end
        if opts.replace then o.replace = true end
        o.attempt = math.max(o.attempt or 0, opts.attempt or 0)
        if opts.manual and not opts.replace then U.say("in combat: the snapshot is taken when combat ends.") end
        return "queued"
    end
    local s = Snap.capture(reason)
    local attempt = opts.attempt or 0
    local retry = Snap.retryWanted and attempt < 3
    local status, rec = Snap.store(s, opts)
    if status == "stored" then Snap.unsaved = Snap.unsaved + 1 end
    if status == "stored" or status == "replaced" or status == "completed" then
        local ok, err = pcall(Snap.archive, rec)
        if not ok then U.error("text archive", err) end
    end
    if status == "removed" then
        Snap.unsaved = math.max(0, Snap.unsaved - 1)
        status = "duplicate"
    end
    if status == "completed" then
        if opts.manual then U.say(string.format("snapshot #%d is complete now; nothing else changed.", rec.id))
        else U.dbg(string.format("snapshot #%d completed in place", rec.id)) end
    elseif status == "stored" or status == "replaced" then
        if retry then
            U.dbg(string.format("snapshot #%d incomplete (%d missing); retrying in 3 s", rec.id, #rec.missing))
            if opts.manual and attempt == 0 then
                U.say(string.format("snapshot #%d: some game data isn't loaded yet; retrying in 3 s.", rec.id))
            end
        else
            local extra = rec.complete and ""
                or string.format(" (incomplete: %d part(s) unreadable, listed under missing)", #rec.missing)
            local line = string.format("snapshot #%d saved (%s)%s. %s", rec.id, tostring(rec.reason), extra, U.diskNote())
            if opts.manual or DB.detached then U.say(line) else U.dbg(line) end   -- automatic ones stay out of chat
        end
    elseif status == "duplicate" then
        if opts.manual then
            U.say(string.format("no change since snapshot #%d (%s); nothing stored. /fpl snapshot force stores it anyway.",
                rec.id or 0, tostring(rec.date)))
        else
            U.dbg("snapshot unchanged (" .. tostring(reason) .. ")")
        end
    end
    if retry then
        U.after(3, function()
            Snap.take(reason, { attempt = attempt + 1, replace = true, manual = opts.manual, force = opts.force })
        end, "snapshot retry")
    end
    return status, rec
end

function Snap.joinReasons(set)
    local list = {}
    for k in pairs(set) do list[#list + 1] = k end
    table.sort(list)
    return table.concat(list, "+")
end

-- Automatic triggers share one debounce timer; reasons are joined with "+".
function Snap.request(reason, delay)
    Snap.auto[reason] = true
    U.debounce("snapshot", delay, function()
        local r = Snap.joinReasons(Snap.auto)
        Snap.auto = {}
        if r ~= "" then Snap.take(r) end
    end)
end

Ev.on("PLAYER_ENTERING_WORLD", function()
    if not Snap.loginScheduled then
        Snap.loginScheduled = true
        U.after(8, function()
            Snap.loginDone = true
            Snap.take("login")
            U.after(2, Snap.shareAll, "shared sections")     -- once per file: the snapshots stored before
        end, "login snapshot")
    end
end)
Ev.on("PLAYER_LEVEL_UP", function() if Snap.loginDone then Snap.request("level", 3) end end)
Ev.on("PLAYER_EQUIPMENT_CHANGED", function() if Snap.loginDone then Snap.request("equipment", 2) end end)
for _, ev in ipairs({ "CHARACTER_POINTS_CHANGED", "TRAIT_CONFIG_UPDATED", "PLAYER_TALENT_UPDATE",
                      "ACTIVE_TALENT_GROUP_CHANGED" }) do
    Ev.on(ev, function() if Snap.loginDone then Snap.request("talents", 2) end end)
end
Ev.on("LEARNED_SPELL_IN_SKILL_LINE", function() if Snap.loginDone then Snap.request("spells", 3) end end)
-- SPELLS_CHANGED fires often; only a change in the list of spell IDs counts.
Ev.on("SPELLS_CHANGED", function()
    if not Snap.loginDone then return end
    U.debounce("spellsig", 3, function()
        local sig = Snap.spellSig()
        if sig ~= "" and sig ~= Snap.lastSpellSig then Snap.request("spells", 0.5) end
    end)
end)
Ev.on("PLAYER_REGEN_ENABLED", function()
    if not Snap.pending then return end
    local r, o = Snap.joinReasons(Snap.pending), Snap.pendingOpts or {}
    Snap.pending, Snap.pendingOpts = nil, nil
    U.after(2, function()
        Snap.take(r, { manual = o.manual, force = o.force, replace = o.replace, attempt = o.attempt })
    end, "queued snapshot")
end)

-- =========================================================================
-- Bank (assumed layout until the user opens the bank with this version)
-- =========================================================================
-- Forever's Enum.BagIndex has CharacterBankTab_1..9 = 6..14 and AccountBankTab_1..9
-- = 15..23, and Keyring = -1 (confirmed 2026-12-08), so -1 is never taken to be
-- the bank.  Every enum entry whose key contains "bank" is scanned if it has slots.
Bank.open = false

function Bank.containers()
    local list, seen = {}, {}
    local function add(bag, kind)
        if type(bag) == "number" and not U.isSecret(bag) and not seen[bag] then
            seen[bag] = true
            list[#list + 1] = { bag = bag, kind = kind }
        end
    end
    if Enum and type(Enum.BagIndex) == "table" then
        for k, v in pairs(Enum.BagIndex) do
            if type(k) == "string" and k:lower():find("bank") then add(v, k) end
        end
    end
    if type(BANK_CONTAINER) == "number" and not (Enum and Enum.BagIndex and Enum.BagIndex.Keyring == BANK_CONTAINER) then
        add(BANK_CONTAINER, "BANK_CONTAINER")
    end
    table.sort(list, function(a, b) return a.bag < b.bag end)
    return list
end

function Bank.scan(announce)
    if not Bank.open or Snap.inCombat() then return end
    Snap.cur = { missing = {}, api = {} }          -- collects notes from the item code
    Snap.retryWanted = false
    local res = Snap.scanContainers(Bank.containers())
    local notes = Snap.cur.missing
    Snap.cur = nil
    if #res.scanned > 0 then
        DB.bank = { time = time(), date = date("%Y-%m-%d %H:%M:%S"), addon_version = VERSION,
                    schema_version = SCHEMA_VERSION, containers = res.scanned, gear = res.gear,
                    consumables = res.consumables, missing = notes,
                    layout_source = "assumed: Enum.BagIndex entries whose key contains 'Bank'" }
        if announce then
            U.say(string.format("bank scanned: %d gear item(s) in %d container(s). %s",
                #res.gear, #res.scanned, U.diskNote()))
        end
    else
        Snap.retryWanted = not Bank.retried
        if announce then U.say("no bank containers were readable; retrying once.") end
    end
    if Snap.retryWanted and Bank.open and not Bank.retried then
        Bank.retried = true
        U.after(3, function() if Bank.open then Bank.scan(false) end end, "bank rescan")
    end
    -- Without BANKFRAME_CLOSED (registers on Forever; not yet seen firing) nothing would say the bank closed,
    -- so bag changes would keep rescanning it.
    if Ev.ok.BANKFRAME_CLOSED ~= true and not Snap.retryWanted then Bank.open = false end
end

Ev.on("BANKFRAME_OPENED", function()
    Bank.open, Bank.retried = true, false
    U.debounce("bank-open", 1, function() Bank.scan(true) end)
end)
Ev.on("BANKFRAME_CLOSED", function() Bank.open = false end)                 -- registers on Forever (2026-12-09)
Ev.on("BAG_UPDATE_DELAYED", function()
    if Bank.open then U.debounce("bank", 1, function() if Bank.open then Bank.scan(false) end end) end
end)

