-- ForeverProtLogger: the blue animated border (UIGlow.lua) on your Cleanse button while you or a party member has an
-- effect that your Cleanse (or Purify) removes. Nothing is drawn over the icon, so it keeps its colours; your raid frames
-- show whom to cleanse and the kind of effect. Display only: nothing is cast and the button itself is never changed.
--
-- The client hides auras from addons in combat, so the addon never reads them. It makes one AuraContainer (client
-- frame type, patch 12.1 API) per unit with one slot per dispel type, filter "HARMFUL" narrowed by the candidate
-- filter includeDispelTypes, as EllesmereUIRaidFrames' dispel highlight does (EUI_RaidFrames_AuraContainers.lua). The
-- client shows a slot exactly while such an effect is on the unit. While auras are secret the client refuses every
-- addon write to a slot and anything parented to it, also with IsForbidden false and out of combat (Alcaz Prison, 16
-- December 2026), so each slot gets its size and border inside its creation callback and is never touched again.
-- Only the addon's own holder frame moves, when the Cleanse button changes, out of combat. The client controls visibility
-- of the blue loop. The addon never learns which slot is shown.
local _, ns = ...
local R = ns.rotation and ns.rotation.R
if not R then return end
local C = {}
R.cleanseOverlay = C

C.UNITS = { "player", "party1", "party2", "party3", "party4" }
C.TYPES = {
    { key = "magic", token = "Magic" },
    { key = "poison", token = "Poison" },
    { key = "disease", token = "Disease" },
}
-- What each spell removes (tooltips): "removing 1 poison effect, 1 disease effect, and 1 magic effect".
C.REMOVES = {
    Cleanse = { Magic = true, Poison = true, Disease = true },
    Purify = { Poison = true, Disease = true },
}

local function settings()
    local db = type(FPLRotationDB) == "table" and FPLRotationDB or {}
    return type(db.settings) == "table" and db.settings or {}
end

local function record()
    if type(FPLRotationDB) ~= "table" then FPLRotationDB = {} end
    if type(FPLRotationDB.workarounds) ~= "table" then FPLRotationDB.workarounds = {} end
    local w = FPLRotationDB.workarounds
    if type(w.cleanse_overlay) ~= "table" then w.cleanse_overlay = {} end
    return w.cleanse_overlay
end

local function inCombat()
    local ok, v = pcall(InCombatLockdown)
    return ok and v == true
end

-- Your highest learned dispel's name.
function C.spell()
    if R.book and R.book.Cleanse then return "Cleanse" end
    if R.book and R.book.Purify then return "Purify" end
end

-- For a client without the animation: our blue as four edges inside the button.
local EDGE = 3
local BLUE = { 0.33, 0.72, 1 }
local function frameEdges(slot)
    local blue = ns.ui and ns.ui.GLOW and ns.ui.GLOW.blue or BLUE
    for _, edge in ipairs({ { "TOPLEFT", "TOPRIGHT" }, { "BOTTOMLEFT", "BOTTOMRIGHT" }, { "TOPLEFT", "BOTTOMLEFT", true },
        { "TOPRIGHT", "BOTTOMRIGHT", true } }) do
        local t = slot:CreateTexture(nil, "OVERLAY", nil, 1)
        t:SetColorTexture(blue[1], blue[2], blue[3], 1)
        t:SetPoint(edge[1], slot, edge[1])
        t:SetPoint(edge[2], slot, edge[2])
        if edge[3] then t:SetWidth(EDGE) else t:SetHeight(EDGE) end
    end
end

-- The size of the button under the holder, or the usual 40 pixels when the client doesn't say.
local function buttonSize(holder)
    local ok, w = pcall(holder.GetWidth, holder)
    return ok and type(w) == "number" and not (issecretvalue and issecretvalue(w)) and w > 0 and w or 40
end

-- Size and border for a slot; called by the client when it makes the slot frame, the one moment writes are allowed.
local function dress(slot, container, size)
    if C.dressed[slot] then return end
    C.dressed[slot] = true
    slot:ClearAllPoints()
    slot:SetAllPoints(container)
    if not (ns.ui and ns.ui.cleanseGlow and ns.ui.cleanseGlow(slot, size)) then frameEdges(slot) end
    local r = record()
    r.dressed = (r.dressed or 0) + 1
end
C.dressed = setmetatable({}, { __mode = "k" })

-- Each spell has a different set of slots. Reuse the complete holder without editing existing slots.
local holders = {}
function C.build()
    if C.holder or inCombat() then return C.holder end
    local name = C.spell()
    if not name then return nil end
    C.bound = name
    local saved = holders[name]
    local r = record()
    if saved then
        C.holder = saved.holder
        r.container, r.slots, r.dressed = saved.container, saved.slots, saved.dressed
        C.place()
        return C.holder
    end
    r.dressed = 0
    local holder = CreateFrame("Frame", nil, UIParent)
    -- Above the action bars (MEDIUM and LOW strata) without a frame level change later, which would reach the slots.
    holder:SetFrameStrata("HIGH")
    holder:Hide()
    C.holder = holder
    C.place()                                               -- first, so the slots learn the button's size
    local removes, made, size = C.REMOVES[name], 0, buttonSize(holder)
    local ok, err = pcall(function()
        for _, unit in ipairs(C.UNITS) do
            local c = CreateFrame("AuraContainer", nil, holder, "CustomAuraContainerTemplate")
            c:SetAllPoints(holder)
            c:SetUnit(unit)
            for _, def in ipairs(C.TYPES) do
                if removes[def.token] then
                    local slot = c:AddAuraSlot(def.key, "HARMFUL", {
                        candidateFilters = { includeDispelTypes = { [def.token] = true } },
                        initializeFrame = function(frame) pcall(dress, frame, c, size) end,
                    })
                    if not slot then error("AddAuraSlot gave no frame") end
                    -- Clients that don't pass the frame to initializeFrame: still inside the creation window.
                    pcall(dress, slot, c, size)
                    made = made + 1
                end
            end
        end
    end)
    r.container = ok and "built" or ("error: " .. tostring(err):sub(1, 100))
    r.slots, r.time = made, time()
    if ok then holders[name] = { holder = holder, slots = made, dressed = r.dressed, container = r.container } end
    return holder
end

-- Puts the holder over your first Cleanse button, or hides it. Out of combat; the holder is the addon's own frame.
function C.place()
    local holder = C.holder
    if not holder or inCombat() then return end
    local button
    if settings().cleanse_overlay ~= false and C.bound == C.spell() then
        local map = R.buttonMap and R.buttonMap() or {}
        button = (map[C.bound] or {})[1]
    end
    if button == C.button and holder:IsShown() == (button ~= nil) then return end
    C.button = button
    holder:ClearAllPoints()
    if button then
        holder:SetAllPoints(button)
        holder:Show()
    else
        holder:Hide()
    end
end

local events = CreateFrame("Frame")
C.events = events
for _, event in ipairs({ "PLAYER_ENTERING_WORLD", "PLAYER_REGEN_ENABLED" }) do
    pcall(events.RegisterEvent, events, event)
end
function C.refresh()
    if inCombat() then return end
    C.started = true
    if C.holder and C.bound ~= C.spell() then
        C.holder:Hide()
        C.holder, C.bound, C.button = nil, nil, nil
    end
    if C.holder then C.place() else C.build() end
end
events:SetScript("OnEvent", C.refresh)
