-- API tests, pull start and end, the /fpl rotation commands and the event frame.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local KEEP_PULLS, secret, note, targetGUID, call = L.KEEP_PULLS, L.secret, L.note, L.targetGUID, L.call
local plainNumber, plainString, data, settings = L.plainNumber, L.plainString, L.data, L.settings
local scoreDeath, objectives, seedPlates, engaged = L.scoreDeath, L.objectives, L.seedPlates, L.engaged
local isBoss, keyOf, bossMatch, formAura, myAuras = L.isBoss, L.keyOf, L.bossMatch, L.formAura, L.myAuras
local pin, openingBand = L.pin, L.openingBand
local instanceKind      -- defined below

-- API tests ------------------------------------------------------------------------------------------------

-- Untested client APIs, tried with no arguments: every Get, Is, Has or Can function of C_DamageMeter and
-- C_AssistedCombat (never one that changes anything, such as a Reset). Each result is "missing", "error: ...",
-- "nil", or its type with "secret" when hidden; a table lists its plain and secret fields.
local PROBED = { "C_DamageMeter", "C_AssistedCombat" }

local function describe(v)
    if secret(v) then return "secret" end
    if type(v) ~= "table" then return type(v) .. (type(v) ~= "function" and (" " .. tostring(v):sub(1, 40)) or "") end
    local plain, hidden, keys = 0, 0, {}
    for k, x in pairs(v) do
        if secret(x) then hidden = hidden + 1 else plain = plain + 1 end
        if #keys < 6 then table.insert(keys, tostring(k)) end
    end
    return string.format("table: %d plain, %d secret (%s)", plain, hidden, table.concat(keys, ","))
end

function R.probeApis()
    local out = {}
    for _, lib in ipairs(PROBED) do
        local t = _G[lib]
        if type(t) ~= "table" then
            out[lib] = "missing"
        else
            local names = {}
            for name, fn in pairs(t) do
                if type(fn) == "function" and (name:match("^Get") or name:match("^Is") or name:match("^Has")
                    or name:match("^Can")) then table.insert(names, name) end
            end
            table.sort(names)
            local res = {}
            for _, name in ipairs(names) do
                local ok, a = pcall(t[name])
                res[name] = ok and (a == nil and "nil" or describe(a)) or ("error: " .. tostring(a):sub(1, 80))
            end
            out[lib] = res
        end
    end
    -- The damage meter's session getters need a session type and a meter type: try each pair the client's enums
    -- name, and look one level into the first source of each result.
    local dm, enums = _G.C_DamageMeter, _G.Enum
    if type(dm) == "table" and type(dm.GetCombatSessionFromType) == "function" and type(enums) == "table"
        and type(enums.DamageMeterSessionType) == "table" and type(enums.DamageMeterType) == "table" then
        local sessions = {}
        for sname, st in pairs(enums.DamageMeterSessionType) do
            for mname, mt in pairs(enums.DamageMeterType) do
                local ok, session = pcall(dm.GetCombatSessionFromType, st, mt)
                local text = ok and (session == nil and "nil" or describe(session)) or ("error: " .. tostring(session):sub(1, 60))
                if ok and type(session) == "table" and not secret(session) then
                    for k, v in pairs(session) do
                        if type(v) == "table" and not secret(v) and type(v[1]) == "table" then
                            text = text .. "; " .. k .. "[1]: " .. describe(v[1])
                        end
                    end
                end
                sessions[sname .. "/" .. mname] = text
            end
        end
        out.C_DamageMeter_sessions = sessions
    end
    return { time = time(), combat = R.pull ~= nil, instance = instanceKind(), results = out }
end

-- "party", "raid" and so on, or "none". IsInInstance can be secret in combat: then the last plain answer.
local lastKind = "none"
function instanceKind()
    local ok, inside, kind = pcall(IsInInstance)
    if not ok or secret(inside) or secret(kind) then return lastKind end
    lastKind = inside and type(kind) == "string" and kind or "none"
    return lastKind
end

