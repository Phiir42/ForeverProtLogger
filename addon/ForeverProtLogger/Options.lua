-- The complete settings page (Esc > Options > AddOns). SettingsView.lua shows the settings used most in the addon's own
-- window, from the same controls. Each control reads the saved setting and changes it through
-- the same /fpl command, so the page and chat can't disagree. Proxy settings are how other Forever addons
-- (Aegis Instance Journal, ProfessionShoppingList) use the Settings API on this client. Clients without
-- it get the old interface options panel with the checkboxes.
local _, ns = ...
local R = ns.rotation and ns.rotation.R
local O = {}
FPLOptions = O

local NAME = "ForeverProtLogger"
local PROFILES = { { "auto", "Auto (count mobs)" }, { "boss", "Boss" }, { "1", "1 mob" },
    { "2-4", "2-4 mobs" }, { "5+", "5+ mobs" } }
local AUTOLOG = { { "on", "All zones" }, { "instance", "Dungeons and raids" }, { "off", "Off (use /combatlog)" } }

local function silent() end

-- Rotation.lua's reader of the saved panel settings. Without Rotation.lua the saved table is read here, so
-- the controls still show the saved values.
local function rotationSettings()
    if type(R) == "table" and type(R.savedSettings) == "function" then return R.savedSettings() end
    local db = FPLRotationDB
    return type(db) == "table" and type(db.settings) == "table" and db.settings or {}
end

-- /fpl rotation <arg> [value], without its chat line: the control shows the result.
local function rotation(arg, value)
    if type(R) == "table" and type(R.command) == "function" then
        R.command(arg, silent, value)
    end
end

-- Any other /fpl command, through the slash command itself (it prints its usual answer).
local function fpl(msg)
    local handler = SlashCmdList and SlashCmdList.FPL
    if type(handler) == "function" then handler(msg) end
end

local function main(key)
    if type(FPLSettings) ~= "table" then return nil end
    return FPLSettings.get(key)
end

-- The switches that no other file writes, by their key in the panel's saved settings: on unless saved as false. The
-- combat display reads upcoming, Nameplates.lua target_mark, StunCue.lua stun_cue, ItemScores.lua item_tooltips and
-- RunReview.lua review_popup.
local SWITCHES = { upcoming = "likely next abilities", target_mark = "mark on the enemy to switch to",
    stun_cue = "Hammer of Justice on enemy casts",
    item_tooltips = "item comparisons in tooltips", review_popup = "run review opening by itself" }

function O.on(key) return rotationSettings()[key] ~= false end

-- Turns a switch on or off, or over when `on` is nil, and says so. Used by its control and by its /fpl command.
function O.set(key, on, say)
    local saved = ns.rotation and ns.rotation.settings
    if not SWITCHES[key] or type(saved) ~= "function" then return end
    if on == nil then on = not O.on(key) end
    saved()[key] = on
    if R then R.dirty = true end
    if say then say(SWITCHES[key] .. ": " .. (on and "on" or "off")) end
end

