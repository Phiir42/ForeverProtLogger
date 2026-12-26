-- Which ability comes next: cooldowns, mana, target lifetime, threat pressure, seal and Consecration choices, and R.pick.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local FURY, CRUSADER, WISDOM, SHIELD, GROUND = L.FURY, L.CRUSADER, L.WISDOM, L.SHIELD, L.GROUND
local JUDGE, SWIFT, STRIKE, HAMMER, SEALS = L.JUDGE, L.SWIFT, L.STRIKE, L.HAMMER, L.SEALS
local NEEDS_TARGET, secret, note, targetGUID, call = L.NEEDS_TARGET, L.secret, L.note, L.targetGUID, L.call
local plainNumber, plainString, settings = L.plainNumber, L.plainString, L.settings
local judgedSeal = L.judgedSeal

local JUDGEMENTS = { JUDGE, SWIFT }
local EXORCISM, HOLY_WRATH = L.EXORCISM, L.HOLY_WRATH
-- RotationSolo.lua says when these are worth their mana alone. Exorcism was not in that study and costs two thirds of
-- Consecration, so it follows the same rule.
local COSTLY = { [GROUND] = true, [HAMMER] = true, [EXORCISM] = true }

-- Exorcism damages only Undead and Demon targets (rank 4 tooltip, spell 10312). UnitCreatureType returns the
-- client's localized name; the English names are the ones the Forever client's saves showed.
local EXORCISM_TYPES = { Undead = true, Demon = true }
-- Inside an instance UnitCreatureType is secret in combat (Maraudon, 15 December 2026: every pull). The Undead and
-- Demon creatures of the dungeons of levels 43 to 62 by creature ID, from config/creature_types.txt (Wowhead's WoW
-- Forever zone pages, read 15 December 2026); tests/test_rotation_display.py keeps the two equal. A target whose
-- type and GUID are both unreadable falls back on Exorcism's range answer (exorcismReach).
local EXORCISM_NPCS = {}
for _, id in ipairs({
    5267, 5270, 5271, 5711, 5712, 5713, 5714, 5715, 5716, 5717, 7272, 7276, 7286, 7786, 7796, 8317, 8318, 8324, 8477,
    8656, 8657, 8658, 8921, 8922, 8996, 9031, 9034, 9035, 9036, 9037, 9038, 9039, 9040, 9042, 9500, 9708, 10117,
    10261, 10263, 10381, 10382, 10383, 10384, 10385, 10387, 10388, 10389, 10390, 10391, 10393, 10394, 10405, 10406,
    10407, 10408, 10409, 10411, 10412, 10413, 10414, 10416, 10417, 10432, 10433, 10435, 10436, 10437, 10439, 10440,
    10463, 10464, 10478, 10480, 10481, 10482, 10485, 10486, 10487, 10488, 10489, 10491, 10495, 10498, 10499, 10500,
    10502, 10503, 10504, 10506, 10507, 10508, 10516, 10558, 10808, 10809, 10813, 10876, 10901, 11030, 11058, 11082,
    11121, 11142, 11143, 11197, 11200, 11258, 11263, 11439, 11446, 11451, 11452, 11453, 11454, 11455, 11456, 11457,
    11460, 11466, 11467, 11469, 11470, 11471, 11472, 11473, 11475, 11476, 11477, 11487, 11488, 11490, 11492, 11496,
    11551, 11598, 11622, 11790, 11791, 11792, 11859, 12216, 12217, 12236, 12238, 12242, 12243, 13276, 14354, 14358,
    14364, 14385, 14386, 14389, 14482, 14483, 14500, 14502, 14504, 14506, 14511, 14512, 14513, 14514, 14516, 14518,
    14519, 14520, 14521, 14684, 14690, 14695, 14861, 16066, 16093, 16101, 16102, 16103, 16104, 16119, 16120, 16387,
    218718, 221759, 221833, 221834, 221835, 221836, 221837, 224257, 224259, 224260, 224262, 228619, 243056, 243057,
    247198, 247206, 247234, 247235, 247248, 247249, 247412, 247432, 255247, 255347, 258668, 265155, 265223, 268677,
    268864
}) do EXORCISM_NPCS[id] = true end

-- Inside an instance the GUID is secret too, but C_Spell.IsSpellInRange for Exorcism still answers: a plain true or
-- false on a target Exorcism can hit and nil on any other. Ragefire Chasm, 17 December 2026 (workarounds.targets_instance,
-- 30 out-of-combat target reads matched to the combat log): plain on 3 of 3 Voidwalker Minion reads (Demon), nil on
-- the other 27 (Searing Blade cultists and enforcers, troggs, shamans, Taragaman). On 3 of those 27 Hammer of Wrath's
-- range answer, same 30 yards, was plain, so the nil comes from the target's type, not its distance. Holy Strike's
-- range answer flips plainly in combat in the same save (events_instance.reach), so the read works in a pull. On Undead
-- too: true in combat on an Unliving Atal'ai (Sunken Temple, 19 December 2026).
local function exorcismReach(d)
    -- Without an Exorcism place the rebuilt spells lack it; the learned rank still answers for Holy Wrath.
    local rule = d and d.spells[EXORCISM] or (R.book and R.book[EXORCISM])
    local id = type(rule) == "table" and rule.spell_id
    if not plainNumber(id) then return false end
    local answer = call("exorcism_range", C_Spell and C_Spell.IsSpellInRange, id, "target")
    return answer == true or answer == false
