-- ForeverProtLogger: the trinkets for a whole dungeon run. The PC picks one pair for every pull size, and for an item
-- with a use on a long cooldown a third trinket to wear while it cools (run_trinkets in the score table,
-- model/run_trinkets.py). This file says which of the two to put on now, out of combat. The panel, the preparation page,
-- and the equipment page show it. The end of the file highlights your own macro that exchanges two trinkets, whatever the
-- PC's plan is. Nothing here equips anything.
local _, ns = ...
local T = {}
ns.trinkets = T

-- Put the item back when this much of its cooldown is left. An equipped item can't be used for 30 s, and between pulls you
-- need a moment to act. Simulated on 8 dungeon visits, 30, 60 and 120 s give the same result (docs/parser-validation.md).
T.BACK = 60
-- A judgement: with less than this left, two changes for the rest of the cooldown aren't worth asking for.
T.WORTH = 180
local SLOTS = { 13, 14 }
-- The rotation objective in the settings, as the gear tables name it (GOALS in ItemScores.lua).
local GOAL = { speed = "damage", sustain = "mana", threat = "threat", survival = "survival" }

local function secret(v) return issecretvalue ~= nil and issecretvalue(v) end
local function read(fn, ...)
    if type(fn) ~= "function" then return end
    local ok, a, b, c = pcall(fn, ...)
    if not ok or secret(a) or secret(b) or secret(c) then return end
    return a, b, c
end
local function lib(name) return C_Item and C_Item[name] end

-- The gear goal of the objective in use.
function T.goal()
    local R = ns.rotation and ns.rotation.R
    return R and GOAL[R.savedSettings().objective] or "balanced"
end

-- The installed table's plan for a goal when it has a third trinket, else nil: { wear, use, fill, seconds, gain }.
function T.plan(goal)
    local cache = FPLGearScores
    local plans = type(cache) == "table" and cache.run_trinkets
    local plan = type(plans) == "table" and plans[goal]
    if type(plan) ~= "table" or type(plan.use) ~= "table" or type(plan.fill) ~= "table" then return nil end
    local guid = read(UnitGUID, "player")
    if guid ~= nil and guid ~= cache.character_guid then return nil end
    return plan
end

-- Seconds until an item's use is ready, or nil when the client doesn't say. It answers for items in the bags too.
local function cooldown(id)
    local start, seconds, enabled = read(lib("GetItemCooldown"), id)
    if type(start) ~= "number" or type(seconds) ~= "number" or enabled == false or enabled == 0 then return nil end
    return math.max(0, start + seconds - GetTime())
end

-- The change to make now, out of combat: { slot, to, from, back }, with `to` and `from` as { item, name } and `back` when
-- it brings back the item with the use. Or nil, and true while the third trinket is on as planned. The table is the
-- same one on the next call.
local due = {}
function T.due(goal)
    local plan = T.plan(goal or T.goal())
    if not plan or read(InCombatLockdown) ~= false then return nil end
    local use, fill = plan.use, plan.fill
    local useSlot, fillSlot
    for _, slot in ipairs(SLOTS) do
        local id = read(GetInventoryItemID, "player", slot)
        if id == use.item then useSlot = slot elseif id == fill.item then fillSlot = slot end
    end
    if (useSlot == nil) == (fillSlot == nil) then return nil end
    local left = cooldown(use.item)
    if not left then return nil end
    if useSlot and left < T.WORTH then return nil end
    if fillSlot and left > T.BACK then return nil, true end
    local to = useSlot and fill or use
    local bags = read(lib("GetItemCount"), to.item)
    if type(bags) ~= "number" or bags < 1 then return nil end
    due.slot, due.to, due.from, due.back = useSlot or fillSlot, to, useSlot and use or fill, fillSlot ~= nil
    return due
end

-- The panel's line between dungeon pulls, or nil. Each text is joined once.
local texts = {}
function T.line()
    if read(IsInInstance) ~= true then return nil end
    local now = T.due()
    if not now then return nil end
    local name = now.to.name
    texts[name] = texts[name] or (now.back and "Put back: " or "Put on: ") .. name
    return texts[name]
end

-- Whether the only change from the trinkets that a score table was built with (item IDs of slots 13 and 14) is the
-- planned one, in either direction.
function T.exchanged(cache)
    if type(cache.run_trinkets) ~= "table" then return false end
    local built, now = {}, {}
    for i, slot in ipairs(SLOTS) do
        local worn = cache.equipped[slot]
        built[i] = type(worn) == "table" and type(worn.key) == "string" and tonumber(worn.key:match("^item:(%d+)")) or 0
        now[i] = read(GetInventoryItemID, "player", slot) or 0
    end
    for _, plan in pairs(cache.run_trinkets) do
        if type(plan) == "table" and type(plan.use) == "table" and type(plan.fill) == "table" then
            local use, fill = plan.use.item, plan.fill.item
            for i = 1, 2 do
                for j = 1, 2 do
                    if built[3 - i] == now[3 - j] and (built[i] == use and now[j] == fill
                        or built[i] == fill and now[j] == use) then return true end
                end
            end
        end
    end
    return false
end

