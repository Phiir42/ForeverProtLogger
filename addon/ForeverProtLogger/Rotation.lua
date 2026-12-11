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
        duration = from and from.duration, judgement_duration = from and from.judgement_duration }
    local ok, cd, gcd = pcall(GetSpellBaseCooldown, id)
    if ok and plainNumber(cd) then
        if not rule.cooldown or cd / 1000 < rule.cooldown then rule.cooldown = cd / 1000 end
        if plainNumber(gcd) then rule.gcd = gcd > 0 end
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
    local book = readBook()
    local spells = {}
    for _, profile in ipairs(base.profiles) do
        for _, name in ipairs(profile.priority) do
            if book then
                if book[name] then spells[name] = liveRule(name, book[name].spell_id, base.spells[name]) end
            else
                spells[name] = base.spells[name]
            end
        end
    end
    local profiles = {}
    for i, profile in ipairs(base.profiles) do
        local copy = {}
        for k, v in pairs(profile) do copy[k] = v end
        copy.priority = {}
        for _, name in ipairs(profile.priority) do
            if spells[name] then copy.priority[#copy.priority + 1] = name end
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
    R.book = book
    R.d = { profiles = profiles, spells = spells, new = new, from_pc = pc ~= nil, level = base.level,
        snapshot_id = base.snapshot_id, book = book ~= nil }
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

local function spellName(id, d)
    local info = call("spell_name", C_Spell and C_Spell.GetSpellInfo, id)
    if type(info) == "table" and type(info.name) == "string" and not secret(info.name) then return info.name end
    for n, rule in pairs(d.spells) do
        if rule.spell_id == id then return n end
    end
end

-- The target's GUID, or nil when there is none or it can't be read.
function targetGUID()
    local g = call("target_guid", UnitGUID, "target")
    if type(g) == "string" and not secret(g) then return g end
end

function R.onCast(unit, _, spellID)
    local d = data()
    if not d then return end
    if secret(unit) then note("cast_unit", "secret"); R.lost = true; return end
    if unit ~= "player" then return end
    if secret(spellID) then note("cast_id", "secret"); R.lost = true; return end
    if type(spellID) ~= "number" then note("cast_id", "missing"); return end
    note("cast_id", "plain")
    local name = spellName(spellID, d)
    local rule = name and d.spells[name]
    local now = GetTime()
    local c = R.casts
    if not rule then
        -- A seal the rotation doesn't use (Seal of Light, say) still replaces the one that was up.
        if type(name) == "string" and name:find("^Seal of ") then
            c.seal, c.seal_name = now + 30, name
            R.dirty = true
        end
        return
    end
    c[name] = now
    if SEALS[name] then
        c.seal, c.seal_name = now + (rule.duration or 30), name
    elseif name == JUDGE or name == SWIFT then
        if c.seal_name == CRUSADER or c.seal_name == WISDOM then
            local seal = d.spells[c.seal_name]
            c.debuff, c.debuff_name = now + (seal and seal.judgement_duration or 40), c.seal_name
            c.debuff_guid = targetGUID()        -- the debuff is on this target only
        end
    elseif name == SHIELD then
        c.shield = now + (rule.duration or 10)
    elseif name == GROUND then
        c.ground = now + (rule.duration or 8)
    end
    if R.pull then R.pull.casts = R.pull.casts + 1 end
    R.dirty = true
end

-- Ready: the game's cooldown when it is readable (a global cooldown alone doesn't count), else the
-- cooldown the export read from the spellbook, timed from the last cast seen.
local function onCooldown(name, rule, now)
    local cd = call("cooldown", C_Spell and C_Spell.GetSpellCooldown, rule.spell_id)
    if type(cd) == "table" then
        if secret(cd.startTime) or secret(cd.duration) then note("cooldown_fields", "secret")
        elseif type(cd.startTime) == "number" and type(cd.duration) == "number" then
            note("cooldown_fields", "plain")
            if cd.duration <= 1.5 then return false end
            return cd.startTime + cd.duration > now + 0.1
        else note("cooldown_fields", "missing") end
    end
    local last = R.casts[name]
    return last ~= nil and last + (rule.cooldown or 0) > now + 0.1
end

local function usable(rule)
    local ok, noMana = call("usable", C_Spell and C_Spell.IsSpellUsable, rule.spell_id)
    if ok == nil then return nil end
    return ok and not noMana
