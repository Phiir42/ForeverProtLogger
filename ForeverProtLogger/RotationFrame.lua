-- Draws the rotation panel. Rotation.lua owns the frame (position, drag, lock, scale, refresh timer) and
-- decides what to suggest. Its plain text lines come back if attach or render raises.
-- Fonts are GameFont* objects so font replacers such as EllesmereUI's apply.
local V = {}
FPLRotationView = V

local W, PAD, ICON, ROW, ROW_ICON = 260, 8, 40, 18, 16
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
    notes = { mana = { 0.56, 0.72, 1 }, new = { 1, 0.75, 0.25 } },    -- the dot before each note
}
local function rgb(c) return c[1], c[2], c[3] end
local function rgba(c) return c[1], c[2], c[3], c[4] or 1 end
local COND_WIDTH = 120                             -- the most a row's condition takes; the name gets the rest
V.HEADER = "ROTATION"
local QUESTION = "Interface\\Icons\\INV_Misc_QuestionMark"
local ATTACK_ID = 6603

local function secret(v) return issecretvalue ~= nil and issecretvalue(v) end

-- Icons are cached until the spellbook changes. The question mark isn't cached: V.missing makes the next
-- refreshes draw again (a few times) so an icon the client hadn't loaded yet appears.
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

local function text(parent, font, layer)
    local fs = parent:CreateFontString(nil, layer or "OVERLAY", font)
    fs:SetJustifyH("LEFT")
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

-- One line of the priority list: highlight bar, number, icon, name, condition.
local function newRow(f)
    local r = {}
    r.bar = f:CreateTexture(nil, "BACKGROUND", nil, 1)
    r.bar:SetColorTexture(rgba(C.nextBar))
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
    r.cond:SetWordWrap(false)                 -- cut with "..." past COND_WIDTH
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
    -- The condition sits at the right edge; the name fills the space up to it and is cut with "..." when long.
    r.cond:ClearAllPoints()
    r.cond:SetPoint("RIGHT", r.bar, "RIGHT", -(PAD - 3), 0)   -- the bar's centre is the row's, like the icon's
    r.name:ClearAllPoints()
    r.name:SetPoint("LEFT", r.icon, "RIGHT", 5, 0)
    r.name:SetPoint("RIGHT", r.cond, "LEFT", -6, 0)
end

-- The condition's width: its text's, up to COND_WIDTH (0 when there is none, so the name gets the row).
local function fitCondition(r, s)
    r.cond:SetText(s)
    local w = s ~= "" and r.cond:GetStringWidth() or 0
    w = (type(w) == "number" and not secret(w)) and w or COND_WIDTH
    r.cond:SetWidth(math.min(math.ceil(w) + 1, COND_WIDTH))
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
    n.text:SetWidth(W - 2 * PAD - 10)
    return n
end

-- Draws the panel on Rotation.lua's frame and hides its plain text.
function V.attach(frame, legacy)
    V.frame, V.legacy, V.last = frame, legacy, nil
    local f = frame
    local ui = { rows = {}, notes = {}, seps = {} }
    V.ui = ui            -- set first, so detach can hide whatever was made if a later call raises
    f:SetWidth(W)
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
    ui.name = text(f, "GameFontHighlightLarge")
    ui.name:SetWordWrap(false)
    ui.sub = text(f, "GameFontHighlightSmall")
    ui.sub:SetTextColor(rgb(C.sub))
    ui.sub:SetWordWrap(false)
    ui.seps[2] = separator(f)
    ui.seps[3] = separator(f)

    for _, part in pairs(legacy or {}) do
        if type(part) == "table" and part.Hide then part:Hide()
        elseif type(part) == "table" then for _, fs in ipairs(part) do fs:Hide() end end
    end
    V.ui = ui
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

-- The badge's short pull size: "1 mob", "2-4 mobs", "5+ mobs" or "Boss", with "?" while it is a guess.
function V.badge(profile, why)
    local s
    if profile.kind == "boss" then s = "Boss"
    elseif profile.min and profile.max and profile.min == profile.max then
        s = profile.min .. (profile.min == 1 and " mob" or " mobs")
    elseif profile.min and profile.max then
        s = (profile.max >= 99 and profile.min .. "+" or profile.min .. "-" .. profile.max) .. " mobs"
    else s = tostring(profile.label) end
    if why == "default" then s = s .. "?" end
    return s
