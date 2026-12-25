-- ForeverProtLogger: emergency cues in a pull, on the action bar buttons of Templar's Bulwark, Lay on Hands, Divine
-- Shield and Holy Light and on the panel, while your health is under each one's share of maximum. The client hides your
-- health in combat, so the addon never reads it: the client evaluates UnitHealthPercent on a two-step color curve and
-- the red highlight takes the color, opaque under the share and clear from it. Which cues can show (learned, off
-- cooldown, no Forbearance, solo) is worked out from plain reads and your own casts, and only those buttons carry a cue.
-- Display only: nothing is cast.
local _, ns = ...
local R = ns.rotation and ns.rotation.R
if not R then return end
local E = {}
R.emergency = E

local secret = R.secret or function(v) return issecretvalue ~= nil and issecretvalue(v) end
local function plainNumber(v) return type(v) == "number" and not secret(v) end

local BULWARK, LOH, SHIELD, LIGHT = "Templar's Bulwark", "Lay on Hands", "Divine Shield", "Holy Light"
-- The shares come from pipeline/defensive_thresholds.py: 1,231 recorded pulls replayed with each spell added in front
-- of the installed Threat order at several shares, once with the group's healer and once without it
-- (docs/parser-validation.md, "Defensive cooldowns and self-heals").
-- Templar's Bulwark at 70%: on 281 grouped pulls of 1 to 15 December with the cooldown carried between pulls, survival
-- cost in the healer's mana -3.27 points per pull against -2.16 at 50% (least from 70 to 90%), threat -0.9%; with the
-- healer gone it prevents as many deaths as 50% (docs/parser-validation.md, "Health cue thresholds under the survival
-- cost, 15 December 2026"). Lay on Hands at 20%: deaths -0.39 per 100 pulls
-- with the healer and -25 without it, on 2 and 48 uses per 100; 10% saves fewer with the healer, 30% spends the 20
-- minute cooldown on pulls the healer would have saved. Divine Shield at 30% saves the most of the three
-- Forbearance spells (-0.37 and -10 deaths per 100), but enemies stop attacking you while it lasts (18 swings in its
-- windows against 174 in as long before them) and turn on the group, a cost the simulator leaves out, so it shows only
-- while Lay on Hands is cooling down. Holy Light in combat raises deaths with a healer (+0.07 per 100 at 50%) and
-- saves 6 per 100 without one, so it shows only when you are not in a group and Bulwark and Lay on Hands are cooling
-- down. Flash of Light, Divine Protection and Blessing of Protection save fewer than these and get no cue.
E.RUNGS = {
    { name = BULWARK, share = 0.70, forbearance = true },
    { name = LOH, share = 0.20 },
    { name = SHIELD, share = 0.30, forbearance = true, unless = { LOH } },
    { name = LIGHT, share = 0.50, solo = true, unless = { BULWARK, LOH } },
}
-- Spells that apply Forbearance to you (tooltips): none of these can be cast while it lasts.
E.FORBEARANCE = { [BULWARK] = true, [SHIELD] = true, ["Divine Protection"] = true, ["Blessing of Protection"] = true }
-- Forbearance's length: 50 s on all 126 applications in the logs and in the Bulwark tooltip; the tooltip's own
-- number replaces it when readable.
E.forbearanceSeconds = 50
E.forbearanceUntil = 0
E.armed = {}             -- button -> the share its highlight is armed with

local function settings()
    local db = type(FPLRotationDB) == "table" and FPLRotationDB or {}
    return type(db.settings) == "table" and db.settings or {}
end

-- One curve per share and colour, built once: opaque under the share, clear from it. False when the client lacks
-- curves. ItemCues.lua uses it too.
local curves = {}
E.curves = curves
function E.curve(share, color)
    local row = curves[color]
    if not row then row = {}; curves[color] = row end
    if row[share] == nil then
        local make = R.workarounds and R.workarounds.stepCurve
        row[share] = make and make(share, color[1], color[2], color[3]) or false
    end
    return row[share]
end
E.WHITE = { 1, 1, 1 }
function E.tint(kind)
    local glow = ns.ui and ns.ui.GLOW
    return glow and glow[kind] or E.WHITE
end

-- Your health on a curve, as a colour that only the client can read.
local function health(curve) return UnitHealthPercent("player", true, curve) end
E.health = health

-- The panel's cues (RotationFrame.lua: V.offer, V.recolor). A cue is offered when it comes on and taken away when it
-- goes, and an armed one takes its colours before the offer: its kind's colour for the frame and white for the icon.
local function recolor(key, cue, read, update)
    cue.color, cue.white = read(E.curve(cue.share, E.tint(cue.kind))), read(E.curve(cue.share, E.WHITE))
    local view = ns.rotationView
    if update and view and view.recolor then view.recolor(key, cue.color, cue.white) end
end
function E.recolor(key, cue, read) return pcall(recolor, key, cue, read, true) end

-- `read` gives the colours of a cue with a share. A cue that the client can't colour is not offered.
function E.offer(key, cue, on, read)
    on = on and (not cue.share or cue.offered or pcall(recolor, key, cue, read)) or false
    if on == (cue.offered == true) then return end
    local view = ns.rotationView
    if not (view and view.offer) then return end
    cue.offered = on
    view.offer(key, on and cue or nil)
end
-- Whether the player can see an offered cue.
function E.onPanel(cue)
    local panel = ns.rotation.frame
    return cue.offered == true and panel ~= nil and panel:IsShown()
end

-- What the client says of a spell's cooldown, both plain in combat on Forever (13 December 2026): isActive, whether one
-- is running, and isOnGCD, whether that is only the global cooldown. Nil where it says nothing or hides it.
local function flags(name)
    local entry = R.book and R.book[name]
    local ok, info = pcall(C_Spell and C_Spell.GetSpellCooldown, entry and entry.spell_id)
    if not entry or not ok or type(info) ~= "table" then return end
    local active, gcd = info.isActive, info.isOnGCD
    if secret(active) then active = nil end
    if secret(gcd) then gcd = nil end
    return active, gcd, info.duration
end

-- Blizzard's documentation of isOnGCD: "do not trust this field unless responding to a SPELL_UPDATE_COOLDOWN event". So
-- it is read then, for each spell that a cue here or in StunCue.lua asks about, and kept for the questions in between.
E.WATCHED = { BULWARK, LOH, SHIELD, LIGHT, "Hammer of Justice" }
E.cooling = {}           -- name -> whether its own cooldown was running at the last event, or since your cast
local cooling = E.cooling
local function learn()
    for _, name in ipairs(E.WATCHED) do
        local active, gcd = flags(name)
        if active == false then cooling[name] = false
        elseif active and gcd ~= nil then cooling[name] = not gcd
        else cooling[name] = nil end
    end
end

-- A spell is ready when no cooldown is running or only the global one. Without a plain answer, your own last cast and
-- the spellbook's base cooldown decide.
E.lastCast = {}
local function ready(name, now)
    local entry = R.book and R.book[name]
    if not entry then return false end
    local active, gcd, length = flags(name)
    if active == false then return true end
    if plainNumber(length) then return length <= 1.5 end
    if active and cooling[name] ~= nil then
        -- The saved pull then says that the client gave another answer between events than at the event.
        if not cooling[name] and not gcd then ns.rotation.note("gcd_between_events", gcd == nil and "nothing" or "false") end
        return not cooling[name]
    end
    local cast = E.lastCast[name]
    if not cast then return true end
    local okB, base = pcall(GetSpellBaseCooldown, entry.spell_id)
    return not (okB and plainNumber(base)) or now - cast >= base / 1000
end
E.ready = ready

local function grouped()
    local ok, v = pcall(IsInGroup)
    return ok and not secret(v) and v == true
end

-- The names whose cues can show now. Runs on every cooldown event, so its two tables are refilled in place; the
-- result is read before the next call.
local ACTIVE, READY = {}, {}
function E.active(now)
    local out, ok = ACTIVE, READY
    for name in pairs(out) do out[name] = nil end
    for _, rung in ipairs(E.RUNGS) do ok[rung.name] = ready(rung.name, now) end
    local blocked = now < E.forbearanceUntil
    for _, rung in ipairs(E.RUNGS) do
        local show = ok[rung.name] and not (rung.forbearance and blocked) and not (rung.solo and grouped())
        for _, other in ipairs(rung.unless or {}) do
            if ok[other] and not (E.FORBEARANCE[other] and blocked) then show = false end
        end
        if show then out[rung.name] = rung.share end
    end
    return out
end

-- The panel's row for each spell, filled when the spell first comes up.
local CUES, KEYS, ARMED, CARRIED = {}, {}, {}, {}
E.cues = CUES
for _, rung in ipairs(E.RUNGS) do
    ARMED[rung.name], KEYS[rung.name] = "armed " .. rung.name, "emergency " .. rung.name
end
local function cueOf(name, share)
    local cue = CUES[name]
    if not cue then
        -- The lower the share, the more urgent: of the cues that show, the panel puts the lowest order on top. The 1
        -- lets a potion with the same share go first.
        cue = { kind = "red", title = name, share = share, order = share * 100 + 1,
            sub = string.format("Health under %d%%", math.floor(share * 100 + 0.5)) }
        CUES[name] = cue
    end
    if not cue.icon then
        local ok, icon = pcall(C_Spell and C_Spell.GetSpellTexture, R.book[name].spell_id)
        cue.icon = ok and not secret(icon) and icon or nil
    end
    return cue
end

-- Which buttons carry a cue and with which share: worked out again on casts, cooldown changes, group and bar changes
-- and at both ends of a pull. A button without a cue now is cleared. The recorder (R.cue) hears which cues a button or
-- the panel carries: the client alone knows whether your health was under the share, so a cue is "armed", not seen.
local function inCombat() return InCombatLockdown ~= nil and InCombatLockdown() == true end
E.fighting = inCombat()
E.want = {}
local NONE = {}
function E.refresh(now)
    now = now or GetTime()
    local want, UI = E.want, ns.ui
    for button in pairs(want) do want[button] = nil end
    for name in pairs(CARRIED) do CARRIED[name] = nil end
    local s = settings()
    local active = E.fighting and s.emergency ~= false and UI and E.active(now) or NONE
    if next(active) and s.buttons ~= false then
        local map = R.buttonMap and R.buttonMap() or NONE
        for name, share in pairs(active) do
            for _, button in ipairs(E.curve(share, E.tint("red")) and map[name] or NONE) do
                want[button], CARRIED[name] = share, true
            end
        end
    end
    for button in pairs(E.armed) do
        if not want[button] then
            R.glowOf(button):Arm(nil)
            E.armed[button] = nil
        end
    end
    for button, share in pairs(want) do
        local g = E.armed[button] ~= share and R.glowOf(button)
        if g then
            g:Arm(UI.armed(share, "red"))
            E.armed[button] = share
        end
    end
    for name, key in pairs(KEYS) do
        local cue = active[name] and cueOf(name, active[name]) or CUES[name]
        if cue then
            E.offer(key, cue, active[name] ~= nil, health)
            if E.onPanel(cue) then CARRIED[name] = true end
        end
    end
    E.color()
    if R.cue then
        for name, key in pairs(ARMED) do R.cue(key, CARRIED[name] == true) end
    end
end

-- Colors each cue from the client's health percentage; runs on every change of your health.
function E.color()
    local shown = 0
    for button in pairs(E.armed) do
        local g = R.glows[button]
        if pcall(g.Paint, g, health) then shown = shown + 1 end
    end
    for name, cue in pairs(CUES) do
        if cue.offered then E.recolor(KEYS[name], cue, health) end
    end
    E.shown = shown
end

-- From R.sample, twice a second in a pull: the end of a cooldown may send no event, and then its cue would wait for your
-- next cast.
function E.tick(now)
    if not E.fighting then return end
    for _, rung in ipairs(E.RUNGS) do
        if cooling[rung.name] and flags(rung.name) == false then
            cooling[rung.name] = false
            E.refresh(now)
        end
    end
end

-- Reads the Bulwark tooltip's Forbearance length out of combat.
local function readForbearance()
    local entry = R.book and R.book[BULWARK]
    local get = C_Spell and C_Spell.GetSpellDescription
    if not entry or type(get) ~= "function" then return end
    local ok, text = pcall(get, entry.spell_id)
    local n = ok and type(text) == "string" and not secret(text) and tonumber(text:match("Forbearance for (%d+) sec"))
    if n then E.forbearanceSeconds = n end
end

local events = CreateFrame("Frame")
E.events = events
pcall(events.RegisterUnitEvent, events, "UNIT_HEALTH", "player")
pcall(events.RegisterUnitEvent, events, "UNIT_SPELLCAST_SUCCEEDED", "player")
for _, event in ipairs({ "SPELL_UPDATE_COOLDOWN", "GROUP_ROSTER_UPDATE", "ACTIONBAR_SLOT_CHANGED",
    "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_ENTERING_WORLD" }) do
    pcall(events.RegisterEvent, events, event)
end
events:SetScript("OnEvent", function(_, event, unit, _, spellID)
    local now = GetTime()
    if event == "UNIT_SPELLCAST_SUCCEEDED" then
        if unit ~= "player" or not plainNumber(spellID) then return end
        for name, entry in pairs(R.book or {}) do
            if entry.spell_id == spellID then
                E.lastCast[name] = now
                if cooling[name] == false then cooling[name] = true end
                if E.FORBEARANCE[name] then
                    E.forbearanceUntil = now + E.forbearanceSeconds
                    -- The cue of a spell Forbearance blocks clears now and the next one shows when it ends.
                    if C_Timer and C_Timer.After then C_Timer.After(E.forbearanceSeconds + 0.1, function() E.refresh() end) end
                end
                break
            end
        end
    elseif event == "UNIT_HEALTH" then
        E.color()
        local view = R.view
        if view and view.paintCover then pcall(view.paintCover) end
        return
    elseif event == "SPELL_UPDATE_COOLDOWN" then
        learn()
    elseif event == "PLAYER_REGEN_DISABLED" then
        E.fighting = true
    elseif event == "PLAYER_ENTERING_WORLD" or event == "PLAYER_REGEN_ENABLED" then
        E.fighting = event == "PLAYER_ENTERING_WORLD" and inCombat()        -- a /reload in a pull sends no other event
        readForbearance()
    end
    E.refresh(now)
end)
