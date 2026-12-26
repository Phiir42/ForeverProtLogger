-- ForeverProtLogger: the review of the last dungeon run. The PC writes it (pipeline/run_review.py, RunReviewData.lua,
-- the global FPLRunReview) about 35 minutes after the run's last pull and installs it; the client loads it at the
-- next /reload or login. The page opens by itself once per run, out of combat and outside an instance, unless that is
-- switched off, and `/fpl review` opens it again. It reads nothing in combat and registers one event.
local _, ns = ...
local UI = ns.ui
local RV = {}
ns.runReview = RV

RV.FORMAT = 1           -- TABLE_FORMATS["FPLRunReview"] in pipeline/generated.py
local WIDTH, COLUMN, BARS, GAP = 780, 352, 84, 12
local LOW = 30          -- percent of health; a lower bar is red (the healing potion cue's share)

local function secret(v) return issecretvalue ~= nil and issecretvalue(v) end

-- The installed review when it is a table this version can read, else nil.
function RV.data()
    local t = FPLRunReview
    if type(t) ~= "table" or (t.format ~= nil and t.format ~= RV.FORMAT) then return nil end
    if type(t.id) ~= "string" or type(t.lines) ~= "table" then return nil end
    return t
end

local function db()
    if type(FPLRotationDB) ~= "table" then FPLRotationDB = {} end
    return FPLRotationDB
end

local function settings()
    local s = db().settings
    return type(s) == "table" and s or {}
end

-- "18 pulls  ·  37 min  ·  1 death"
function RV.summary(t)
    local deaths = tonumber(t.deaths) or 0
    local parts = { t.pulls == 1 and "1 pull" or tostring(t.pulls or "?") .. " pulls" }
    if tonumber(t.minutes) then parts[#parts + 1] = t.minutes .. " min" end
    if deaths > 0 then parts[#parts + 1] = deaths == 1 and "1 death" or deaths .. " deaths" end
    return table.concat(parts, "  ·  ")
end

-- The changes to try as { title, where, text }, one per pull size. A table written before `steps` has only sentences.
function RV.steps(t)
    local out = {}
    if type(t.steps) == "table" then
        for _, s in ipairs(t.steps) do
            if type(s) == "table" and type(s.title) == "string" then out[#out + 1] = s end
        end
    end
    if #out == 0 and type(t.tips) == "table" then
        for _, tip in ipairs(t.tips) do
            if type(tip) == "string" then out[#out + 1] = { text = tip } end
        end
    end
    return out
end

-- The pulls with their lowest health, or nil when the table has none to draw. The second result is the lowest one.
function RV.series(t)
    if type(t.series) ~= "table" then return nil end
    local worst
    for i, p in ipairs(t.series) do
        if type(p) ~= "table" then return nil end
        if type(p.low) == "number" and (not worst or p.low < t.series[worst].low) then worst = i end
    end
    return worst and t.series or nil, worst
end

local function selectPull(w, i)
    local p = w.series[i]
    local low = type(p.low) == "number"
    w.selected = i
    for k, bar in ipairs(w.bars) do bar.mark:SetShown(k == i and bar:IsShown()) end
    w.pullName:SetText("Pull " .. i .. " of " .. #w.series .. (type(p.what) == "string" and ", " .. p.what or ""))
    w.pullLow:SetText(p.died and "You died" or low and p.low .. "% health" or "No reading")
    local c = low and p.low < LOW and UI.C.bad or UI.C.ok
    w.pullLow:SetTextColor(c[1], c[2], c[3])
    w.pullWhy:SetText(type(p.why) == "string" and p.why or "Couldn't determine the cause.")
end

local function newBar(w, i)
    local b = CreateFrame("Button", nil, w.chart)
    b.fill = b:CreateTexture(nil, "ARTWORK")
    b.fill:SetPoint("BOTTOMLEFT", b, "BOTTOMLEFT")
    b.fill:SetPoint("BOTTOMRIGHT", b, "BOTTOMRIGHT")
    b.cap = UI.fill(b, "OVERLAY", UI.C.title)
    b.cap:SetPoint("TOPLEFT", b.fill, "TOPLEFT")
    b.cap:SetPoint("TOPRIGHT", b.fill, "TOPRIGHT")
    b.cap:SetHeight(1)
    b.mark = UI.fill(b, "BACKGROUND", { 1, 0.85, 0.6, 0.14 })
    b.mark:SetAllPoints(b)
    b:SetScript("OnClick", function() selectPull(w, i) end)
    w.bars[i] = b
    return b
end

local function drawBars(w)
    local n = #w.series
    local step = COLUMN / n
    local gap = step > 8 and 4 or step > 4 and 1 or 0
    for i, p in ipairs(w.series) do
        local b = w.bars[i] or newBar(w, i)
        local low = type(p.low) == "number" and math.max(0, math.min(100, p.low))
        b:ClearAllPoints()
        b:SetPoint("BOTTOMLEFT", w.chart, "BOTTOMLEFT", (i - 1) * step, 0)
        b:SetSize(math.max(1, step - gap), BARS)
        b.fill:SetHeight(math.max(2, BARS * (low or 0) / 100))
        local c = low and low < LOW and UI.C.bad or { 0.60, 0.52, 0.38 }
        b.fill:SetColorTexture(c[1], c[2], c[3], low and 1 or 0.25)
        b:Show()
    end
    for i = n + 1, #w.bars do w.bars[i]:Hide() end
end

-- A block of the left column: a heading, a share at its right, a bar and what it measures.
local function meterBlock(body, glyph, title, color, note)
    local s = UI.section(body, glyph, title)
    s:SetWidth(COLUMN)
    s.value = UI.text(s, "body", color)
    s.value:SetPoint("RIGHT", s, "RIGHT", 0, 2)
    s.meter = UI.meter(body, 7)
    s.meter:SetPoint("TOPLEFT", s, "BOTTOMLEFT", 0, -9)
    s.meter:SetWidth(COLUMN)
    s.note = UI.text(body, "small")
    s.note:SetPoint("TOPLEFT", s.meter, "BOTTOMLEFT", 0, -7)
    s.note:SetText(note)
    s.color = color
    return s
end

-- Places the block at `y` when the table has its share and returns the height it takes.
local function placeMeter(s, share, x, y)
    local on = type(share) == "number"
    s:SetShown(on); s.meter:SetShown(on); s.note:SetShown(on)
    if not on then return 0 end
    s:ClearAllPoints()
    s:SetPoint("TOPLEFT", s:GetParent(), "TOPLEFT", x, -y)
    s.value:SetText(math.floor(100 * share + 0.5) .. "%")
    s.meter:Set(share, s.color)
    return 28 + 9 + 7 + 7 + 14 + GAP
end

local function newStep(list)
    local r = CreateFrame("Frame", nil, list)
    r.where = UI.text(r, "body", UI.C.gold)
    r.where:SetPoint("TOPLEFT", r, "TOPLEFT", 0, -6)
    r.casts = UI.text(r, "body")
    r.replay = UI.text(r, "small")
    r.replay:SetPoint("TOPLEFT", r.casts, "BOTTOMLEFT", 0, -5)
    return r
end

-- One entry per pull size: the pulls are the heading, each change of casts has its own line under it, and what the
-- replay showed comes last. An ability can be in several entries, so neither its name nor its icon may head one.
local function paintStep(r, step)
    local titled = type(step.title) == "string"
    local text, replay = type(step.text) == "string" and step.text or "", ""
    if titled then
        local at = text:find("In the replay, ", 1, true)        -- pipeline/run_review.py, step()
        if at then text, replay = text:sub(1, at - 1), text:sub(at) end
        text = (step.title .. ".\n" .. text):match("^(.-)%s*$")
        r.where:SetText(type(step.where) == "string" and step.where or "")
    end
    r.where:SetShown(titled)
    local top = titled and 27 or 2
    r.casts:ClearAllPoints()
    r.casts:SetPoint("TOPLEFT", r, "TOPLEFT", 0, -top)
    r.casts:SetText(text)
    r.replay:SetText(replay)
    return top + UI.textHeight(r.casts, COLUMN) + 5 + UI.textHeight(r.replay, COLUMN) + 12
end

local function build()
    local w = UI.window("review", { title = "Run review", glyph = "chart", width = WIDTH })
    UI.hero(w, 112, "chart")
    w.hero.label:SetText("LAST COMPLETED RUN")
    local b = w.body
    local left, right = UI.PAD - 4, b:GetWidth() - UI.PAD + 4 - COLUMN
    w.left, w.right = left, right
    w.middle = UI.fill(b, "BORDER", UI.C.line)
    w.middle:SetPoint("TOP", b, "TOP")
    w.middle:SetPoint("BOTTOM", b, "BOTTOM")
    w.middle:SetWidth(1)
    w.lowTitle = UI.section(b, "heal", "Lowest health by pull")
    w.lowTitle:SetPoint("TOPLEFT", b, "TOPLEFT", left, -GAP)
    w.lowTitle:SetWidth(COLUMN)
    w.chart = CreateFrame("Frame", nil, b)
    w.chart:SetPoint("TOPLEFT", w.lowTitle, "BOTTOMLEFT", 0, -10)
    w.chart:SetSize(COLUMN, BARS)
    w.bars = {}
    w.pullName = UI.text(b, "body", UI.C.title)
    w.pullName:SetPoint("TOPLEFT", w.chart, "BOTTOMLEFT", 0, -9)
    w.pullLow = UI.text(b, "body")
    w.pullLow:SetPoint("TOPRIGHT", w.chart, "BOTTOMRIGHT", 0, -9)
    w.pullLow:SetJustifyH("RIGHT")
    w.pullWhy = UI.text(b, "body")
    w.pullWhy:SetPoint("TOPLEFT", w.pullName, "BOTTOMLEFT", 0, -6)
    w.pullWhy:SetJustifyV("TOP")
    w.shield = meterBlock(b, "guard", "Holy Shield coverage", UI.C.ok, "Melee swings while Holy Shield was active")
    w.mana = meterBlock(b, "flask", "Mana after pulls", UI.C.blue, "Median mana left at the end of each pull")
    w.plain = UI.text(b, "body")           -- the sentences of a table without the pulls
    w.plain:SetPoint("TOPLEFT", w.lowTitle, "BOTTOMLEFT", 0, -10)
    w.nextTitle = UI.section(b, "notes", "Try next run")
    w.nextTitle:SetPoint("TOPLEFT", b, "TOPLEFT", right, -GAP)
    w.nextTitle:SetWidth(COLUMN)
    w.steps = UI.list(b, newStep)
    w.steps:SetPoint("TOPLEFT", w.nextTitle, "BOTTOMLEFT", 0, -8)
    w.steps:SetWidth(COLUMN)
    w.toRotation = UI.link(w.footer, "Rotation reference", function() UI.open("rotation") end)
    w.toRotation:SetPoint("LEFT", w.footer, "LEFT", left, 0)
    w.toNext = UI.link(w.footer, "Prepare the next run", function() UI.open("prep") end)
    w.toNext:SetPoint("RIGHT", w.footer, "RIGHT", -left, 0)
    w.OnOpen = function() RV.paint(w) end
    return w
end

local WHY_LINES = 3         -- room for the longest cause, so that nothing moves when another pull is picked

function RV.paint(w)
    local t = RV.data()
    if not t then return end
    w.hero.title:SetText(tostring(t.zone or "Last run"))
    w.hero.sub:SetText(RV.summary(t))
    w.hero:SetZone(t.zone)
    w:SetCount(type(t.date) == "string" and t.date or "")
    local series, worst = RV.series(t)
    w.series = series
    w.chart:SetShown(series ~= nil)
    w.pullName:SetShown(series ~= nil); w.pullLow:SetShown(series ~= nil); w.pullWhy:SetShown(series ~= nil)
    w.plain:SetShown(series == nil)
    w.lowTitle:SetText(series and "Lowest health by pull" or "This run")
    local y = GAP + 28 + 10
    if series then
        drawBars(w)
        w.pullWhy:SetWidth(COLUMN)
        selectPull(w, worst)
        y = y + BARS + 9 + 16 + 6 + WHY_LINES * 15 + 8
        y = y + placeMeter(w.shield, t.shield, w.left, y)
        y = y + placeMeter(w.mana, t.mana, w.left, y)
    else
        placeMeter(w.shield); placeMeter(w.mana)
        local lines = {}
        for _, line in ipairs(t.lines) do if type(line) == "string" then lines[#lines + 1] = line end end
        w.plain:SetText(table.concat(lines, "\n\n"))
        y = y + UI.textHeight(w.plain, COLUMN) + GAP
    end
    local h = w.steps:Fill(RV.steps(t), paintStep)
    w.toRotation:SetShown(UI.views.rotation ~= nil)
    w.toNext:SetShown(UI.views.prep ~= nil)
    w:SetFooter((UI.views.rotation or UI.views.prep) and 40 or 0)
    w:SetBodyHeight(math.max(y, GAP + 28 + 8 + h + GAP))
end

-- Shows the review. Returns nil (and shows nothing) when none is installed.
function RV.show()
    local t = RV.data()
    if not t then return end
    RV.frame = RV.frame or build()
    RV.frame:Open()
    db().review_seen = t.id
    return RV.frame
end

-- Opens a review not yet seen, when out of combat and outside an instance.
function RV.check()
    local t = RV.data()
    if not t or db().review_seen == t.id or settings().review_popup == false then return end
    if InCombatLockdown and InCombatLockdown() then return end
    local inside = IsInInstance and IsInInstance()
    if secret(inside) or inside == true then return end
    RV.show()
end

if UI then UI.register("review", RV.show) end

local events = CreateFrame("Frame")
events:RegisterEvent("PLAYER_ENTERING_WORLD")
events:SetScript("OnEvent", function()
    local ok = pcall(RV.check)
    if not ok then RV.failed = true end
end)