-- Saved in FPLRotationDB.api_tests: the last out of combat and the last in combat, inside and outside instances.
function R.saveProbe(say)
    local _, db = settings()
    local ok, result = pcall(R.probeApis)
    if not ok then result = { time = time(), error = tostring(result) } end
    db.api_tests = type(db.api_tests) == "table" and db.api_tests or {}
    local key = (result.combat and "combat" or "idle") .. "_" .. (result.instance == "none" and "world" or "instance")
    db.api_tests[key] = result
    if say then
        for lib, res in pairs(result.results or {}) do
            if type(res) ~= "table" then say(lib .. ": " .. res)
            else
                for name, v in pairs(res) do say(lib .. "." .. name .. ": " .. v) end
            end
        end
        say("Saved as " .. key .. ". /reload to write it to disk.")
    end
end

function R.startPull()
    R.lost = false
    R.left, R.mode = nil, nil
    local kind = instanceKind()
    R.prep = nil                    -- consumables and kits are for before the pull, panel shown or not
    R.pull = { start = time(), began = GetTime(), reads = {}, casts = 0, picks = 0, boss = R.encounter and true, encounter = R.encounter,
        instance = kind ~= "none" and kind or nil, accuracy = {} }
    -- What the panel said about the opening seal and the seal that was up, for the self-check.
    local seal = R.casts.seal and R.casts.seal > GetTime() and R.casts.seal_name or nil
    R.pull.sealUp = seal
    if R.sealAdvice then R.pull.opener = { advice = R.sealAdvice, seal = seal } end
    if C_Timer and C_Timer.After then C_Timer.After(3, function() if R.pull then R.saveProbe() end end) end
    R.encounter = nil
    if R.selfCheck then R.selfCheck.startPull() end
    if R.sampling then R.sampling(true) end
    if data() then
        seedPlates()
        R.engaged_time = GetTime()
        local n = engaged()
        R.pull.attackers, R.pull.peak = n, n
        if n and n > 0 then R.pull.lastCount, R.pull.lastUncertain = n, R.pull.uncertain end
        R.pull.boss = R.pull.boss or isBoss() or nil     -- ENCOUNTER_START before the pull counts
        local d = data()
        local profile, why = R.profile(d)
        local zone = L.instance("forecast_zone")
        local power, cap
        if d.from_pc and plainString(zone) and d.zone == zone then
            power = call("forecast_power", UnitPower, "player", 0)
            cap = call("forecast_cap", UnitPowerMax, "player", 0)
            if d.openingPlans then
                local band = openingBand(power, cap)
                local recent = R.beforeMana and GetTime() - R.beforeMana.at <= 1.25
                R.pull.openingBand = band or (recent and R.beforeMana.band) or nil
                note("opening_mana", band and "live" or recent and "prepull" or "unknown")
            end
        end
        R.beforeMana = nil
        if d.from_pc and plainString(zone) and d.zone == zone and profile.seconds
            and (why == "auto" or (why == "boss" and not profile.generic)) then
            local p = R.pull
            local level = call("forecast_level", UnitLevel, "player")
            p.level = plainNumber(level) and level or nil
            p.zone, p.opening, p.initialCount, p.partial = zone, profile.label, n, p.uncertain
            local factor = p.level == d.level and not p.partial and profile.timing or 1
            p.forecastSeconds = profile.seconds * factor
            p.accuracy.duration = { predicted = p.forecastSeconds, raw = profile.seconds, spend = profile.spend }
            if plainNumber(power) and plainNumber(cap) and cap > 0 and profile.spend then
                R.pull.accuracy.mana = { predicted = math.min(cap, math.max(0, power - profile.spend)) }
            end
        end
    end
end

