--[[
    ForeverProtLogger v0.1.3  (Phase 0: API probe)
    ==============================================
    Records data for the Protection Paladin stat-weight model
    (model/forever_prot_weights_model.py).  Phase 0 only probes which APIs
    exist on the WoW: Forever client; snapshots and pull summaries come in
    Phases 1-2 once the probe output is confirmed.

    Data reaches disk only on /reload, logout or disconnect
    (WTF/Account/<account>/SavedVariables/ForeverProtLogger.lua).

    SLASH COMMANDS - normal use:
      /fpl                      show status
      /fpl help                 list commands
      /fpl debug on|off         toggle debug mode (verbose chat output)
      /fpl probe                run the API probe, save it, open the copy popup
      /fpl probe show           reopen the last probe output
      /fpl probe cleu           capture combat-log samples involving you
                                (up to 3 per sub-event, 80 in all); the popup
                                opens when the cap is reached
      /fpl probe cleu stop      stop the capture early and open the popup

    PROVENANCE
      Every API use is tagged "assumed" until the probe output confirms it on
      Forever.  Confirmed uses will be re-tagged "confirmed on Forever (date)".
]]

local ADDON_NAME     = "ForeverProtLogger"
local VERSION        = "0.1.3"
local SCHEMA_VERSION = 1

local DB
local PREFIX = "|cff7fbfffFPL|r"

local function say(msg) print(PREFIX .. " " .. tostring(msg)) end
local function dbg(msg)
    if DB and DB.debug then print(PREFIX .. " |cff999999" .. tostring(msg) .. "|r") end
end

-- =========================================================================
-- String helpers
-- =========================================================================
-- Strip |cAARRGGBB...|r colours, |T...|t textures, |H...|h links and |n.
-- Same rules as MidnightGatherLogger.stripMarkup.
local function stripMarkup(s)
    if type(s) ~= "string" then return s end
    s = s:gsub("|cn[^:|]*:", "")            -- |cnIQ3: quality colour (Forever item links)
    s = s:gsub("|c%x%x%x%x%x%x%x%x", "")
    s = s:gsub("|r", "")
    s = s:gsub("|T[^|]*|t", "")
    s = s:gsub("|A[^|]*|a", "")
    s = s:gsub("|H[^|]*|h", "")
    s = s:gsub("|h", "")
    s = s:gsub("|n", " ")
    return (s:match("^%s*(.-)%s*$"))
end

-- An EditBox parses "|" as markup (case-insensitively: "|R" eats text).
-- Doubling every pipe makes the popup show the raw text.
local function escapePipes(s)
    return (tostring(s):gsub("|", "||"))
end

