-- ForeverProtLogger: the review of the last dungeon run. The PC writes it (pipeline/run_review.py, RunReviewData.lua,
-- the global FPLRunReview) about 35 minutes after the run's last pull and installs it; the client loads it at the
-- next /reload or login. The window opens by itself once per run, out of combat and outside an instance, and
-- `/fpl review` opens it again. It reads nothing in combat and registers one event.
local _, ns = ...
local RV = {}
ns.runReview = RV

RV.FORMAT = 1           -- TABLE_FORMATS["FPLRunReview"] in pipeline/generated.py
local W, PAD = 380, 10
-- The rotation panel's colours (RotationFrame.lua C), so the two look alike.
local PANEL, EDGE, GOLD = { 0.05, 0.05, 0.06, 0.92 }, { 0, 0, 0, 1 }, { 0.79, 0.70, 0.48 }
local TEXT, SUB = { 0.85, 0.85, 0.85 }, { 0.6, 0.6, 0.6 }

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

-- The panel's EllesmereUI style setting (/fpl rotation eui): its accent for the header and its font.
local function eui()
    local s = type(FPLRotationDB) == "table" and type(FPLRotationDB.settings) == "table" and FPLRotationDB.settings
    local e = s and s.eui == true and EllesmereUI
    return type(e) == "table" and e or nil
end

local function header()
    local e = eui()
    local a = e and e.ELLESMERE_GREEN
    if type(a) == "table" and type(a.r) == "number" then return a.r, a.g, a.b end
    return GOLD[1], GOLD[2], GOLD[3]
end

local function font(fs)
    local e = eui()
    if not (e and type(e.GetFontPath) == "function") then return end
    local ok, path = pcall(e.GetFontPath)
    local _, size = fs:GetFont()
    if ok and type(path) == "string" and type(size) == "number" then fs:SetFont(path, size, "") end
end

local function build()
    local f = CreateFrame("Frame", "FPL_RunReview", UIParent)
    f:SetSize(W, 120)
    f:SetPoint("CENTER", 0, 120)
    f:SetFrameStrata("DIALOG")
    f:SetMovable(true); f:EnableMouse(true); f:SetClampedToScreen(true)
    f:RegisterForDrag("LeftButton")
    f:SetScript("OnDragStart", f.StartMoving)
    f:SetScript("OnDragStop", f.StopMovingOrSizing)
    local bg = f:CreateTexture(nil, "BACKGROUND")
    bg:SetAllPoints(f)
    bg:SetColorTexture(PANEL[1], PANEL[2], PANEL[3], PANEL[4])
    for _, side in ipairs({ { "TOPLEFT", "TOPRIGHT", nil, 1 }, { "BOTTOMLEFT", "BOTTOMRIGHT", nil, 1 },
                            { "TOPLEFT", "BOTTOMLEFT", 1 }, { "TOPRIGHT", "BOTTOMRIGHT", 1 } }) do
        local t = f:CreateTexture(nil, "BORDER")
        t:SetColorTexture(EDGE[1], EDGE[2], EDGE[3], EDGE[4])
        t:SetPoint(side[1]); t:SetPoint(side[2])
        if side[3] then t:SetWidth(side[3]) else t:SetHeight(side[4]) end
    end
    f.title = f:CreateFontString(nil, "OVERLAY", "GameFontNormal")
    f.title:SetPoint("TOPLEFT", PAD, -PAD)
    f.title:SetPoint("RIGHT", -28, 0)
    f.title:SetJustifyH("LEFT")
    f.body = f:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    f.body:SetPoint("TOPLEFT", f.title, "BOTTOMLEFT", 0, -6)
    f.body:SetWidth(W - 2 * PAD)
    f.body:SetJustifyH("LEFT")
    f.body:SetJustifyV("TOP")
    f.body:SetTextColor(TEXT[1], TEXT[2], TEXT[3])
    f.foot = f:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
    f.foot:SetPoint("BOTTOMLEFT", PAD, PAD - 2)
    f.foot:SetTextColor(SUB[1], SUB[2], SUB[3])
    f.foot:SetText("/fpl review shows this again")
    local close = CreateFrame("Button", nil, f, "UIPanelCloseButton")
    close:SetPoint("TOPRIGHT", 2, 2)
    close:SetScript("OnClick", function() f:Hide() end)
    if type(UISpecialFrames) == "table" then table.insert(UISpecialFrames, "FPL_RunReview") end   -- Esc closes it
    f:Hide()
    return f
end

-- The window's text: the facts, then the changes to try.
function RV.text(t)
    local out = {}
    for _, line in ipairs(t.lines) do
        if type(line) == "string" then out[#out + 1] = "- " .. line end
    end
    if type(t.tips) == "table" and #t.tips > 0 then
        out[#out + 1] = " "
        out[#out + 1] = "|cffc9b37aNext time|r"
        for _, tip in ipairs(t.tips) do
            if type(tip) == "string" then out[#out + 1] = "- " .. tip end
        end
    end
    return table.concat(out, "\n")
end

function RV.title(t)
    local deaths = tonumber(t.deaths) or 0
    return string.format("%s, %s: %s pulls%s", tostring(t.zone or "Last run"), tostring(t.date or ""),
        tostring(t.pulls or "?"), deaths == 1 and ", 1 death" or deaths > 1 and (", " .. deaths .. " deaths") or "")
end

-- Shows the review. Returns false (and shows nothing) when none is installed.
function RV.show()
    local t = RV.data()
    if not t then return false end
    RV.frame = RV.frame or build()
    local f = RV.frame
    f.title:SetText(RV.title(t))
    f.title:SetTextColor(header())
    f.body:SetText(RV.text(t))
    font(f.title); font(f.body); font(f.foot)
    local h = f.body:GetStringHeight()
    if type(h) ~= "number" or secret(h) or h <= 0 then
        h = 14 * (#t.lines + (type(t.tips) == "table" and #t.tips or 0) + 2)
    end
    f:SetHeight(math.ceil(h) + 3 * PAD + 32)
    f:Show()
    db().review_seen = t.id
    return true
end

-- Opens a review not yet seen, when out of combat and outside an instance.
function RV.check()
    local t = RV.data()
    if not t or db().review_seen == t.id then return end
    if InCombatLockdown and InCombatLockdown() then return end
    local inside = IsInInstance and IsInInstance()
    if secret(inside) or inside == true then return end
    RV.show()
end

local events = CreateFrame("Frame")
events:RegisterEvent("PLAYER_ENTERING_WORLD")
events:SetScript("OnEvent", function()
    local ok = pcall(RV.check)
    if not ok then RV.failed = true end
end)
