-- The parts the addon's pages and the combat panel share: colours, text, icons, windows, tabs, buttons and lists, in the
-- style of the Forever client's bronze panels. Pages are created when they are first opened, and nothing here runs on
-- a timer. UIGlyphs.lua adds the section symbols and UIGlow.lua the coloured highlights.
local _, ns = ...
local UI = {}
ns.ui = UI

local MUTED = { 0.73, 0.72, 0.71 }
local DARK = { 0.06, 0.05, 0.05, 0.85 }
local C = {
    panel = { 0.075, 0.071, 0.063, 0.97 }, bar = { 0.129, 0.106, 0.082, 1 }, barTop = { 0.216, 0.169, 0.129, 1 },
    dark = { 0.047, 0.035, 0.027, 1 }, edge = { 0.671, 0.514, 0.365, 1 }, inner = { 0.451, 0.349, 0.247, 1 },
    line = { 1, 1, 1, 0.10 }, rule = { 0.44, 0.32, 0.22, 0.58 }, foot = { 0.129, 0.106, 0.086, 1 },
    gold = { 0.863, 0.667, 0.486, 1 }, title = { 1, 1, 1, 1 }, text = { 0.96, 0.96, 0.95, 1 },
    muted = { 0.714, 0.686, 0.651, 1 }, ok = { 0.514, 0.863, 0.710, 1 }, todo = { 1, 0.773, 0.459, 1 },
    bad = { 1, 0.576, 0.518, 1 }, blue = { 0.588, 0.773, 1, 1 }, item = { 0.529, 0.749, 0.992, 1 },
    button = { 0.188, 0.137, 0.098, 1 }, buttonTop = { 0.263, 0.192, 0.137, 1 }, buttonText = { 0.949, 0.831, 0.698, 1 },
}
UI.C = C
UI.PAD = 18                     -- the pages' left and right margin
local HEADER, BORDER = 60, 4
local MAX_SHARE = 0.86          -- of the screen's height; a longer page scrolls
local QUESTION = "Interface\\Icons\\INV_Misc_QuestionMark"
local WHITE = "Interface\\Buttons\\WHITE8X8"

local function rgba(c) return c[1], c[2], c[3], c[4] or 1 end
local function secret(v) return issecretvalue ~= nil and issecretvalue(v) end

-- Whether v is a value of this Lua type that the client lets the addon read.
function UI.plain(v, kind)
    return not secret(v) and type(v) == kind
end

local DB
if ns.core and ns.core.onDB then ns.core.onDB(function(db) DB = db end) end
local function savedPlaces()
    if type(DB) ~= "table" or type(DB.settings) ~= "table" then return nil end
    if type(DB.settings.windows) ~= "table" then DB.settings.windows = {} end
    return DB.settings.windows
end

-- Text ----------------------------------------------------------------------------------------------------

-- Every font string takes the face of the game's font object, which font replacers change, at its role's size.
local ROLES = { title = 21, head = 15, label = 10.5, body = 12.5, small = 11, number = 13 }
local strings = {}

local function rotationSettings()
    local R = ns.rotation and ns.rotation.R
    return R and R.savedSettings and R.savedSettings() or {}
end

-- EllesmereUI while its style is switched on in the panel's settings, else nil.
function UI.elles()
    local e = EllesmereUI
    return rotationSettings().eui == true and type(e) == "table" and e or nil
end

local function face()
    local e = UI.elles()
    if e and type(e.GetFontPath) == "function" then
        local ok, path = pcall(e.GetFontPath)
        if ok and UI.plain(path, "string") then
            local flags = ""
            if type(e.GetFontOutlineFlag) == "function" then
                local okF, f = pcall(e.GetFontOutlineFlag)
                if okF and UI.plain(f, "string") then flags = f end
            end
            return path, flags
        end
    end
    local path = GameFontNormal and GameFontNormal:GetFont()
    return UI.plain(path, "string") and path or "Fonts\\FRIZQT__.TTF", ""
end

local function dress(fs)
    -- The options window uses EllesmereUI's own face, even with a different combat font.
    if not (UI.optionsFace and fs:SetFont(UI.optionsFace, fs.size, "")) then
        fs:SetFont(UI.face, fs.size, UI.flags)
    end
    fs:SetShadowOffset(1, -1)
    fs:SetShadowColor(0, 0, 0, 0.8)
end

function UI.optionsText(fs, size)
    fs.size = size
    dress(fs)
    return fs
end

-- Reads the font again and applies it to every string when it changed. Runs when a page opens and when the
-- EllesmereUI style is switched.
function UI.restyle()
    local path, flags = face()
    local e = UI.elles()
    local options = e and UI.plain(e.EXPRESSWAY, "string") and e.EXPRESSWAY or nil
    if path == UI.face and flags == UI.flags and options == UI.optionsFace then return end
    UI.optionsFace = options
    UI.face, UI.flags = path, flags
    for _, fs in ipairs(strings) do dress(fs) end
end

