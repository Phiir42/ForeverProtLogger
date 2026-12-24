-- ForeverProtLogger: emergency cues on the action bar buttons of Templar's Bulwark, Lay on Hands, Divine Shield and
-- Holy Light while your health is under each one's share of maximum. The client hides your health in combat, so the
-- addon never reads it: the client evaluates UnitHealthPercent on a two-step color curve and the cue takes the color,
-- opaque under the share and clear from it. Which cues can show (learned, off cooldown, no Forbearance, solo) is
-- worked out from plain reads and your own casts, and only those buttons carry a cue. Display only: nothing is cast.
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
E.overlays = {}

local function settings()
    local db = type(FPLRotationDB) == "table" and FPLRotationDB or {}
    return type(db.settings) == "table" and db.settings or {}
end

-- One curve per share, built once. False when the client lacks curves.
local curves = {}
E.curves = curves
local function curve(share)
    if curves[share] == nil then
        local make = R.workarounds and R.workarounds.stepCurve
        curves[share] = make and make(share, 1, 0.1, 0.1) or false
    end
    return curves[share]
end

-- A spell is ready when the client's cooldown says it is not running (isActive is plain in combat on Forever,
-- 13 December 2026) or runs only the global cooldown. Without a plain answer, your own last cast and the
-- spellbook's base cooldown decide.
E.lastCast = {}
local function ready(name, now)
    local entry = R.book and R.book[name]
    if not entry then return false end
    local getter = C_Spell and C_Spell.GetSpellCooldown
    local ok, info = pcall(getter, entry.spell_id)
    if ok and type(info) == "table" then
        local active = info.isActive
        if active ~= nil and not secret(active) then
            return active == false or info.isOnGCD == true
        end
        local length = info.duration
        if plainNumber(length) then return length <= 1.5 end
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

-- A clear colour layer on our own child frame of a button, above the glow's. ItemCues.lua makes its layers with it too.
function E.newOverlay(button)
    local f = CreateFrame("Frame", nil, button)
    f:SetAllPoints(button)
    f:SetFrameLevel((button:GetFrameLevel() or 0) + 41)
    local t = f:CreateTexture(nil, "OVERLAY")
    t:SetAllPoints(f)
    t:SetColorTexture(1, 1, 1, 1)
    t:SetBlendMode("ADD")
    t:SetVertexColor(1, 0.1, 0.1, 0)
    return t
end

local function overlayOf(button)
    local t = E.overlays[button]
    if not t then
        t = E.newOverlay(button)
        E.overlays[button] = t
    end
    return t
end

-- Which buttons carry a cue and with which curve: worked out again on casts, cooldown changes, group and bar
-- changes. A button without a cue now is cleared. The recorder (R.cue) hears which cues a button carries: the client
-- alone knows whether your health was under the share, so a cue is "armed", not seen.
E.want = {}
local ARMED, CARRIED = {}, {}
for _, rung in ipairs(E.RUNGS) do ARMED[rung.name] = "armed " .. rung.name end
function E.refresh(now)
    now = now or GetTime()
    local want = E.want
    for button in pairs(want) do want[button] = nil end
    for name in pairs(CARRIED) do CARRIED[name] = nil end
    local s = settings()
    if s.emergency ~= false and s.buttons ~= false then
        local map = R.buttonMap and R.buttonMap() or {}
        for name, share in pairs(E.active(now)) do
            local c = curve(share)
            for _, button in ipairs(c and map[name] or {}) do want[button], CARRIED[name] = c, true end
        end
    end
    for button, t in pairs(E.overlays) do
        if not want[button] then t:SetVertexColor(1, 0.1, 0.1, 0) end
    end
    E.color()
    if R.cue then
        for name, key in pairs(ARMED) do R.cue(key, CARRIED[name] == true) end
    end
end

local function paint(t, c)
    t:SetVertexColor(UnitHealthPercent("player", true, c):GetRGBA())
end

-- Colors each cue from the client's health percentage; runs on every change of your health.
function E.color()
    local shown = 0
    for button, c in pairs(E.want) do
        local t = overlayOf(button)
        if pcall(paint, t, c) then
            shown = shown + 1
        else
            t:SetVertexColor(1, 0.1, 0.1, 0)
        end
    end
    E.shown = shown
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
    "PLAYER_REGEN_ENABLED", "PLAYER_ENTERING_WORLD" }) do
    pcall(events.RegisterEvent, events, event)
end
events:SetScript("OnEvent", function(_, event, unit, _, spellID)
    local now = GetTime()
    if event == "UNIT_SPELLCAST_SUCCEEDED" then
        if unit ~= "player" or not plainNumber(spellID) then return end
        for name, entry in pairs(R.book or {}) do
            if entry.spell_id == spellID then
                E.lastCast[name] = now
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
        if view and view.paintSurvival then pcall(view.paintSurvival) end
        return
    elseif event == "PLAYER_ENTERING_WORLD" or event == "PLAYER_REGEN_ENABLED" then
        readForbearance()
    end
    E.refresh(now)
end)
