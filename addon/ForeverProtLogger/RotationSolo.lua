-- The order for playing alone, and outdoors beside one priest. R.profile then hands these orders to the panel in place of the
-- installed ones for 1 and for 2-4 enemies. In a dungeon beside one priest the installed order for 2-4 enemies also gets
-- Consecration, last. In any other group, and whenever the client doesn't say plainly which it is, nothing here is used.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local FURY, CRUSADER, SHIELD, GROUND, HAMMER = L.FURY, L.CRUSADER, L.SHIELD, L.GROUND, L.HAMMER
local JUDGE, SWIFT, STRIKE = L.JUDGE, L.SWIFT, L.STRIKE
local call, plainNumber, plainString, settings, secret = L.call, L.plainNumber, L.plainString, L.settings, L.secret
local S = {}
R.soloPlay = S

-- Simulated on 24 December 2026 at level 54 (snapshot 324) with research/solo_play.py: twelve fights in a row against
-- outdoor enemies up to three levels below you, mana, health and cooldowns carried along (research/docs/solo-play.md).
-- Not confirmed by recorded fights played this way. Between 2 and 4 enemies these orders are faster than the installed one,
-- also when enemies hit 1.3 and 1.6 times as hard, and no less safe overall (the same page has the deaths).
-- Beside a priest, simulated on 26 December 2026 at level 55 with the enemies, pauses and priest of 15 fights in the Blasted
-- Lands: 26.1 s of fighting and sitting a fight against 29.6 s with the group order, with the same health left
-- (research/docs/duo-play.md). The priest was played as Shadow, as logged, and as a healer.
S.ORDERS = {
    ["1 attacker"] = { CRUSADER, JUDGE, SWIFT, SHIELD, STRIKE, FURY, GROUND, HAMMER },
    ["2-4 attackers"] = { CRUSADER, JUDGE, SWIFT, SHIELD, STRIKE, FURY, GROUND },
}
-- Consecration and Hammer of Wrath are worth their mana only while this share of your maximum is left after the cast.
-- Against 30%, 40% saves 0.4 s a fight on one enemy and 0.5 s on two with 20 s between fights. With 60 s, and against 3 or
-- 4 enemies, the two are within 0.3 s or can't be told apart.
S.LEAVE = { ["1 attacker"] = 0.40, ["2-4 attackers"] = 0.40 }
S.AURA = "Retribution Aura"
-- The study has no elites. The recorded fights it was checked on were against enemies this many or more levels below you,
-- so an elite nearer to your level keeps the installed order.
S.ELITE_BELOW = 6
local ELITE = { elite = true, rareelite = true, worldboss = true }

-- True only when the client says plainly that you are in no group.
function S.alone()
    return call("grouped", IsInGroup) == false
end

-- Who is with you outdoors or in a dungeon: "ALONE", the class of the one other player, or false in a larger group and in any
-- other instance. Nil when the client hides an answer. The second value is true in a dungeon.
local function readCompany()
    local _, kind = call("solo_instance", IsInInstance)
    if not plainString(kind) then return nil end
    local dungeon = kind == "party"
    if kind ~= "none" and not dungeon then return false end
    local grouped = call("grouped", IsInGroup)
    if grouped == false then return "ALONE", dungeon end
    local raid, n = call("raid", IsInRaid), call("party_size", GetNumSubgroupMembers)
    if grouped == nil or raid == nil or not plainNumber(n) then return nil end
    if raid or n ~= 1 then return false, dungeon end
    local _, class = call("solo_partner", UnitClass, "party1")
    if plainString(class) then return class, dungeon end
end

-- The last plain answer stands while the client hides one in combat. A loading screen or a change of the group ends it.
local company, inside
local function look()
    local seen, dungeon = readCompany()
    if seen ~= nil then company, inside = seen, dungeon end
end

-- Who is with you outdoors, as above. False inside any instance.
function S.company()
    look()
    return not inside and company
end

-- Whether you are in a dungeon with one other player, a priest.
function S.duoDungeon()
    look()
    return inside and company == "PRIEST" or false
end

-- Whether the solo orders fit who is with you. Only a priest was simulated from logs. Made-up partners who only deal damage gain
-- as well, but nobody has simulated a second tank or a partner whose crowd control Consecration would break.
function S.fits()
    return S.alone() or S.company() == "PRIEST"
end

-- Whether your target is an elite near your level.
function S.eliteTarget()
    if not ELITE[call("solo_class", UnitClassification, "target")] then return false end
    local level, own = call("solo_level", UnitLevel, "target"), call("own_level", UnitLevel, "player")
    -- A level the client doesn't give, or shows as -1 (a skull), counts as near.
    return not plainNumber(level) or not plainNumber(own) or level < 1 or level > own - S.ELITE_BELOW
end

local function strongElite()
    local p = R.pull
    if p and p.elite then return true end
    local strong = S.eliteTarget()
    if p and strong then p.elite = true end
    return strong
end

