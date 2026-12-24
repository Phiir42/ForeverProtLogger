-- The minimap button. Left-click opens or closes the settings window, right-click shows or hides the rotation panel.
--
-- EllesmereUIMinimap collects named Buttons on the Minimap that are at least 20 px wide and whose names don't
-- end in a digit, plus anything named LibDBIcon10_*. It rescans after the first PLAYER_ENTERING_WORLD and on
-- each ADDON_LOADED, so a button made at PLAYER_LOGIN is picked up.
-- If another addon loaded LibDataBroker-1.1, the launcher also registers a data object, and if LibDBIcon-1.0
-- is loaded it draws the button. Otherwise the launcher draws its own, the same size. No library is embedded.
-- FPLRotationDB.launcher holds { hide, minimapPos } in LibDBIcon's format.
local _, ns = ...
local R = ns.rotation and ns.rotation.R
local U = ns.core and ns.core.U
local L = {}
FPLLauncher = L

local NAME = "ForeverProtLogger"
local BUTTON = "ForeverProtLoggerMinimapButton"
local FALLBACK_ICON = "Interface\\Icons\\Spell_Holy_SealOfFury"

local function db()
    if type(FPLRotationDB) ~= "table" then FPLRotationDB = {} end
    local d = FPLRotationDB.launcher
    if type(d) ~= "table" then
        d = { hide = false, minimapPos = 200 }
        FPLRotationDB.launcher = d
    end
    return d
end

-- Read from the game so the texture is one this client has.
local function icon()
    local fn = (C_Spell and C_Spell.GetSpellTexture) or GetSpellTexture
    if type(fn) == "function" then
        for _, spell in ipairs({ "Holy Shield", "Righteous Fury" }) do
            local ok, tex = pcall(fn, spell)
            if ok and not (issecretvalue and issecretvalue(tex)) and tex ~= nil then return tex end
        end
    end
    return FALLBACK_ICON
end

function L.click(button)
    if button == "RightButton" then
        if type(R) == "table" then
            local shown = R.ui and R.ui.frame and R.ui.frame:IsShown()
            R.command(shown and "hide" or "show", function() end)
            if type(FPLOptions) == "table" and FPLOptions.refresh then FPLOptions.refresh() end
        end
    elseif not (ns.ui and ns.ui.toggle and ns.ui.toggle("settings")) and type(FPLOptions) == "table" then
        FPLOptions.openPage()
    end
end

local function ago(seconds)
    if seconds < 3600 then return math.max(1, math.floor(seconds / 60)) .. " min ago" end
    if seconds < 48 * 3600 then return math.floor(seconds / 3600) .. " h ago" end
    return math.floor(seconds / 86400) .. " days ago"
end

-- How old the installed gear scores are. The score table only names its snapshot, so the age comes from that
-- snapshot's time in the save file.
function L.scoreAge()
    local scores, built = FPLGearScores, nil
    local id = type(scores) == "table" and tonumber(scores.snapshot_id)
    local db = ForeverProtLoggerDB
    if id and type(db) == "table" and type(db.snapshots) == "table" then
        for i = #db.snapshots, 1, -1 do
            local s = db.snapshots[i]
            if type(s) == "table" and tonumber(s.id) == id then built = tonumber(s.time); break end
        end
    end
    local now = type(time) == "function" and time() or nil
    if type(scores) ~= "table" then return "no gear scores"
    elseif built and now and now >= built then return "scores from a snapshot " .. ago(now - built) end
    return "scores from snapshot #" .. tostring(id or "?")
end

-- Built when the tooltip opens.
function L.status()
    local rs = type(FPLRotationDB) == "table" and type(FPLRotationDB.settings) == "table" and FPLRotationDB.settings
    local log = type(FPLSettings) == "table" and FPLSettings.get("autolog")
    return "Pull size " .. tostring(rs and rs.profile or "auto")
        .. ", logging " .. (log == true and "on" or log == "instance" and "in dungeons" or "off")
        .. ", " .. L.scoreAge()
end

-- What needs the player's attention (U.problems: tables set aside, this session's warnings, the PC service), or none.
function L.problems()
    if not (U and U.problems) then return {} end
    local ok, lines = pcall(U.problems)
    return ok and lines or {}
end

function L.tooltip(tt)
    tt:AddLine(NAME)
    local ok, status = pcall(L.status)
    if ok then tt:AddLine(status, 1, 0.82, 0.4, true) end
    for _, line in ipairs(L.problems()) do tt:AddLine(line, 1, 0.38, 0.38, true) end
    tt:AddLine("Left-click: settings", 0.85, 0.85, 0.85)
    tt:AddLine("Right-click: show or hide the rotation panel", 0.85, 0.85, 0.85)
end

-- The launcher's own button, drawn like LibDBIcon's.
local function place(b)
    local angle = math.rad(tonumber(db().minimapPos) or 200)
    local radius = (Minimap:GetWidth() or 140) / 2 + 10
    b:ClearAllPoints()
    b:SetPoint("CENTER", Minimap, "CENTER", math.cos(angle) * radius, math.sin(angle) * radius)
end