local PAGE_SIZE = { body = 14, small = 12.5, label = 12, head = 16, title = 22 }
function UI.text(parent, role, color, compact)
    if not UI.face then UI.restyle() end
    local fs = parent:CreateFontString(nil, "OVERLAY", "GameFontHighlight")
    fs.size = (not compact and PAGE_SIZE[role]) or ROLES[role] or ROLES.body
    fs:SetJustifyH("LEFT")
    dress(fs)
    fs:SetTextColor(rgba(color or (role == "label" and C.gold) or (role == "small" and C.muted)
        or ((role == "title" or role == "head") and C.title) or C.text))
    strings[#strings + 1] = fs
    return fs
end

-- The height of a wrapped text at this width.
function UI.textHeight(fs, width)
    fs:SetWidth(width)
    local h = fs:GetStringHeight()
    return UI.plain(h, "number") and math.ceil(h) or 0
end

-- Surfaces ------------------------------------------------------------------------------------------------

function UI.fill(parent, layer, color, sublevel)
    local t = parent:CreateTexture(nil, layer, nil, sublevel)
    t:SetColorTexture(rgba(color))
    return t
end

-- A vertical gradient, or the lower colour alone where the client refuses one.
function UI.gradient(t, bottom, top, way)
    t:SetColorTexture(1, 1, 1, 1)
    local ok = type(CreateColor) == "function"
        and pcall(t.SetGradient, t, way or "VERTICAL", CreateColor(rgba(bottom)), CreateColor(rgba(top)))
    if not ok then t:SetColorTexture(rgba(bottom)) end
    return t
end

-- Four lines `width` thick along the inside of a frame, `inset` pixels from its edge.
function UI.edges(f, inset, width, color, layer)
    local out = {}
    for _, e in ipairs({ { "TOPLEFT", "TOPRIGHT", true }, { "BOTTOMLEFT", "BOTTOMRIGHT", true },
        { "TOPLEFT", "BOTTOMLEFT" }, { "TOPRIGHT", "BOTTOMRIGHT" } }) do
        local t = UI.fill(f, layer or "BORDER", color)
        for i = 1, 2 do
            t:SetPoint(e[i], f, e[i], e[i]:find("LEFT") and inset or -inset, e[i]:find("TOP") and -inset or inset)
        end
        if e[3] then t:SetHeight(width) else t:SetWidth(width) end
        out[#out + 1] = t
    end
    return out
end

-- Buttons -------------------------------------------------------------------------------------------------

local function setEnabled(b, on)
    b.off = not on
    b:EnableMouse(on and true or false)
    b:SetAlpha(on and 1 or 0.45)
end

function UI.button(parent, text, fn)
    local b = CreateFrame("Button", nil, parent)
    b.fill = b:CreateTexture(nil, "BACKGROUND")
    b.fill:SetAllPoints(b)
    b.fill:SetColorTexture(rgba(DARK))
    UI.edges(b, 0, 1, C.inner)
    b.over = UI.fill(b, "HIGHLIGHT", { 1, 0.85, 0.6, 0.10 })
    b.over:SetAllPoints(b)
    b.text = UI.text(b, "body", C.buttonText)
    b.text:SetPoint("CENTER", b, "CENTER")
    b.SetText = function(self, s)
        self.text:SetText(s)
        self:SetSize(math.max(64, math.ceil(self.text:GetStringWidth()) + 26), 26)
    end
    b.SetEnabled = setEnabled
    b:SetText(text or "")
    if fn then b:SetScript("OnClick", fn) end
    return b
end

-- Gold text that acts as a button.
function UI.link(parent, text, fn)
    local b = CreateFrame("Button", nil, parent)
    b.text = UI.text(b, "small", C.gold)
    b.text:SetPoint("LEFT", b, "LEFT")
    b.SetText = function(self, s)
        self.text:SetText(s)
        self:SetSize(math.ceil(self.text:GetStringWidth()) + 2, 16)
    end
    b.SetEnabled = setEnabled
    b:SetText(text or "")
    b:SetScript("OnEnter", function(self) self.text:SetTextColor(rgba(C.title)) end)
    b:SetScript("OnLeave", function(self) self.text:SetTextColor(rgba(C.gold)) end)
    if fn then b:SetScript("OnClick", fn) end
    return b
end

-- Icons ---------------------------------------------------------------------------------------------------

local function spellID(spell)
    if type(spell) ~= "string" then return spell end
    local R = ns.rotation and ns.rotation.R
    local entry = R and ((R.book and R.book[spell]) or (R.d and R.d.spells and R.d.spells[spell]))
    return entry and entry.spell_id or nil
end

local function firstTexture(value, ...)
    for i = 1, select("#", ...) do
        local fn = select(i, ...)
        if value ~= nil and type(fn) == "function" then
            local ok, t = pcall(fn, value)
            if ok and not secret(t) and t ~= nil then return t end
        end
    end
end

function UI.spellTexture(spell)
    return firstTexture(spellID(spell) or spell, C_Spell and C_Spell.GetSpellTexture, GetSpellTexture)
end

function UI.itemTexture(item)
    return firstTexture(item, C_Item and C_Item.GetItemIconByID)
end

local function showTip(self)
    if not (self.tip or self.spell or self.item) or not GameTooltip then return end
    GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
    if self.tip then self.tip(GameTooltip, self)
    elseif self.spell then
        local id = spellID(self.spell)
        if type(id) == "number" then GameTooltip:SetSpellByID(id) else GameTooltip:SetText(tostring(self.spell)) end
    elseif type(self.item) == "number" then GameTooltip:SetItemByID(self.item)
    else GameTooltip:SetHyperlink(self.item) end
    GameTooltip:Show()
end

local function hideTip() if GameTooltip then GameTooltip:Hide() end end

local iconMethods = {}
function iconMethods.SetTexture(i, t)
    i.missing = t == nil                       -- an icon the client had not loaded; a later Set reads it again
    if t == nil then t = QUESTION end
    if t ~= i.shown then i.shown = t; i.art:SetTexture(t) end
end
function iconMethods.SetSpell(i, spell)
    if i.spell == spell and not i.missing then return end
    i.spell, i.item = spell, nil
    i:SetTexture(UI.spellTexture(spell))
end
function iconMethods.SetItem(i, item)
    if i.item == item and not i.missing then return end
    i.item, i.spell = item, nil
    i:SetTexture(UI.itemTexture(item))
end
function iconMethods.Tip(i, fn) i.tip = fn end
function iconMethods.Glow(i, kind)
    if not i.glow and kind and UI.glow then i.glow = UI.glow(i) end
    if i.glow then i.glow:Set(kind) end
end

-- A game icon in a dark and bronze frame that reaches 2 pixels outside `size`. A `passive` icon takes no mouse.
function UI.icon(parent, size, passive)
    local i = CreateFrame("Frame", nil, parent)
    i:SetSize(size, size)
    i.rim = UI.fill(i, "BACKGROUND", C.inner, 0)
    i.rim:SetPoint("TOPLEFT", i, "TOPLEFT", -2, 2)
    i.rim:SetPoint("BOTTOMRIGHT", i, "BOTTOMRIGHT", 2, -2)
    i.dark = UI.fill(i, "BACKGROUND", C.dark, 1)
    i.dark:SetPoint("TOPLEFT", i, "TOPLEFT", -1, 1)
    i.dark:SetPoint("BOTTOMRIGHT", i, "BOTTOMRIGHT", 1, -1)
    i.art = i:CreateTexture(nil, "ARTWORK")
    i.art:SetAllPoints(i)
    i.art:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    for name, fn in pairs(iconMethods) do i[name] = fn end
    if not passive then
        i:EnableMouse(true)
        i:SetScript("OnEnter", showTip)
        i:SetScript("OnLeave", hideTip)
    end
    return i
end

-- Windows -------------------------------------------------------------------------------------------------

local windows = {}
UI.windows = windows

local function place(w)
    w:ClearAllPoints()
    local at = savedPlaces()
    at = at and at[w.key]
    if type(at) == "table" and type(at.x) == "number" and type(at.y) == "number" then
        w:SetPoint("TOPLEFT", UIParent, "BOTTOMLEFT", at.x, at.y)
    else
        w:SetPoint("CENTER", UIParent, "CENTER", 0, 30)
    end
end

local function savePlace(w)
    w:StopMovingOrSizing()
    local x, y, at = w:GetLeft(), w:GetTop(), savedPlaces()
    if at and UI.plain(x, "number") and UI.plain(y, "number") then
        at[w.key] = { x = math.floor(x + 0.5), y = math.floor(y + 0.5) }
    end
end

-- The body's height decides the window's, up to a share of the screen; the rest scrolls.
local function layout(w)
    local screen = UIParent:GetHeight()
    local room = (UI.plain(screen, "number") and screen > 0 and screen or 768) * MAX_SHARE
    local top = w.header:GetHeight() + BORDER + (w.hero and w.hero:GetHeight() or 0)
    local around = top + w.footer.height + BORDER
    local h = w.bodyHeight or 200
    w.shownBody = math.max(60, math.min(h, room - around))
    w:SetHeight(around + w.shownBody)
    w.scroll:ClearAllPoints()
    w.scroll:SetPoint("TOPLEFT", w, "TOPLEFT", BORDER, -top)
    w.scroll:SetPoint("BOTTOMRIGHT", w, "BOTTOMRIGHT", -BORDER, w.footer.height + BORDER)
    w.body:SetHeight(h)
    w:ScrollTo(w.offset)
end

local windowMethods = {}
function windowMethods.SetTitle(w, s) w.title:SetText(s) end
function windowMethods.SetCount(w, s) w.count:SetText(s or "") end
function windowMethods.SetBodyHeight(w, h) w.bodyHeight = h; layout(w) end
function windowMethods.SetFooter(w, h)
    w.footer.height = h
    w.footer:SetHeight(math.max(1, h))
    w.footer:SetShown(h > 0)
    layout(w)
end
-- The thumb at the right edge shows only while there is more than fits.
function windowMethods.ScrollTo(w, offset)
    local all, shown = w.bodyHeight or 0, w.shownBody or 0
    local most = math.max(0, all - shown)
    w.offset = math.max(0, math.min(offset or 0, most))
    w.scroll:SetVerticalScroll(w.offset)
    w.thumb:SetShown(most > 0)
    if most > 0 then
        local size = math.max(24, shown * shown / all)
        w.thumb:SetHeight(size)
        w.thumb:ClearAllPoints()
        w.thumb:SetPoint("TOPRIGHT", w.scroll, "TOPRIGHT", -2, -(shown - size) * w.offset / most)
    end
end
-- The centre of the options texture excludes the sidebar and window controls.
-- Keep the square fill four units inside the rim, clear of both sizes of corner cut.
function UI.grain(parent)
    local t = parent:CreateTexture(nil, "BACKGROUND", nil, -5)
    t:SetPoint("TOPLEFT", parent, "TOPLEFT", BORDER, -BORDER)
    t:SetPoint("BOTTOMRIGHT", parent, "BOTTOMRIGHT", -BORDER, BORDER)
    t:SetTexCoord(0.28, 0.80, 0.26, 0.80)
    t:SetAlpha(0.82)
    t:Hide()
    return t
end

function UI.paintGrain(t, e)
    local path = e and UI.plain(e.MEDIA_PATH, "string") and e.MEDIA_PATH .. "backgrounds\\eui-bg-forever-compressed.png"
    t:SetShown(path and t:SetTexture(path) ~= false or false)
end

local function applySkin(w)
    local e = UI.elles()
    if ns.rotationBorder then pcall(ns.rotationBorder, w.skin, w, e) end
    UI.paintGrain(w.grain, e)
    UI.paintGrain(w.header.grain, e)
end

function UI.refreshWindows()
    UI.restyle()
    for _, w in pairs(windows) do
        if w:IsShown() then applySkin(w) end
    end
end

function windowMethods.Open(w, arg)
    UI.restyle()
    applySkin(w)
    if not w:IsShown() then w:ScrollTo(0) end
    w:Show()
    w:Raise()
    if w.OnOpen then w.OnOpen(arg) end
end

-- A movable page: header bar with symbol, title, a count and a close button, then `body` (scrolls when it is too
-- long) and an optional footer. Hidden until Open.
function UI.window(key, o)
    local w = CreateFrame("Frame", "FPLWindow" .. key, UIParent)
    w.key = key
    w:Hide()
    w:SetFrameStrata("HIGH")
    w:SetToplevel(true)
    w:SetClampedToScreen(true)
    w:SetMovable(true)
    w:EnableMouse(true)
    w:SetSize(o.width, o.height or 300)
    for name, fn in pairs(windowMethods) do w[name] = fn end

    -- RotationBorder.lua swaps bg, edge and inner for EllesmereUI's border while that style is on.
    local skin = { bg = UI.fill(w, "BACKGROUND", C.panel, -8) }
    skin.bg:SetAllPoints(w)
    skin.edge = UI.edges(w, 0, 2, C.dark)
    skin.inner = UI.edges(w, 2, 1, C.edge)
    for _, t in ipairs(UI.edges(w, 3, 1, C.inner)) do skin.inner[#skin.inner + 1] = t end
    w.skin = skin
    skin.bg:SetColorTexture(0.11, 0.10, 0.095, 1)
    w.grain = UI.grain(w)

    local header = CreateFrame("Frame", nil, w)
    header:SetPoint("TOPLEFT", w, "TOPLEFT", BORDER, -BORDER)
    header:SetPoint("TOPRIGHT", w, "TOPRIGHT", -BORDER, -BORDER)
    header:SetHeight(o.banner or HEADER)
    header.grain = header:CreateTexture(nil, "BACKGROUND", nil, -3)
    header.grain:SetAllPoints(header)
    header.grain:SetTexCoord(0.28, 0.80, 0.09, 0.204)
    local glow = header:CreateTexture(nil, "BACKGROUND", nil, -1)
    glow:SetPoint("BOTTOMLEFT", header, "BOTTOMLEFT")
    glow:SetPoint("BOTTOMRIGHT", header, "BOTTOMRIGHT")
    glow:SetHeight(32)
    UI.gradient(glow, { 0.25, 0.69, 0.81, 0.24 }, { 0.25, 0.69, 0.81, 0 })
    local rule = UI.fill(header, "BORDER", { 0.4, 0.75, 0.85, 0.48 })
    rule:SetPoint("BOTTOMLEFT", header, "BOTTOMLEFT")
    rule:SetPoint("BOTTOMRIGHT", header, "BOTTOMRIGHT")
    rule:SetHeight(1)
    header:EnableMouse(true)
    header:RegisterForDrag("LeftButton")
    header:SetScript("OnDragStart", function() w:StartMoving() end)
    header:SetScript("OnDragStop", function() savePlace(w) end)
    w.header = header
    local left = UI.PAD - BORDER
    if o.glyph and UI.glyph then
        w.glyph = UI.glyph(header, o.glyph, 26, C.gold)
        w.glyph:SetPoint("LEFT", header, "LEFT", left, 0)
        left = left + 38
    end
    w.title = UI.optionsText(UI.text(header, "title", C.title), o.width < 500 and 20 or 24)
    w.title:SetPoint("LEFT", header, "LEFT", left, 0)
    w.close = CreateFrame("Button", nil, header)
    w.close:SetSize(32, 32)
    UI.edges(w.close, 0, 1, C.inner)
    UI.fill(w.close, "BACKGROUND", DARK):SetAllPoints(w.close)
    w.close:SetPoint("RIGHT", header, "RIGHT", -12, 0)
    if UI.glyph then
        w.close.glyph = UI.glyph(w.close, "close", 13, C.muted)
        w.close.glyph:SetPoint("CENTER", w.close, "CENTER")
        w.close:SetScript("OnEnter", function(self) self.glyph:SetColor(C.title) end)
        w.close:SetScript("OnLeave", function(self) self.glyph:SetColor(C.muted) end)
    end
    w.close:SetScript("OnClick", function() w:Hide() end)
    w.count = UI.text(header, "small")
    w.count:SetPoint("RIGHT", w.close, "LEFT", -6, 0)
    w.count:SetJustifyH("RIGHT")

    w.scroll = CreateFrame("ScrollFrame", nil, w)
    w.body = CreateFrame("Frame", nil, w.scroll)
    w.body:SetSize(o.width - 2 * BORDER, 200)
    w.scroll:SetScrollChild(w.body)
    w.scroll:EnableMouseWheel(true)
    w.scroll:SetScript("OnMouseWheel", function(_, delta) w:ScrollTo((w.offset or 0) - delta * 40) end)
    w.thumb = CreateFrame("Frame", nil, w)
    w.thumb:SetFrameLevel((w.scroll:GetFrameLevel() or 0) + 5)
    w.thumb:SetSize(3, 24)
    UI.fill(w.thumb, "OVERLAY", C.inner):SetAllPoints(w.thumb)

    w.footer = CreateFrame("Frame", nil, w)
    w.footer:SetPoint("BOTTOMLEFT", w, "BOTTOMLEFT", BORDER, BORDER)
    w.footer:SetPoint("BOTTOMRIGHT", w, "BOTTOMRIGHT", -BORDER, BORDER)
    UI.fill(w.footer, "BACKGROUND", { 0.05, 0.04, 0.04, 0.55 }):SetAllPoints(w.footer)
    local line = UI.fill(w.footer, "BORDER", C.inner)
    line:SetPoint("TOPLEFT", w.footer, "TOPLEFT")
    line:SetPoint("TOPRIGHT", w.footer, "TOPRIGHT")
    line:SetHeight(1)
    w:SetTitle(o.title or "")
    w:SetFooter(0)

    place(w)
    if UISpecialFrames then table.insert(UISpecialFrames, "FPLWindow" .. key) end     -- Esc closes it
    windows[key] = w
    return w
end

-- The band under the header -------------------------------------------------------------------------------

-- The client's own loading screens by a piece of the zone's name. A path the client lacks leaves the bronze band.
local SCREENS = { { "blackfathom", "BlackfathomDeeps" }, { "blackrock depths", "BlackrockDepths" },
    { "blackrock spire", "BlackrockSpire" }, { "deadmines", "Deadmines" }, { "dire maul", "DireMaul" },
    { "gnomeregan", "Gnomeregan" }, { "maraudon", "Maraudon" }, { "molten core", "MoltenCore" },
    { "scarlet monastery", "Monastery" }, { "ragefire", "RagefireChasm" }, { "razorfen downs", "RazorfenDowns" },
    { "razorfen kraul", "RazorfenKraul" }, { "scholomance", "Scholomance" }, { "shadowfang", "ShadowfangKeep" },
    { "stockade", "StormwindStockade" }, { "stratholme", "Strathome" }, { "atal'hakkar", "SunkenTemple" },
    { "uldaman", "Uldaman" }, { "wailing caverns", "WailingCaverns" }, { "zul'farrak", "ZulFarrak" },
    { "zul'gurub", "ZulGurub" } }
local ART_RATIO = 4 / 3         -- a loading screen fills a 4:3 screen from a square texture

-- Forever has loading screens with a numeric file ID but no usable path.
local FOREVER = {
    ["hall of thanes"] = 7963781, ["ruins of lordaeron"] = 7963782,
    ["excavation site: wetlands"] = 7963777, ["city of dalaran"] = 7963775, dalaran = 7963775,
}
-- For the remaining dungeons, the installed journal has 2:1 crops of the loading screens.
local JOURNAL = "Aegis_Forever_Instance_Journal"
local CROPS = {
    ["alcaz prison"] = "AlcazPrison", ["blackmaw hold"] = "BlackmawHold", ["drowned city"] = "TheDrownedCity",
    ["krol'dok stronghold"] = "KroldokStronghold", ["shaper's terrace"] = "ShapersTerrace",
}

function UI.screenOf(zone)
    zone = type(zone) == "string" and zone:lower():gsub("^the ", ""):gsub("’", "'") or ""
    if FOREVER[zone] then return FOREVER[zone], 16 / 9 end
    if CROPS[zone] and C_AddOns and C_AddOns.IsAddOnLoaded and C_AddOns.IsAddOnLoaded(JOURNAL) then
        return "Interface\\AddOns\\" .. JOURNAL .. "\\Media\\Dungeons\\" .. CROPS[zone], 2, true
    end
    for _, row in ipairs(SCREENS) do
        if zone:find(row[1], 1, true) then
            return "Interface\\Glues\\LoadingScreens\\LoadScreen" .. row[2]
        end
    end
end

function UI.setZone(h, zone)
    if h.zone == zone then return end
    h.zone = zone
    local path, ratio, loose = UI.screenOf(zone)
    local shown = path and h.art:SetTexture(path) ~= false
    -- Loose addon files need not have a client file ID.
    if shown and not loose and h.art.GetTextureFileID then
        local ok, id = pcall(h.art.GetTextureFileID, h.art)
        if ok and UI.plain(id, "number") and id <= 0 then shown = false end
    end
    if shown then
        -- The full width of the picture and a band around its middle.
        local band = math.min(0.92, (ratio or ART_RATIO) * h:GetHeight() / h.width)
        h.art:SetTexCoord(0, 1, 0.46 - band / 2, 0.46 + band / 2)
    end
    h.art:SetShown(shown and true or false)
    h.artShown = shown and true or false
    if h.sigil then h.sigil:SetShown(not h.artShown) end
end

-- The page's symbol in a double diamond, where there is no picture.
local function sigil(h, glyph, height)
    local s = UI.glyph(h, glyph, 44, { 0.55, 0.42, 0.30, 0.9 })
    s:SetPoint("CENTER", h, "RIGHT", -96, 0)
    for _, r in ipairs({ height / 2 - 1, height / 2 - 6 }) do
        for _, e in ipairs({ { 0, r, r, 0 }, { r, 0, 0, -r }, { 0, -r, -r, 0 }, { -r, 0, 0, r } }) do
            local line = s.CreateLine and s:CreateLine(nil, "ARTWORK")
            if line then
                line:SetColorTexture(1, 1, 1, 1)
                line:SetVertexColor(0.55, 0.42, 0.30, 0.45)
                line:SetThickness(1)
                line:SetStartPoint("CENTER", s, e[1], e[2])
                line:SetEndPoint("CENTER", s, e[3], e[4])
            end
        end
    end
    return s
end

-- `glyph` is drawn at the right until SetZone finds a picture.
function UI.hero(w, height, glyph)
    local h = CreateFrame("Frame", nil, w)
    h.width = w.body:GetWidth()
    h:SetPoint("TOPLEFT", w, "TOPLEFT", BORDER, -BORDER - HEADER)
    h:SetPoint("TOPRIGHT", w, "TOPRIGHT", -BORDER, -BORDER - HEADER)
    h:SetHeight(height)
    h.base = h:CreateTexture(nil, "BACKGROUND", nil, -3)
    h.base:SetAllPoints(h)
    UI.gradient(h.base, { 0.10, 0.09, 0.08, 0.35 }, { 0.22, 0.19, 0.16, 0.30 })
    h.art = h:CreateTexture(nil, "BACKGROUND", nil, -2)
    h.art:SetAllPoints(h)
    h.art:Hide()
    -- Dark at the left, where the text is.
    h.shade = h:CreateTexture(nil, "BACKGROUND", nil, -1)
    h.shade:SetAllPoints(h)
    UI.gradient(h.shade, { 0.06, 0.05, 0.04, 0.94 }, { 0.06, 0.05, 0.04, 0.25 }, "HORIZONTAL")
    local line = UI.fill(h, "BORDER", C.rule)
    line:SetPoint("BOTTOMLEFT", h, "BOTTOMLEFT")
    line:SetPoint("BOTTOMRIGHT", h, "BOTTOMRIGHT")
    line:SetHeight(1)
    local left = UI.PAD - BORDER
    h.title = UI.text(h, "title")
    h.title:SetPoint("LEFT", h, "LEFT", left, 0)
    h.label = UI.text(h, "label")
    h.label:SetPoint("BOTTOMLEFT", h.title, "TOPLEFT", 0, 5)
    h.sub = UI.text(h, "small")
    h.sub:SetPoint("TOPLEFT", h.title, "BOTTOMLEFT", 0, -5)
    h.right = UI.text(h, "body")
    h.right:SetPoint("RIGHT", h, "RIGHT", -left, 0)
    h.right:SetJustifyH("RIGHT")
    h.SetZone = UI.setZone
    if glyph and UI.glyph then h.sigil = sigil(h, glyph, height) end
    w.hero = h
    layout(w)
    return h
end

-- Headings, tabs and controls -----------------------------------------------------------------------------

function UI.section(parent, glyph, text)
    local s = CreateFrame("Frame", nil, parent)
    s:SetHeight(28)
    local left = 0
    if glyph and UI.glyph then
        s.glyph = UI.glyph(s, glyph, 16, MUTED)
        s.glyph:SetPoint("LEFT", s, "LEFT", 0, 2)
        left = 23
    end
    s.text = UI.optionsText(UI.text(s, "body", MUTED), 13)
    s.text:SetPoint("LEFT", s, "LEFT", left, 2)
    s.SetText = function(self, label) self.text:SetText((label:upper())) end
    s:SetText(text or "")
    local rule = UI.fill(s, "BORDER", C.line)
    rule:SetPoint("BOTTOMLEFT", s, "BOTTOMLEFT")
    rule:SetPoint("BOTTOMRIGHT", s, "BOTTOMRIGHT")
    rule:SetHeight(1)
    s.SetLink = function(self, label, fn)
        if not self.link then
            self.link = UI.link(self, "")
            self.link:SetPoint("RIGHT", self, "RIGHT", 0, 2)
        end
        self.link:SetText(label or "")
        self.link:SetScript("OnClick", fn)
        self.link:SetShown(label ~= nil)
    end
    return s
end

local function selectTab(t, i)
    t.selected = i
    for k, b in ipairs(t.tabs) do
        b.under:SetShown(k == i)
        b.text:SetTextColor(rgba(k == i and C.title or C.muted))
    end
end

function UI.tabs(parent, labels, onPick)
    local t = CreateFrame("Frame", nil, parent)
    t:SetHeight(30)
    t.tabs, t.Select = {}, selectTab
    local x = 0
    for i, label in ipairs(labels) do
        local b = CreateFrame("Button", nil, t)
        b.text = UI.text(b, "body")
        b.text:SetPoint("CENTER", b, "CENTER")
        b.text:SetText(label)
        local width = math.ceil(b.text:GetStringWidth()) + 24
        b:SetSize(width, 30)
        b:SetPoint("LEFT", t, "LEFT", x, 0)
        x = x + width
        b.under = UI.fill(b, "ARTWORK", C.gold)
        b.under:SetPoint("BOTTOMLEFT", b, "BOTTOMLEFT")
        b.under:SetPoint("BOTTOMRIGHT", b, "BOTTOMRIGHT")
        b.under:SetHeight(2)
        b:SetScript("OnClick", function()
            t:Select(i)
            if onPick then onPick(i) end
        end)
        t.tabs[i] = b
    end
    t:SetWidth(math.max(1, x))
    t:Select(1)
    return t
end

function UI.check(parent, text, sub, get, set)
    local c = CreateFrame("Button", nil, parent)
    c:SetHeight(sub and 40 or 26)
    c.box = CreateFrame("Frame", nil, c)
    c.box:SetSize(31, 18)
    c.box:SetPoint("RIGHT", c, "RIGHT", -5, 0)
    UI.fill(c.box, "BACKGROUND", C.dark):SetAllPoints(c.box)
    UI.edges(c.box, 0, 1, C.inner)
    if UI.glyph then
        c.mark = UI.glyph(c.box, "check", 14, C.gold)
        c.mark:SetPoint("RIGHT", c.box, "RIGHT", -2, 0)
        c.offMark = UI.fill(c.box, "ARTWORK", MUTED)
        c.offMark:SetSize(10, 2)
        c.offMark:SetPoint("LEFT", c.box, "LEFT", 4, 0)
    end
    c.text = UI.text(c, "body")
    c.text:SetPoint("LEFT", c, "LEFT", 6, sub and 8 or 0)
    c.text:SetPoint("RIGHT", c.box, "LEFT", -6, sub and 8 or 0)
    c.text:SetWordWrap(false)
    c.text:SetText(text)
    if sub then
        c.sub = UI.text(c, "small")
        c.sub:SetPoint("TOPLEFT", c.text, "BOTTOMLEFT", 0, -3)
        c.sub:SetPoint("TOPRIGHT", c.text, "BOTTOMRIGHT", 0, -3)
        c.sub:SetWordWrap(false)
        c.sub:SetText(sub)
    end
    c.Refresh = function(self)
        self.on = get() and true or false
        if self.mark then self.mark:SetShown(self.on); self.offMark:SetShown(not self.on) end
    end
    c:SetScript("OnClick", function(self)
        set(not self.on)
        self:Refresh()
    end)
    c:Refresh()
    return c
end

-- One list for every drop-down, over a full-screen button that closes it on a click elsewhere.
local popup
local function openMenu(m)
    if not popup then
        popup = CreateFrame("Button", nil, UIParent)
        popup:SetAllPoints(UIParent)
        popup:SetFrameStrata("FULLSCREEN_DIALOG")
        popup:SetScript("OnClick", function(self) self:Hide() end)
        popup.list = CreateFrame("Frame", nil, popup)
        popup.list:EnableMouse(true)
        UI.fill(popup.list, "BACKGROUND", C.panel):SetAllPoints(popup.list)
        UI.edges(popup.list, 0, 1, C.edge)
        popup.rows = {}
        UI.popup = popup
    end
    local items = type(m.items) == "function" and m.items() or m.items
    local width, now = m:GetWidth(), m.get()
    for i, item in ipairs(items) do
        local r = popup.rows[i]
        if not r then
            r = CreateFrame("Button", nil, popup.list)
            r:SetHeight(24)
            r:SetPoint("TOPLEFT", popup.list, "TOPLEFT", 1, -3 - (i - 1) * 24)
            r:SetPoint("TOPRIGHT", popup.list, "TOPRIGHT", -1, -3 - (i - 1) * 24)
            r.text = UI.text(r, "body")
            r.text:SetPoint("LEFT", r, "LEFT", 10, 0)
            UI.fill(r, "HIGHLIGHT", { 1, 0.85, 0.6, 0.12 }):SetAllPoints(r)
            r:SetScript("OnClick", function(self)
                popup:Hide()
                popup.menu.set(self.value)
                popup.menu:Refresh()
            end)
            popup.rows[i] = r
        end
        r.value = item.value
        r.text:SetText(item.text)
        r.text:SetTextColor(rgba(item.value == now and C.title or C.muted))
        width = math.max(width, math.ceil(r.text:GetStringWidth()) + 24)
        r:Show()
    end
    for i = #items + 1, #popup.rows do popup.rows[i]:Hide() end
    popup.menu = m
    popup.list:SetSize(width, #items * 24 + 6)
    popup.list:ClearAllPoints()
    popup.list:SetPoint("TOPLEFT", m, "BOTTOMLEFT", 0, -2)
    popup:Show()
end

-- A drop-down: a button with the current choice. `items` is an array of { value, text } or a function returning one.
function UI.menu(parent, items, get, set)
    local m = UI.button(parent, "")
    m.items, m.get, m.set = items, get, set
    m.text:ClearAllPoints()
    m.text:SetPoint("LEFT", m, "LEFT", 10, 0)
    if UI.glyph then
        m.arrow = UI.glyph(m, "down", 11, C.gold)
        m.arrow:SetPoint("RIGHT", m, "RIGHT", -8, 0)
    end
    m.Refresh = function(self)
        local value, text = self.get(), ""
        for _, item in ipairs(type(self.items) == "function" and self.items() or self.items) do
            if item.value == value then text = item.text end
        end
        self.text:SetText(text)
        self:SetSize(math.max(self.minimum or 90, math.ceil(self.text:GetStringWidth()) + 40), 26)
    end
    m:SetScript("OnClick", openMenu)
    m:SetScript("OnHide", function(self) if popup and popup.menu == self then popup:Hide() end end)
    m:Refresh()
    return m
end

function UI.meter(parent, height)
    local m = CreateFrame("StatusBar", nil, parent)
    m:SetHeight(height or 8)
    m:SetStatusBarTexture(WHITE)
    m:SetMinMaxValues(0, 1)
    m.back = UI.fill(m, "BACKGROUND", C.dark)
    m.back:SetAllPoints(m)
    UI.edges(m, 0, 1, C.line, "OVERLAY")
    m.Set = function(self, share, color)
        self:SetValue(math.max(0, math.min(1, share or 0)))
        self:SetStatusBarColor(rgba(color or C.gold))
    end
    return m
end

local function fillList(l, items, paint)
    local y, rows = 0, l.rows
    for i, item in ipairs(items) do
        local row = rows[i]
        if not row then
            row = l.make(l)
            if i % 2 == 1 then UI.fill(row, "BACKGROUND", { 0.02, 0.02, 0.02, 0.22 }, -7):SetAllPoints(row) end
            rows[i] = row
        end
        row:ClearAllPoints()
        row:SetPoint("TOPLEFT", l, "TOPLEFT", 0, -y)
        row:SetPoint("TOPRIGHT", l, "TOPRIGHT", 0, -y)
        row:Show()
        local h = paint(row, item, i) or row:GetHeight()
        row:SetHeight(h)
        y = y + h + (l.gap or 0)
    end
    for i = #items + 1, #rows do rows[i]:Hide() end
    y = math.max(0, y - (#items > 0 and l.gap or 0))
    l:SetHeight(math.max(1, y))
    return y
end

-- Rows below each other, created once and reused. `make(list)` returns a row, `paint(row, item, i)` its height.
function UI.list(parent, make)
    local l = CreateFrame("Frame", nil, parent)
    l.rows, l.make, l.Fill = {}, make, fillList
    return l
end

-- Navigation ----------------------------------------------------------------------------------------------

local views = {}
UI.views = views

-- `open(arg)` shows the page and returns its window, or nil when it has nothing to show.
function UI.register(name, open) views[name] = open end

-- Opens a page by name. False when there is none, or it can't open. An error is recorded and leaves the others usable.
function UI.open(name, arg)
    local open = views[name]
    if not open then return false end
    local ok, w = pcall(open, arg)
    if not ok then
        if ns.core and ns.core.U and ns.core.U.error then ns.core.U.error("page " .. name, w) end
        return false
    end
    return w ~= nil and w ~= false
end

-- Closes the page when it is open, otherwise opens it.
function UI.toggle(name, arg)
    local w = windows[name]
    if w and w:IsShown() then w:Hide(); return true end
    return UI.open(name, arg)
end