-- Each control: kind, variable, label, tooltip, default, getter, setter (and options or slider bounds).
O.CONTROLS = {
    { header = "Rotation panel", text = "Shows the next ability. Drag it to move it." },
    { "check", "shown", "Show the rotation panel", "The next ability and the priority list.", true,
        function() return rotationSettings().shown ~= false end,
        function(v) rotation(v and "show" or "hide") end },
    { "check", "locked", "Lock position", "Stops the panel from being dragged.", false,
        function() return rotationSettings().locked == true end,
        function(v) if (rotationSettings().locked == true) ~= v then rotation("lock") end end },
    { "check", "fade", "Fade out of combat", "60% opacity out of combat with no enemy targeted.", true,
        function() return rotationSettings().fade ~= false end,
        function(v) if (rotationSettings().fade ~= false) ~= v then rotation("fade") end end },
    { "slider", "scale", "Scale", "Panel size.", 1,
        function() return tonumber(rotationSettings().scale) or 1 end,
        function(v) rotation("scale", math.floor(v * 100 + 0.5) / 100) end, min = 0.5, max = 2, step = 0.05 },
    { "check", "eui", "Match EllesmereUI style",
        "Use EllesmereUI's font and colours. Match the Forever border of Damage Meters or Chat when available.", false,
        function() return rotationSettings().eui == true end,
        function(v) if (rotationSettings().eui == true) ~= v then rotation("eui") end end },
    { "check", "compact", "Compact", "Shows the next actions only. Turn off for the ability list and details.", true,
        function() return rotationSettings().compact == true end,
        function(v) if (rotationSettings().compact == true) ~= v then rotation("compact") end end },
    { "check", "upcoming", "Upcoming actions", "Shows the two abilities that likely follow the next one.", true,
        function() return O.on("upcoming") end, function(v) O.set("upcoming", v) end },
    { "check", "prep", "Prep reminders",
        "Show the consumables you ticked in the checklist while you are out of combat, even when alone. In a dungeon, also "
            .. "show when to change a trinket.", true,
        function() return rotationSettings().prep ~= false end,
        function(v) if (rotationSettings().prep ~= false) ~= v then rotation("prep") end end },
    { "button", "missing", "Missing consumables", "List useful consumables missing from your bags.", "Show list",
        run = function()
            local ok, lines = pcall(R.missingConsumables)
            ns.core.UI.showLines("Missing consumables", ok and lines or { "Could not read consumables." })
        end },
    { "check", "talents", "Talent hint",
        "Out of combat, names the next talent of your PC's order while a point it expects is unspent.", true,
        function() return rotationSettings().talents ~= false end,
        function(v) if (rotationSettings().talents ~= false) ~= v then rotation("talents") end end },
    { "slider", "rows", "Abilities shown", "How many abilities the list shows, from the top, with Compact off.", 8,
        function() return tonumber(rotationSettings().rows) or 8 end,
        function(v) rotation("rows", math.floor(v + 0.5)) end, min = 3, max = 8, step = 1, format = "%d" },
    -- 200 stands for Auto: the slider has no room for a word.
    { "slider", "width", "Width",
        "The panel's smallest width. Auto fits the text, and longer text still widens the panel.", 200,
        function() return tonumber(rotationSettings().width) or 200 end,
        function(v)
            v = math.floor(v / 10 + 0.5) * 10
            rotation("width", v < 220 and "auto" or v)
        end, min = 200, max = 420, step = 10, format = function(v) return v < 220 and "Auto" or tostring(v) end },
    { "button", "reset", "Reset position", "Moves the panel back to where it started and sets the width to Auto.", "Reset",
        run = function() rotation("reset"); O.refresh() end },
    { "dropdown", "objective", "Rotation objective", "Auto adapts to your health, enemy level, mana and party threat.",
        "auto", function() return rotationSettings().objective or "auto" end,
        function(v) rotation("objective", v) end, options = { { "auto", "Auto" }, { "speed", "Speed" },
            { "sustain", "Sustain" }, { "threat", "Threat" }, { "survival", "Survival" } } },
    { "dropdown", "profile", "Pull size", "Which priority list to follow. Auto counts the mobs attacking you.",
        "auto", function() return rotationSettings().profile or "auto" end,
        function(v) rotation(v) end, options = PROFILES,
        -- Only the pull sizes the installed rotation data has; the command refuses the others.
        choices = function()
            local ok, list = pcall(function() return R.choices() end)
            return ok and type(list) == "table" and #list > 0 and list or PROFILES
        end },
    { "check", "buttons", "Glow on action bars",
        "Lights up the next ability's buttons, and missing buffs out of combat.", true,
        function() return rotationSettings().buttons ~= false end,
        function(v) if (rotationSettings().buttons ~= false) ~= v then rotation("buttons") end end },
    { "check", "emergency", "Emergency cues",
        "Tints Templar's Bulwark, Lay on Hands, Divine Shield or Holy Light on your bars while your health is under the share where it pays.",
        true, function() return rotationSettings().emergency ~= false end,
        function(v) if (rotationSettings().emergency ~= false) ~= v then rotation("emergency") end end },
    { "check", "health_potion", "Health potion cue",
        "In a pull, shows your best healing potion over the panel and tints its button red while your health is under 30%, if you carry one and it is ready.",
        true, function() return rotationSettings().health_potion ~= false end,
        function(v) if (rotationSettings().health_potion ~= false) ~= v then rotation("healthpotion") end end },
    { "check", "mana_potion", "Mana potion cue",
        "The same in blue for a mana potion while your mana is under 20%, which can use up all you carry in one dungeon. It shares the healing potion's cooldown.",
        false, function() return rotationSettings().mana_potion == true end,
        function(v) if (rotationSettings().mana_potion == true) ~= v then rotation("manapotion") end end },
    { "check", "use_items", "Worn item cues",
        "Shows a worn item with a use effect, such as Chained Essence of Eranikus, when it is ready and the pull is worth it.",
        true, function() return rotationSettings().use_items ~= false end,
        function(v) if (rotationSettings().use_items ~= false) ~= v then rotation("useitems") end end },
    { "check", "target_mark", "Target mark",
        "Marks the nameplate of an enemy worth switching to. Red means that it attacks your healer. In dungeons the mark shows the spell that brings the enemy back.", true,
        function() return O.on("target_mark") end, function(v) O.set("target_mark", v) end },
    { "check", "stun_cue", "Stun cue",
        "In a pull, shows Hammer of Justice in blue while it is ready and an enemy in reach casts a spell. Its icon stands at the right of that enemy's nameplate, and the button turns blue while that enemy is your target. Bosses are left out, because most are immune.",
        true, function() return O.on("stun_cue") end, function(v) O.set("stun_cue", v) end },
    { "check", "cleanse_overlay", "Cleanse button colour",
        "Colours your Cleanse button while you or a party member has a magic, poison or disease effect it removes: blue, green or brown.",
        true, function() return rotationSettings().cleanse_overlay ~= false end,
        function(v) if (rotationSettings().cleanse_overlay ~= false) ~= v then rotation("cleanse") end end },
    { header = "Logging", text = "What gets recorded for the scores on your PC." },
    { "dropdown", "autolog", "Combat logging", "Where to turn the combat log on.", "on",
        function()
            local v = main("autolog")
            return v == true and "on" or v == "instance" and "instance" or "off"
        end,
        function(v) fpl("autolog " .. v) end, options = AUTOLOG },
    { "check", "threat", "Record threat", "Record your threat on the target in each pull.", true,
        function() return main("threat") == true end,
        function(v) fpl("threat " .. (v and "on" or "off")) end },
    { header = "Gear scores", text = "Lines the addon adds to item tooltips." },
    { "check", "item_tooltips", "Item comparisons", "Adds the scores and the comparison with your gear to equipment tooltips.",
        true, function() return O.on("item_tooltips") end, function(v) O.set("item_tooltips", v) end },
    { "check", "armor_warning", "Warn on cloth, leather and mail",
        "Marks armor of a lighter type than plate as meant for other classes, whatever its score.", true,
        function() return main("armor_warning") ~= false end,
        function(v) fpl("armor " .. (v and "on" or "off")) end },
    { header = "Other", text = "The run review, the minimap button and troubleshooting." },
    { "check", "review_popup", "Run review",
        "Opens the review of a dungeon run once, out of combat and outside the dungeon. /fpl review opens it at any time.",
        true, function() return O.on("review_popup") end, function(v) O.set("review_popup", v) end },
    { "check", "minimap", "Minimap button",
        "On the minimap, or in EllesmereUI's button group.", true,
        function() return type(FPLLauncher) == "table" and FPLLauncher.shown() or false end,
        function(v) if type(FPLLauncher) == "table" then FPLLauncher.setShown(v) end end },
    { "check", "debug", "Debug mode", "Prints automatic messages, and allows /fpl probe and /fpl errors.", false,
        function() return main("debug") == true end,
        function(v) fpl("debug " .. (v and "on" or "off")) end },
}

