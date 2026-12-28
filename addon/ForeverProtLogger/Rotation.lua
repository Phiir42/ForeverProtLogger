-- In-game display of the ability priority for each pull size. The order comes from
-- pipeline/rotation_report.py: the installed FPLRotationData table when it is this character's,
-- else the built-in one below. The spells come from the game: the spellbook is read again at
-- login, level-up and every new spell, out of combat, so each order holds the abilities known
-- now with their current rank, cooldown and duration. The list needs no reads in combat. The
-- "next" highlight follows the player's own casts and fails closed: when a read it needs is
-- hidden, missing or raises, it shows the list only. Each pull records which reads were
-- plain, so a dungeon run shows what the Forever client allows.
local R = { casts = {}, readyAt = {}, pull = nil }

-- The rotation display is split over several files (the .toc lists them after this one). The names they share
-- go through this table: each file adds what later files use and takes its own copies as locals when it loads.
local _, ns = ...
local L = { R = R }
if type(ns) == "table" then ns.rotation = L end

local KEEP_PULLS = 20
local FURY, CRUSADER, WISDOM = "Seal of Fury", "Seal of the Crusader", "Seal of Wisdom"
local SHIELD, GROUND, JUDGE, SWIFT = "Holy Shield", "Consecration", "Judgement", "Swift Judgement"
local STRIKE, HAMMER, EXORCISM = "Holy Strike", "Hammer of Wrath", "Exorcism"
local JUSTICE, HOLY_WRATH = "Hammer of Justice", "Holy Wrath"
local SEALS = { [FURY] = true, [CRUSADER] = true, [WISDOM] = true }
local NEEDS_TARGET = { [JUDGE] = true, [SWIFT] = true, [STRIKE] = true, [HAMMER] = true, [EXORCISM] = true,
    [JUSTICE] = true }
local judgement = {
    [FURY] = "Deals damage and taunts",
    [WISDOM] = "Hitting the target restores mana",
    [CRUSADER] = "Target takes more Holy damage",
}
function L.judgementNote(seal)
    return judgement[seal] or "Applies the Judgement effect of your active Seal"
end
local GLOBAL = 1.5       -- seconds of global cooldown; haste shortens it, so an icon timed with it is at most early
local WHEN = {
    [CRUSADER] = "Judgement missing",
    [WISDOM] = "recover mana",
    [FURY] = "No Seal active",
    [JUDGE] = "seal not yet judged",
    [SWIFT] = "second Judgement",
    [SHIELD] = "Block chance and damage",
    [GROUND] = "AoE damage",
    [STRIKE] = "Single-target damage",
    [HAMMER] = "target under 20%",
    [EXORCISM] = "Undead or Demon",
    [HOLY_WRATH] = "Undead or Demon pack",
    [JUSTICE] = "stun your target",
}

