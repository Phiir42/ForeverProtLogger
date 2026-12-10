-- The settings page in Esc > Options > AddOns > ForeverProtLogger. It holds no logic of its own: each control
-- reads the saved setting and changes it through the command that /fpl uses for it, so a change here does exactly
-- what the command does, live where the command is. The game's Settings API draws the page (proxy settings, as
-- the Forever addons Aegis Instance Journal and ProfessionShoppingList use them on this client); without it, an
-- older interface options panel with the on/off settings.
local O = {}
FPLOptions = O

local NAME = "ForeverProtLogger"
local PROFILES = { { "auto", "Auto (count the enemies)" }, { "boss", "Boss" }, { "1", "1 attacker" },
    { "2-4", "2-4 attackers" }, { "5+", "5+ attackers" } }
local AUTOLOG = { { "on", "All zones" }, { "instance", "Dungeons and raids" }, { "off", "Off (use /combatlog)" } }

local function silent() end

local function rotationSettings()
    local db = FPLRotationDB
    return type(db) == "table" and type(db.settings) == "table" and db.settings or {}
end

-- /fpl rotation <arg> [value], without its chat line: the control shows the result.
local function rotation(arg, value)
    if type(FPLRotation) == "table" and type(FPLRotation.command) == "function" then
        FPLRotation.command(arg, silent, value)
    end
end

-- Any other /fpl command, through the slash command itself (it prints its usual answer).
local function fpl(msg)
    local handler = SlashCmdList and SlashCmdList.FPL
    if type(handler) == "function" then handler(msg) end
end

local function main(key)
    return type(FPLSettings) == "table" and FPLSettings.get(key) or nil
end

-- Each control: kind, variable, label, tooltip, default, getter, setter (and options or slider bounds).
O.CONTROLS = {
    { header = "Rotation display", text = "The panel with the next ability. Drag it to move it." },
    { "check", "shown", "Show the rotation display", "The panel with the next ability and the priority list.", true,
        function() return rotationSettings().shown ~= false end,
        function(v) rotation(v and "show" or "hide") end },
    { "check", "locked", "Lock its position", "A locked display can't be dragged.", false,
        function() return rotationSettings().locked == true end,
        function(v) if (rotationSettings().locked == true) ~= v then rotation("lock") end end },
    { "check", "fade", "Fade out of combat", "60% opacity out of combat while no enemy is targeted.", true,
        function() return rotationSettings().fade ~= false end,
        function(v) if (rotationSettings().fade ~= false) ~= v then rotation("fade") end end },
    { "slider", "scale", "Scale", "The display's size.", 1,
        function() return tonumber(rotationSettings().scale) or 1 end,
        function(v) rotation("scale", math.floor(v * 100 + 0.5) / 100) end, min = 0.5, max = 2, step = 0.05 },
    { "button", "reset", "Reset position", "Moves the display back to its starting place.", "Reset",
        run = function() rotation("reset") end },
    { "dropdown", "profile", "Pull size", "Which order the display follows. Auto counts the enemies on your threat table.",
        "auto", function() return rotationSettings().profile or "auto" end,
        function(v) rotation(v) end, options = PROFILES },
    { "check", "buttons", "Glow on the action bars",
        "The proc glow on the next ability's buttons, and on the self-buffs out of combat.", true,
        function() return rotationSettings().buttons ~= false end,
        function(v) if (rotationSettings().buttons ~= false) ~= v then rotation("buttons") end end },
    { header = "Logging", text = "What the addon records for the gear scores and the rotation model on your PC." },
    { "dropdown", "autolog", "Combat logging", "Where the addon switches the game's combat log on.", "on",
        function()
            local v = main("autolog")
            return v == true and "on" or v == "instance" and "instance" or "off"
        end,
        function(v) fpl("autolog " .. v) end, options = AUTOLOG },
    { "check", "threat", "Threat samples in pulls", "Record your threat on the target during each pull.", true,
        function() return main("threat") == true end,
        function(v) fpl("threat " .. (v and "on" or "off")) end },
    { header = "Other", text = "The minimap button and troubleshooting." },
    { "check", "minimap", "Minimap button",
        "The button on the minimap, or in EllesmereUI's minimap button group.", true,
        function() return type(FPLLauncher) == "table" and FPLLauncher.shown() or false end,
        function(v) if type(FPLLauncher) == "table" then FPLLauncher.setShown(v) end end },
    { "check", "debug", "Debug mode", "Prints the automatic messages and allows /fpl probe and /fpl errors.", false,
        function() return main("debug") == true end,
        function(v) fpl("debug " .. (v and "on" or "off")) end },
}

function O.version()
    local fn = (C_AddOns and C_AddOns.GetAddOnMetadata) or GetAddOnMetadata
    local ok, v = pcall(fn, NAME, "Version")
    return ok and type(v) == "string" and v or nil
end

-- Tells the open page that settings changed elsewhere (a /fpl command, the minimap button), so its controls
-- read them again. Only after a command, never on a timer.
function O.refresh()
    if not (O.category and type(Settings) == "table" and type(Settings.NotifyUpdate) == "function") then return end
    for _, c in ipairs(O.CONTROLS) do
        if c[2] and c[1] ~= "button" then pcall(Settings.NotifyUpdate, "FPL_" .. c[2]) end
    end
end

local function varType(kind)
    local t = Settings.VarType
    if kind == "slider" then return t and t.Number or "number" end
    if kind == "dropdown" then return t and t.String or "string" end
    return t and t.Boolean or "boolean"
end

