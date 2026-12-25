-- The rotation reference: the opening and the ability order for each pull size, read from the tables the live display
-- uses (Rotation.lua R.d). It is a page to look things up in. Choosing a pull size here leaves the live one alone.
-- ns.reference gives the same rows to the preparation page. Everything is built when a page asks for it.
local _, ns = ...
local L = ns.rotation
local REF = {}
ns.reference = REF

-- Pull sizes by the names /fpl rotation takes. A boss with adds takes the boss order (R.profile).
local SCENARIOS = {
    { key = "1", label = "Single" },
    { key = "2-4", label = "2-4 enemies" },
    { key = "5+", label = "5+ enemies" },
    { key = "boss", label = "Boss" },
    { key = "boss_adds", label = "Boss with adds" },
    { key = "solo", label = "Solo" },
}
local JUDGE, SWIFT = "Judgement", "Swift Judgement"
local FURY, WISDOM, HAMMER = "Seal of Fury", "Seal of Wisdom", "Hammer of Wrath"
local EXORCISM, HOLY_WRATH = "Exorcism", "Holy Wrath"
-- What each ability is for, and the condition the live display checks (Rotation.lua WHEN).
local PURPOSE = {
    ["Seal of the Crusader"] = "Apply the Judgement debuff",
    [WISDOM] = "Recover mana",
    [FURY] = "General tanking Seal",
    [JUDGE] = L and L.judgementNote(),
    [SWIFT] = L and L.judgementNote(),
    ["Holy Shield"] = "Increase block chance and deal damage on blocks",
    ["Consecration"] = "AoE damage",
    ["Holy Strike"] = "Single-target damage",
    [HAMMER] = "Finish the target",
    [EXORCISM] = "Undead and Demons only",
    [HOLY_WRATH] = "Undead and Demons only",
    ["Hammer of Justice"] = "Stun your target",
}
local CONDITION = { [HAMMER] = "Target below 20% health" }
-- Holy Shield 1.5 s before every pull makes 1.3 +/- 0.2% more threat over eight recorded runs, in each of them, for no
-- more survival cost: its global cooldown falls before the fight (research/whole_openers.py, 24 December 2026).
local SHIELD, SHIELD_BEFORE = "Holy Shield", "About a second before you pull"

local function tables()
    if type(L) ~= "table" or type(L.data) ~= "function" then return nil end
    local ok, d = pcall(L.data)
    return ok and type(d) == "table" and type(d.profiles) == "table" and d or nil
end

local function profileOf(d, key)
    if key == "solo" then
        local single = profileOf(d, "1")
        return d.solo and d.solo[single]
    end
    for _, p in ipairs(d.profiles) do
        if key == "boss" or key == "boss_adds" then
            if p.kind == "boss" and p.generic then return p end
        elseif p.kind == "pack" and L.keyOf(p) == key then return p end
    end
end

-- The order for the objective chosen in settings. Auto follows the profile's own order in a pull unless health, mana
-- or party threat change it, which this page can't know. Without a plan for the choice the display does the same.
local function orderOf(profile)
    local goal = L.R.savedSettings().objective or "auto"
    local variant = profile.variants and profile.variants[goal]
    return variant and variant.priority or profile.priority, variant and goal or "auto"
end

-- The seal to have up when the pull starts: a boss profile's own, else the PC's for that pull size, else the first of
-- the order, as the live display chooses it.
local function openingSeal(d, profile)
    local seal
    if profile.kind == "boss" then seal = profile.opening and profile.opening.seal
    elseif not profile.solo then seal = d.prepull_bands and d.prepull_bands[profile.label] or d.prepull_seal end
    if seal and d.spells[seal] then return seal end
    for _, name in ipairs(profile.priority) do
        if L.SEALS[name] then return name end
    end
end

-- Every pull size: { key, label, profile, available }. `available` is false without an order for it.
function REF.scenarios()
    local d, out = tables(), {}
    for i, s in ipairs(SCENARIOS) do
        local profile = d and profileOf(d, s.key)
        out[i] = { key = s.key, label = s.label, profile = profile, available = profile ~= nil }
    end
    return out
end

