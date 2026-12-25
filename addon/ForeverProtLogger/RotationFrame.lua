-- Draws the rotation panel: the action to press now, the likely next ones, cues to consider and reminders.
-- Rotation.lua owns the frame (position, drag, lock, scale, refresh timer) and decides what to suggest. Its plain text
-- lines come back if attach or render raises. Colours, fonts, symbols, icons and the glow come from UIKit.lua (ns.ui).
local V = {}
local _, ns = ...
ns.rotationView = V
local rotation = ns.rotation and ns.rotation.R

-- Sizes in UI units. The header ends where EllesmereUI's bronze header art does (RotationBorder.lua).
local PAD, HEAD, HERO, ICON = 14, 29, 82, 46
local PAIR = 28                 -- the Judgement or item to use with the big icon's cast
local STRIP, STRIP_ICON = 32, 22                -- "Likely next"
local CUE, CUE_ICON = 40, 26                    -- one cue: icon, title, reason
local ROW, ROW_ICON = 18, 16                    -- one line of the ability list
-- The panel's width follows its text, between these. AUTO is the least width while the setting is Auto.
local MIN_W, AUTO_W, MAX_W = 220, 268, 420
local COLUMN_GAP = 12           -- between a dungeon mob's name and what to do about it
V.MIN_W, V.MAX_W = MIN_W, MAX_W
local HEADER = "PROTECTION"
local QUESTION = "Interface\\Icons\\INV_Misc_QuestionMark"
local function rgb(c) return c[1], c[2], c[3] end
local function rgba(c) return c[1], c[2], c[3], c[4] or 1 end
-- Each note's dot; other kinds use the gold (or EllesmereUI's accent).
local DOTS = { mana = "blue", new = "todo", prep = "ok", talent = "todo", why = "muted", taunt = "bad", trinket = "todo" }

-- Rotation.lua loads first (the .toc order) and shares these two helpers. If it failed to load, this file
-- still loads, with its own copy of secret(); nothing draws the panel then.
local R0 = rotation or {}
local secret = R0.secret or function(v) return issecretvalue ~= nil and issecretvalue(v) end

-- Icons are cached until the spellbook changes. The question mark isn't cached: V.missing makes the next
-- refreshes draw again, up to RETRIES times, so an icon the client hadn't loaded yet appears.
V.icons = {}
local RETRIES = 10
local function iconOf(spell)
    if spell == nil then return QUESTION end
    local tex = V.icons[spell]
    if tex then return tex end
    local fn = (C_Spell and C_Spell.GetSpellTexture) or GetSpellTexture
    if type(fn) == "function" then
        local ok, t = pcall(fn, spell)
        -- Check secrecy before comparing: comparing a secret value can raise.
        if ok and not secret(t) and t ~= nil then
            V.icons[spell] = t
            return t
        end
    end
    V.missing = true
    return QUESTION
end

-- Offsets and sizes in whole screen pixels where the client has PixelUtil, so 1 px lines stay sharp at any scale.
local PX = type(PixelUtil) == "table" and PixelUtil or nil
local function point(r, a, rel, b, x, y)
    if PX then PX.SetPoint(r, a, rel, b, x, y) else r:SetPoint(a, rel, b, x, y) end
end
local function height(r, h)
    if PX then PX.SetHeight(r, h) else r:SetHeight(h) end
end
local function width(r, w)
    if PX then PX.SetWidth(r, w) else r:SetWidth(w) end
end

