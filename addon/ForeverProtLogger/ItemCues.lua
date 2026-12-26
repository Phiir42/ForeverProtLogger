-- ForeverProtLogger: when to drink an emergency potion or use a worn item. The item's action bar button takes a
-- highlight and the panel shows its icon, only while the item is ready and the moment is worth it. Red is a health
-- potion. Gold is a worn item to use now: its rule below says so and it costs no global cooldown, so it goes with the
-- cast the panel shows. Blue is something to consider: a mana potion, an item that restores mana, an item that is only
-- ready, or one that would take the global cooldown or a place that another gold item has. The client hides your
-- health and mana in combat, so those cues are coloured by the client on a step curve, as in Emergency.lua. The other
-- worn items go by the number of enemies on you, which dungeons leave readable. Display only: nothing is used.
local _, ns = ...
local L = ns.rotation
local R = L and L.R
local E = R and R.emergency
if not E then return end
local I = {}
R.itemCues = I
local secret, note, plainNumber, settings = L.secret, L.note, L.plainNumber, L.settings

-- Potions share one cooldown (config/consumables.yaml: 120 s; levels and amounts from the same file). The first one
-- that you carry and may drink gives the cue.
I.POTIONS = {
    health = { { 13446, 45, "Major Healing Potion" }, { 18253, 50, "Major Rejuvenation Potion" },
        { 3928, 35, "Superior Healing Potion" } },
    mana = { { 13444, 49, "Major Mana Potion" }, { 13443, 41, "Superior Mana Potion" } },
}
local POTION_SECONDS = 120
-- Simulated on 8 recorded visits, 357 pulls (docs/parser-validation.md, "When to prompt for a potion"): a healing potion
-- under 20% is drunk 0.5 times a visit, under 30% 1.3 times and under 50%, which saves the most, 3.5 times. Deaths do
-- not tell them apart. 30% is a judgement: it stays an emergency, comes before Lay on Hands at 25% and leaves more time
-- to press than the simulator's half second. A mana potion gains the same at every share from 20 to 60%.
I.HEALTH_SHARE, I.MANA_SHARE = 0.30, 0.20
-- Worn items with a use effect that the gear scores count (model/item_effects.py; tests/test_item_cues.py compares this
-- list with the item lists in config/candidates). seconds: the cooldown on the tooltip. rule: when the use is worth it.
--   crowd  CROWD enemies on you for HOLD seconds, or BOSS_WAIT seconds into a boss pull: area damage and defensive
--          effects
--   fight  two enemies for HOLD seconds, or a boss: damage and buffs on your target
--   ready  whenever it is ready in a pull: the scores count a cooldown under 5 minutes that way
--   mana   under GEAR_MANA_SHARE of maximum mana
-- few: outdoors, alone or as two, it is also worth it against FEW enemies or an elite.
I.GEAR = {
    [10455] = { name = "Chained Essence of Eranikus", seconds = 600, rule = "crowd", few = true },
    [13382] = { name = "Cannonball Runner", seconds = 300, rule = "crowd" },
    [13143] = { name = "Mark of the Dragon Lord", seconds = 1800, rule = "crowd" },
    [13164] = { name = "Heart of the Scale", seconds = 1800, rule = "crowd" },
    [15873] = { name = "Ragged John's Neverending Cup", seconds = 600, rule = "crowd" },
    [15867] = { name = "Prismcharm", seconds = 300, rule = "crowd" },
    [280060] = { name = "Lucky Shovelnose Tuft", seconds = 300, rule = "crowd" },
    [280074] = { name = "Scalding Flamehoof", seconds = 300, rule = "crowd" },
    [18370] = { name = "Vigilance Charm", seconds = 360, rule = "crowd" },
    [18340] = { name = "Eidolon Talisman", seconds = 360, rule = "crowd" },
    [13966] = { name = "Mark of Tyranny", seconds = 300, rule = "crowd" },
    [17759] = { name = "Mark of Resolution", seconds = 300, rule = "crowd" },
    [272440] = { name = "Defender's Grip Stabilizer", seconds = 360, rule = "crowd" },
    [280071] = { name = "Flamebreak Talisman", seconds = 300, rule = "fight" },
    [13965] = { name = "Blackhand's Breadth", seconds = 300, rule = "fight" },
    [13171] = { name = "Smokey's Lighter", seconds = 90, rule = "ready" },
    [11819] = { name = "Second Wind", seconds = 900, rule = "mana" },
    [11832] = { name = "Burst of Knowledge", seconds = 360, rule = "mana" },
    [18371] = { name = "Mindtap Talisman", seconds = 420, rule = "mana" },
}
-- LOG, 24 December 2026: the rules replayed on the 16 dungeon visits behind the scores' uses per pull
-- (model/item_effects.USE_POLICY; 369 pulls, 1 to 19 December) with the cloud of Chained Essence of Eranikus. This one
-- gives 44 uses, as many as the scores' rule, 0.237 a boss pull and 0.176 a pull of 5 or more against the 0.184 and
-- 0.196 that the scores count, and 1,216 ticks against 1,395. Without the boss part it is 33 uses and 1,153 ticks.
-- That the same rule fits the defensive items is a judgement: the scores spend those mostly on 5 or more too.
I.CROWD, I.HOLD, I.BOSS_WAIT = 5, 2, 5
-- Simulated on 26 December 2026 for questing at level 55 (research/trinket_routes.py): used from 2 enemies, Chained Essence of
-- Eranikus saves 1.3% of all time alone and 1.6% beside a priest. Kept for 2 enemies it is 0.3% faster than used on a
-- single ordinary one. On an elite, used at once is 3.4% faster alone and 1.0% beside a priest.
I.FEW = 2
-- A judgement: half of the maximum leaves room for the restore, and pulls that end near it are common.
I.GEAR_MANA_SHARE = 0.50

