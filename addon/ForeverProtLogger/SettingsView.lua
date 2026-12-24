-- The addon's settings window: the settings used most, and what advice is installed. It shows Options.lua's own
-- controls, so this window, the complete page under Esc > Options and the /fpl commands can't disagree. It is built when
-- it first opens and reads nothing while closed.
local _, ns = ...
local UI, O = ns.ui, FPLOptions
if not UI or type(O) ~= "table" then return end

local W = 780
local GAP, ICON = 22, 32
local LEFT, RIGHT = 578, 356       -- the height of each column, without the problem lines
local V = {}
ns.settingsPage = V
local win

-- { the control's key in Options.lua, label, line under it }
local COMBAT = {
    { "buttons", "Action highlights", "Mark the recommended button in gold." },
    { "upcoming", "Upcoming actions", "Show two likely next abilities." },
    { "emergency", "Emergency cues", "Mark urgent healing and defense in red." },
    { "use_items", "Worn item cues", "Show when to use a worn trinket or item." },
    { "target_mark", "Target mark", "Mark an enemy worth switching to." },
    { "cleanse_overlay", "Cleanse cue", "Color Cleanse by the effect it can remove." },
}
local DISPLAY = {
    { "shown", "Rotation panel", "Also a right-click on the minimap button." },
    { "item_tooltips", "Item comparisons", "Add advice to equipment tooltips." },
    { "review_popup", "Run review", "Show once after a new report arrives." },
    { "minimap", "Minimap button", "Left-click for settings. Right-click for rotation." },
    { "eui", "Match EllesmereUI style", "Use its font, texture and meter or chat border." },
}

local function sayNote(text) win.message:SetText(text or "") end

local function checks(rows, parent, anchor, width)
    for _, row in ipairs(rows) do
        local c = O.control(row[1])
        if c then
            local get, set = c[6], c[7]
            local box = UI.check(parent, row[2], row[3], get, function(v) set(v); O.refresh() end)
            box:SetPoint("TOPLEFT", anchor, "BOTTOMLEFT", 0, -2)
            box:SetWidth(width)
            if #win.checks % 2 == 0 then
                UI.fill(box, "BACKGROUND", { 0.02, 0.02, 0.02, 0.22 }):SetAllPoints(box)
            end
            win.checks[#win.checks + 1] = box
            anchor = box
        end
    end
    return anchor
end

local function menuItems(options)
    local items = {}
    for i, o in ipairs(options) do items[i] = { value = o[1], text = o[2] } end
    return items
end

local function statusRow(parent, icon, title, anchor, width)
    local row = CreateFrame("Frame", nil, parent)
    row:SetSize(width, 44)
    row:SetPoint("TOPLEFT", anchor, "BOTTOMLEFT", 0, -4)
    row.icon = UI.icon(row, ICON, true)
    row.icon:SetPoint("LEFT", 3, 0)
    row.icon:SetTexture(icon)
    row.title = UI.text(row, "body")
    row.title:SetPoint("TOPLEFT", row.icon, "TOPRIGHT", 11, -1)
    row.title:SetText(title)
    row.sub = UI.text(row, "small", UI.C.muted)
    row.sub:SetPoint("BOTTOMLEFT", row.icon, "BOTTOMRIGHT", 11, 1)
    return row
end

local function capital(s) return (s:gsub("^%l", string.upper)) end

-- What the installed tables say about themselves. Whether newer advice waits on disk can't be known before a /reload.
local function paintStatus()
    local launcher = type(FPLLauncher) == "table" and FPLLauncher or {}
    local lines = launcher.problems and launcher.problems() or {}
    local first = O.firstRun()
    if first then lines = { first } end
    win.advice.sub:SetText(first and "None installed" or capital(launcher.scoreAge and launcher.scoreAge() or "installed"))
    local review = ns.runReview and ns.runReview.data and ns.runReview.data()
    win.review.sub:SetText(review and "Available: " .. tostring(review.zone or "last run") or "None installed")
    win.openReview:SetShown(review ~= nil)
    win.problems:SetText(table.concat(lines, "\n"))
    win:SetBodyHeight(math.max(LEFT, RIGHT + UI.textHeight(win.problems, win.column)))
end

local function paint()
    for _, box in ipairs(win.checks) do box:Refresh() end
    win.logging:Refresh()
    paintStatus()
end

local function build()
    win = UI.window("settings", { title = "Settings", glyph = "tune", width = W })
    V.frame, win.checks = win, {}
    win:SetCount(O.version() or "")
    local body = win.body
    local half = body:GetWidth() / 2
    local width = half - 2 * GAP
    win.column = width
    local split = body:CreateTexture(nil, "BORDER")
    split:SetColorTexture(1, 1, 1, 0.1)
    split:SetWidth(1)
    split:SetPoint("TOP")
    split:SetPoint("BOTTOM")

    local function section(glyph, text, anchor, x)
        local head = UI.section(body, glyph, text)
        if anchor then head:SetPoint("TOPLEFT", anchor, "BOTTOMLEFT", 0, -14)
        else head:SetPoint("TOPLEFT", x, -16) end
        head:SetWidth(width)
        return head
    end
    local last = checks(COMBAT, body, section("cross", "Combat", nil, GAP), width)
    win.consumables = UI.link(body, "Consumable reminders", function() UI.open("consumables") end)
    win.consumables:SetPoint("TOPLEFT", last, "BOTTOMLEFT", 0, -6)
    checks(DISPLAY, body, section("gear", "Display", win.consumables), width)

    local right = section("notes", "Recording", nil, half + GAP)
    local label = UI.text(body, "body")
    label:SetPoint("TOPLEFT", right, "BOTTOMLEFT", 0, -14)
    label:SetText("Combat logging")
    local log = O.control("autolog")
    win.logging = UI.menu(body, menuItems(log.options), log[6], function(v) log[7](v); O.refresh() end)
    win.logging:SetPoint("LEFT", label, "RIGHT", 14, 0)
    local about = UI.text(body, "body", UI.C.muted)
    about:SetPoint("TOPLEFT", label, "BOTTOMLEFT", 0, -16)
    about:SetWidth(width)
    about:SetText("Detailed analysis stays on the PC. No prompts during combat.")

    local status = section("check", "Advice status", about)
    win.advice = statusRow(body, UI.spellTexture("Holy Shield"), "Rotation and gear", status, width)
    win.review = statusRow(body, "Interface\\Icons\\INV_Misc_Book_09", "Run review", win.advice, width)
    win.fresh = statusRow(body, UI.spellTexture("Devotion Aura"), "New advice", win.review, width)
    win.fresh.sub:SetText("Loads at the next /reload or login")
    win.openReview = UI.link(body, "Open latest review", function() UI.open("review") end)
    win.openReview:SetPoint("TOPLEFT", win.fresh, "BOTTOMLEFT", 0, -6)
    win.problems = UI.text(body, "small", UI.C.bad)
    win.problems:SetPoint("TOPLEFT", win.openReview, "BOTTOMLEFT", 0, -8)

    win:SetFooter(40)
    local reset = O.control("reset")
    win.reset = UI.link(win.footer, "Reset panel position", function() reset.run() end)
    win.reset:SetPoint("LEFT", GAP, 0)
    win.all = UI.link(win.footer, "All settings", function() O.openPage(sayNote) end)
    win.all:SetPoint("RIGHT", -GAP, 0)
    win.message = UI.text(win.footer, "small", UI.C.muted)
    win.message:SetPoint("CENTER")
    win.OnOpen = function() sayNote(); paint() end
    return win
end

function V.refresh()
    if win and win:IsShown() then paint() end
end

UI.register("settings", function()
    local page = win or build()
    page:Open()
    return page
end)