-- The page in the game's Settings API.
local function buildSettings()
    local category, layout = Settings.RegisterVerticalLayoutCategory(NAME)
    local headers = layout and type(CreateSettingsListSectionHeaderInitializer) == "function"
    if headers then
        layout:AddInitializer(CreateSettingsListSectionHeaderInitializer(NAME .. " " .. (O.version() or ""),
            "Gear scores in item tooltips and a rotation display for Protection paladins."))
    end
    for _, c in ipairs(O.CONTROLS) do
        if c.header then
            -- The description is the header's tooltip where the client draws one.
            if headers then layout:AddInitializer(CreateSettingsListSectionHeaderInitializer(c.header, c.text)) end
        elseif c[1] == "button" then
            if layout and type(CreateSettingsButtonInitializer) == "function" then
                layout:AddInitializer(CreateSettingsButtonInitializer(c[3], c[5], c.run, c[4], true))
            end
        else
            local kind, var, label, tip, default, get, set = c[1], c[2], c[3], c[4], c[5], c[6], c[7]
            local setting = Settings.RegisterProxySetting(category, "FPL_" .. var, varType(kind), label, default, get, set)
            if kind == "check" then
                Settings.CreateCheckbox(category, setting, tip)
            elseif kind == "slider" and Settings.CreateSlider and Settings.CreateSliderOptions then
                local options = Settings.CreateSliderOptions(c.min, c.max, c.step)
                local labels = type(MinimalSliderWithSteppersMixin) == "table" and MinimalSliderWithSteppersMixin.Label
                if labels and labels.Right and options.SetLabelFormatter then
                    options:SetLabelFormatter(labels.Right, function(v) return string.format("%.2f", v) end)
                end
                Settings.CreateSlider(category, setting, options, tip)
            elseif kind == "dropdown" and Settings.CreateDropdown and Settings.CreateControlTextContainer then
                local choices = c.options
                Settings.CreateDropdown(category, setting, function()
                    local container = Settings.CreateControlTextContainer()
                    for _, o in ipairs(choices) do container:Add(o[1], o[2]) end
                    return container:GetData()
                end, tip)
            end
        end
    end
    Settings.RegisterAddOnCategory(category)
    O.category = category
end

-- The older interface options panel: the on/off settings as boxes, the rest named with their commands.
local function buildLegacy()
    local panel = CreateFrame("Frame", "FPLOptionsPanel", UIParent)
    panel.name = NAME
    local title = panel:CreateFontString(nil, "ARTWORK", "GameFontNormalLarge")
    title:SetPoint("TOPLEFT", 16, -16)
    title:SetText(NAME .. " " .. (O.version() or ""))
    local y = -48
    local boxes = {}
    for _, c in ipairs(O.CONTROLS) do
        if c[1] == "button" then
            local b = CreateFrame("Button", nil, panel, "UIPanelButtonTemplate")
            b:SetSize(140, 22)
            b:SetPoint("TOPLEFT", 20, y)
            b:SetText(c[3])
            b:SetScript("OnClick", c.run)
            y = y - 30
        elseif c[1] == "check" then
            local box = CreateFrame("CheckButton", nil, panel, "UICheckButtonTemplate")
            box:SetPoint("TOPLEFT", 16, y)
            local label = panel:CreateFontString(nil, "ARTWORK", "GameFontHighlight")
            label:SetPoint("LEFT", box, "RIGHT", 4, 0)
            label:SetText(c[3])
            local get, set = c[6], c[7]
            box:SetScript("OnClick", function(b) set(b:GetChecked() and true or false) end)
            boxes[#boxes + 1] = { box = box, get = get }
            y = y - 28
        end
    end
    local hint = panel:CreateFontString(nil, "ARTWORK", "GameFontHighlightSmall")
    hint:SetPoint("TOPLEFT", 16, y - 8)
    hint:SetJustifyH("LEFT")
    hint:SetText("Scale: /fpl rotation scale <0.5-2>. Pull size: /fpl rotation auto|boss|1|2-4|5+.\n"
        .. "Combat logging: /fpl autolog on|instance|off.")
    panel:SetScript("OnShow", function()
        for _, b in ipairs(boxes) do b.box:SetChecked(b.get() and true or false) end
    end)
    InterfaceOptions_AddCategory(panel)
    O.panel = panel
end

function O.build()
    if O.category or O.panel then return end
    if type(Settings) == "table" and Settings.RegisterVerticalLayoutCategory and Settings.RegisterProxySetting
        and Settings.CreateCheckbox and Settings.RegisterAddOnCategory then
        buildSettings()
    elseif type(InterfaceOptions_AddCategory) == "function" then
        buildLegacy()
    end
end

-- /fpl options: opens the page. The game doesn't allow that in combat.
function O.open(say)
    say = say or print
    local ok, err = pcall(O.build)
    if not ok then say("|cffff6060options page failed:|r " .. tostring(err)); return end
    if InCombatLockdown and InCombatLockdown() then say("the options page opens out of combat."); return end
    if O.category and Settings.OpenToCategory then
        Settings.OpenToCategory(O.category:GetID())
    elseif O.panel and type(InterfaceOptionsFrame_OpenToCategory) == "function" then
        InterfaceOptionsFrame_OpenToCategory(O.panel)
        InterfaceOptionsFrame_OpenToCategory(O.panel)   -- the first call can land on the wrong page
    else
        say("this client has no options page for addons: use /fpl help.")
    end
end

local events = CreateFrame("Frame")
events:RegisterEvent("PLAYER_LOGIN")
events:SetScript("OnEvent", function()
    local ok, err = pcall(O.build)
    if not ok then O.error = tostring(err) end
end)