local QUESTION = "Interface\\Icons\\INV_Misc_QuestionMark"
local MANA = 0          -- Enum.PowerType.Mana

-- The cues that can come up with what you carry and wear: a potion of each kind first, then the worn items. A cue with
-- a share is coloured by the client, so the recorder is told that it was armed, not that it was seen.
local ALL, cues = {}, {}
I.cues = cues
local function cueFor(id, name, kind, share)
    local cue = ALL[id .. kind]
    if not cue then
        -- The panel's row (V.offer) as well. A lower order comes first: health before mana by the share, then worn items.
        cue = { id = id, source = kind, share = share, kind = kind == "health" and "red" or "blue", title = name,
            order = share and share * 100, key = "item " .. id,
            recordKey = (share and "armed " or "button ") .. name }
        ALL[id .. kind] = cue
    end
    return cue
end

local function read(fn, ...)
    if type(fn) ~= "function" then return end
    local ok, a, b, c = pcall(fn, ...)
    if not ok or secret(a) or secret(b) or secret(c) then return end
    return a, b, c
end
local function lib(name) return C_Item and C_Item[name] end

-- The spell a use casts, for telling your own use apart when the client hides the item's cooldown.
local function learn(cue)
    if not cue.spell then
        local _, spell = read(lib("GetItemSpell"), cue.id)
        cue.spell = plainNumber(spell) and spell or nil
    end
    if not cue.image then cue.image = read(lib("GetItemIconByID"), cue.id) end
    cue.icon = cue.image or QUESTION
    -- The second result of the base cooldown is the global cooldown that the use takes. Unknown counts as one.
    if cue.source == "gear" and cue.free == nil and cue.spell then
        local _, gcd = read(GetSpellBaseCooldown, cue.spell)
        if plainNumber(gcd) then cue.free = gcd == 0 end
    end
end

local carried = {}      -- the last readable count of each potion
local function potion(kind)
    local level = read(UnitLevel, "player")
    for _, p in ipairs(I.POTIONS[kind]) do
        local count = read(lib("GetItemCount"), p[1])
        if plainNumber(count) then carried[p[1]] = count end
        if (carried[p[1]] or 0) > 0 and plainNumber(level) and level >= p[2] then
            return cueFor(p[1], p[3], kind, kind == "health" and I.HEALTH_SHARE or I.MANA_SHARE)
        end
    end
end

