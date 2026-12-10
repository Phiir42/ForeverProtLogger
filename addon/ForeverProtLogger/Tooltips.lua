-- ForeverProtLogger: tooltip reading and the copy popup.
-- The .toc loads it after the files above it. The module tables, constants and DB come from
-- ForeverProtLogger.lua through the addon's private table (ns.core).
local ADDON_NAME, ns = ...
local C = ns.core
local U, Tip, UI = C.U, C.Tip, C.UI

-- =========================================================================
-- Tooltips
-- =========================================================================
-- C_TooltipInfo first: it returns the tooltip's own lines (confirmed on Forever
-- 2026-12-08 for spells and equipped items).  The hidden GameTooltip is the
-- fallback; on this client another addon adds "ItemID"/"SpellID"/"IconID" lines
-- to it, which are dropped.
--
-- Lines marked v = true are stored but left out of the snapshot hash: they change
-- on their own (durability, sell price, cooldown or time left, the vendor-refund
-- timer) or say nothing about the character (transmog, equipment-manager sets).
Tip.VOLATILE = { "^Durability %d", "^Sell Price", "[Cc]ooldown remaining", "remaining$",
                 "for the next %d", "^Duration:", "for a full refund" }

-- Temporary weapon enchants (oils, stones) show as "<name> (27 min)".  The name is
-- kept in l; the countdown moves to v_left, which the hash ignores.  Patterns come
-- from the client's own format strings when it has them (assumed: not yet seen on
-- Forever), else from the English formats every client uses.
-- A format string such as "%s (%d |4hour:hrs;)" becomes one pattern per grammar
-- choice: "^(.+) %(%d+ hour%)$" and "^(.+) %(%d+ hrs%)$".
function Tip.addFmtPatterns(fmt, list)
    local a, b = fmt:match("|4([^:;]*):([^;]*);")
    if a then
        Tip.addFmtPatterns((fmt:gsub("|4[^;]*;", function() return a end, 1)), list)
        Tip.addFmtPatterns((fmt:gsub("|4[^;]*;", function() return b end, 1)), list)
        return
    end
    local p = fmt:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0")
    p = p:gsub("%%%%s", "(.+)"):gsub("%%%%d", "%%d+")
    list[#list + 1] = "^" .. p .. "$"
end

function Tip.timerPatterns()
    if Tip.timers then return Tip.timers end
    local list = {}
    for _, g in ipairs({ "ITEM_ENCHANT_TIME_LEFT_DAYS", "ITEM_ENCHANT_TIME_LEFT_HOURS",
                         "ITEM_ENCHANT_TIME_LEFT_MIN", "ITEM_ENCHANT_TIME_LEFT_SEC" }) do
        local fmt = _G[g]
        if type(fmt) == "string" and not U.isSecret(fmt) and fmt:find("%s", 1, true) then
            Tip.addFmtPatterns(fmt, list)
        end
    end
    for _, unit in ipairs({ "sec", "min", "hours?", "hrs?", "days?" }) do
        list[#list + 1] = "^(.+) %(%d+ " .. unit .. "%)$"
    end
    Tip.timers = list
    return list
end

-- Marks that need the line order, and the timer split (item tooltips only).
function Tip.finish(lines, kind)
    local item = kind == "inventory" or kind == "bag"
    local header = type(TRANSMOGRIFIED_HEADER) == "string" and U.strip(TRANSMOGRIFIED_HEADER) or nil
    local afterTransmog = false
    for _, ln in ipairs(lines) do
        if afterTransmog then
            ln.v, afterTransmog = true, false                       -- the appearance's name
        elseif ln.l:find("^Transmogrified to:") or (header and header ~= "" and ln.l == header) then
            ln.v = true
            afterTransmog = ln.l:find("^Transmogrified to:%s*$") ~= nil or ln.l == header
        elseif ln.l:find("^Equipment Sets:") then
            ln.v = true
        elseif item and not ln.r and not ln.v then
            for _, pat in ipairs(Tip.timerPatterns()) do
                local name = ln.l:match(pat)
                if name then
                    local s, e = ln.l:find(name, 1, true)
                    ln.v_left = ((ln.l:sub(1, s - 1) .. ln.l:sub(e + 1)):gsub("^%s+", ""):gsub("%s+$", ""))
                    ln.l = name
                    break
                end
            end
        end
    end
    return lines
end

function Tip.isVolatile(l, r)
    for _, pat in ipairs(Tip.VOLATILE) do
        if (l and l:find(pat)) or (r and r:find(pat)) then return true end
    end
    return false
end

function Tip.hex(r, g, b)
    if type(r) ~= "number" or type(g) ~= "number" or type(b) ~= "number" then return nil end
    if U.isSecret(r) or U.isSecret(g) or U.isSecret(b) then return nil end
    local function c(x) return math.max(0, math.min(255, math.floor(x * 255 + 0.5))) end
    return string.format("%02x%02x%02x", c(r), c(g), c(b))
end

function Tip.makeLine(l, r, c)
    l, r = U.text(l), U.text(r)
    if l == "" then l = nil end
    if r == "" then r = nil end
    if not l and not r then return nil end
    if l and r and l:match("^%a+ID$") and r:match("^%d+$") then return nil end   -- injected by another addon
    local line = { l = l or "" }
    if r then line.r = r end
    if c then line.c = c end
    if Tip.isVolatile(l, r) then line.v = true end
    return line
end

function Tip.fromData(data)
    if type(data) ~= "table" or type(data.lines) ~= "table" then return nil end
    local out = {}
    for _, ln in ipairs(data.lines) do
        if type(ln) == "table" then
            local c
            local col = ln.leftColor
            if type(col) == "table" then c = Tip.hex(col.r, col.g, col.b) end   -- leftColor: confirmed on Forever 2026-12-09
            local line = Tip.makeLine(ln.leftText, ln.rightText, c)
            if line then out[#out + 1] = line end
        end
    end
    return out
end

function Tip.scanner()
    if Tip.tip == nil then
        local ok, t = pcall(CreateFrame, "GameTooltip", "FPL_ScanTip", nil, "GameTooltipTemplate")
        Tip.tip = ok and t or false
    end
    return Tip.tip or nil
end

function Tip.scan(method, ...)
    local tip = Tip.scanner()
    if not tip or type(tip[method]) ~= "function" then return nil end
    tip:SetOwner(WorldFrame, "ANCHOR_NONE")
    tip:ClearLines()
    local ok = pcall(tip[method], tip, ...)
    if not ok then tip:Hide(); return nil end
    local out, name, n = {}, tip:GetName(), tip:NumLines()
    if U.isSecret(n) or type(n) ~= "number" then tip:Hide(); return nil end
    for i = 1, n do
        local L, R = _G[name .. "TextLeft" .. i], _G[name .. "TextRight" .. i]
        local lt = L and L:GetText()
        local rt = R and U.truthy(R:IsShown()) and R:GetText()
        local c
        if L and L.GetTextColor then
            local okc, r, g, b = pcall(L.GetTextColor, L)
            if okc then c = Tip.hex(r, g, b) end
        end
        local line = Tip.makeLine(lt, rt, c)
        if line then out[#out + 1] = line end
    end
    tip:Hide()
    return out
end

-- Variants per kind of tooltip, in order of preference.  a = named arguments.
Tip.VARIANTS = {
    spellbook = {
        { label = "C_TooltipInfo.GetSpellBookItem", info = "C_TooltipInfo.GetSpellBookItem",   -- confirmed
          args = function(a) return a.slot, a.bank end },
        { label = "GameTooltip:SetSpellBookItem", method = "SetSpellBookItem",                -- confirmed
          args = function(a) return a.slot, a.bank end },
        { label = "C_TooltipInfo.GetSpellByID", info = "C_TooltipInfo.GetSpellByID",           -- confirmed
          need = "spell_id", args = function(a) return a.spell_id end },
    },
    inventory = {
        { label = "C_TooltipInfo.GetInventoryItem", info = "C_TooltipInfo.GetInventoryItem",   -- confirmed
          args = function(a) return a.unit, a.slot end },
        { label = "GameTooltip:SetInventoryItem", method = "SetInventoryItem",                -- confirmed
          args = function(a) return a.unit, a.slot end },
    },
    bag = {
        { label = "C_TooltipInfo.GetBagItem", info = "C_TooltipInfo.GetBagItem",               -- confirmed 2026-12-09
          args = function(a) return a.bag, a.slot end },
        { label = "GameTooltip:SetBagItem", method = "SetBagItem",                            -- confirmed 2026-12-09
          args = function(a) return a.bag, a.slot end },
        { label = "C_TooltipInfo.GetHyperlink", info = "C_TooltipInfo.GetHyperlink",           -- confirmed 2026-12-09
          need = "link", args = function(a) return a.link end },
        { label = "GameTooltip:SetHyperlink", method = "SetHyperlink",                        -- assumed
          need = "link", args = function(a) return a.link end },
    },
    aura = {
        { label = "C_TooltipInfo.GetUnitBuffByAuraInstanceID", info = "C_TooltipInfo.GetUnitBuffByAuraInstanceID",
          need = "instance", only = "HELPFUL", args = function(a) return a.unit, a.instance, a.filter end },   -- confirmed 2026-12-09
        { label = "C_TooltipInfo.GetUnitDebuffByAuraInstanceID", info = "C_TooltipInfo.GetUnitDebuffByAuraInstanceID",
          need = "instance", only = "HARMFUL", args = function(a) return a.unit, a.instance, a.filter end },  -- assumed
        { label = "C_TooltipInfo.GetUnitAura", info = "C_TooltipInfo.GetUnitAura",                         -- confirmed 2026-12-09
          args = function(a) return a.unit, a.index, a.filter end },
        { label = "GameTooltip:SetUnitAura", method = "SetUnitAura",                                     -- confirmed 2026-12-09
          args = function(a) return a.unit, a.index, a.filter end },
    },
}

-- Returns the lines and the label of the variant that produced them, or nil, "none".
function Tip.get(kind, a)
    for _, v in ipairs(Tip.VARIANTS[kind] or {}) do
        local usable = (not v.need or (not U.isSecret(a[v.need]) and a[v.need] ~= nil))
                       and (not v.only or v.only == a.filter)
        if usable then
            local lines
            if v.info then
                local f = U.resolve(v.info)
                if type(f) == "function" then
                    local ok, data = pcall(f, v.args(a))
                    if ok then lines = Tip.fromData(data) end
                end
            else
                lines = Tip.scan(v.method, v.args(a))
            end
            if lines and #lines > 0 then return Tip.finish(lines, kind), v.label end
        end
    end
    return nil, "none"
end

-- =========================================================================
-- Copy popup: ScrollFrame + multi-line EditBox (from MidnightGatherLogger)
-- =========================================================================
-- CopyToClipboard is restricted, so the user selects all and copies.
-- The popup worked on Forever in 0.1.x (the probe output was copied from it); which
-- of the branches below built it was not recorded, so UI.template keeps it and
-- the probe prints it.
function UI.build()
    local f
    local ok = pcall(function()
        f = CreateFrame("Frame", "FPL_ExportFrame", UIParent, "BasicFrameTemplateWithInset")
    end)
    UI.template = "BasicFrameTemplateWithInset"
    if not ok or not f then
        ok = pcall(function()
            f = CreateFrame("Frame", "FPL_ExportFrame", UIParent, "BackdropTemplate")
        end)
        UI.template = "BackdropTemplate"
        if not ok or not f then f = CreateFrame("Frame", "FPL_ExportFrame", UIParent); UI.template = "plain frame" end
        if f.SetBackdrop then
            pcall(f.SetBackdrop, f, {
                bgFile = "Interface\\DialogFrame\\UI-DialogBox-Background",
                edgeFile = "Interface\\DialogFrame\\UI-DialogBox-Border",
                tile = true, tileSize = 32, edgeSize = 32,
                insets = { left = 8, right = 8, top = 8, bottom = 8 } })
        end
        local close = CreateFrame("Button", nil, f, "UIPanelCloseButton")
        close:SetPoint("TOPRIGHT", -4, -4)
    end
    f:SetSize(640, 460)
    f:SetPoint("CENTER")
    f:SetFrameStrata("DIALOG")
    f:SetMovable(true); f:EnableMouse(true); f:SetClampedToScreen(true)
    f:RegisterForDrag("LeftButton")
    f:SetScript("OnDragStart", f.StartMoving)
    f:SetScript("OnDragStop", f.StopMovingOrSizing)

    local title = f.TitleText
    if not title then
        title = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
        title:SetPoint("TOP", 0, -10)
    end
    f.title = title

    local instr = f:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
    instr:SetPoint("TOP", 0, -28)
    instr:SetText("Click the text, Ctrl+A to select all, Ctrl+C to copy. Esc closes.")

    local scroll = CreateFrame("ScrollFrame", "FPL_ExportScroll", f, "UIPanelScrollFrameTemplate")
    scroll:SetPoint("TOPLEFT", 14, -48)
    scroll:SetPoint("BOTTOMRIGHT", -34, 14)

    local edit = CreateFrame("EditBox", nil, scroll)
    edit:SetMultiLine(true)
    edit:SetFontObject("ChatFontNormal")
    edit:SetAutoFocus(false)
    edit:SetWidth(580)
    edit:SetMaxLetters(0)
    if edit.SetMaxBytes then edit:SetMaxBytes(0) end
    edit:SetScript("OnEscapePressed", function() f:Hide() end)
    scroll:SetScrollChild(edit)
    f.edit = edit
    if type(UISpecialFrames) == "table" then table.insert(UISpecialFrames, "FPL_ExportFrame") end   -- Esc closes it
    return f
end

-- Show text that is already safe for an EditBox (no "|" markup).
function UI.showText(titleText, text)
    local ok, err = pcall(function()
        if not UI.popup then UI.popup = UI.build() end
        UI.popup.title:SetText(titleText)
        UI.popup.edit:SetText(text)
        UI.popup.edit:HighlightText(0, -1)
        UI.popup.edit:SetCursorPosition(0)
        UI.popup.edit:SetFocus()
        UI.popup:Show()
    end)
    if not ok then U.say("|cffff6060popup failed:|r " .. tostring(err)) end
    return ok
end

-- Show lines of game text: every "|" is doubled so the popup shows it raw.
function UI.showLines(titleText, lines)
    local esc = {}
    for i, l in ipairs(lines) do esc[i] = U.escapePipes(l) end
    if not UI.showText(titleText, table.concat(esc, "\n")) then
        U.say("printing to chat instead.")
        for _, l in ipairs(lines) do print(l) end
    end
end