function R.endPull()
    local p = R.pull
    if not p then return end
    R.prepared, R.openerChoice, R.kept, R.openedFury = nil, nil, nil, nil
    scoreDeath(p, GetTime(), targetGUID())
    local d = data()
    -- A death can remove the final nameplate before combat ends. Only the recap uses this count.
    if (not p.attackers or p.attackers == 0) and p.lastCount then
        p.attackers, p.uncertain = p.lastCount, p.lastUncertain
    end
    local final, why
    if d then final, why = R.profile(d) end
    local unknown = why == "default" or why == "inferred"
    local label = unknown and "Count unknown" or (final and final.label)
    R.pull, R.last = nil, p
    local check = R.selfCheck and R.selfCheck.endPull()
    if R.sampling then R.sampling(false) end
    R.auras_changed = true          -- the buff check and prep list, cleared in the pull, are read again at once
    if not d then return end
    local _, db = settings()
    local player = call("accuracy_player", UnitGUID, "player")
    if p.accuracy and p.accuracy.duration then
        p.accuracy.duration.observed = GetTime() - p.began
        if p.accuracy.revised then p.accuracy.revised.observed = p.accuracy.duration.observed end
        local power = call("forecast_end", UnitPower, "player", 0)
        if p.accuracy.mana and plainNumber(power) then p.accuracy.mana.observed = power
        else p.accuracy.mana = nil end
    end
    if p.accuracy and p.accuracy.planMana then
        local power = call("plan_end", UnitPower, "player", 0)
        if plainNumber(power) then p.accuracy.planMana.observed = power else p.accuracy.planMana = nil end
    end
    if plainString(player) and p.accuracy and (p.accuracy.planMana or p.accuracy.lifetime or p.accuracy.lead or p.accuracy.duration) then
        if type(db.accuracy) ~= "table" then db.accuracy = {} end
        table.insert(db.accuracy, { guid = player, start = p.start, snapshot = d.snapshot_id,
            zone = p.zone, level = p.level, opening = p.opening, final = label, failed = p.error ~= nil,
            initialCount = p.initialCount, peak = p.peak, uncertain = unknown or p.partial, expanded = p.expanded,
            revised = p.accuracy.revised, lifetime = p.accuracy.lifetime, lead = p.accuracy.lead, duration = p.accuracy.duration,
            mana = p.accuracy.mana, planMana = p.accuracy.planMana })
        while #db.accuracy > 200 do table.remove(db.accuracy, 1) end
    end
    db.pulls[#db.pulls + 1] = { start = p.start, seconds = math.floor((GetTime() - p.began) * 10 + 0.5) / 10,
        attackers = p.peak or p.attackers, boss = p.boss, casts = p.casts, picks = p.picks, reads = p.reads, error = p.error,
        instance = p.instance, objectives = p.objectives, uncertain = unknown or p.uncertain, groundCasts = p.groundCasts,
        profile = label, profileSource = why, data_snapshot = d.snapshot_id, lastCount = p.lastCount, solo = p.solo,
        pairCasts = p.pairCasts, bossProfile = p.bossProfile, opener = p.opener, check = check }
    while #db.pulls > KEEP_PULLS do table.remove(db.pulls, 1) end
    if R.cues then R.cues.endPull(p, db, d.snapshot_id) end
    R.dirty = true
end

-- Commands -----------------------------------------------------------------------------------------------

