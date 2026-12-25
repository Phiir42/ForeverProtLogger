-- ForeverProtLogger: the trinkets for a whole dungeon run. The PC picks one pair for every pull size, and for an item
-- with a use on a long cooldown a third trinket to wear while it cools (run_trinkets in the score table,
-- model/run_trinkets.py). This file says which of the two to put on now, out of combat. The panel, the preparation page,
-- and the equipment page show it. Nothing here equips anything.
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