local MANA_LOW, READY = string.format("Mana under %d%%", I.GEAR_MANA_SHARE * 100), "Ready to use"
local GROUPED, BOSS, ELITE = "Enemies grouped", "Boss fight", "Elite enemy"
-- Reads the bags and the worn items again: after a change of either or of a setting, and at the start of a pull.
function I.gather()
    for i = #cues, 1, -1 do cues[i] = nil end
    local s = settings()
    if s.health_potion ~= false then cues[1] = potion("health") end
    if s.mana_potion == true then cues[#cues + 1] = potion("mana") end
    for i = 1, #cues do
        local cue = cues[i]
        cue.seconds, cue.group = POTION_SECONDS, "potion"
        if cue.count ~= carried[cue.id] then
            cue.count = carried[cue.id]
            cue.sub = string.format("%s under %d%%, %d in bags", cue.source == "health" and "Health" or "Mana",
                math.floor(cue.share * 100 + 0.5), cue.count)
        end
    end
    if s.use_items ~= false then
        for slot = 1, 18 do
            local id = read(GetInventoryItemID, "player", slot)
            local item = I.GEAR[id]
            if item then
                local mana = item.rule == "mana"
                local cue = cueFor(id, item.name, mana and "mana" or "gear", mana and I.GEAR_MANA_SHARE or nil)
                cue.seconds, cue.group, cue.rule, cue.few = item.seconds, id, item.rule, item.few
                cue.sub, cue.order = mana and MANA_LOW or READY, (mana and cue.share * 100 or 60) + slot / 100
                cues[#cues + 1] = cue
            end
        end
    end
    for _, cue in ipairs(cues) do learn(cue) end
end

-- Ready by the client's item cooldown when it is readable, else by your own last use. An item whose cooldown has not
-- started yet (the third result is false) can't be used again.
I.used = {}
local function ready(cue, now)
    local start, seconds, enabled = read(lib("GetItemCooldown"), cue.id)
    if plainNumber(start) and plainNumber(seconds) then
        note("item_cooldown", "plain")
        return enabled ~= false and enabled ~= 0 and (seconds <= 1.5 or start + seconds <= now)
    end
    note("item_cooldown", "hidden")
    local used = I.used[cue.group]
    return not used or now - used >= cue.seconds
end

-- Since when at least this many enemies have been on you, in the pull `pull`.
local since, LIMITS = {}, { I.FEW, I.CROWD }
local function held(n, now)
    return since[n] ~= nil and now - since[n] >= I.HOLD
end
local function count(now)
    local p = R.pull
    if since.pull ~= p then since.pull, since[I.FEW], since[I.CROWD] = p, nil, nil end
    local n = p and p.attackers or 0
    for _, limit in ipairs(LIMITS) do
        since[limit] = n >= limit and (since[limit] or now) or nil
    end
    return n
end

-- An elite you are fighting outdoors, alone or as two.
local function elite(cue, attackers)
    local S = R.soloPlay
    return cue.few and attackers > 0 and S and S.company() and S.eliteTarget()
        and read(UnitAffectingCombat, "target") ~= false or false
end

local function worth(cue, now, attackers)
    if cue.share then return true end                       -- the client decides on the hidden share
    if cue.rule == "ready" then return attackers > 0 end
    if cue.rule == "fight" then return R.pull.boss == true or held(I.FEW, now) end
    if cue.few and held(I.FEW, now) and R.soloPlay and R.soloPlay.company() or elite(cue, attackers) then return true end
    return held(I.CROWD, now) or R.pull.boss == true and attackers > 0 and now - R.pull.began >= I.BOSS_WAIT
end

-- Drawing ------------------------------------------------------------------------------------------------

local function mana(curve) return UnitPowerPercent("player", MANA, false, curve) end
local function reader(cue) return cue.source == "health" and E.health or mana end

-- The buttons marked now: button -> its cue. An armed cue stands on the button's highlight until it is taken away.
I.want, I.armed = {}, {}

-- Colours what is armed now; runs on every change of your health or mana.
function I.color()
    for button, cue in pairs(I.armed) do
        local g = R.glows[button]
        if not pcall(g.Paint, g, reader(cue)) then note("item_cues", "no colour") end
    end
    for _, cue in ipairs(cues) do
        if cue.share and cue.offered then E.recolor(cue.key, cue, reader(cue)) end
    end
end

-- Gold for the first worn item to use now that costs no global cooldown, while the panel shows no other cast beside the
-- main one; at most one main cast and one beside it are gold. Everything else that is not armed is blue.
local paired, NONE = false, {}
local function grade(attackers)
    local taken = paired
    for _, cue in ipairs(cues) do
        if cue.on and not cue.share then
            local kind = "blue"
            note("item_gcd", cue.free == nil and "hidden" or cue.free and "none" or "takes one")
            if not taken and cue.free and cue.rule ~= "ready" then kind, taken = "gold", true end
            local sub = cue.rule == "ready" and READY or R.pull.boss == true and BOSS
                or attackers < I.FEW and ELITE or GROUPED
            if kind ~= cue.kind or sub ~= cue.sub then
                E.offer(cue.key, cue, false)                -- offered again below with the new colour and line
                cue.kind, cue.sub = kind, sub
            end
        end
    end
end

-- Whether the panel shows a cast beside the main one. RotationCues.lua says so after each refresh.
function I.companion(on)
    if on == paired then return end
    paired = on
    if I.any then I.refresh() end
end

-- Which cues are on and where. `over` marks the end of the pull, whose event can arrive here first.
function I.refresh(now, over)
    if #cues == 0 and not I.any then return end
    now = now or GetTime()
    local want, attackers, UI = I.want, count(now), ns.ui
    local any = false
    for _, cue in ipairs(cues) do
        cue.on, cue.marked = R.pull ~= nil and not over and ready(cue, now) and worth(cue, now, attackers), false
        any = any or cue.on
    end
    I.any = any
    for button in pairs(want) do want[button] = nil end
    if any then grade(attackers) end
    if any and settings().buttons ~= false and R.buttonMap and UI then
        R.buttonMap()
        for _, cue in ipairs(cues) do
            for _, button in ipairs(cue.on and R.itemBar[cue.id] or NONE) do want[button], cue.marked = cue, true end
        end
    end
    for button in pairs(R.glows) do
        local cue = want[button]
        R.light(button, "item", cue and not cue.share and cue.kind or nil)
        if I.armed[button] and I.armed[button] ~= cue then
            R.glows[button]:Arm(nil)
            I.armed[button] = nil
        end
    end
    for button, cue in pairs(want) do
        if not cue.share then R.light(button, "item", cue.kind)
        elseif I.armed[button] ~= cue then
            local g = R.glowOf(button)
            if g then
                g:Arm(UI.armed(cue.share, cue.kind))
                I.armed[button] = cue
            end
        end
    end
    for _, cue in pairs(ALL) do
        E.offer(cue.key, cue, cue.on, cue.share and reader(cue))
        if R.cue then R.cue(cue.recordKey, cue.on == true and (cue.marked or E.onPanel(cue))) end
    end
    I.color()
end

-- From R.sample, twice a second in a pull: the count of enemies and the ends of cooldowns have no event.
function I.tick(now)
    local ok, err = pcall(I.refresh, now)
    if not ok then I.error = tostring(err); note("item_cues", "error") end
end

function I.reload()
    for _, cue in ipairs(cues) do cue.on = false end        -- one that leaves the list is off
    I.gather()
    I.refresh()
end

local events = CreateFrame("Frame")
I.events = events
for _, event in ipairs({ "UNIT_HEALTH", "UNIT_POWER_UPDATE", "UNIT_SPELLCAST_SUCCEEDED" }) do
    pcall(events.RegisterUnitEvent, events, event, "player")
end
for _, event in ipairs({ "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_ENTERING_WORLD", "PLAYER_LEVEL_UP",
    "PLAYER_EQUIPMENT_CHANGED", "BAG_UPDATE_DELAYED", "BAG_UPDATE_COOLDOWN" }) do
    pcall(events.RegisterEvent, events, event)
end
events:SetScript("OnEvent", function(_, event, _, _, spellID)
    if event == "UNIT_HEALTH" or event == "UNIT_POWER_UPDATE" then
        I.color()
    elseif event == "UNIT_SPELLCAST_SUCCEEDED" then
        if not plainNumber(spellID) then return end
        for _, cue in ipairs(cues) do
            if cue.spell == spellID then
                I.used[cue.group] = GetTime()
                I.refresh()
                return
            end
        end
    elseif event == "BAG_UPDATE_COOLDOWN" then
        I.refresh()
    elseif event == "PLAYER_REGEN_ENABLED" then
        I.refresh(nil, true)
    else
        I.reload()
    end
end)