-- The orders rotation_report.py chose for Zul'Farrak at level 48 (snapshot #22, 9 December 2026,
-- Righteous Fury multiplying). Rebuild with --addon-data to rank them against newer fights.
local DEFAULT = {
    combat_levels = { 47 },
    known = { "Attack", "Auras", "Blessing of Freedom", "Blessing of Kings", "Blessing of Might", "Blessing of Protection", "Blessing of Sacrifice", "Blessing of Wisdom", "Blessings", "Cannibalize", "Cleanse", "Concentration Aura", "Consecration", "Devotion Aura", "Divine Intervention", "Divine Protection", "Divine Shield", "Exorcism", "Fire Resistance Aura", "Flash of Light", "Frost Resistance Aura", "Hammer of Justice", "Hammer of Wrath", "Holy Light", "Holy Shield", "Holy Strike", "Judgement", "Lay on Hands", "Purify", "Redemption", "Retribution Aura", "Righteous Fury", "Seal of Fury", "Seal of Justice", "Seal of Light", "Seal of Righteousness", "Seal of Wisdom", "Seal of the Crusader", "Sense Undead", "Shadow Resistance Aura", "Swift Judgement", "Templar's Bulwark", "Turn Undead", "Utility Blessings", "Will of the Forsaken" },
    level = 48,
    profiles = {
        {
            kind = "boss",
            label = "Gahz'rilla",
            lower_ranks = {  },
            priority = { "Seal of the Crusader", "Judgement", "Swift Judgement", "Seal of Fury", "Holy Strike", "Holy Shield", "Consecration", "Hammer of Wrath" },
            pulls = 1,
            reserve_shield = false,
        },
        {
            kind = "pack",
            label = "1 attacker",
            lower_ranks = { "Consecration (Rank 2)", "Consecration (Rank 1)" },
            max = 1,
            min = 1,
            priority = { "Judgement", "Swift Judgement", "Seal of Fury", "Consecration", "Holy Shield", "Holy Strike", "Hammer of Wrath" },
            pulls = 2,
            reserve_shield = false,
        },
        {
            kind = "pack",
            label = "2-4 attackers",
            lower_ranks = {  },
            max = 4,
            min = 2,
            priority = { "Judgement", "Swift Judgement", "Holy Shield", "Seal of Fury", "Holy Strike", "Consecration", "Hammer of Wrath" },
            pulls = 5,
            reserve_shield = true,
        },
        {
            kind = "pack",
            label = "5+ attackers",
            lower_ranks = { "Consecration (Rank 2)", "Consecration (Rank 1)" },
            max = 99,
            min = 5,
            priority = { "Judgement", "Swift Judgement", "Consecration", "Seal of Fury", "Holy Shield", "Holy Strike", "Hammer of Wrath" },
            pulls = 8,
            reserve_shield = true,
        },
    },
    snapshot_id = 22,
    spells = {
        Consecration = { cooldown = 8, duration = 8, gcd = true, spell_id = 20922 },
        ["Hammer of Wrath"] = { cooldown = 6, gcd = true, spell_id = 24275 },
        ["Holy Shield"] = { cooldown = 10, duration = 10, gcd = true, spell_id = 20927 },
        ["Holy Strike"] = { cooldown = 10, gcd = true, spell_id = 5569 },
        Judgement = { cooldown = 8, gcd = false, spell_id = 20271 },
        ["Seal of Fury"] = { cooldown = 0, duration = 30, gcd = true, spell_id = 20421 },
        ["Seal of the Crusader"] = { cooldown = 0, duration = 30, gcd = true, judgement_duration = 40, spell_id = 20307 },
        ["Swift Judgement"] = { cooldown = 60, gcd = false, spell_id = 1310994 },
    },
    zone = "Zul'Farrak",
}

local function secret(v) return issecretvalue ~= nil and issecretvalue(v) end
R.secret = secret                     -- RotationFrame.lua uses it too

-- Reads a value and notes how it came back under `kind` for the current pull.
local function note(kind, status)
    local p = R.pull
    if not p then return end
    local seen = p.reads[kind]
    if seen == status then return end                -- the usual case: the same status as the first read
    if seen == nil then p.reads[kind] = status
    elseif not seen:find(status, 1, true) then p.reads[kind] = seen .. "+" .. status end
end

local targetGUID      -- defined below

-- Runs on every client read of every refresh. The usual outcome, a plain answer of a kind already noted as
-- plain, makes no further call.
local function call(kind, fn, ...)
    if type(fn) ~= "function" then note(kind, "missing"); return nil end
    local ok, a, b = pcall(fn, ...)
    if not ok then note(kind, "error"); return nil end
    if issecretvalue ~= nil and (issecretvalue(a) or issecretvalue(b)) then note(kind, "secret"); return nil end
    local p = R.pull
    if p and p.reads[kind] ~= "plain" then note(kind, "plain") end
    return a, b
end

-- The instance's name as the combat log and the PC's tables have it, and its kind. The client called this dungeon
-- "Sunken Temple" in all 75 records of December 2026, while the log enters "The Temple of Atal'Hakkar".
L.LOG_NAMES = { ["Sunken Temple"] = "The Temple of Atal'Hakkar" }
function L.instance(kind)
    local name, where = call(kind, GetInstanceInfo)
    return name and L.LOG_NAMES[name] or name, where
end

local function plainNumber(v) return type(v) == "number" and not secret(v) end
local function plainString(v) return type(v) == "string" and not secret(v) end