end

local function hasTarget()
    local exists = call("target", UnitExists, "target")
    if exists == false then return false end
    local enemy = call("target", UnitCanAttack, "player", "target")
    if enemy == false then return false end
    return true
end

-- The same skips as rotation_search.run_priority, apart from mana (hidden in combat) and
-- Holy Shield's charges (blocks aren't visible to an addon).
function R.pick(profile, d, now)
    local c = R.casts
    local seal = c.seal and c.seal > now and c.seal_name or nil
    local debuff = c.debuff and c.debuff > now and c.debuff_name or nil
    if debuff and c.debuff_guid then
        local g = targetGUID()
        if g and g ~= c.debuff_guid then debuff = nil end     -- judged another mob
    end
    local target = hasTarget()
    for _, name in ipairs(profile.priority) do
        local rule = d.spells[name]
        local skip = not rule or onCooldown(name, rule, now)
        if not skip and NEEDS_TARGET[name] and not target then skip = true end
        if not skip then
            if SEALS[name] then
                skip = seal == name or (name == FURY and seal ~= nil and debuff ~= seal)
                    or (name ~= FURY and debuff == name)
            elseif name == JUDGE or name == SWIFT then
                skip = seal == nil or (seal ~= FURY and debuff == seal)
            elseif name == SHIELD then
                skip = c.shield ~= nil and c.shield > now
            elseif name == GROUND then
                skip = c.ground ~= nil and c.ground > now
            end
        end
        if not skip then
            local can = usable(rule)
            if can == false or (name == HAMMER and can == nil) then skip = true end
        end
        if not skip then return name end
    end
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

