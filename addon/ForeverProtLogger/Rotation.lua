-- In-game display of the ability priority for each pull size. The order comes from
-- pipeline/rotation_report.py: the installed FPLRotationData table when it is this character's,
-- else the built-in one below. The spells come from the game: the spellbook is read again at
-- login, level-up and every new spell, out of combat, so each order holds the abilities known
-- now with their current rank, cooldown and duration. The list needs no reads in combat. The
-- "next" highlight follows the player's own casts and fails closed: when a read it needs is
-- hidden, missing or raises, it shows the list only. Each pull records which reads were
-- plain, so a dungeon run shows what the Forever client allows.
local R = { casts = {}, pull = nil }
FPLRotation = R

local KEEP_PULLS = 20
local FURY, CRUSADER, WISDOM = "Seal of Fury", "Seal of the Crusader", "Seal of Wisdom"
local SHIELD, GROUND, JUDGE, SWIFT = "Holy Shield", "Consecration", "Judgement", "Swift Judgement"
local STRIKE, HAMMER = "Holy Strike", "Hammer of Wrath"
local SEALS = { [FURY] = true, [CRUSADER] = true, [WISDOM] = true }
local NEEDS_TARGET = { [JUDGE] = true, [SWIFT] = true, [STRIKE] = true, [HAMMER] = true }
local WHEN = {
    [CRUSADER] = "Judgement missing",
    [WISDOM] = "recover mana",
    [FURY] = "if no seal is up",
    [JUDGE] = "seal not yet judged",
    [SWIFT] = "second Judgement",
    [SHIELD] = "if it's down",
    [GROUND] = "if not burning",
    [STRIKE] = "when ready",
    [HAMMER] = "target under 20%",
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

local targetGUID, instanceKind      -- defined below

local function call(kind, fn, ...)
    if type(fn) ~= "function" then note(kind, "missing"); return nil end
    local ok, a, b = pcall(fn, ...)
    if not ok then note(kind, "error"); return nil end
    if secret(a) or secret(b) then note(kind, "secret"); return nil end
    note(kind, "plain")
    return a, b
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

-- The orders and rules in use; rebuilt out of combat after a spellbook change.
function R.rebuild()
    local pc = FPLRotationData
    if type(pc) ~= "table" or type(pc.profiles) ~= "table" or #pc.profiles == 0 or type(pc.spells) ~= "table" then
        pc = nil
    end
    local guid = pc and select(1, pcall(UnitGUID, "player")) and UnitGUID("player")
    if pc and plainString(guid) and guid ~= pc.guid then pc = nil end      -- another character's table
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
    if base.seal_rows then
        for name in pairs(SEALS) do
            local from = base.spells[name]
            if from and (not book or book[name]) then
                spells[name] = book and liveRule(name, book[name].spell_id, from) or from
            end
        end
    end
    local profiles = {}
    for i, profile in ipairs(source) do
        local copy = {}
        for k, v in pairs(profile) do copy[k] = v end
        copy.priority = {}
        for _, name in ipairs(profile.priority) do
            if spells[name] then copy.priority[#copy.priority + 1] = name end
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
                    if spells[name] then table.insert(variant.priority, name) end
                end
                if spells[HAMMER] then table.insert(variant.priority, HAMMER) end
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
    local trash = base.plans and base.plans["1 attacker"]
    R.book, R.slots_changed, R.beforeMana = book, true, nil
    R.d = { profiles = profiles, spells = spells, new = new, from_pc = pc ~= nil, level = base.level,
        snapshot_id = base.snapshot_id, book = book ~= nil, seal_rows = base.seal_rows,
        ground_ranks = base.ground_ranks, zone = base.zone, enemies = base.enemies,
        reserve = trash and trash.sustain and trash.sustain.spend, openingPlans = base.opening_plans ~= nil }
    R.dirty = true
    return R.d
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
function targetGUID()
    local g = call("target_guid", UnitGUID, "target")
    if type(g) == "string" and not secret(g) then return g end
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

-- Ready: the game's cooldown when it is readable (a global cooldown alone doesn't count), else the
-- cooldown the export read from the spellbook, timed from the last cast seen.
local function cooldownEnd(name, rule, now)
    local cd = call("cooldown", C_Spell and C_Spell.GetSpellCooldown, rule.spell_id)
    if type(cd) == "table" then
        if secret(cd.startTime) or secret(cd.duration) then note("cooldown_fields", "secret")
        elseif type(cd.startTime) == "number" and type(cd.duration) == "number" then
            note("cooldown_fields", "plain")
            if cd.duration <= 1.5 then return 0 end
            return cd.startTime + cd.duration
        else note("cooldown_fields", "missing") end
    end
    local last = R.casts[name]
    return last and last + (rule.cooldown or 0) or 0
end

local function onCooldown(name, rule, now)
    local cache = R.cooldowns
    local ready = cache and cache[rule]
    if not ready then
        ready = cooldownEnd(name, rule, now)
        if cache then cache[rule] = ready end
    end
    return ready > now + 0.1, ready - now
end

local function usable(rule)
    local fn = C_Spell and C_Spell.IsSpellUsable
    if type(fn) ~= "function" then note("usable", "missing"); return nil end
    local ok, can, short = pcall(fn, rule.spell_id)
    if not ok then note("usable", "error"); return nil end
    -- Either field can rule out the spell even when the other is hidden.
    local hidden = secret(can) or secret(short)
    note("usable", hidden and "secret" or "plain")
    if not secret(short) and type(short) == "boolean" then
        note("usable_mana", short and "short" or "enough")
        if short then return false, true end
    end
    if not secret(can) and can == false then return false, false end
    if not hidden and can == true then return true, false, short == false end
    return nil
end

-- A usable, more expensive spell can cover a pair only at confirmed fixed prices.
-- The client may hide individual fields even when the cost table is readable.
local function fixedManaPrice(rule)
    local costs = C_Spell.GetSpellPowerCost(rule.spell_id)
    if secret(costs) or type(costs) ~= "table" or #costs ~= 1 then return false end
    local c = costs[1]
    return not secret(c) and type(c) == "table" and plainNumber(c.type) and c.type == 0
        and plainNumber(c.cost) and c.cost == rule.cost and plainNumber(c.minCost) and c.minCost == c.cost
        and plainNumber(c.costPerSec) and c.costPerSec == 0
        and plainNumber(c.requiredAuraID) and c.requiredAuraID == 0
end

local function coveredPair(d, first, second, keep)
    local full = d.spells[GROUND]
    if not full or not full.cost or not first.cost or not second.cost
        or first.cost + second.cost + keep > full.cost then return false end
    local can, _, enough = usable(full)
    if not can or not enough then return false end
    for _, rule in ipairs({full, first, second}) do
        local ok, fixed = pcall(fixedManaPrice, rule)
        if not ok or not fixed then return false end
    end
    note("pair_mana", "covered")
    return true
end

local function hasTarget()
    local exists = call("target", UnitExists, "target")
    if exists == false then return false end
    local enemy = call("target", UnitCanAttack, "player", "target")
    if enemy == false then return false end
    return call("target_dead", UnitIsDead, "target") ~= true
end

local function scoreDeath(p, now, guid)
    local forecast = p.forecast
    if forecast and guid == forecast.guid and call("target_dead", UnitIsDead, "target") == true then
        p.accuracy.lifetime = { predicted = forecast.seconds, observed = now - forecast.at }
        p.forecast = nil
    end
end

-- Keep at most six seconds of damage on one target. Healing invalidates the slope.
function R.lifetime(now)
    local p = R.pull
    if not p then return end
    local guid = targetGUID()
    if p.forecast and guid ~= p.forecast.guid then p.forecast = nil end
    local hp = call("seal_health", UnitHealth, "target")
    local sample = p.sealSample
    if not guid or not plainNumber(hp) or hp <= 0 then
        scoreDeath(p, now, guid)
        p.sealSample = nil
        return
    end
    if not sample or sample.guid ~= guid or hp > sample.hp or now - sample.at > 3 then
        p.sealSample = { guid = guid, hp = hp, at = now, changed = now, points = {{now, hp}} }
        return
    end
    if now - sample.at >= 0.45 then
        local points = sample.points
        if hp < sample.hp then sample.changed = now end
        sample.at, sample.hp = now, hp
        points[#points+1] = {now, hp}
        while points[1][1] < now - 6 do table.remove(points, 1) end
        local elapsed, loss = now - points[1][1], points[1][2] - hp
        if elapsed >= 2 and loss > 0 then sample.untilTime = now + hp * elapsed / loss end
    end
    if sample.untilTime and now - sample.changed < 2 and sample.untilTime > now then
        if p.accuracy and not p.accuracy.lifetime and not p.forecast then
            p.forecast = { guid = guid, at = now, seconds = sample.untilTime - now }
        end
        return sample.untilTime - now
    end
end

-- Project the largest net threat gain relative to the player over the next three seconds.
-- A missing party reading cannot establish that it is safe to reduce threat.
local function threatValue(unit)
    local ok, tanking, _, _, _, value = pcall(UnitDetailedThreatSituation, unit, "target")
    local player = unit == "player"
    local numeric = ok and plainNumber(value) and value >= 0 and value < math.huge
    note(player and "player_tanking" or "party_tanking", not ok and "error" or secret(tanking) and "secret"
        or type(tanking) == "boolean" and "plain" or "missing")
    note(player and "player_amount" or "party_amount", not ok and "error" or secret(value) and "secret"
        or numeric and "plain" or "missing")
    if not ok or secret(tanking) then return end
    if numeric then return value, tanking end
    return nil, tanking
end

function R.pressure(now)
    local p = R.pull
    if not p then return end
    local guid = targetGUID()
    local previous = p.group
    local changed = p.threatChanged
    p.threatChanged = nil
    local own, tanking
    local cached = guid and previous and previous.guid == guid and now - previous.at < 0.5
    if cached then
        if not changed then return previous.mode end
        -- Preserve the trend interval on repeated notifications for the same tank.
        own, tanking = threatValue("player")
        if tanking == previous.tanking and own and own > 0 then return previous.mode end
        previous = nil
    end
    p.group = nil
    if not guid or call("raid", IsInRaid) ~= false then return end
    local n = call("party_size", GetNumSubgroupMembers)
    if not plainNumber(n) or n < 1 or n > 4 then return end
    if not cached then own, tanking = threatValue("player") end
    if type(tanking) ~= "boolean" then return end
    if not own or own <= 0 then
        -- A zero or hidden amount cannot support a ratio. Check both tanking
        -- flags before recommending recovery on a newly selected enemy.
        if not tanking then
            for i = 1, n do
                local _, other = threatValue("party" .. i)
                if other == true then
                    note("threat_recovery", "flags")
                    return "Recover threat"
                end
            end
        end
        return
    end
    if not tanking then note("threat_recovery", "player") end
    local group = { guid = guid, at = now, n = n, own = own, tanking = tanking, members = {} }
    local valid = previous and previous.guid == guid and previous.n == n and now - previous.at <= 2
        and own >= previous.own
    local demand, highest, trend = 0, 0, nil
    for i = 1, n do
        local unit = "party" .. i
        local id = call("party_guid", UnitGUID, unit)
        local value = threatValue(unit)
        if not plainString(id) or not value or group.members[id] then
            -- The player's own reading confirms lost aggro even without a complete party comparison.
            if not tanking then return "Recover threat" end
            return
        end
        group.members[id] = value
        highest = math.max(highest, value)
        local prior = valid and previous.members[id]
        if not prior or value < prior then
            valid = false
        else
            local closing = ((value - prior) - (own - previous.own)) / (now - previous.at)
            demand = math.max(demand, value + 3 * math.max(0, closing))
            -- The warning ignores a widening lead. Score the signed trend separately.
            trend = math.min(trend or math.huge, own - value - 3 * closing)
            if closing > 0 then
                group.catch = math.min(group.catch or math.huge, math.max(0, own - value) / closing)
            end
        end
    end
    group.ratio = math.floor(100 * highest / own + 0.5)
    if not valid then group.catch = nil end
    p.group = group
    if valid and p.accuracy and not p.accuracy.lead then
        local forecast = previous.forecast
        if not forecast then
            group.forecast = { at = now, predicted = own - demand, current = own - highest, trend = trend }
        elseif now - forecast.at < 3 then
            group.forecast = forecast
        elseif now - forecast.at <= 3.75 then
            p.accuracy.lead = { predicted = forecast.predicted, observed = own - highest,
                current = forecast.current, trend = forecast.trend, seconds = now - forecast.at }
        end
    end
    if not tanking then group.mode = "Recover threat"
    elseif valid and demand >= own * 0.95 then group.mode = "Build threat"
    elseif valid and demand < own * 0.80 then group.mode = "Save mana" end
    return group.mode
end

-- Bound both axes using only simulations with the current Fury state. An exact
-- coordinate is its own lower and upper bound, so it needs no adjacent sample.
local function sealPlan(rows, up, pct, left)
    local low, high, short, long
    for _, row in ipairs(rows) do
        if row.up == up then
            local m, s = row.mana, row.seconds
            if m <= pct and (not low or m > low) then low = m end
            if m >= pct and (not high or m < high) then high = m end
            if s <= left and (not short or s > short) then short = s end
            if s >= left and (not long or s < long) then long = s end
        end
    end
    if not low or not high or not short or not long then return end
    local plan, lowShort, lowLong, highShort, highLong
    for _, row in ipairs(rows) do
        local m, s = row.mana, row.seconds
        if row.up == up and (m == low or m == high) and (s == short or s == long) then
            if not row.plan or (plan and row.plan ~= plan) then return end
            plan = row.plan
            lowShort = lowShort or (m == low and s == short)
            lowLong = lowLong or (m == low and s == long)
            highShort = highShort or (m == high and s == short)
            highLong = highLong or (m == high and s == long)
        end
    end
    if lowShort and lowLong and highShort and highLong then return plan end
end

local function sealOrder(d, now, seal, debuff, left, mana)
    local p = R.pull
    if not p or p.attackers ~= 1 or not mana or not d.seal_rows or #d.seal_rows == 0 then return end
    local guid = targetGUID()
    local hold = p.holding
    local holding = hold and hold.guid == guid and seal == WISDOM and debuff == WISDOM
    -- Rebuilding the health trend after a heal takes two seconds. Only an
    -- existing hold can use the recent estimate, never a new setup.
    if holding and not left and now - hold.at <= 3 then left = hold.ends - now end
    if not left then return end
    local cap = call("seal_cap", UnitPowerMax, "player", 0)
    if not plainNumber(cap) or cap <= 0 then return end
    local tanking = call("seal_threat", UnitDetailedThreatSituation, "player", "target")
    if tanking == nil then return end
    local pct = 100 * mana / cap
    local desired = FURY
    if tanking and left > 5 and holding and pct < 50 then
        desired = WISDOM
        if R.left and not R.history then hold.at, hold.ends = now, now + left end
    elseif tanking and left >= 5 and not debuff and (not seal or seal == FURY)
        and not (p.setupJudged and p.setupJudged[guid]) then
        local best = sealPlan(d.seal_rows, seal == FURY, pct, left)
        local candidate = best == "Crusader" and CRUSADER or
            ((best == "Wisdom" or best == "Hold" or (best == "Late" and seal == FURY and pct <= 30 and left >= 15)) and WISDOM)
        local rule = candidate and d.spells[candidate]
        if rule and rule.cost and d.spells[FURY] and d.spells[FURY].cost then
            for _, judge in ipairs({ JUDGE, SWIFT }) do
                local j = d.spells[judge]
                local reseal = candidate == WISDOM and (best == "Hold" or best == "Late") and 0 or d.spells[FURY].cost
                if j and j.cost and mana >= rule.cost + j.cost + reseal
                    and not onCooldown(judge, j, now) and usable(j) ~= false then
                    return candidate, best == "Hold" or best == "Late"
                end
            end
        end
    end
    return desired
end

-- The client hides current mana in combat but says for each spell whether mana is what it lacks. With mana
-- hidden, a full-rank Consecration or a Holy Shield that lacks mana stands for low mana: Seal of Wisdom, then its
-- Judgement, unless Judgement of Wisdom is already on the target. A pack needs Holy Shield itself to lack mana,
-- since Seal of Fury holds threat on the others. A known time to live under 8 seconds is too short to repay it.
local function hiddenManaSeal(d, seal, debuff)
    local p = R.pull
    local wisdom = d.spells[WISDOM]
    if not p or not wisdom or debuff == WISDOM then return end
    if p.setupJudged and p.setupJudged[targetGUID()] then return end
    if R.left and R.left < 8 then return end
    local short
    for _, name in ipairs({ SHIELD, GROUND }) do
        local rule = (name == SHIELD or p.attackers == 1) and d.spells[name]
        if rule then
            local _, low = usable(rule)
            short = short or low
        end
    end
    if not short then return end
    note("hidden_mana_seal", "wisdom")
    if seal == WISDOM then return WISDOM end
    local can, low = usable(wisdom)
    if can == false or low then return end
    return WISDOM
end

local function groundReserve(d, now, profile)
    local shield = d.spells[SHIELD]
    local remaining = 0
    if shield then
        local _, cooldown = onCooldown(SHIELD, shield, now)
        remaining = math.max(cooldown, (R.casts.shield or 0) - now)
    end
    local always = profile and not profile.plan and profile.reserve_shield
    return math.max(R.reserve or 0, shield and (always or remaining <= 5) and shield.cost or 0)
end

local function groundChoice(d, now, mana, profile)
    local top = d.spells[GROUND]
    local plan = profile.plan or profile
    local limit = plan and plan.ground_rank
    -- A newly learned rank can lack a price until the next export. The plan's
    -- lower ranks still have prices and the new rank cannot override its limit.
    if not top.cost and not limit then return top end
    local reserve = groundReserve(d, now, profile)
    local budget = mana and mana - reserve
    local failedCost
    if not limit and (not budget or top.cost <= budget) then
        local can, short = usable(top)
        if can ~= false then return top end
        if not short then return end
        failedCost = top.cost
    elseif limit and top.cost and not mana and reserve > 0 then
        local _, short = usable(top)
        if short then failedCost = top.cost end
    end
    -- With hidden mana a failed cast can mean range or another restriction.
    -- Only an explicit insufficient-mana result justifies trying a cheaper rank.
    for _, rank in ipairs(d.ground_ranks or {}) do
        -- Even a rank above the plan limit can rule out the cheaper rank plus Holy Shield.
        if limit and rank.rank > limit and not mana and reserve > 0 and rank.cost
            and rank.spell_id ~= top.spell_id and (not failedCost or rank.cost < failedCost) then
            local _, short = usable(rank)
            if short then failedCost = rank.cost end
        elseif rank.cost and (not top.cost or rank.cost < top.cost) and (not limit or rank.rank <= limit)
            and (not budget or rank.cost <= budget) then
            local can, short = usable(rank)
            -- A shortage at 288 rules out paying 212 and reserving 135, even when 212 alone is usable.
            if can or (can == nil and not failedCost and (budget or rank.rank == limit)) then
                if mana or not failedCost or rank.cost + reserve < failedCost then return rank end
                note("ground_reserve", "short")
            end
            if can == false and not short then return end
            if short then failedCost = rank.cost end
        end
    end
end

local objectives = { auto = "Auto", speed = "Speed", sustain = "Sustain", threat = "Threat", survival = "Survival" }

local function enemyRecord(d, profile)
    if not d.enemies then return end
    local zone = call("enemy_zone", GetInstanceInfo)
    local entries = plainString(zone) and d.enemies[zone]
    if not entries then return end
    local guid = targetGUID()
    local id = guid and tonumber(guid:match("^Creature%-[^-]+%-[^-]+%-[^-]+%-[^-]+%-(%d+)%-") or "")
    if id then return entries[id] end
    if profile.kind == "boss" and not profile.generic and profile.npcs and #profile.npcs == 1 then
        return entries[profile.npcs[1]]
    end
end

local function advise(d, profile, now, mana, urgent)
    local p = R.pull
    if not p or not profile.variants then return profile end
    local key = settings().objective or "auto"
    local hp, max = call("own_health", UnitHealth, "player"), call("own_max", UnitHealthMax, "player")
    local low = plainNumber(hp) and plainNumber(max) and max > 0 and hp < max * .35
    local level, enemy = call("own_level", UnitLevel, "player"), call("enemy_level", UnitLevel, "target")
    local easy = plainNumber(level) and plainNumber(enemy) and enemy > 0 and level >= enemy + 8
    local solo = call("grouped", IsInGroup) == false
    local single = p.attackers == 1 and not p.uncertain
    local record = single and not p.hadPack and enemyRecord(d, profile)
    if p.attackers and p.attackers > 1 then p.hadPack = true end
    local elapsed = now - p.began
    if record and not R.left and record.seconds > elapsed then
        R.left = record.seconds - elapsed
        R.history = record.samples
    end
    local cap = call("advisor_cap", UnitPowerMax, "player", 0)
    local reserve = math.max(0, d.reserve or 0)
    local function projectedSpend(variant, atStart)
        if not variant then return end
        local plan = variant.plan or variant
        if not plan.seconds or plan.seconds <= 0 or not plan.spend then return end
        local revised = p.accuracy and p.accuracy.revised
        local duration = revised and profile.label == revised.profile and revised.predicted
            or profile.label == p.opening and p.forecastSeconds or plan.seconds
        local seconds = single and R.left or duration - elapsed
        if atStart then seconds = record and record.seconds or p.forecastSeconds end
        if seconds <= 0 then return end
        -- Historical kills mix rotations. Only the default priority uses their net mana rate.
        if not variant.plan and record and record.fraction and plainNumber(cap) and cap > 0 then
            return cap * record.fraction * seconds / record.seconds
        end
        return plan.spend * seconds / plan.seconds
    end
    local function remaining(cost)
        if not mana or not cost then return end
        return math.floor(math.max(0, math.min(plainNumber(cap) and cap or mana, mana - cost)))
    end
    local variants = profile.variants
    if profile.encounterVariants and plainNumber(level) and level == d.level and d.zone
        and not p.uncertain and p.attackers and call("plan_zone", GetInstanceInfo) == d.zone
        and ((profile.kind == "boss" and single) or (profile.kind == "pack"
            and p.attackers >= profile.min and p.attackers <= profile.max)) then
        variants = profile.openingVariants and profile.openingVariants[p.openingBand] or profile.encounterVariants
    end
    local projected = remaining(projectedSpend(variants.speed or profile.variants.speed))
    -- The cause of the objective, in words for the panel.
    local cause = "chosen"
    if urgent then key, cause = "threat", "party threat"
    elseif key == "auto" then
        if low then key, cause = "survival", "health under 35%"
        elseif p.uncertain or not p.attackers or p.attackers == 0 then key, cause = "threat", "count uncertain"
        elseif R.mode == "Save mana" then key, cause = "sustain", "party threat is low"
        elseif solo and projected and projected < reserve then key, cause = "sustain", "mana for the next pull"
        elseif solo and easy then key, cause = "speed", "solo, enemy 8+ levels lower"
        else key, cause = "threat", "default" end
    end
    local planKey = key
    if key == "sustain" and mana and variants.reserved_sustain
        and variants.reserved_sustain.plan.ground_reserve == reserve then
        planKey = "reserved_sustain"
    end
    local selected = variants[planKey] or profile.variants[key] or profile
    if selected == profile and key ~= "threat" then key, cause = "threat", "no " .. key .. " plan" end
    R.objective, R.active, R.cause = key, selected, cause
    local spend = projectedSpend(selected)
    local opening = p.accuracy and p.accuracy.duration
    if opening and not opening.objective and profile.label == p.opening and elapsed <= 1 and spend then
        opening.objective, opening.planSpend = key, projectedSpend(selected, true)
        local full = profile.encounterVariants and profile.encounterVariants[planKey]
        if full and selected == variants[planKey] and variants ~= profile.variants then
            opening.planBand = variants == profile.encounterVariants and 100 or p.openingBand
            opening.bandSource = p.reads.opening_mana
            opening.fullSpend = projectedSpend(full, true)
        end
    end
    local after = remaining(spend)
    if after then
        R.budget = string.format("Est. end mana %d   Reserve %d", after, math.ceil(reserve))
        if p.accuracy and not p.accuracy.planMana then p.accuracy.planMana = { predicted = after, objective = key } end
    end
    if key == "sustain" then R.reserve = reserve end
    if p.group then
        R.lead = "Highest party threat " .. p.group.ratio .. "% of yours"
        if p.group.catch and p.group.catch < 60 then
            R.lead = R.lead .. "   Equal in ~" .. math.ceil(p.group.catch) .. "s"
        end
    end
    p.objectives = p.objectives or {}
    p.objectives[key] = true
    return selected
end

function R.pick(profile, d, now)
    R.groundRank, R.groundID, R.pair = nil, nil, nil
    R.objective, R.active, R.history, R.budget, R.reserve, R.lead, R.preview, R.reason = nil, nil, nil, nil, nil, nil, nil, nil
    R.cause = nil
    local mana = R.pull and call("advisor_mana", UnitPower, "player", 0)
    if not plainNumber(mana) or mana < 0 then mana = nil end
    local function affordable(rule)
        return rule and (not mana or not rule.cost or rule.cost <= mana) and usable(rule) ~= false
    end
    local c = R.casts
    local seal = c.seal and c.seal > now and c.seal_name or nil
    local debuff = judgedSeal(now)
    local target = hasTarget()
    R.left = target and R.lifetime(now) or nil
    R.mode = target and R.pressure(now) or nil
    local urgent = R.mode == "Build threat" or R.mode == "Recover threat"
    if target then profile = advise(d, profile, now, mana, urgent) end
    local desired, hold
    if R.pull then R.pull.holdHint = nil end
    if target then desired, hold = sealOrder(d, now, seal, debuff, not R.history and R.left or nil, mana) end
    if target and R.pull and not mana and not desired and not urgent then
        desired = hiddenManaSeal(d, seal, debuff)
        if desired then R.reason = "Low mana: Wisdom, then Judgement" end
    end
    if not desired and target and R.pull and R.pull.setupJudged and R.pull.setupJudged[targetGUID()]
        and (not seal or seal == FURY or seal == debuff) then desired = FURY end
    -- A static Crusader priority must not undo an already judged Fury opener.
    -- A live seal decision can still replace it when enough readings are available.
    if target and R.pull and not desired and seal == FURY and R.openedFury then desired = FURY end
    local forced
    if target and R.pull and seal and (R.prepared == seal or R.kept == seal)
        and not urgent and now - R.pull.began <= 3 then
        desired = seal
        for _, name in ipairs({ JUDGE, SWIFT }) do
            local rule = d.spells[name]
            if affordable(rule) and not onCooldown(name, rule, now) then forced = name; break end
        end
    end
    if R.objective == "survival" then
        local shield = d.spells[SHIELD]
        if affordable(shield) and not (c.shield and c.shield > now) and not onCooldown(SHIELD, shield, now) then
            R.reason = "Protect against incoming hits"
            forced = SHIELD
        end
    end
    if R.objective == "sustain" and R.left and R.left < 1.5 and R.pull.attackers == 1 and not R.history then
        R.reason = "Target nearly dead, save mana"
        return
    end
    if urgent then
        desired = FURY
        if seal == FURY then
            for _, name in ipairs({ JUDGE, SWIFT }) do
                local j = d.spells[name]
                if affordable(j) and not onCooldown(name, j, now) then forced = name; break end
            end
        elseif affordable(d.spells[FURY]) then return FURY end
    end
    if not forced and desired and desired ~= FURY and desired ~= seal and affordable(d.spells[desired]) then
        if hold and desired == WISDOM then
            local guid = targetGUID()
            if guid then R.pull.holdHint = {guid = guid, at = now, ends = now + R.left} end
        end
        return desired
    end
    if not forced and not urgent and desired and seal and seal ~= FURY and seal ~= debuff then
        for _, name in ipairs({ JUDGE, SWIFT }) do
            local j = d.spells[name]
            if j and not onCooldown(name, j, now) and affordable(j) then return name end
        end
    end
    if not forced and desired == FURY and seal and seal ~= FURY and seal == debuff and d.spells[FURY]
        and affordable(d.spells[FURY]) then return FURY end
    local used = {}
    local function choose(preview, paired, keep, first)
        for _, name in ipairs(profile.priority) do
            local rule = d.spells[name]
            local skip = used[name] or not rule or onCooldown(name, rule, now)
            if paired and rule then
                if paired == "global" then
                    skip = skip or rule.gcd ~= true
                else
                    skip = skip or rule.gcd ~= false or (name ~= JUDGE and name ~= SWIFT)
                end
            end
            if not skip and NEEDS_TARGET[name] and not target then skip = true end
            if not skip then
                if SEALS[name] then
                    skip = (desired and name ~= desired) or seal == name or (name == FURY and seal ~= nil and debuff ~= seal)
                        or (name ~= FURY and debuff == name)
                elseif name == JUDGE or name == SWIFT then
                    skip = seal == nil or (seal ~= FURY and (debuff == seal or urgent))
                elseif name == SHIELD then
                    skip = c.shield ~= nil and c.shield > now
                elseif name == GROUND then
                    skip = c.ground ~= nil and c.ground > now
                    if R.left and R.pull.attackers == 1 and R.left < 3 then skip = true end
                    if R.mode == "Save mana" and R.pull.attackers == 1 then skip = true end
                    if not skip then
                        rule = groundChoice(d, now, mana, profile)
                        skip = not rule
                    end
                end
            end
            if not skip and (name ~= GROUND or not rule.cost) then
                local can = usable(rule)
                if can == false or (name == HAMMER and can == nil) then skip = true end
            end
            -- A second highlight spends the global cooldown. During threat recovery
            -- a verified pair can take precedence over an unpriced spell.
            if not skip and paired == "global" and (not mana or not rule.cost or rule.cost <= mana) then
                if name ~= STRIKE and name ~= SHIELD and name ~= GROUND then return end
                if mana and not rule.cost and not urgent then return end
            end
            if not skip and paired and mana and (not rule.cost or mana - rule.cost < keep) then skip = true end
            if not skip and paired and not mana then
                skip = usable(rule) ~= true
                if not skip and first.cost ~= 0 and rule.cost ~= 0 then
                    local reserve = name == GROUND and groundReserve(d, now, profile) or keep
                    skip = not coveredPair(d, first, rule, reserve)
                end
                if skip and paired == "global" then return end
            end
            if not skip and (not mana or not rule.cost or rule.cost <= mana) then
                if name == GROUND and not preview then
                    R.groundRank, R.groundID = rule.rank, rule.spell_id
                end
                return name, rule
            end
        end
    end
    local pick, rule
    if forced then pick, rule = forced, d.spells[forced] else pick, rule = choose(false) end
    -- A seal change would change the Judgement. Only pair independent instant casts with Fury active.
    if R.pull and pick and seal == FURY and (pick == JUDGE or pick == SWIFT or pick == STRIKE
        or pick == SHIELD or pick == GROUND) then
        local original = mana
        if mana and rule.cost then mana = mana - rule.cost end
        local keep = pick == GROUND and groundReserve(d, now, profile) or 0
        local pair, second
        if (not original and usable(rule) == true) or (original and rule.cost) then
            pair, second = choose(false, d.spells[pick].gcd and "off" or "global", keep, rule)
        end
        if pair then
            R.pair = pair
            used[pair] = true
            mana = original and original - second.cost or nil
        else mana = original end
    end
    -- Preview only currently ready follow-ups. Never advance real cooldowns or assume future mana returns.
    if pick and R.active then
        local nextNames = {}
        local name = pick
        for i = 1, 2 do
            used[name] = true
            if mana and rule.cost then mana = mana - rule.cost end
            if SEALS[name] then seal = name end
            if (name == JUDGE or name == SWIFT) and seal ~= FURY then debuff = seal end
            name, rule = choose(true)
            if not name then break end
            nextNames[i] = name .. (name == GROUND and rule.rank and " (Rank " .. rule.rank .. ")" or "")
        end
        if #nextNames > 0 then R.preview = "Then " .. table.concat(nextNames, ", ") end
    end
    return pick
end

-- Pull size --------------------------------------------------------------------------------------------

-- The nameplate units shown now: kept from NAME_PLATE_UNIT_ADDED / _REMOVED, and filled by one look at all 40 when
-- a pull starts (plates shown before a /reload send no event).
R.plates = {}
local function seedPlates()
    R.plates = {}
    for i = 1, 40 do
        local unit = "nameplate" .. i
        if call("plates", UnitExists, unit) then R.plates[unit] = true end
    end
end

local function onThreat(unit, key)
    local ok, tanking, status = pcall(UnitDetailedThreatSituation, "player", unit)
    if not ok then note(key, "error")
    elseif secret(status) or secret(tanking) then note(key, "secret")
    else note(key, "plain") end
    if ok and (plainNumber(status) or (not secret(tanking) and tanking == true)) then return true end
    if ok and not secret(status) and not secret(tanking) then return false end
    if plainNumber(call("simple_threat", UnitThreatSituation, "player", unit)) then return true end
end

local function engaged()
    if not R.plate_events or R.plates_stale then
        R.plates_stale = nil
        seedPlates()
    end
    local units, byGUID = {}, {}
    local known, uncertain = false, false
    local party = call("raid", IsInRaid) == false and call("party_size", GetNumSubgroupMembers)
    if not plainNumber(party) or party < 1 or party > 4 then party = nil end
    local loose, looseName = 0, nil

    -- An enemy with a plate, other than the target, that attacks a party member while the client says the
    -- player is not tanking it. Judgement with Seal of Fury taunts it. Every reading can be hidden in a
    -- dungeon; a hidden one counts nothing.
    local function straying(unit)
        local ok, tanking = pcall(UnitDetailedThreatSituation, "player", unit)
        if not ok or secret(tanking) or tanking ~= false then return end
        if call("loose_target", UnitIsUnit, unit, "target") ~= false then return end
        if call("loose_combat", UnitAffectingCombat, unit) ~= true then return end
        for i = 1, party do
            if call("loose_victim", UnitIsUnit, unit .. "target", "party" .. i) == true then
                loose = loose + 1
                local name = call("loose_name", UnitName, unit)
                if loose == 1 and plainString(name) then looseName = name end
                return
            end
        end
    end

    local function observe(unit, source)
        if call(source .. "_dead", UnitIsDead, unit) then return end
        if party and source == "plate" then straying(unit) end
        local active = onThreat(unit, source .. "_threat")
        if active ~= nil then known = true end
        local estimated = false
        if not active then
            local enemy = call(source .. "_enemy", UnitCanAttack, "player", unit)
            if enemy == false then return end
            local combat = call(source .. "_combat", UnitAffectingCombat, unit)
            if combat == false then return end
            if call(source .. "_victim", UnitIsUnit, unit .. "target", "player") then
                active = true
                note("count_source", "victim")
            elseif active == false then
                return
            elseif enemy and combat and call("grouped", IsInGroup) == false then
                active, estimated = true, true
                note("count_source", "combat")
            end
        end

        -- A target can also have a plate or be targeted by several party members.
        local id = call(source .. "_guid", UnitGUID, unit)
        if not plainString(id) or id == "" then id = nil end
        local match = byGUID[id]
        local ambiguous = false
        if source ~= "plate" and not match then
            for _, other in ipairs(units) do
                if not id or not other.id then
                    local same = call("plate_identity", UnitIsUnit, other.unit, unit)
                    if same then
                        match = other
                        break
                    end
                    if same == nil and other.active then ambiguous = true end
                end
            end
        end
        if not match then
            if ambiguous then uncertain = true; return end
            match = { unit = unit }
            units[#units + 1] = match
        end
        if id then match.id, byGUID[id] = id, match end
        -- Confirmed threat or a known victim overrides an estimate on another token.
        if active and (not match.active or not estimated) then
            match.active, match.estimated = true, estimated
        end
    end

    for unit in pairs(R.plates) do
        -- A plate event can supply the unit even when its existence check is hidden.
        if call("plates", UnitExists, unit) ~= false then observe(unit, "plate") end
    end
    if call("target", UnitExists, "target") ~= false then observe("target", "target") end
    if call("raid", IsInRaid) == false then
        local size = call("party_size", GetNumSubgroupMembers)
        if plainNumber(size) and size >= 1 and size <= 4 then
            for i = 1, size do
                local unit = "party" .. i .. "target"
                if call("party_target", UnitExists, unit) then observe(unit, "party_target") end
            end
        end
    end
    local count = 0
    for _, unit in ipairs(units) do
        if unit.active then count, known = count + 1, true end
        if not unit.active or unit.estimated then uncertain = true end
    end
    R.pull.uncertain = uncertain
    R.pull.partial = R.pull.partial or uncertain
    R.pull.loose, R.pull.looseName = loose > 0 and loose or nil, loose == 1 and looseName or nil
    if loose > 0 then note("loose", looseName and "named" or "counted") end
    if count > 1 then R.pull.hadPack = true end
    if uncertain then note("count_source", "partial") end
    return known and count or nil
end

local function isBoss()
    if call("boss", UnitExists, "boss1") then return true end
    local class = call("boss", UnitClassification, "target")
    return class == "worldboss"
end

-- The name /fpl rotation takes for a profile: boss, 1, 2-4 or 5+.
local function keyOf(p)
    if p.kind == "boss" then return "boss" end
    if p.max == p.min then return tostring(p.min) end
    return p.max >= 99 and p.min .. "+" or p.min .. "-" .. p.max
end

-- The pull sizes the installed data has, for the settings page: { key, label } pairs after "auto".
function R.choices()
    return { { "auto", "Auto (count mobs)" }, { "boss", "Single boss" },
        { "1", "Single trash" }, { "2-4", "2-4 mobs" }, { "5+", "5+ mobs" } }
end

-- Combat can hide an instance name that was readable before the pull.
function R.bossInstance()
    local zone, kind = call("boss_zone", GetInstanceInfo)
    if plainString(zone) and zone ~= "" then
        if kind == "none" then R.bossZone = nil else R.bossZone = zone end
    end
    return R.bossZone
end

local function bossMatch(d, pull)
    local zone = d.zone and R.bossInstance()
    if zone and zone ~= d.zone then return end
    local function find(key, value)
        if not value then return end
        for _, p in ipairs(d.profiles) do
            if p.kind == "boss" and not p.generic then
                for _, v in ipairs(p[key] or {}) do
                    if v == value then return p end
                end
            end
        end
    end
    local function normalized(name)
        if plainString(name) then return (name:lower():gsub("[%s%p]", "")) end
    end
    local function byName(name)
        local key = normalized(name)
        if not key or key == "" then return end
        for _, p in ipairs(d.profiles) do
            if p.kind == "boss" and not p.generic then
                if key == normalized(p.label) then return p end
                for _, alias in ipairs(p.aliases or {}) do
                    if key == normalized(alias) then return p end
                end
            end
        end
    end
    local function byUnit(unit)
        local guid = call("boss_guid", UnitGUID, unit)
        if plainString(guid) then
            local kind, id = guid:match("^(%a+)%-[^-]+%-[^-]+%-[^-]+%-[^-]+%-(%d+)%-")
            if kind == "Creature" or kind == "Vehicle" then return find("npcs", tonumber(id)) end
        end
    end
    local encounter = pull and pull.encounter
    local match = encounter and (find("encounters", encounter.id) or byName(encounter.name))
    if pull == R.pull then
        match = match or (pull and byUnit("boss1")) or byUnit("target")
            or (pull and byName(call("boss_name", UnitName, "boss1")))
            or (call("boss_player", UnitIsPlayer, "target") ~= true and byName(call("boss_name", UnitName, "target")))
        if pull and match then pull.named, pull.boss = match.label, true end
    end
    return match or byName(pull and pull.named)
end

function R.profile(d, s)
    local want = (s or settings()).profile
    local generic
    for _, p in ipairs(d.profiles) do
        if p.generic then generic = p end
        if want ~= "auto" and want ~= "boss" and (want == keyOf(p) or want == p.label:lower()) then
            return p, "chosen"
        end
    end
    if not R.pull and call("preview_target", UnitExists, "target") == true
        and call("preview_attack", UnitCanAttack, "player", "target") == true
        and not call("preview_dead", UnitIsDead, "target") then
        local named = bossMatch(d, nil)
        if named then return named, "target" end
        if want == "boss" or isBoss() then return generic, "target" end
        if d.reserve then
            for _, p in ipairs(d.profiles) do
                if p.kind == "pack" and p.max == 1 then return p, "target" end
            end
        end
    end
    local pull = R.pull or R.last
    local n = pull and pull.attackers or nil
    local ended = pull and pull.bossProfile
    local named = not ended and (pull or want == "boss") and bossMatch(d, pull)
    if want == "boss" then return named or generic, "chosen" end
    if (named or (pull and pull.boss and not ended)) and (not n or n <= 1) then return named or generic, "boss" end
    if R.pull and (not n or n == 0) and call("target", UnitExists, "target") and hasTarget() then
        for _, p in ipairs(d.profiles) do
            if p.kind == "pack" and p.max == 1 then return p, "inferred" end
        end
    end
    if n and n > 0 then
        for _, p in ipairs(d.profiles) do
            if p.kind == "pack" and n >= p.min and n <= p.max then return p, "auto" end
        end
    end
    -- A fallback supplies an order only. It cannot establish how many enemies joined the pull.
    if pull then
        for _, p in ipairs(d.profiles) do
            if p.kind == "pack" and p.max == 1 then return p, "default" end
        end
    end
    for _, p in ipairs(d.profiles) do if p.kind == "pack" and p.min <= 2 and p.max >= 2 then return p, "default" end end
    return d.profiles[1], "default"
end

local frame, lines, title, nextText

-- Action bar buttons --------------------------------------------------------------------------------------

-- Default bars, then Bartender4 and ElvUI by their button names. Each button's `action` (or its "action"
-- attribute) is the slot; GetActionInfo names the spell or macro in it. Only our own child frame is shown
-- or hidden on a button, never the button itself, so nothing protected is touched in combat.
local BARS = { "ActionButton", "MultiBarBottomLeftButton", "MultiBarBottomRightButton", "MultiBarRightButton",
    "MultiBarLeftButton", "MultiBar5Button", "MultiBar6Button", "MultiBar7Button", "BT4Button",
    "ElvUI_Bar1Button", "ElvUI_Bar2Button", "ElvUI_Bar3Button", "ElvUI_Bar4Button", "ElvUI_Bar5Button",
    "ElvUI_Bar6Button", "EABButton" }
local COUNT = { BT4Button = 120, EABButton = 180 }

-- A conditional macro can change spells when equipment changes without a bar edit.
-- False keeps an unreadable macro in the cache so a later refresh can recognize it.
local function macroSpell(id)
    local ok, spell = pcall(GetMacroSpell, id)
    return ok and plainNumber(spell) and spell or false
end

local function actionInfo(slot)
    local ok, kind, id, subtype = pcall(GetActionInfo, slot)
    if not ok then note("action_info", "error"); return end
    if secret(kind) or secret(id) or secret(subtype) then note("action_info", "secret"); return end
    note("action_info", "plain")
    return kind, id, subtype
end

local function macroIndex(slot)
    local text = GetActionText or (C_ActionBar and C_ActionBar.GetActionText)
    local ok, name = pcall(text, slot)
    if not ok or not plainString(name) or name == "" then return end
    local found, index = pcall(GetMacroIndexByName, name)
    if found and plainNumber(index) and index > 0 then return index end
end

local resolvedSlots = {}
local function slotSpell(slot, macros, checked)
    local kind, id, subtype = actionInfo(slot)
    local macro
    if kind == "macro" then
        -- A resolved macro reports the spell or item ID in place of the macro index.
        if subtype == "item" then return nil end
        macro = macroIndex(slot)
        if subtype == "spell" then
            if macros then resolvedSlots[slot] = plainNumber(id) and id or false end
            if plainNumber(id) then return R.d and spellName(id, R.d), id, macro end
        elseif not macro and plainNumber(id) and id > 0 then
            macro = id
        end
        if not macro then return nil end
        local spell = macros and macros[id]
        if spell == nil and checked then spell = checked[id] end
        if spell == nil then spell = macroSpell(id) end
        if macros then macros[id] = spell end
        id = spell
    elseif kind ~= "spell" then
        id = nil
    end
    if not plainNumber(id) then return nil, nil, macro end
    return R.d and spellName(id, R.d), id, macro
end

-- An explicit fallback stays at its written rank when the player learns a higher one.
-- More complex conditions still use the spell the client reports for the current keys.
local function groundModifiers(macro)
    local ok, body = pcall(GetMacroBody, macro)
    if not ok or not plainString(body) then
        local found, _, _, text = pcall(GetMacroInfo, macro)
        if not found or not plainString(text) then return end
        body = text
    end
    local cast
    for line in body:lower():gmatch("[^\r\n]+") do
        line = line:match("^%s*(.-)%s*$")
        if line ~= "" and line ~= "#showtooltip" and line ~= "#showtooltip consecration" then
            if cast then return end
            cast = line:match("^/cast%s+(.+)$")
            if not cast then return end
        end
    end
    if not cast then return end
    local keys, ranks = {}, {}
    while cast ~= "consecration" do
        local normal = cast:match("^consecration%s*%(rank%s+(%d+)%)$")
        if normal then
            for _, row in ipairs(R.d.ground_ranks or {}) do
                if row.rank == tonumber(normal) and row.spell_id and not ranks[row.spell_id] then
                    ranks[row.spell_id] = true
                    ranks.normal = row.rank
                    return ranks
                end
            end
            return
        end
        local key, rank, rest = cast:match("^%[mod:(%a+)%]%s*consecration%s*%(rank%s+(%d+)%)%s*;%s*(.+)$")
        if (key ~= "shift" and key ~= "ctrl") or keys[key] then return end
        local id
        for _, row in ipairs(R.d.ground_ranks or {}) do
            if row.rank == tonumber(rank) then id = row.spell_id end
        end
        if not id or ranks[id] or id == R.d.spells[GROUND].spell_id then return end
        keys[key], ranks[id], cast = true, key:upper(), rest
    end
    if next(ranks) then
        ranks[R.d.spells[GROUND].spell_id] = true
        return ranks
    end
end

-- The action slot a button shows: its `action` field (Blizzard bars), LibActionButton's `_state_action`, or its
-- "action" attribute. Nil for anything else.
-- The "action" attribute comes first: EllesmereUI rewrites it when a bar pages, and its buttons' `action` field is
-- protected (hidden in combat, and reading it there taints). The field is read only out of combat, for Blizzard's
-- own buttons, which carry no attribute. A hidden or changed binding invalidates a cached field.
local function slotOf(button)
    if type(button.GetAttribute) == "function" then
        local ok, value = pcall(button.GetAttribute, button, "action")
        if not ok or secret(value) or value ~= nil then
            R.slots[button] = nil
            if ok and plainNumber(value) then return value, "attribute" end
            return nil, secret(value) and "secret" or "unavailable"
        end
    end
    local state = button._state_type
    if secret(state) or state ~= nil then
        R.slots[button] = nil
        if plainString(state) and state == "action" and plainNumber(button._state_action) then
            return button._state_action, "state"
        end
        return nil
    end
    if InCombatLockdown and InCombatLockdown() then
        local slot = R.slots[button]
        return slot, slot and "cached field" or "unavailable"
    end
    local slot = button.action
    if not plainNumber(slot) then
        R.slots[button] = nil
        return nil, secret(slot) and "secret" or "unavailable"
    end
    R.slots[button] = slot
    return slot, "field"
end

-- Every button that holds an action slot: the known bar names, then any other frame in the UI (bar addons such as
-- EllesmereUI name their own buttons). The whole-UI scan is costly: it runs again only out of combat, after a bar
-- event or once a minute while no button has been found.
local list, seen                     -- the candidate list being filled and the frames already looked at
local function consider(f)
    if type(f) == "table" and not seen[f] and type(f.GetObjectType) == "function" then
        local ok, kind = pcall(f.GetObjectType, f)
        local button = ok and (kind == "Button" or kind == "CheckButton")
        local slot = button and slotOf(f)
        if slot then table.insert(list, f) end
        seen[f] = not button or slot ~= nil     -- a button with no slot yet is looked at again
    end
end
-- The known bars' button names, built once rather than joined on every look. Every name is looked at each time:
-- a bar addon can number one bar's buttons from 61 (EllesmereUI) or make them after the first look.
local NAMES
local function named()
    if not NAMES then
        NAMES = {}
        for _, prefix in ipairs(BARS) do
            local names = {}
            for i = 1, (COUNT[prefix] or 12) do names[i] = prefix .. i end
            table.insert(NAMES, names)
        end
    end
    for _, names in ipairs(NAMES) do
        for _, name in ipairs(names) do consider(_G[name]) end
    end
end

local function candidates()
    local now = GetTime()
    list, seen = R.cands, R.cands_seen
    if R.cands and ((InCombatLockdown and InCombatLockdown())
        or (not R.bars_changed and (#R.cands > 0 or now - R.cands_time < 60))) then
        named()                                          -- buttons of the known bars made since: a cheap look
        return R.cands
    end
    R.bars_changed = nil
    list, seen = {}, {}
    named()
    if type(EnumerateFrames) == "function" then
        local f = EnumerateFrames()
        while f do
            consider(f)
            f = EnumerateFrames(f)
        end
    end
    R.cands, R.cands_seen, R.cands_time = list, seen, now
    return list
end

local AURA_NAMES = { ["Devotion Aura"] = true, ["Retribution Aura"] = true, ["Concentration Aura"] = true,
    ["Sanctity Aura"] = true, ["Fire Resistance Aura"] = true, ["Frost Resistance Aura"] = true,
    ["Shadow Resistance Aura"] = true, ["Nature Resistance Aura"] = true, ["Arcane Resistance Aura"] = true }

-- Blizzard and EllesmereUI use stance buttons without action slots. A stance selects the
-- learned aura, even when the form API reports its base spell ID.
local function formAura(icon, id)
    if plainNumber(id) then
        for name in pairs(AURA_NAMES) do
            if R.book and R.book[name] and R.book[name].spell_id == id then return name end
        end
        local info = call("stance_spell", C_Spell and C_Spell.GetSpellInfo, id)
        if type(info) == "table" and plainString(info.name) then
            if AURA_NAMES[info.name] and R.book and R.book[info.name] then return info.name end
            return
        end
    end
    if not plainNumber(icon) then return end
    local match
    for name in pairs(AURA_NAMES) do
        local entry = R.book and R.book[name]
        if entry and call("stance_icon", C_Spell and C_Spell.GetSpellTexture, entry.spell_id) == icon then
            if match then return end
            match = name
        end
    end
    return match
end

local function visibleButton(button)
    if type(button) ~= "table" then return end
    if type(button.IsVisible) ~= "function" then return button end
    local ok, shown = pcall(button.IsVisible, button)
    if ok and not secret(shown) and shown == true then return button end
end

local function stanceButtons(map, ids)
    if type(GetShapeshiftFormInfo) ~= "function" then return end
    local count = call("stance_count", GetNumShapeshiftForms)
    for i = 1, plainNumber(count) and math.min(count, 10) or 10 do
        local button = visibleButton(_G["StanceButton" .. i]) or visibleButton(_G["ShapeshiftButton" .. i])
        if button then
            local ok, icon, _, _, id = pcall(GetShapeshiftFormInfo, i)
            local name = ok and formAura(icon, id)
            if name then
                map[name] = map[name] or {}
                table.insert(map[name], button)
                ids[button] = R.book[name].spell_id
            end
        end
    end
end

-- Only visible macros need another spell check between bar events and the five-second slot scan.
local macros = {}
-- Only claim a conflict when the plain key resolves to the visible macro button.
function R.groundBindings(modifiers)
    local blocked = {}
    if not next(modifiers) or type(GetBindingAction) ~= "function" then return blocked end
    local function binding(key)
        local ok, command = pcall(GetBindingAction, key, true)
        if ok and plainString(command) then return command end
    end
    local function target(command)
        if not command then return end
        local n = command:match("^ACTIONBUTTON(%d+)$")
        local name = n and ("ActionButton" .. n) or command:match("^CLICK ([%w_]+):LeftButton$")
        if name then return _G[name] end
    end
    for key in ("1234567890-="):gmatch(".") do
        local button = target(binding(key))
        local ranks = button and modifiers[button]
        if ranks then
            for _, mod in ipairs({ "SHIFT", "CTRL" }) do
                local command = binding(mod .. "-" .. key)
                if command and command ~= "" and target(command) ~= button then
                    blocked[button] = blocked[button] or {}
                    blocked[button][mod] = mod .. "+" .. key
                end
            end
        end
    end
    return blocked
end

local function buttonsByName()
    local now = GetTime()
    local checked
    if R.bar and R.bar_time and not R.slots_changed and now - R.bar_time < 5 then
        local changed = false
        for slot, previous in pairs(resolvedSlots) do
            local kind, id, subtype = actionInfo(slot)
            if kind ~= "macro" or subtype ~= "spell" or id ~= previous then changed = true end
        end
        for id, spell in pairs(macros) do
            macros[id] = macroSpell(id)
            if macros[id] ~= spell then changed = true end
        end
        if not changed then return R.bar end
        -- Reuse this refresh's readings even when a macro became unreadable.
        checked, macros = macros, {}
    else
        for id in pairs(macros) do macros[id] = nil end
    end
    for slot in pairs(resolvedSlots) do resolvedSlots[slot] = nil end
    R.slots_changed = nil
    local map, ids = R.bar or {}, R.bar_ids or {}           -- refilled in place
    local modifiers, parsed = {}, {}
    for _, buttons in pairs(map) do for k = #buttons, 1, -1 do buttons[k] = nil end end
    for button in pairs(ids) do ids[button] = nil end
    for _, button in ipairs(candidates()) do
        local slot = slotOf(button)
        local name, id, macro
        if slot and visibleButton(button) then name, id, macro = slotSpell(slot, macros, checked) end
        if (name == GROUND or not id) and macro and R.d and R.d.spells[GROUND] then
            if parsed[macro] == nil then parsed[macro] = groundModifiers(macro) or false end
            modifiers[button] = parsed[macro]
            if parsed[macro] then name = GROUND end
        end
        if name then
            map[name] = map[name] or {}
            table.insert(map[name], button)
            ids[button] = id
        end
    end
    stanceButtons(map, ids)
    for name, buttons in pairs(map) do if #buttons == 0 then map[name] = nil end end
    R.bar, R.bar_ids, R.bar_time = map, ids, now
    R.groundModifiers = modifiers
    R.blockedKeys = R.groundBindings(modifiers)
    return map
end

-- The retail proc highlight: a looping flipbook of the client's "UI-HUD-ActionBar-Proc-Loop-Flipbook" atlas
-- (6 x 5 frames, one second a loop), drawn 1.4 times the button's size as Blizzard and EllesmereUI draw it.
-- Nil when the client lacks the atlas or flipbook animations.
local PROC_ATLAS = "UI-HUD-ActionBar-Proc-Loop-Flipbook"
local function procGlow(g)
    if C_Texture and type(C_Texture.GetAtlasInfo) == "function" and not C_Texture.GetAtlasInfo(PROC_ATLAS) then
        return nil
    end
    local tex = g:CreateTexture(nil, "OVERLAY")
    tex:SetPoint("CENTER", g, "CENTER")
    if tex:SetAtlas(PROC_ATLAS) == false then return nil end
    local group = tex:CreateAnimationGroup()
    group:SetLooping("REPEAT")
    local flip = group:CreateAnimation("FlipBook")
    flip:SetFlipBookRows(6)
    flip:SetFlipBookColumns(5)
    flip:SetFlipBookFrames(30)
    flip:SetFlipBookFrameWidth(0)
    flip:SetFlipBookFrameHeight(0)
    flip:SetDuration(1)
    g.tex, g.anim = tex, group
    return true
end

-- All four edges are inside the button so a clipped animation still has a visible cue.
local function outline(g)
    for _, edge in ipairs({ { "TOPLEFT", "TOPRIGHT", nil, 3 }, { "BOTTOMLEFT", "BOTTOMRIGHT", nil, 3 },
        { "TOPLEFT", "BOTTOMLEFT", 3, nil }, { "TOPRIGHT", "BOTTOMRIGHT", 3, nil } }) do
        local t = g:CreateTexture(nil, "OVERLAY")
        t:SetColorTexture(0.25, 1, 0.38, 0.95)
        t:SetPoint(edge[1], g, edge[1])
        t:SetPoint(edge[2], g, edge[2])
        if edge[3] then t:SetWidth(edge[3]) else t:SetHeight(edge[4]) end
    end
end

-- Our own child frame on the button, above the bar addon's borders (EllesmereUI raises them by up to 30 levels).
local function glowOf(button)
    local g = R.glows[button]
    if g then return g end
    g = CreateFrame("Frame", nil, button)
    g:SetAllPoints(button)
    g:SetFrameLevel((button:GetFrameLevel() or 0) + 40)
    local ok, made = pcall(procGlow, g)
    if ok and made then
        R.glow_style = "proc"
    else
        if not ok then R.glow_error = tostring(made) end
        if g.tex then g.tex:Hide() end
        g.tex, g.anim = nil, nil
        outline(g)
        R.glow_style = R.glow_style or "outline"
    end
    g:Hide()
    R.glows[button] = g
    return g
end

local function showGlow(button, key)
    local g = glowOf(button)
    if type(key) == "string" then
        if not g.modifier then
            g.modifier = g:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
            g.modifier:SetPoint("CENTER", g, "CENTER", 0, 0)
            g.modifier:SetShadowColor(0, 0, 0, 1)
            g.modifier:SetShadowOffset(1, -1)
        end
        g.modifier:SetText(key)
        g.modifier:Show()
    elseif g.modifier then g.modifier:Hide() end
    if g.tex and not g:IsShown() then
        local w, h = button:GetSize()
        w, h = plainNumber(w) and w > 0 and w or 36, plainNumber(h) and h > 0 and h or 36
        g.tex:SetSize(w * 1.4, h * 1.4)
    end
    if not g:IsShown() then
        g:Show()
        if g.anim then g.anim:Play() end
    end
end

local function hideGlow(g)
    if g:IsShown() then
        g:Hide()
        if g.anim then g.anim:Stop() end
    end
end

-- Outline the buttons holding `name` and clear the rest.
local ONE, WANT = {}, {}
function R.glow(names)
    R.groundMatch, R.blockedKey, R.groundHelp = nil, nil, nil
    if type(names) ~= "table" then ONE[1] = names; names = ONE end
    local on = settings().buttons ~= false and frame and frame:IsShown()
    local want = WANT
    local ground, modifier, conflict
    for button in pairs(want) do want[button] = nil end
    if on then
        local map = buttonsByName()
        for _, name in ipairs(names) do
            local list = map[name] or {}
            -- an aura is valued at the spellbook's rank, and a lower rank doesn't count as running it: only a
            -- button with that rank glows, and none when the bars hold only lower ranks
            local top = AURA_NAMES[name] and R.book and R.book[name] and R.book[name].spell_id
            if name == GROUND then
                top = R.groundID
                ground = #list == 0 and "unmapped" or "rank missing"
            end
            for _, button in ipairs(list) do
                local ranks = name == GROUND and R.groundModifiers and R.groundModifiers[button]
                if ranks then
                    local target = top or R.d.spells[GROUND].spell_id
                    want[button] = ranks[target]
                elseif not top or (R.bar_ids or {})[button] == top then want[button] = true end
                if name == GROUND and want[button] then
                    ground = "matched"
                    if type(want[button]) == "string" then
                        if modifier and modifier ~= want[button] then conflict = true end
                        modifier = want[button]
                        local blocked = R.blockedKeys and R.blockedKeys[button]
                        if blocked and blocked[modifier] then R.blockedKey = blocked[modifier] end
                    end
                end
            end
        end
    end
    if ground then
        R.groundMatch = ground
        note("ground_button", ground)
        if ground == "rank missing" and R.groundID then
            if R.groundID == R.d.spells[GROUND].spell_id then
                for _, ranks in pairs(R.groundModifiers or {}) do
                    if ranks and ranks.normal and not ranks[R.groundID] then
                        R.groundHelp = "End the macro with Consecration (omit the rank)"
                        break
                    end
                end
            elseif R.groundRank then
                R.groundHelp = "No button matched Consecration Rank " .. R.groundRank
            end
        end
    end
    for button, g in pairs(R.glows) do
        if not want[button] then hideGlow(g) end
    end
    for button, key in pairs(want) do
        showGlow(button, key)
        local ranks = R.groundModifiers and R.groundModifiers[button]
        if ranks then
            local plain = ranks.normal and not ranks[R.d.spells[GROUND].spell_id] and ("rank " .. ranks.normal) or "full"
            note("ground_macro", key == true and plain or key)
        end
    end
    -- A single panel hint cannot describe two macros with opposite key assignments.
    if not conflict then return modifier end
end
R.glows, R.slots = {}, {}

-- What the highlight can read on the bars, said in chat and saved in FPLRotationDB.button_check.
function R.checkButtons(say, key)
    local out = {}
    local function add(line) table.insert(out, line); say(line) end
    add("GetActionInfo: " .. type(GetActionInfo) .. ", GetMacroSpell: " .. type(GetMacroSpell)
        .. ", C_ActionBar: " .. type(C_ActionBar))
    local found = 0
    for _, prefix in ipairs(BARS) do
        local n, slots, sample = 0, 0, nil
        for i = 1, (COUNT[prefix] or 12) do
            local button = _G[prefix .. i]
            if type(button) == "table" then
                n = n + 1
                local slot, from = slotOf(button)
                if plainNumber(slot) then
                    slots = slots + 1
                    if not sample then
                        local ok, kind, id, subtype = pcall(GetActionInfo, slot)
                        sample = string.format("%s%d slot %d (%s): %s %s %s -> %s", prefix, i, slot, from,
                            ok and "ok" or "error", secret(kind) and "secret" or tostring(kind),
                            secret(id) and "secret" or tostring(id), tostring(slotSpell(slot)))
                        if ok and not secret(kind) and kind == "macro" then
                            local _, _, macro = slotSpell(slot)
                            local ranks = macro and R.d and R.d.spells[GROUND] and groundModifiers(macro)
                            sample = sample .. " (" .. (plainString(subtype) and subtype or "macro")
                                .. ", index " .. tostring(macro or "unknown") .. (ranks and ", ranks found)" or ")")
                        end
                    end
                elseif not sample then
                    sample = prefix .. i .. ": slot " .. (from or "unavailable")
                end
            end
        end
        if n > 0 then
            found = found + n
            add(string.format("%s: %d buttons, %d with a slot. %s", prefix, n, slots, sample or ""))
        end
    end
    if found == 0 then add("No known action bar buttons found.") end
    R.bars_changed, R.bar_time = true, nil
    local visible, other = 0, {}
    for _, button in ipairs(candidates()) do
        if visibleButton(button) and slotOf(button) then
            visible = visible + 1
            local ok, name = pcall(button.GetName, button)
            local prefix = ok and plainString(name) and name:gsub("%d+$", "") or "unnamed"
            other[prefix] = (other[prefix] or 0) + 1
        end
    end
    local kinds = {}
    for prefix, n in pairs(other) do table.insert(kinds, prefix .. " x" .. n) end
    table.sort(kinds)
    add(string.format("EnumerateFrames: %s. Shown buttons with a slot: %d (%s)", type(EnumerateFrames), visible,
        table.concat(kinds, ", ")))
    local names = {}
    for name, list in pairs(buttonsByName()) do table.insert(names, name .. " x" .. #list) end
    table.sort(names)
    add("Spells on buttons: " .. (#names > 0 and table.concat(names, ", ") or "none"))
    for button, ranks in pairs(R.groundModifiers or {}) do
        if ranks then
            local slot = slotOf(button)
            local parts = { "normal rank " .. (ranks.normal or "highest") }
            for _, row in ipairs(R.d.ground_ranks or {}) do
                local key = ranks[row.spell_id]
                if type(key) == "string" then table.insert(parts, key .. " rank " .. row.rank) end
            end
            add("Consecration slot " .. tostring(slot or "?") .. "  " .. table.concat(parts, ", "))
            if not ranks[R.d.spells[GROUND].spell_id] then
                add("For full rank, end this macro with Consecration without a rank number.")
            end
        end
    end
    local shown = 0
    for _, g in pairs(R.glows) do if g:IsShown() then shown = shown + 1 end end
    add(string.format("Highlight: %s. Made: %d, shown: %d, setting: %s, frame shown: %s, last error: %s",
        R.glow_style or "none yet",
        (function() local c = 0; for _ in pairs(R.glows) do c = c + 1 end; return c end)(), shown,
        tostring(settings().buttons ~= false), tostring(frame and frame:IsShown() or false), R.glow_error or "none"))
    if key and key ~= "" then
        key = key:upper()
        if not key:match("^[A-Z0-9]+$") or #key > 20 then
            add("Use a single key, for example /fpl rotation check 1")
        else
            local function read(combo, overrides)
                if type(GetBindingAction) ~= "function" then return end
                local ok, command = pcall(GetBindingAction, combo, overrides)
                if ok and plainString(command) then return command:gsub("|", "||") end
            end
            local function label(command)
                if not command then return "unavailable" end
                if command == "" then return "unbound" end
                return command:gsub("^ACTIONPAGE(%d+)$", "Action Page %1")
                              :gsub("^BONUSACTIONBUTTON(%d+)$", "Pet Action Button %1")
            end
            local base
            for _, prefix in ipairs({ "", "SHIFT-", "CTRL-" }) do
                local combo = prefix .. key
                local active, saved = read(combo, true), read(combo, false)
                if prefix == "" then base = active end
                local line = combo .. " -> " .. label(active)
                if saved and saved ~= active then line = line .. " (configured " .. label(saved) .. ")" end
                if base and base ~= "" and active and active ~= "" and active ~= base then
                    line = line .. " uses a different action"
                end
                add(line)
            end
        end
    end
    local db = FPLRotationDB
    if type(db) == "table" then db.button_check = { time = time(), lines = out } end
end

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

-- The pull size's gear score profile, or nil. The table must be this character's at this level, and the profile
-- must be this pull size's: another encounter can favor a different blessing or aura.
local function scoreProfile(profile, forBuff)
    local scores = FPLGearScores
    if type(scores) ~= "table" or type(scores.profiles) ~= "table" then return nil end
    local guid, level = UnitGUID("player"), UnitLevel("player")
    if not plainString(guid) or not plainNumber(level) then return nil end
    if guid ~= scores.character_guid or level ~= scores.level then return nil end
    if scores.zone and call(forBuff and "aura_zone" or "prep_zone", GetInstanceInfo) ~= scores.zone then return nil end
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
    local guid = UnitGUID("player")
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

function R.bestAura(profile, auras, boss, attackers)
    local taken, mine, active = {}, nil, false
    for _, a in ipairs(auras) do
        if ALL_AURAS[a.name] then
            -- a lower rank of your own aura than the spellbook's counts as not running it
            local book = R.book and R.book[a.name]
            local lower = a.mine and book and a.spell_id and book.spell_id and a.spell_id ~= book.spell_id
            if a.mine then
                active = true
                mine = (not lower) and a.name or nil
            else taken[a.name] = true end
        end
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
function R.buffs(profile)
    local now = GetTime()
    if R.need and not R.retryAura and not R.auras_changed and R.need_profile == profile and R.need_scores == FPLGearScores
        and now - R.need_time < 5 then return R.need end
    local ok, need = pcall(R.checkBuffs, profile)
    if not ok then      -- a failed read: suggest nothing rather than keep the last suggestion
        R.need, R.aura, R.prep = nil, nil, nil
        return {}
    end
    R.auras_changed, R.need_profile, R.need_scores, R.need_time = nil, profile, FPLGearScores, now
    R.need = need
    return R.need
end

function R.checkBuffs(profile)
    R.blessing = nil
    local auras = myAuras()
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
    -- the prep list is for a dungeon or raid; elsewhere it isn't built
    local inside, kind
    if IsInInstance then inside, kind = IsInInstance() end
    if not secret(inside) and not secret(kind) and inside and (kind == "party" or kind == "raid") then
        local okP, prep = pcall(R.prepList, profile, auras)
        R.prep = okP and prep or nil
    else
        R.prep = nil
    end
    local need = {}
    local function have(name, mineOnly)
        for _, a in ipairs(auras) do
            if a.name == name and (a.mine or not mineOnly) then return a end
        end
    end
    if R.book["Righteous Fury"] then
        local rf = have("Righteous Fury", true)
        if not rf or (rf.left and rf.left < REFRESH_S) then table.insert(need, "Righteous Fury") end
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
local ELIXIRS = {
    { name = "Elixir of Holy Power", item = 21546, buff = 1310077, buff_name = "Holy Power", level = 40, sp = 40 },
    { name = "Greater Arcane Elixir", item = 13454, buff = 17539, level = 47, sp = 35 },
}
local FOODS = { { name = "Baked Salmon", item = 13935 }, { name = "Lobster Stew", item = 13933 } }
-- Well Fed, the buff both foods give. Any Well Fed counts (1249519 is another food's): a second food replaces it.
local FOOD = { buff = 1249520, name = "Well Fed", level = 45, sp = 28 }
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
local BUILT_IN_ITEMS = { [21546] = true, [13454] = true, [13935] = true, [13933] = true, [252462] = true }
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
                    if not plainNumber(id) or (PREP_ITEMS[id] and not plainNumber(info.stackCount)) then
                        complete = false
                    elseif PREP_ITEMS[id] then
                        local f = found[id] or { count = 0 }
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

-- The PC's consumable groups, one line for each group with none of its buffs up: the most valuable of its items
-- in the bags, or with none of them there the item the PC's buying order names (g.buy), with count 0. One of a
-- group is up at a time, so a lower one that is up is left alone. Items above the player's level are left out.
-- value is the PC's, in Stamina equivalents on its general score.
local function advisedPrep(groups, level, has, fed, bags, out)
    for _, g in ipairs(groups) do
        if type(g) == "table" and type(g.items) == "table" then
            local up = g.kind == "food" and fed
            if g.kind == "weapon" then
                -- An oil is a temporary enchant on the main hand, not a buff. A failed or hidden read names no oil.
                up = true
                if type(GetWeaponEnchantInfo) == "function" then
                    local ok, oiled = pcall(GetWeaponEnchantInfo)
                    if ok and not secret(oiled) then up = oiled and true or false end
                end
            end
            local best, buy
            for _, e in ipairs(g.items) do
                if type(e) == "table" and type(e.item) == "number" and type(e.name) == "string" then
                    if e.buff and has[e.buff] then up = true end
                    if type(e.level) == "number" and level >= e.level then
                        local count, icon = bagCount(bags, e.item)
                        local value = type(e.value) == "number" and e.value or nil
                        if (count or 0) > 0 and (not best or (value or 0) > (best.value or 0)) then
                            best = { kind = g.kind, name = e.name, icon = icon, count = count, value = value }
                        end
                        if e.item == g.buy then
                            buy = { kind = g.kind, name = e.name, icon = icon, count = 0, value = value }
                        end
                    end
                end
            end
            if not up and (best or buy) then table.insert(out, best or buy) end
        end
    end
end

-- What is missing for the next pull: { kind, name, icon, count, slot, slot_name, value, known }, what the bags
-- hold first, then best value first. The consumables are the PC's groups when its advice table is installed, and
-- the built-in elixirs and food otherwise. A built-in value is in Stamina equivalents with the pull size's weights
-- (nil without them). A kit's value is net of the enchant it replaces, from the PC's table when the enchant is
-- still the one it saw (nil otherwise).
function R.prepList(profile, auras)
    if R.savedSettings().prep == false then return nil end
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
        if a.name == FOOD.name or a.spell_id == 1249519 then fed = true end
    end
    -- the bag pass is kept until a bag event, when the client sends them (BAG_UPDATE_DELAYED, seen on Forever)
    -- a pass with a failed read is used once and not kept
    local bags, complete = R.bag_events and R.bags, true
    if not bags then bags, complete = bagScan() end
    if R.bag_events and complete then R.bags = bags end
    local out = {}
    local a = advice()
    local groups = a and type(a.consumables) == "table" and a.consumables or nil
    if groups then
        advisedPrep(groups, level, has, fed or has[FOOD.buff], bags, out)
    else
        for _, e in ipairs(ELIXIRS) do
            if level >= e.level and not has[e.buff] and not has[e.buff_name or e.name] then
                local count, icon = bagCount(bags, e.item)
                table.insert(out, { kind = "elixir", name = e.name, icon = icon, count = count or 0,
                    value = sp and e.sp * sp })
            end
        end
        if level >= FOOD.level and not has[FOOD.buff] and not fed then
            local best
            for _, f in ipairs(FOODS) do
                local count, icon = bagCount(bags, f.item)
                if not best or (count or 0) > best.count then
                    best = { kind = "food", name = f.name, icon = icon, count = count or 0, value = sp and FOOD.sp * sp }
                end
            end
            table.insert(out, best)
        end
    end
    if level >= KIT.level then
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
                table.insert(out, { kind = "kit", name = KIT.name, icon = icon, count = count or 0, slot = slot,
                    slot_name = slotName(slot), value = value, known = known })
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
    return #out > 0 and out or nil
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

-- Display ------------------------------------------------------------------------------------------------

local LINES = 11

-- The display's top-left corner stays where it was put: the panel's height changes with the list, and a
-- scale change would move a frame anchored by its offsets (they are in the frame's own scale). The saved
-- point is that corner in UIParent's bottom-left coordinates, at the frame's scale `scale`.
local function pin(f, scale)
    local left, top = f:GetLeft(), f:GetTop()
    if type(left) ~= "number" or type(top) ~= "number" then return end
    local k = (f:GetScale() or 1) / (scale or f:GetScale() or 1)
    left, top = left * k, top * k
    if scale then f:SetScale(scale) end
    f:ClearAllPoints()
    f:SetPoint("TOPLEFT", UIParent, "BOTTOMLEFT", left, top)
    settings().point = { "TOPLEFT", "BOTTOMLEFT", left, top }
end

-- The saved position, or the starting place right of and below the screen's centre.
function R.place(f)
    local p = settings().point
    f:ClearAllPoints()
    if type(p) == "table" and type(p[1]) == "string" and type(p[3]) == "number" and type(p[4]) == "number" then
        f:SetPoint(p[1], UIParent, p[2] or p[1], p[3], p[4])
    else
        f:SetPoint("CENTER", UIParent, "CENTER", 300, -120)
    end
end

local function build()
    if frame then return frame end
    local s = settings()
    frame = CreateFrame("Frame", "FPLRotationFrame", UIParent)
    frame:SetSize(300, 40 + 14 * LINES)
    local bg = frame:CreateTexture(nil, "BACKGROUND")
    bg:SetAllPoints(frame)
    bg:SetColorTexture(0, 0, 0, 0.45)
    R.place(frame)
    frame:SetMovable(true)
    frame:EnableMouse(true)
    frame:SetClampedToScreen(true)
    frame:RegisterForDrag("LeftButton")
    frame:SetScript("OnDragStart", function(f) if not InCombatLockdown() and not settings().locked then f:StartMoving() end end)
    frame:SetScript("OnDragStop", function(f)
        f:StopMovingOrSizing()
        pin(f)
    end)
    title = frame:CreateFontString(nil, "OVERLAY", "GameFontNormal")
    title:SetPoint("TOPLEFT", frame, "TOPLEFT", 6, -4)
    title:SetJustifyH("LEFT")
    nextText = frame:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
    nextText:SetPoint("TOPLEFT", frame, "TOPLEFT", 6, -18)
    nextText:SetJustifyH("LEFT")
    lines = {}
    for i = 1, LINES do
        local fs = frame:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
        fs:SetPoint("TOPLEFT", frame, "TOPLEFT", 6, -26 - 14 * i)
        fs:SetJustifyH("LEFT")
        lines[i] = fs
    end
    R.ui = { frame = frame, title = title, next = nextText, lines = lines }
    for _, fs in ipairs({ title, nextText, unpack(lines) }) do
        local set, last = fs.SetText, nil
        fs.SetText = function(self, text)
            if text ~= last then last = text; set(self, text) end
        end
    end
    frame:SetScale(tonumber(s.scale) or 1)
    -- The styled view (RotationFrame.lua) draws on this frame; the plain text above is its fallback.
    if type(FPLRotationView) == "table" then
        local ok, err = pcall(FPLRotationView.attach, frame, { bg = bg, title = title, next = nextText, lines = lines })
        if ok then R.view = FPLRotationView
        else
            R.view_error = tostring(err)
            pcall(FPLRotationView.detach)        -- hide whatever attach made before it raised
        end
    end
    local elapsed = 0
    frame:SetScript("OnUpdate", function(_, dt)
        elapsed = elapsed + (dt or 0)
        if elapsed < (R.pull and 0.1 or 1) and not R.dirty then return end
        elapsed, R.dirty = 0, false
        local ok, err = pcall(R.refresh)
        if not ok then R.fail(err) end
    end)
    return frame
end

-- Hands the state to the styled view; after an error in it the plain text comes back.
-- The aura the PC tables pick (R.aura, from R.bestAura), as plain strings for the panel's change check.
local function auraName(a) return type(a) == "table" and type(a.name) == "string" and a.name or nil end
local function auraRunning(a) return type(a) == "table" and type(a.running) == "string" and a.running or nil end

local STATE, EMPTY = {}, { empty = true }

local function draw(state)
    if not R.view then return end
    local ok, err = pcall(R.view.render, state)
    if not ok then
        R.view_error = tostring(err)
        pcall(R.view.detach)
        R.view = nil
        R.dirty = true                           -- the next refresh fills the plain text lines
    end
end

-- Out of combat with no enemy targeted the display fades to 60% (setting "fade", on unless turned off).
local function fade(s)
    local faded = s.fade ~= false and not R.pull and not hasTarget()
    local alpha = faded and 0.6 or 1
    if R.alpha ~= alpha then
        R.alpha = alpha
        frame:SetAlpha(alpha)
    end
end

-- The current and peak attacker counts and boss flag, at most every half second. The event frame's OnUpdate calls
-- it too, so it goes on while the display is hidden.
function R.sample()
    local now = GetTime()
    if R.pull and data() and now - (R.engaged_time or 0) >= 0.5 then
        if hasTarget() then
            R.lifetime(now)
            R.pressure(now)
        else
            scoreDeath(R.pull, now, targetGUID())
            R.pull.sealSample, R.pull.group, R.pull.forecast = nil, nil, nil
        end
        R.engaged_time = now
        local n = engaged()
        local p = R.pull
        p.attackers = n
        if n and n > 0 then
            p.peak = math.max(n, p.peak or 0)
            p.lastCount, p.lastUncertain = n, p.uncertain
            -- Wait for a fresh count after the boss unit leaves. A fight ending
            -- with no remaining attackers keeps its original encounter recap.
            if p.bossEnded and now - p.bossEnded >= .5 and not p.bossProfile then
                p.bossProfile = p.named or "Single boss"
                R.dirty = true
            end
        end
        if not p.boss and isBoss() then p.boss = true end
        if p.opening and n and n > 0 then
            local profile, why = R.profile(data())
            if (why == "auto" or why == "boss") and profile.label ~= p.opening and n > (p.initialCount or 0) then
                p.expanded = true
                if not p.accuracy.revised and profile.seconds and not p.uncertain then
                    local elapsed = now - p.began
                    local estimate = profile.seconds * (p.level == data().level and profile.timing or 1)
                    if estimate > elapsed then
                        p.accuracy.revised = { predicted = estimate, at = elapsed, profile = profile.label }
                    end
                end
            end
        end
    end
end

-- Hidden aura fields cannot confirm the switch. A successful cast of the learned rank can.
function R.auraCast(id)
    for name in pairs(ALL_AURAS) do
        if R.book and R.book[name] and R.book[name].spell_id == id then
            local updated = {}
            for _, a in ipairs(R.lastAuras or {}) do
                if not a.mine then updated[#updated + 1] = a end
            end
            updated[#updated + 1] = { name = name, spell_id = id, mine = true }
            R.lastAuras, R.auras_changed, R.dirty = updated, true, true
            R.lastAuraTime = GetTime()
            if R.aura then R.aura.running = name end
            return true
        end
    end
end

local function combatAura(profile, why)
    local p = R.pull
    local count, boss
    if why == "auto" and not p.uncertain and p.attackers and p.attackers > 1 then
        if p.bossProfile then
            count = p.attackers
        elseif not p.bossEnded and (p.named or not p.boss) then
            count, boss = p.attackers, p.named
        end
    end
    local changed = p.auraBoss ~= boss or p.auraCount ~= count
    if changed or p.auraProfile ~= profile or R.auras_changed or GetTime() >= (p.nextAura or 0) then
        local previous = p.auraProfile or R.need_profile
        if changed or (previous and previous.label ~= profile.label) then R.aura = nil end
        p.auraBoss, p.auraCount = boss, count
        p.auraProfile, p.nextAura, R.auras_changed = profile, GetTime() + 2, false
        local ok, auras = pcall(myAuras, true)
        if ok and auras then
            R.lastAuras = auras
            note("combat_aura", "plain")
        else
            note("combat_aura", "hidden")
            R.lastAuras = stanceAuras(R.lastAuras) or R.lastAuras
        end
        if R.lastAuras then
            local success = pcall(R.bestAura, profile, R.lastAuras, boss, count)
            if not success then note("combat_aura", "error") end
        end
    end
    if R.aura and R.aura.name ~= R.aura.running then return R.aura.name end
end

local function opener(profile, d, now)
    R.kept = nil
    if profile.kind ~= "boss" or profile.generic then return end
    local name = profile.opening and profile.opening.seal or profile.priority[1]
    if not SEALS[name] or not d.spells[name] then return end
    local ok, buffs = pcall(myAuras, true)
    if ok and buffs then
        local seen
        for _, buff in ipairs(buffs) do
            if buff.mine and SEALS[buff.name] then
                if buff.left and buff.left > 0 then
                    R.casts.seal_name, R.casts.seal = buff.name, now + buff.left
                    seen = true
                elseif not buff.left and R.casts.seal_name == buff.name and R.casts.seal and R.casts.seal > now then
                    -- A hidden expiration confirms the seal is present but cannot extend its timer.
                    seen = true
                end
            end
        end
        if not seen and R.casts.observedSeal then
            R.casts.seal_name, R.casts.seal = nil, nil
            R.prepared, R.openedFury = nil, nil
        end
        R.casts.observedSeal = seen
    end
    local mana = call("opener_mana", UnitPower, "player", 0)
    local points = profile.opening and profile.opening.by_mana
    local active = R.casts.seal and R.casts.seal > now + 1.5 and R.casts.seal_name
    if points and active == FURY then
        name, points = FURY, profile.opening.with_fury
    elseif points and active == CRUSADER and d.spells[active] then
        name, points = active, nil
    end
    if points and plainNumber(mana) then
        local cap = call("opener_cap", UnitPowerMax, "player", 0)
        if plainNumber(cap) and cap > 0 then
            local pct = math.min(100, 100 * mana / cap)
            local lo, hi = points[math.floor(pct / 5) * 5], points[math.ceil(pct / 5) * 5]
            local choice = lo and lo == hi and lo or FURY
            if d.spells[choice] then name = choice end
        end
    end
    if active and (active == R.prepared or (active == FURY and R.openedFury)) and d.spells[active] then
        name = active
    elseif points and plainNumber(mana) then
        local cheapest
        for _, judge in ipairs({ JUDGE, SWIFT }) do
            local j = d.spells[judge]
            if j and j.cost and not onCooldown(judge, j, now) and usable(j) ~= false then
                cheapest = math.min(cheapest or j.cost, j.cost)
            end
        end
        local other = name == FURY and CRUSADER or FURY
        local alternative = d.spells[other]
        if cheapest and active ~= name and d.spells[name].cost and d.spells[name].cost + cheapest > mana
            and alternative and alternative.cost and (active == other and 0 or alternative.cost) + cheapest <= mana
            and (active == other or usable(alternative) ~= false) then name = other end
    end
    local ready = active == name
    -- The first Judgement can arrive before PLAYER_REGEN_DISABLED.
    if ready and name ~= FURY and judgedSeal(now) == name then return nil, "Judgement already active" end
    local cost = ready and 0 or d.spells[name].cost
    if plainNumber(mana) and cost and mana < cost then return nil, "Wait for mana to seal" end
    local short, available
    for _, judge in ipairs({ JUDGE, SWIFT }) do
        local rule = d.spells[judge]
        if rule and not onCooldown(judge, rule, now) then
            local can, low = usable(rule)
            if low or (plainNumber(mana) and mana < (cost or 0) + (rule.cost or 0)) then
                short = true
            elseif can ~= false then
                if ready then
                    R.kept = name
                    return judge, "On pull with " .. name
                end
                available = true
            end
        end
    end
    if short and not available then return nil, "Wait for mana to Judge" end
    if ready then
        return nil, "Seal ready, waiting for Judgement"
    end
    local can, low = usable(d.spells[name])
    if low then return nil, "Wait for mana to seal" end
    if can == false or onCooldown(name, d.spells[name], now) then return nil, "Waiting for " .. name end
    R.openerChoice = name
    return name, "Before pull, then Judgement"
end

-- Keep only the closest simulated opening percentage. It is never a current mana reading.
local function openingBand(power, cap)
    if plainNumber(power) and plainNumber(cap) and cap > 0 and power >= 0 and power <= cap then
        return math.max(1, math.floor(4 * power / cap + .5)) * 25
    end
end

function R.refresh()
    local d = data()
    if not frame then return end
    local s = settings()
    fade(s)
    if not d then
        title:SetText("FPL rotation")
        nextText:SetText("No rotation data installed")
        for i = 1, LINES do lines[i]:SetText("") end
        if R.view then
            EMPTY.width = tonumber(s.width)
            draw(EMPTY)
        end
        return
    end
    if not R.pull and d.openingPlans then
        local band = openingBand(call("before_power", UnitPower, "player", 0),
                                 call("before_cap", UnitPowerMax, "player", 0))
        R.beforeMana = band and { at = GetTime(), band = band } or nil
    end
    R.sample()
    local profile, why = R.profile(d, s)
    -- The plain text lines are the fallback for the styled panel: with the panel up, skip formatting them.
    local plain = not R.view
    if plain then
        local label = profile.label
        if profile.kind == "boss" and not profile.generic then label = "Boss (" .. profile.label .. ")" end
        if why == "inferred" then label = "Single trash, count unknown" end
        if why == "default" then
            label = "Count unknown"
        end
        title:SetText("FPL rotation: " .. label)
    end
    local pick, opening
    local casting
    -- The priority, paired cast and countdown share one reading per spell this refresh.
    R.cooldowns = {}
    if R.pull or why == "target" then
        casting = call("casting", UnitCastingInfo, "player") or call("channel", UnitChannelInfo, "player")
        if not plainString(casting) then casting = nil end
    end
    if why == "target" then pick, opening = opener(profile, d, GetTime()) end
    if casting then
        pick, opening, R.pair = nil, nil, nil
        if plain then nextText:SetText("Casting " .. casting) end
    elseif opening then
        if plain then nextText:SetText((pick and pick .. "  " or "") .. opening) end
    elseif R.lost then
        if plain then nextText:SetText("Next: casts hidden in combat, follow the list") end
    else
        pick = R.pick(profile, d, GetTime())
        profile = R.active or profile
        if plain then nextText:SetText("Next: " .. (pick or "melee") ..
            (pick == GROUND and R.groundRank and " (Rank " .. R.groundRank .. ")" or "") ..
            (R.pull and R.pair and (" + " .. R.pair .. (R.pair == GROUND and R.groundRank
                and " (Rank " .. R.groundRank .. ")" or "")) or "") ..
            (R.mode and "  " .. R.mode or "") .. (R.left and "  ~" .. math.ceil(R.left) .. "s left" or "")) end
        if pick and R.pull and pick ~= R.pull.last_pick then
            R.pull.picks, R.pull.last_pick = R.pull.picks + 1, pick
        end
    end
    local i = 0
    if plain then
        for n, name in ipairs(profile.priority) do
            i = i + 1
            if i > LINES then break end
            local color = name == pick and "|cff40ff60" or "|cffd0d0d0"
            lines[i]:SetText(string.format("%s%d. %s|r |cff909090%s|r", color, n, name, WHEN[name] or ""))
        end
        if profile.reserve_shield and i < LINES then
            i = i + 1
            lines[i]:SetText("|cff909090Keep enough mana for Holy Shield.|r")
        end
        if profile.lower_ranks and #profile.lower_ranks > 0 and i < LINES then
            i = i + 1
            lines[i]:SetText("|cff909090Low mana: use a lower Consecration rank.|r")
        end
    end
    -- Aura changes can be made during a pull. Other self-buffs and opening seals are for before combat.
    local glowing, buffs = { pick }
    if R.pull then
        R.prep = nil
        if pick and R.pair and not R.lost then glowing[#glowing + 1] = R.pair end
        local switch = combatAura(profile, why)
        if switch then glowing[#glowing + 1] = switch end
        -- Righteous Fury or a blessing that was due when the pull began stays due until it is cast.
        for _, name in ipairs(R.rebuff or {}) do glowing[#glowing + 1] = name end
    end     -- consumables and kits are for before the pull
    if not R.pull then
        local okB, need = pcall(R.buffs, profile)
        buffs = okB and need or {}
        glowing = buffs
        if okB then
            R.rebuff = R.rebuff or {}
            for i = #R.rebuff, 1, -1 do R.rebuff[i] = nil end
            for _, name in ipairs(buffs) do
                if name == "Righteous Fury" or name:find("^Blessing of ") then R.rebuff[#R.rebuff + 1] = name end
            end
        end
        if not okB then R.glow_error = tostring(need) end
        -- With a living enemy targeted, the next ability glows beside the missing self-buffs.
        if pick and (opening or hasTarget()) then
            glowing = { pick }
            for _, buff in ipairs(buffs) do glowing[#glowing + 1] = buff end
        end
        if plain and not casting and not opening and #buffs > 0 then nextText:SetText("Before the pull: " .. table.concat(buffs, ", ")) end
    end
    local ok, hint = pcall(R.glow, glowing)
    if not ok then R.glow_error = tostring(hint) end
    if R.pull then
        local p = R.pull
        if pick and R.pair and not R.lost and frame:IsShown() then
            local pairHint = p.pairHint or {}
            pairHint.pick, pairHint.pair, pairHint.profile, pairHint.time = pick, R.pair, profile.label, GetTime()
            p.pairHint = pairHint
        else
            p.pairHint = nil
        end
        if pick and (pick == GROUND or R.pair == GROUND) and R.groundID and not R.lost and frame:IsShown() then
            local sample = p.groundHint or {}
            sample.time, sample.id = p.pairHint and p.pairHint.time or GetTime(), R.groundID
            sample.key, sample.button = ok and hint or nil, ok and (R.groundMatch or "off") or "error"
            p.groundHint = sample
        else
            p.groundHint = nil
        end
    end
    -- The next planned talent while a point is unspent, out of combat, unless the setting is off.
    local talent
    if not R.pull and s.talents ~= false then
        local okT, name = pcall(R.talentHint)
        talent = okT and name or nil
    end
    if plain then
        if #d.new > 0 and i < LINES then
            i = i + 1
            local names = table.concat(d.new, ", ", 1, math.min(#d.new, 3)) .. (#d.new > 3 and ", ..." or "")
            lines[i]:SetText("|cffffd060New, not ranked yet: " .. names .. "|r")
        end
        if talent and i < LINES then
            i = i + 1
            lines[i]:SetText("|cffffd060Talent point: " .. talent .. "|r")
        end
        for k = i + 1, LINES do lines[k]:SetText("") end
    end
    if not R.view then R.cooldowns = nil; return end
    -- One state table, filled in place: the panel compares it with its own copy of the last one.
    local st = STATE
    st.groundRank = (pick == GROUND or (pick and R.pair == GROUND)) and R.groundRank or nil
    st.groundKey = ok and st.groundRank and hint or nil
    st.blockedKey = st.groundKey and R.blockedKey or nil
    st.groundHelp = ok and (pick == GROUND or (pick and R.pair == GROUND)) and R.groundHelp or nil
    st.left = R.pull and R.left and math.ceil(R.left) or nil
    st.mode = R.pull and R.mode or nil
    st.advisor, st.budget, st.lead, st.preview, st.timers = nil, nil, nil, nil, nil
    if R.pull and R.objective and not R.lost and not casting then
        local reason = R.reason or R.mode or (pick == WISDOM and "Recover mana")
            or (pick == CRUSADER and "Increase Holy damage")
            or ({speed="Damage priority", sustain="Save mana for next pull", survival="Damage prevention",
                threat="Threat priority"})[R.objective]
        st.advisor = objectives[R.objective] .. "   " .. reason
        if R.history then st.advisor = st.advisor .. " (" .. R.history .. " kills)" end
        st.budget, st.lead, st.preview = R.budget, R.lead, R.preview
        local now, timers = GetTime(), {}
        for _, name in ipairs(profile.priority) do
            local rule = d.spells[name]
            if rule then
                local cooling, wait = onCooldown(name, rule, now)
                if cooling then timers[#timers + 1] = name .. "=" .. math.ceil(wait) end
            end
        end
        if #timers > 0 then st.timers = table.concat(timers, "|") end
    end
    -- Why this list: what set the pull size, then the objective and its cause.
    st.because, st.taunt = nil, nil
    st.rebuff = R.pull and R.rebuff and #R.rebuff > 0 and table.concat(R.rebuff, ", ") or nil
    if R.pull and not R.lost then
        local source = why == "chosen" and "Pull size chosen" or why == "boss" and "Boss"
            or why == "auto" and st.count and (st.count == 1 and "1 attacker" or st.count .. " attackers")
            or "Count unknown"
        st.because = source .. (R.objective and ("   " .. objectives[R.objective] .. ": " .. (R.cause or "chosen")) or "")
        local p = R.pull
        if p.loose then
            local now = GetTime()
            local ready
            for _, name in ipairs({ JUDGE, SWIFT }) do
                local rule = d.spells[name]
                if rule and not onCooldown(name, rule, now) then ready = ready or name end
            end
            local fury = R.casts.seal and R.casts.seal > now and R.casts.seal_name == FURY
            st.taunt = "Not on you: " .. (p.looseName or (p.loose == 1 and "1 enemy" or p.loose .. " enemies"))
                .. (ready and fury and ("   Target it, " .. ready) or ready and "   Target it, Seal of Fury, " .. ready
                    or "   Judgement on cooldown")
        end
    end
    R.cooldowns = nil
    st.pair, st.opening, st.casting = R.pull and not R.lost and R.pair or nil, opening, casting
    st.profile, st.why, st.pick, st.lost, st.buffs = profile, why, pick, R.lost, not R.pull and not opening and buffs or nil
    -- The badge shows the count only in auto mode, so only then is it part of the state.
    local pull = why == "auto" and (R.pull or R.last)
    st.count = pull and pull.attackers or nil
    st.uncertain = pull and pull.uncertain or nil
    st.spells, st.new, st.when, st.compact, st.rows = d.spells, d.new, WHEN, s.compact == true, tonumber(s.rows) or 8
    st.width, st.eui, st.aura, st.aura_running = tonumber(s.width), s.eui == true,
        auraName(R.aura), auraRunning(R.aura)
    -- Consumables and kits that are missing (R.prep, filled out of combat by the data side), shown out of combat
    -- and in an instance, unless the setting is off.
    local prep = not R.pull and s.prep ~= false and type(R.prep) == "table" and #R.prep > 0 and R.prep or nil
    if prep then                    -- a dungeon or raid; not a battleground or arena
        local inside, kind
        if IsInInstance then inside, kind = IsInInstance() end
        if secret(inside) or secret(kind) or not inside or (kind ~= "party" and kind ~= "raid") then prep = nil end
    end
    st.prep = prep
    st.talent = talent
    draw(st)
end

function R.show(on)
    local s = settings()
    s.shown = on
    if not on and R.pull then
        R.pull.groundHint, R.pull.pairHint, R.pull.pairPending, R.pull.holdHint = nil, nil, nil, nil
    end
    if on then build():Show(); R.dirty = true elseif frame then frame:Hide(); pcall(R.glow, nil) end
end

-- Pulls --------------------------------------------------------------------------------------------------

-- An error stops the hint until the next pull; the first one is saved with the pull.
function R.fail(err)
    R.error, R.lost = tostring(err), true
    if R.pull and not R.pull.error then R.pull.error = R.error:sub(1, 200) end
end

-- API tests ------------------------------------------------------------------------------------------------

-- Untested client APIs, tried with no arguments: every Get, Is, Has or Can function of C_DamageMeter and
-- C_AssistedCombat (never one that changes anything, such as a Reset). Each result is "missing", "error: ...",
-- "nil", or its type with "secret" when hidden; a table lists its plain and secret fields.
local PROBED = { "C_DamageMeter", "C_AssistedCombat" }

local function describe(v)
    if secret(v) then return "secret" end
    if type(v) ~= "table" then return type(v) .. (type(v) ~= "function" and (" " .. tostring(v):sub(1, 40)) or "") end
    local plain, hidden, keys = 0, 0, {}
    for k, x in pairs(v) do
        if secret(x) then hidden = hidden + 1 else plain = plain + 1 end
        if #keys < 6 then table.insert(keys, tostring(k)) end
    end
    return string.format("table: %d plain, %d secret (%s)", plain, hidden, table.concat(keys, ","))
end

function R.probeApis()
    local out = {}
    for _, lib in ipairs(PROBED) do
        local t = _G[lib]
        if type(t) ~= "table" then
            out[lib] = "missing"
        else
            local names = {}
            for name, fn in pairs(t) do
                if type(fn) == "function" and (name:match("^Get") or name:match("^Is") or name:match("^Has")
                    or name:match("^Can")) then table.insert(names, name) end
            end
            table.sort(names)
            local res = {}
            for _, name in ipairs(names) do
                local ok, a = pcall(t[name])
                res[name] = ok and (a == nil and "nil" or describe(a)) or ("error: " .. tostring(a):sub(1, 80))
            end
            out[lib] = res
        end
    end
    -- The damage meter's session getters need a session type and a meter type: try each pair the client's enums
    -- name, and look one level into the first source of each result.
    local dm, enums = _G.C_DamageMeter, _G.Enum
    if type(dm) == "table" and type(dm.GetCombatSessionFromType) == "function" and type(enums) == "table"
        and type(enums.DamageMeterSessionType) == "table" and type(enums.DamageMeterType) == "table" then
        local sessions = {}
        for sname, st in pairs(enums.DamageMeterSessionType) do
            for mname, mt in pairs(enums.DamageMeterType) do
                local ok, session = pcall(dm.GetCombatSessionFromType, st, mt)
                local text = ok and (session == nil and "nil" or describe(session)) or ("error: " .. tostring(session):sub(1, 60))
                if ok and type(session) == "table" and not secret(session) then
                    for k, v in pairs(session) do
                        if type(v) == "table" and not secret(v) and type(v[1]) == "table" then
                            text = text .. "; " .. k .. "[1]: " .. describe(v[1])
                        end
                    end
                end
                sessions[sname .. "/" .. mname] = text
            end
        end
        out.C_DamageMeter_sessions = sessions
    end
    return { time = time(), combat = R.pull ~= nil, instance = instanceKind(), results = out }
end

-- "party", "raid" and so on, or "none". IsInInstance can be secret in combat: then the last plain answer.
local lastKind = "none"
function instanceKind()
    local ok, inside, kind = pcall(IsInInstance)
    if not ok or secret(inside) or secret(kind) then return lastKind end
    lastKind = inside and type(kind) == "string" and kind or "none"
    return lastKind
end

-- Saved in FPLRotationDB.api_tests: the last out of combat and the last in combat, inside and outside instances.
function R.saveProbe(say)
    local _, db = settings()
    local ok, result = pcall(R.probeApis)
    if not ok then result = { time = time(), error = tostring(result) } end
    db.api_tests = type(db.api_tests) == "table" and db.api_tests or {}
    local key = (result.combat and "combat" or "idle") .. "_" .. (result.instance == "none" and "world" or "instance")
    db.api_tests[key] = result
    if say then
        for lib, res in pairs(result.results or {}) do
            if type(res) ~= "table" then say(lib .. ": " .. res)
            else
                for name, v in pairs(res) do say(lib .. "." .. name .. ": " .. v) end
            end
        end
        say("Saved as " .. key .. ". /reload to write it to disk.")
    end
end

function R.startPull()
    R.lost = false
    R.left, R.mode = nil, nil
    local kind = instanceKind()
    R.prep = nil                    -- consumables and kits are for before the pull, panel shown or not
    R.pull = { start = time(), began = GetTime(), reads = {}, casts = 0, picks = 0, boss = R.encounter and true, encounter = R.encounter,
        instance = kind ~= "none" and kind or nil, accuracy = {} }
    if C_Timer and C_Timer.After then C_Timer.After(3, function() if R.pull then R.saveProbe() end end) end
    R.encounter = nil
    if R.sampling then R.sampling(true) end
    if data() then
        seedPlates()
        R.engaged_time = GetTime()
        local n = engaged()
        R.pull.attackers, R.pull.peak = n, n
        if n and n > 0 then R.pull.lastCount, R.pull.lastUncertain = n, R.pull.uncertain end
        R.pull.boss = R.pull.boss or isBoss() or nil     -- ENCOUNTER_START before the pull counts
        local d = data()
        local profile, why = R.profile(d)
        local zone = call("forecast_zone", GetInstanceInfo)
        local power, cap
        if d.from_pc and plainString(zone) and d.zone == zone then
            power = call("forecast_power", UnitPower, "player", 0)
            cap = call("forecast_cap", UnitPowerMax, "player", 0)
            if d.openingPlans then
                local band = openingBand(power, cap)
                local recent = R.beforeMana and GetTime() - R.beforeMana.at <= 1.25
                R.pull.openingBand = band or (recent and R.beforeMana.band) or nil
                note("opening_mana", band and "live" or recent and "prepull" or "unknown")
            end
        end
        R.beforeMana = nil
        if d.from_pc and plainString(zone) and d.zone == zone and profile.seconds
            and (why == "auto" or (why == "boss" and not profile.generic)) then
            local p = R.pull
            local level = call("forecast_level", UnitLevel, "player")
            p.level = plainNumber(level) and level or nil
            p.zone, p.opening, p.initialCount, p.partial = zone, profile.label, n, p.uncertain
            local factor = p.level == d.level and not p.partial and profile.timing or 1
            p.forecastSeconds = profile.seconds * factor
            p.accuracy.duration = { predicted = p.forecastSeconds, raw = profile.seconds, spend = profile.spend }
            if plainNumber(power) and plainNumber(cap) and cap > 0 and profile.spend then
                R.pull.accuracy.mana = { predicted = math.min(cap, math.max(0, power - profile.spend)) }
            end
        end
    end
end

function R.endPull()
    local p = R.pull
    if not p then return end
    R.prepared, R.openerChoice, R.kept, R.openedFury = nil, nil, nil, nil
    scoreDeath(p, GetTime(), targetGUID())
    local d = data()
    -- A death can remove the final nameplate before combat ends. Only the recap uses this count.
    if (not p.attackers or p.attackers == 0) and p.lastCount then
        p.attackers, p.uncertain = p.lastCount, p.lastUncertain
    end
    local final, why
    if d then final, why = R.profile(d) end
    local unknown = why == "default" or why == "inferred"
    local label = unknown and "Count unknown" or (final and final.label)
    R.pull, R.last = nil, p
    if R.sampling then R.sampling(false) end
    R.auras_changed = true          -- the buff check and prep list, cleared in the pull, are read again at once
    if not d then return end
    local _, db = settings()
    local player = call("accuracy_player", UnitGUID, "player")
    if p.accuracy and p.accuracy.duration then
        p.accuracy.duration.observed = GetTime() - p.began
        if p.accuracy.revised then p.accuracy.revised.observed = p.accuracy.duration.observed end
        local power = call("forecast_end", UnitPower, "player", 0)
        if p.accuracy.mana and plainNumber(power) then p.accuracy.mana.observed = power
        else p.accuracy.mana = nil end
    end
    if p.accuracy and p.accuracy.planMana then
        local power = call("plan_end", UnitPower, "player", 0)
        if plainNumber(power) then p.accuracy.planMana.observed = power else p.accuracy.planMana = nil end
    end
    if plainString(player) and p.accuracy and (p.accuracy.planMana or p.accuracy.lifetime or p.accuracy.lead or p.accuracy.duration) then
        if type(db.accuracy) ~= "table" then db.accuracy = {} end
        table.insert(db.accuracy, { guid = player, start = p.start, snapshot = d.snapshot_id,
            zone = p.zone, level = p.level, opening = p.opening, final = label, failed = p.error ~= nil,
            initialCount = p.initialCount, peak = p.peak, uncertain = unknown or p.partial, expanded = p.expanded,
            revised = p.accuracy.revised, lifetime = p.accuracy.lifetime, lead = p.accuracy.lead, duration = p.accuracy.duration,
            mana = p.accuracy.mana, planMana = p.accuracy.planMana })
        while #db.accuracy > 200 do table.remove(db.accuracy, 1) end
    end
    db.pulls[#db.pulls + 1] = { start = p.start, seconds = math.floor((GetTime() - p.began) * 10 + 0.5) / 10,
        attackers = p.peak or p.attackers, boss = p.boss, casts = p.casts, picks = p.picks, reads = p.reads, error = p.error,
        instance = p.instance, objectives = p.objectives, uncertain = unknown or p.uncertain, groundCasts = p.groundCasts,
        profile = label, profileSource = why, data_snapshot = d.snapshot_id, lastCount = p.lastCount,
        pairCasts = p.pairCasts, bossProfile = p.bossProfile }
    while #db.pulls > KEEP_PULLS do table.remove(db.pulls, 1) end
    R.dirty = true
end

-- Commands -----------------------------------------------------------------------------------------------

function R.command(arg, say, value)
    say = say or print
    local s, db = settings()
    local d = data()
    if arg == nil or arg == "" then
        R.show(not (frame and frame:IsShown()))
        say("rotation panel " .. ((frame and frame:IsShown()) and "shown" or "hidden") .. ". /fpl rotation help for more")
    elseif arg == "objective" then
        if not objectives[value] then
            say("usage: /fpl rotation objective auto|speed|sustain|threat|survival")
            return
        end
        s.objective, R.dirty, R.auras_changed = value, true, true
        say("Rotation objective: " .. objectives[value])
    elseif arg == "show" or arg == "on" then R.show(true)
    elseif arg == "hide" or arg == "off" then R.show(false)
    elseif arg == "test" then
        R.saveProbe(say)
    elseif arg == "check" then
        R.checkButtons(say, value)
    elseif arg == "lock" then
        s.locked = not s.locked
        if FPLRotationView and FPLRotationView.updateGrip then pcall(FPLRotationView.updateGrip) end
        say("rotation panel " .. (s.locked and "locked" or "unlocked"))
    elseif arg == "scale" then
        local n = tonumber(value)
        if not n or n < 0.5 or n > 2 then
            say("usage: /fpl rotation scale <0.5-2> (now " .. tostring(s.scale or 1) .. ")"); return
        end
        s.scale = n
        if frame then
            if s.point then pin(frame, n) else frame:SetScale(n) end
        end
        say("rotation panel scale " .. n)
    elseif arg == "reset" then
        s.point, s.width, s.prepRows = nil, nil, nil
        -- The starting place is the centre of a 260-wide panel; the next draw sets the width, keeping the corner.
        if frame then frame:SetWidth(260); R.place(frame) end
        R.dirty = true
        say("rotation panel moved back to where it started, width auto")
    elseif arg == "width" then
        local view = FPLRotationView
        local lo, hi = view and view.MIN_W or 220, view and view.MAX_W or 420
        local n = tonumber(value)
        if value == "auto" then n = nil
        elseif not n or n < lo or n > hi then
            say("usage: /fpl rotation width <" .. lo .. "-" .. hi .. "|auto> (now " .. tostring(s.width or "auto") .. ")")
            return
        else n = math.floor(n + 0.5) end
        s.width = n
        R.dirty = true
        say("rotation panel width: " .. tostring(n or "auto"))
    elseif arg == "fade" then
        s.fade = s.fade == false
        R.dirty = true
        say("rotation panel fade: " .. (s.fade and "on" or "off"))
    elseif arg == "eui" then
        s.eui = not s.eui
        R.dirty = true
        say("rotation panel EllesmereUI style: " .. (s.eui and "on" or "off")
            .. ((s.eui and type(EllesmereUI) ~= "table") and " (EllesmereUI isn't loaded, so nothing changes)" or ""))
    elseif arg == "compact" then
        s.compact = not s.compact
        R.dirty = true
        say("rotation panel compact: " .. (s.compact and "on" or "off"))
    elseif arg == "talents" then
        s.talents = s.talents == false
        R.dirty = true
        say("rotation panel talent hint: " .. (s.talents ~= false and "on" or "off"))
    elseif arg == "prep" then
        s.prep = s.prep == false
        -- The buff check caches the prep list for up to five seconds.
        R.prep, R.bags, R.need = nil, nil, nil
        R.dirty = true
        say("rotation panel prep reminders in dungeons: " .. (s.prep ~= false and "on" or "off"))
    elseif arg == "rows" then
        local n = tonumber(value)
        if not n or n < 3 or n > 8 or n % 1 ~= 0 then
            say("usage: /fpl rotation rows <3-8> (now " .. tostring(s.rows or 8) .. ")"); return
        end
        s.rows = n
        R.dirty = true
        say("rotation panel rows: " .. n)
    elseif arg == "buttons" then
        s.buttons = s.buttons == false
        R.dirty = true
        say("action bar glow " .. (s.buttons and "on" or "off"))
    elseif arg == "reads" then
        local p = db.pulls[#db.pulls]
        if not p then say("no pull recorded yet"); return end
        local parts = {}
        for k, v in pairs(p.reads or {}) do parts[#parts + 1] = k .. "=" .. v end
        table.sort(parts)
        if p.bossProfile then say("After " .. p.bossProfile .. " the final profile was " .. p.profile .. ".") end
        if p.pairCasts then
            local both, later = 0, 0
            for _, event in ipairs(p.pairCasts) do
                if event.groundRank and event.groundCast then
                    say(string.format("Consecration pair %.1fs  suggested %s%s, latest %s, cast %s", event.at,
                        tostring(event.groundRank), event.groundKey and " " .. event.groundKey or "",
                        tostring(event.latestRank or "?"), tostring(event.groundCast)))
                end
                if event.delay then
                    if event.delay <= 500 then both = both + 1 else later = later + 1 end
                end
            end
            say(string.format("Paired hints with a cast: %d. Both seen within 0.5s: %d. 501-1000 ms: %d.",
                #p.pairCasts, both, later))
        end
        for _, event in ipairs(p.groundCasts or {}) do
            local advice = event.same == nil and "no recent hint" or
                ("suggested " .. tostring(event.recommended or "?") .. (event.key and " " .. event.key or "")
                 .. ", button " .. event.button)
            say(string.format("Consecration %.1fs  %s, cast %s", event.at, advice, tostring(event.cast or "?")))
        end
        say(string.format("last pull: peak %s attackers, last count %s, %d casts seen, %d hints; reads %s",
            tostring(p.attackers or "?"), tostring(p.lastCount or "?"),
            p.casts or 0, p.picks or 0, table.concat(parts, ", ")))
        if p.error then say("error: " .. p.error) end
    elseif arg == "help" then
        say("/fpl rotation                show or hide the panel")
        say("/fpl rotation auto|boss|1|2-4|5+  pick the pull size (now " .. s.profile .. ")")
        say("/fpl rotation lock           lock or unlock the panel (now " .. (s.locked and "locked" or "unlocked") .. ")")
        say("/fpl rotation scale <0.5-2>  panel size (now " .. tostring(s.scale or 1) .. ")")
        say("/fpl rotation objective auto|speed|sustain|threat|survival")
        say("/fpl rotation reset          move the panel back to where it started, width auto")
        say("/fpl rotation width <n|auto> the panel's least width; longer text still widens it (now "
            .. tostring(s.width or "auto") .. ")")
        say("/fpl rotation fade           fade out of combat with no enemy targeted (now "
            .. (s.fade == false and "off" or "on") .. ")")
        say("/fpl rotation eui            use EllesmereUI's accent colour and font (now " .. (s.eui and "on" or "off") .. ")")
        say("/fpl rotation compact        hide the conditions and notes (now " .. (s.compact and "on" or "off") .. ")")
        say("/fpl rotation prep           carried elixirs, food and armor kits in dungeons (now "
            .. (s.prep ~= false and "on" or "off") .. ")")
        say("/fpl rotation talents        the next planned talent while a point is unspent (now "
            .. (s.talents ~= false and "on" or "off") .. ")")
        say("/fpl rotation rows <3-8>     how many abilities the list shows (now " .. tostring(s.rows or 8) .. ")")
        say("/fpl rotation buttons        action bar glow on or off")
        say("/fpl rotation check [key]    inspect buttons and optional Shift and Ctrl bindings")
        say("/fpl rotation test           try the damage meter and assisted combat APIs (also runs 3 s into each pull)")
        say("/fpl rotation reads          what the game let the panel read in the last pull")
    else
        local found = arg == "auto"
        for _, p in ipairs(d and d.profiles or {}) do
            if arg == keyOf(p) or arg == p.label:lower() then found = true end
        end
        if not found then say("unknown pull size '" .. arg .. "': /fpl rotation help"); return end
        s.profile = arg
        R.dirty = true
        say("rotation pull size: " .. arg)
    end
end

local events = CreateFrame("Frame")
R.events = events
pcall(events.RegisterEvent, events, "UNIT_THREAT_SITUATION_UPDATE")
for _, event in ipairs({ "PLAYER_LOGIN", "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED",
    "UPDATE_SHAPESHIFT_FORMS", "UPDATE_SHAPESHIFT_FORM",
    "PLAYER_TARGET_CHANGED", "ENCOUNTER_START", "ENCOUNTER_END", "SPELLS_CHANGED", "PLAYER_LEVEL_UP", "LEARNED_SPELL_IN_SKILL_LINE",
    "PLAYER_TALENT_UPDATE", "TRAIT_CONFIG_UPDATED", "ACTIONBAR_SLOT_CHANGED", "ACTIONBAR_PAGE_CHANGED",
    "UPDATE_BONUS_ACTIONBAR", "UPDATE_MACROS", "UPDATE_BINDINGS", "PLAYER_ENTERING_WORLD" }) do
    pcall(events.RegisterEvent, events, event)
end
-- The player's own auras only: the unit form skips every other unit's. (Casts stay unfiltered: a secret unit must
-- still reach R.onCast, which then stops the hint.)
pcall(events.RegisterEvent, events, "UNIT_SPELLCAST_SUCCEEDED")
if not (events.RegisterUnitEvent and pcall(events.RegisterUnitEvent, events, "UNIT_AURA", "player")) then
    pcall(events.RegisterEvent, events, "UNIT_AURA")
end
-- Attacker sampling in a pull, whether or not the display is shown (a hidden frame gets no OnUpdate). Set at the
-- start of a pull and cleared at its end, so it costs nothing out of combat.
local function sampleFrame()
    if R.pull then
        local ok, err = pcall(R.sample)
        if not ok then R.fail(err) end
    end
end
function R.sampling(on) events:SetScript("OnUpdate", on and sampleFrame or nil) end
if R.pull then R.sampling(true) end
local BAR_EVENTS = { ACTIONBAR_SLOT_CHANGED = true, ACTIONBAR_PAGE_CHANGED = true, UPDATE_BONUS_ACTIONBAR = true,
    UPDATE_MACROS = true, UPDATE_BINDINGS = true, PLAYER_ENTERING_WORLD = true }
R.bag_events = pcall(events.RegisterEvent, events, "BAG_UPDATE_DELAYED")
pcall(events.RegisterEvent, events, "PLAYER_EQUIPMENT_CHANGED")
R.plate_events = pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_ADDED")
    and pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_REMOVED")
events:SetScript("OnEvent", function(_, event, ...)
    if event == "UNIT_THREAT_SITUATION_UPDATE" then
        if R.pull then R.pull.threatChanged, R.dirty = true, true end
        return
    end
    if event == "NAME_PLATE_UNIT_ADDED" or event == "NAME_PLATE_UNIT_REMOVED" then
        local unit = ...
        if plainString(unit) then R.plates[unit] = event == "NAME_PLATE_UNIT_ADDED" or nil
        else R.plates_stale = true end                   -- a hidden unit token: look at all 40 next time
        if R.pull then R.engaged_time, R.dirty = 0, true end     -- count again at the next frame
        return
    elseif event == "UPDATE_SHAPESHIFT_FORM" or event == "UPDATE_SHAPESHIFT_FORMS" then
        R.slots_changed, R.auras_changed, R.dirty = true, true, true
        if R.pull and type(GetShapeshiftFormInfo) == "function" then
            local count = call("stance_count", GetNumShapeshiftForms)
            for i = 1, plainNumber(count) and math.min(count, 10) or 10 do
                local ok, icon, active, _, id = pcall(GetShapeshiftFormInfo, i)
                if ok and not secret(active) and active then
                    local name = formAura(icon, id)
                    if name then R.auraCast(R.book[name].spell_id) end
                end
            end
        end
        return
    elseif event == "UNIT_AURA" then
        local unit = ...
        if unit == "player" then
            R.auras_changed = true
            for id in pairs(R.tip_text) do R.tip_text[id] = nil end
            if not R.pull then R.dirty = true end
        end
        return
    elseif event == "BAG_UPDATE_DELAYED" or event == "PLAYER_EQUIPMENT_CHANGED" then
        -- the prep list's counts and kits: read again at the next check
        R.bags, R.auras_changed = nil, true
        if not R.pull then R.dirty = true end
        return
    elseif BAR_EVENTS[event] then
        R.slots_changed, R.dirty = true, true
        if event == "ACTIONBAR_PAGE_CHANGED" or event == "UPDATE_BONUS_ACTIONBAR" then
            -- Cached fields describe the previous page. Only attributes and button states are readable in combat.
            R.slots, R.page_changed = {}, R.pull ~= nil
        elseif event == "PLAYER_ENTERING_WORLD" then
            R.bossZone, R.beforeMana, R.aura, R.need = nil, nil, nil, nil
            R.bossInstance()
            R.prepared, R.openerChoice, R.kept, R.openedFury = nil, nil, nil, nil
            R.bars_changed, R.auras_changed = true, true     -- a new zone: the prep list may now apply
            if not R.pull then R.encounter, R.last = nil, nil; pcall(instanceKind) end   -- remember it while it is plain
        end
        return
    end
    local ok, err = pcall(function(...)
        if event == "PLAYER_LOGIN" then
            R.rebuild()
            if settings().shown then R.show(true) end
            -- The out-of-combat API test runs on its own after each login or /reload.
            if C_Timer and C_Timer.After then C_Timer.After(5, function() if not R.pull then R.saveProbe() end end) end
        elseif event == "PLAYER_REGEN_DISABLED" then R.startPull(); R.dirty = true
        elseif event == "PLAYER_REGEN_ENABLED" then
            R.endPull()
            if R.page_changed then R.slots_changed, R.page_changed = true, nil end
            if R.stale then R.stale = nil; R.rebuild() end
        elseif event == "SPELLS_CHANGED" or event == "PLAYER_LEVEL_UP" or event == "LEARNED_SPELL_IN_SKILL_LINE"
            or event == "PLAYER_TALENT_UPDATE" or event == "TRAIT_CONFIG_UPDATED" then
            -- The book may still be filling in: read it a moment later, and only out of combat.
            if R.pull then R.stale = true
            elseif C_Timer and C_Timer.After then
                C_Timer.After(1, function()
                    if R.pull then R.stale = true else pcall(R.rebuild) end    -- combat started: after it
                end)
            else R.rebuild() end
        elseif event == "PLAYER_TARGET_CHANGED" then
            if R.pull then R.pull.holdHint = nil end
            R.prepared, R.openerChoice, R.kept, R.openedFury = nil, nil, nil, nil
            -- A hidden GUID only identifies the target until the next selection.
            R.casts.currentJudgement = nil
            if not R.pull then
                R.last = nil
                -- Combat can hide the buff list before the next panel refresh.
                if frame and frame:IsShown() and (R.auras_changed or not R.lastAuras) then
                    local readable, auras = pcall(myAuras, true)
                    if readable and auras then R.lastAuras, R.lastAuraTime = auras, GetTime() end
                end
            end
            R.dirty = true
        elseif event == "UNIT_SPELLCAST_SUCCEEDED" then R.onCast(...)
        elseif event == "ENCOUNTER_START" then
            local id, name = ...
            local info = { id = plainNumber(id) and id or nil, name = plainString(name) and name or nil }
            if R.pull then
                R.pull.boss, R.pull.encounter, R.pull.named = true, info, nil
                R.pull.bossEnded, R.pull.bossProfile = nil, nil
                note("encounter", "seen")
            else R.encounter = info end
            R.dirty = true
        elseif event == "ENCOUNTER_END" then
            local id, name = ...
            local p = R.pull
            local active = p and p.encounter or R.encounter
            if active and active.id and plainNumber(id) and id ~= active.id then return end
            if active and not active.id and active.name and plainString(name) and name ~= active.name then return end
            if p and p.boss and not p.bossEnded then
                bossMatch(data(), p)
                p.bossEnded = GetTime()
                note("encounter", "ended")
            end
            R.encounter = nil
        else R.dirty = true end
    end, ...)
    if not ok then R.fail(err) end
end)