-- The highest known rank of each active spell: name -> { spell_id, rank }. Nil when the book can't be read.
local function readBook()
    local S = C_SpellBook
    if type(S) ~= "table" or type(S.GetNumSpellBookSkillLines) ~= "function" then return nil end
    local bank = Enum and Enum.SpellBookSpellBank and Enum.SpellBookSpellBank.Player or "spell"
    local ok, lines = pcall(S.GetNumSpellBookSkillLines)
    if not ok or not plainNumber(lines) then return nil end
    local book = {}
    for line = 1, lines do
        local okL, info = pcall(S.GetSpellBookSkillLineInfo, line)
        if okL and type(info) == "table" and plainNumber(info.itemIndexOffset) and plainNumber(info.numSpellBookItems) then
            for slot = info.itemIndexOffset + 1, info.itemIndexOffset + info.numSpellBookItems do
                local okN, name, sub = pcall(S.GetSpellBookItemName, slot, bank)
                local okI, t = pcall(S.GetSpellBookItemInfo, slot, bank)
                if okN and okI and plainString(name) and type(t) == "table" and plainNumber(t.spellID) and t.isPassive ~= true then
                    local rank = plainString(sub) and tonumber(sub:match("(%d+)")) or 0
                    if not book[name] or rank >= book[name].rank then book[name] = { spell_id = t.spellID, rank = rank } end
                end
            end
        end
    end
    return next(book) and book or nil
end

-- A known spell's rule from the game, with what the export knows filling the gaps: its
-- cooldown when talents shorten it (GetSpellBaseCooldown gives the base), else the game's.
local function liveRule(name, id, from)
    local rule = { spell_id = id, cooldown = from and from.cooldown, gcd = from == nil or from.gcd,
        cost = from and from.spell_id == id and from.cost or nil,
        duration = from and from.duration, judgement_duration = from and from.judgement_duration }
    local ok, cd, gcd = pcall(GetSpellBaseCooldown, id)
    if ok and plainNumber(cd) then
        if not rule.cooldown or cd / 1000 < rule.cooldown then rule.cooldown = cd / 1000 end
        if plainNumber(gcd) and not (from and from.spell_id == id and from.gcd == false) then
            rule.gcd = gcd > 0
        end
    end
    local okD, text = pcall(C_Spell and C_Spell.GetSpellDescription, id)
    if okD and plainString(text) then
        local judged = text:match("judge an enemy for (%d+) sec")
        if judged then rule.judgement_duration = tonumber(judged) end
        local lasts = (SEALS[name] or name == SHIELD or name == GROUND)
            and (text:match(" for (%d+) sec") or text:match(" over (%d+) sec"))
        if lasts then rule.duration = tonumber(lasts) end
    end
    return rule
end