end

local lastGUID, lastFound      -- the last GUID looked up, so each pick doesn't parse it again
local function exorcismTarget(d)
    local kind = call("creature_type", UnitCreatureType, "target")
    if plainString(kind) then return EXORCISM_TYPES[kind] == true end
    local guid = targetGUID()
    if not guid then return exorcismReach(d) end
    note("creature_type_id", "used")
    if guid ~= lastGUID then
        local unit, id = guid:match("^(%a+)%-[^-]+%-[^-]+%-[^-]+%-[^-]+%-(%d+)%-")
        lastGUID = guid
        lastFound = (unit == "Creature" or unit == "Vehicle") and EXORCISM_NPCS[tonumber(id)] == true
    end
    return lastFound or exorcismReach(d)
end
-- Where live_encounters.with_exorcism puts it: "early" before the first of these, "last" at the end.
local AFTER_EXORCISM = { [STRIKE] = true, [GROUND] = true, [HAMMER] = true }
-- Where live_encounters.with_holy_wrath puts Holy Wrath, after Exorcism is in: "first" ahead of everything, "early"
-- before the first of these, "last" at the end.
local AFTER_WRATH = { [STRIKE] = true, [GROUND] = true, [HAMMER] = true, [EXORCISM] = true }
local withUndead = setmetatable({}, { __mode = "k" })   -- priority table -> the same order with Exorcism, Holy Wrath

