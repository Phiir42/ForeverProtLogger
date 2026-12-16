-- ForeverProtLogger: the Cleanse cue. While an effect your Cleanse (or Purify, before you learn Cleanse) removes is on
-- you or a party member, the effect's icon shows in a column beside the rotation panel with your dispel's icon next
-- to it, and your Cleanse buttons on the action bars light up (only for an effect on you).
--
-- In combat the client hides auras from addons. An AuraContainer (a client frame type) with the filter
-- "HARMFUL|RAID" (debuffs you can dispel) finds and draws the effect itself, so the addon never reads it: the cue's
-- textures are children of the container's slot frame and show exactly while the client shows the slot. Without that
-- frame type the cue works out of combat only, from plain aura reads. Which path the client allowed is saved in
-- FPLRotationDB.workarounds.dispel. Display only: nothing is cast.
--
-- The slot is a Blizzard frame (Blizzard_AuraContainerFrameProviders.lua). Once the client puts an aura in it, the
-- slot and everything parented to it become forbidden to addon code, in and out of combat: any method call on them
-- raises "Attempt to access forbidden object" (Alcaz Prison, 16 December 2026, Hide on a bar tint). Every call on the
-- slot or the cue's pieces under it goes through open() first and is skipped while the client keeps it closed.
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

-- False while the client keeps a frame or texture closed to addon code. IsForbidden is callable on forbidden objects.
local function open(obj)
    if obj == nil then return false end
    local ok, closed = pcall(obj.IsForbidden, obj)
    return ok and not closed
end
D.open = open

local function noteClosed()
    record().closed = time()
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

-- Puts the cue's own pieces on a frame that is shown only while an effect is there: your dispel's icon left of
-- it and, for an effect on you, a tint over each of your dispel buttons.
local function dress(holder, unit, index)
    local icon = holder:CreateTexture(nil, "OVERLAY")
    icon:SetSize(D.SIZE, D.SIZE)
    icon:SetPoint("RIGHT", holder, "LEFT", -2, 0)
    -- Party members by their place in the group, 1 to 4; an effect on you has no number.
    local label = holder:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    label:SetPoint("BOTTOMLEFT", icon, "BOTTOMLEFT", 1, 1)
    label:SetText(unit == "player" and "" or tostring(index - 1))
    D.slots[unit] = { frame = holder, icon = icon, label = label }
end

-- Your dispel's icon on every slot; set out of combat, when the spellbook changes.
local function retexture()
    if inCombat() then return end
    local _, entry = D.spell()
    local icon = iconOf(entry)
    for _, slot in pairs(D.slots) do
        if open(slot.icon) then slot.icon:SetTexture(icon) else noteClosed() end
    end
end

-- Tints over the dispel's bar buttons, as children of the player's slot so they show with it. Placed out of combat
-- and only while the client leaves the slot and the tints open; a closed set keeps the places it had.
local function placeOverlays()
    local slot = D.slots.player
    if not slot or inCombat() then return end
    if not open(slot.frame) then noteClosed() return end
    for _, t in pairs(D.overlays) do
        if not open(t) then noteClosed() return end
    end
    for _, t in pairs(D.overlays) do t:Hide() end
    if settings().dispel == false or settings().buttons == false then return end
    local map = R.buttonMap and R.buttonMap() or {}
    local n = 0
    for _, button in ipairs(map[D.spell() or ""] or {}) do
        n = n + 1
        local t = D.overlays[n]
        if not t then
            t = slot.frame:CreateTexture(nil, "OVERLAY")
            t:SetColorTexture(1, 1, 1, 1)
            t:SetBlendMode("ADD")
            t:SetVertexColor(unpack(D.COLOR))
            D.overlays[n] = t
        end
        t:ClearAllPoints()
        t:SetAllPoints(button)
        t:Show()
    end
end
D.placeOverlays = placeOverlays

-- The client-drawn path: one AuraContainer per unit with a single slot. False when the client lacks it.
function D.build()
    if D.mode ~= nil then return D.mode end
    local column = anchor()
    if not column then return nil end
    if inCombat() then return nil end
    for k, t in pairs(D.overlays) do
        if open(t) then t:Hide() end
        D.overlays[k] = nil
    end
    local made, containers = 0, {}
    local ok, err = pcall(function()
        for i, unit in ipairs(D.UNITS) do
            local c = CreateFrame("AuraContainer", nil, column, "CustomAuraContainerTemplate")
            containers[#containers + 1] = c
            c:SetSize(D.SIZE, D.SIZE)
            c:SetPoint("TOPRIGHT", column, "TOPRIGHT", 0, -(i - 1) * (D.SIZE + 2))
            c:SetUnit(unit)
            local slot = c:AddAuraSlot("dispel", D.FILTER, {})
            if not slot then error("AddAuraSlot gave no frame") end
            slot:ClearAllPoints()
            slot:SetAllPoints(c)
            dress(slot, unit, i)
            made = made + 1
        end
    end)
    D.mode = ok and made == #D.UNITS and "container" or "plain"
    if D.mode == "plain" and made > 0 then
        -- A half-built set of containers stays hidden; the plain frames replace it.
        for _, c in ipairs(containers) do pcall(c.Hide, c) end
    end
    record().container = ok and "built" or ("error: " .. tostring(err):sub(1, 100))
    record().time = time()
    if D.mode == "plain" then
        -- Plain frames in the same places, shown from out of combat reads.
        for k in pairs(D.slots) do D.slots[k] = nil end
        for i, unit in ipairs(D.UNITS) do
            local f = CreateFrame("Frame", nil, column)
            f:SetSize(D.SIZE, D.SIZE)
            f:SetPoint("TOPRIGHT", column, "TOPRIGHT", 0, -(i - 1) * (D.SIZE + 2))
            local debuff = f:CreateTexture(nil, "ARTWORK")
            debuff:SetAllPoints(f)
            dress(f, unit, i)
            D.slots[unit].debuff = debuff
            f:Hide()
        end
    end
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

-- Shows or hides the whole column, and in the plain path each unit's slot.
function D.show()
    local column = D.column
    if not column then return end
    local on = settings().dispel ~= false and D.spell() ~= nil
    if not inCombat() then column:SetShown(on) end
    if D.mode ~= "plain" then return end
    local fighting = inCombat()
    for _, unit in ipairs(D.UNITS) do
        local slot = D.slots[unit]
        local icon = on and not fighting and D.read(unit) or nil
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
        -- Only the plain path reads auras, and only out of combat. The client-drawn path ignores the event.
        if D.mode ~= "plain" or (unit ~= "player" and not (type(unit) == "string" and not secret(unit)
            and unit:match("^party%d$"))) or inCombat() then return end
        D.show()
        return
    end
    if event == "PLAYER_REGEN_DISABLED" then
        if D.mode == "plain" then
            for _, unit in ipairs(D.UNITS) do
                local slot = D.slots[unit]
                if slot then slot.frame:Hide() end
            end
        end
        record().mode = D.mode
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