local function profileCopies(source, spells, base, book)
    local profiles = {}
    for i, profile in ipairs(source) do
        local copy = {}
        for k, v in pairs(profile) do copy[k] = v end
        copy.priority = {}
        local hammer = false
        for _, name in ipairs(profile.priority) do
            if spells[name] then copy.priority[#copy.priority + 1] = name end
            if name == HAMMER and spells[name] then hammer = true end
        end
        local function variantsFor(variants)
            if not variants then return end
            local orders = {}
            for objective, plan in pairs(variants) do
                local variant = {}
                for k, v in pairs(profile) do variant[k] = v end
                variant.plan, variant.priority = plan, {}
                variant.reserve_shield = objective == "survival"
                for _, name in ipairs(plan.priority) do
                    if not spells[name] and base.spells[name] and (not book or book[name]) then
                        spells[name] = book and liveRule(name, book[name].spell_id, base.spells[name]) or base.spells[name]
                    end
                    if spells[name] and name ~= HAMMER then table.insert(variant.priority, name) end
                end
                -- The PC tests Hammer of Wrath last for this profile. Other profiles share the spellbook.
                if hammer then table.insert(variant.priority, HAMMER) end
                if #variant.priority > 0 then orders[objective] = variant end
            end
            return orders
        end
        copy.variants = variantsFor(base.plans and base.plans[profile.kind == "boss" and "Single boss" or profile.label])
        copy.encounterVariants = variantsFor(base.encounter_plans and base.encounter_plans[profile.label])
        if base.opening_plans and base.opening_plans[profile.label] then
            copy.openingVariants = {}
            for pct, plans in pairs(base.opening_plans[profile.label]) do
                if next(plans) then copy.openingVariants[pct] = variantsFor(plans) end
            end
        end
        profiles[i] = copy
    end
    return profiles
end

-- The orders and rules in use; rebuilt out of combat after a spellbook change.
function R.rebuild()
    local pc = FPLRotationData
    if type(pc) ~= "table" or type(pc.profiles) ~= "table" or #pc.profiles == 0 or type(pc.spells) ~= "table" then
        pc = nil
    end
    local read, guid = pcall(UnitGUID, "player")
    if pc and read and plainString(guid) and guid ~= pc.guid then pc = nil end      -- another character's table
    local base = pc or DEFAULT
    -- Older exports can contain only the sizes seen in one dungeon.
    local source, sizes = {}, {}
    for _, p in ipairs(base.profiles) do
        source[#source + 1] = p
        if p.kind == "pack" then sizes[p.min] = true elseif p.generic then sizes.boss = true end
    end
    for _, p in ipairs(DEFAULT.profiles) do
        if not sizes[p.min or "boss"] then
            local boss = p.kind == "boss"
            source[#source + 1] = { kind = p.kind, min = p.min, max = p.max, generic = boss,
                label = boss and "Single boss" or p.label, priority = p.priority, pulls = 0,
                lower_ranks = {}, reserve_shield = p.reserve_shield, theory = true }
        end
    end
    local book = readBook()
    local spells = {}
    for _, profile in ipairs(source) do
        for _, name in ipairs(profile.priority) do
            if book then
                if book[name] then spells[name] = liveRule(name, book[name].spell_id, base.spells[name]) end
            else
                spells[name] = base.spells[name]
            end
        end
    end
    -- A profile with an Exorcism or Holy Wrath place, or Holy Wrath before the pull, uses it against Undead and Demon
    -- targets (RotationAdvice.lua).
    for _, profile in ipairs(source) do
        for field, name in pairs({ exorcism = EXORCISM, holy_wrath = HOLY_WRATH, holy_wrath_before = HOLY_WRATH }) do
            if profile[field] and base.spells[name] and (not book or book[name]) then
                spells[name] = book and liveRule(name, book[name].spell_id, base.spells[name]) or base.spells[name]
            end
        end
    end
    if base.seal_grids or base.seal_rows then
        for name in pairs(SEALS) do
            local from = base.spells[name]
            if from and (not book or book[name]) then
                spells[name] = book and liveRule(name, book[name].spell_id, from) or from
            end
        end
    end
    local profiles = profileCopies(source, spells, base, book)
    -- The orders for playing alone (RotationSolo.lua) can use an ability that no installed order has.
    local alone = R.soloPlay
    for _, order in pairs(alone and alone.ORDERS or {}) do
        for _, name in ipairs(order) do
            if not spells[name] then
                if not book then spells[name] = base.spells[name]
                elseif book[name] then spells[name] = liveRule(name, book[name].spell_id, base.spells[name]) end
            end
        end
    end
    local new = {}
    if book and type(base.known) == "table" then
        local seen = {}
        for _, name in ipairs(base.known) do seen[name] = true end
        -- Only an ability that damages enemies could belong in the order; a new blessing or aura can't.
        for name, spell in pairs(book) do
            if not seen[name] then
                local ok, text = pcall(C_Spell and C_Spell.GetSpellDescription, spell.spell_id)
                if ok and plainString(text) and text:find("damage") and (text:find("enem") or text:find("target")) then
                    new[#new + 1] = name
                end
            end
        end
        table.sort(new)
    end
    -- The pack sizes whose check prefers Holy Wrath cast before the pull, for the line before a pull (R.wrathBefore).
    local before = {}
    for _, profile in ipairs(profiles) do
        if profile.kind == "pack" and profile.holy_wrath_before then
            before[#before + 1] = profile.label
        end
    end
    local trash = base.plans and base.plans["1 attacker"]
    R.book, R.slots_changed, R.beforeMana = book, true, nil
    R.d = { profiles = profiles, spells = spells, new = new, from_pc = pc ~= nil, level = base.level,
        solo = alone and alone.build(profiles, spells), duo = alone and alone.buildDuo(profiles, spells),
        snapshot_id = base.snapshot_id, book = book ~= nil, seal_rows = base.seal_rows, seal_grids = base.seal_grids,
        ground_ranks = base.ground_ranks, rank_levels = base.rank_levels,
        zone = base.zone, enemies = base.enemies, lifetimes = base.lifetimes, prepull_seal = base.prepull_seal,
        prepull_bands = base.prepull_bands, dungeon_tips = base.dungeon_tips,
        wrathBefore = #before > 0 and table.concat(before, ", ") or nil,
        reserve = trash and trash.sustain and trash.sustain.spend, openingPlans = base.opening_plans ~= nil }
    R.dirty = true
    if R.cleanseOverlay and R.cleanseOverlay.started then pcall(R.cleanseOverlay.refresh) end
    return R.d
end

-- Only /fpl requests this comparison. Use the book already read outside combat.
function R.trainerCheck()
    local levels = R.d and R.d.rank_levels
    if not levels or not R.book or R.pull then return end
    local ok, level = pcall(UnitLevel, "player")
    if not ok or not plainNumber(level) then return end
    local checks = {}
    for name, ranks in pairs(levels) do
        local known = R.book[name] and R.book[name].rank
        if known and known > 0 then
            for rank = #ranks, known + 1, -1 do
                if level >= ranks[rank] then
                    checks[#checks + 1] = name .. " rank " .. rank
                    break
                end
            end
        end
    end
    if #checks > 0 then
        table.sort(checks)
        return "Check with a trainer for " .. table.concat(checks, ", ") .. "."
    end
end

local function data()
    return R.d or R.rebuild()
end

-- The saved panel settings as they are, or an empty table; creates nothing. For Options.lua and
-- RotationFrame.lua, which only read them.
function R.savedSettings()
    local db = FPLRotationDB
    return type(db) == "table" and type(db.settings) == "table" and db.settings or {}
end

local function settings()
    if type(FPLRotationDB) ~= "table" then FPLRotationDB = {} end
    local db = FPLRotationDB
    if type(db.settings) ~= "table" then db.settings = { shown = true, profile = "auto", buttons = true } end
    if type(db.pulls) ~= "table" then db.pulls = {} end
    return db.settings, db
end

-- Own casts ------------------------------------------------------------------------------------------

local function learnedName(id)
    for name, spell in pairs(R.book or {}) do
        if spell.spell_id == id then return name end
    end
end

local function spellName(id, d)
    local info = call("spell_name", C_Spell and C_Spell.GetSpellInfo, id)
    if type(info) == "table" and type(info.name) == "string" and not secret(info.name) then return info.name end
    for n, rule in pairs(d.spells) do
        if rule.spell_id == id then return n end
    end
    for _, rank in ipairs(d.ground_ranks or {}) do
        if rank.spell_id == id then return GROUND end
    end
    -- A learned seal outside the priority still replaces the active seal.
    return learnedName(id)
end

-- The target's GUID, or nil when there is none or it can't be read.
function targetGUID(kind)
    -- During a single panel refresh, lifetime, threat and seal checks share the same
    -- target. False records an unreadable GUID without retaining a secret value.
    if R.refreshGUID ~= nil then return R.refreshGUID or nil end
    local g = call(kind or "target_guid", UnitGUID, "target")
    if type(g) ~= "string" or secret(g) then g = nil end
    if R.cooldowns then R.refreshGUID = g or false end
    return g
end

local function judgedSeal(now)
    local c = R.casts
    if not c.judgements then return end
    local guid = targetGUID()
    local mark = c.currentJudgement
    if guid then
        if mark and not mark.guid then
            mark.guid = guid
            c.judgements[guid] = mark
        end
        mark = c.judgements[guid]
        c.currentJudgement = mark
    end
    if mark and mark.expires > now then return mark.seal end
end

local function groundRankLabel(d, id)
    for _, row in ipairs(d.ground_ranks or {}) do
        if row.spell_id == id then return row.rank end
    end
    local known = R.book and R.book[GROUND]
    if known and id == known.spell_id then return (known.rank or 0) > 0 and known.rank or "Full" end
end

local function recordGroundCast(p, d, id, now, pair)
    local events = p.groundCasts or {}
    p.groundCasts = events
    if #events >= 12 then table.remove(events, 1) end
    local entry = { at = math.floor((now - p.began) * 10 + .5) / 10, cast = groundRankLabel(d, id) }
    local hint = p.groundHint
    if not R.lost and hint and now >= hint.time and now - hint.time <= .5 then
        entry.recommended = groundRankLabel(d, hint.id)
        entry.key, entry.button = hint.key, hint.button
        entry.same = id == hint.id
    end
    if pair and pair.groundID then
        pair.groundCast, pair.latestRank = entry.cast, entry.recommended
        pair.groundSame = id == pair.groundID
    end
    events[#events + 1] = entry
    p.groundHint = nil
end

function R.recordPair(p, name, now)
    local pending, hint = p.pairPending, p.pairHint
    p.pairPending, p.pairHint = nil, nil
    if R.lost then return end
    local fresh = hint and now >= hint.time and now - hint.time <= .5 and (name == hint.pick or name == hint.pair)
    -- A late observation must not consume the first spell of a newer pair.
    if pending and now >= pending.time and now - pending.time <= 1 and name == pending.other
        and (now - pending.time <= .5 or not fresh) then
        pending.entry.delay = math.floor((now - pending.time) * 1000 + .5)
        return pending.entry
    end
    if not fresh then return end
    local events = p.pairCasts or {}
    p.pairCasts = events
    if #events >= 12 then table.remove(events, 1) end
    local entry = { at = math.floor((now - p.began) * 10 + .5) / 10, profile = hint.profile,
        pick = hint.pick, pair = hint.pair, first = name }
    -- The panel can replace the rank hint between the first and second casts.
    local ground = p.groundHint
    if (hint.pick == GROUND or hint.pair == GROUND) and ground and ground.time == hint.time then
        entry.groundID, entry.groundKey = ground.id, ground.key
        entry.groundRank = groundRankLabel(data(), ground.id)
    end
    events[#events + 1] = entry
    p.pairPending = { time = now, entry = entry, other = name == hint.pick and hint.pair or hint.pick }
    return entry
end

function R.onCast(unit, _, spellID)
    local d = data()
    if not d then return end
    if not R.pull and (secret(unit) or unit == "player") then R.beforeMana = nil end
    if secret(unit) then note("cast_unit", "secret"); R.lost = true; return end
    if unit ~= "player" then return end
    if secret(spellID) then note("cast_id", "secret"); R.lost = true; return end
    if type(spellID) ~= "number" then
        note("cast_id", "missing")
        if R.pull then R.pull.pairHint, R.pull.pairPending = nil, nil end
        return
    end
    note("cast_id", "plain")
    local name = spellName(spellID, d)
    if R.pull and R.auraCast and R.auraCast(spellID) then return end
    -- A carried rebuff reminder ends with the player's own cast: buffs are hidden in combat.
    if R.rebuff and type(name) == "string" then
        local blessing = name:find("^Blessing of ") ~= nil
        for i = #R.rebuff, 1, -1 do
            local due = R.rebuff[i]
            if due == name or (blessing and due:find("^Blessing of ")) then
                table.remove(R.rebuff, i)
                R.dirty = true
            end
        end
    end
    local rule = name and d.spells[name]
    local now = GetTime()
    local c = R.casts
    if not rule then
        -- A seal the rotation doesn't use (Seal of Light, say) still replaces the one that was up.
        if type(name) == "string" and name:find("^Seal of ") then
            if R.pull then R.pull.holding, R.pull.holdHint = nil, nil end
            c.seal, c.seal_name, c.observedSeal = now + 30, name, nil
            R.prepared, R.openerChoice, R.kept, R.openedFury = nil, nil, nil, nil
            R.dirty = true
        end
        return
    end
    local pair = R.pull and R.recordPair(R.pull, name, now)
    c[name] = now
    -- When the global cooldown of this cast ends. The two spells with a cast time started theirs before now.
    if rule.gcd ~= false and name ~= HAMMER and name ~= HOLY_WRATH then c.free = now + GLOBAL end
    if SEALS[name] then
        if R.pull then
            local hint = R.pull.holdHint
            R.pull.holding, R.pull.holdHint = nil, nil
            if name == WISDOM and hint and hint.guid == targetGUID() and now >= hint.at and now - hint.at <= .5 then
                R.pull.holding = hint
            end
        end
        c.seal, c.seal_name, c.observedSeal = now + (rule.duration or 30), name, nil
        R.kept, R.openedFury = nil, nil
        R.prepared = not R.pull and R.openerChoice == name and name or nil
    elseif name == JUDGE or name == SWIFT then
        if (R.prepared == FURY or R.kept == FURY) and c.seal_name == FURY and c.seal and c.seal > now then
            R.openedFury = true
        end
        R.prepared, R.openerChoice, R.kept = nil, nil, nil
        if c.seal and c.seal > now and (c.seal_name == CRUSADER or c.seal_name == WISDOM) then
            local seal = d.spells[c.seal_name]
            local guid = targetGUID()
            c.judgements = c.judgements or {}
            for id, mark in pairs(c.judgements) do
                if mark.expires <= now then c.judgements[id] = nil end
            end
            c.currentJudgement = { guid = guid, seal = c.seal_name,
                expires = now + (seal and seal.judgement_duration or 40) }
            if guid then c.judgements[guid] = c.currentJudgement end
            -- The simulated setup is used once per enemy, even after its debuff expires.
            if guid and R.pull then
                R.pull.setupJudged = R.pull.setupJudged or {}
                R.pull.setupJudged[guid] = true
            end
        end
    elseif name == SHIELD then
        c.shield = now + (rule.duration or 10)
    elseif name == GROUND then
        c.ground = now + (rule.duration or 8)
        if R.pull then recordGroundCast(R.pull, d, spellID, now, pair) end
    end
    if R.pull then R.pull.casts = R.pull.casts + 1 end
    R.dirty = true
end

-- Timers across a /reload ------------------------------------------------------------------------------
-- Cast times, seal and Holy Shield ends, judgement marks and cooldown ends live in memory, and the client hides
-- cooldown times in combat, so without this a spell cast before a /reload reads as ready after it. They are saved at
-- logout (a /reload is one) and read back at login. GetTime() keeps counting through a /reload and a relog; it starts
-- over when the computer restarts, which shows as the two clocks disagreeing on how long ago the save was.
local KEEP_CAST = 3600     -- seconds a cast time is kept: longer than any cooldown the addon times

local function keepTimes(from, now)
    local out = {}
    for k, v in pairs(from) do
        if type(k) == "string" and type(v) == "number" and v > now - KEEP_CAST then out[k] = v end
    end
    return out
end

function R.saveTimers()
    if type(FPLRotationDB) ~= "table" then return end
    local now, c = GetTime(), R.casts
    local casts = keepTimes(c, now)
    if c.seal and c.seal > now then casts.seal_name = c.seal_name else casts.seal = nil end
    if c.judgements then
        casts.judgements = {}
        for guid, mark in pairs(c.judgements) do
            if mark.expires > now then casts.judgements[guid] = { guid = guid, seal = mark.seal, expires = mark.expires } end
        end
    end
    local E = R.emergency
    FPLRotationDB.timers = { at = now, clock = time(), casts = casts, ready = keepTimes(R.readyAt, now),
        emergency = E and keepTimes(E.lastCast, now), forbearance = E and E.forbearanceUntil > now and E.forbearanceUntil or nil }
end

function R.restoreTimers()
    local db = FPLRotationDB
    local t = type(db) == "table" and db.timers
    if type(db) == "table" then db.timers = nil end
    if type(t) ~= "table" or type(t.at) ~= "number" or type(t.clock) ~= "number" then return end
    local now = GetTime()
    if now < t.at or math.abs((now - t.at) - (time() - t.clock)) > 5 then return end
    local c = R.casts
    for k, v in pairs(type(t.casts) == "table" and t.casts or {}) do
        if c[k] == nil then c[k] = v end
    end
    for k, v in pairs(type(t.ready) == "table" and t.ready or {}) do
        if R.readyAt[k] == nil then R.readyAt[k] = v end
    end
    local E = R.emergency
    if E then
        for k, v in pairs(type(t.emergency) == "table" and t.emergency or {}) do
            if E.lastCast[k] == nil then E.lastCast[k] = v end
        end
        if type(t.forbearance) == "number" and t.forbearance > E.forbearanceUntil then E.forbearanceUntil = t.forbearance end
    end
end

L.KEEP_PULLS, L.FURY, L.CRUSADER, L.WISDOM, L.SHIELD = KEEP_PULLS, FURY, CRUSADER, WISDOM, SHIELD
L.GROUND, L.JUDGE, L.SWIFT, L.STRIKE, L.HAMMER, L.SEALS = GROUND, JUDGE, SWIFT, STRIKE, HAMMER, SEALS
L.EXORCISM, L.HOLY_WRATH = EXORCISM, HOLY_WRATH
L.NEEDS_TARGET, L.WHEN, L.secret, L.note, L.targetGUID = NEEDS_TARGET, WHEN, secret, note, targetGUID
L.call, L.plainNumber, L.plainString, L.data = call, plainNumber, plainString, data
L.settings, L.learnedName, L.spellName, L.judgedSeal = settings, learnedName, spellName, judgedSeal