-- order with `name` added at `place`, before the first ability of `after` for "early"; order itself when it has name.
local function insert(order, name, place, after)
    local out, placed = {}, false
    if place == "first" then out[1], placed = name, true end
    for _, n in ipairs(order) do
        if n == name then return order end
        if place == "early" and not placed and after[n] then out[#out + 1], placed = name, true end
        out[#out + 1] = n
    end
    if not placed then out[#out + 1] = name end
    return out
end

-- `order` as it is against an Undead or Demon target. The rotation reference (RotationView.lua) lists the same one.
function L.undeadOrder(profile, d, order)
    local exorcism = profile.exorcism and d.spells[EXORCISM] and profile.exorcism
    local wrath = profile.holy_wrath and d.spells[HOLY_WRATH] and profile.holy_wrath
    if not exorcism and not wrath then return order end
    local cached = withUndead[order]
    if cached then return cached end
    cached = order
    if exorcism then cached = insert(cached, EXORCISM, exorcism, AFTER_EXORCISM) end
    if wrath then cached = insert(cached, HOLY_WRATH, wrath, AFTER_WRATH) end
    withUndead[order] = cached
    return cached
end

-- The pull sizes whose order has Exorcism, in words, or nil when all or none do. The build compares each size with and
-- without it (live_encounters.exorcism_check); 2-4 enemies were compared over whole runs (research/README.md).
local SIZE_WORDS = { ["1 attacker"] = "a single enemy", ["2-4 attackers"] = "2-4 enemies", ["5+ attackers"] = "5 or more" }
function L.exorcismSizes(d)
    if not d.spells[EXORCISM] then return end
    local with, without = {}, false
    for _, p in ipairs(d.profiles) do
        local words = p.kind == "boss" and p.generic and "bosses" or p.kind == "pack" and SIZE_WORDS[p.label]
        if words then
            if p.exorcism then with[#with + 1] = words else without = true end
        end
    end
    return without and with[1] and table.concat(with, ", ") or nil
end

local function targetOrder(profile, d)
    local order = profile.priority
    local with = L.undeadOrder(profile, d, order)
    if with == order or not exorcismTarget(d) then return order end
    return with
end

-- Ready: the game's cooldown when it is readable (a global cooldown alone doesn't count); each plain read is kept in
-- R.readyAt for when the client hides the times in combat. Hidden times fall back on the later of that and the
-- spellbook cooldown timed from the last cast seen. isActive and isOnGCD stay plain in combat (13 December 2026):
-- a spell the client says is not cooling down is ready, and one cooling down outside the global cooldown with no
-- known end (cast before a /reload whose timers weren't saved) is checked again a second later. A known end counts for
-- LATE seconds more, a judgement: the client can report the cooldown for a moment after the end timed from your cast.
local LATE = 0.3
local function cooldownEnd(name, rule, now)
    local cd = call("cooldown", C_Spell and C_Spell.GetSpellCooldown, rule.spell_id)
    if type(cd) == "table" then
        local start, length = cd.startTime, cd.duration
        if secret(start) or secret(length) then note("cooldown_fields", "secret")
        elseif type(start) == "number" and type(length) == "number" then
            note("cooldown_fields", "plain")
            if length <= 1.5 then return 0 end
            R.readyAt[name] = start + length
            return start + length
        else note("cooldown_fields", "missing") end
    end
    local last = R.casts[name]
    local ready = last and last + (rule.cooldown or 0) or 0
    local kept = R.readyAt[name]
    if kept and kept > ready then ready = kept end
    if type(cd) == "table" then
        local active, gcd = cd.isActive, cd.isOnGCD
        if secret(active) then active = nil end
        if secret(gcd) then gcd = nil end
        if active == false then return 0 end
        if active == true and gcd == false and ready <= now - LATE then
            if ready > now - 1 then note("cooldown_end", "late") end      -- LATE is too short if saves show this often
            return now + 1
        end
    end
    return ready
end
L.cooldownEnd = cooldownEnd

-- Whether the spell is still cooling down at `at`, or now without it, and the seconds from now until it is ready.
local function onCooldown(name, rule, now, at)
    local cache = R.cooldowns
    local ready = cache and cache[rule]
    if not ready then
        ready = cooldownEnd(name, rule, now)
        if cache then cache[rule] = ready end
    end
    return ready > (at or now) + 0.1, ready - now
end

-- C_Spell.IsSpellUsable for a rule's spell: can, short of mana, mana confirmed enough. Nil when the answer is
-- missing or hidden.
local function readUsable(rule)
    local fn = C_Spell and C_Spell.IsSpellUsable
    if type(fn) ~= "function" then note("usable", "missing"); return nil end
    local ok, can, short = pcall(fn, rule.spell_id)
    if not ok then note("usable", "error"); return nil end
    -- Either field can rule out the spell even when the other is hidden.
    local hiddenCan, hiddenShort = secret(can), secret(short)
    local hidden = hiddenCan or hiddenShort
    note("usable", hidden and "secret" or "plain")
    if not hiddenShort and type(short) == "boolean" then
        note("usable_mana", short and "short" or "enough")
        if short then return false, true end
    end
    if not hiddenCan and can == false then return false, false end
    if not hidden and can == true then return true, false, short == false end
    return nil
end

-- One reading per spell in a refresh (R.usables, set and cleared with R.cooldowns): the priority, the paired
-- cast and the seal choice ask about the same spells. The three answers are kept as one number.
local function usable(rule)
    local cache = R.usables
    local code = cache and cache[rule]
    if not code then
        local can, short, enough = readUsable(rule)
        if can == nil then code = 0
        elseif can == false then code = short and 1 or 2
        else code = enough and 3 or 4 end
        if cache then cache[rule] = code else
            return can, short, enough
        end
    end
    if code == 0 then return nil end
    if code == 1 then return false, true end
    if code == 2 then return false, false end
    return true, false, code == 3
end

-- What a spell costs now, when the client confirms one fixed mana price. The client may hide individual fields even
-- when the cost table is readable. The export's price won't do: Judgement's rises with your level, so after a level-up
-- a comparison with the export left Judgement out of every pair until the PC's next table was loaded. The mana in the
-- logs of 16 and 19 December 2026 shows such prices.
local function fixedManaPrice(rule)
    local costs = C_Spell.GetSpellPowerCost(rule.spell_id)
    if secret(costs) or type(costs) ~= "table" or #costs ~= 1 then return end
    local c = costs[1]
    if not secret(c) and type(c) == "table" and plainNumber(c.type) and c.type == 0
        and plainNumber(c.cost) and plainNumber(c.minCost) and c.minCost == c.cost
        and plainNumber(c.costPerSec) and c.costPerSec == 0
        and plainNumber(c.requiredAuraID) and c.requiredAuraID == 0 then return c.cost end
end

-- With your mana hidden: a usable, more expensive spell shows that you can pay for the pair and `keep`.
local function coveredPair(d, first, second, keep)
    local full = d.spells[GROUND]
    if not full or not full.cost or not first.cost or not second.cost then return false end
    local can, _, enough = usable(full)
    if not can or not enough then return false end
    local ok, all = pcall(fixedManaPrice, full)
    if not ok or not all then return false end
    for _, rule in ipairs({first, second}) do
        local read, price = pcall(fixedManaPrice, rule)
        if not read or not price then return false end
        all = all - price
    end
    if all < keep then return false end
    note("pair_mana", "covered")
    return true
end

local function hasTarget(preview)
    -- Preview needs positive existence and hostility readings. A hidden answer
    -- alone does not rule out an enemy for the active combat advice.
    if R.refreshTarget ~= nil then
        if preview then return R.refreshPreview end
        return R.refreshTarget
    end
    local exists = call("target", UnitExists, "target")
    local enemy = exists ~= false and call("target", UnitCanAttack, "player", "target")
    local dead = enemy ~= false and call("target_dead", UnitIsDead, "target")
    local allowed = enemy ~= false and dead ~= true
    local confirmed = exists == true and enemy == true and not dead
    if R.cooldowns then R.refreshTarget, R.refreshPreview = allowed, confirmed end
    if preview then return confirmed end
    return allowed, exists, dead == false and enemy ~= false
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
        local point
        while points[1] and points[1][1] < now - 6 do point = table.remove(points, 1) end
        point = point or {}
        point[1], point[2] = now, hp
        points[#points+1] = point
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

local BUILD_SHARE, SAVE_SHARE = 0.95, 0.80

local function recovery(guid, source)
    note("threat_recovery", source)
    if not guid then note("recovery_without_id", source) end
    return "Recover threat"
end

function R.pressure(now)
    local p = R.pull
    if not p then return end
    local guid = targetGUID()
    if guid == "" then guid = nil end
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
    if call("raid", IsInRaid) ~= false then return end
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
                if other == true then return recovery(guid, "flags") end
            end
        end
        return
    end
    -- In instances the enemy ID is hidden (client.instance_secret), but player threat was plain on
    -- 18 Zul'Farrak pulls. A current loss needs one reading. A trend needs the same enemy on both reads.
    local loss = not tanking and recovery(guid, "player") or nil
    if not guid then return loss end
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
            return loss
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
    -- SAVE_SHARE: on 1,059 replayed group pulls (pipeline/switch_thresholds.py) Sustain below 80% of your threat
    -- kept 26 more mana per pull than never switching with no change in time at risk over all of them (+0.18 s on
    -- 2-4 attackers); 90% was within noise of 80% and lower shares kept less. BUILD_SHARE (95%) is unmeasured.
    if loss then group.mode = loss
    elseif valid and demand >= own * BUILD_SHARE then group.mode = "Build threat"
    elseif valid and demand < own * SAVE_SHARE then group.mode = "Save mana" end
    return group.mode
end

-- seal_planner.grid writes LIVE_BANDS (10% to 100%) and LIVE_SECONDS (5 to 70),
-- without Fury first. Verify the layout once before using positions in the PC table.
local gridRows, orderedGrid
local sealCodes = { F = "Fury", C = "Crusader", W = "Wisdom", H = "Hold", L = "Late" }
local function orderedSeals(rows)
    if #rows ~= 280 then return false end
    for i = 1, 280 do
        local row, index = rows[i], i - 1
        if not row or row.up ~= (index >= 140) or row.mana ~= (math.floor(index / 14) % 10 + 1) * 10
            or row.seconds ~= (index % 14 + 1) * 5 then return false end
    end
    return true
end

-- Bound both axes using only simulations with the current Fury state. An exact
-- coordinate is its own lower and upper bound, so it needs no adjacent sample.
local function sealPlan(rows, up, pct, left)
    local packed = type(rows) == "string"
    if not packed and rows ~= gridRows then gridRows, orderedGrid = rows, orderedSeals(rows) end
    if packed or orderedGrid then
        if not (pct >= 10 and pct <= 100 and left >= 5 and left <= 70) then return end
        local offset = up and 140 or 0
        local low = offset + (math.floor(pct / 10) - 1) * 14
        local high = offset + (math.ceil(pct / 10) - 1) * 14
        local short, long = math.floor(left / 5), math.ceil(left / 5)
        if packed then
            if #rows ~= 280 then return end
            local code = string.sub(rows, low + short, low + short)
            if code == string.sub(rows, low + long, low + long) and code == string.sub(rows, high + short, high + short)
                and code == string.sub(rows, high + long, high + long) then return sealCodes[code] end
            return
        end
        local plan = rows[low + short].plan
        if plan and rows[low + long].plan == plan and rows[high + short].plan == plan
            and rows[high + long].plan == plan then return plan end
        return
    end
    -- Older exports can be sparse or in a different order.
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

-- Before a pull inside a dungeon the target's name and ID are hidden and the pull's size is unknown, so an enemy you
-- target gets the seal that the icon names between pulls.
local function dungeonCrusade(d)
    return not R.pull and R.prepullSeal(d) == CRUSADER
end

-- The single-target comparison in docs/parser-validation.md gains 13 to 16% threat from 15 seconds. Outside a
-- dungeon the target's name is readable, so its kind's lifetime decides.
-- Alone the opening seal goes on before the pull and never costs a global cooldown in it (RotationSolo.lua).
function R.canCrusade(d)
    if R.solo then return not R.pull end
    if dungeonCrusade(d) then return true end
    local class = call("boss", UnitClassification, "target")
    if class ~= "elite" and class ~= "rareelite" and class ~= "worldboss" then return false end
    local name = call("boss_name", UnitName, "target")
    local row = plainString(name) and d.lifetimes and d.lifetimes[name]
    return row and plainNumber(row.seconds) and row.seconds >= 15
end

local function sealOrder(d, now, seal, debuff, left, mana, boss)
    local p = R.pull
    if not p or p.attackers ~= 1 or not mana then return end
    local rows = d.seal_rows
    if d.seal_grids then rows = d.seal_grids[boss and "Single boss" or "1 attacker"] end
    if not rows or #rows == 0 then return end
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
        local best = sealPlan(rows, seal == FURY, pct, left)
        local candidate = best == "Crusader" and left >= 15 and R.canCrusade(d) and CRUSADER or
            ((best == "Wisdom" or best == "Hold" or (best == "Late" and seal == FURY and pct <= 30 and left >= 15)) and WISDOM)
        local rule = candidate and d.spells[candidate]
        if rule and rule.cost and d.spells[FURY] and d.spells[FURY].cost then
            for _, judge in ipairs(JUDGEMENTS) do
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
-- since Seal of Fury holds threat on the others. WISDOM_SECONDS: seal_planner at 8 to 10% mana with Fury up
-- (snapshot 176, level 49) has Wisdom raising damage taken until 35 to 40 s and losing threat until 45 to 50 s,
-- so a known time to live under 40 s keeps Fury (docs/parser-validation.md, "Auto objective switch thresholds").
local WISDOM_SECONDS = 40
local function hiddenManaSeal(d, seal, debuff)
    local p = R.pull
    local wisdom = d.spells[WISDOM]
    if not p or not wisdom or debuff == WISDOM then return end
    if p.setupJudged and p.setupJudged[targetGUID()] then return end
    if R.left and R.left < WISDOM_SECONDS then return end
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
    local zone = L.instance("enemy_zone")
    local entries = plainString(zone) and d.enemies[zone]
    if not entries then return end
    local guid = targetGUID()
    local id = guid and tonumber(guid:match("^Creature%-[^-]+%-[^-]+%-[^-]+%-[^-]+%-(%d+)%-") or "")
    if id then return entries[id] end
    if profile.kind == "boss" and not profile.generic and profile.npcs and #profile.npcs == 1 then
        return entries[profile.npcs[1]]
    end
end

local function projectedSpend(variant, seconds, elapsed, record, cap)
    if not variant then return end
    local plan = variant.plan or variant
    if not plan.seconds or plan.seconds <= 0 or not plan.spend then return end
    seconds = seconds or (elapsed and plan.seconds - elapsed)
    if not seconds or seconds <= 0 then return end
    -- Historical kills mix rotations. Only the default priority uses their net mana rate.
    if not variant.plan and record and record.fraction and plainNumber(cap) and cap > 0 then
        return cap * record.fraction * seconds / record.seconds
    end
    return plan.spend * seconds / plan.seconds
end

local function remaining(mana, cap, cost)
    if not mana or not cost then return end
    return math.floor(math.max(0, math.min(plainNumber(cap) and cap or mana, mana - cost)))
end

-- LOW_HEALTH: on 1,236 replayed pulls (pipeline/switch_thresholds.py) 50% of maximum health was the highest share
-- at which switching to Survival did not raise the time another player's threat was past yours; at 65% it rose on
-- packs of 5+. Against 35% the gain is small: lowest health +0.005 points and 0.35 less damage taken per pull.
-- Solo, Speed is never chosen automatically: on 174 solo replays it shortened pulls by under a second, spent 125
-- to 500 more mana and, with enemies 11+ levels below, took 1.8% more damage (docs/parser-validation.md).
local LOW_HEALTH = 0.5
R.LOW_HEALTH = LOW_HEALTH

local function advise(d, profile, now, mana, urgent)
    local p = R.pull
    if not p then return profile end
    local hp, max = call("own_health", UnitHealth, "player"), call("own_max", UnitHealthMax, "player")
    p.healthHidden = not (plainNumber(hp) and plainNumber(max)) or nil
    local low = plainNumber(hp) and plainNumber(max) and max > 0 and hp < max * LOW_HEALTH
    if profile.solo then
        local key = low and "survival" or "speed"
        R.objective, R.active, R.cause = key, profile, low and "health under 50%" or "solo order"
        p.objectives, p.solo = p.objectives or {}, true         -- the saved pull says that this order was shown
        p.objectives[key] = true
        return profile
    end
    if not profile.variants then return profile end
    local key = settings().objective or "auto"
    local level = call("own_level", UnitLevel, "player")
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
    local revised = p.accuracy and p.accuracy.revised
    local duration = revised and profile.label == revised.profile and revised.predicted
        or profile.label == p.opening and p.forecastSeconds
    local seconds = single and R.left or duration and duration - elapsed
    local variants = profile.variants
    if profile.encounterVariants and plainNumber(level) and level == d.level and d.zone
        and not p.uncertain and p.attackers and L.instance("plan_zone") == d.zone
        and ((profile.kind == "boss" and single) or (profile.kind == "pack"
            and p.attackers >= profile.min and p.attackers <= profile.max)) then
        variants = profile.openingVariants and profile.openingVariants[p.openingBand] or profile.encounterVariants
    end
    local projected = remaining(mana, cap, projectedSpend(variants.speed or profile.variants.speed, seconds, elapsed, record, cap))
    -- The cause of the objective, in words for the panel.
    local cause = "chosen"
    if key == "auto" and low then key, cause = "survival", "health under 50%"
    elseif urgent and key ~= "survival" then key, cause = "threat", "party threat"
    elseif key == "auto" then
        if p.uncertain or not p.attackers or p.attackers == 0 then key, cause = "threat", "count uncertain"
        elseif R.mode == "Save mana" then key, cause = "sustain", "party threat is low"
        elseif solo and projected and projected < reserve then key, cause = "sustain", "mana for the next pull"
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
    local spend = projectedSpend(selected, seconds, elapsed, record, cap)
    local opening = p.accuracy and p.accuracy.duration
    if opening and not opening.objective and profile.label == p.opening and elapsed <= 1 and spend then
        local initial = record and record.seconds or p.forecastSeconds
        opening.objective, opening.planSpend = key, projectedSpend(selected, initial, nil, record, cap)
        local full = profile.encounterVariants and profile.encounterVariants[planKey]
        if full and selected == variants[planKey] and variants ~= profile.variants then
            opening.planBand = variants == profile.encounterVariants and 100 or p.openingBand
            opening.bandSource = p.reads.opening_mana
            opening.fullSpend = projectedSpend(full, initial, nil, record, cap)
        end
    end
    local after = remaining(mana, cap, spend)
    if after then
        R.budget = string.format("Est. final mana %d, recommended %d", after, math.ceil(reserve))
        if p.accuracy and not p.accuracy.planMana then p.accuracy.planMana = { predicted = after, objective = key } end
    end
    if key == "sustain" then R.reserve = reserve end
    if p.group then
        R.lead = "Highest party threat is " .. p.group.ratio .. "% of yours"
        if p.group.catch and p.group.catch < 60 then
            R.lead = R.lead .. "   Equal in ~" .. math.ceil(p.group.catch) .. "s"
        end
    end
    p.objectives = p.objectives or {}
    p.objectives[key] = true
    return selected
end

-- R.pick's working state. It is kept here, not in locals of R.pick, so that `choose` and `affordable` are built
-- once: as closures inside R.pick they were made again on every refresh. R.pick sets all of it before use.
local pkProfile, pkD, pkNow, pkFree, pkCasts, pkPriority
local pkMana, pkSeal, pkEnding, pkDebuff, pkTarget, pkDesired, pkUrgent, pkBoss
local pkUsed = {}

-- In a pull, Seal of Fury comes up in its place of the order this many seconds before the running one ends. Named only once
-- none was up, it stayed away for a median of 4.1 s (174 renewals in four dungeon visits, 14 to 18 December 2026). In whole
-- simulated runs a renewal 1.5 s early costs nothing measurable, one 4.4 s late costs 0.5% more survival cost and 0.5% threat,
-- and windows of 3 s and more lose threat to the extra casts (parser validation, "Enemies on the party").
R.RENEW_FURY = 1.5

local function affordable(rule)
    return rule and (not pkMana or not rule.cost or rule.cost <= pkMana) and usable(rule) ~= false
end

-- On a boss with no other enemy on you Consecration is left out and its mana kept. In your logs of 5 to 19 December 2026 it made
-- 2.0 threat a point of mana there against 5.6 for Judgement, 7.2 for Holy Shield and 6.2 for Consecration on 3 or 4 enemies.
-- Over eight whole simulated runs leaving it out saves 0.4% survival cost and adds 0.4% threat; in fights with the boss alone it
-- saves 4.8% and adds 2.0% (research/cast_conditions.py). With adds it stays: without it those pulls lose 7% threat.
local function bossAlone()
    local p = R.pull
    return pkBoss and p ~= nil and p.attackers == 1 and not p.uncertain
end

-- The first ability of the profile's priority that can be cast now. `paired` asks for a second cast beside
-- `first`: "global" one that spends the global cooldown, "off" a Judgement that does not.
-- A spell that needs the global cooldown is judged at pkFree, when the running one ends. Judged by what is ready now, the
-- icon named a lower spell first and then jumped to the better one in 11% of the global cooldowns of 117 recorded
-- dungeon pulls (24 December 2026), some after the client had already taken your next press.
local function choose(preview, paired, keep, first)
    for _, name in ipairs(pkPriority) do
        local rule = pkD.spells[name]
        local skip = pkUsed[name] or not rule or (not pkTarget and NEEDS_TARGET[name])
        local at = rule and rule.gcd ~= false and pkFree or pkNow
        if name == CRUSADER and not R.canCrusade(pkD) then skip = true end
        if paired and rule then
            if paired == "global" then
                skip = skip or rule.gcd ~= true
            else
                skip = skip or rule.gcd ~= false or (name ~= JUDGE and name ~= SWIFT)
            end
        end
        if not skip and onCooldown(name, rule, pkNow, at) then skip = true end
        if not skip then
            if SEALS[name] then
                skip = (pkDesired and name ~= pkDesired) or pkSeal == name and not pkEnding
                    or (name == FURY and pkSeal ~= nil and pkSeal ~= FURY and pkDebuff ~= pkSeal)
                    or (name ~= FURY and pkDebuff == name)
            elseif name == JUDGE or name == SWIFT then
                skip = pkSeal == nil or (pkSeal ~= FURY and (pkDebuff == pkSeal or pkUrgent))
            elseif name == SHIELD then
                skip = pkCasts.shield ~= nil and pkCasts.shield > at
            elseif name == GROUND then
                skip = pkCasts.ground ~= nil and pkCasts.ground > at or bossAlone()
                if R.left and R.pull.attackers == 1 and R.left < 3 then skip = true end
                if R.mode == "Save mana" and R.pull.attackers == 1 then skip = true end
                if not skip then
                    rule = groundChoice(pkD, pkNow, pkMana, pkProfile)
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
        if not skip and paired == "global" and (not pkMana or not rule.cost or rule.cost <= pkMana) then
            if name ~= STRIKE and name ~= SHIELD and name ~= GROUND then return end
            if pkMana and not rule.cost and not pkUrgent then return end
        end
        if not skip and paired and pkMana and (not rule.cost or pkMana - rule.cost < keep) then skip = true end
        if not skip and paired and not pkMana then
            skip = usable(rule) ~= true
            if not skip and first.cost ~= 0 and rule.cost ~= 0 then
                local reserve = name == GROUND and groundReserve(pkD, pkNow, pkProfile) or keep
                skip = not coveredPair(pkD, first, rule, reserve)
            end
            if skip and paired == "global" then return end
        end
        if not skip and (not pkMana or not rule.cost or rule.cost <= pkMana) then
            if not (pkProfile.leave and COSTLY[name]) then
                if name == GROUND and not preview then
                    R.groundRank, R.groundID = rule.rank, rule.spell_id
                end
                return name, rule
            end
            -- Alone, a costly spell needs more mana than the addon can check, so it is never the pick itself. These come
            -- last in the order: the first one that is ready is kept for the client to show (RotationSolo.lua).
            if not preview and not paired and not R.costly then
                R.costly, R.costlyShare = name, R.soloPlay.share(pkProfile, rule)
                if name == GROUND then R.groundRank, R.groundID = rule.rank, rule.spell_id end
            end
        end
    end
end

-- Your health is secret in combat (13 and 15 December 2026), so advise cannot see it under LOW_HEALTH and Auto
-- stays on its other objective. The Survival objective's first change is Holy Shield whenever it is ready (R.pick's
-- forced cast), so the panel draws Holy Shield over the Next icon through a step curve on UnitHealthPercent: it shows
-- only under LOW_HEALTH, read by the client as for the emergency cues. Nil when Survival would pick nothing else:
-- health readable, objective chosen in settings, Holy
-- Shield already the pick, up, cooling down or unaffordable. The Survival order's other differences stay unshown.
function R.survivalCover(pick, d, now)
    local p = R.pull
    if not p or not p.healthHidden or pick == SHIELD or R.objective == "survival" then return end
    if (settings().objective or "auto") ~= "auto" then return end
    local shield = d.spells[SHIELD]
    if not shield or (R.casts.shield and R.casts.shield > now) or onCooldown(SHIELD, shield, now) then return end
    if usable(shield) == false then return end
    return SHIELD
end

-- While nothing can be cast: the ability of the order that is ready first, the higher one within a tenth of a second.
-- "Likely next" shows it, so "Wait" says what for. In the replay of 117 recorded dungeon pulls 30% of combat was a wait.
-- With a living target and a wait of half a second or more this named the spell that ended it in 88% when the wait began
-- and in 87% just before it ended. Without a target Judgement and Holy Strike can't be named, so nothing shows.
local function awaited()
    local first, at
    for _, name in ipairs(pkPriority) do
        local rule = pkD.spells[name]
        local judge = name == JUDGE or name == SWIFT
        if rule and (not SEALS[name] or name == FURY) and name ~= HAMMER and not (judge and pkSeal ~= FURY)
            and not (pkProfile.leave and COSTLY[name]) and not (name == GROUND and bossAlone())
            and usable(rule) ~= false then
            local _, wait = onCooldown(name, rule, pkNow)
            local ready = pkNow + wait
            if name == SHIELD then ready = math.max(ready, pkCasts.shield or 0)
            elseif name == GROUND then ready = math.max(ready, pkCasts.ground or 0)
            elseif name == FURY then       -- due when another seal ends, or shortly before its own end
                ready = pkSeal and pkCasts.seal - (pkSeal == FURY and R.RENEW_FURY or 0) or 0
            end
            if ready > pkNow and (not at or ready < at - 0.1) then first, at = name, ready end
        end
    end
    return first
end

local function nextCasts(profile, d, now, c, forced)
    pkProfile, pkD, pkNow, pkCasts = profile, d, now, c
    pkFree = math.max(now, c.free or 0)
    pkPriority = pkTarget and targetOrder(profile, d) or profile.priority
    for name in pairs(pkUsed) do pkUsed[name] = nil end
    local pick, rule
    if forced then pick, rule = forced, d.spells[forced] else pick, rule = choose(false) end
    -- A seal change would change the Judgement. Only pair independent instant casts with Fury active.
    if R.pull and pick and pkSeal == FURY and (pick == JUDGE or pick == SWIFT or pick == STRIKE
        or pick == SHIELD or pick == GROUND) then
        local original = pkMana
        if pkMana and rule.cost then pkMana = pkMana - rule.cost end
        local keep = pick == GROUND and groundReserve(d, now, profile) or 0
        local pair, second
        if (not original and usable(rule) == true) or (original and rule.cost) then
            pair, second = choose(false, d.spells[pick].gcd and "off" or "global", keep, rule)
        end
        if pair then
            R.pair = pair
            pkUsed[pair] = true
            pkMana = original and original - second.cost or nil
        else pkMana = original end
    end
    -- Preview only currently ready follow-ups. Never advance real cooldowns or assume future mana returns. The panel
    -- shows the next casts that spend a global cooldown; a Judgement between them only changes what is ready after it.
    if pick and R.active then
        local name, shown = pick, 0
        for _ = 1, 4 do
            pkUsed[name] = true
            if pkMana and rule.cost then pkMana = pkMana - rule.cost end
            if SEALS[name] then pkSeal, pkEnding = name, false end
            if (name == JUDGE or name == SWIFT) and pkSeal ~= FURY then pkDebuff = pkSeal end
            name, rule = choose(true)
            if not name then break end
            if rule.gcd ~= false then
                shown = shown + 1
                if shown == 1 then R.preview = name else R.preview2 = name; break end
            end
        end
    elseif not pick and R.pull and pkTarget then R.preview = awaited() end
    return pick
end

-- Holy Wrath from up to 20 yards before a pull, when the PC's check prefers that cast on Undead and Demon packs
-- (live_encounters.holy_wrath_check "before", Rotation.lua R.d.wrathBefore): out of combat no hit sets the cast back.
-- Returns the spell and the reason, or nil. A boss profile gets nothing: the boss band never measures the cast, and a
-- boss with adds opens Crusader, Judgement, Fury. Before a pull of unknown size any pack size's result counts.
function R.wrathBefore(d, now, profile)
    local rule = not R.pull and d.wrathBefore and profile.kind ~= "boss" and d.spells[HOLY_WRATH]
    -- A pack size chosen in settings is known, so only its own result counts.
    local chosen = settings().profile
    if chosen and chosen ~= "auto" and chosen ~= "boss" and not profile.holy_wrath_before then return end
    if not rule or usable(rule) == false or onCooldown(HOLY_WRATH, rule, now) then return end
    -- When the usable reading is hidden, a readable mana below the known cost still rules it out.
    local mana = call("wrath_mana", UnitPower, "player", 0)
    if plainNumber(mana) and rule.cost and mana < rule.cost then return end
    if not hasTarget() or not exorcismTarget(d) then return end
    return HOLY_WRATH, "Before the pull: hits every Undead and Demon within 20 yards (" .. d.wrathBefore .. ")"
end

function R.pick(profile, d, now)
    R.groundRank, R.groundID, R.pair = nil, nil, nil
    R.objective, R.active, R.history, R.budget, R.reserve, R.lead, R.reason = nil, nil, nil, nil, nil, nil, nil
    R.preview, R.preview2, R.cause, R.costly, R.costlyShare = nil, nil, nil, nil, nil
    pkMana = R.pull and call("advisor_mana", UnitPower, "player", 0)
    if not plainNumber(pkMana) or pkMana < 0 then pkMana = nil end
    local c = R.casts
    pkSeal = c.seal and c.seal > now and c.seal_name or nil
    pkEnding = R.pull and pkSeal == FURY and c.seal - math.max(now, c.free or 0) <= R.RENEW_FURY or false
    pkDebuff = judgedSeal(now)
    pkTarget = hasTarget()
    R.left = pkTarget and R.lifetime(now) or nil
    R.mode = pkTarget and R.pressure(now) or nil
    pkUrgent = R.mode == "Build threat" or R.mode == "Recover threat"
    local boss = profile.kind == "boss"
    pkBoss = boss
    if pkTarget then profile = advise(d, profile, now, pkMana, pkUrgent) end
    -- Beside a priest a wide threat lead is no reason to leave Consecration out: without it a simulated fight takes 10% longer.
    if profile.solo and R.mode == "Save mana" then R.mode = nil end
    -- Before the pull the first cast is the seal: Judgement needs one, and the enemy is not yet in Consecration's
    -- range. The profile's first seal is the one its order was searched with.
    if pkTarget and not R.pull and not pkSeal then
        for _, name in ipairs(profile.priority) do
            local rule = SEALS[name] and (name ~= CRUSADER or R.canCrusade(d)) and d.spells[name]
            if rule and affordable(rule) and not onCooldown(name, rule, now) then
                R.reason = "Before the pull, then Judgement"
                return name
            end
        end
    end
    local wrath, why = R.wrathBefore(d, now, profile)
    if wrath then
        R.reason = why
        return wrath
    end
    local hold
    pkDesired = nil
    if R.pull then R.pull.holdHint = nil end
    -- The seal comparisons and the switch to Seal of Wisdom were fitted on group pulls.
    if pkTarget and not profile.solo then
        pkDesired, hold = sealOrder(d, now, pkSeal, pkDebuff, not R.history and R.left or nil, pkMana, boss)
    end
    if pkTarget and R.pull and not pkMana and not pkDesired and not pkUrgent and not profile.solo then
        pkDesired = hiddenManaSeal(d, pkSeal, pkDebuff)
        if pkDesired then R.reason = "Low mana: Wisdom, then Judgement" end
    end
    -- Alone the seal waits its turn in the order, as it did in the simulated fights.
    if not pkDesired and not profile.solo and pkTarget and R.pull and R.pull.setupJudged and R.pull.setupJudged[targetGUID()]
        and (not pkSeal or pkSeal == FURY or pkSeal == pkDebuff) then pkDesired = FURY end
    -- A static Crusader priority must not undo an already judged Fury opener.
    -- A live seal decision can still replace it when enough readings are available.
    if pkTarget and R.pull and not pkDesired and pkSeal == FURY and R.openedFury then pkDesired = FURY end
    local forced
    if pkTarget and R.pull and pkSeal and (R.prepared == pkSeal or R.kept == pkSeal)
        and not pkUrgent and now - R.pull.began <= 3 then
        pkDesired = pkSeal
        for _, name in ipairs(JUDGEMENTS) do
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
    if pkUrgent and forced ~= SHIELD then
        pkDesired = FURY
        if pkSeal == FURY then
            for _, name in ipairs(JUDGEMENTS) do
                local j = d.spells[name]
                if affordable(j) and not onCooldown(name, j, now) then forced = name; break end
            end
        elseif affordable(d.spells[FURY]) then return FURY end
    end
    if not forced and pkDesired and pkDesired ~= FURY and pkDesired ~= pkSeal and affordable(d.spells[pkDesired]) then
        if hold and pkDesired == WISDOM then
            local guid = targetGUID()
            if guid then R.pull.holdHint = {guid = guid, at = now, ends = now + R.left} end
        end
        return pkDesired
    end
    if not forced and not pkUrgent and pkDesired and pkSeal and pkSeal ~= FURY and pkSeal ~= pkDebuff then
        for _, name in ipairs(JUDGEMENTS) do
            local j = d.spells[name]
            if j and not onCooldown(name, j, now) and affordable(j) then return name end
        end
    end
    if not forced and pkDesired == FURY and pkSeal and pkSeal ~= FURY and pkSeal == pkDebuff and d.spells[FURY]
        and affordable(d.spells[FURY]) then return FURY end
    return nextCasts(profile, d, now, c, forced)
end

L.onCooldown, L.usable, L.hasTarget, L.scoreDeath = onCooldown, usable, hasTarget, scoreDeath
L.objectives, L.COSTLY = objectives, COSTLY
