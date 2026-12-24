-- Draws the rotation panel. Rotation.lua owns the frame (position, drag, lock, scale, refresh timer) and
-- decides what to suggest. Its plain text lines come back if attach or render raises.
-- Fonts are GameFont* objects, so font replacers such as EllesmereUI's apply to them. With the EllesmereUI
-- style on, each font string takes EllesmereUI's font at its own size instead.
local V = {}
local _, ns = ...
ns.rotationView = V
local rotation = ns.rotation and ns.rotation.R

local W, PAD, ICON, ROW, ROW_ICON = 260, 8, 40, 18, 16
-- The panel's width follows its text, between these two. Past MAX the conditions are cut, never the names.
local MIN_W, MAX_W = 220, 420
local COLUMN_GAP = 12           -- between a dungeon mob's name and what to do about it
V.MIN_W, V.MAX_W = MIN_W, MAX_W
-- Every colour the panel draws, in one place ({ r, g, b } or { r, g, b, a }).
local C = {
    panel = { 0.05, 0.05, 0.06, 0.88 }, edge = { 0, 0, 0, 1 }, innerEdge = { 1, 1, 1, 0.07 },
    separator = { 1, 1, 1, 0.06 }, badge = { 1, 1, 1, 0.08 }, nextBar = { 0.25, 1, 0.38, 0.10 },
    gold = { 0.79, 0.70, 0.48 },                  -- the header and the next row's number
    sub = { 0.6, 0.6, 0.6 }, cond = { 0.55, 0.55, 0.55 }, note = { 0.75, 0.75, 0.75 },
    nextName = { 1, 1, 1 }, name = { 0.72, 0.72, 0.72 }, num = { 0.5, 0.5, 0.5 },
    badgeText = { 0.95, 0.95, 0.95 }, badgeGuess = { 0.55, 0.55, 0.55 },
    -- The suggestion's glow matches the action bar glow: gold for the proc flipbook, green for the plain outline.
    glow = { proc = { 1, 0.82, 0.2 }, outline = { 0.25, 1, 0.38 } },
    notes = { mana = { 0.56, 0.72, 1 }, new = { 1, 0.75, 0.25 }, aura = { 0.79, 0.70, 0.48 },     -- each note's dot
              prep = { 0.55, 0.85, 0.65 }, talent = { 1, 0.75, 0.25 },
              why = { 0.6, 0.6, 0.6 }, taunt = { 1, 0.35, 0.3 } },
}
local function rgb(c) return c[1], c[2], c[3] end
local function rgba(c) return c[1], c[2], c[3], c[4] or 1 end
V.HEADER = "ROTATION"
local QUESTION = "Interface\\Icons\\INV_Misc_QuestionMark"
local ATTACK_ID = 6603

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

