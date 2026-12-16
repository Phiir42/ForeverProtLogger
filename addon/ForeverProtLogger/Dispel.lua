-- ForeverProtLogger: the Cleanse cue. While an effect your Cleanse (or Purify, before you learn Cleanse) removes is on
-- you or a party member, the effect's icon shows in a column beside the rotation panel with your dispel's icon next
-- to it, and your Cleanse buttons on the action bars light up (only for an effect on you). Display only: nothing is
-- cast.
--
-- The client allows plain aura reads out of combat only, so the cue shows out of combat, on the addon's own frames.
-- No AuraContainer is made. Its slot is a Blizzard button (Blizzard_AuraContainerFrameProviders.lua) that the client
-- closes to addon code while its aura is secret: Hide on a tint parented to it raised "Attempt to access forbidden
-- object" in Alcaz Prison on 16 December 2026, also after an IsForbidden check returned false, and the slot never
-- showed an effect there. Nothing in this file is parented or anchored to a client aura frame.
--
-- The rule it shows comes from pipeline/cleanse_comparison.py (docs/parser-validation.md, "Cleanse and Purify"):
-- with an effect that deals damage on you, Cleanse first saved 90% of the effect's damage and added no damage taken
-- through the delayed order, on every pack size; it cost 1.5 to 10 threat per second over the pull and 15 to 60 mana.
-- In combat the cue cannot tell a damaging effect from a slow; the effect's icon says which one it is.
local R = type(FPLRotation) == "table" and FPLRotation or nil
if not R then return end
local D = {}
R.dispel = D

local secret = R.secret or function(v) return issecretvalue ~= nil and issecretvalue(v) end

D.UNITS = { "player", "party1", "party2", "party3", "party4" }
-- HARMFUL with RAID selects the debuffs the player can dispel (C_UnitAuras filter documentation).
D.FILTER = "HARMFUL|RAID"
-- What each spell removes (tooltips): "removing 1 poison effect, 1 disease effect, and 1 magic effect".
D.REMOVES = {
    Cleanse = { Poison = true, Disease = true, Magic = true },
    Purify = { Poison = true, Disease = true },
}
D.SIZE = 24
-- Light blue: the client's color for Magic, and distinct from the emergency cue's red and the next-ability glow.
D.COLOR = { 0.25, 0.75, 1, 0.45 }
D.slots, D.overlays, D.plain = {}, {}, {}

local function settings()
    local db = type(FPLRotationDB) == "table" and FPLRotationDB or {}
    return type(db.settings) == "table" and db.settings or {}
end

local function record()
    if type(FPLRotationDB) ~= "table" then FPLRotationDB = {} end
    if type(FPLRotationDB.workarounds) ~= "table" then FPLRotationDB.workarounds = {} end
    local w = FPLRotationDB.workarounds
    if type(w.dispel) ~= "table" then w.dispel = {} end
    return w.dispel
end

local function inCombat()
    local ok, v = pcall(InCombatLockdown)
    return ok and v == true
end

-- Your highest learned dispel: name, spellbook entry.
function D.spell()
    for _, name in ipairs({ "Cleanse", "Purify" }) do
        local entry = R.book and R.book[name]
        if entry then return name, entry end
    end
end

local function iconOf(entry)
    local get = C_Spell and C_Spell.GetSpellTexture
    if entry and type(get) == "function" then
        local ok, icon = pcall(get, entry.spell_id)
        if ok and icon ~= nil and not secret(icon) then return icon end
    end
    return 135953
end