end

local function setGlow(ui, on)
    ui.glow:SetShown(on)
    ui.glowHolder:SetShown(on)
    local style = type(FPLRotation) == "table" and FPLRotation.glow_style or "proc"
    if on and style ~= ui.glowStyle then
        ui.glowStyle = style
        local c = C.glow[style] or C.glow.proc
        ui.glow:SetVertexColor(c[1], c[2], c[3], 0.9)
        for _, t in ipairs(ui.glowEdge) do t:SetColorTexture(c[1], c[2], c[3], 1) end
    end
end

-- Rotation.lua refreshes every 0.1 s in a pull and most refreshes change nothing, so render skips a state
-- that matches the last one. profile, spells and new are compared by identity: Rotation.lua rebuilds them
-- when their contents change. No allocation here.
local function same(st, last)
    if V.missing then return false end
    -- The glow colour follows the action bars' style, which can change without the state changing.
    if V.ui and V.ui.glow and V.ui.glow:IsShown() and V.ui.glowStyle ~= (type(FPLRotation) == "table" and FPLRotation.glow_style or "proc") then
        return false
    end
    if not last or st.empty ~= last.empty or st.profile ~= last.profile or st.why ~= last.why
        or st.compact ~= last.compact or st.rows ~= last.rows
        or st.pick ~= last.pick or (st.lost and true) ~= (last.lost and true) or st.spells ~= last.spells
        or st.new ~= last.new or st.when ~= last.when then
        return false
    end
    local a, b = st.buffs, last.buffs
    local na, nb = a and #a or 0, b and #b or 0
    if na ~= nb then return false end
    for i = 1, na do if a[i] ~= b[i] then return false end end
    return true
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
    V.last = last
end