-- A 1 px frame of four textures, `inset` pixels inside the edge of `f`.
local function edges(f, inset, layer, r, g, b, a)
    local out = {}
    for _, e in ipairs({ { "TOPLEFT", "TOPRIGHT", "h" }, { "BOTTOMLEFT", "BOTTOMRIGHT", "h" },
        { "TOPLEFT", "BOTTOMLEFT", "v" }, { "TOPRIGHT", "BOTTOMRIGHT", "v" } }) do
        local t = f:CreateTexture(nil, layer)
        t:SetColorTexture(r, g, b, a)
        local x1 = e[1]:find("LEFT") and inset or -inset
        local y1 = e[1]:find("TOP") and -inset or inset
        local x2 = e[2]:find("LEFT") and inset or -inset
        local y2 = e[2]:find("TOP") and -inset or inset
        point(t, e[1], f, e[1], x1, y1)
        point(t, e[2], f, e[2], x2, y2)
        if e[3] == "h" then height(t, 1) else width(t, 1) end
        out[#out + 1] = t
    end
    return out
end

local function ruleColor(t, accent)
    if accent then t:SetColorTexture(accent[1], accent[2], accent[3], 0.35)
    else t:SetColorTexture(rgba(ns.ui.C.rule)) end
end

local function separator(f)
    local t, ui = f:CreateTexture(nil, "ARTWORK"), V.ui
    ruleColor(t, ui.theme.enabled and ui.theme.accent)
    height(t, 1)
    ui.seps[#ui.seps + 1] = t
    return t
end

-- A horizontal rule from edge to edge, y below the panel's top.
local function placeSeparator(t, f, y)
    t:ClearAllPoints()
    point(t, "TOPLEFT", f, "TOPLEFT", 1, y)
    point(t, "TOPRIGHT", f, "TOPRIGHT", -1, y)
    t:Show()
end

local function text(parent, role, color)
    local fs = ns.ui.text(parent, role, color, true)
    fs:SetJustifyH("LEFT")
    fs:SetWordWrap(false)
    return fs
end

-- One line of the ability list: highlight bar, number, icon, name, condition.
local function newRow(f)
    local r = {}
    r.bar = f:CreateTexture(nil, "BACKGROUND", nil, 2)
    r.num = text(f, "small", ns.ui.C.muted)
    r.num:SetJustifyH("RIGHT")
    r.num:SetWidth(14)
    r.icon = f:CreateTexture(nil, "ARTWORK")
    r.icon:SetSize(ROW_ICON, ROW_ICON)
    r.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    r.name = text(f, "body", ns.ui.C.text)
    r.cond = text(f, "small", ns.ui.C.muted)   -- cut with "..." only when the panel is at its widest
    r.cond:SetJustifyH("RIGHT")
    return r
end

local function placeRow(r, f, y)
    r.bar:ClearAllPoints()
    point(r.bar, "TOPLEFT", f, "TOPLEFT", 3, y + 1)
    point(r.bar, "TOPRIGHT", f, "TOPRIGHT", -3, y + 1)
    height(r.bar, ROW)
    r.num:ClearAllPoints()
    point(r.num, "TOPLEFT", f, "TOPLEFT", PAD - 6, y - 3)
    r.icon:ClearAllPoints()
    point(r.icon, "TOPLEFT", f, "TOPLEFT", PAD + 12, y)
    -- The condition sits at the right edge, and the name fills the space up to it.
    r.cond:ClearAllPoints()
    r.cond:SetPoint("RIGHT", r.bar, "RIGHT", -(PAD - 3), 0)   -- the bar's centre is the row's, like the icon's
    r.name:ClearAllPoints()
    r.name:SetPoint("LEFT", r.icon, "RIGHT", 5, 0)
    r.name:SetPoint("RIGHT", r.cond, "LEFT", -6, 0)
end

local function eui()
    local e = EllesmereUI
    return type(e) == "table" and e or nil
end

-- EllesmereUI updates its public colours in place. Keep a copy to detect changes
-- without repainting the frame textures on every combat update.
local function readColor(out, source, fallback)
    local r, g, b, a = rgba(fallback)
    if type(source) == "table" and type(source.r) == "number"
        and type(source.g) == "number" and type(source.b) == "number" then
        r, g, b = source.r, source.g, source.b
        if type(source.a) == "number" then a = source.a end
    end
    if out[1] == r and out[2] == g and out[3] == b and out[4] == a then return false end
    out[1], out[2], out[3], out[4] = r, g, b, a
    return true
end

-- Colours the panel for the EllesmereUI setting and returns the accent: EllesmereUI's, or our gold.
local function panelStyle(ui, on)
    local UI, e = ns.ui, on and eui()
    local theme, C = ui.theme, UI.C
    local changed = readColor(theme.accent, e and e.ELLESMERE_GREEN, C.gold)
    changed = readColor(theme.bg, e and e.DARK_BG, C.panel) or changed
    changed = readColor(theme.edge, e and e.BORDER_COLOR, C.edge) or changed
    local accent = e and theme.accent or nil
    if changed or theme.enabled ~= (accent ~= nil) then
        if theme.enabled ~= (accent ~= nil) and ns.rotationBorder then
            ns.rotationBorder(ui, V.frame, e)
        end
        UI.paintGrain(ui.grain, e)
        theme.enabled = accent ~= nil
        ui.bg:SetColorTexture(rgba(theme.bg))
        for _, t in ipairs(ui.edge) do t:SetColorTexture(rgba(theme.edge)) end
        -- EllesmereUI's panels have one border line, so the outer one is clear there.
        for i = 5, 8 do ui.inner[i]:SetAlpha(accent and 0 or 1) end
        for _, t in ipairs(ui.seps) do ruleColor(t, accent) end
        ui.name:SetTextColor(rgb(accent or C.title))
        if accent then
            ui.bar:SetColorTexture(accent[1], accent[2], accent[3], 0.10)
            ui.wash:SetColorTexture(0, 0, 0, 0)
        else
            UI.gradient(ui.bar, C.bar, C.barTop)
            UI.gradient(ui.wash, ui.warm, ui.clear, "HORIZONTAL")
        end
        for _, row in ipairs(ui.rows) do row.bar:SetColorTexture(theme.accent[1], theme.accent[2], theme.accent[3], 0.16) end
        ui.guard:SetColor(theme.accent)
        ui.idle:SetColor(theme.accent)
        ui.header:SetTextColor(rgb(theme.accent))
        ui.goal:SetTextColor(rgb(theme.accent))
    end
    return theme.accent
end

-- "Devotion Aura" -> "Devotion".
local function short(name) return (name:gsub(" Aura$", "")) end

-- A font string's text width, whatever width it is anchored to (0 when it can't be read).
local function measure(fs)
    local t = fs:GetText()
    if t == nil or t == "" then return 0 end
    for _, fn in ipairs({ fs.GetUnboundedStringWidth or false, fs.GetStringWidth }) do
        if fn then
            local ok, w = pcall(fn, fs)
            if ok and not secret(w) and type(w) == "number" and w > 0 then return math.ceil(w) end
        end
    end
    return 0
end

-- Keeps the top-left corner in place when the width changes (Rotation.lua's starting place is the centre).
local function holdTopLeft(f)
    local a = f:GetPoint(1)
    if a == "TOPLEFT" then return end
    local left, top = f:GetLeft(), f:GetTop()
    if type(left) ~= "number" or type(top) ~= "number" or secret(left) or secret(top) then return end
    f:ClearAllPoints()
    f:SetPoint("TOPLEFT", UIParent, "BOTTOMLEFT", left, top)
end

local function showRow(r, on)
    for _, part in pairs(r) do part:SetShown(on) end
end

local function newNote(f)
    local n = {}
    n.dot = f:CreateTexture(nil, "ARTWORK")
    n.dot:SetSize(4, 4)
    n.text = text(f, "small", ns.ui.C.text)
    n.text:SetWordWrap(true)
    -- The right column of a dungeon mob's line: what to do about it.
    n.right = text(f, "small", ns.ui.C.title)
    n.right:SetWordWrap(true)
    n.right:SetJustifyH("RIGHT")
    return n
end

-- A cue's band: icon, title in the cue's colour, reason.
local function newCue(f)
    local r = {}
    r.sep = separator(f)
    r.icon = ns.ui.icon(f, CUE_ICON)
    r.title = text(f, "body", ns.ui.C.text)
    r.sub = text(f, "small", ns.ui.C.muted)
    return r
end

local function placeCue(r, f, y)
    placeSeparator(r.sep, f, y)
    r.icon:ClearAllPoints()
    r.icon:SetPoint("TOPLEFT", f, "TOPLEFT", PAD, y - (CUE - CUE_ICON) / 2)
    r.title:ClearAllPoints()
    r.title:SetPoint("TOPLEFT", r.icon, "TOPRIGHT", 11, 2)
    r.title:SetPoint("RIGHT", f, "RIGHT", -PAD, 0)
    r.sub:ClearAllPoints()
    r.sub:SetPoint("BOTTOMLEFT", r.icon, "BOTTOMRIGHT", 11, -2)
    r.sub:SetPoint("RIGHT", f, "RIGHT", -PAD, 0)
    showRow(r, true)
end

-- An armed cue: only the client knows whether it is due, so every part is drawn through its colour, clear or opaque.
local function newArmed(f)
    local r = CreateFrame("Frame", nil, f)
    height(r, CUE)
    r.bg = r:CreateTexture(nil, "BACKGROUND")
    r.bg:SetAllPoints(r)
    r.bg:SetColorTexture(1, 1, 1, 1)
    r.edge = edges(r, 0, "BORDER", 1, 1, 1, 1)
    r.rim = r:CreateTexture(nil, "BORDER")
    r.rim:SetColorTexture(1, 1, 1, 1)
    r.rim:SetSize(CUE_ICON + 4, CUE_ICON + 4)
    r.rim:SetPoint("LEFT", r, "LEFT", PAD - 2, 0)
    r.icon = r:CreateTexture(nil, "ARTWORK")
    r.icon:SetSize(CUE_ICON, CUE_ICON)
    r.icon:SetPoint("CENTER", r.rim, "CENTER")
    r.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    r.title = text(r, "body", ns.ui.C.text)
    r.title:SetPoint("TOPLEFT", r.icon, "TOPRIGHT", 11, 2)
    r.title:SetPoint("RIGHT", r, "RIGHT", -PAD, 0)
    r.sub = text(r, "small", ns.ui.C.muted)
    r.sub:SetPoint("BOTTOMLEFT", r.icon, "BOTTOMRIGHT", 11, -2)
    r.sub:SetPoint("RIGHT", r, "RIGHT", -PAD, 0)
    return r
end

local function closePanel()
    if not rotation or not rotation.command then return end
    rotation.command("hide", function() end)
    if type(FPLOptions) == "table" and FPLOptions.refresh then pcall(FPLOptions.refresh) end
end

-- The header: a click opens the preparation page out of combat, a drag moves the panel.
local function newHeader(f, ui)
    local h = CreateFrame("Button", nil, f)
    h:SetPoint("TOPLEFT", f, "TOPLEFT", 0, 0)
    h:SetPoint("TOPRIGHT", f, "TOPRIGHT", 0, 0)
    height(h, HEAD)
    h:RegisterForDrag("LeftButton")
    h:SetScript("OnDragStart", function() local fn = f:GetScript("OnDragStart"); if fn then fn(f) end end)
    h:SetScript("OnDragStop", function() local fn = f:GetScript("OnDragStop"); if fn then fn(f) end end)
    h:SetScript("OnClick", function()
        if not InCombatLockdown() then ns.ui.open("prep") end
    end)
    h:SetScript("OnEnter", function()
        if V.updateGrip then V.updateGrip() end
        if InCombatLockdown() or not GameTooltip then return end
        GameTooltip:SetOwner(h, "ANCHOR_TOP")
        GameTooltip:SetText("Click to open Preparation")
        GameTooltip:Show()
    end)
    h:SetScript("OnLeave", function()
        if V.updateGrip then V.updateGrip() end
        if GameTooltip then GameTooltip:Hide() end
    end)
    local close = CreateFrame("Button", nil, h)
    close:SetSize(20, 20)
    close:SetPoint("RIGHT", h, "RIGHT", -6, 0)
    close:SetScript("OnClick", closePanel)
    local x = ns.ui.glyph(close, "close", 11, ns.ui.C.muted)
    x:SetPoint("CENTER", close, "CENTER")
    close:SetScript("OnEnter", function() x:SetColor(ns.ui.C.title) end)
    close:SetScript("OnLeave", function() x:SetColor(ns.ui.C.muted) end)
    ui.head, ui.close = h, close
    ui.guard = ns.ui.glyph(h, "guard", 17, ns.ui.C.gold)
    ui.guard:SetPoint("LEFT", h, "LEFT", PAD, 0)
    ui.header = text(h, "label", ns.ui.C.gold)
    ui.header:SetPoint("LEFT", ui.guard, "RIGHT", 7, 0)
    ui.header:SetText(HEADER)
    ui.badgeText = text(h, "small", ns.ui.C.muted)
    ui.badgeText:SetJustifyH("RIGHT")
    ui.badgeText:SetPoint("RIGHT", close, "LEFT", -3, 0)
end

-- A second action over the action band, every part coloured by the client through a step curve: Holy Shield, opaque only
-- under the Survival share of your health (rotation.survivalCover), or alone a costly spell, opaque only above a share of
-- your mana (RotationSolo.lua). Hidden until needed.
local function newCover(f, ui)
    local cover = CreateFrame("Frame", nil, f)
    cover:SetFrameLevel((f:GetFrameLevel() or 0) + 60)          -- above the icon's glow
    cover:SetPoint("TOPLEFT", f, "TOPLEFT", 1, -HEAD - 1)
    cover:SetPoint("BOTTOMRIGHT", f, "TOPRIGHT", -1, -HEAD - HERO)
    ui.coverBg = cover:CreateTexture(nil, "BACKGROUND")
    ui.coverBg:SetAllPoints(cover)
    ui.coverBg:SetColorTexture(1, 1, 1, 1)
    ui.coverBg:SetVertexColor(1, 1, 1, 0)
    ui.coverIcon = cover:CreateTexture(nil, "ARTWORK")
    ui.coverIcon:SetSize(ICON, ICON)
    ui.coverIcon:SetPoint("CENTER", ui.icon, "CENTER")
    ui.coverIcon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    ui.coverIcon:SetVertexColor(1, 1, 1, 0)
    ui.coverText = text(cover, "title", ns.ui.C.title)
    ui.coverText:SetPoint("LEFT", ui.coverIcon, "RIGHT", 14, 0)
    ui.coverText:SetPoint("RIGHT", cover, "RIGHT", -PAD, 0)
    ui.coverText:SetTextColor(1, 1, 1, 0)
    ui.coverGoal = text(cover, "label", ns.ui.C.bad)
    ui.coverGoal:SetPoint("BOTTOMLEFT", ui.coverText, "TOPLEFT", 0, 2)
    ui.coverGoal:SetTextColor(1, 1, 1, 0)
    ui.coverSub = text(cover, "small", ns.ui.C.muted)
    ui.coverSub:SetPoint("TOPLEFT", ui.coverText, "BOTTOMLEFT", 0, -3)
    ui.coverSub:SetTextColor(1, 1, 1, 0)
    ui.cover = cover
    cover:Hide()
end

-- Draws the panel on Rotation.lua's frame and hides its plain text.
function V.attach(frame, legacy)
    V.frame, V.legacy, V.last = frame, legacy, nil
    local f, UI = frame, ns.ui
    local C = UI.C
    local ui = { rows = {}, notes = {}, cues = {}, armed = {}, seps = {} }
    ui.theme = { accent = {}, bg = {}, edge = {} }
    V.ui = ui            -- set first, so detach can hide whatever was made if a later call raises
    f:SetWidth(AUTO_W)
    V.width = AUTO_W
    ui.grain = ns.ui.grain(f)
    ui.grain:SetAlpha(0.60)
    ui.bg = f:CreateTexture(nil, "BACKGROUND", nil, -8)
    ui.bg:SetAllPoints(f)
    ui.bg:SetColorTexture(rgba(C.panel))
    -- A bright line, a dark one and a fainter one outside it, as on the addon's windows.
    ui.edge = edges(f, 0, "BORDER", rgba(C.edge))
    ui.inner = edges(f, -1, "BORDER", rgba(C.dark))
    for _, t in ipairs(edges(f, -2, "BORDER", rgba(C.inner))) do ui.inner[#ui.inner + 1] = t end
    ui.bar = f:CreateTexture(nil, "BACKGROUND", nil, 1)
    ui.bar:SetPoint("TOPLEFT", f, "TOPLEFT", 1, -1)
    ui.bar:SetPoint("BOTTOMRIGHT", f, "TOPRIGHT", -1, -HEAD)
    ui.warm, ui.clear = { C.gold[1], C.gold[2], C.gold[3], 0.16 }, { C.gold[1], C.gold[2], C.gold[3], 0 }
    ui.wash = f:CreateTexture(nil, "BACKGROUND", nil, 1)
    ui.wash:SetPoint("TOPLEFT", f, "TOPLEFT", 1, -HEAD - 1)
    ui.wash:SetPoint("BOTTOMRIGHT", f, "TOPRIGHT", -1, -HEAD - HERO)
    newHeader(f, ui)
    ui.headSep = separator(f)

    ui.icon = UI.icon(f, ICON)
    ui.icon:SetPoint("TOPLEFT", f, "TOPLEFT", PAD, -HEAD - (HERO - ICON) / 2)
    ui.glow = UI.glow(ui.icon)
    ui.idle = UI.glyph(f, "guard", ICON - 6, C.gold)       -- in place of the icon when there is nothing to press
    ui.idle:SetPoint("CENTER", ui.icon, "CENTER")
    ui.pair = UI.icon(f, PAIR)
    ui.pair:SetPoint("TOPRIGHT", f, "TOPRIGHT", -PAD, -HEAD - (HERO - PAIR) / 2)
    ui.pairGlow = UI.glow(ui.pair)
    ui.pair:Hide()
    ui.goal = text(f, "label", C.gold)
    ui.goal:SetPoint("TOPLEFT", f, "TOPLEFT", PAD + ICON + 14, -HEAD - 8)
    ui.name = text(f, "title", C.title)
    ui.name:SetPoint("TOPLEFT", ui.goal, "BOTTOMLEFT", 0, -2)
    ui.sub = text(f, "small", C.muted)
    ui.sub:SetPoint("TOPLEFT", ui.name, "BOTTOMLEFT", 0, -2)
    -- The Judgement's name, or the enemy to use the action on. Its line is always free, so nothing moves for it.
    ui.extra = text(f, "small", C.gold)
    ui.extra:SetPoint("TOPLEFT", ui.sub, "BOTTOMLEFT", 0, -2)

    ui.stripSep = separator(f)
    ui.strip = text(f, "small", C.muted)
    ui.strip:SetText("Likely next")
    ui.next2 = UI.icon(f, STRIP_ICON)
    ui.arrow = UI.glyph(f, "right", 10, C.muted)
    ui.next1 = UI.icon(f, STRIP_ICON)
    ui.rowSep, ui.noteSep = separator(f), separator(f)
    newCover(f, ui)
    ui.grip = V.grip(f)

    for _, part in pairs(legacy or {}) do
        if type(part) == "table" and part.Hide then part:Hide()
        elseif type(part) == "table" then for _, fs in ipairs(part) do fs:Hide() end end
    end
    -- Font replacers can load after the panel: measure again whenever it is shown.
    if f.HookScript then f:HookScript("OnShow", function() V.last = nil end) end
end

local rotationSettings = R0.savedSettings or function() return {} end

-- Vertical drags change the number of visible rows so the panel never needs empty padding.
function V.grip(f)
    local g = CreateFrame("Button", nil, f)
    g:SetSize(16, 16)
    g:SetPoint("BOTTOMRIGHT", f, "BOTTOMRIGHT", -2, 2)
    g:SetNormalTexture("Interface\\ChatFrame\\UI-ChatIM-SizeGrabber-Up")
    g:SetHighlightTexture("Interface\\ChatFrame\\UI-ChatIM-SizeGrabber-Highlight")
    g:SetPushedTexture("Interface\\ChatFrame\\UI-ChatIM-SizeGrabber-Down")
    g:SetAlpha(0)
    local function update()
        local over = (f.IsMouseOver and f:IsMouseOver()) or (g.IsMouseOver and g:IsMouseOver())
        g:SetAlpha((over or g.dragging) and not rotationSettings().locked and 1 or 0)
    end
    V.updateGrip = update
    if f.HookScript then
        f:HookScript("OnEnter", update)
        f:HookScript("OnLeave", update)
    end
    g:SetScript("OnEnter", update)
    g:SetScript("OnLeave", update)
    g:SetScript("OnMouseDown", function(self, button)
        if button ~= "LeftButton" or rotationSettings().locked or InCombatLockdown() then return end
        holdTopLeft(f)
        local x, y = GetCursorPosition()
        local prep = (V.prepCount or 0) > 1
        self.dragging = { x = x, y = y, w = f:GetWidth(), prep = prep,
            rows = prep and V.prepShown or (V.state and #V.state.rows or 0),
            maximum = prep and V.prepCount or V.priorityCount or 0 }
        self:SetScript("OnUpdate", function()
            local drag = self.dragging
            if InCombatLockdown() or rotationSettings().locked then
                self:GetScript("OnMouseUp")(self)
                return
            end
            local cx, cy = GetCursorPosition()
            local scale = f:GetEffectiveScale() or 1
            local w = math.floor(math.min(MAX_W, math.max(MIN_W, drag.w + (cx - drag.x) / scale)) + 0.5)
            if w ~= V.width then
                f:SetWidth(w)
                V.width = w
            end
            local delta = math.floor((drag.y - cy) / scale / (drag.prep and 15 or ROW) + 0.5)
            local n = math.min(drag.maximum, math.max(drag.prep and 1 or 3, drag.rows + delta))
            if n ~= (drag.current or drag.rows) then
                drag.current = n
                if drag.prep then
                    -- At full height include any items acquired later too.
                    local s = rotationSettings()
                    if n == drag.maximum then s.prepRows = nil else s.prepRows = n end
                else
                    rotation.command("rows", function() end, n == drag.maximum and 8 or n)
                end
                V.last = nil
                rotation.refresh()
            end
        end)
    end)
    -- Hiding the panel mid-drag ends the drag where it is.
    g:SetScript("OnHide", function(self)
        if self.dragging then self:GetScript("OnMouseUp")(self) end
    end)
    g:SetScript("OnMouseUp", function(self)
        if not self.dragging then return end
        self:SetScript("OnUpdate", nil)
        local changedWidth = self.dragging.w ~= V.width
        self.dragging = nil
        V.last = nil                -- lay out again at the new width, even if the saved width didn't change
        if type(rotation) == "table" and rotation.command then
            if changedWidth then rotation.command("width", function() end, V.width) end
            if type(FPLOptions) == "table" and FPLOptions.refresh then pcall(FPLOptions.refresh) end
        end
        update()
    end)
    return g
end

-- Shows Rotation.lua's plain text again and hides the panel (after an error in it).
function V.detach()
    local ui = V.ui
    if ui then
        local function hide(x)
            if type(x) ~= "table" then return end
            if x.Hide then x:Hide() else for _, y in pairs(x) do hide(y) end end
        end
        hide(ui)
    end
    for _, part in pairs(V.legacy or {}) do
        if type(part) == "table" and part.Show then part:Show()
        elseif type(part) == "table" then for _, fs in ipairs(part) do fs:Show() end end
    end
    if V.frame then V.frame:SetSize(300, 40 + 14 * 11) end
    V.ui, V.last = nil, nil
end

-- The enemy count beside the header, or the pull size when the count isn't known.
function V.badge(profile, why, count, uncertain)
    if why == "default" or why == "inferred" then return "Count unknown" end
    local fewest = profile.kind == "boss" and 2 or 1
    if (why == "auto" or why == "boss") and type(count) == "number" and count >= fewest then
        if uncertain and count == 1 then return "1 seen, count uncertain" end
        return count .. (count == 1 and " enemy" or " enemies") .. (uncertain and "?" or "")
    end
    if profile.kind == "boss" then return "Boss" end
    if not (profile.min and profile.max) then return tostring(profile.label) end
    if profile.max >= 99 then return profile.min .. "+ enemies" end
    if profile.min == profile.max then return profile.min .. (profile.min == 1 and " enemy" or " enemies") end
    return profile.min .. "-" .. profile.max .. " enemies"
end

-- One curve per share, white under it and clear above it for health, the other way round for mana; false when the client
-- lacks curves.
local healthCurves, manaCurves = {}, {}
local function coverCurve(share, mana)
    local curves = mana and manaCurves or healthCurves
    if curves[share] == nil then curves[share] = ns.ui.step(share, 1, 1, 1, mana) or false end
    return curves[share]
end

local function coverAlpha(curve)
    local color
    if V.costlyShare then color = rotation.soloPlay.mana(curve) else color = UnitHealthPercent("player", true, curve) end
    local _, _, _, alpha = color:GetRGBA()
    return alpha
end

local function paintIcon(ui, curve)
    ui.coverIcon:SetVertexColor(1, 1, 1, coverAlpha(curve))
end

local function paintText(ui, curve)
    local alpha, C = coverAlpha(curve), ns.ui.C
    ui.coverText:SetTextColor(C.title[1], C.title[2], C.title[3], alpha)
    local goal = V.costlyShare and ui.theme.accent or C.bad
    ui.coverGoal:SetTextColor(goal[1], goal[2], goal[3], alpha)
    ui.coverSub:SetTextColor(C.muted[1], C.muted[2], C.muted[3], alpha)
    ui.coverBg:SetVertexColor(C.panel[1], C.panel[2], C.panel[3], alpha)
end

-- Colours the cover from the client's health or mana percentage; runs on each draw and on every change of your health
-- (Emergency.lua) or mana (RotationSolo.lua). The icon alone shows when the client refuses a hidden colour on text.
function V.paintCover()
    local ui, share = V.ui, V.survivalShare or V.costlyShare
    if not ui or not ui.cover then return end
    if not share then ui.cover:Hide(); return end
    local curve = coverCurve(share, V.costlyShare ~= nil)
    if not curve or not pcall(paintIcon, ui, curve) then
        ui.cover:Hide()
        return
    end
    V.survivalText = pcall(paintText, ui, curve)
    if not V.survivalText then
        ui.coverText:SetTextColor(1, 1, 1, 0)
        ui.coverGoal:SetTextColor(1, 1, 1, 0)
        ui.coverSub:SetTextColor(1, 1, 1, 0)
        ui.coverBg:SetVertexColor(1, 1, 1, 0)
    end
    ui.cover:Show()
end

-- Cues ---------------------------------------------------------------------------------------------------
-- Emergency.lua, ItemCues.lua and RotationCues.lua offer cues here; the panel decides where they go.

local offers, keys = {}, {}     -- key -> the panel's copy of a cue; every key ever offered, in the order of arrival
V.offers, V.revision = offers, 0

local function redraw()
    V.revision = V.revision + 1
    if rotation then rotation.dirty = true end
end

local function paintBox(r, cue)
    local red, green, blue, alpha = cue.color:GetRGBA()
    r.rim:SetVertexColor(red, green, blue, alpha)
    if cue.white then r.icon:SetVertexColor(cue.white:GetRGBA()) else r.icon:SetVertexColor(1, 1, 1, alpha) end
end

local function paintWords(r, cue)
    local red, green, blue, alpha = cue.color:GetRGBA()
    local C = ns.ui.C
    r.title:SetTextColor(red, green, blue, alpha)
    r.sub:SetTextColor(C.muted[1], C.muted[2], C.muted[3], alpha)
    r.bg:SetVertexColor(C.panel[1], C.panel[2], C.panel[3], alpha)
    for i = 1, 4 do r.edge[i]:SetVertexColor(red, green, blue, alpha) end
end

-- Runs on each change of your health or mana while a cue is armed. The icon alone shows when the client refuses a
-- hidden colour on text, and nothing when it refuses it on textures.
local function paintArmed(r, cue)
    if not pcall(paintBox, r, cue) then r:Hide(); return end
    if not pcall(paintWords, r, cue) then
        r.title:SetTextColor(1, 1, 1, 0)
        r.sub:SetTextColor(1, 1, 1, 0)
        r.bg:SetVertexColor(1, 1, 1, 0)
        for i = 1, 4 do r.edge[i]:SetVertexColor(1, 1, 1, 0) end
    end
end

-- Puts a cue on the panel, or takes it away (nil). The caller may reuse its table: the panel keeps a copy, and an offer
-- that changes nothing redraws nothing.
function V.offer(key, cue)
    local mine = offers[key]
    if not cue then
        if mine and mine.on then mine.on = false; redraw() end
        return
    end
    if not mine then
        mine = { key = key }
        offers[key], keys[#keys + 1] = mine, key
    end
    local armed, order = cue.color ~= nil, cue.order or 100
    local changed = not mine.on or mine.kind ~= cue.kind or mine.icon ~= cue.icon or mine.title ~= cue.title
        or mine.sub ~= cue.sub or mine.order ~= order or mine.armed ~= armed
    mine.on, mine.kind, mine.icon, mine.title, mine.sub, mine.order = true, cue.kind, cue.icon, cue.title, cue.sub, order
    mine.armed, mine.color, mine.white = armed, cue.color, cue.white
    if changed then redraw() elseif armed and mine.row then paintArmed(mine.row, mine) end
end

-- A new colour for an armed cue.
function V.recolor(key, color, white)
    local mine = offers[key]
    if not mine or not mine.on or not mine.armed or not color then return end
    mine.color, mine.white = color, white
    if mine.row then paintArmed(mine.row, mine) end
end

local sealLabels = { ["Seal of Fury"] = "Fury", ["Seal of Wisdom"] = "Wisdom", ["Seal of the Crusader"] = "Crusader" }
local function paintExtra(ui)
    local pair, name = V.pairName, V.focusName
    if pair and V.pairSeal then pair = pair .. " (" .. V.pairSeal .. ")" end
    if pair and name and V.pairIsItem then ui.extra:SetText("On " .. name .. ", + " .. pair)   -- the enemy is the cast's
    elseif pair and name then ui.extra:SetText("+ " .. pair .. " on " .. name)
    elseif pair then ui.extra:SetText("+ " .. pair)
    elseif name then ui.extra:SetText("On " .. name)
    else ui.extra:SetText("") end
end

-- The enemy to use the action on, when the caller knows its name; nil clears it.
function V.focus(name)
    if name ~= nil and (secret(name) or type(name) ~= "string") then name = nil end
    if name == V.focusName then return end
    V.focusName = name
    if V.ui and V.ui.extra then
        paintExtra(V.ui)
        redraw()                            -- a long name can widen the panel
    end
end

local function before(a, b)
    if a.kind ~= b.kind then return a.kind == "red" end
    return a.order < b.order
end

local SHOWN, ARMED = {}, {}
local function insert(list, cue)
    local i = #list
    while i > 0 and before(cue, list[i]) do list[i + 1] = list[i]; i = i - 1 end
    list[i + 1] = cue
end

-- Fills SHOWN (one red, then up to two blue) and ARMED (the top one first), and returns the gold cue.
local function chooseCues()
    for i = #SHOWN, 1, -1 do SHOWN[i] = nil end
    for i = #ARMED, 1, -1 do ARMED[i] = nil end
    local gold
    for _, key in ipairs(keys) do
        local cue = offers[key]
        cue.row = nil
        if not cue.on then -- taken away
        elseif cue.kind == "gold" then if not gold or cue.order < gold.order then gold = cue end
        elseif cue.armed then insert(ARMED, cue)
        else insert(SHOWN, cue) end
    end
    local reds, blues, n = 0, 0, 0
    for i = 1, #SHOWN do
        local cue = SHOWN[i]
        SHOWN[i] = nil
        local fits
        if cue.kind == "red" then reds = reds + 1; fits = reds == 1
        else blues = blues + 1; fits = blues <= 2 end
        if fits then n = n + 1; SHOWN[n] = cue end
    end
    return gold
end

function V.prepLine(e)
    local name = e.kind == "kit" and ("Armor kit: " .. tostring(e.slot_name or e.slot or "?"):lower())
        or tostring(e.name or "?")
    if e.known == false then return name .. " (check)" end
    return name .. " (" .. e.count .. " in bags)"
end

-- The prep list's fields that change the panel (value sets the order), compared one by one: the data side may
-- build a new list each time it checks.
local PREP_FIELDS = { "kind", "name", "slot", "slot_name", "count", "known", "value" }
local function samePrep(a, b)
    local na, nb = a and #a or 0, b and #b or 0
    if na ~= nb then return false end
    for i = 1, na do
        local x, y = a[i], b[i]
        if type(x) ~= "table" or type(y) ~= "table" then return false end
        for _, k in ipairs(PREP_FIELDS) do if x[k] ~= y[k] then return false end end
    end
    return true
end

-- The panel refreshes several times a second in a pull and most refreshes change nothing, so render skips a state
-- that matches the last one. profile, spells and new are compared by identity: Rotation.lua rebuilds them
-- when their contents change. No allocation here.
local function same(st, last)
    if V.missing then return false end
    if not last or V.drawnRevision ~= V.revision or st.empty ~= last.empty or st.profile ~= last.profile
        or st.why ~= last.why or st.pull ~= last.pull
        or st.casting ~= last.casting or st.opening ~= last.opening or st.pairSeal ~= last.pairSeal or st.pair ~= last.pair or st.fury ~= last.fury
        or st.objective ~= last.objective or st.reason ~= last.reason or st.history ~= last.history
        or st.budget ~= last.budget or st.lead ~= last.lead or st.upcoming ~= last.upcoming
        or st.preview ~= last.preview or st.preview2 ~= last.preview2 or st.timers ~= last.timers
        or st.uncertain ~= last.uncertain or st.count ~= last.count or st.groundRank ~= last.groundRank
        or st.groundKey ~= last.groundKey or st.blockedKey ~= last.blockedKey or st.groundHelp ~= last.groundHelp
        or st.left ~= last.left or st.mode ~= last.mode
        or st.compact ~= last.compact or st.rows ~= last.rows or st.width ~= last.width
        or st.aura ~= last.aura or st.aura_running ~= last.aura_running or st.auraSizes ~= last.auraSizes
        or st.seals ~= last.seals or st.eui ~= last.eui or st.tips ~= last.tips
        or st.pick ~= last.pick or (st.lost and true) ~= (last.lost and true) or st.spells ~= last.spells
        or st.new ~= last.new or st.when ~= last.when or st.talent ~= last.talent or st.trinket ~= last.trinket
        or st.because ~= last.because or st.taunt ~= last.taunt or st.rebuff ~= last.rebuff
        or st.survival ~= last.survival or st.costly ~= last.costly or st.costlyShare ~= last.costlyShare then
        return false
    end
    local a, b = st.buffs, last.buffs
    if a or b then
        local na, nb = a and #a or 0, b and #b or 0
        if na ~= nb then return false end
        for i = 1, na do if a[i] ~= b[i] then return false end end
    end
    -- In a pull there is no prep list, so the usual case skips the comparison.
    return (st.prep == nil and last.prep == nil) or samePrep(st.prep, last.prep)
end

-- The buff list is copied because Rotation.lua builds a new one each refresh.
local function remember(st)
    local last = V.last or {}
    for k in pairs(last) do last[k] = nil end
    for k, v in pairs(st) do last[k] = v end
    if st.buffs then
        local copy = {}
        for i, name in ipairs(st.buffs) do copy[i] = name end
        last.buffs = copy
    end
    -- Copied for the same reason; the panel draws rarely, out of combat.
    if st.prep then
        local copy = {}
        for i, e in ipairs(st.prep) do
            local c = {}
            if type(e) == "table" then for _, k in ipairs(PREP_FIELDS) do c[k] = e[k] end end
            copy[i] = c
        end
        last.prep = copy
    end
    V.last = last
end

-- A render finishes before the next begins, so its lists are reused.
local ROWS, NOTES, CELLS, LINES, TIMERS, ORDER, EMPTY = {}, {}, {}, {}, {}, {}, {}
local sortPrep

local function addNote(kind, left, right)
    local n = #NOTES + 1
    local line = LINES[n]
    if not line then line = {}; LINES[n] = line end
    line[1], line[2], line[3] = kind, left, right
    NOTES[n] = line
    return line
end

local function prepFirst(i, j)
    local a, b = tonumber(sortPrep[i].value), tonumber(sortPrep[j].value)
    if a and b and a ~= b then return a > b end
    if (a ~= nil) ~= (b ~= nil) then return a ~= nil end
    return i < j
end

local function idOf(spells, name)
    local rule = spells[name]
    return rule and rule.spell_id or name
end

-- Capitalize each hint once.
local SENTENCES = setmetatable({}, { __index = function(t, s)
    local out = s:gsub("^%l", string.upper)
    t[s] = out
    return out
end })

local GOALS = { threat = "HOLD THREAT", speed = "DEAL DAMAGE", sustain = "SAVE MANA", survival = "SURVIVE" }
local MODES = { ["Build threat"] = "BUILD THREAT", ["Recover threat"] = "RECOVER THREAT", ["Save mana"] = "SAVE MANA" }

-- A framed icon with the game's tooltip for the spell; its picture comes from our cache.
local function setIcon(icon, spell)
    icon.spell = spell
    icon:SetTexture(iconOf(spell))
end

local function showHero(ui, spell, goal, name, sub, glowing)
    ui.icon:SetShown(spell ~= nil)
    ui.idle:SetShown(spell == nil)
    if spell then setIcon(ui.icon, spell) end
    ui.glow:Set(glowing and "gold" or nil)
    V.glowing = glowing and true or false
    ui.goal:SetText(goal)
    ui.name:SetText(name)
    ui.sub:SetText(sub or "")
end

local function showAction(st, ui)
    local profile, when, spells = st.profile, st.when or EMPTY, st.spells or EMPTY
    ui.badgeText:SetText(V.badge(profile, st.why, st.count, st.uncertain))
    -- A boss profile names its boss in the header, so several boss lists can be told apart.
    ui.header:SetText(profile.solo and "SOLO" or profile.kind == "boss" and not profile.generic and profile.label
        and tostring(profile.label):upper() or HEADER)
    V.action = nil                                          -- the ability the icon recommends, for RotationCues.lua
    local pick, suggested = st.pick, false
    if st.casting then
        showHero(ui, idOf(spells, st.casting), "CASTING", st.casting)
    elseif st.fury then
        V.action = "Righteous Fury"
        local after = pick and ("Then " .. pick) or ""
        showHero(ui, "Righteous Fury", st.fury == "pull" and "BUFF MISSING" or "BEFORE THE PULL", "Righteous Fury", after, true)
    elseif st.opening then
        V.action = pick
        showHero(ui, pick and idOf(spells, pick), "BEFORE THE PULL", pick or "Wait",
            st.opening == "Before the pull" and "No Seal active" or st.opening, pick ~= nil)
    elseif st.buffs and #st.buffs > 0 then
        V.action = st.buffs[1]
        showHero(ui, st.buffs[1], "BEFORE THE PULL", st.buffs[1],
            #st.buffs > 1 and "Then " .. table.concat(st.buffs, ", ", 2) or "")
    elseif st.lost then
        showHero(ui, nil, "ROTATION", "Casts hidden", "Follow the list below")
    elseif pick then
        V.action, suggested = pick, true
        local goal = st.pull and (MODES[st.mode] or pick == "Seal of Wisdom" and "RECOVER MANA" or GOALS[st.objective]) or "NEXT"
        showHero(ui, idOf(spells, pick), goal, pick,
            pick == "Consecration" and st.groundRank and "Rank " .. st.groundRank .. "   " .. (st.reason or SENTENCES[when[pick] or ""])
            or st.reason or SENTENCES[when[pick] or ""], true)
    else
        suggested = true
        showHero(ui, nil, st.pull and (MODES[st.mode] or GOALS[st.objective]) or "NEXT", "Wait",
            st.reason and "Auto attack. " .. st.reason or "Auto attack")
    end
    if st.groundHelp then
        ui.sub:SetText(st.groundHelp)
    elseif st.blockedKey then
        ui.sub:SetText(st.groundKey .. "-click Consecration  " .. st.blockedKey .. " is bound elsewhere")
    elseif st.groundKey then
        ui.sub:SetText("Hold " .. st.groundKey .. " for Consecration" .. (st.groundRank and "  Rank " .. st.groundRank or ""))
    end
    local share = rotation and rotation.LOW_HEALTH
    if st.survival and share and suggested then
        V.survivalShare = share
        ui.coverIcon:SetTexture(iconOf(idOf(spells, st.survival)))
        ui.coverGoal:SetText("SURVIVE")
        ui.coverText:SetText(st.survival)
        ui.coverSub:SetText(string.format("Health under %d%%", math.floor(share * 100 + 0.5)))
    elseif st.costly and suggested then
        V.costlyShare = st.costlyShare
        ui.coverIcon:SetTexture(iconOf(idOf(spells, st.costly)))
        ui.coverGoal:SetText(GOALS[st.objective] or "")
        ui.coverText:SetText(st.costly)
        ui.coverSub:SetText(string.format("Mana above %d%%", math.floor(st.costlyShare * 100 + 0.5)))
    end
end

-- The Judgement suggested with the cast, or an item to use now, on the right of the action band.
local function showPair(st, ui, gold)
    local name
    if st.pair then
        name = st.pair
        setIcon(ui.pair, idOf(st.spells or EMPTY, name))
        if name == "Consecration" and st.groundRank then name = "Consecration (Rank " .. st.groundRank .. ")" end
    elseif gold and not st.casting and not st.empty then
        name, ui.pair.spell = gold.title, nil
        ui.pair:SetTexture(gold.icon)
    end
    V.pairSeal = sealLabels[st.pairSeal]
    V.pairName, V.pairIsItem = name, name ~= nil and not st.pair
    ui.pair:SetShown(name ~= nil)
    ui.pairGlow:Set(name and "gold" or nil)
    paintExtra(ui)
end

-- The PC's dungeon tips (pipeline/dungeon_tips.py) as one line per mob: its name, then everything the tips say about
-- it. The player sees a mob and looks up its name, so a mob that is in several lists gets one line. Mobs to open on come
-- first, then the ones Exorcism hits, then the casters, each in the PC's order.
local TIP_LISTS = { { "long", "Crusader + Judgement" }, { "exorcism", "Exorcism" }, { "mana", "caster" } }
local function dungeonMobs(tips)
    local byName = {}
    for _, list in ipairs(TIP_LISTS) do
        for _, name in ipairs(tips[list[1]] or EMPTY) do
            local line = byName[name]
            if line then line[3] = line[3] .. ", " .. list[2]
            else
                if next(byName) == nil then addNote("label", "Mobs in this dungeon") end
                byName[name] = addNote("mob", name, list[2])
            end
        end
    end
end

local function fillRows(st)
    local profile, when, spells, rows = st.profile, st.when or EMPTY, st.spells or EMPTY, ROWS
    local detail = not st.compact
    -- An enemy on a party member comes first: it is an action. Then why this list is the one shown.
    if st.taunt then addNote("taunt", st.taunt) end
    if st.rebuff then addNote("aura", "Rebuff: " .. st.rebuff) end
    -- Between dungeon pulls, a trinket to put on: the time for it ends with the next pull.
    if st.trinket then addNote("trinket", st.trinket) end
    if detail then
        if st.because then
            addNote("why", st.because .. (st.history and " (" .. st.history .. " kills)" or "")
                .. (st.left and "   ~" .. st.left .. "s left" or ""))
        end
        if st.lead then addNote("mana", st.lead) end
        if st.budget then addNote("mana", st.budget) end
    end
    -- The compact panel shows the list only when the addon can't follow your casts and the list is all there is.
    if detail or st.lost then
        local timers = TIMERS
        for name in pairs(timers) do timers[name] = nil end
        for name, seconds in (st.timers or ""):gmatch("([^|=]+)=(%d+)") do timers[name] = seconds .. "s" end
        V.priorityCount = math.min(8, #(profile.priority or EMPTY))
        for n, name in ipairs(profile.priority or EMPTY) do
            if n > (st.rows or 8) then break end
            local cell = CELLS[n]
            if not cell then cell = {}; CELLS[n] = cell end
            cell.n, cell.name, cell.icon = n, name, iconOf(idOf(spells, name))
            cell.cond = timers[name] or (detail and when[name] or "")
            cell.on = (name == st.pick or name == st.pair) and not st.lost
            rows[n] = cell
        end
    end
    -- The aura to switch to, when the PC tables pick one that isn't up.
    if st.aura and st.aura ~= st.aura_running then
        addNote("aura", "Aura: " .. short(st.aura)
            .. (st.aura_running and (" (now " .. short(st.aura_running) .. ")") or " (none up)"))
    end
    -- Before a pull, the aura for each pull size when they differ: a change in combat costs a global cooldown.
    if st.auraSizes then addNote("aura", "Aura by pull size: " .. st.auraSizes) end
    -- Before a dungeon pull, the seal to open with for each pull size.
    if st.seals then addNote("aura", "Seal before a pull: " .. st.seals) end
    -- The next planned talent while a point is unspent, out of combat.
    if st.talent then addNote("talent", "Talent point: " .. tostring(st.talent)) end
    if st.tips then dungeonMobs(st.tips) end
    -- Show only carried items. Keep the original order for equal or unknown values.
    local prep = st.prep
    if prep and #prep > 0 then
        local order = ORDER
        for i = #order, 1, -1 do order[i] = nil end
        for i, e in ipairs(prep) do
            if type(e) == "table" and (tonumber(e.count) or 0) > 0 then order[#order + 1] = i end
        end
        sortPrep = prep
        table.sort(order, prepFirst)
        sortPrep = nil
        if #order > 0 then
            local limit = tonumber(rotationSettings().prepRows) or #order
            V.prepCount, V.prepShown = #order, math.min(#order, math.max(1, math.floor(limit)))
            local hidden = #order - V.prepShown
            addNote("label", hidden > 0 and ("Prep (+" .. hidden .. " more)") or "Prep")
            for k = 1, V.prepShown do addNote("prep", V.prepLine(prep[order[k]])) end
        end
    end
    if detail then
        if profile.reserve_shield then addNote("mana", "Keep enough mana for Holy Shield.") end
        if profile.lower_ranks and #profile.lower_ranks > 0 then
            addNote("mana", "Low mana: use a lower Consecration rank.")
        end
        local new = st.new or EMPTY
        if #new > 0 then
            addNote("new", "New, not ranked yet: "
                .. table.concat(new, ", ", 1, math.min(#new, 3)) .. (#new > 3 and ", ..." or ""))
        end
    end
end

-- "Likely next". In a pull the band stays, empty when nothing else is ready, so the panel doesn't change height.
local function placeStrip(st, ui, f, y)
    local on = st.pull and st.upcoming and not st.lost and not st.empty or false
    ui.strip:SetShown(on)
    ui.stripSep:SetShown(on)
    local one, two = on and st.preview or nil, on and st.preview2 or nil
    ui.next1:SetShown(one ~= nil)
    ui.next2:SetShown(two ~= nil)
    ui.arrow:SetShown(two ~= nil)
    if not on then return y end
    local spells = st.spells or EMPTY
    placeSeparator(ui.stripSep, f, y)
    local middle = y - STRIP / 2
    ui.strip:ClearAllPoints()
    ui.strip:SetPoint("LEFT", f, "TOPLEFT", PAD, middle)
    -- The first one keeps its place whether or not a second follows.
    ui.next2:ClearAllPoints()
    ui.next2:SetPoint("RIGHT", f, "TOPRIGHT", -PAD, middle)
    ui.arrow:ClearAllPoints()
    ui.arrow:SetPoint("RIGHT", ui.next2, "LEFT", -8, 0)
    ui.next1:ClearAllPoints()
    ui.next1:SetPoint("RIGHT", ui.arrow, "LEFT", -8, 0)
    if one then setIcon(ui.next1, idOf(spells, one)) end
    if two then setIcon(ui.next2, idOf(spells, two)) end
    return y - STRIP
end

-- The cues Lua knows to be due, a band each. Returns the new y and where the armed cues go: over the first blue band.
local function placeCues(ui, f, y)
    local C, over = ns.ui.C, nil
    for i, cue in ipairs(SHOWN) do
        local r = ui.cues[i] or newCue(f)
        ui.cues[i] = r
        if cue.kind ~= "red" and not over then over = y end
        placeCue(r, f, y)
        r.icon:SetTexture(cue.icon)
        r.title:SetText(cue.title)
        r.title:SetTextColor(rgb(cue.kind == "red" and C.bad or C.blue))
        r.sub:SetText(cue.sub or "")
        y = y - CUE
    end
    for i = #SHOWN + 1, #ui.cues do showRow(ui.cues[i], false) end
    return y, over
end

-- The armed cues in one place, the most urgent on top. With no blue band they hang below the panel, so they cover
-- nothing and nothing moves when one appears.
local function placeArmed(ui, f, over)
    local base = (f:GetFrameLevel() or 0) + 70
    for i, cue in ipairs(ARMED) do
        local r = ui.armed[i] or newArmed(f)
        ui.armed[i] = r
        cue.row = r
        r:SetFrameLevel(base + 2 * (#ARMED - i))
        r:ClearAllPoints()
        local corner = over and "TOP" or "BOTTOM"
        r:SetPoint("TOPLEFT", f, corner .. "LEFT", 0, over or -3)
        r:SetPoint("TOPRIGHT", f, corner .. "RIGHT", 0, over or -3)
        r.icon:SetTexture(cue.icon or QUESTION)
        r.title:SetText(cue.title)
        r.sub:SetText(cue.sub or "")
        r:Show()
        paintArmed(r, cue)
    end
    for i = #ARMED + 1, #ui.armed do ui.armed[i]:Hide() end
end

local function placeRows(ui, f, rows, gold, y)
    ui.rowSep:SetShown(#rows > 0)
    if #rows > 0 then
        placeSeparator(ui.rowSep, f, y)
        y = y - 7
    end
    local C = ns.ui.C
    for i, data in ipairs(rows) do
        local r = ui.rows[i]
        if not r then
            r = newRow(f)
            r.bar:SetColorTexture(gold[1], gold[2], gold[3], 0.16)
            ui.rows[i] = r
        end
        placeRow(r, f, y)
        showRow(r, true)
        r.bar:SetShown(data.on)
        -- Brightness as well as the bar, for colour-blind players.
        r.name:SetTextColor(rgb(data.on and C.title or C.muted))
        r.num:SetTextColor(rgb(data.on and gold or C.muted))
        r.num:SetText(data.n .. ".")
        r.icon:SetTexture(data.icon)
        r.name:SetText(data.name)
        r.cond:SetText(data.cond)
        y = y - ROW
    end
    for i = #rows + 1, #ui.rows do showRow(ui.rows[i], false) end
    return y
end

local function fitWidth(ui, f, rows, notes, st)
    -- Width: the widest line of each part, at least the player's own width (settings.width).
    local nameW, condW = 0, 0
    for i = 1, #rows do
        nameW = math.max(nameW, measure(ui.rows[i].name))
        condW = math.max(condW, measure(ui.rows[i].cond))
    end
    local fixed = PAD + 12 + ROW_ICON + 5 + PAD            -- left edge to the name, and the right padding
    local gap = condW > 0 and 6 or 0
    local want = fixed + nameW + gap + condW
    local left, right = PAD + ICON + 14, PAD + (V.pairName and PAIR + 14 or 0)
    want = math.max(want, left + math.max(measure(ui.name), measure(ui.sub), measure(ui.extra)) + right)
    want = math.max(want, PAD + 17 + 7 + measure(ui.header) + 16 + measure(ui.badgeText) + 30)
    for i = 1, #SHOWN do
        want = math.max(want, PAD + CUE_ICON + 11 + math.max(measure(ui.cues[i].title), measure(ui.cues[i].sub)) + PAD)
    end
    for i, note in ipairs(notes) do
        local n = ui.notes[i] or newNote(f)
        ui.notes[i] = n
        n.text:SetText(note[2])
        n.right:SetText(note[3] or "")
        want = math.max(want, PAD + 10 + measure(n.text) + (note[3] and COLUMN_GAP + measure(n.right) or 0) + PAD)
    end
    local width = math.min(MAX_W, math.max(want, tonumber(st.width) or AUTO_W, MIN_W))
    -- In a pull the panel only grows, so its right edge doesn't follow each new spell name.
    if st.pull then width = math.max(width, V.pullWidth or 0); V.pullWidth = width else V.pullWidth = nil end
    if ui.grip and ui.grip.dragging then width = V.width end   -- the grip owns the width while it's held
    if width ~= V.width then
        holdTopLeft(f)
        width = math.floor(width + 0.5)
        f:SetWidth(width)
        V.width = width
    end
    -- Past MAX_W the action's lines are cut with "...".
    local room = V.width - left - right
    ui.name:SetWidth(room)
    ui.sub:SetWidth(room)
    ui.extra:SetWidth(room)
    -- Conditions take what the names leave; only past MAX_W does that cut one.
    local condRoom = math.max(0, V.width - fixed - nameW - gap)
    for i = 1, #rows do
        local r = ui.rows[i]
        local w = measure(r.cond)
        r.cond:SetWidth(w > 0 and math.min(w + 1, condRoom) or 0)
    end
end

local function textHeight(fs)
    local h = fs:GetStringHeight()
    return type(h) == "number" and not secret(h) and h or 0
end

local function placeNotes(ui, f, notes, gold, y)
    ui.noteSep:SetShown(#notes > 0)
    if #notes > 0 then
        y = #ROWS > 0 and y - 4 or y
        placeSeparator(ui.noteSep, f, y)
        y = y - 8
    end
    local C = ns.ui.C
    for i, note in ipairs(notes) do
        local n = ui.notes[i]
        -- A mob's name keeps its width and the right column wraps in what is left.
        local room = V.width - 2 * PAD - 10
        local nameRoom = note[3] and math.min(measure(n.text) + 1, room * 0.6) or room
        n.text:SetWidth(nameRoom)
        n.right:SetShown(note[3] ~= nil)
        if note[3] then
            n.right:SetWidth(room - nameRoom - COLUMN_GAP)
            n.right:ClearAllPoints()
            n.right:SetPoint("TOPRIGHT", f, "TOPRIGHT", -PAD, y)
        end
        n.text:ClearAllPoints()
        local label = note[1] == "label"
        n.text:SetPoint("TOPLEFT", f, "TOPLEFT", PAD + (label and 1 or 10), y)
        n.text:Show()
        n.dot:SetShown(not label)
        n.text:SetTextColor(rgb(label and gold or C.text))
        if not label then
            local c = C[DOTS[note[1]]] or gold
            n.dot:SetColorTexture(c[1], c[2], c[3], 1)
            n.dot:ClearAllPoints()
            n.dot:SetPoint("TOPLEFT", f, "TOPLEFT", PAD + 2, y - 4)
        end
        y = y - math.max(12, textHeight(n.text), note[3] and textHeight(n.right) or 0) - 3
    end
    for i = #notes + 1, #ui.notes do showRow(ui.notes[i], false) end
    if #notes > 0 or #ROWS > 0 then y = y - 6 end
    f:SetHeight(-y + 1)
end

-- What the last draw put on the panel, refilled in place: for the grip and the tests.
local DRAWN = {}

-- st is { empty = true } or { profile, why, count, pick, lost, buffs, spells, new, when, ... } from RotationPanel.lua.
function V.render(st)
    local ui, f = V.ui, V.frame
    if not ui then return end
    if same(st, V.last) then V.skipped = (V.skipped or 0) + 1; return end
    V.missing = nil                                         -- iconOf sets it again if an icon is still missing
    -- Read each draw, so a font changed in EllesmereUI shows at the next change here.
    ns.ui.restyle()
    local gold = panelStyle(ui, st.eui)
    remember(st)
    V.drawnRevision = V.revision
    V.drawn = (V.drawn or 0) + 1
    V.survivalShare, V.costlyShare, V.action = nil, nil, nil
    -- EllesmereUI's bronze header brings its own rule and band.
    local bronze = ui.bronze and ui.bronze.header and true or false
    ui.bar:SetShown(not bronze)
    if bronze then ui.headSep:Hide() else placeSeparator(ui.headSep, f, -HEAD) end
    local rows, notes = ROWS, NOTES
    for i = #rows, 1, -1 do rows[i] = nil end
    for i = #notes, 1, -1 do notes[i] = nil end
    V.prepCount, V.prepShown, V.priorityCount = 0, 0, 0

    local companion = chooseCues()
    if st.empty then
        ui.badgeText:SetText("")
        ui.header:SetText(HEADER)
        showHero(ui, nil, "SETUP", "No rotation data", "Rebuild the rotation on your PC, then /reload.")
    else
        showAction(st, ui)
        fillRows(st)
    end
    showPair(st, ui, companion)
    local over
    local y = placeStrip(st, ui, f, -HEAD - HERO)
    y, over = placeCues(ui, f, y)
    y = placeRows(ui, f, rows, gold, y)
    fitWidth(ui, f, rows, notes, st)
    placeNotes(ui, f, notes, gold, y)
    placeArmed(ui, f, over)
    if V.missing then
        V.retries = (V.retries or 0) + 1
        if V.retries >= RETRIES then V.missing = nil end      -- stop until the spellbook changes
    else
        V.retries = 0
    end
    local s = DRAWN
    s.badge, s.goal, s.name, s.sub, s.pair = ui.badgeText:GetText(), ui.goal:GetText(), ui.name:GetText(), ui.sub:GetText(), V.pairName
    s.glow, s.rows, s.notes, s.cues, s.armed = V.glowing, rows, notes, SHOWN, ARMED
    s.next1, s.next2 = ui.next1:IsShown() and st.preview or nil, ui.next2:IsShown() and st.preview2 or nil
    s.survival, s.costly = V.survivalShare and st.survival or nil, V.costlyShare and st.costly or nil
    V.state = s
    V.paintCover()
end

-- A new rank can bring a new icon.
local events = CreateFrame("Frame")
events:RegisterEvent("SPELLS_CHANGED")
events:RegisterEvent("PLAYER_ENTERING_WORLD")
events:SetScript("OnEvent", function(_, event)
    V.last, V.missing, V.retries = nil, nil, nil
    if event == "SPELLS_CHANGED" then V.icons = {}
    elseif C_Timer and C_Timer.After then
        -- A font replacer can change the fonts a moment after login: measure once more.
        C_Timer.After(3, function()
            V.last = nil
            if type(rotation) == "table" then rotation.dirty = true end
        end)
    end
end)