local function ownButton()
    local b = CreateFrame("Button", BUTTON, Minimap)
    b:SetSize(31, 31)
    b:SetFrameStrata("MEDIUM")
    b:SetFrameLevel(8)
    b:RegisterForClicks("AnyUp")
    b:RegisterForDrag("LeftButton")
    b:SetHighlightTexture("Interface\\Minimap\\UI-Minimap-ZoomButton-Highlight")
    local overlay = b:CreateTexture(nil, "OVERLAY")
    overlay:SetSize(53, 53)
    overlay:SetTexture("Interface\\Minimap\\MiniMap-TrackingBorder")
    overlay:SetPoint("TOPLEFT")
    local bg = b:CreateTexture(nil, "BACKGROUND")
    bg:SetSize(20, 20)
    bg:SetTexture("Interface\\Minimap\\UI-Minimap-Background")
    bg:SetPoint("TOPLEFT", 7, -5)
    local tex = b:CreateTexture(nil, "ARTWORK")
    tex:SetSize(17, 17)
    tex:SetTexture(icon())
    tex:SetTexCoord(0.05, 0.95, 0.05, 0.95)
    tex:SetPoint("TOPLEFT", 7, -6)
    b.icon = tex
    b:SetScript("OnClick", function(_, mouse) L.click(mouse) end)
    b:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_LEFT")
        L.tooltip(GameTooltip)
        GameTooltip:Show()
    end)
    b:SetScript("OnLeave", function() GameTooltip:Hide() end)
    -- Dragging moves it round the minimap edge (when a minimap addon hasn't taken it over).
    b:SetScript("OnDragStart", function(self)
        self:SetScript("OnUpdate", function()
            local mx, my = Minimap:GetCenter()
            local cx, cy = GetCursorPosition()
            local scale = Minimap:GetEffectiveScale()
            if not (mx and cx and scale) then return end
            db().minimapPos = math.deg(math.atan2(cy / scale - my, cx / scale - mx)) % 360
            place(self)
        end)
    end)
    b:SetScript("OnDragStop", function(self) self:SetScript("OnUpdate", nil) end)
    place(b)
    return b
end

function L.shown() return not db().hide end

function L.setShown(on)
    db().hide = not on
    if L.dbicon then
        if on then L.dbicon:Show(NAME) else L.dbicon:Hide(NAME) end
    elseif L.button then
        L.button:SetShown(on)
    end
end

-- A red icon says the tooltip lists a problem. Problems are only added during a session, so the icon stays red once
-- set. U.notice and U.error call this when a warning arrives after login.
local WARN = { 1, 0.35, 0.35 }

function L.refresh()
    if #L.problems() == 0 then return end
    L.warned = true
    if L.object then L.object.iconR, L.object.iconG, L.object.iconB = WARN[1], WARN[2], WARN[3] end
    if L.button and L.button.icon then L.button.icon:SetVertexColor(WARN[1], WARN[2], WARN[3]) end
end
local tint = L.refresh

function L.build()
    if L.built then return end
    L.built = true
    local stub = LibStub
    local ldb = type(stub) == "table" and stub("LibDataBroker-1.1", true)
    if ldb then
        L.object = ldb:NewDataObject(NAME, {
            type = "launcher", label = NAME, text = "FPL", icon = icon(),
            OnClick = function(_, mouse) L.click(mouse) end,
            OnTooltipShow = function(tt) L.tooltip(tt) end,
        })
    end
    tint()          -- before LibDBIcon draws the button from the object
    local dbicon = type(stub) == "table" and stub("LibDBIcon-1.0", true)
    if dbicon and L.object then
        dbicon:Register(NAME, L.object, db())
        L.dbicon = dbicon
    elseif Minimap then
        L.button = ownButton()
        L.button:SetShown(not db().hide)
    end
    tint()
end

-- Key bindings (Bindings.xml), under Esc > Options > Keybindings > AddOns.
BINDING_HEADER_FPL = NAME
BINDING_NAME_FPL_TOGGLE_PANEL = "Show or hide the rotation panel"
BINDING_NAME_FPL_OPEN_SETTINGS = "Open settings"

-- The addon compartment (named in the .toc).
function FPL_OnAddonCompartmentClick(_, mouse) L.click(mouse) end
function FPL_OnAddonCompartmentEnter(_, frame)
    GameTooltip:SetOwner(frame or UIParent, "ANCHOR_LEFT")
    L.tooltip(GameTooltip)
    GameTooltip:Show()
end
function FPL_OnAddonCompartmentLeave() GameTooltip:Hide() end

-- One chat line, once per account, saying where the settings are. Like every automatic line it shows only in
-- debug mode; it waits for the first login with debug on.
function L.welcome()
    if type(FPLRotationDB) ~= "table" then FPLRotationDB = {} end
    local db = FPLRotationDB
    local debug = type(FPLSettings) == "table" and FPLSettings.get("debug")
    if debug and not db.welcomed then
        db.welcomed = true
        print("|cff7fbfffFPL|r settings: /fpl options, or click the FPL minimap button.")
    end
end

local events = CreateFrame("Frame")
events:RegisterEvent("PLAYER_LOGIN")
events:SetScript("OnEvent", function()
    local ok, err = pcall(L.build)
    if not ok then L.error = tostring(err) end
    L.welcome()
end)