-- Your macro that exchanges two trinkets ------------------------------------------------------------------
-- It compares what is left of an item's cooldown with a number of seconds and equips that item or a filler:
--   C_Item.EquipItemByName(s+d-GetTime()>60 and "Filler" or "Item with the use",13), after C_Item.GetItemCooldown(10455)
-- Its button is gold out of combat while a press makes the exchange that is due: the filler on after the use, and the item
-- with the use back on. The macro's own text gives both items and the seconds, so the highlight follows the macro for any
-- trinket.

local READ = {}         -- a macro's text -> { item, back, fill }, or false for any other macro
local function exchange(text)
    local found = READ[text]
    if found == nil then
        local item = tonumber(text:match("GetItemCooldown%(%s*(%d+)%s*%)"))
        found = item and text:find("EquipItemByName", 1, true)
            and { item = item, back = tonumber(text:match("GetTime%(%)%s*>%s*(%d+)")) or T.BACK,
                  fill = text:match(">%s*%d+%s+and%s+[\"']?(.-)[\"']?%s+or%s") } or false
        READ[text] = found
    end
    return found
end

local function exchangeOn(R, macro)
    local text = R.macroBody(macro)
    return text and exchange(text) or nil
end

local function carried(item)
    local count = read(lib("GetItemCount"), item)
    return type(count) == "number" and count > 0
end

-- The macro names its filler, by name or item ID. A macro written in another way has none that can be checked.
local function fillerReady(fill)
    if not fill then return true end
    for _, slot in ipairs(SLOTS) do
        local link = read(GetInventoryItemLink, "player", slot)     -- the count includes what you wear
        if type(link) == "string" and (link:match("%[(.-)%]") == fill or link:match("item:(%d+)") == fill) then return false end
    end
    return carried(tonumber(fill) or fill)
end

-- The exchange that a press makes now, "back" or "fill", or nil. Then the seconds until that changes, if waiting changes it.
local function exchangeDue(swap)
    local left = cooldown(swap.item)
    if not left then return nil end
    for _, slot in ipairs(SLOTS) do
        if read(GetInventoryItemID, "player", slot) == swap.item then
            local least = math.max(T.WORTH, swap.back)
            if left <= least or not fillerReady(swap.fill) then return nil end
            return "fill", left - least
        end
    end
    if not carried(swap.item) then return nil end
    if left <= swap.back then return "back" end
    return nil, left - swap.back
end

local fighting = false  -- the start of combat is announced before the client's own lock
local lit, wake = {}, nil
-- Lights the macros whose exchange is due, and clears the rest.
function T.light()
    local R = ns.rotation and ns.rotation.R
    if not R or not R.buttonMap then return end
    local s, soon = R.savedSettings(), nil
    for button in pairs(lit) do lit[button] = false end
    if not fighting and read(InCombatLockdown) == false and s.buttons ~= false and s.use_items ~= false then
        R.buttonMap()
        for button, macro in pairs(R.macroBar) do
            local swap = exchangeOn(R, macro)
            if swap then
                local now, wait = exchangeDue(swap)
                if now then lit[button] = true end
                if wait then soon = math.min(soon or wait, wait) end
            end
        end
    end
    for button, on in pairs(lit) do
        R.light(button, "swap", on and "gold" or nil)
        if not on then lit[button] = nil end
    end
    -- The end of the wait has no event. One timer is enough: an earlier one looks again and sets the next.
    local at = soon and GetTime() + soon + 0.1
    if at and (not wake or at < wake - 1) and C_Timer and C_Timer.After then
        wake = at
        C_Timer.After(soon + 0.1, function()
            if wake == at then wake = nil end
            T.lightSoon()
        end)
    end
end

-- One press or a new bar brings several events: look once, after the files that listen to the same ones.
local pending = false
local function look()
    pending = false
    local ok, err = pcall(T.light)
    if not ok then T.error = tostring(err) end
end
function T.lightSoon()
    if pending or fighting then return end
    if not (C_Timer and C_Timer.After) then return look() end
    pending = true
    C_Timer.After(0.1, look)
end

-- What /fpl rotation check says about these macros.
function T.checkMacros(say)
    local R = ns.rotation.R
    local seen = {}
    for _, macro in pairs(R.macroBar) do
        local swap = not seen[macro] and exchangeOn(R, macro)
        seen[macro] = true
        if swap then
            local now, wait = exchangeDue(swap)
            say(string.format("Trinket macro %d: item %d, back on at %d s, filler %s. %s", macro, swap.item, swap.back,
                swap.fill or "not found", now == "back" and "A press puts the item on now."
                    or now and "A press puts the filler on now." or wait and string.format("Back on in %d s.", math.ceil(wait))
                    or "Nothing to exchange, an item isn't in your bags, or the cooldown can't be read."))
        end
    end
    if T.error then say("Trinket macro error: " .. T.error) end
end

local events = CreateFrame("Frame")
for _, event in ipairs({ "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_ENTERING_WORLD",
    "PLAYER_EQUIPMENT_CHANGED", "BAG_UPDATE_DELAYED", "BAG_UPDATE_COOLDOWN", "ACTIONBAR_SLOT_CHANGED",
    "ACTIONBAR_PAGE_CHANGED", "UPDATE_BONUS_ACTIONBAR", "UPDATE_MACROS" }) do
    pcall(events.RegisterEvent, events, event)
end
events:SetScript("OnEvent", function(_, event)
    if event == "PLAYER_REGEN_DISABLED" then
        fighting = true
        look()
    else
        if event == "PLAYER_REGEN_ENABLED" then fighting = false end
        T.lightSoon()
    end
end)