-- The column the slots sit in: left of the rotation panel, top aligned.
local function anchor()
    if D.column then return D.column end
    local panel = R.ui and R.ui.frame
    if not panel then return nil end
    local f = CreateFrame("Frame", nil, panel)
    f:SetSize(D.SIZE * 2 + 2, (D.SIZE + 2) * #D.UNITS)
    f:SetPoint("TOPRIGHT", panel, "TOPLEFT", -2, 0)
    D.column = f
    return f
end

-- Your dispel's icon left of a frame that is shown only while an effect is there, and the party member's number.
local function dress(holder, unit, index)
    local icon = holder:CreateTexture(nil, "OVERLAY")
    icon:SetSize(D.SIZE, D.SIZE)
    icon:SetPoint("RIGHT", holder, "LEFT", -2, 0)
    -- Party members by their place in the group, 1 to 4; an effect on you has no number.
    local label = holder:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    label:SetPoint("BOTTOMLEFT", icon, "BOTTOMLEFT", 1, 1)
    label:SetText(unit == "player" and "" or tostring(index - 1))
    return { frame = holder, icon = icon, label = label }
end

-- Your dispel's icon on every slot; set out of combat, when the spellbook changes.
local function retexture()
    if inCombat() then return end
    local _, entry = D.spell()
    local icon = iconOf(entry)
    for _, slot in pairs(D.slots) do slot.icon:SetTexture(icon) end
end

-- Places the tints over the dispel's bar buttons as children of the player's own frame, so they show with it.
local function tint(holder, set, buttons)
    for _, t in pairs(set) do t:Hide() end
    for n, button in ipairs(buttons) do
        local t = set[n]
        if not t then
            t = holder:CreateTexture(nil, "OVERLAY")
            t:SetColorTexture(1, 1, 1, 1)
            t:SetBlendMode("ADD")
            t:SetVertexColor(unpack(D.COLOR))
            set[n] = t
        end
        t:ClearAllPoints()
        t:SetAllPoints(button)
        t:Show()
    end
end

-- Tints over the dispel's bar buttons. Out of combat.
local function placeOverlays()
    if inCombat() then return end
    local buttons = {}
    if settings().dispel ~= false and settings().buttons ~= false then
        local map = R.buttonMap and R.buttonMap() or {}
        buttons = map[D.spell() or ""] or {}
    end
    if D.slots.player then tint(D.slots.player.frame, D.overlays, buttons) end
end
D.placeOverlays = placeOverlays

function D.build()
    if D.mode ~= nil then return D.mode end
    local column = anchor()
    if not column then return nil end
    if inCombat() then return nil end
    for i, unit in ipairs(D.UNITS) do
        local f = CreateFrame("Frame", nil, column)
        f:SetSize(D.SIZE, D.SIZE)
        f:SetPoint("TOPRIGHT", column, "TOPRIGHT", 0, -(i - 1) * (D.SIZE + 2))
        local debuff = f:CreateTexture(nil, "ARTWORK")
        debuff:SetAllPoints(f)
        D.slots[unit] = dress(f, unit, i)
        D.slots[unit].debuff = debuff
        f:Hide()
    end
    D.mode = "plain"
    record().mode, record().container = D.mode, "off"
    record().time = time()
    retexture()
    placeOverlays()
    D.show()
    return D.mode
end

-- Out of combat: the first effect on the unit your dispel removes, as (icon) or nil. Reads stop at the first
-- hidden value.
function D.read(unit)
    local get = C_UnitAuras and C_UnitAuras.GetAuraDataByIndex
    local name = D.spell()
    local removes = D.REMOVES[name or ""]
    if type(get) ~= "function" or not removes then return nil end
    for i = 1, 40 do
        local ok, a = pcall(get, unit, i, "HARMFUL")
        if not ok or type(a) ~= "table" then return nil end
        local kind = a.dispelName
        if kind == nil or secret(kind) then
            if secret(kind) then return nil end
        elseif removes[kind] then
            local icon = a.icon
            return icon ~= nil and not secret(icon) and icon or 136243
        end
    end
end

-- Shows or hides the whole column and, from plain reads out of combat, each unit's own frame.
function D.show()
    local column = D.column
    if not column then return end
    local on = settings().dispel ~= false and D.spell() ~= nil
    if inCombat() then return end
    column:SetShown(on)
    for _, unit in ipairs(D.UNITS) do
        local slot = D.slots[unit]
        local icon = on and D.read(unit) or nil
        if slot then
            if icon then slot.debuff:SetTexture(icon) end
            slot.frame:SetShown(icon ~= nil)
        end
        D.plain[unit] = icon
    end
end

local events = CreateFrame("Frame")
D.events = events
for _, event in ipairs({ "PLAYER_ENTERING_WORLD", "PLAYER_REGEN_ENABLED", "PLAYER_REGEN_DISABLED", "SPELLS_CHANGED",
    "ACTIONBAR_SLOT_CHANGED", "GROUP_ROSTER_UPDATE", "UNIT_AURA" }) do
    pcall(events.RegisterEvent, events, event)
end
events:SetScript("OnEvent", function(_, event, unit)
    if event == "UNIT_AURA" then
        -- Plain reads happen out of combat only.
        if not D.mode or (unit ~= "player" and not (type(unit) == "string" and not secret(unit)
            and unit:match("^party%d$"))) or inCombat() then return end
        D.show()
        return
    end
    if event == "PLAYER_REGEN_DISABLED" then
        -- The own frames show out-of-combat reads, which go stale in combat.
        for _, unit in ipairs(D.UNITS) do
            local slot = D.slots[unit]
            if slot then slot.frame:Hide() end
        end
        return
    end
    if not D.mode then D.build() end
    if event == "ACTIONBAR_SLOT_CHANGED" or event == "SPELLS_CHANGED" or event == "PLAYER_REGEN_ENABLED" then
        placeOverlays()
    end
    if event == "SPELLS_CHANGED" or event == "PLAYER_ENTERING_WORLD" then retexture() end
    D.show()
end)

-- Called by /fpl rotation dispel after the setting changes.
function D.refresh()
    if not D.mode then D.build() end
    placeOverlays()
    D.show()
end