-- The solo copy of each installed pack profile it replaces. It keeps the label, so records name the pull size as before.
-- Orders for 5 or more enemies and for bosses have no solo copy: alone against five, about one
-- simulated fight in twenty ends in death with either order.
function S.build(profiles, spells)
    local out = {}
    for _, profile in ipairs(profiles) do
        local order = profile.kind == "pack" and S.ORDERS[profile.label]
        if order then
            local priority = {}
            for _, name in ipairs(order) do
                if spells[name] then priority[#priority + 1] = name end
            end
            out[profile] = { kind = "pack", label = profile.label, min = profile.min, max = profile.max, solo = true,
                priority = priority, leave = S.LEAVE[profile.label], aura = S.AURA, pulls = profile.pulls,
                exorcism = profile.exorcism, lower_ranks = {}, reserve_shield = false }
        end
    end
    return out
end

-- The installed order for 2-4 enemies leaves Consecration out, for a full group. With one priest in a dungeon it pays. Simulated
-- on 28 December 2026 on the 22 pulls of a Blackrock Depths visit with a priest, mana carried from pull to pull: 12.6 +/- 0.4%
-- more threat, 2.3 +/- 0.4% less time and 4.1 +/- 1.1% less survival cost (docs/parser-validation.md, "Consecration in a two-player
-- dungeon"). In five
-- full-group runs it made no measurable difference to survival. It goes last, so nothing else waits for it.
S.DUO = "2-4 attackers"
local function withGround(profile)
    local out, priority = {}, {}
    for k, v in pairs(profile) do out[k] = v end
    for i, name in ipairs(profile.priority) do
        if name == GROUND then return profile end
        priority[i] = name
    end
    priority[#priority + 1] = GROUND
    out.priority = priority
    return out
end

-- The dungeon copy of the installed 2-4 profile and of each of its plans, by the installed profile it replaces.
function S.buildDuo(profiles, spells)
    local out = {}
    if not spells[GROUND] then return out end
    local function plans(variants)
        local copies = {}
        for objective, plan in pairs(variants) do copies[objective] = withGround(plan) end
        return copies
    end
    for _, profile in ipairs(profiles) do
        if profile.kind == "pack" and profile.label == S.DUO then
            local copy = withGround(profile)
            if copy ~= profile then
                if profile.variants then copy.variants = plans(profile.variants) end
                if profile.encounterVariants then copy.encounterVariants = plans(profile.encounterVariants) end
                if profile.openingVariants then
                    copy.openingVariants = {}
                    for pct, variants in pairs(profile.openingVariants) do copy.openingVariants[pct] = plans(variants) end
                end
                out[profile] = copy
            end
        end
    end
    return out
end

-- The profile to follow in place of the installed one. A goal chosen in settings keeps the installed orders.
function S.follow(profile, d)
    if (settings().objective or "auto") ~= "auto" then return profile end
    local own, duo = d.solo and d.solo[profile], d.duo and d.duo[profile]
    if duo and S.duoDungeon() then return duo end
    if own and S.fits() and not strongElite() then return own end
    return profile
end

-- The mana share above which the costly spell of `rule` may be cast: the share to leave and the spell's own cost.
-- The client hides your mana, so this share goes to the client, which draws the cue above it.
local COST_SHARE = 0.17         -- of maximum mana, Consecration at level 54, for when a price or the maximum can't be read
local lastCap
local function price(rule)
    if plainNumber(rule.cost) then return rule.cost end
    if rule.price == nil then
        local ok, costs = pcall(C_Spell and C_Spell.GetSpellPowerCost, rule.spell_id)
        local c = ok and not secret(costs) and type(costs) == "table" and costs[1]
        rule.price = type(c) == "table" and plainNumber(c.cost) and c.cost or false
    end
    return rule.price
end
function S.share(profile, rule)
    local cap = call("solo_cap", UnitPowerMax, "player", 0)
    if plainNumber(cap) and cap > 0 then lastCap = cap else cap = lastCap end
    local cost = price(rule)
    local share = profile.leave + (cap and cost and cost / cap or COST_SHARE)
    return math.min(0.95, math.ceil(share * 100 - 0.001) / 100)
end

-- Your mana on a curve, as a colour that only the client can read.
function S.mana(curve) return UnitPowerPercent("player", 0, false, curve) end

-- Colours the marked buttons and the panel's cover again after each change of your mana.
function S.color()
    if not R.solo then return end
    for _, g in pairs(R.glows) do
        if g.mana then pcall(g.Paint, g, S.mana) end
    end
    local view = R.view
    if view and view.paintCover then pcall(view.paintCover) end
end

local events = CreateFrame("Frame")
S.events = events
pcall(events.RegisterUnitEvent, events, "UNIT_POWER_UPDATE", "player")
pcall(events.RegisterEvent, events, "GROUP_ROSTER_UPDATE")
pcall(events.RegisterEvent, events, "PLAYER_ENTERING_WORLD")
events:SetScript("OnEvent", function(_, event)
    if event == "UNIT_POWER_UPDATE" then S.color()
    else company, inside, R.dirty, R.auras_changed = nil, nil, true, true end
end)
