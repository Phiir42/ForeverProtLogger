-- The order for playing alone. When you are not in a group, R.profile hands these orders to the panel in place of the
-- installed ones for 1 and for 2-4 enemies. In a group, and whenever the client doesn't say that you have none, nothing here
-- is used.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local FURY, CRUSADER, SHIELD, GROUND, HAMMER = L.FURY, L.CRUSADER, L.SHIELD, L.GROUND, L.HAMMER
local JUDGE, SWIFT, STRIKE = L.JUDGE, L.SWIFT, L.STRIKE
local call, plainNumber, settings, secret = L.call, L.plainNumber, L.settings, L.secret
local S = {}
R.soloPlay = S

-- Simulated on 24 December 2026 at level 54 (snapshot 324) with research/solo_play.py: twelve fights in a row against
-- outdoor enemies up to three levels below you, mana, health and cooldowns carried along (research/docs/solo-play.md).
-- Not confirmed by recorded fights played this way. Between 2 and 4 enemies these orders are faster than the installed one,
-- also when enemies hit 1.3 and 1.6 times as hard, and no less safe overall (the same page has the deaths).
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

local function strongElite()
    local p = R.pull
    if p and p.elite then return true end
    if not ELITE[call("solo_class", UnitClassification, "target")] then return false end
    local level, own = call("solo_level", UnitLevel, "target"), call("own_level", UnitLevel, "player")
    -- A level the client doesn't give, or shows as -1 (a skull), counts as near.
    local strong = not plainNumber(level) or not plainNumber(own) or level < 1 or level > own - S.ELITE_BELOW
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

-- The profile to follow in place of the installed one. A goal chosen in settings keeps the installed orders.
function S.follow(profile, d)
    local own = d.solo and d.solo[profile]
    if own and (settings().objective or "auto") == "auto" and S.alone() and not strongElite() then return own end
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
events:SetScript("OnEvent", function(_, event)
    if event == "GROUP_ROSTER_UPDATE" then R.dirty, R.auras_changed = true, true
    else S.color() end
end)