local function showReads(db, say)
    local p = db.pulls[#db.pulls]
    if not p then say("no pull recorded yet"); return end
    local parts = {}
    for k, v in pairs(p.reads or {}) do parts[#parts + 1] = k .. "=" .. v end
    table.sort(parts)
    if p.bossProfile then say("After " .. p.bossProfile .. " the final profile was " .. p.profile .. ".") end
    if p.pairCasts then
        local both, later = 0, 0
        for _, event in ipairs(p.pairCasts) do
            if event.groundRank and event.groundCast then
                say(string.format("Consecration pair %.1fs  suggested %s%s, latest %s, cast %s", event.at,
                    tostring(event.groundRank), event.groundKey and " " .. event.groundKey or "",
                    tostring(event.latestRank or "?"), tostring(event.groundCast)))
            end
            if event.delay then
                if event.delay <= 500 then both = both + 1 else later = later + 1 end
            end
        end
        say(string.format("Paired hints with a cast: %d. Both seen within 0.5s: %d. 501-1000 ms: %d.",
            #p.pairCasts, both, later))
    end
    for _, event in ipairs(p.groundCasts or {}) do
        local advice = event.same == nil and "no recent hint" or
            ("suggested " .. tostring(event.recommended or "?") .. (event.key and " " .. event.key or "")
             .. ", button " .. event.button)
        say(string.format("Consecration %.1fs  %s, cast %s", event.at, advice, tostring(event.cast or "?")))
    end
    say(string.format("last pull: peak %s attackers, last count %s, %d casts seen, %d hints; reads %s",
        tostring(p.attackers or "?"), tostring(p.lastCount or "?"),
        p.casts or 0, p.picks or 0, table.concat(parts, ", ")))
    if p.error then say("error: " .. p.error) end
end

local function showHelp(s, say)
    say("/fpl rotation                show or hide the panel")
    say("/fpl rotation auto|boss|1|2-4|5+  pick the pull size (now " .. s.profile .. ")")
    say("/fpl rotation lock           lock or unlock the panel (now " .. (s.locked and "locked" or "unlocked") .. ")")
    say("/fpl rotation scale <0.5-2>  panel size (now " .. tostring(s.scale or 1) .. ")")
    say("/fpl rotation objective auto|speed|sustain|threat|survival")
    say("/fpl rotation reset          move the panel back to where it started, size auto")
    say("/fpl rotation width <n|auto> the panel's width; auto is 300 (now "
        .. tostring(s.width or "auto") .. ")")
    say("/fpl rotation height <n|auto> the compact panel's height; auto is 184 (now "
        .. tostring(s.height or "auto") .. ")")
    say("/fpl rotation fade           fade out of combat with no enemy targeted (now "
        .. (s.fade == false and "off" or "on") .. ")")
    say("/fpl rotation eui            use EllesmereUI's panel style (now " .. (s.eui and "on" or "off") .. ")")
    say("/fpl rotation compact        hide the conditions and notes (now " .. (s.compact and "on" or "off") .. ")")
    say("/fpl rotation prep           show prep items in your bags (now "
        .. (s.prep ~= false and "on" or "off") .. ")")
    say("/fpl rotation talents        the next planned talent while a point is unspent (now "
        .. (s.talents ~= false and "on" or "off") .. ")")
    say("/fpl rotation rows <3-8>     how many abilities the list shows (now " .. tostring(s.rows or 8) .. ")")
    say("/fpl rotation buttons        action bar glow on or off")
    say("/fpl rotation emergency      emergency cues on Bulwark, Lay on Hands, Divine Shield, Holy Light")
    say("/fpl rotation healthpotion   health potion cue under 30% health (now "
        .. (s.health_potion ~= false and "on" or "off") .. ")")
    say("/fpl rotation manapotion     mana potion cue under 20% mana (now " .. (s.mana_potion and "on" or "off") .. ")")
    say("/fpl rotation useitems       cues for worn items with a use effect (now "
        .. (s.use_items ~= false and "on" or "off") .. ")")
    say("/fpl rotation cleanse        blue highlight on your Cleanse button for an effect it removes from the group")
    say("/fpl rotation check [key]    inspect buttons and optional Shift and Ctrl bindings")
    say("/fpl rotation test           try the damage meter and assisted combat APIs (also runs 3 s into each pull)")
    say("/fpl rotation reads          what the game let the panel read in the last pull")
end

local function panelSetting(arg, value, say, s)
    if arg == "lock" then
        s.locked = not s.locked
        if ns.rotationView and ns.rotationView.updateGrip then pcall(ns.rotationView.updateGrip) end
        say("rotation panel " .. (s.locked and "locked" or "unlocked"))
    elseif arg == "scale" then
        local n = tonumber(value)
        if not n or n < 0.5 or n > 2 then
            say("usage: /fpl rotation scale <0.5-2> (now " .. tostring(s.scale or 1) .. ")"); return true
        end
        s.scale = n
        if L.frame then
            if s.point then pin(L.frame, n) else L.frame:SetScale(n) end
        end
        say("rotation panel scale " .. n)
    elseif arg == "reset" then
        s.point, s.width, s.height, s.prepRows = nil, nil, nil, nil
        -- The starting place is the panel's centre, so the size comes first.
        if R.view then R.view.resize() end
        if L.frame then R.place(L.frame) end
        R.dirty = true
        say("rotation panel moved back to where it started, size auto")
    elseif arg == "width" or arg == "height" then
        local view = ns.rotationView or {}
        local lo, hi = view.MIN_W or 220, view.MAX_W or 420
        if arg == "height" then lo, hi = view.MIN_H or 160, view.MAX_H or 320 end
        local n = tonumber(value)
        if value == "auto" then n = nil
        elseif not n or n < lo or n > hi then
            say("usage: /fpl rotation " .. arg .. " <" .. lo .. "-" .. hi .. "|auto> (now " .. tostring(s[arg] or "auto") .. ")")
            return true
        else n = math.floor(n + 0.5) end
        s[arg] = n
        R.dirty = true
        say("rotation panel " .. arg .. ": " .. tostring(n or "auto"))
    elseif arg == "fade" then
        s.fade = s.fade == false
        R.dirty = true
        say("rotation panel fade: " .. (s.fade and "on" or "off"))
    elseif arg == "eui" then
        s.eui = not s.eui
        if ns.ui and ns.ui.refreshWindows then ns.ui.refreshWindows() end
        R.dirty = true
        say("rotation panel EllesmereUI style: " .. (s.eui and "on" or "off")
            .. ((s.eui and type(EllesmereUI) ~= "table") and " (EllesmereUI isn't loaded, so nothing changes)" or ""))
    elseif arg == "compact" then
        s.compact = not s.compact
        R.dirty = true
        say("rotation panel compact: " .. (s.compact and "on" or "off"))
    elseif arg == "talents" then
        s.talents = s.talents == false
        R.dirty = true
        say("rotation panel talent hint: " .. (s.talents ~= false and "on" or "off"))
    elseif arg == "prep" then
        s.prep = s.prep == false
        -- The buff check caches the prep list for up to five seconds.
        R.prep, R.bags, R.need = nil, nil, nil
        R.dirty = true
        say("rotation panel prep reminders: " .. (s.prep ~= false and "on" or "off"))
    elseif arg == "rows" then
        local n = tonumber(value)
        if not n or n < 3 or n > 8 or n % 1 ~= 0 then
            say("usage: /fpl rotation rows <3-8> (now " .. tostring(s.rows or 8) .. ")"); return true
        end
        s.rows = n
        R.dirty = true
        say("rotation panel rows: " .. n)
    elseif arg == "buttons" then
        s.buttons = s.buttons == false
        R.dirty = true
        if ns.trinkets then ns.trinkets.light() end
        say("action bar glow " .. (s.buttons and "on" or "off"))
    elseif arg == "emergency" then
        s.emergency = s.emergency == false
        if R.emergency then R.emergency.refresh() end
        say("emergency cues " .. (s.emergency ~= false and "on" or "off"))
    elseif arg == "healthpotion" or arg == "manapotion" or arg == "useitems" then
        local key, name = "health_potion", "health potion cue"
        if arg == "manapotion" then key, name = "mana_potion", "mana potion cue"
        elseif arg == "useitems" then key, name = "use_items", "worn item cues" end
        if key == "mana_potion" then s[key] = s[key] ~= true else s[key] = s[key] == false end
        if R.itemCues then R.itemCues.reload() end
        if ns.trinkets then ns.trinkets.light() end
        say(name .. " " .. (s[key] and "on" or "off"))
    elseif arg == "cleanse" then
        s.cleanse_overlay = s.cleanse_overlay == false
        if R.cleanseOverlay then R.cleanseOverlay.refresh() end
        say("Cleanse button highlight " .. (s.cleanse_overlay ~= false and "on" or "off"))
    else return false end
    return true
end

function R.command(arg, say, value)
    say = say or print
    local s, db = settings()
    local d = data()
    if arg == nil or arg == "" then
        R.show(not (L.frame and L.frame:IsShown()))
        say("rotation panel " .. ((L.frame and L.frame:IsShown()) and "shown" or "hidden") .. ". /fpl rotation help for more")
    elseif arg == "objective" then
        if not objectives[value] then
            say("usage: /fpl rotation objective auto|speed|sustain|threat|survival")
            return
        end
        s.objective, R.dirty, R.auras_changed = value, true, true
        say("Rotation objective: " .. objectives[value])
    elseif arg == "show" or arg == "on" then R.show(true)
    elseif arg == "hide" or arg == "off" then R.show(false)
    elseif arg == "test" then
        R.saveProbe(say)
    elseif arg == "check" then
        R.checkButtons(say, value)
    elseif arg == "reads" then
        showReads(db, say)
    elseif arg == "help" then
        showHelp(s, say)
    elseif not panelSetting(arg, value, say, s) then
        local found = arg == "auto"
        for _, p in ipairs(d and d.profiles or {}) do
            if arg == keyOf(p) or arg == p.label:lower() then found = true end
        end
        if not found then say("unknown pull size '" .. arg .. "': /fpl rotation help"); return end
        s.profile = arg
        R.dirty = true
        say("rotation pull size: " .. arg)
    end
end

local events = CreateFrame("Frame")
R.events = events
pcall(events.RegisterEvent, events, "UNIT_THREAT_SITUATION_UPDATE")
for _, event in ipairs({ "PLAYER_LOGIN", "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED",
    "UPDATE_SHAPESHIFT_FORMS", "UPDATE_SHAPESHIFT_FORM",
    "PLAYER_TARGET_CHANGED", "ENCOUNTER_START", "ENCOUNTER_END", "SPELLS_CHANGED", "PLAYER_LEVEL_UP", "LEARNED_SPELL_IN_SKILL_LINE",
    "PLAYER_TALENT_UPDATE", "TRAIT_CONFIG_UPDATED", "ACTIONBAR_SLOT_CHANGED", "ACTIONBAR_PAGE_CHANGED",
    "UPDATE_BONUS_ACTIONBAR", "UPDATE_MACROS", "UPDATE_BINDINGS", "PLAYER_ENTERING_WORLD", "PLAYER_LOGOUT" }) do
    pcall(events.RegisterEvent, events, event)
end
-- The player's own auras only: the unit form skips every other unit's. (Casts stay unfiltered: a secret unit must
-- still reach R.onCast, which then stops the hint.)
pcall(events.RegisterEvent, events, "UNIT_SPELLCAST_SUCCEEDED")
if not (events.RegisterUnitEvent and pcall(events.RegisterUnitEvent, events, "UNIT_AURA", "player")) then
    pcall(events.RegisterEvent, events, "UNIT_AURA")
end
-- Attacker sampling in a pull, whether or not the display is shown (a hidden frame gets no OnUpdate). Set at the
-- start of a pull and cleared at its end, so it costs nothing out of combat.
local function sampleFrame()
    local now = GetTime()
    if R.pull and now - (R.engaged_time or 0) >= R.sampleInterval then
        local ok, err = pcall(R.sample, now)
        if not ok then R.fail(err) end
    end
end
function R.sampling(on) events:SetScript("OnUpdate", on and sampleFrame or nil) end
if R.pull then R.sampling(true) end
local BAR_EVENTS = { ACTIONBAR_SLOT_CHANGED = true, ACTIONBAR_PAGE_CHANGED = true, UPDATE_BONUS_ACTIONBAR = true,
    UPDATE_MACROS = true, UPDATE_BINDINGS = true, PLAYER_ENTERING_WORLD = true }
R.bag_events = pcall(events.RegisterEvent, events, "BAG_UPDATE_DELAYED")
pcall(events.RegisterEvent, events, "PLAYER_EQUIPMENT_CHANGED")
R.plate_events = pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_ADDED")
    and pcall(events.RegisterEvent, events, "NAME_PLATE_UNIT_REMOVED")
local function handleEvent(event, ...)
    if event == "PLAYER_LOGIN" then
        R.restoreTimers()
        local d = R.rebuild()
        -- Cooldown times are plain out of combat: keep each running one for the hidden reads in combat.
        if not R.pull and d and d.spells then
            local now = GetTime()
            for name, rule in pairs(d.spells) do
                if rule.spell_id and (rule.cooldown or 0) > 0 then L.cooldownEnd(name, rule, now) end
            end
        end
        if settings().shown then R.show(true) end
        -- The out-of-combat API test runs on its own after each login or /reload.
        if C_Timer and C_Timer.After then C_Timer.After(5, function() if not R.pull then R.saveProbe() end end) end
    elseif event == "PLAYER_LOGOUT" then R.saveTimers()
    elseif event == "PLAYER_REGEN_DISABLED" then R.startPull(); R.dirty = true
    elseif event == "PLAYER_REGEN_ENABLED" then
        R.endPull()
        if R.page_changed then R.slots_changed, R.page_changed = true, nil end
        if R.stale then R.stale = nil; R.rebuild() end
    elseif event == "SPELLS_CHANGED" or event == "PLAYER_LEVEL_UP" or event == "LEARNED_SPELL_IN_SKILL_LINE"
        or event == "PLAYER_TALENT_UPDATE" or event == "TRAIT_CONFIG_UPDATED" then
        -- The book may still be filling in: read it a moment later, and only out of combat.
        if R.pull then R.stale = true
        elseif C_Timer and C_Timer.After then
            C_Timer.After(1, function()
                if R.pull then R.stale = true else pcall(R.rebuild) end    -- combat started: after it
            end)
        else R.rebuild() end
    elseif event == "PLAYER_TARGET_CHANGED" then
        if R.pull then R.pull.holdHint = nil end
        R.prepared, R.openerChoice, R.kept, R.openedFury = nil, nil, nil, nil
        -- A hidden GUID only identifies the target until the next selection.
        R.casts.currentJudgement = nil
        if not R.pull then
            R.last = nil
            -- Combat can hide the buff list before the next panel refresh.
            if L.frame and L.frame:IsShown() and (R.auras_changed or not R.lastAuras) then
                local readable, auras = pcall(myAuras, true)
                if readable and auras then R.lastAuras, R.lastAuraTime = auras, GetTime() end
            end
        end
        R.dirty = true
    elseif event == "UNIT_SPELLCAST_SUCCEEDED" then R.onCast(...)
    elseif event == "ENCOUNTER_START" then
        local id, name = ...
        local info = { id = plainNumber(id) and id or nil, name = plainString(name) and name or nil }
        if R.pull then
            R.pull.boss, R.pull.encounter, R.pull.named = true, info, nil
            R.pull.bossEnded, R.pull.bossProfile = nil, nil
            note("encounter", "seen")
        else R.encounter = info end
        R.dirty = true
    elseif event == "ENCOUNTER_END" then
        local id, name = ...
        local p = R.pull
        local active = p and p.encounter or R.encounter
        if active and active.id and plainNumber(id) and id ~= active.id then return end
        if active and not active.id and active.name and plainString(name) and name ~= active.name then return end
        if p and p.boss and not p.bossEnded then
            bossMatch(data(), p)
            p.bossEnded = GetTime()
            note("encounter", "ended")
        end
        R.encounter = nil
    else R.dirty = true end
end

events:SetScript("OnEvent", function(_, event, ...)
    if event == "UNIT_THREAT_SITUATION_UPDATE" then
        if R.pull then R.pull.threatChanged, R.dirty = true, true end
        return
    end
    if event == "NAME_PLATE_UNIT_ADDED" or event == "NAME_PLATE_UNIT_REMOVED" then
        local unit = ...
        if plainString(unit) then R.plates[unit] = event == "NAME_PLATE_UNIT_ADDED" or nil
        else R.plates_stale = true end                   -- a hidden unit token: look at all 40 next time
        if R.pull then R.engaged_time, R.dirty = 0, true end     -- count again at the next frame
        return
    elseif event == "UPDATE_SHAPESHIFT_FORM" or event == "UPDATE_SHAPESHIFT_FORMS" then
        R.slots_changed, R.auras_changed, R.dirty = true, true, true
        if R.pull and type(GetShapeshiftFormInfo) == "function" then
            local count = call("stance_count", GetNumShapeshiftForms)
            for i = 1, plainNumber(count) and math.min(count, 10) or 10 do
                local ok, icon, active, _, id = pcall(GetShapeshiftFormInfo, i)
                if ok and not secret(active) and active then
                    local name = formAura(icon, id)
                    if name then R.auraCast(R.book[name].spell_id) end
                end
            end
        end
        return
    elseif event == "UNIT_AURA" then
        local unit = ...
        if unit == "player" then
            R.auras_changed = true
            for id in pairs(R.tip_text) do R.tip_text[id] = nil end
            if not R.pull then R.dirty = true end
        end
        return
    elseif event == "BAG_UPDATE_DELAYED" or event == "PLAYER_EQUIPMENT_CHANGED" then
        -- the prep list's counts and kits: read again at the next check
        R.bags, R.auras_changed = nil, true
        if not R.pull then R.dirty = true end
        return
    elseif BAR_EVENTS[event] then
        R.slots_changed, R.dirty = true, true
        if event == "ACTIONBAR_PAGE_CHANGED" or event == "UPDATE_BONUS_ACTIONBAR" then
            -- Cached fields describe the previous page. Only attributes and button states are readable in combat.
            R.slots, R.page_changed = {}, R.pull ~= nil
        elseif event == "PLAYER_ENTERING_WORLD" then
            R.bossZone, R.beforeMana, R.aura, R.need = nil, nil, nil, nil
            R.bossInstance()
            R.prepared, R.openerChoice, R.kept, R.openedFury = nil, nil, nil, nil
            R.bars_changed, R.auras_changed = true, true
            if not R.pull then R.encounter, R.last = nil, nil; pcall(instanceKind) end   -- remember it while it is plain
        end
        if not R.pull and event ~= "PLAYER_ENTERING_WORLD" and R.cleanseOverlay then
            pcall(R.cleanseOverlay.refresh)
        end
        return
    end
    local ok, err = pcall(handleEvent, event, ...)
    if not ok then R.fail(err) end
end)