-- st is { empty = true } or { profile, why, pick, lost, buffs, spells, new, when } from Rotation.lua.
function V.render(st)
    local ui, f = V.ui, V.frame
    if not ui then return end
    if same(st, V.last) then V.skipped = (V.skipped or 0) + 1; return end
    V.missing = nil                                         -- iconOf sets it again if an icon is still missing
    remember(st)
    V.drawn = (V.drawn or 0) + 1
    local y
    placeSeparator(ui.seps[1], f, -24)
    ui.icon:ClearAllPoints()
    ui.icon:SetPoint("TOPLEFT", f, "TOPLEFT", PAD, -31)
    ui.name:ClearAllPoints()
    ui.name:SetPoint("TOPLEFT", ui.icon, "TOPRIGHT", 8, -3)
    ui.name:SetPoint("TOPRIGHT", f, "TOPRIGHT", -PAD, -34)
    ui.sub:ClearAllPoints()
    ui.sub:SetPoint("TOPLEFT", ui.name, "BOTTOMLEFT", 0, -3)
    ui.sub:SetPoint("TOPRIGHT", ui.name, "BOTTOMRIGHT", 0, -3)
    local rows, notes = {}, {}

    if st.empty then
        ui.badgeText:SetText("")
        ui.badge:Hide()
        ui.icon:SetTexture(QUESTION)
        ui.icon:SetDesaturated(true)
        setGlow(ui, false)
        ui.name:SetText("No rotation data installed")
        ui.sub:SetText("Rebuild the rotation on your PC, then /reload.")
    else
        local profile, when, spells = st.profile, st.when or {}, st.spells or {}
        ui.badgeText:SetText(V.badge(profile, st.why))
        -- A boss profile names its boss in the header, so several boss lists can be told apart.
        ui.header:SetText(profile.kind == "boss" and profile.label and tostring(profile.label):upper() or V.HEADER)
        -- A guessed pull size is dimmer.
        ui.badgeText:SetTextColor(rgb(st.why == "default" and C.badgeGuess or C.badgeText))
        ui.badge:Show()
        ui.icon:SetDesaturated(false)
        local function idOf(name)
            local rule = spells[name]
            return rule and rule.spell_id or name
        end
        if st.buffs and #st.buffs > 0 then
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
            ui.icon:SetTexture(iconOf(idOf(st.pick)))
            setGlow(ui, true)
            ui.name:SetText(st.pick)
            ui.sub:SetText(when[st.pick] or "")
        else
            ui.icon:SetTexture(iconOf(ATTACK_ID))
            setGlow(ui, false)
            ui.name:SetText("Melee")
            ui.sub:SetText("Nothing else is ready")
        end
        local most = st.rows or 8
        for n, name in ipairs(profile.priority or {}) do
            if n > most then break end
            rows[#rows + 1] = { n = n, name = name, icon = iconOf(idOf(name)),
                cond = not st.compact and when[name] or "", on = name == st.pick and not st.lost }
        end
        -- Compact mode leaves out the conditions (above) and the notes.
        if not st.compact then
            if profile.reserve_shield then notes[#notes + 1] = { "mana", "Keep enough mana for Holy Shield." } end
            if profile.lower_ranks and #profile.lower_ranks > 0 then
                notes[#notes + 1] = { "mana", "Low mana: use a lower Consecration rank." }
            end
            local new = st.new or {}
            if #new > 0 then
                notes[#notes + 1] = { "new", "New, not ranked yet: "
                    .. table.concat(new, ", ", 1, math.min(#new, 3)) .. (#new > 3 and ", ..." or "") }
            end
        end
    end

    placeSeparator(ui.seps[2], f, -31 - ICON - 7)
    y = -31 - ICON - 13
    for i, data in ipairs(rows) do
        local r = ui.rows[i] or newRow(f)
        ui.rows[i] = r
        placeRow(r, f, y)
        showRow(r, true)
        r.bar:SetShown(data.on)
        -- Brightness as well as the green bar, for colour-blind players.
        if data.on then
            r.name:SetTextColor(rgb(C.nextName))
            r.num:SetTextColor(rgb(C.gold))
        else
            r.name:SetTextColor(rgb(C.name))
            r.num:SetTextColor(rgb(C.num))
        end
        r.num:SetText(data.n .. ".")
        r.icon:SetTexture(data.icon)
        r.name:SetText(data.name)
        fitCondition(r, data.cond)
        y = y - ROW
    end
    for i = #rows + 1, #ui.rows do showRow(ui.rows[i], false) end

    if #notes > 0 then
        y = y - 3
        placeSeparator(ui.seps[3], f, y)
        y = y - 6
    else
        ui.seps[3]:Hide()
    end
    for i, note in ipairs(notes) do
        local n = ui.notes[i] or newNote(f)
        ui.notes[i] = n
        local c = C.notes[note[1]]
        n.dot:SetColorTexture(c[1], c[2], c[3], 1)
        n.dot:ClearAllPoints()
        n.dot:SetPoint("TOPLEFT", f, "TOPLEFT", PAD + 1, y - 4)
        n.text:ClearAllPoints()
        n.text:SetPoint("TOPLEFT", f, "TOPLEFT", PAD + 10, y)
        n.text:SetText(note[2])
        n.dot:Show(); n.text:Show()
        local h = n.text:GetStringHeight()
        h = (type(h) == "number" and not secret(h) and h > 0) and h or 12
        y = y - math.max(12, h) - 3
    end
    for i = #notes + 1, #ui.notes do ui.notes[i].dot:Hide(); ui.notes[i].text:Hide() end
    f:SetHeight(-y + PAD - 2)
    if V.missing then
        V.retries = (V.retries or 0) + 1
        if V.retries >= RETRIES then V.missing = nil end      -- stop until the spellbook changes
    else
        V.retries = 0
    end
    V.state = { badge = ui.badgeText:GetText(), name = ui.name:GetText(), sub = ui.sub:GetText(),
        glow = ui.glow:IsShown(), rows = rows, notes = notes }
end

-- A new rank can bring a new icon.
local events = CreateFrame("Frame")
events:RegisterEvent("SPELLS_CHANGED")
events:SetScript("OnEvent", function()
    V.icons = {}
    V.last, V.missing, V.retries = nil, nil, nil
end)
