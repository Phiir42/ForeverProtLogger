-- The panel: its frame, what each refresh draws, the opener and the aura reminder.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local FURY, CRUSADER, GROUND, JUDGE, SWIFT = L.FURY, L.CRUSADER, L.GROUND, L.JUDGE, L.SWIFT
local SEALS, WHEN, note, targetGUID, call = L.SEALS, L.WHEN, L.note, L.targetGUID, L.call
local plainNumber, plainString, data, settings = L.plainNumber, L.plainString, L.data, L.settings
local judgedSeal, onCooldown, usable, hasTarget = L.judgedSeal, L.onCooldown, L.usable, L.hasTarget
local scoreDeath, objectives, engaged, isBoss = L.scoreDeath, L.objectives, L.engaged, L.isBoss
local myAuras, ALL_AURAS, stanceAuras = L.myAuras, L.ALL_AURAS, L.stanceAuras

local PULL_INTERVAL = 0.25           -- seconds between refreshes in a pull when nothing is due sooner

-- Display ------------------------------------------------------------------------------------------------

local frame, lines, title, nextText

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
    -- The compact panel is the normal look since the redesign of December 2026. The ability list and the detail notes
    -- come back with Compact switched off, so an older saved choice is replaced once.
    if s.layout ~= 2 then s.compact, s.layout = true, 2 end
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
    L.frame = frame
    for _, fs in ipairs({ title, nextText, unpack(lines) }) do
        local set, last = fs.SetText, nil
        fs.SetText = function(self, text)
            if text ~= last then last = text; set(self, text) end
        end
    end
    frame:SetScale(tonumber(s.scale) or 1)
    -- The styled view (RotationFrame.lua) draws on this frame; the plain text above is its fallback.
    if type(ns.rotationView) == "table" then
        local ok, err = pcall(ns.rotationView.attach, frame, { bg = bg, title = title, next = nextText, lines = lines })
        if ok then R.view = ns.rotationView
        else
            R.view_error = tostring(err)
            pcall(ns.rotationView.detach)        -- hide whatever attach made before it raised
        end
    end
    -- Out of combat the panel refreshes once a second. In a pull it refreshes on an event (R.dirty), when the
    -- next cooldown, seal, Holy Shield or Consecration timer runs out (R.due, set by the refresh), and
    -- otherwise every PULL_INTERVAL seconds, never more often than every 0.1 s.
    local elapsed = 0
    frame:SetScript("OnUpdate", function(_, dt)
        elapsed = elapsed + (dt or 0)
        -- Seconds to wait: 1 out of combat; in a pull 0.1 once a timer end (R.due) has passed, else PULL_INTERVAL.
        -- GetTime is read only after 0.1 s and only while a timer end is set.
        local wait = not R.pull and 1 or (R.due and elapsed >= 0.1 and GetTime() >= R.due) and 0.1 or PULL_INTERVAL
        if not R.dirty and elapsed < wait then return end
        elapsed, R.dirty = 0, false
        local started = R.pull and debugprofilestop and debugprofilestop()
        local ok, err = pcall(R.refresh)
        if started and R.selfCheck then R.selfCheck.refreshed(debugprofilestop() - started) end
        if not ok then R.fail(err) end
    end)
    return frame
end

-- Hands the state to the styled view; after an error in it the plain text comes back.
-- The aura the PC tables pick (R.aura, from R.bestAura), as plain strings for the panel's change check.
local function auraName(a) return type(a) == "table" and type(a.name) == "string" and a.name or nil end
local function auraRunning(a) return type(a) == "table" and type(a.running) == "string" and a.running or nil end

local STATE, EMPTY = {}, { empty = true }
-- rule -> ready time and rule -> usable code for the refresh in progress, emptied when the next one starts
local COOLDOWNS, USABLES = {}, {}
-- Only strings reach the view. R.glow consumes its list before returning.
local GLOWING, TIMERS, NO_BUFFS = {}, {}, {}
-- Spell -> highlight colour for R.glow, refilled on each refresh: gold for the suggested cast and the Judgement beside
-- it, blue for an aura, seal or buff worth putting on.
local KINDS = {}
local JUDGEMENTS = { JUDGE, SWIFT }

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