-- One line for a first run: what to do on the PC when no scores or rotation table are installed.
function O.firstRun()
    if FPLGearScores == nil and FPLRotationData == nil then
        return "Nothing from your PC yet: run pipeline\\fpl_refresh.py there, then /reload."
    end
end

function O.version()
    local fn = (C_AddOns and C_AddOns.GetAddOnMetadata) or GetAddOnMetadata
    local ok, v = pcall(fn, NAME, "Version")
    return ok and type(v) == "string" and v or nil
end

-- The control of a setting, for SettingsView.lua.
function O.control(var)
    for _, c in ipairs(O.CONTROLS) do
        if c[2] == var and not c.header then return c end
    end
end

-- Called after a /fpl command or a minimap click, so an open page shows the new values.
function O.refresh()
    if ns.settingsPage then ns.settingsPage.refresh() end
    if ns.rotationPage then ns.rotationPage.refresh() end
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

local function buildSettings()
    local category, layout = Settings.RegisterVerticalLayoutCategory(NAME)
    local headers = layout and type(CreateSettingsListSectionHeaderInitializer) == "function"
    if headers then
        layout:AddInitializer(CreateSettingsListSectionHeaderInitializer(NAME .. " " .. (O.version() or "")))
        local first = O.firstRun()
        if first then layout:AddInitializer(CreateSettingsListSectionHeaderInitializer(first)) end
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
                    local format = c.format or "%.2f"
                    options:SetLabelFormatter(labels.Right, function(v)
                        return type(format) == "function" and format(v) or string.format(format, v)
                    end)
                end
                Settings.CreateSlider(category, setting, options, tip)
            elseif kind == "dropdown" and Settings.CreateDropdown and Settings.CreateControlTextContainer then
                local choices = c.options
                Settings.CreateDropdown(category, setting, function()
                    local container = Settings.CreateControlTextContainer()
                    local list = c.choices and c.choices() or choices
                    for _, o in ipairs(list) do container:Add(o[1], o[2]) end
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
    local first = O.firstRun()
    if first then
        local line = panel:CreateFontString(nil, "ARTWORK", "GameFontHighlight")
        line:SetPoint("TOPLEFT", 16, -40)
        line:SetText(first)
        y = y - 20
    end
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
    hint:SetText("Scale: /fpl rotation scale <0.5-2>. Width: /fpl rotation width <220-420|auto>.\n"
        .. "Abilities shown: /fpl rotation rows <3-8>. Pull size: /fpl rotation auto|boss|1|2-4|5+.\n"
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

-- /fpl options: the addon's own window, or the game's page without it.
function O.open(say)
    if ns.ui and ns.ui.open and ns.ui.open("settings") ~= false then return end
    O.openPage(say)
end

-- The complete page. The game doesn't open it in combat.
function O.openPage(say)
    say = say or print
    local ok, err = pcall(O.build)
    if not ok then say("|cffff6060settings page failed:|r " .. tostring(err)); return end
    if InCombatLockdown and InCombatLockdown() then say("the settings page opens after combat."); return end
    if O.category and Settings.OpenToCategory then
        Settings.OpenToCategory(O.category:GetID())
    elseif O.panel and type(InterfaceOptionsFrame_OpenToCategory) == "function" then
        InterfaceOptionsFrame_OpenToCategory(O.panel)
        InterfaceOptionsFrame_OpenToCategory(O.panel)   -- the first call can land on the wrong page
    else
        say("no settings page on this client: use /fpl help.")
    end
end

local events = CreateFrame("Frame")
events:RegisterEvent("PLAYER_LOGIN")
events:SetScript("OnEvent", function()
    local ok, err = pcall(O.build)
    if not ok then O.error = tostring(err) end
end)