-- The opening for a pull size: the seal and Holy Shield before the pull, Judgement, then the order as it falls with
-- nothing on cooldown.
function REF.opening(key)
    local d, out = tables(), {}
    local profile = d and profileOf(d, key)
    if not profile then return out end
    local function add(name, note) out[#out + 1] = { spell = name, note = note or PURPOSE[name] or "" } end
    local seal = openingSeal(d, profile)
    local active = seal
    if seal then add(seal, "Before the pull") end
    if profile.holy_wrath_before and d.spells[HOLY_WRATH] then
        add(HOLY_WRATH, "Before the pull, Undead and Demons only")
    end
    local order, shielded = orderOf(profile), false
    for _, name in ipairs(order) do
        -- Holy Shield before the pull was tried on group runs only.
        if name == SHIELD and d.spells[SHIELD] and not profile.solo then shielded = true end
    end
    if shielded then add(SHIELD, SHIELD_BEFORE) end
    if seal and d.spells[JUDGE] then add(JUDGE, L.judgementNote(seal)) end
    -- Swift Judgement needs a seal that the target has not been judged with: Fury, or the opening seal's successor.
    local fury, held = seal == FURY, false
    for _, name in ipairs(order) do
        if name == SWIFT and not fury then held = true
        elseif not (name == SHIELD and shielded) and name ~= seal and name ~= HAMMER and name ~= WISDOM
            and not (key == "boss" and name == "Consecration") and not (name == JUDGE and seal) then
            if L.SEALS[name] then active = name end
            add(name, (name == SWIFT or name == JUDGE) and L.judgementNote(active) or nil)
            if name == FURY then
                fury = true
                if held then add(SWIFT, L.judgementNote(active)); held = false end
            end
        end
    end
    return out
end

-- Alone a costly spell also needs mana (RotationSolo.lua). On a boss Consecration waits for adds (RotationAdvice.lua).
local function noteOf(profile, d, name, note)
    if profile.kind == "boss" and name == "Consecration" then return note .. ", only while adds are on you" end
    if not (profile.solo and L.COSTLY[name]) then return note end
    return string.format("%s, mana above %d%%", note, L.R.soloPlay.share(profile, d.spells[name]) * 100 + 0.5)
end

-- The order during the fight, in the same shape, with the condition of each ability.
function REF.priority(key)
    local d, out = tables(), {}
    local profile = d and profileOf(d, key)
    if not profile then return out end
    for _, name in ipairs(L.undeadOrder(profile, d, (orderOf(profile)))) do
        out[#out + 1] = { spell = name, note = noteOf(profile, d, name, CONDITION[name] or PURPOSE[name] or "") }
    end
    return out
end

-- The page ------------------------------------------------------------------------------------------------
local UI = ns.ui
if not UI then return end

local W = 780
local GAP, ICON, ROW = 22, 32, 46
local V = {}
ns.rotationPage = V
local win

local function makeRow(list)
    local row = CreateFrame("Frame", nil, list)
    row.icon = UI.icon(row, ICON)
    row.icon:SetPoint("LEFT", 3, 0)
    row.name = UI.text(row, "body")
    row.name:SetPoint("TOPLEFT", row.icon, "TOPRIGHT", 11, -1)
    row.note = UI.text(row, "small", UI.C.muted)
    row.note:SetPoint("BOTTOMLEFT", row.icon, "BOTTOMRIGHT", 11, 1)
    row.number = UI.text(row, "small", UI.C.muted)
    row.number:SetPoint("RIGHT", -4, 0)
    row.line = row:CreateTexture(nil, "BORDER")
    row.line:SetColorTexture(1, 1, 1, 0.05)
    row.line:SetHeight(1)
    row.line:SetPoint("TOPLEFT", row, "TOPLEFT")
    row.line:SetPoint("TOPRIGHT", row, "TOPRIGHT")
    return row
end

local function paintRow(row, item, i)
    local rule = L.R.d and L.R.d.spells[item.spell]
    row.icon:SetSpell(rule and rule.spell_id or item.spell)
    row.name:SetText(item.spell)
    row.note:SetText(item.note)
    row.number:SetText(item.number and i or "")
    row.line:SetShown(i > 1)
    return ROW
end

-- Why the highlight skips Exorcism on an Undead or Demon at this pull size while another size has it. The build compares each
-- size with and without it (live_encounters.exorcism_check); 2-4 enemies were compared over whole runs (research/README.md).
local LEFT_OUT = "Exorcism is left out here on purpose, also against Undead and Demons: in the simulation its mana did as much or "
    .. "more in the other casts. "
local function exorcismNote(profile)
    local d = tables()
    if not d or not profile or profile.exorcism or not d.spells[EXORCISM] then return "" end
    for _, p in ipairs(d.profiles) do
        if p.exorcism then return LEFT_OUT end
    end
    return ""
end

local function footnote(key, available, goal, profile)
    if not available then return "No rotation available for this pull size yet." end
    if key == "solo" then
        return "The live highlight follows this order when you are not in a group. Against 2-4 enemies it leaves out Hammer "
            .. "of Wrath. With five or more, a boss, or an elite near your level, it follows the group order. In the "
            .. "simulation two enemies near your level are safe even when a third joins. Three are safe only if they don't "
            .. "hit harder than usual, and four or more can kill you."
    end
    local objectives = L.objectives or {}
    return (goal ~= "auto" and "Your current goal is " .. (objectives[goal] or goal) .. ". " or "")
        .. (key == "boss_adds" and "Put the opening Seal's Judgement on the boss. With five or more enemies on you, the "
            .. "highlight follows the 5+ order. " or "")
        .. exorcismNote(profile)
        .. "Follow the live highlight when threat, health or mana changes."
end

local function paint()
    local pick = win.scenarios[win.tabs.selected]
    local opening, order = REF.opening(pick.key), REF.priority(pick.key)
    for _, item in ipairs(opening) do item.number = true end
    local left = win.opening:Fill(opening, paintRow)
    local right = win.order:Fill(order, paintRow)
    win.order:SetHeight(math.max(right, 1))
    for _, part in ipairs({ win.leftHead, win.rightHead, win.split }) do part:SetShown(pick.available) end
    local goal = pick.profile and select(2, orderOf(pick.profile)) or "auto"
    win.note:ClearAllPoints()
    if pick.available then win.note:SetPoint("TOPLEFT", win.order, "BOTTOMLEFT", 0, -10)
    else win.note:SetPoint("TOPLEFT", win.tabs, "BOTTOMLEFT", 0, -GAP) end
    win.note:SetText(footnote(pick.key, pick.available, goal, pick.profile))
    local note = UI.textHeight(win.note, pick.available and win.column or win.column * 2)
    win:SetBodyHeight(math.max(left, right + note + 10) + 112)
    win:SetCount(L.R.d and L.R.d.from_pc and L.R.d.level and "Orders built at level " .. L.R.d.level or "Built-in orders")
end

local function build()
    win = UI.window("rotation", { title = "Rotation reference", glyph = "cross", width = W })
    V.frame = win
    local labels = {}
    for i, s in ipairs(SCENARIOS) do labels[i] = s.label end
    local body = win.body
    win.tabs = UI.tabs(body, labels, paint)
    win.tabs:SetPoint("TOPLEFT", GAP, -14)
    win.tabs:Select(2)
    local half = body:GetWidth() / 2
    win.column = half - 2 * GAP
    win.split = body:CreateTexture(nil, "BORDER")
    win.split:SetColorTexture(1, 1, 1, 0.1)
    win.split:SetWidth(1)
    win.split:SetPoint("TOP", 0, -60)
    win.split:SetPoint("BOTTOM", 0, 14)
    win.leftHead = UI.section(body, "cross", "Opening sequence")
    win.leftHead:SetPoint("TOPLEFT", GAP, -62)
    win.leftHead:SetWidth(win.column)
    win.rightHead = UI.section(body, "guard", "During the fight")
    win.rightHead:SetPoint("TOPLEFT", half + GAP, -62)
    win.rightHead:SetWidth(win.column)
    win.opening = UI.list(body, makeRow)
    win.opening:SetPoint("TOPLEFT", win.leftHead, "BOTTOMLEFT", 0, -4)
    win.opening:SetWidth(win.column)
    win.order = UI.list(body, makeRow)
    win.order:SetPoint("TOPLEFT", win.rightHead, "BOTTOMLEFT", 0, -4)
    win.order:SetWidth(win.column)
    win.note = UI.text(body, "body", UI.C.muted)
    win:SetFooter(40)
    win.prep = UI.link(win.footer, "View preparation", function() UI.open("prep") end)
    win.prep:SetPoint("LEFT", GAP, 0)
    win.hint = UI.text(win.footer, "small", UI.C.muted)
    win.hint:SetPoint("RIGHT", -GAP, 0)
    win.hint:SetText("Choosing a tab does not change the live pull size.")
    win.OnOpen = function(key)
        win.scenarios = REF.scenarios()
        local at = win.tabs.selected
        for i, s in ipairs(win.scenarios) do
            if s.key == key then at = i end
        end
        win.tabs:Select(at)
        paint()
    end
    return win
end

-- An open page follows a changed objective (Options.lua calls it after each /fpl command).
function V.refresh()
    if win and win:IsShown() then paint() end
end

UI.register("rotation", function(key)
    local page = win or build()
    page:Open(key)
    return page
end)