local function engaged()
    local count, known = 0, false
    if not R.plate_events or R.plates_stale then           -- no usable plate events: look at all 40
        R.plates_stale = nil
        seedPlates()
    end
    for unit in pairs(R.plates) do
        local exists = call("plates", UnitExists, unit)
        if exists then
            local ok, tanking, status = pcall(UnitDetailedThreatSituation, "player", unit)
            if not ok then note("plate_threat", "error")
            elseif secret(tanking) or secret(status) then note("plate_threat", "secret")
            else
                note("plate_threat", "plain")
                known = true
                if status ~= nil then count = count + 1 end
            end
        end
    end
    -- The target counts when it has the player on its threat table, so a single enemy is seen even with
    -- enemy nameplates hidden (its nameplate, when shown, is already in the count).
    local ok, tanking, status = pcall(UnitDetailedThreatSituation, "player", "target")
    if not ok then note("target_threat", "error")
    elseif secret(tanking) or secret(status) then note("target_threat", "secret")
    else
        note("target_threat", "plain")
        known = true
        if status ~= nil and count == 0 then count = 1 end
    end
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
    local out, seen = { { "auto", "Auto (count mobs)" } }, {}
    local d = data()
    for _, p in ipairs(d and d.profiles or {}) do
        local k = keyOf(p)
        if not seen[k] then
            seen[k] = true
            out[#out + 1] = { k, k == "boss" and "Boss" or k == "1" and "1 mob" or k .. " mobs" }
        end
    end
    return out
end

function R.profile(d, s)
    local want = (s or settings()).profile
    for _, p in ipairs(d.profiles) do
        if want ~= "auto" and (want == keyOf(p) or want == p.label:lower()) then return p, "chosen" end
    end
    local pull = R.pull or R.last
    if pull and pull.boss then
        for _, p in ipairs(d.profiles) do if p.kind == "boss" then return p, "boss" end end
    end
    local n = pull and pull.attackers or nil
    if n and n > 0 then
        for _, p in ipairs(d.profiles) do
            if p.kind == "pack" and n >= p.min and n <= p.max then return p, "auto" end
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

local function slotSpell(slot)
    local kind, id = call("action_info", GetActionInfo, slot)
    if kind == "macro" and type(GetMacroSpell) == "function" then
        local ok, spell = pcall(GetMacroSpell, id)
        id = ok and plainNumber(spell) and spell or nil
    elseif kind ~= "spell" then
        id = nil
    end
    if not plainNumber(id) then return nil end
    local info = call("spell_name", C_Spell and C_Spell.GetSpellInfo, id)
    return type(info) == "table" and plainString(info.name) and info.name or nil, id
end

-- The action slot a button shows: its `action` field (Blizzard bars), LibActionButton's `_state_action`, or its
-- "action" attribute. Nil for anything else.
-- The "action" attribute comes first: EllesmereUI rewrites it when a bar pages, and its buttons' `action` field is
-- protected (hidden in combat, and reading it there taints). The field is read only out of combat, for Blizzard's
-- own buttons, which carry no attribute; in combat they keep the slot seen last.
local function slotOf(button)
    if type(button.GetAttribute) == "function" then
        local ok, value = pcall(button.GetAttribute, button, "action")
        if ok and plainNumber(value) then return value end
    end
    if button._state_type == "action" and plainNumber(button._state_action) then return button._state_action end
    if InCombatLockdown and InCombatLockdown() then return R.slots[button] end
    local slot = button.action
    if plainNumber(slot) then
        R.slots[button] = slot
        return slot
    end
    return nil
end

-- Every button that holds an action slot: the known bar names, then any other frame in the UI (bar addons such as
-- EllesmereUI name their own buttons). The whole-UI scan is costly: it runs again only out of combat, after a bar
-- event or once a minute while no button has been found.
local list, seen                     -- the candidate list being filled and the frames already looked at
local function consider(f)
    if type(f) == "table" and not seen[f] and type(f.GetObjectType) == "function" then
        local ok, kind = pcall(f.GetObjectType, f)
        local button = ok and (kind == "Button" or kind == "CheckButton")
        if button and slotOf(f) then table.insert(list, f) end
        seen[f] = not button or slotOf(f) ~= nil     -- a button with no slot yet is looked at again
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

-- name -> the shown buttons holding it. Read again after an action bar event, else at most every 5 seconds (a bar
-- shown or hidden without an event). A hidden button (a Blizzard bar that a bar addon replaced) gets no outline.
local function buttonsByName()
    local now = GetTime()
    if R.bar and R.bar_time and not R.slots_changed and now - R.bar_time < 5 then return R.bar end
    R.slots_changed = nil
    local map, ids = R.bar or {}, R.bar_ids or {}           -- refilled in place
    for _, buttons in pairs(map) do for k = #buttons, 1, -1 do buttons[k] = nil end end
    for button in pairs(ids) do ids[button] = nil end
    for _, button in ipairs(candidates()) do
        local slot = slotOf(button)
        local shown = type(button.IsVisible) ~= "function" or button:IsVisible()
        local name, id
        if shown and slot then name, id = slotSpell(slot) end
        if name then
            map[name] = map[name] or {}
            table.insert(map[name], button)
            ids[button] = id
        end
    end
    for name, buttons in pairs(map) do if #buttons == 0 then map[name] = nil end end
    R.bar, R.bar_ids, R.bar_time = map, ids, now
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

-- A plain green outline where the flipbook can't be drawn.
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

local function showGlow(button)
    local g = glowOf(button)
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

local AURA_NAMES = { ["Devotion Aura"] = true, ["Retribution Aura"] = true, ["Concentration Aura"] = true,
    ["Sanctity Aura"] = true, ["Fire Resistance Aura"] = true, ["Frost Resistance Aura"] = true,
    ["Shadow Resistance Aura"] = true, ["Nature Resistance Aura"] = true, ["Arcane Resistance Aura"] = true }

-- Outline the buttons holding `name` and clear the rest.
local ONE, WANT = {}, {}
function R.glow(names)
    if type(names) ~= "table" then ONE[1] = names; names = ONE end
    local on = settings().buttons ~= false and frame and frame:IsShown()
    local want = WANT
    for button in pairs(want) do want[button] = nil end
    if on then
        local map = buttonsByName()
        for _, name in ipairs(names) do
            local list = map[name] or {}
            -- an aura is valued at the spellbook's rank, and a lower rank doesn't count as running it: only a
            -- button with that rank glows, and none when the bars hold only lower ranks
            local top = AURA_NAMES[name] and R.book and R.book[name] and R.book[name].spell_id
            for _, button in ipairs(list) do
                if not top or (R.bar_ids or {})[button] == top then want[button] = true end
            end
        end
    end
    for button, g in pairs(R.glows) do
        if not want[button] then hideGlow(g) end
    end
    for button in pairs(want) do showGlow(button) end
end
R.glows, R.slots = {}, {}

-- What the highlight can read on the bars, said in chat and saved in FPLRotationDB.button_check.
function R.checkButtons(say)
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
                local slot = button.action
                local from = "field"
                if not plainNumber(slot) and button.GetAttribute then
                    local ok, value = pcall(button.GetAttribute, button, "action")
                    slot, from = ok and value or nil, "attribute"
                end
                if plainNumber(slot) then
                    slots = slots + 1
                    if not sample then
                        local ok, kind, id = pcall(GetActionInfo, slot)
                        sample = string.format("%s%d slot %d (%s): %s %s %s -> %s", prefix, i, slot, from,
                            ok and "ok" or "error", secret(kind) and "secret" or tostring(kind),
                            secret(id) and "secret" or tostring(id), tostring(slotSpell(slot)))
                    end
                elseif not sample then
                    sample = prefix .. i .. ": slot " .. (secret(slot) and "secret" or tostring(slot))
                end
            end
        end
        if n > 0 then
            found = found + n
            add(string.format("%s: %d buttons, %d with a slot. %s", prefix, n, slots, sample or ""))
        end
    end
    if found == 0 then add("No known action bar buttons found.") end
    R.cands, R.bar_time = nil, nil
    local visible, other = 0, {}
    for _, button in ipairs(candidates()) do
        if button:IsVisible() then
            visible = visible + 1
            local name = button.GetName and button:GetName() or "unnamed"
            local prefix = tostring(name):gsub("%d+$", "")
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
    local shown = 0
    for _, g in pairs(R.glows) do if g:IsShown() then shown = shown + 1 end end
    add(string.format("Highlight: %s. Made: %d, shown: %d, setting: %s, frame shown: %s, last error: %s",
        R.glow_style or "none yet",
        (function() local c = 0; for _ in pairs(R.glows) do c = c + 1 end; return c end)(), shown,
        tostring(settings().buttons ~= false), tostring(frame and frame:IsShown() or false), R.glow_error or "none"))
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

local function myAuras()
    if not (C_UnitAuras and C_UnitAuras.GetAuraDataByIndex) then return nil end
    local out, now = {}, GetTime()
    for i = 1, 40 do
        local ok, a = pcall(C_UnitAuras.GetAuraDataByIndex, "player", i, "HELPFUL")
        if not ok or secret(a) then return nil end
        if type(a) ~= "table" then break end
        if not plainString(a.name) then return nil end
        local left
        if plainNumber(a.expirationTime) and plainNumber(a.duration) and a.duration > 0 then
            left = a.expirationTime - now
        end
        table.insert(out, { name = a.name, mine = a.isFromPlayerOrPlayerPet == true or a.sourceUnit == "player",
            left = left, text = auraText(a), spell_id = plainNumber(a.spellId) and a.spellId or nil })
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

-- The model's value of each blessing with the stat weights of the pull size's gear score profile (Stamina = 1):
-- Kings is its percent of the five stats now, Might its attack power, Wisdom its mana per 5 seconds.
local function blessingValues(profile)
    local weights
    local scores = FPLGearScores
    if type(scores) == "table" and type(scores.profiles) == "table" then
        for _, p in ipairs(scores.profiles) do
            if p.label == profile.label and type(p.weights) == "table" then weights = p.weights end
        end
        if not weights and type(scores.profiles[1]) == "table" then weights = scores.profiles[1].weights end
    end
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

-- Paladin auras the model can value. Devotion: armor; a resistance aura: its school's resistance; Retribution:
-- its own value from the PC. Concentration and the rest have no modeled value and are never suggested.
local AURA_SCHOOL = { ["Fire Resistance Aura"] = "Fire", ["Frost Resistance Aura"] = "Frost",
    ["Shadow Resistance Aura"] = "Shadow", ["Nature Resistance Aura"] = "Nature", ["Arcane Resistance Aura"] = "Arcane" }
local AURAS = { "Devotion Aura", "Retribution Aura", "Fire Resistance Aura", "Frost Resistance Aura",
    "Shadow Resistance Aura", "Nature Resistance Aura", "Arcane Resistance Aura" }
local ALL_AURAS = { ["Concentration Aura"] = true, ["Sanctity Aura"] = true }
for _, n in ipairs(AURAS) do ALL_AURAS[n] = true end

-- The pull size's gear score profile, or nil. The table must be this character's at this level, and the profile
-- must be this pull size's: another encounter's aura values can pick a different aura.
local function scoreProfile(profile)
    local scores = FPLGearScores
    if type(scores) ~= "table" or type(scores.profiles) ~= "table" then return nil end
    local guid, level = UnitGUID("player"), UnitLevel("player")
    if not plainString(guid) or not plainNumber(level) then return nil end
    if guid ~= scores.character_guid or level ~= scores.level then return nil end
    for _, p in ipairs(scores.profiles) do
        if type(p) == "table" and p.label == profile.label then return p end
    end
    return nil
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

-- The model's value of each known aura for the pull size (Stamina = 1), from the numbers in its description.
local function auraValues(profile)
    local p = scoreProfile(profile)
    if type(p) ~= "table" or type(p.auras) ~= "table" or type(p.weights) ~= "table" then return {} end
    local value = {}
    -- a known aura whose numbers can't be read leaves no valid comparison: suggest nothing rather than the next best
    local function known(name) return R.book and R.book[name] and true or false end
    local armor = described("Devotion Aura", "(%d+) additional armor") or described("Devotion Aura", "armor by (%d+)")
    if not armor and known("Devotion Aura") then return {} end
    if armor then     -- the whole value for this rank's armor; per point only for a rank the PC didn't list
        local whole = p.auras["Devotion Aura +" .. armor]
        if plainNumber(whole) then value["Devotion Aura"] = whole
        elseif plainNumber(p.auras["Armor per point"]) then value["Devotion Aura"] = armor * p.auras["Armor per point"] end
    end
    if R.book and R.book["Retribution Aura"] and plainNumber(p.auras["Retribution Aura"]) then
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

-- The aura to switch to: the best valued one you know that no one else's aura already gives, when it isn't the one
-- you run. Nil when yours is already the best, or nothing is valued.
function R.bestAura(profile, auras)
    local taken, mine = {}, nil
    for _, a in ipairs(auras) do
        if ALL_AURAS[a.name] then
            -- a lower rank of your own aura than the spellbook's counts as not running it
            local book = R.book and R.book[a.name]
            local lower = a.mine and book and a.spell_id and book.spell_id and a.spell_id ~= book.spell_id
            if a.mine then mine = (not lower) and a.name or nil else taken[a.name] = true end
        end
    end
    local value = auraValues(profile)
    local best, bestValue
    for _, name in ipairs(AURAS) do
        local v = value[name]
        if v and v > 0 and not taken[name] and (not bestValue or v > bestValue) then best, bestValue = name, v end
    end
    R.aura = best and { name = best, value = bestValue, running = mine } or nil
    if best and best ~= mine then return best end
end

-- Self-buffs to cast now: Righteous Fury when it is missing or near its end, and the best known blessing when
-- the player's own is missing or near its end. A blessing type already on the player from someone else is out,
-- and so is Kings under another percent-to-all-stats buff (a camp's Fish Bowl).
function R.buffs(profile)
    local now = GetTime()
    if R.need and not R.auras_changed and R.need_profile == profile and R.need_scores == FPLGearScores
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
    local auras = myAuras()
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
    local value, source = blessingValues(profile)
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
    { name = "Elixir of Holy Power", item = 21546, buff = 1310077, level = 40, sp = 40 },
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
        if not (okN and plainNumber(n)) then complete = false end
        if okN and plainNumber(n) then
            for slot = 1, n do
                local ok, info = pcall(C_Container.GetContainerItemInfo, bag, slot)
                if not ok or secret(info) then complete = false end
                local id = ok and type(info) == "table" and info.itemID
                if ok and type(info) == "table" and not plainNumber(id) then complete = false end
                if PREP_ITEMS[id] and not plainNumber(info.stackCount) then complete = false end
                if PREP_ITEMS[id] and plainNumber(info.stackCount) then
                    local f = found[id] or { count = 0 }
                    f.count = f.count + info.stackCount
                    if plainNumber(info.iconFileID) then f.icon = info.iconFileID end
                    found[id] = f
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
    local level = UnitLevel("player")
    if not plainNumber(level) then return nil end
    local p = scoreProfile(profile)
    local w = p and type(p.weights) == "table" and p.weights or nil
    local sp = w and plainNumber(w["Spell power"]) and w["Spell power"] or nil
    local has = {}
    local fed = false
    for _, a in ipairs(auras) do
        if a.spell_id then has[a.spell_id] = true end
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
            if level >= e.level and not has[e.buff] then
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

-- The pull's peak attacker count and boss flag, at most every half second. The event frame's OnUpdate calls
-- it too, so it goes on while the display is hidden.
function R.sample()
    local now = GetTime()
    if R.pull and data() and now - (R.engaged_time or 0) >= 0.5 then
        R.engaged_time = now
        local n = engaged()
        if n and n > (R.pull.attackers or 0) then R.pull.attackers = n end
        if not R.pull.boss and isBoss() then R.pull.boss = true end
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
    R.sample()
    local profile, why = R.profile(d, s)
    -- The plain text lines are the fallback for the styled panel: with the panel up, skip formatting them.
    local plain = not R.view
    if plain then
        local label = profile.label
        if profile.kind == "boss" then label = "Boss (" .. profile.label .. ")" end
        if why == "default" then
            label = label .. ((R.pull or R.last) and ", pull size unknown" or ", until a pull is seen")
        end
        title:SetText("FPL rotation: " .. label)
    end
    local pick
    if R.lost then
        if plain then nextText:SetText("Next: casts hidden in combat, follow the list") end
    else
        pick = R.pick(profile, d, GetTime())
        if plain then nextText:SetText("Next: " .. (pick or "melee")) end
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
    -- In a pull the glow follows the rotation; out of combat it marks the self-buffs to cast before the next one.
    local glowing = { pick }
    if R.pull then R.prep = nil end     -- consumables and kits are for before the pull
    if not R.pull then
        local okB, need = pcall(R.buffs, profile)
        glowing = okB and need or {}
        if not okB then R.glow_error = tostring(need) end
        if plain and #glowing > 0 then nextText:SetText("Before the pull: " .. table.concat(glowing, ", ")) end
    end
    local ok, err = pcall(R.glow, glowing)
    if not ok then R.glow_error = tostring(err) end
    -- The next planned talent while a point is unspent, out of combat, unless the setting is off.
    local talent
    if not R.pull and s.talents ~= false then
        local okT, hint = pcall(R.talentHint)
        talent = okT and hint or nil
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
    if not R.view then return end
    -- One state table, filled in place: the panel compares it with its own copy of the last one.
    local st = STATE
    st.profile, st.why, st.pick, st.lost, st.buffs = profile, why, pick, R.lost, not R.pull and glowing or nil
    -- The badge shows the count only in auto mode, so only then is it part of the state.
    local pull = why == "auto" and (R.pull or R.last)
    st.count = pull and pull.attackers or nil
    st.spells, st.new, st.when, st.compact, st.rows = d.spells, d.new, WHEN, s.compact == true, tonumber(s.rows) or 8
    -- R.aura is only rechecked out of combat
    st.width, st.eui, st.aura, st.aura_running = tonumber(s.width), s.eui == true,
        not R.pull and auraName(R.aura) or nil, not R.pull and auraRunning(R.aura) or nil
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
    local kind = instanceKind()
    R.prep = nil                    -- consumables and kits are for before the pull, panel shown or not
    R.pull = { start = time(), began = GetTime(), reads = {}, casts = 0, picks = 0, boss = R.encounter or nil,
        instance = kind ~= "none" and kind or nil }
    if C_Timer and C_Timer.After then C_Timer.After(3, function() if R.pull then R.saveProbe() end end) end
    R.encounter = nil
    if R.sampling then R.sampling(true) end
    if data() then
        seedPlates()
        R.engaged_time = GetTime()
        local n = engaged()
        R.pull.attackers = n
        R.pull.boss = R.pull.boss or isBoss() or nil     -- ENCOUNTER_START before the pull counts
    end
end

function R.endPull()
    local p = R.pull
    if not p then return end
    R.pull, R.last = nil, p
    if R.sampling then R.sampling(false) end
    R.auras_changed = true          -- the buff check and prep list, cleared in the pull, are read again at once
    local d = data()
    if not d then return end
    local _, db = settings()
    db.pulls[#db.pulls + 1] = { start = p.start, seconds = math.floor((GetTime() - p.began) * 10 + 0.5) / 10,
        attackers = p.attackers, boss = p.boss, casts = p.casts, picks = p.picks, reads = p.reads, error = p.error,
        instance = p.instance,
        profile = (R.profile(d)).label, data_snapshot = d.snapshot_id }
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
    elseif arg == "show" or arg == "on" then R.show(true)
    elseif arg == "hide" or arg == "off" then R.show(false)
    elseif arg == "test" then
        R.saveProbe(say)
    elseif arg == "check" then
        R.checkButtons(say)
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
        s.point, s.width = nil, nil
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
        say(string.format("last pull: %s attackers, %d casts seen, %d hints; reads %s", tostring(p.attackers),
            p.casts or 0, p.picks or 0, table.concat(parts, ", ")))
        if p.error then say("error: " .. p.error) end
    elseif arg == "help" then
        say("/fpl rotation                show or hide the panel")
        say("/fpl rotation auto|boss|1|2-4|5+  pick the pull size (now " .. s.profile .. ")")
        say("/fpl rotation lock           lock or unlock the panel (now " .. (s.locked and "locked" or "unlocked") .. ")")
        say("/fpl rotation scale <0.5-2>  panel size (now " .. tostring(s.scale or 1) .. ")")
        say("/fpl rotation reset          move the panel back to where it started, width auto")
        say("/fpl rotation width <n|auto> the panel's least width; longer text still widens it (now "
            .. tostring(s.width or "auto") .. ")")
        say("/fpl rotation fade           fade out of combat with no enemy targeted (now "
            .. (s.fade == false and "off" or "on") .. ")")
        say("/fpl rotation eui            use EllesmereUI's accent colour and font (now " .. (s.eui and "on" or "off") .. ")")
        say("/fpl rotation compact        hide the conditions and notes (now " .. (s.compact and "on" or "off") .. ")")
        say("/fpl rotation prep           missing elixirs, food and armor kits in dungeons (now "
            .. (s.prep ~= false and "on" or "off") .. ")")
        say("/fpl rotation talents        the next planned talent while a point is unspent (now "
            .. (s.talents ~= false and "on" or "off") .. ")")
        say("/fpl rotation rows <3-8>     how many abilities the list shows (now " .. tostring(s.rows or 8) .. ")")
        say("/fpl rotation buttons        action bar glow on or off")
        say("/fpl rotation check          what the action bar glow can see (saved for the PC)")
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
for _, event in ipairs({ "PLAYER_LOGIN", "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED",
    "PLAYER_TARGET_CHANGED", "ENCOUNTER_START", "SPELLS_CHANGED", "PLAYER_LEVEL_UP", "LEARNED_SPELL_IN_SKILL_LINE",
    "PLAYER_TALENT_UPDATE", "TRAIT_CONFIG_UPDATED", "ACTIONBAR_SLOT_CHANGED", "ACTIONBAR_PAGE_CHANGED",
    "UPDATE_BONUS_ACTIONBAR", "UPDATE_MACROS", "PLAYER_ENTERING_WORLD" }) do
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
    UPDATE_MACROS = true, PLAYER_ENTERING_WORLD = true }
R.bag_events = pcall(events.RegisterEvent, events, "BAG_UPDATE_DELAYED")
pcall(events.RegisterEvent, events, "PLAYER_EQUIPMENT_CHANGED")
R.plate_events = pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_ADDED")
    and pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_REMOVED")
events:SetScript("OnEvent", function(_, event, ...)
    if event == "NAME_PLATE_UNIT_ADDED" or event == "NAME_PLATE_UNIT_REMOVED" then
        local unit = ...
        if plainString(unit) then R.plates[unit] = event == "NAME_PLATE_UNIT_ADDED" or nil
        else R.plates_stale = true end                   -- a hidden unit token: look at all 40 next time
        if R.pull then R.engaged_time, R.dirty = 0, true end     -- count again at the next frame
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
        if event == "PLAYER_ENTERING_WORLD" then
            R.bars_changed, R.auras_changed = true, true     -- a new zone: the prep list may now apply
            if not R.pull then pcall(instanceKind) end   -- remember it while it is plain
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
        elseif event == "UNIT_SPELLCAST_SUCCEEDED" then R.onCast(...)
        elseif event == "ENCOUNTER_START" then
            if R.pull then R.pull.boss = true; note("encounter", "seen") end
            R.encounter = true; R.dirty = true
        else R.dirty = true end
    end, ...)
    if not ok then R.fail(err) end
end)