-- The current and peak attacker counts and boss flag, at most every half second. The event frame's OnUpdate calls
-- it too, so it goes on while the display is hidden.
R.sampleInterval = 0.5
function R.sample(now)
    now = now or GetTime()
    if R.pull and now - (R.engaged_time or 0) >= R.sampleInterval and data() then
        -- The count, health trend and threat sample use one target identity
        -- even when the panel is hidden and only the sampling frame runs.
        R.refreshGUID = targetGUID() or false
        local valid, exists, alive = hasTarget()
        if valid then
            R.lifetime(now)
            R.pressure(now)
        else
            scoreDeath(R.pull, now, targetGUID())
            R.pull.sealSample, R.pull.group, R.pull.forecast = nil, nil, nil
        end
        R.engaged_time = now
        local p = R.pull
        local before, unsure = p.attackers, p.uncertain
        local n = engaged(exists, alive)
        if not R.cooldowns then R.refreshGUID = nil end
        -- A changed count can change the profile, the aura and the advice: the panel follows at once.
        if n ~= before or p.uncertain ~= unsure then R.dirty = true end
        p.attackers = n
        if n and n > 0 then
            p.peak = math.max(n, p.peak or 0)
            p.lastCount, p.lastUncertain = n, p.uncertain
            -- Wait for a fresh count after the boss unit leaves. A fight ending
            -- with no remaining attackers keeps its original encounter recap.
            if p.bossEnded and now - p.bossEnded >= .5 and not p.bossProfile then
                p.bossProfile = p.named or "Single boss"
                R.dirty = true
            end
        end
        if not p.boss and isBoss() then p.boss = true end
        if R.emergency then R.emergency.tick(now) end
        if R.itemCues then R.itemCues.tick(now) end
        if R.stunCue then R.stunCue.tick(now) end
        if R.partyMark then R.partyMark.tick(now) end
        if p.opening and n and n > 0 then
            local profile, why = R.profile(data())
            if (why == "auto" or why == "boss") and profile.label ~= p.opening and n > (p.initialCount or 0) then
                p.expanded = true
                if not p.accuracy.revised and profile.seconds and not p.uncertain then
                    local elapsed = now - p.began
                    local estimate = profile.seconds * (p.level == data().level and profile.timing or 1)
                    if estimate > elapsed then
                        p.accuracy.revised = { predicted = estimate, at = elapsed, profile = profile.label }
                    end
                end
            end
        end
    end
end