-- Capture every return value, including trailing and embedded nils.
-- (Packing into {...} and using # drops everything after the first nil.)
local function capture(...)
    return select("#", ...), { ... }
end

local fmtVal
local function fmtTable(t, depth)
    if depth > 2 then return "{...}" end
    local keys = {}
    for k in pairs(t) do keys[#keys + 1] = k end
    table.sort(keys, function(a, b)
        local ta, tb = type(a), type(b)
        if ta ~= tb then return ta < tb end
        return a < b
    end)
    local parts = {}
    for i, k in ipairs(keys) do
        if i > 40 then parts[#parts + 1] = "...(" .. #keys .. " keys)"; break end
        parts[#parts + 1] = tostring(k) .. "=" .. fmtVal(t[k], depth + 1)
    end
    return "{" .. table.concat(parts, ", ") .. "}"
end

-- Forever (12.x engine) returns "secret" values for some APIs, e.g.
-- UnitPower(player,0) out of combat (confirmed on Forever 2026-12-08, v0.1.1).
-- Arithmetic or comparison on them raises an error and taints execution, so
-- test with issecretvalue first and only try tostring under pcall.
local function isSecret(v)
    return issecretvalue ~= nil and issecretvalue(v) and true or false
end

fmtVal = function(v, depth)
    depth = depth or 0
    if isSecret(v) then
        local ok, s = pcall(tostring, v)
        if ok and type(s) == "string" and not isSecret(s) then return "<secret:" .. s .. ">" end
        return "<secret>"
    end
    local tv = type(v)
    if tv == "nil" then return "nil"
    elseif tv == "string" then return string.format("%q", v)
    elseif tv == "number" then
        if v == math.floor(v) and math.abs(v) < 1e15 then return string.format("%d", v) end
        return string.format("%.6g", v)
    elseif tv == "table" then return fmtTable(v, depth)
    elseif tv == "boolean" then return tostring(v)
    else return "<" .. tv .. ">" end
end

local function fmtReturns(n, r)
    if n == 0 then return "(no return values)" end
    local parts = {}
    for i = 1, n do parts[i] = fmtVal(r[i]) end
    return table.concat(parts, ", ")
end

-- Look up "C_Spell.GetSpellInfo" etc. without erroring on missing namespaces.
local function resolve(path)
    local obj = _G
    for part in path:gmatch("[^%.]+") do
        if type(obj) ~= "table" then return nil end
        obj = obj[part]
    end
    return obj
end

-- =========================================================================
-- Compatibility layer: pick the working variant of each call once at login
-- =========================================================================
-- Probe 2026-12-08 (v0.1.2): every C_ variant below exists on Forever and
-- returned sensible data; every legacy global was MISSING.  Fallbacks are kept
-- only in case a later client build changes this.
-- The rest of the addon calls API.* and never branches on client version.
local API = {}
local API_CHOICE = {}   -- name -> description of the variant picked

local function choose(name, variants)
    for _, v in ipairs(variants) do
        local ok, fn = pcall(v.build)
        if ok and type(fn) == "function" then
            API[name] = fn
            API_CHOICE[name] = v.label
            return
        end
    end
    API[name] = function() return nil end
    API_CHOICE[name] = "NONE (no variant available)"
end

local function need(path)
    local fn = resolve(path)
    if type(fn) ~= "function" then error("missing " .. path) end
    return fn
end

local function spellBank()
    -- Enum.SpellBookSpellBank.Player on newer clients, "spell" on older ones.
    if Enum and Enum.SpellBookSpellBank and Enum.SpellBookSpellBank.Player then
        return Enum.SpellBookSpellBank.Player
    end
    return BOOKTYPE_SPELL or "spell"
end

local function buildAPI()
    -- Spell info, normalised to { name, rank, icon, castTime, spellID }  (confirmed on Forever 2026-12-08: the C_ variant works, the legacy global is MISSING)
    choose("GetSpellInfo", {
        { label = "C_Spell.GetSpellInfo (table)", build = function()
            local f = need("C_Spell.GetSpellInfo")
            local sub = resolve("C_Spell.GetSpellSubtext") or resolve("GetSpellSubtext")
            return function(id)
                local t = f(id)
                if not t then return nil end
                return { name = t.name, rank = sub and sub(id) or nil, icon = t.iconID,
                         castTime = t.castTime, spellID = t.spellID }
            end
        end },
        { label = "GetSpellInfo (positional)", build = function()
            local f = need("GetSpellInfo")
            return function(id)
                local name, rank, icon, castTime, _, _, sid = f(id)
                if not name then return nil end
                return { name = name, rank = rank, icon = icon, castTime = castTime, spellID = sid or id }
            end
        end },
    })

    -- Spell power cost: list of { type, cost, name }  (confirmed on Forever 2026-12-08: the C_ variant works, the legacy global is MISSING)
    choose("GetSpellPowerCost", {
        { label = "C_Spell.GetSpellPowerCost", build = function() return need("C_Spell.GetSpellPowerCost") end },
        { label = "GetSpellPowerCost", build = function() return need("GetSpellPowerCost") end },
    })

    -- Cooldown, normalised to { start, duration, enabled }  (confirmed on Forever 2026-12-08: the C_ variant works, the legacy global is MISSING)
    choose("GetSpellCooldown", {
        { label = "C_Spell.GetSpellCooldown (table)", build = function()
            local f = need("C_Spell.GetSpellCooldown")
            return function(id)
                local t = f(id)
                if not t then return nil end
                return { start = t.startTime, duration = t.duration, enabled = t.isEnabled }
            end
        end },
        { label = "GetSpellCooldown (positional)", build = function()
            local f = need("GetSpellCooldown")
            return function(id)
                local s, d, e = f(id)
                return { start = s, duration = d, enabled = e }
            end
        end },
    })

    -- Spellbook tabs, normalised to { name, offset, numSlots }  (confirmed on Forever 2026-12-08: the C_ variant works, the legacy global is MISSING)
    choose("GetNumSpellTabs", {
        { label = "GetNumSpellTabs", build = function() return need("GetNumSpellTabs") end },
        { label = "C_SpellBook.GetNumSpellBookSkillLines", build = function()
            return need("C_SpellBook.GetNumSpellBookSkillLines") end },
    })
    choose("GetSpellTabInfo", {
        { label = "GetSpellTabInfo (positional)", build = function()
            local f = need("GetSpellTabInfo")
            return function(i)
                local name, _, offset, numSlots = f(i)
                if not name then return nil end
                return { name = name, offset = offset, numSlots = numSlots }
            end
        end },
        { label = "C_SpellBook.GetSpellBookSkillLineInfo (table)", build = function()
            local f = need("C_SpellBook.GetSpellBookSkillLineInfo")
            return function(i)
                local t = f(i)
                if not t then return nil end
                return { name = t.name, offset = t.itemIndexOffset, numSlots = t.numSpellBookItems }
            end
        end },
    })

    -- Spellbook slot: name, subtext (rank) and spell ID  (confirmed on Forever 2026-12-08: the C_ variant works, the legacy global is MISSING)
    choose("GetSpellBookItem", {
        { label = "GetSpellBookItemName + GetSpellBookItemInfo", build = function()
            local fn, fi = need("GetSpellBookItemName"), need("GetSpellBookItemInfo")
            return function(slot)
                local bank = BOOKTYPE_SPELL or "spell"
                local name, sub = fn(slot, bank)
                if not name then return nil end
                local kind, id = fi(slot, bank)
                return { name = name, rank = sub, kind = kind, spellID = id }
            end
        end },
        { label = "C_SpellBook.GetSpellBookItemName + Info", build = function()
            local fn, fi = need("C_SpellBook.GetSpellBookItemName"), need("C_SpellBook.GetSpellBookItemInfo")
            return function(slot)
                local bank = spellBank()
                local name, sub = fn(slot, bank)
                if not name then return nil end
                local t = fi(slot, bank) or {}
                return { name = name, rank = sub, kind = t.itemType, spellID = t.spellID or t.actionID }
            end
        end },
    })

    -- Item info: same positional returns as the classic GetItemInfo  (confirmed on Forever 2026-12-08: the C_ variant works, the legacy global is MISSING)
    choose("GetItemInfo", {
        { label = "C_Item.GetItemInfo", build = function() return need("C_Item.GetItemInfo") end },
        { label = "GetItemInfo", build = function() return need("GetItemInfo") end },
    })
    choose("GetItemStats", {
        { label = "C_Item.GetItemStats", build = function() return need("C_Item.GetItemStats") end },
        { label = "GetItemStats", build = function() return need("GetItemStats") end },
    })

    -- Containers  (confirmed on Forever 2026-12-08: the C_ variant works, the legacy global is MISSING)
    choose("GetContainerNumSlots", {
        { label = "C_Container.GetContainerNumSlots", build = function() return need("C_Container.GetContainerNumSlots") end },
        { label = "GetContainerNumSlots", build = function() return need("GetContainerNumSlots") end },
    })
    choose("GetContainerItemLink", {
        { label = "C_Container.GetContainerItemLink", build = function() return need("C_Container.GetContainerItemLink") end },
        { label = "GetContainerItemLink", build = function() return need("GetContainerItemLink") end },
    })

    -- Auras, normalised to { name, count, duration, expirationTime, sourceUnit, spellID }  (confirmed on Forever 2026-12-08: the C_ variant works, the legacy global is MISSING)
    choose("GetAura", {
        { label = "C_UnitAuras.GetAuraDataByIndex (table)", build = function()
            local f = need("C_UnitAuras.GetAuraDataByIndex")
            return function(unit, i, filter)
                local a = f(unit, i, filter)
                if not a then return nil end
                return { name = a.name, count = a.applications, duration = a.duration,
                         expirationTime = a.expirationTime, sourceUnit = a.sourceUnit,
                         spellID = a.spellId }
            end
        end },
        { label = "UnitAura (positional)", build = function()
            local f = need("UnitAura")
            return function(unit, i, filter)
                local name, _, count, _, duration, expirationTime, source, _, _, spellID = f(unit, i, filter)
                if not name then return nil end
                return { name = name, count = count, duration = duration,
                         expirationTime = expirationTime, sourceUnit = source, spellID = spellID }
            end
        end },
    })
end

-- =========================================================================
-- Hidden scanning tooltip  (assumed: GameTooltipTemplate exists)
-- =========================================================================
local scanTip
local function tooltipLines(method, ...)
    if not scanTip then
        local ok, tip = pcall(CreateFrame, "GameTooltip", "FPL_ScanTip", nil, "GameTooltipTemplate")
        if not ok or not tip then return nil, "cannot create scan tooltip: " .. tostring(tip) end
        scanTip = tip
    end
    local tip = scanTip
    tip:SetOwner(WorldFrame, "ANCHOR_NONE")
    tip:ClearLines()
    if type(tip[method]) ~= "function" then return nil, "tooltip method " .. method .. " MISSING" end
    local ok, err = pcall(tip[method], tip, ...)
    if not ok then return nil, "tooltip:" .. method .. " ERROR " .. tostring(err) end
    local lines = {}
    for i = 1, tip:NumLines() do
        local l = _G["FPL_ScanTipTextLeft" .. i]
        local r = _G["FPL_ScanTipTextRight" .. i]
        local lt = l and l:GetText()
        local rt = r and r:IsShown() and r:GetText()
        if lt or rt then
            lines[#lines + 1] = (lt or "") .. ((rt and rt ~= "") and ("   >> " .. rt) or "")
        end
    end
    tip:Hide()
    return lines
end

-- =========================================================================
-- Copy popup: ScrollFrame + multi-line EditBox (from MidnightGatherLogger)
-- =========================================================================
-- CopyToClipboard is restricted, so the user selects all and copies.
-- Built under pcall: BasicFrameTemplateWithInset may not exist on Forever.
local function buildPopup()
    local f
    local ok = pcall(function()
        f = CreateFrame("Frame", "FPL_ExportFrame", UIParent, "BasicFrameTemplateWithInset")
    end)
    if not ok or not f then
        ok = pcall(function()
            f = CreateFrame("Frame", "FPL_ExportFrame", UIParent, "BackdropTemplate")
        end)
        if not ok or not f then f = CreateFrame("Frame", "FPL_ExportFrame", UIParent) end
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
    tinsert(UISpecialFrames, "FPL_ExportFrame")   -- Esc closes it
    return f
end

local popup
local function showPopup(titleText, lines)
    local ok, err = pcall(function()
        if not popup then popup = buildPopup() end
        popup.title:SetText(titleText)
        local esc = {}
        for i, l in ipairs(lines) do esc[i] = escapePipes(l) end
        popup.edit:SetText(table.concat(esc, "\n"))
        popup.edit:HighlightText(0, -1)
        popup.edit:SetCursorPosition(0)
        popup.edit:SetFocus()
        popup:Show()
    end)
    if not ok then
        say("|cffff6060popup failed:|r " .. tostring(err))
        say("Printing to chat instead; the full text is also saved for /reload.")
        for _, l in ipairs(lines) do print(l) end
    end
end

-- =========================================================================
-- Event bookkeeping for the probe
-- =========================================================================
-- Every event Phases 1-2 will need.  Registering an unknown event raises an
-- error on modern clients, so pcall(RegisterEvent) tells us whether it exists.
-- COMBAT_LOG_EVENT_UNFILTERED is NOT in this list: registering it at login
-- raised ADDON_ACTION_FORBIDDEN on Forever (2026-12-08, v0.1.0, line 756),
-- as on the 12.x retail engine.  It is only tried on demand by /fpl probe cleu.
local PROBE_EVENTS = {
    "PLAYER_LEVEL_UP", "PLAYER_EQUIPMENT_CHANGED", "CHARACTER_POINTS_CHANGED",
    "SPELLS_CHANGED", "LEARNED_SPELL_IN_SKILL_LINE", "PLAYER_TALENT_UPDATE",
    "COMBAT_RATING_UPDATE", "UNIT_STATS", "PLAYER_LEVEL_CHANGED", "SKILL_LINES_CHANGED",
    "ACTIVE_TALENT_GROUP_CHANGED", "TRAIT_CONFIG_UPDATED",
    "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED", "PLAYER_DEAD",
    "UNIT_SPELLCAST_SUCCEEDED",
    "UNIT_POWER_UPDATE", "UNIT_POWER_FREQUENT", "UNIT_MAXPOWER", "UNIT_AURA",
    "UNIT_INVENTORY_CHANGED", "BAG_UPDATE_DELAYED", "BANKFRAME_OPENED",
    "NAME_PLATE_UNIT_ADDED", "NAME_PLATE_UNIT_REMOVED", "UPDATE_MOUSEOVER_UNIT",
    "PLAYER_TARGET_CHANGED", "PLAYER_FOCUS_CHANGED",
    "UNIT_THREAT_LIST_UPDATE", "UNIT_THREAT_SITUATION_UPDATE",
    "ZONE_CHANGED_NEW_AREA", "PLAYER_ENTERING_WORLD", "UPDATE_INSTANCE_INFO",
}

local eventOK     = {}   -- event -> true | error string
local eventCount  = {}   -- event -> fires since login
local samples     = { nameplate = {}, spellcast = {}, power = {}, threat = {} }
local SAMPLE_CAP  = 8

local cleuCap = nil      -- active CLEU capture state, or nil

-- Protected calls raise ADDON_ACTION_FORBIDDEN / ADDON_ACTION_BLOCKED instead
-- of a Lua error, so pcall reports success.  We record which guarded call was
-- running when the event fired.  ASSUMED: the event fires synchronously,
-- inside the call; if not, the label reads "(outside a guarded call)".
local blocked     = {}   -- list of "label -> function (event)" strings
local currentCall = nil

local function guarded(label, fn, ...)
    currentCall = label
    local n, r = capture(pcall(fn, ...))
    currentCall = nil
    return n, r
end

local function addSample(list, rec)
    if #list < SAMPLE_CAP then list[#list + 1] = rec end
end

-- =========================================================================
-- The probe
-- =========================================================================
local out
local function line(s) out[#out + 1] = s end
local function section(s) line(""); line("== " .. s .. " ==") end

-- Call the function at `path` with the given args; print one line.
local function probeCall(label, path, ...)
    local fn = resolve(path)
    if fn == nil then line(label .. ": MISSING"); return nil end
    if type(fn) ~= "function" then line(label .. ": exists but is a " .. type(fn)); return nil end
    local n, r = guarded(label, fn, ...)
    if not r[1] then line(label .. ": ERROR " .. tostring(r[2])); return nil end
    local vals = {}
    for i = 2, n do vals[i - 1] = r[i] end
    local okF, txt = pcall(fmtReturns, n - 1, vals)
    line(label .. ": " .. (okF and txt or ("FORMAT ERROR " .. tostring(txt))))
    return n - 1, vals
end

local function exists(path)
    local v = resolve(path)
    line(path .. ": " .. (v == nil and "MISSING" or ("exists (" .. type(v) .. ")")))
    return v ~= nil
end

-- One section of the probe; an error ends that section only.
local function sec(name, fn)
    section(name)
    local ok, err = pcall(fn)
    if not ok then line("SECTION CRASHED HERE: " .. tostring(err)) end
end

local function dumpNamespace(nsName)
    local ns = resolve(nsName)
    if type(ns) ~= "table" then line(nsName .. ": MISSING"); return end
    local keys = {}
    for k, v in pairs(ns) do
        keys[#keys + 1] = tostring(k) .. (type(v) == "function" and "" or ("(" .. type(v) .. ")"))
    end
    table.sort(keys)
    line(nsName .. " (" .. #keys .. " keys): " .. table.concat(keys, ", "))
end

local function searchGlobals(patterns)
    for _, pat in ipairs(patterns) do
        local hits = {}
        for k, v in pairs(_G) do
            if type(k) == "string" and type(v) == "function" and k:find(pat) then hits[#hits + 1] = k end
        end
        table.sort(hits)
        if #hits > 60 then
            local n = #hits
            for i = #hits, 61, -1 do hits[i] = nil end
            hits[#hits + 1] = "...(" .. n .. " in all)"
        end
        line("global functions matching '" .. pat .. "': " .. (#hits > 0 and table.concat(hits, ", ") or "none"))
    end
end

local function tooltipInfoLines(label, fnPath, ...)
    local fn = resolve(fnPath)
    if type(fn) ~= "function" then line(label .. ": MISSING"); return end
    local ok, data = pcall(fn, ...)
    if not ok then line(label .. ": ERROR " .. tostring(data)); return end
    if type(data) ~= "table" or type(data.lines) ~= "table" then line(label .. ": " .. fmtVal(data)); return end
    line(label .. ": " .. #data.lines .. " lines")
    for _, l in ipairs(data.lines) do
        local okL, txt = pcall(function()
            return tostring(l.leftText or "") .. ((l.rightText and l.rightText ~= "") and ("   >> " .. tostring(l.rightText)) or "")
        end)
        line("      " .. (okL and txt or "<unreadable line>"))
    end
end

local function runProbe()
    out = {}
    local pname = UnitName("player")
    line(string.format("ForeverProtLogger %s probe, schema %d, %s", VERSION, SCHEMA_VERSION, date("%Y-%m-%d %H:%M:%S")))
    line(string.format("%s, level %s %s", tostring(pname), tostring(UnitLevel("player")), tostring(select(2, UnitClass("player")))))
    line("Note: in this popup every | in game text is shown doubled as ||.")

    sec("Build", function()
    probeCall("GetBuildInfo()", "GetBuildInfo")
    local okB, iface = pcall(function() return select(4, GetBuildInfo()) end)
    line("select(4, GetBuildInfo()) = " .. tostring(okB and iface or "ERROR") .. "   (use for ## Interface:)")
    line("_VERSION = " .. tostring(_VERSION))
    line("WOW_PROJECT_ID = " .. tostring(WOW_PROJECT_ID) .. ", WOW_PROJECT_CLASSIC = " .. tostring(WOW_PROJECT_CLASSIC))
    probeCall("GetClassicExpansionLevel()", "GetClassicExpansionLevel")
    probeCall("GetExpansionLevel()", "GetExpansionLevel")

    end)
    sec("Compatibility layer (confirmed on Forever 2026-12-08, v0.1.2)", function()
    local names = {}
    for k in pairs(API_CHOICE) do names[#names + 1] = k end
    table.sort(names)
    for _, k in ipairs(names) do line("API." .. k .. " -> " .. API_CHOICE[k]) end

    end)
    sec("Stats", function()
    for i = 1, 5 do probeCall("UnitStat(player," .. i .. ")", "UnitStat", "player", i) end
    probeCall("UnitArmor(player)", "UnitArmor", "player")
    probeCall("UnitDefense(player)", "UnitDefense", "player")
    probeCall("UnitAttackPower(player)", "UnitAttackPower", "player")
    probeCall("UnitDamage(player)", "UnitDamage", "player")
    probeCall("UnitAttackSpeed(player)", "UnitAttackSpeed", "player")
    probeCall("UnitHealthMax(player)", "UnitHealthMax", "player")
    probeCall("UnitPowerMax(player,0)", "UnitPowerMax", "player", 0)
    probeCall("UnitPower(player,0)", "UnitPower", "player", 0)
    probeCall("GetDodgeChance()", "GetDodgeChance")
    probeCall("GetParryChance()", "GetParryChance")
    probeCall("GetBlockChance()", "GetBlockChance")
    probeCall("GetShieldBlock()", "GetShieldBlock")
    probeCall("GetCritChance()", "GetCritChance")
    probeCall("GetSpellCritChance(2)", "GetSpellCritChance", 2)
    probeCall("GetHitModifier()", "GetHitModifier")
    probeCall("GetSpellHitModifier()", "GetSpellHitModifier")
    probeCall("GetSpellBonusDamage(2)", "GetSpellBonusDamage", 2)
    probeCall("GetSpellBonusHealing()", "GetSpellBonusHealing")
    probeCall("GetManaRegen()", "GetManaRegen")
    probeCall("GetPowerRegen()", "GetPowerRegen")
    probeCall("GetExpertise()", "GetExpertise")
    for school = 0, 6 do probeCall("UnitResistance(player," .. school .. ")", "UnitResistance", "player", school) end
    exists("GetCombatRating")
    exists("GetCombatRatingBonus")
    local CR = { "CR_DEFENSE_SKILL", "CR_DODGE", "CR_PARRY", "CR_BLOCK", "CR_HIT_MELEE",
                 "CR_HIT_SPELL", "CR_CRIT_MELEE", "CR_CRIT_SPELL", "CR_EXPERTISE", "CR_HASTE_MELEE" }
    for _, c in ipairs(CR) do
        local idx = _G[c]
        if idx then
            probeCall("GetCombatRating(" .. c .. "=" .. idx .. ")", "GetCombatRating", idx)
            probeCall("GetCombatRatingBonus(" .. c .. "=" .. idx .. ")", "GetCombatRatingBonus", idx)
        else
            line(c .. ": constant MISSING")
        end
    end
    if type(GetCombatRating) == "function" then
        local nz = {}
        for i = 1, 30 do
            local ok, v = pcall(GetCombatRating, i)
            if ok and isSecret(v) then nz[#nz + 1] = i .. "=<secret>"
            elseif ok and v and v ~= 0 then nz[#nz + 1] = i .. "=" .. tostring(v) end
        end
        line("GetCombatRating(1..30) non-zero: " .. (#nz > 0 and table.concat(nz, ", ") or "none"))
    end

    end)
    sec("Talents", function()
    exists("C_Traits")
    exists("C_ClassTalents")
    exists("C_SpecializationInfo")
    local nTabs = select(2, probeCall("GetNumTalentTabs()", "GetNumTalentTabs"))
    nTabs = nTabs and nTabs[1] or 0
    local firstRanked
    for tab = 1, nTabs do
        probeCall("GetTalentTabInfo(" .. tab .. ")", "GetTalentTabInfo", tab)
        local nn, nv = probeCall("GetNumTalents(" .. tab .. ")", "GetNumTalents", tab)
        local num = nv and nv[1] or 0
        if not firstRanked and type(GetTalentInfo) == "function" then
            for i = 1, num do
                local ok, name, _, _, _, rank = pcall(GetTalentInfo, tab, i)
                if ok and name and type(rank) == "number" and not isSecret(rank) and rank > 0 then firstRanked = { tab, i }; break end
            end
        end
    end
    probeCall("GetTalentInfo(1,1) [full return list]", "GetTalentInfo", 1, 1)
    if firstRanked then
        probeCall("GetTalentInfo(" .. firstRanked[1] .. "," .. firstRanked[2] .. ") [first talent with points]",
                  "GetTalentInfo", firstRanked[1], firstRanked[2])
    end
    probeCall("UnitCharacterPoints(player)", "UnitCharacterPoints", "player")
    dumpNamespace("C_ClassTalents")
    dumpNamespace("C_SpecializationInfo")
    dumpNamespace("C_Traits")
    probeCall("C_SpecializationInfo.GetSpecialization()", "C_SpecializationInfo.GetSpecialization")
    probeCall("C_SpecializationInfo.GetTalentInfo({tier=1,column=1})", "C_SpecializationInfo.GetTalentInfo", { tier = 1, column = 1 })
    probeCall("C_SpecializationInfo.GetNumSpecializationsForClassID(2)", "C_SpecializationInfo.GetNumSpecializationsForClassID", 2)
    local _, cv = probeCall("C_ClassTalents.GetActiveConfigID()", "C_ClassTalents.GetActiveConfigID")
    local configID = cv and cv[1]
    if configID and C_Traits then
        local okI, ci = pcall(C_Traits.GetConfigInfo, configID)
        line("C_Traits.GetConfigInfo -> " .. (okI and fmtVal(ci) or ("ERROR " .. tostring(ci))))
        local trees = okI and type(ci) == "table" and ci.treeIDs or {}
        for _, treeID in ipairs(trees) do
            local okN, nodes = pcall(C_Traits.GetTreeNodes, treeID)
            nodes = okN and nodes or {}
            line("tree " .. tostring(treeID) .. ": " .. #nodes .. " nodes")
            local shown, ranked = 0, {}
            for _, nodeID in ipairs(nodes) do
                local okNI, ni = pcall(C_Traits.GetNodeInfo, configID, nodeID)
                if okNI and ni then
                    if shown < 1 then line("  first GetNodeInfo: " .. fmtVal(ni)); shown = shown + 1 end
                    local entryID = ni.activeEntry and ni.activeEntry.entryID or (ni.entryIDs and ni.entryIDs[1])
                    local name = "?"
                    if entryID then
                        local okE, ei = pcall(C_Traits.GetEntryInfo, configID, entryID)
                        if okE and ei and ei.definitionID then
                            local okD, di = pcall(C_Traits.GetDefinitionInfo, ei.definitionID)
                            if okD and di then
                                local sid = di.spellID or di.overriddenSpellID
                                local sinfo = sid and C_Spell and C_Spell.GetSpellInfo(sid)
                                name = (sinfo and sinfo.name) or di.overrideName or ("spell " .. tostring(sid))
                            end
                        end
                    end
                    local cur = ni.currentRank or ni.activeRank or 0
                    if not isSecret(cur) and cur > 0 then
                        ranked[#ranked + 1] = string.format("%s %s/%s (pos %s,%s)", name, tostring(cur),
                            tostring(ni.maxRanks), tostring(ni.posX), tostring(ni.posY))
                    end
                end
            end
            line("  nodes with points (" .. #ranked .. "): " .. table.concat(ranked, "; "))
        end
    end
    searchGlobals({ "Talent" })

    end)
    sec("Spells", function()
    exists("C_SpellBook")
    exists("C_Spell")
    probeCall("GetNumSpellTabs()", "GetNumSpellTabs")
    probeCall("GetSpellTabInfo(1)", "GetSpellTabInfo", 1)
    probeCall("GetSpellTabInfo(2)", "GetSpellTabInfo", 2)
    probeCall("C_SpellBook.GetNumSpellBookSkillLines()", "C_SpellBook.GetNumSpellBookSkillLines")
    probeCall("GetSpellBookItemName(1,\"spell\")", "GetSpellBookItemName", 1, BOOKTYPE_SPELL or "spell")
    probeCall("GetSpellBookItemInfo(1,\"spell\")", "GetSpellBookItemInfo", 1, BOOKTYPE_SPELL or "spell")
    probeCall("C_SpellBook.GetSpellBookItemName(1,bank)", "C_SpellBook.GetSpellBookItemName", 1, spellBank())

    -- Find a Prot spell to sample, via the compatibility layer.
    local target, targetSlot, nSpells = nil, nil, 0
    local wanted = { ["Holy Shield"] = 3, ["Consecration"] = 2, ["Judgement"] = 1 }
    local okT, tabs = pcall(API.GetNumSpellTabs)
    tabs = okT and tonumber(tabs) or 0
    for t = 1, tabs do
        local okI, info = pcall(API.GetSpellTabInfo, t)
        if okI and info and info.offset and info.numSlots then
            for slot = info.offset + 1, info.offset + info.numSlots do
                local okS, s = pcall(API.GetSpellBookItem, slot)
                if okS and s then
                    nSpells = nSpells + 1
                    local w = wanted[stripMarkup(s.name)]
                    if w and (not target or w > (wanted[target.name] or 0)) then target, targetSlot = s, slot end
                end
            end
        end
    end
    line(string.format("Spellbook via API: %d tabs, %d slots read", tabs, nSpells))
    if target then
        line("Sample spell: slot " .. targetSlot .. " " .. fmtVal(target))
        local id = target.spellID
        probeCall("GetSpellInfo(" .. tostring(id) .. ")", "GetSpellInfo", id)
        probeCall("C_Spell.GetSpellInfo(" .. tostring(id) .. ")", "C_Spell.GetSpellInfo", id)
        probeCall("GetSpellSubtext(" .. tostring(id) .. ")", "GetSpellSubtext", id)
        probeCall("GetSpellPowerCost(" .. tostring(id) .. ")", "GetSpellPowerCost", id)
        probeCall("C_Spell.GetSpellPowerCost(" .. tostring(id) .. ")", "C_Spell.GetSpellPowerCost", id)
        probeCall("GetSpellCooldown(" .. tostring(id) .. ")", "GetSpellCooldown", id)
        probeCall("C_Spell.GetSpellCooldown(" .. tostring(id) .. ")", "C_Spell.GetSpellCooldown", id)
        probeCall("GetSpellDescription(" .. tostring(id) .. ")", "GetSpellDescription", id)
        probeCall("GetSpellLink(" .. tostring(id) .. ")", "GetSpellLink", id)
        local okA, a = pcall(API.GetSpellInfo, id)
        line("API.GetSpellInfo -> " .. (okA and fmtVal(a) or ("ERROR " .. tostring(a))))
        local okC, c = pcall(API.GetSpellPowerCost, id)
        line("API.GetSpellPowerCost -> " .. (okC and fmtVal(c) or ("ERROR " .. tostring(c))))
        probeCall("C_Spell.GetSpellDescription(" .. tostring(id) .. ")", "C_Spell.GetSpellDescription", id)
        local tl, err = tooltipLines("SetSpellBookItem", targetSlot, spellBank())
        line("GameTooltip:SetSpellBookItem(" .. targetSlot .. ") -> " .. (tl and (#tl .. " lines") or tostring(err)))
        if tl then for _, l in ipairs(tl) do line("    " .. l) end end
        local tl2, err2 = tooltipLines("SetSpellByID", id)
        line("GameTooltip:SetSpellByID(" .. tostring(id) .. ") -> " .. (tl2 and (#tl2 .. " lines") or tostring(err2)))
        if tl2 then for _, l in ipairs(tl2) do line("    " .. l) end end
        tooltipInfoLines("C_TooltipInfo.GetSpellByID(" .. tostring(id) .. ")", "C_TooltipInfo.GetSpellByID", id)
        tooltipInfoLines("C_TooltipInfo.GetSpellBookItem(" .. targetSlot .. ")", "C_TooltipInfo.GetSpellBookItem", targetSlot, spellBank())
    else
        line("Sample spell: none of Holy Shield / Consecration / Judgement found in the spellbook")
    end

    end)
    sec("Items", function()
    for _, slot in ipairs({ 16, 17 }) do
        local link = GetInventoryItemLink and GetInventoryItemLink("player", slot)
        line("GetInventoryItemLink(player," .. slot .. ") = " .. fmtVal(link))
        if link then
            probeCall("  GetItemInfo(link)", "GetItemInfo", link)
            probeCall("  C_Item.GetItemInfo(link)", "C_Item.GetItemInfo", link)
            probeCall("  GetItemStats(link)", "GetItemStats", link)
            probeCall("  C_Item.GetItemStats(link)", "C_Item.GetItemStats", link)
            probeCall("  GetDetailedItemLevelInfo(link)", "GetDetailedItemLevelInfo", link)
            probeCall("  C_Item.GetDetailedItemLevelInfo(link)", "C_Item.GetDetailedItemLevelInfo", link)
            local tl, err = tooltipLines("SetInventoryItem", "player", slot)
            line("  GameTooltip:SetInventoryItem -> " .. (tl and (#tl .. " lines") or tostring(err)))
            if tl then for _, l in ipairs(tl) do line("      " .. l) end end
        end
    end
    probeCall("GetInventoryItemID(player,17)", "GetInventoryItemID", "player", 17)
    line("NUM_BAG_SLOTS = " .. tostring(NUM_BAG_SLOTS) .. ", BANK_CONTAINER = " .. tostring(BANK_CONTAINER)
         .. ", NUM_BANKBAGSLOTS = " .. tostring(NUM_BANKBAGSLOTS))
    line("Enum.BagIndex = " .. fmtVal(Enum and Enum.BagIndex))
    tooltipInfoLines("C_TooltipInfo.GetInventoryItem(player,17)", "C_TooltipInfo.GetInventoryItem", "player", 17)
    probeCall("C_Container.GetContainerNumSlots(0)", "C_Container.GetContainerNumSlots", 0)
    probeCall("GetContainerNumSlots(0)", "GetContainerNumSlots", 0)
    probeCall("C_Container.GetContainerItemInfo(0,1)", "C_Container.GetContainerItemInfo", 0, 1)
    probeCall("GetContainerItemInfo(0,1)", "GetContainerItemInfo", 0, 1)
    probeCall("C_Container.GetContainerItemLink(0,1)", "C_Container.GetContainerItemLink", 0, 1)

    end)
    sec("Auras on player", function()
    probeCall("UnitAura(player,1,HELPFUL) [full return list]", "UnitAura", "player", 1, "HELPFUL")
    probeCall("UnitBuff(player,1)", "UnitBuff", "player", 1)
    probeCall("C_UnitAuras.GetAuraDataByIndex(player,1,HELPFUL)", "C_UnitAuras.GetAuraDataByIndex", "player", 1, "HELPFUL")
    exists("C_UnitAuras.GetBuffDataByIndex")
    exists("AuraUtil.ForEachAura")
    -- Iterate all 40 slots: the list can have nil holes, so never stop at the first nil.
    local found, firstI, lastI = {}, nil, nil
    for i = 1, 40 do
        local ok, a = pcall(API.GetAura, "player", i, "HELPFUL")
        if ok and a then
            firstI = firstI or i
            lastI = i
            found[#found + 1] = string.format("%d:%s(%s) src=%s", i, tostring(a.name), tostring(a.spellID), tostring(a.sourceUnit))
        end
    end
    local holes = firstI and (lastI - firstI + 1 - #found) or 0
    line("API.GetAura buffs: " .. #found .. " found, " .. holes .. " nil holes between them; " .. table.concat(found, "; "))

    end)
    sec("Combat and units", function()
    exists("CombatLogGetCurrentEventInfo")
    exists("C_CombatLog")
    exists("C_DamageMeter")
    exists("issecretvalue")
    exists("C_RestrictedActions")
    dumpNamespace("C_CombatLog")
    dumpNamespace("C_DamageMeter")
    dumpNamespace("C_RestrictedActions")
    local _, lv = probeCall("LoggingCombat() [read only]", "LoggingCombat")
    if lv and type(lv[1]) == "boolean" then
        -- Sets logging to the state it already has: tests whether the call is
        -- protected without changing anything.
        probeCall("LoggingCombat(" .. tostring(lv[1]) .. ") [same state]", "LoggingCombat", lv[1])
    end
    probeCall("C_Secrets.ShouldUnitPowerBeSecret(player)", "C_Secrets.ShouldUnitPowerBeSecret", "player")
    probeCall("UnitPowerPercent(player,0)", "UnitPowerPercent", "player", 0)
    searchGlobals({ "Defense", "Expertise", "Threat", "CombatLog", "Logging", "Secret", "Rating" })
    probeCall("GetInstanceInfo()", "GetInstanceInfo")
    probeCall("IsInInstance()", "IsInInstance")
    probeCall("UnitGUID(player)", "UnitGUID", "player")
    probeCall("UnitGUID(target)", "UnitGUID", "target")
    probeCall("UnitLevel(target)", "UnitLevel", "target")
    probeCall("UnitClassification(target)", "UnitClassification", "target")
    probeCall("UnitDetailedThreatSituation(player,target)", "UnitDetailedThreatSituation", "player", "target")
    probeCall("UnitThreatSituation(player,target)", "UnitThreatSituation", "player", "target")
    exists("C_NamePlate.GetNamePlates")
    if C_NamePlate and C_NamePlate.GetNamePlates then
        local ok, p = pcall(C_NamePlate.GetNamePlates)
        line("C_NamePlate.GetNamePlates() count = " .. (ok and type(p) == "table" and #p or tostring(p)))
    end
    exists("C_Timer.After")
    exists("C_Timer.NewTicker")

    end)
    sec("Events (registered OK? fires since login)", function()
    line(string.format("%-30s %s", "COMBAT_LOG_EVENT_UNFILTERED", eventOK.COMBAT_LOG_EVENT_UNFILTERED == nil
        and "not tried (only by /fpl probe cleu)" or tostring(eventOK.COMBAT_LOG_EVENT_UNFILTERED)))
    for _, ev in ipairs(PROBE_EVENTS) do
        local st = eventOK[ev]
        line(string.format("%-30s %s  fired %d", ev, st == true and "OK" or ("FAILED " .. tostring(st)), eventCount[ev] or 0))
    end

    end)
    sec("Blocked (protected) calls since login", function()
    if #blocked == 0 then line("none") end
    for _, b in ipairs(blocked) do line(b) end

    end)
    sec("Samples since login", function()
    for _, kind in ipairs({ "nameplate", "spellcast", "power", "threat" }) do
        local list = samples[kind]
        line(kind .. ": " .. #list .. " sample(s)")
        for _, s in ipairs(list) do line("    " .. s) end
    end
    if DB.probe_cleu then
        line("CLEU capture saved earlier: " .. #DB.probe_cleu.lines .. " lines (/fpl probe cleu to redo)")
    else
        line("CLEU capture: none yet. Run /fpl probe cleu, then fight a few mobs.")
    end

    end)

    DB.probe = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = out }
    return out
end

-- =========================================================================
-- CLEU capture
-- =========================================================================
local CLEU_PER_SUB, CLEU_TOTAL = 3, 80

local function finishCleu(reason)
    if not cleuCap then return end
    local lines = cleuCap.lines
    table.insert(lines, 1, string.format("ForeverProtLogger %s CLEU capture, %s, %d samples, stopped: %s",
        VERSION, date("%Y-%m-%d %H:%M:%S"), cleuCap.total, reason))
    table.insert(lines, 2, "Source of args: " .. cleuCap.source .. ". Note: | is shown doubled as ||.")
    local subs = {}
    for k, v in pairs(cleuCap.perSub) do subs[#subs + 1] = k .. "=" .. v end
    table.sort(subs)
    table.insert(lines, 3, "Sub-events seen (captured count): " .. table.concat(subs, ", "))
    DB.probe_cleu = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = lines }
    cleuCap = nil
    if _G[ADDON_NAME .. "Frame"] then pcall(_G[ADDON_NAME .. "Frame"].UnregisterEvent, _G[ADDON_NAME .. "Frame"], "COMBAT_LOG_EVENT_UNFILTERED") end
    say("CLEU capture done (" .. reason .. "). /reload to save it to disk.")
    showPopup("ForeverProtLogger - CLEU capture", lines)
end

local function onCLEU(...)
    if not cleuCap then return end
    local n, r
    if type(CombatLogGetCurrentEventInfo) == "function" then
        n, r = capture(CombatLogGetCurrentEventInfo())
        cleuCap.source = "CombatLogGetCurrentEventInfo()"
    else
        n, r = capture(...)
        cleuCap.source = "event varargs"
    end
    -- Layout-agnostic filter: keep events where any arg is my GUID.
    local mine = false
    for i = 1, n do if r[i] == cleuCap.guid then mine = true; break end end
    if not mine then return end
    local sub = "?"
    for i = 1, math.min(n, 3) do
        if type(r[i]) == "string" and r[i]:match("^[A-Z_]+$") then sub = r[i]; break end
    end
    local c = cleuCap.perSub[sub] or 0
    if c >= CLEU_PER_SUB then return end
    cleuCap.perSub[sub] = c + 1
    cleuCap.total = cleuCap.total + 1
    cleuCap.lines[#cleuCap.lines + 1] = string.format("[%d args] %s", n, fmtReturns(n, r))
    if cleuCap.total >= CLEU_TOTAL then finishCleu("cap reached") end
end

-- =========================================================================
-- Event handler
-- =========================================================================
local frame = CreateFrame("Frame", ADDON_NAME .. "Frame")
frame:RegisterEvent("PLAYER_LOGIN")

frame:SetScript("OnEvent", function(self, event, ...)
    if event == "PLAYER_LOGIN" then
        ForeverProtLoggerDB = ForeverProtLoggerDB or {}
        DB = ForeverProtLoggerDB
        DB.schema_version = SCHEMA_VERSION
        DB.addon_version  = VERSION
        if DB.debug == nil then DB.debug = false end
        pcall(self.RegisterEvent, self, "ADDON_ACTION_FORBIDDEN")
        pcall(self.RegisterEvent, self, "ADDON_ACTION_BLOCKED")
        buildAPI()
        for _, ev in ipairs(PROBE_EVENTS) do
            local _, r = guarded("RegisterEvent " .. ev, self.RegisterEvent, self, ev)
            eventOK[ev] = r[1] and true or tostring(r[2])
        end
        say(string.format("v%s loaded (Phase 0 probe build). Type /fpl probe.", VERSION))
        return
    end

    if not DB then return end
    eventCount[event] = (eventCount[event] or 0) + 1

    if event == "ADDON_ACTION_FORBIDDEN" or event == "ADDON_ACTION_BLOCKED" then
        local addon, func = ...
        if addon == ADDON_NAME then
            local rec = string.format("%s -> %s (%s)", currentCall or "(outside a guarded call)", tostring(func), event)
            blocked[#blocked + 1] = rec
            if currentCall and currentCall:find("COMBAT_LOG_EVENT_UNFILTERED", 1, true) then
                eventOK.COMBAT_LOG_EVENT_UNFILTERED = "FORBIDDEN"
            end
            dbg("blocked: " .. rec)
        end
        return
    end

    -- Combat samples may meet hidden ("secret") values on this engine; a
    -- failed sample must never break the handler.
    local okH, errH = pcall(function(...)
    if event == "COMBAT_LOG_EVENT_UNFILTERED" then
        if cleuCap then onCLEU(...) end

    elseif event == "NAME_PLATE_UNIT_ADDED" then
        local unit = ...
        addSample(samples.nameplate, string.format("unit=%s guid=%s name=%s level=%s class=%s",
            tostring(unit), tostring(UnitGUID(unit)), tostring(UnitName(unit)),
            tostring(UnitLevel(unit)), tostring(UnitClassification(unit))))

    elseif event == "UNIT_SPELLCAST_SUCCEEDED" then
        local n, r = capture(...)
        if r[1] == "player" then
            addSample(samples.spellcast, string.format("t=%.3f args=[%s] mana=%s",
                GetTime(), fmtReturns(n, r), tostring(UnitPower("player", 0))))
        end

    elseif event == "UNIT_POWER_UPDATE" or event == "UNIT_POWER_FREQUENT" then
        local n, r = capture(...)
        if r[1] == "player" then
            addSample(samples.power, string.format("t=%.3f %s args=[%s] mana=%s",
                GetTime(), event, fmtReturns(n, r), tostring(UnitPower("player", 0))))
        end

    elseif event == "PLAYER_REGEN_DISABLED" then
        if C_Timer and C_Timer.After then
            C_Timer.After(2, function()
                if not UnitExists("target") then return end
                local n, r = capture(pcall(UnitDetailedThreatSituation or error, "player", "target"))
                addSample(samples.threat, string.format("2 s into combat: target=%s level=%s -> %s",
                    tostring(UnitName("target")), tostring(UnitLevel("target")), fmtReturns(n, r)))
            end)
        end
    end
    end, ...)
    if not okH then dbg(event .. " handler error: " .. tostring(errH)) end
end)

-- =========================================================================
-- Slash commands
-- =========================================================================
local function printHelp()
    say("commands:")
    print("  /fpl                  status")
    print("  /fpl debug on|off     debug mode")
    print("  /fpl probe            run the API probe and open the copy popup")
    print("  /fpl probe show       reopen the last probe")
    print("  /fpl probe cleu       capture combat-log samples (fight a few mobs)")
    print("  /fpl probe cleu stop  stop the capture and open the popup")
end

SLASH_FPL1 = "/fpl"
SlashCmdList["FPL"] = function(msg)
    if not DB then say("not initialised yet"); return end
    local args = {}
    for w in (msg or ""):gmatch("%S+") do args[#args + 1] = w:lower() end
    local cmd = args[1] or "status"

    if cmd == "status" then
        say(string.format("v%s, schema %d, debug %s", VERSION, SCHEMA_VERSION, DB.debug and "on" or "off"))
        print("  last probe: " .. (DB.probe and date("%Y-%m-%d %H:%M", DB.probe.time) or "never"))
        print("  last CLEU capture: " .. (DB.probe_cleu and date("%Y-%m-%d %H:%M", DB.probe_cleu.time) or "never")
              .. (cleuCap and "  (capture running: " .. cleuCap.total .. " samples)" or ""))

    elseif cmd == "help" then
        printHelp()

    elseif cmd == "debug" then
        if args[2] == "on" then DB.debug = true elseif args[2] == "off" then DB.debug = false
        else DB.debug = not DB.debug end
        say("debug " .. (DB.debug and "on" or "off"))

    elseif cmd == "probe" then
        local sub = args[2]
        if sub == "show" then
            if DB.probe then showPopup("ForeverProtLogger - probe", DB.probe.lines) else say("no probe yet") end
        elseif sub == "cleu" then
            if args[3] == "stop" then
                if cleuCap then finishCleu("stopped by user")
                elseif DB.probe_cleu then showPopup("ForeverProtLogger - CLEU capture", DB.probe_cleu.lines)
                else say("no CLEU capture running") end
                return
            end
            if eventOK.COMBAT_LOG_EVENT_UNFILTERED == "FORBIDDEN" then
                say("|cffff6060The client blocks COMBAT_LOG_EVENT_UNFILTERED for addons; no capture possible.|r")
                return
            end
            -- Expect a Lua error popup here if the event is protected; that is the test.
            local _, r = guarded("RegisterEvent COMBAT_LOG_EVENT_UNFILTERED", frame.RegisterEvent, frame,
                                 "COMBAT_LOG_EVENT_UNFILTERED")
            if eventOK.COMBAT_LOG_EVENT_UNFILTERED ~= "FORBIDDEN" then
                eventOK.COMBAT_LOG_EVENT_UNFILTERED = r[1] and true or tostring(r[2])
            end
            if eventOK.COMBAT_LOG_EVENT_UNFILTERED ~= true then
                say("|cffff6060COMBAT_LOG_EVENT_UNFILTERED: " .. tostring(eventOK.COMBAT_LOG_EVENT_UNFILTERED)
                    .. ". No capture; the native combat log file is the only source.|r")
                return
            end
            cleuCap = { guid = UnitGUID("player"), perSub = {}, total = 0, lines = {}, source = "?" }
            say(string.format("CLEU capture started: up to %d per sub-event, %d in all. Fight a few mobs "
                .. "(swings, blocks, Holy Shield, Consecration, Judgement, a drink). /fpl probe cleu stop ends it.",
                CLEU_PER_SUB, CLEU_TOTAL))
        else
            local ok, res = pcall(runProbe)
            if not ok then
                say("|cffff6060probe crashed:|r " .. tostring(res))
                if out and #out > 0 then
                    out[#out + 1] = "PROBE CRASHED HERE: " .. tostring(res)
                    DB.probe = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = out }
                    showPopup("ForeverProtLogger - probe (partial)", out)
                end
                return
            end
            say(string.format("probe done: %d lines. Popup open; also saved to SavedVariables after /reload.", #res))
            showPopup("ForeverProtLogger - probe", res)
        end

    else
        say("unknown command '" .. cmd .. "'")
        printHelp()
    end
end