V.fonts = {}          -- every font string with its GameFont, so the EllesmereUI style can be switched off again
local function text(parent, font, layer)
    local fs = parent:CreateFontString(nil, layer or "OVERLAY", font)
    fs:SetJustifyH("LEFT")
    V.fonts[#V.fonts + 1] = { fs, font }
    if V.fontPath then V.styleFont(fs) end
    -- The GameFont objects have a shadow; a font replacer's may not, and the panel is dark but see-through.
    if fs.GetShadowOffset then
        local x, y = fs:GetShadowOffset()
        if x == 0 and y == 0 then
            fs:SetShadowOffset(1, -1)
            fs:SetShadowColor(0, 0, 0, 0.8)
        end
    end
    return fs
end

local function separator(f)
    local t = f:CreateTexture(nil, "ARTWORK")
    t:SetColorTexture(rgba(C.separator))
    height(t, 1)
    return t
end

local function placeSeparator(t, f, y)
    t:ClearAllPoints()
    point(t, "TOPLEFT", f, "TOPLEFT", PAD, y)
    point(t, "TOPRIGHT", f, "TOPRIGHT", -PAD, y)
    t:Show()
end

local function tint(texture, color, alpha, fallback)
    if color then texture:SetColorTexture(color[1], color[2], color[3], alpha)
    else texture:SetColorTexture(rgba(fallback)) end
end

-- One line of the priority list: highlight bar, number, icon, name, condition.
local function newRow(f, accent)
    local r = {}
    r.bar = f:CreateTexture(nil, "BACKGROUND", nil, 1)
    tint(r.bar, accent, 0.20, C.nextBar)
    r.num = text(f, "GameFontDisableSmall")
    r.num:SetJustifyH("RIGHT")
    r.num:SetWidth(14)
    r.icon = f:CreateTexture(nil, "ARTWORK")
    r.icon:SetSize(ROW_ICON, ROW_ICON)
    r.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    r.name = text(f, "GameFontHighlight")
    r.name:SetWordWrap(false)
    r.cond = text(f, "GameFontHighlightSmall")
    r.cond:SetTextColor(rgb(C.cond))
    r.cond:SetJustifyH("RIGHT")
    r.cond:SetWordWrap(false)                 -- cut with "..." only when the panel is at its widest
    return r
end

local function placeRow(r, f, y)
    r.bar:ClearAllPoints()
    point(r.bar, "TOPLEFT", f, "TOPLEFT", 3, y + 1)
    point(r.bar, "TOPRIGHT", f, "TOPRIGHT", -3, y + 1)
    height(r.bar, ROW)
    r.num:ClearAllPoints()
    point(r.num, "TOPLEFT", f, "TOPLEFT", PAD - 4, y - 3)
    r.icon:ClearAllPoints()
    point(r.icon, "TOPLEFT", f, "TOPLEFT", PAD + 14, y)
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

local function panelStyle(ui, on)
    local e = on and eui()
    local theme = ui.theme
    local changed = readColor(theme.accent, e and e.ELLESMERE_GREEN, C.gold)
    changed = readColor(theme.bg, e and e.DARK_BG, C.panel) or changed
    changed = readColor(theme.edge, e and e.BORDER_COLOR, C.edge) or changed
    local accent = e and theme.accent or nil
    if changed or theme.enabled ~= (accent ~= nil) then
        if theme.enabled ~= (accent ~= nil) and ns.rotationBorder then
            ns.rotationBorder(ui, V.frame, e)
        end
        theme.enabled = accent ~= nil
        ui.bg:SetColorTexture(rgba(theme.bg))
        for _, t in ipairs(ui.edge) do t:SetColorTexture(rgba(theme.edge)) end
        for _, t in ipairs(ui.inner) do tint(t, accent, 0.65, C.innerEdge) end
        for _, t in ipairs(ui.seps) do tint(t, accent, 0.35, C.separator) end
        for _, row in ipairs(ui.rows) do tint(row.bar, accent, 0.20, C.nextBar) end
        tint(ui.badge, accent, 0.22, C.badge)
        ui.name:SetTextColor(rgb(accent or C.nextName))
    end
    return accent or C.gold
end

-- EllesmereUI's font path and outline flags. nil when the setting is off or EllesmereUI gives no path.
local function euiFont(on)
    local e = on and eui()
    if not (e and type(e.GetFontPath) == "function") then return nil end
    local ok, path = pcall(e.GetFontPath)
    if not (ok and type(path) == "string") then return nil end
    local flags = ""
    if type(e.GetFontOutlineFlag) == "function" then
        local okF, f = pcall(e.GetFontOutlineFlag)
        if okF and type(f) == "string" then flags = f end
    end
    return path, flags
end

-- Sets one font string to EllesmereUI's font at its own size. Does nothing while the style is off.
local function styleFont(fs)
    if not V.fontPath then return end
    local _, size = fs:GetFont()
    if type(size) == "number" and size > 0 then fs:SetFont(V.fontPath, size, V.fontFlags or "") end
end
V.styleFont = styleFont

-- Sets every font string to EllesmereUI's font (path), or back to its GameFont (nil). Font strings made
-- later take the style in text().
function V.applyFont(path, flags)
    V.fontPath, V.fontFlags = path, path and (flags or "") or nil
    for _, entry in ipairs(V.fonts) do
        local fs, font = entry[1], entry[2]
        if path then styleFont(fs)
        elseif fs.SetFontObject and _G[font] then fs:SetFontObject(_G[font]) end
    end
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
    n.dot:SetSize(5, 5)
    n.text = text(f, "GameFontHighlightSmall")
    n.text:SetTextColor(rgb(C.note))
    -- The right column of a dungeon mob's line: what to do about it.
    n.right = text(f, "GameFontHighlightSmall")
    n.right:SetTextColor(rgb(C.nextName))
    n.right:SetJustifyH("RIGHT")
    return n
end

-- Draws the panel on Rotation.lua's frame and hides its plain text.
function V.attach(frame, legacy)
    V.frame, V.legacy, V.last = frame, legacy, nil
    local f = frame
    local ui = { rows = {}, notes = {}, seps = {} }
    ui.theme = { accent = {}, bg = {}, edge = {} }
    V.ui = ui            -- set first, so detach can hide whatever was made if a later call raises
    f:SetWidth(W)
    V.width = W
    ui.bg = f:CreateTexture(nil, "BACKGROUND")
    ui.bg:SetAllPoints(f)
    ui.bg:SetColorTexture(rgba(C.panel))
    ui.edge = edges(f, 0, "BORDER", rgba(C.edge))
    ui.inner = edges(f, 1, "BORDER", rgba(C.innerEdge))

    ui.header = text(f, "GameFontNormalSmall")
    ui.header:SetPoint("TOPLEFT", f, "TOPLEFT", PAD, -8)
    ui.header:SetText(V.HEADER)
    ui.header:SetTextColor(rgb(C.gold))
    ui.badgeText = text(f, "GameFontHighlightSmall")
    ui.badgeText:SetJustifyH("CENTER")
    ui.badgeText:SetPoint("TOPRIGHT", f, "TOPRIGHT", -PAD - 5, -8)
    ui.badge = f:CreateTexture(nil, "ARTWORK")
    ui.badge:SetColorTexture(rgba(C.badge))
    ui.badge:SetPoint("TOPLEFT", ui.badgeText, "TOPLEFT", -5, 3)
    ui.badge:SetPoint("BOTTOMRIGHT", ui.badgeText, "BOTTOMRIGHT", 5, -3)

    ui.seps[1] = separator(f)
    ui.icon = f:CreateTexture(nil, "ARTWORK")
    ui.icon:SetSize(ICON, ICON)
    ui.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    -- The glow: the action button border texture plus a 1 px edge, coloured in setGlow.
    ui.glow = f:CreateTexture(nil, "OVERLAY")
    ui.glow:SetTexture("Interface\\Buttons\\UI-ActionButton-Border")
    ui.glow:SetBlendMode("ADD")
    ui.glow:SetVertexColor(C.glow.proc[1], C.glow.proc[2], C.glow.proc[3], 0.9)
    ui.glow:SetSize(ICON * 1.8, ICON * 1.8)
    ui.glow:SetPoint("CENTER", ui.icon, "CENTER")
    ui.glowEdge = {}
    local holder = CreateFrame("Frame", nil, f)
    holder:SetAllPoints(ui.icon)
    ui.glowEdge = edges(holder, 0, "OVERLAY", C.glow.proc[1], C.glow.proc[2], C.glow.proc[3], 1)
    ui.glowHolder = holder
    -- The Survival cover (rotation.survivalCover): Holy Shield over the Next icon and its two lines, every part
    -- coloured through a health step curve so it is opaque only under the Survival share. Hidden until needed.
    local cover = CreateFrame("Frame", nil, f)
    cover:SetFrameLevel((f:GetFrameLevel() or 0) + 5)
    cover:SetPoint("TOPLEFT", ui.icon, "TOPLEFT", -2, 2)
    cover:SetPoint("BOTTOMRIGHT", f, "TOPRIGHT", -PAD + 2, -31 - ICON - 2)
    ui.coverBg = cover:CreateTexture(nil, "BACKGROUND")
    ui.coverBg:SetAllPoints(cover)
    ui.coverBg:SetColorTexture(1, 1, 1, 1)
    ui.coverBg:SetVertexColor(1, 1, 1, 0)
    ui.coverIcon = cover:CreateTexture(nil, "ARTWORK")
    ui.coverIcon:SetSize(ICON, ICON)
    ui.coverIcon:SetPoint("TOPLEFT", cover, "TOPLEFT", 2, -2)
    ui.coverIcon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    ui.coverIcon:SetVertexColor(1, 1, 1, 0)
    ui.coverText = text(cover, "GameFontHighlightLarge")
    ui.coverText:SetPoint("TOPLEFT", ui.coverIcon, "TOPRIGHT", 8, -3)
    ui.coverText:SetPoint("RIGHT", cover, "RIGHT", -2, 0)
    ui.coverText:SetWordWrap(false)
    ui.coverText:SetTextColor(1, 1, 1, 0)
    ui.coverSub = text(cover, "GameFontHighlightSmall")
    ui.coverSub:SetPoint("TOPLEFT", ui.coverText, "BOTTOMLEFT", 0, -3)
    ui.coverSub:SetPoint("RIGHT", cover, "RIGHT", -2, 0)
    ui.coverSub:SetWordWrap(false)
    ui.coverSub:SetTextColor(1, 1, 1, 0)
    ui.cover = cover
    cover:Hide()
    ui.name = text(f, "GameFontHighlightLarge")
    ui.name:SetWordWrap(false)
    ui.sub = text(f, "GameFontHighlightSmall")
    ui.sub:SetTextColor(rgb(C.sub))
    ui.sub:SetWordWrap(false)
    ui.seps[2] = separator(f)
    ui.seps[3] = separator(f)

    ui.grip = V.grip(f)

    for _, part in pairs(legacy or {}) do
        if type(part) == "table" and part.Hide then part:Hide()
        elseif type(part) == "table" then for _, fs in ipairs(part) do fs:Hide() end end
    end
    -- Font replacers can load after the panel: measure again whenever it is shown.
    if f.HookScript then f:HookScript("OnShow", function() V.last = nil end) end
    V.ui = ui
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

function V.badge(profile, why, count)
    if why == "default" then return "Count unknown" end
    if why == "inferred" then return "Trash (count unknown)" end
    local s
    if profile.kind == "boss" then s = "Single boss"
    elseif profile.min == 1 and profile.max == 1 then return "Single trash"
    elseif profile.min and profile.max and profile.min == profile.max then
        s = profile.min .. (profile.min == 1 and " mob" or " mobs")
    elseif profile.min and profile.max then
        s = (profile.max >= 99 and profile.min .. "+" or profile.min .. "-" .. profile.max) .. " mobs"
    else s = tostring(profile.label) end
    if why == "auto" and type(count) == "number" and count > 0 then s = s .. " (" .. count .. ")" end
    return s
end

-- One curve per share and colour, built once; false when the client lacks curves.
local coverCurves = {}
local function coverCurve(share, key, r, g, b)
    local byShare = coverCurves[share]
    if not byShare then byShare = {}; coverCurves[share] = byShare end
    if byShare[key] == nil then
        local R = rotation
        local make = R and R.workarounds and R.workarounds.stepCurve
        byShare[key] = make and make(share, r, g, b) or false
    end
    return byShare[key]
end

local function healthColor(c)
    return UnitHealthPercent("player", true, c):GetRGBA()
end

local function paintIcon(ui, white)
    ui.coverIcon:SetVertexColor(healthColor(white))
end

local function paintText(ui, white, sub, panel)
    ui.coverText:SetTextColor(healthColor(white))
    ui.coverSub:SetTextColor(healthColor(sub))
    ui.coverBg:SetVertexColor(healthColor(panel))
end

-- Colours the Survival cover from the client's health percentage; runs on each draw and on every change of your
-- health (Emergency.lua's UNIT_HEALTH). The icon alone shows when the client refuses a hidden colour on text.
function V.paintSurvival()
    local ui, share = V.ui, V.survivalShare
    if not ui or not ui.cover then return end
    if not share then ui.cover:Hide(); return end
    local white = coverCurve(share, "white", 1, 1, 1)
    if not white or not pcall(paintIcon, ui, white) then
        ui.cover:Hide()
        return
    end
    local panel, sub = coverCurve(share, "panel", 0.05, 0.05, 0.06), coverCurve(share, "sub", rgb(C.sub))
    local okText = panel and sub and pcall(paintText, ui, white, sub, panel)
    if not okText then
        ui.coverText:SetTextColor(1, 1, 1, 0)
        ui.coverSub:SetTextColor(1, 1, 1, 0)
        ui.coverBg:SetVertexColor(1, 1, 1, 0)
    end
    V.survivalText = okText and true or false
    ui.cover:Show()
end

local function setGlow(ui, on)
    ui.glowOn = on                                  -- for the change check, which runs on every refresh
    ui.glow:SetShown(on)
    ui.glowHolder:SetShown(on)
    local style = type(rotation) == "table" and rotation.glow_style or "proc"
    if on and style ~= ui.glowStyle then
        ui.glowStyle = style
        local c = C.glow[style] or C.glow.proc
        ui.glow:SetVertexColor(c[1], c[2], c[3], 0.9)
        for _, t in ipairs(ui.glowEdge) do t:SetColorTexture(c[1], c[2], c[3], 1) end
    end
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
    -- The glow colour follows the action bars' style, which can change without the state changing.
    local ui = V.ui
    if ui and ui.glowOn and ui.glowStyle ~= (type(rotation) == "table" and rotation.glow_style or "proc") then
        return false
    end
    if not last or st.empty ~= last.empty or st.profile ~= last.profile or st.why ~= last.why
        or st.casting ~= last.casting or st.opening ~= last.opening or st.pair ~= last.pair or st.fury ~= last.fury
        or st.advisor ~= last.advisor or st.budget ~= last.budget or st.lead ~= last.lead
        or st.preview ~= last.preview or st.timers ~= last.timers
        or st.uncertain ~= last.uncertain or st.count ~= last.count or st.groundRank ~= last.groundRank
        or st.groundKey ~= last.groundKey or st.blockedKey ~= last.blockedKey or st.groundHelp ~= last.groundHelp
        or st.left ~= last.left or st.mode ~= last.mode
        or st.compact ~= last.compact or st.rows ~= last.rows or st.width ~= last.width
        or st.aura ~= last.aura or st.aura_running ~= last.aura_running or st.auraSizes ~= last.auraSizes
        or st.seals ~= last.seals or st.eui ~= last.eui
        or st.pick ~= last.pick or (st.lost and true) ~= (last.lost and true) or st.spells ~= last.spells
        or st.new ~= last.new or st.when ~= last.when or st.talent ~= last.talent
        or st.because ~= last.because or st.taunt ~= last.taunt or st.rebuff ~= last.rebuff
        or st.survival ~= last.survival then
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

-- A render finishes before the next begins. Reuse the priority cells when the count changes.
local ROWS, NOTES, CELLS, TIMERS, ORDER, EMPTY = {}, {}, {}, {}, {}, {}
local sortPrep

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

local function showAction(st, ui)
    local profile, when, spells = st.profile, st.when or EMPTY, st.spells or EMPTY
    local badge = V.badge(profile, st.why, st.count)
    if st.uncertain then badge = st.count == 1 and "1 seen (count uncertain)" or badge .. "?" end
    ui.badgeText:SetText(badge)
    -- A boss profile names its boss in the header, so several boss lists can be told apart.
    ui.header:SetText(profile.kind == "boss" and not profile.generic and profile.label and tostring(profile.label):upper() or V.HEADER)
    -- A guessed pull size is dimmer.
    ui.badgeText:SetTextColor(rgb(st.why == "default" and C.badgeGuess or C.badgeText))
    ui.badge:Show()
    ui.icon:SetDesaturated(false)
    V.action = nil                                          -- the ability the icon recommends, for RotationCues.lua
    if st.casting then
        ui.icon:SetTexture(iconOf(idOf(spells, st.casting)))
        setGlow(ui, false)
        ui.name:SetText(st.casting)
        ui.sub:SetText("Casting")
    elseif st.fury then
        V.action = "Righteous Fury"
        ui.icon:SetTexture(iconOf("Righteous Fury"))
        setGlow(ui, true)
        ui.name:SetText("Righteous Fury")
        ui.sub:SetText((st.fury == "pull" and "Missing since the pull began" or "Before the pull")
            .. (st.pick and (", then " .. st.pick) or ""))
    elseif st.opening then
        V.action = st.pick
        ui.icon:SetTexture(iconOf(st.pick and idOf(spells, st.pick) or ATTACK_ID))
        setGlow(ui, st.pick ~= nil)
        ui.name:SetText(st.pick or "Wait")
        ui.sub:SetText(st.opening)
    elseif st.buffs and #st.buffs > 0 then
        V.action = st.buffs[1]
        ui.icon:SetTexture(iconOf(st.buffs[1]))
        setGlow(ui, false)
        -- One buff on the name line (two would not fit beside the icon); the rest on the line below.
        ui.name:SetText(st.buffs[1])
        ui.sub:SetText("Before the pull" .. (#st.buffs > 1
            and (", then " .. table.concat(st.buffs, ", ", 2)) or ""))
    elseif st.lost then
        ui.icon:SetTexture(QUESTION)
        ui.icon:SetDesaturated(true)
        setGlow(ui, false)
        ui.name:SetText("Casts hidden in combat")
        ui.sub:SetText("Follow the list below")
    elseif st.pick then
        V.action = st.pick
        ui.icon:SetTexture(iconOf(idOf(spells, st.pick)))
        setGlow(ui, true)
        ui.name:SetText(st.pick .. (st.pick == "Consecration" and st.groundRank and " (Rank " .. st.groundRank .. ")" or ""))
        ui.sub:SetText((st.left and "~" .. st.left .. "s left  " or "") .. (st.mode or when[st.pick] or ""))
    else
        ui.icon:SetTexture(iconOf(ATTACK_ID))
        setGlow(ui, false)
        ui.name:SetText("Melee")
        ui.sub:SetText((st.left and "~" .. st.left .. "s left  " or "") .. (st.mode or "Nothing else is ready"))
    end
    local R = rotation
    local share = R and R.LOW_HEALTH
    if st.survival and share and not (st.casting or st.fury or st.opening or st.lost
        or (st.buffs and #st.buffs > 0)) then
        V.survivalShare = share
        ui.coverIcon:SetTexture(iconOf(idOf(spells, st.survival)))
        ui.coverText:SetText(st.survival)
        ui.coverSub:SetText(string.format("Survival   health under %d%%", math.floor(share * 100 + 0.5)))
    else
        V.survivalShare = nil
    end
    if st.pair then
        local rank = st.pair == "Consecration" and st.groundRank
        ui.name:SetText(ui.name:GetText() .. " + " .. st.pair .. (rank and " (Rank " .. rank .. ")" or ""))
    end
end

-- The PC's dungeon tips (pipeline/dungeon_tips.py) as one line per mob: its name, then everything the tips say about
-- it. The player sees a mob and looks up its name, so a mob that is in several lists gets one line. Mobs to open on come
-- first, then the ones Exorcism hits, then the casters, each in the PC's order.
local TIP_LISTS = { { "long", "Crusader + Judgement" }, { "exorcism", "Exorcism" }, { "mana", "caster" } }
local function dungeonMobs(tips, notes)
    local byName = {}
    for _, list in ipairs(TIP_LISTS) do
        for _, name in ipairs(tips[list[1]] or EMPTY) do
            local line = byName[name]
            if line then line[3] = line[3] .. ", " .. list[2]
            else
                if next(byName) == nil then notes[#notes + 1] = { "label", "Mobs in this dungeon" } end
                line = { "mob", name, list[2] }
                byName[name], notes[#notes + 1] = line, line
            end
        end
    end
end

local function fillRows(st, ui, rows, notes)
    local profile, when, spells = st.profile, st.when or EMPTY, st.spells or EMPTY
    -- An enemy on a party member comes first: it is an action. Then why this list is the one shown.
    if st.taunt then notes[#notes + 1] = { "taunt", st.taunt } end
    if st.rebuff then notes[#notes + 1] = { "aura", "Rebuff: " .. st.rebuff } end
    if st.because and not st.compact then notes[#notes + 1] = { "why", st.because } end
    if st.advisor then
        ui.sub:SetText((st.left and "~" .. st.left .. "s left  " or "") .. st.advisor)
        if st.preview then notes[#notes + 1] = { "aura", st.preview } end
        if st.lead then notes[#notes + 1] = { "mana", st.lead } end
        if st.budget and not st.compact then notes[#notes + 1] = { "mana", st.budget } end
    end
    if st.groundHelp then
        ui.sub:SetText(st.groundHelp)
    elseif st.blockedKey then
        ui.sub:SetText(st.groundKey .. "-click Consecration  " .. st.blockedKey .. " is bound elsewhere")
    elseif st.groundKey then
        ui.sub:SetText("Hold " .. st.groundKey .. " for Consecration  " .. (ui.sub:GetText() or ""))
    end
    local timers = TIMERS
    for name in pairs(timers) do timers[name] = nil end
    for name, seconds in (st.timers or ""):gmatch("([^|=]+)=(%d+)") do timers[name] = seconds .. "s" end
    V.priorityCount = math.min(8, #(profile.priority or EMPTY))
    local most = st.rows or 8
    for n, name in ipairs(profile.priority or EMPTY) do
        if n > most then break end
        local cell = CELLS[n]
        if not cell then cell = {}; CELLS[n] = cell end
        cell.n, cell.name, cell.icon = n, name, iconOf(idOf(spells, name))
        cell.cond = timers[name] or (not st.compact and when[name] or "")
        cell.on = (name == st.pick or name == st.pair) and not st.lost
        rows[n] = cell
    end
    -- The aura to switch to, when the PC tables pick one that isn't up. Kept in compact mode: it's an action.
    if st.aura and st.aura ~= st.aura_running then
        notes[#notes + 1] = { "aura", "Aura: " .. short(st.aura)
            .. (st.aura_running and (" (now " .. short(st.aura_running) .. ")") or " (none up)") }
    end
    -- Before a pull, the aura for each pull size when they differ: a change in combat costs a global cooldown.
    if st.auraSizes then notes[#notes + 1] = { "aura", "Aura by pull size: " .. st.auraSizes } end
    -- Before a dungeon pull, the seal to open with for each pull size.
    if st.seals then notes[#notes + 1] = { "aura", "Seal before a pull: " .. st.seals } end
    -- The next planned talent while a point is unspent, out of combat. Kept in compact mode: it's an action.
    if st.talent then notes[#notes + 1] = { "talent", "Talent point: " .. tostring(st.talent) } end
    if st.tips then dungeonMobs(st.tips, notes) end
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
            local heading = hidden > 0 and ("Prep (+" .. hidden .. " more)") or "Prep"
            notes[#notes + 1] = { "label", heading }
            for k = 1, V.prepShown do
                notes[#notes + 1] = { "prep", V.prepLine(prep[order[k]]) }
            end
        end
    end
    -- Compact mode leaves out the conditions (above) and the other notes.
    if not st.compact then
        if profile.reserve_shield then notes[#notes + 1] = { "mana", "Keep enough mana for Holy Shield." } end
        if profile.lower_ranks and #profile.lower_ranks > 0 then
            notes[#notes + 1] = { "mana", "Low mana: use a lower Consecration rank." }
        end
        local new = st.new or EMPTY
        if #new > 0 then
            notes[#notes + 1] = { "new", "New, not ranked yet: "
                .. table.concat(new, ", ", 1, math.min(#new, 3)) .. (#new > 3 and ", ..." or "") }
        end
    end
end

local function placeRows(ui, f, rows, gold)
    placeSeparator(ui.seps[2], f, -31 - ICON - 7)
    local y = -31 - ICON - 13
    for i, data in ipairs(rows) do
        local r = ui.rows[i] or newRow(f, ui.theme.enabled and gold)
        ui.rows[i] = r
        placeRow(r, f, y)
        showRow(r, true)
        r.bar:SetShown(data.on)
        -- Brightness as well as the bar, for colour-blind players.
        if data.on then
            r.name:SetTextColor(rgb(C.nextName))
            r.num:SetTextColor(rgb(gold))
        else
            r.name:SetTextColor(rgb(C.name))
            r.num:SetTextColor(rgb(ui.theme.enabled and gold or C.num))
        end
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
    -- Width: the widest line of each part, at least the player's own width (settings.width) and MIN_W.
    local nameW, condW = 0, 0
    for i = 1, #rows do
        nameW = math.max(nameW, measure(ui.rows[i].name))
        condW = math.max(condW, measure(ui.rows[i].cond))
    end
    local fixed = PAD + 14 + ROW_ICON + 5 + PAD            -- left edge to the name, and the right padding
    local gap = condW > 0 and 6 or 0
    local want = fixed + nameW + gap + condW
    want = math.max(want, PAD + ICON + 8 + math.max(measure(ui.name), measure(ui.sub)) + PAD)
    want = math.max(want, PAD + measure(ui.header) + 16 + measure(ui.badgeText) + 10 + PAD)
    for i, note in ipairs(notes) do
        local n = ui.notes[i] or newNote(f)
        ui.notes[i] = n
        n.text:SetText(note[2])
        n.right:SetText(note[3] or "")
        want = math.max(want, PAD + 10 + measure(n.text) + (note[3] and COLUMN_GAP + measure(n.right) or 0) + PAD)
    end
    local width = math.min(MAX_W, math.max(want, tonumber(st.width) or 0, MIN_W))
    if ui.grip and ui.grip.dragging then width = V.width end   -- the grip owns the width while it's held
    if width ~= V.width then
        holdTopLeft(f)
        width = math.floor(width + 0.5)
        f:SetWidth(width)
        V.width = width
    end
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
    if #notes > 0 then
        y = y - 3
        placeSeparator(ui.seps[3], f, y)
        y = y - 6
    else
        ui.seps[3]:Hide()
    end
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
        n.text:SetPoint("TOPLEFT", f, "TOPLEFT", PAD + 10, y)
        n.text:Show()
        if note[1] == "label" then
            -- A section label: gold (or the accent), no dot.
            n.dot:Hide()
            n.text:SetTextColor(rgb(gold))
        else
            local c = (note[1] == "aura" or note[1] == "mob") and gold or C.notes[note[1]]
            n.dot:SetColorTexture(c[1], c[2], c[3], 1)
            n.dot:ClearAllPoints()
            n.dot:SetPoint("TOPLEFT", f, "TOPLEFT", PAD + 1, y - 4)
            n.dot:Show()
            n.text:SetTextColor(rgb(C.note))
        end
        y = y - math.max(12, textHeight(n.text), note[3] and textHeight(n.right) or 0) - 3
    end
    for i = #notes + 1, #ui.notes do
        ui.notes[i].dot:Hide()
        ui.notes[i].text:Hide()
        ui.notes[i].right:Hide()
    end
    f:SetHeight(-y + PAD - 2)
end

-- st is { empty = true } or { profile, why, count, pick, lost, buffs, spells, new, when, ... } from Rotation.lua.
function V.render(st)
    local ui, f = V.ui, V.frame
    if not ui then return end
    if same(st, V.last) then V.skipped = (V.skipped or 0) + 1; return end
    V.missing = nil                                         -- iconOf sets it again if an icon is still missing
    -- Read each draw, so a font changed in EllesmereUI shows at the next change here.
    local path, flags = euiFont(st.eui)
    if path ~= V.fontPath or (path and flags ~= V.fontFlags) then V.applyFont(path, flags) end
    local gold = panelStyle(ui, st.eui)
    ui.header:SetTextColor(rgb(gold))
    remember(st)
    V.drawn = (V.drawn or 0) + 1
    V.survivalShare, V.action = nil, nil
    if ui.bronze and ui.bronze.header then ui.seps[1]:Hide()
    else placeSeparator(ui.seps[1], f, -24) end
    ui.icon:ClearAllPoints()
    ui.icon:SetPoint("TOPLEFT", f, "TOPLEFT", PAD, -31)
    ui.name:ClearAllPoints()
    ui.name:SetPoint("TOPLEFT", ui.icon, "TOPRIGHT", 8, -3)
    ui.name:SetPoint("TOPRIGHT", f, "TOPRIGHT", -PAD, -34)
    ui.sub:ClearAllPoints()
    ui.sub:SetPoint("TOPLEFT", ui.name, "BOTTOMLEFT", 0, -3)
    ui.sub:SetPoint("TOPRIGHT", ui.name, "BOTTOMRIGHT", 0, -3)
    local rows, notes = ROWS, NOTES
    for i = #rows, 1, -1 do rows[i] = nil end
    for i = #notes, 1, -1 do notes[i] = nil end
    V.prepCount, V.prepShown, V.priorityCount = 0, 0, 0

    if st.empty then
        ui.badgeText:SetText("")
        ui.badge:Hide()
        ui.icon:SetTexture(QUESTION)
        ui.icon:SetDesaturated(true)
        setGlow(ui, false)
        ui.name:SetText("No rotation data installed")
        ui.sub:SetText("Rebuild the rotation on your PC, then /reload.")
    else
        showAction(st, ui)
        fillRows(st, ui, rows, notes)
    end
    local y = placeRows(ui, f, rows, gold)
    fitWidth(ui, f, rows, notes, st)
    placeNotes(ui, f, notes, gold, y)
    if V.missing then
        V.retries = (V.retries or 0) + 1
        if V.retries >= RETRIES then V.missing = nil end      -- stop until the spellbook changes
    else
        V.retries = 0
    end
    V.state = { badge = ui.badgeText:GetText(), name = ui.name:GetText(), sub = ui.sub:GetText(),
        glow = ui.glow:IsShown(), rows = rows, notes = notes, survival = V.survivalShare and st.survival or nil }
    V.paintSurvival()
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
