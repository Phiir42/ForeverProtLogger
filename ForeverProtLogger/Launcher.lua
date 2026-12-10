-- The minimap button: left-click opens the settings page, right-click shows or hides the rotation display.
-- EllesmereUIMinimap gathers every named Button on the Minimap that is at least 20 px wide and whose name doesn't
-- end in a digit (or starts with "LibDBIcon10_") into its addon button group, so either kind of button below folds
-- into it. It scans at its login apply, again one frame after the first PLAYER_ENTERING_WORLD, and after
-- each ADDON_LOADED, so a button made at PLAYER_LOGIN is found. When another addon has loaded LibDataBroker-1.1 the launcher is also a data object (for data bars such
-- as EllesmereUI's), and when LibDBIcon-1.0 is loaded it draws the button; otherwise the addon draws its own, the
-- same size and shape. No library is embedded. The .toc also names the click functions for the addon compartment.
-- Its state (hidden, angle on the minimap) is FPLRotationDB.launcher, in LibDBIcon's format.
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

-- Holy Shield's (or Righteous Fury's) icon from the game, so it exists on this client.
local function icon()
    local fn = (C_Spell and C_Spell.GetSpellTexture) or GetSpellTexture
    if type(fn) == "function" then
        for _, spell in ipairs({ "Holy Shield", "Righteous Fury" }) do
            local ok, tex = pcall(fn, spell)
            if ok and tex ~= nil and not (issecretvalue and issecretvalue(tex)) then return tex end
        end
    end
    return FALLBACK_ICON
end

function L.click(button)
    if button == "RightButton" then
        if type(FPLRotation) == "table" then
            local shown = FPLRotation.ui and FPLRotation.ui.frame and FPLRotation.ui.frame:IsShown()
            FPLRotation.command(shown and "hide" or "show", function() end)
            if type(FPLOptions) == "table" and FPLOptions.refresh then FPLOptions.refresh() end
        end
    elseif type(FPLOptions) == "table" then
        FPLOptions.open()
    end
end

local function ago(seconds)
    if seconds < 3600 then return math.max(1, math.floor(seconds / 60)) .. " min ago" end
    if seconds < 48 * 3600 then return math.floor(seconds / 3600) .. " h ago" end
    return math.floor(seconds / 86400) .. " days ago"
end

-- One status line, worked out when the tooltip opens: the pull size setting, where combat logging is on, and how
-- old the snapshot behind the gear scores is (the score table names its snapshot; the snapshot has the time).
function L.status()
    local parts = {}
    local rs = type(FPLRotationDB) == "table" and type(FPLRotationDB.settings) == "table" and FPLRotationDB.settings
    parts[1] = "Pull size " .. tostring(rs and rs.profile or "auto")
    local log = type(FPLSettings) == "table" and FPLSettings.get("autolog")
    parts[2] = "logging " .. (log == true and "on" or log == "instance" and "in dungeons" or "off")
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
    if type(scores) ~= "table" then parts[3] = "no gear scores"
    elseif built and now and now >= built then parts[3] = "scores from a snapshot " .. ago(now - built)
    else parts[3] = "scores from snapshot #" .. tostring(id or "?") end
    return table.concat(parts, ", ")
end

function L.tooltip(tt)
    tt:AddLine(NAME)
    local ok, status = pcall(L.status)
    if ok then tt:AddLine(status, 1, 0.82, 0.4, true) end
    tt:AddLine("Left-click: settings", 0.85, 0.85, 0.85)
    tt:AddLine("Right-click: show or hide the rotation display", 0.85, 0.85, 0.85)
end

-- The addon's own button, drawn like LibDBIcon's.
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
    local dbicon = type(stub) == "table" and stub("LibDBIcon-1.0", true)
    if dbicon and L.object then
        dbicon:Register(NAME, L.object, db())
        L.dbicon = dbicon
    elseif Minimap then
        L.button = ownButton()
        L.button:SetShown(not db().hide)
    end
end

-- The addon compartment (named in the .toc).
function FPL_OnAddonCompartmentClick(_, mouse) L.click(mouse) end
function FPL_OnAddonCompartmentEnter(_, frame)
    GameTooltip:SetOwner(frame or UIParent, "ANCHOR_LEFT")
    L.tooltip(GameTooltip)
    GameTooltip:Show()
end
function FPL_OnAddonCompartmentLeave() GameTooltip:Hide() end

local events = CreateFrame("Frame")
events:RegisterEvent("PLAYER_LOGIN")
events:SetScript("OnEvent", function()
    local ok, err = pcall(L.build)
    if not ok then L.error = tostring(err) end
end)