-- Hidden aura fields cannot confirm the switch. A successful cast of the learned rank can.
function R.auraCast(id)
    for name in pairs(ALL_AURAS) do
        if R.book and R.book[name] and R.book[name].spell_id == id then
            local updated = {}
            for _, a in ipairs(R.lastAuras or {}) do
                if not a.mine then updated[#updated + 1] = a end
            end
            updated[#updated + 1] = { name = name, spell_id = id, mine = true }
            R.lastAuras, R.auras_changed, R.dirty = updated, true, true
            R.lastAuraTime = GetTime()
            if R.aura then R.aura.running = name end
            return true
        end
    end
end

-- A change of aura takes a global cooldown and no mana (pull_sim AURA_GCD). In a pull the event simulator's pick is
-- suggested only when the pull's expected time left reaches the profile's aura_swap: the seconds of pull from which
-- the change pays for that global cooldown (live_encounters.swap_seconds). A profile without aura_swap never pays.
-- The time left is the target's recorded lifetime when it is the only attacker (the aura serves the whole pull), else
-- the pull's forecast (revised when the pull grew into this profile, as RotationAdvice's advise reads it), else the profile's median recorded pull or its modeled length; with none of these the pick is
-- suggested as before. Speed and Threat pick their aura by their own values (R.bestAura) and keep it.
local EVENT_MODES = { auto = true, sustain = true, survival = true }
local function swapPays(profile, name)
    if name ~= profile.aura or not EVENT_MODES[settings().objective or "auto"] then return true end
    local need = profile.aura_swap
    if not plainNumber(need) then return false end
    local p = R.pull
    local elapsed = GetTime() - p.began
    local revised = p.accuracy and p.accuracy.revised
    local total = revised and profile.label == revised.profile and plainNumber(revised.predicted) and revised.predicted
        or profile.label == p.opening and plainNumber(p.forecastSeconds) and p.forecastSeconds
        or plainNumber(profile.seconds) and profile.seconds
        or plainNumber(profile.model_seconds) and profile.model_seconds
    local single = p.attackers == 1 and not p.uncertain
    local left = single and plainNumber(R.left) and R.left or total and total - elapsed
    return not left or left >= need
end

local function combatAura(profile, why)
    local p = R.pull
    local count, boss
    if (why == "auto" or why == "boss") and not p.uncertain and p.attackers and p.attackers > 1 then
        if p.bossProfile then
            count = p.attackers
        elseif not p.bossEnded and (p.named or not p.boss) then
            count, boss = p.attackers, p.named
        end
    end
    local changed = p.auraBoss ~= boss or p.auraCount ~= count
    if changed or p.auraProfile ~= profile or R.auras_changed or GetTime() >= (p.nextAura or 0) then
        local previous = p.auraProfile or R.need_profile
        if changed or (previous and previous.label ~= profile.label) then R.aura = nil end
        p.auraBoss, p.auraCount = boss, count
        p.auraProfile, p.nextAura, R.auras_changed = profile, GetTime() + 2, false
        local ok, auras = pcall(myAuras, true)
        if ok and auras then
            R.lastAuras = auras
            note("combat_aura", "plain")
        else
            note("combat_aura", "hidden")
            R.lastAuras = stanceAuras(R.lastAuras) or R.lastAuras
        end
        if R.lastAuras then
            local success = pcall(R.bestAura, profile, R.lastAuras, boss, count)
            if not success then note("combat_aura", "error") end
        end
    end
    R.auraWait = nil
    if R.aura and R.aura.name ~= R.aura.running then
        if swapPays(profile, R.aura.name) then return R.aura.name end
        R.auraWait = true
    end
end

-- Before a pull the player's buffs are readable: take the active seal and its time left from them, so a seal
-- cast before a reload counts and one that ran out or was cancelled does not.
local function syncSeal(now, buffs)
    local ok = true
    if not buffs then ok, buffs = pcall(myAuras, true) end
    if ok and buffs then
        local seen
        for _, buff in ipairs(buffs) do
            if buff.mine and SEALS[buff.name] then
                if buff.left and buff.left > 0 then
                    R.casts.seal_name, R.casts.seal = buff.name, now + buff.left
                    seen = true
                elseif not buff.left and R.casts.seal_name == buff.name and R.casts.seal and R.casts.seal > now then
                    -- A hidden expiration confirms the seal is present but cannot extend its timer.
                    seen = true
                end
            end
        end
        if not seen and R.casts.observedSeal then
            R.casts.seal_name, R.casts.seal = nil, nil
            R.prepared, R.openedFury = nil, nil
        end
        R.casts.observedSeal = seen
    end
end

local function opener(profile, d, now, buffs)
    R.kept = nil
    local single = profile.kind == "pack" and profile.max == 1
    if single and not R.canCrusade(d) then return end
    if not single and profile.kind ~= "boss" then return end
    local name = single and CRUSADER or (profile.opening and profile.opening.seal or profile.priority[1])
    if not SEALS[name] or not d.spells[name] then return end
    syncSeal(now, buffs)
    local mana = call("opener_mana", UnitPower, "player", 0)
    local points = profile.opening and profile.opening.by_mana
    local active = R.casts.seal and R.casts.seal > now + 1.5 and R.casts.seal_name
    -- Alone Seal of the Crusader goes on before every pull, as in the simulated fights, also over a running Seal of Fury.
    if single and active == FURY and not profile.solo then name = FURY end
    if points and active == FURY then
        name, points = FURY, profile.opening.with_fury
    elseif points and active == CRUSADER and d.spells[active] then
        name, points = active, nil
    end
    if points and plainNumber(mana) then
        local cap = call("opener_cap", UnitPowerMax, "player", 0)
        if plainNumber(cap) and cap > 0 then
            local pct = math.min(100, 100 * mana / cap)
            local lo, hi = points[math.floor(pct / 5) * 5], points[math.ceil(pct / 5) * 5]
            local choice = lo and lo == hi and lo or FURY
            if d.spells[choice] then name = choice end
        end
    end
    if active and (active == R.prepared or (active == FURY and R.openedFury)) and d.spells[active] then
        name = active
    elseif points and plainNumber(mana) then
        local cheapest
        for _, judge in ipairs({ JUDGE, SWIFT }) do
            local j = d.spells[judge]
            if j and j.cost and not onCooldown(judge, j, now) and usable(j) ~= false then
                cheapest = math.min(cheapest or j.cost, j.cost)
            end
        end
        local other = name == FURY and CRUSADER or FURY
        local alternative = d.spells[other]
        if cheapest and active ~= name and d.spells[name].cost and d.spells[name].cost + cheapest > mana
            and alternative and alternative.cost and (active == other and 0 or alternative.cost) + cheapest <= mana
            and (active == other or usable(alternative) ~= false) then name = other end
    end
    -- A boss's opening seal is the PC's pick for the boss band; only a single trash target needs its lifetime.
    if name == CRUSADER and single and not R.canCrusade(d) then
        if not d.spells[FURY] then return end
        name = FURY
    end
    local ready = active == name
    -- The first Judgement can arrive before PLAYER_REGEN_DISABLED.
    if ready and name ~= FURY and judgedSeal(now) == name then return nil, "Judgement already active" end
    local cost = ready and 0 or d.spells[name].cost
    if plainNumber(mana) and cost and mana < cost then return nil, "Wait for mana to seal" end
    local short, available
    for _, judge in ipairs({ JUDGE, SWIFT }) do
        local rule = d.spells[judge]
        if rule and not onCooldown(judge, rule, now) then
            local can, low = usable(rule)
            if low or (plainNumber(mana) and mana < (cost or 0) + (rule.cost or 0)) then
                short = true
            elseif can ~= false then
                if ready then
                    R.kept = name
                    return judge, L.judgementNote(name)
                end
                available = true
            end
        end
    end
    if short and not available then return nil, "Wait for mana to Judge" end
    if ready then
        return nil, "Seal ready, waiting for Judgement"
    end
    local can, low = usable(d.spells[name])
    if low then return nil, "Wait for mana to seal" end
    if can == false or onCooldown(name, d.spells[name], now) then return nil, "Waiting for " .. name end
    R.openerChoice = name
    return name, "Before pull, then Judgement"
end

-- Between pulls with no enemy targeted and no seal up, the seal to put on is the Next action until one is: 22 of the
-- last 117 recorded dungeon pulls began with none (23 December 2026). In a dungeon it is the PC's seal before a pull,
-- elsewhere the first seal of the shown order. Returns the seal, its line and whether the player is in a dungeon.
local function missingSeal(profile, d, now, buffs)
    if buffs then syncSeal(now, buffs) end
    if R.casts.seal and R.casts.seal > now + 1.5 then return end
    local name, inside = R.prepullSeal(d), true
    if not name then
        inside = false
        for _, spell in ipairs(profile.priority) do
            if SEALS[spell] and d.spells[spell] and (spell ~= CRUSADER or R.canCrusade(d)) then name = spell; break end
        end
    end
    if not name then return end
    local sizes = R.prepullSeals(d)
    return name, sizes and "Before a pull: " .. sizes or "Before the pull", inside
end

-- Keep only the closest simulated opening percentage. It is never a current mana reading.
local function openingBand(power, cap)
    if plainNumber(power) and plainNumber(cap) and cap > 0 and power >= 0 and power <= cap then
        return math.max(1, math.floor(4 * power / cap + .5)) * 25
    end
end

-- When the advice can next change with no event: the earliest end of a cooldown read this refresh, less the
-- 0.1 s by which onCooldown counts a spell as ready early, or of the seal, Holy Shield or Consecration. Seal of Fury
-- already counts R.RENEW_FURY before its end.
local function nextDue()
    local now, due = GetTime(), nil
    for _, ready in pairs(COOLDOWNS) do
        local at = ready - 0.1
        if at > now and (not due or at < due) then due = at end
    end
    local c = R.casts
    if c then
        local at = c.seal
        if at and c.seal_name == FURY and at - R.RENEW_FURY > now then at = at - R.RENEW_FURY end
        if at and at > now and (not due or at < due) then due = at end
        at = c.shield
        if at and at > now and (not due or at < due) then due = at end
        at = c.ground
        if at and at > now and (not due or at < due) then due = at end
    end
    R.due = due
end

local function finishReads()
    R.cooldowns, R.usables, R.refreshGUID = nil, nil, nil
    R.refreshTarget, R.refreshPreview = nil, nil
end

-- "dungeon" or "world" while missingSeal fills the Next line, else nil. Set by nextAction on each refresh.
local sealDue

local function nextAction(profile, why, d, plain)
    local pick, opening, survival
    sealDue = nil
    local casting
    if R.pull or why == "target" then
        casting = call("casting", UnitCastingInfo, "player") or call("channel", UnitChannelInfo, "player")
        if not plainString(casting) then casting = nil end
    end
    -- After UNIT_AURA the seal and buff checks need the same reading. A restricted source on
    -- an unrelated buff can still leave the narrower seal check readable.
    local current
    if not R.pull and R.auras_changed then
        local ok, list = pcall(myAuras)
        if ok then current = list or false end
    end
    if why == "target" then pick, opening = opener(profile, d, GetTime(), current) end
    -- Holy Wrath before the pull goes after the seal and before the opening Judgement (R.wrathBefore).
    local wrath, wrathWhy
    if opening and not R.pull then wrath, wrathWhy = R.wrathBefore(d, GetTime(), profile) end
    if wrath and pick and SEALS[pick] then
        -- Named only when the mana covers the seal, Holy Wrath and the opening Judgement; otherwise it comes up once
        -- the seal is on.
        local mana = call("opener_mana", UnitPower, "player", 0)
        local judge = d.spells[JUDGE]
        local need = (d.spells[pick].cost or 0) + (d.spells[wrath].cost or 0) + (judge and judge.cost or 0)
        if not plainNumber(mana) or mana >= need then opening = "Before pull, then Holy Wrath and Judgement" end
    elseif wrath and (pick or opening == "Seal ready, waiting for Judgement") then
        pick, opening = wrath, wrathWhy
    end
    -- Before a dungeon pull whose sizes take different seals, the line names both with their sizes.
    local seals = R.prepullSeals(d)
    local sizes = seals and R.prepullSplit(d) and "  (" .. seals .. ")" or ""
    if opening then opening = opening .. sizes
    elseif not R.pull and not casting and not hasTarget() then
        local inside
        pick, opening, inside = missingSeal(profile, d, GetTime(), current)
        sealDue = pick and (inside and "dungeon" or "world") or nil
    end
    -- Only a recovery decision from this refresh can suppress the warning about another enemy.
    -- R.pick also sets the mode when the best available action is melee.
    R.mode = nil
    if casting then
        pick, opening, R.pair = nil, nil, nil
        if plain then nextText:SetText("Casting " .. casting) end
    elseif opening then
        if plain then nextText:SetText((pick and pick .. "  " or "") .. opening) end
    elseif R.lost then
        if plain then nextText:SetText("Next: casts hidden in combat, follow the list") end
    else
        if not R.pull and why ~= "target" and hasTarget() then syncSeal(GetTime(), current) end
        pick = R.pick(profile, d, GetTime())
        survival = R.survivalCover(pick, d, GetTime())
        profile = R.active or profile
        if plain then nextText:SetText("Next: " .. (pick or "melee") ..
            (pick == GROUND and R.groundRank and " (Rank " .. R.groundRank .. ")" or "") ..
            (R.pull and R.pair and (" + " .. R.pair .. (R.pair == GROUND and R.groundRank
                and " (Rank " .. R.groundRank .. ")" or "")) or "") ..
            (R.mode and "  " .. R.mode or "") .. (R.left and "  ~" .. math.ceil(R.left) .. "s left" or "") .. sizes) end
        if pick and R.pull and pick ~= R.pull.last_pick then
            R.pull.picks, R.pull.last_pick = R.pull.picks + 1, pick
        end
    end
    local i = 0
    if plain then
        for _, name in ipairs(profile.priority) do
            if name ~= CRUSADER or R.canCrusade(d) then
                i = i + 1
                if i > LINES then break end
                local color = name == pick and "|cff40ff60" or "|cffd0d0d0"
                lines[i]:SetText(string.format("%s%d. %s|r |cff909090%s|r", color, i, name, WHEN[name] or ""))
            end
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
    return profile, pick, opening, survival, casting, current, i
end

local function highlights(profile, why, pick, costly, opening, casting, current, plain)
    -- Aura changes can be made during a pull. Other self-buffs and opening seals are for before combat.
    local glowing, buffs, fury = GLOWING, nil, nil
    -- Without the client's colour curves the button stays dark: a plain highlight would ask for mana you may not have.
    local onMana = costly and ns.ui and ns.ui.armed and ns.ui.armed(R.costlyShare, "gold", true)
    for j = #glowing, 1, -1 do glowing[j] = nil end
    R.glowLabels = nil
    if R.pull then
        glowing[1] = pick
        R.prep = nil
        if pick and R.pair and not R.lost then glowing[#glowing + 1] = R.pair end
        if onMana then glowing[#glowing + 1] = costly end
        local switch = combatAura(profile, why)
        if switch then glowing[#glowing + 1] = switch end
        -- Righteous Fury or a blessing that was due when the pull began stays due until it is cast. A Righteous
        -- Fury that was missing, not only near its end, also takes the Next line.
        for _, name in ipairs(R.rebuff or NO_BUFFS) do
            glowing[#glowing + 1] = name
            if name == "Righteous Fury" and R.furyMissing and not casting and not R.lost then fury = "pull" end
        end
    else
        local okB, need = pcall(R.buffs, profile, current)
        buffs = okB and need or {}
        glowing = buffs
        if okB then
            R.rebuff = R.rebuff or {}
            for i = #R.rebuff, 1, -1 do R.rebuff[i] = nil end
            for _, name in ipairs(buffs) do
                if name == "Righteous Fury" or name:find("^Blessing of ") then R.rebuff[#R.rebuff + 1] = name end
            end
        end
        if not okB then R.glow_error = tostring(need) end
        -- With a living enemy targeted, or a seal missing between dungeon pulls, the next ability glows beside the
        -- missing self-buffs. Elsewhere a missing seal is on the panel only, so the bars don't glow while you travel.
        if pick and (sealDue == "dungeon" or hasTarget()) then
            glowing = GLOWING
            glowing[1] = pick
            for _, buff in ipairs(buffs) do glowing[#glowing + 1] = buff end
        end
        -- Pull sizes that take different seals: both seals glow with their sizes, except the one already up.
        local split = (sealDue or hasTarget()) and R.prepullSplit(R.d)
        if split then
            local now = GetTime()
            local up = R.casts and R.casts.seal and R.casts.seal > now + 1.5 and R.casts.seal_name
            if glowing ~= GLOWING then
                glowing = GLOWING
                for _, buff in ipairs(buffs) do glowing[#glowing + 1] = buff end
            end
            for _, seal in ipairs({ CRUSADER, FURY }) do
                local listed = false
                for _, name in ipairs(glowing) do listed = listed or name == seal end
                if seal ~= up and not listed then glowing[#glowing + 1] = seal end
            end
            R.glowLabels = split
        end
        if plain and not casting and not opening and #buffs > 0 then nextText:SetText("Before the pull: " .. table.concat(buffs, ", ")) end
        -- The seal opener fills the Next line with an enemy targeted. A missing or ending Righteous Fury takes
        -- that line first: all of a paladin tank's threat is Holy, and Righteous Fury multiplies it.
        if opening then
            for _, name in ipairs(buffs) do
                if name == "Righteous Fury" then fury = "before"; break end
            end
        end
    end
    if plain and fury then
        nextText:SetText((fury == "pull" and "Missing: Righteous Fury" or "Before the pull: Righteous Fury")
            .. (pick and (", then " .. pick) or ""))
    end
    for name in pairs(KINDS) do KINDS[name] = nil end
    for _, name in ipairs(glowing) do KINDS[name] = "blue" end
    if fury then KINDS["Righteous Fury"] = "gold"
    elseif pick then
        KINDS[pick] = "gold"
        if R.pull and R.pair and not R.lost then KINDS[R.pair] = "gold" end
    end
    if onMana then KINDS[costly] = onMana end
    local ok, hint = pcall(R.glow, glowing, KINDS)
    if not ok then R.glow_error = tostring(hint) end
    if R.pull then
        local p = R.pull
        if pick and R.pair and not R.lost and frame:IsShown() then
            local pairHint = p.pairHint or {}
            pairHint.pick, pairHint.pair, pairHint.profile, pairHint.time = pick, R.pair, profile.label, GetTime()
            p.pairHint = pairHint
        else
            p.pairHint = nil
        end
        if pick and (pick == GROUND or R.pair == GROUND) and R.groundID and not R.lost and frame:IsShown() then
            local sample = p.groundHint or {}
            sample.time, sample.id = p.pairHint and p.pairHint.time or GetTime(), R.groundID
            sample.key, sample.button = ok and hint or nil, ok and (R.groundMatch or "off") or "error"
            p.groundHint = sample
        else
            p.groundHint = nil
        end
    end
    return buffs, fury, ok, hint
end

local function panelState(st, d, profile, why, pick, casting, fury, buffs, ok, hint)
    st.groundRank = (pick == GROUND or (pick and R.pair == GROUND)) and R.groundRank or nil
    st.groundKey = ok and st.groundRank and hint or nil
    st.blockedKey = st.groundKey and R.blockedKey or nil
    st.groundHelp = ok and (pick == GROUND or (pick and R.pair == GROUND)) and R.groundHelp or nil
    st.left = not st.compact and R.pull and R.left and math.ceil(R.left) or nil
    st.mode = R.pull and R.mode or nil
    st.objective, st.reason, st.history, st.budget, st.lead = nil, nil, nil, nil, nil
    st.preview, st.preview2, st.timers = nil, nil, nil
    -- Compact shows neither the list nor the detail notes, so their text is not built.
    local detail = not st.compact
    if R.pull and R.objective and not R.lost and not casting then
        st.objective = R.objective
        st.reason = R.reason or (pick == CRUSADER and "Apply the Judgement debuff") or nil
        if st.upcoming then st.preview, st.preview2 = R.preview, R.preview2 end
        if detail then st.history, st.budget, st.lead = R.history, R.budget, R.lead end
        local timers = TIMERS
        for j = #timers, 1, -1 do timers[j] = nil end
        if detail then
            local now = GetTime()
            for _, name in ipairs(profile.priority) do
                local rule = d.spells[name]
                if rule then
                    local cooling, wait = onCooldown(name, rule, now)
                    if cooling then timers[#timers + 1] = name .. "=" .. math.ceil(wait) end
                end
            end
        end
        if #timers > 0 then st.timers = table.concat(timers, "|") end
    end
    -- The badge and the explanation use the same count from this refresh.
    local pull = (why == "auto" or why == "boss") and (R.pull or R.last)
    st.count = pull and pull.attackers or nil
    st.uncertain = pull and pull.uncertain or nil
    st.because, st.taunt = nil, nil
    st.rebuff = nil
    -- Between pulls in a dungeon, the PC's written tips for it (RotationData dungeon_tips, pipeline/dungeon_tips.py):
    -- the mobs worth opening on with Crusader and Judgement, and the ones Exorcism hits. The game hides each mob's
    -- name there, so the player applies them.
    st.tips = nil
    if not R.pull and d.dungeon_tips then
        local inside = call("tips_instance", IsInInstance)
        local zone = inside == true and L.instance("tips_zone")
        st.tips = plainString(zone) and d.dungeon_tips[zone] or nil
    end
    if R.pull and R.rebuff and #R.rebuff > 0 then
        -- Righteous Fury on the Next line is left out of the note.
        if fury then
            for _, name in ipairs(R.rebuff) do
                if name ~= "Righteous Fury" then st.rebuff = (st.rebuff and st.rebuff .. ", " or "") .. name end
            end
        else
            st.rebuff = table.concat(R.rebuff, ", ")
        end
    elseif sealDue then
        -- The seal has the Next line, so the other missing buffs move to a note. The aura has its own.
        for _, name in ipairs(buffs) do
            if name ~= "Righteous Fury" and name ~= auraName(R.aura) then
                st.rebuff = (st.rebuff and st.rebuff .. ", " or "") .. name
            end
        end
    end
    if R.pull and not R.lost then
        local source = why == "chosen" and "Pull size chosen" or why == "boss" and "Boss"
            or why == "auto" and st.count and (st.count == 1 and "1 attacker" or st.count .. " attackers")
            or "Count unknown"
        st.because = detail and source .. (R.objective and ("   " .. objectives[R.objective] .. ": " .. (R.cause or "chosen")) or "") or nil
        local p = R.pull
        -- Switching enemies would contradict the instruction to recover this target.
        if p.loose and R.mode ~= "Recover threat" then
            local now = GetTime()
            local ready
            for _, name in ipairs(JUDGEMENTS) do
                local rule = d.spells[name]
                if rule and not onCooldown(name, rule, now) then ready = ready or name end
            end
            local fury = R.casts.seal and R.casts.seal > now and R.casts.seal_name == FURY
            st.taunt = (p.looseHealer and "On your healer: " or "Not on you: ") .. (p.looseName or (p.loose == 1 and "1 enemy" or p.loose .. " enemies"))
                .. (ready and fury and ("   Target it, " .. ready) or ready and "   Target it, Seal of Fury, " .. ready
                    or "   Judgement on cooldown")
        end
    end
end

function R.refresh()
    local d = data()
    if not frame then return end
    local s = settings()
    if not d then
        fade(s)
        title:SetText("FPL rotation")
        nextText:SetText("No rotation data installed")
        for i = 1, LINES do lines[i]:SetText("") end
        if R.view then
            EMPTY.width = tonumber(s.width)
            draw(EMPTY)
        end
        return
    end
    if not R.pull and d.openingPlans then
        local band = openingBand(call("before_power", UnitPower, "player", 0),
                                 call("before_cap", UnitPowerMax, "player", 0))
        R.beforeMana = band and { at = GetTime(), band = band } or nil
    end
    -- Profile selection, priority, paired cast and countdown share readings only within this refresh.
    for rule in pairs(COOLDOWNS) do COOLDOWNS[rule] = nil end
    for rule in pairs(USABLES) do USABLES[rule] = nil end
    R.cooldowns, R.usables, R.refreshGUID = COOLDOWNS, USABLES, nil
    fade(s)
    R.sample()
    local profile, why = R.profile(d, s)
    -- The plain text lines are the fallback for the styled panel: with the panel up, skip formatting them.
    local plain = not R.view
    if plain then
        local label = profile.label
        if profile.kind == "boss" and not profile.generic then label = "Boss (" .. profile.label .. ")" end
        if why == "inferred" then label = "Single trash, count unknown" end
        if why == "default" then
            label = "Count unknown"
        end
        title:SetText("FPL rotation: " .. label)
    end
    local profileNow, pick, opening, survival, casting, current, i = nextAction(profile, why, d, plain)
    profile = profileNow
    -- Alone, with nothing else ready: a spell worth casting only above a share of your mana (RotationSolo.lua).
    local costly = R.pull and not pick and not casting and not R.lost and R.costly or nil
    local buffs, fury, ok, hint = highlights(profile, why, pick, costly, opening, casting, current, plain)
    -- The next planned talent while a point is unspent, out of combat, unless the setting is off.
    local talent
    if not R.pull and s.talents ~= false then
        local okT, name = pcall(R.talentHint)
        talent = okT and name or nil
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
    if not R.view then nextDue(); finishReads(); return end
    -- One state table, filled in place: the panel compares it with its own copy of the last one.
    local st = STATE
    st.compact, st.rows, st.upcoming = s.compact == true, tonumber(s.rows) or 8, s.upcoming ~= false
    panelState(st, d, profile, why, pick, casting, fury, buffs, ok, hint)
    nextDue()
    finishReads()
    st.opening, st.casting, st.fury, st.pull = opening, casting, fury, R.pull ~= nil
    -- The big icon is the cast that spends the global cooldown and the Judgement goes beside it, whichever of the two
    -- the advice ranked first: both are pressed now, and the big icon doesn't change when the Judgement is used.
    local pair = R.pull and not R.lost and not fury and R.pair or nil
    local rule = pair and d.spells[pick]
    if rule and rule.gcd == false then st.pick, st.pair = pair, pick else st.pick, st.pair = pick, pair end
    st.pairSeal = nil
    if st.pick == JUDGE or st.pick == SWIFT or st.pair == JUDGE or st.pair == SWIFT then
        local seal = R.casts.seal and R.casts.seal > GetTime() and R.casts.seal_name or nil
        if st.pick == JUDGE or st.pick == SWIFT then
            st.reason = L.judgementNote(seal)
        else
            st.pairSeal = seal
        end
    end
    st.costly, st.costlyShare = costly, costly and R.costlyShare
    st.survival = R.pull and not R.lost and not fury and survival ~= st.pick and survival or nil
    st.profile, st.why, st.lost, st.buffs = profile, why, R.lost, not R.pull and not opening and buffs or nil
    st.spells, st.new, st.when = d.spells, d.new, WHEN
    st.width, st.eui, st.aura, st.aura_running = tonumber(s.width), s.eui == true,
        not (R.pull and R.auraWait) and auraName(R.aura) or nil, auraRunning(R.aura)
    st.auraSizes = not R.pull and not R.solo and EVENT_MODES[s.objective or "auto"] and R.auraSplit(d) or nil
    -- Shown with no enemy targeted too, since the seal goes on before the pull. The Next line can already hold it.
    local seals = R.prepullSeals(d)
    st.seals = not (opening and seals and opening:find(seals, 1, true)) and seals or nil
    if not R.pull then R.sealAdvice = frame:IsShown() and seals or nil end
    st.prep = not R.pull and s.prep ~= false and R.prep or nil
    st.talent = talent
    st.trinket = nil
    if not R.pull and s.prep ~= false and ns.trinkets then
        local okL, line = pcall(ns.trinkets.line)
        st.trinket = okL and line or nil
    end
    draw(st)
    if R.cues then R.cues.panel(frame:IsShown() and st or nil) end
end

function R.show(on)
    local s = settings()
    s.shown = on
    if not on and R.pull then
        R.pull.groundHint, R.pull.pairHint, R.pull.pairPending, R.pull.holdHint = nil, nil, nil, nil
    end
    if on then
        build():Show()
        R.dirty = true
    elseif frame then
        frame:Hide()
        pcall(R.glow, nil)
        if R.cues then R.cues.panel(nil) end
    end
end

-- Pulls --------------------------------------------------------------------------------------------------

-- An error stops the hint until the next pull; the first one is saved with the pull.
function R.fail(err)
    finishReads()
    R.error, R.lost = tostring(err), true
    if R.pull and not R.pull.error then R.pull.error = R.error:sub(1, 200) end
end

L.pin, L.openingBand = pin, openingBand
