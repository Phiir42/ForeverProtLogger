-- The preparation page: what to change before the next pull. Gear to swap, the aura and blessings, the opening for each
-- pull size and what the PC's tables say about the dungeon. It reads existing outputs only and names nothing that they
-- don't hold. Everything is built when the page is first opened, and nothing runs while it is closed. In combat the
-- client hides buffs, so the page keeps what it last read and reads again after the fight.
local _, ns = ...
local L, UI = ns.rotation, ns.ui
local R = L and L.R
if not (R and UI) then return end
local P = {}
ns.prepView = P
local plainNumber, plainString, secret = L.plainNumber, L.plainString, L.secret

local W, PAD, GAP = 820, 20, 22
local COL = (W - 8 - 2 * PAD - 2 * GAP) / 2     -- a column's content, with GAP on both sides of the divider
local WHITE, MUTED = { 1, 1, 1 }, { 0.73, 0.72, 0.71 }
local DARK = { 0.06, 0.05, 0.05, 0.85 }
local SIZES = { body = 15, small = 13, number = 13 }
local SWAPS = 5                             -- the equipment page lists the rest
-- The rotation objective in the settings, as the gear tables name it (GOALS in ItemScores.lua).
local GOAL = { speed = "damage", sustain = "mana", threat = "threat", survival = "survival" }
local ROLE = { TANK = "guard", HEALER = "heal", DAMAGER = "cross" }

local function hex(c)
    return string.format("|cff%02x%02x%02x", math.floor(c[1] * 255 + 0.5), math.floor(c[2] * 255 + 0.5),
        math.floor(c[3] * 255 + 0.5))
end
local function read(fn, ...)
    if type(fn) ~= "function" then return end
    local ok, a, b, c = pcall(fn, ...)
    if not ok or secret(a) or secret(b) or secret(c) then return end
    return a, b, c
end
local function plural(n, one) return n .. " " .. one .. (n == 1 and "" or "s") end
local function busy() return R.pull ~= nil or InCombatLockdown() == true end

-- Which dungeon ------------------------------------------------------------------------------------------

-- The dungeon you are in, or nil.
function P.here()
    local inside, kind = read(IsInInstance)
    if inside ~= true or kind == "none" then return nil end
    local name = read(GetInstanceInfo)
    return plainString(name) and name or nil
end

-- The dungeons that the PC's notes cover, by name. The table holds a dungeon again under the game's other name for it
-- (ALIASES in pipeline/dungeon_tips.py), which is the name that you see inside, so one of two equal entries is left out.
local function signature(tips)
    return table.concat(tips.long or {}, ",") .. ";" .. table.concat(tips.exorcism or {}, ",") .. ";"
        .. table.concat(tips.mana or {}, ",")
end
local zonesFor, zones
function P.zones()
    local tips = R.d and R.d.dungeon_tips
    if zones and zonesFor == tips then return zones end
    zonesFor, zones = tips, {}
    local names, seen = {}, {}
    for name, t in pairs(type(tips) == "table" and tips or {}) do
        if type(name) == "string" and type(t) == "table" then names[#names + 1] = name end
    end
    table.sort(names)
    for _, name in ipairs(names) do
        local key = signature(tips[name])
        if not seen[key] then
            seen[key], zones[#zones + 1] = true, name
        end
    end
    return zones
end

-- The dungeon the page is about: the one you are in, unless you picked another there; outside, your last pick.
local GENERAL = ""
function P.plan()
    local here = P.here()
    if here ~= P.wasIn then P.wasIn, P.pick = here, nil end
    local zone = P.pick or here
    if zone == GENERAL then zone = nil end
    return zone, zone ~= nil and zone == here
end

-- The menu's items, made again when the tables or the dungeon you are in change.
local menu, menuZones, menuHere
local function choices()
    local here, listed = P.here(), false
    if menu and menuZones == P.zones() and menuHere == here then return menu end
    menu, menuZones, menuHere = { { text = "General plan", value = GENERAL } }, P.zones(), here
    for _, name in ipairs(P.zones()) do
        menu[#menu + 1] = { text = name, value = name }
        listed = listed or name == here
    end
    if here and not listed then table.insert(menu, 2, { text = here, value = here }) end
    return menu
end

-- What is left to do -------------------------------------------------------------------------------------

-- The swaps of the installed best set for the objective in use, or nil and why there are none to show.
function P.swaps()
    local swaps = ns.gear and ns.gear.swaps
    if not swaps then return nil, "The gear comparison isn't available." end
    local ok, list, why = pcall(swaps, GOAL[R.savedSettings().objective] or "balanced")
    if not ok then return nil, "The gear tables couldn't be read." end
    if type(list) ~= "table" then return nil, why or "No gear sets from your PC yet." end
    return list
end

-- Your group: rows that are kept and filled again. state: "ok", "renew", "none", or for a member who doesn't count
-- "hidden", "away" and "offline".
P.party = {}
local function member(i, unit)
    local m = P.party[i] or {}
    P.party[i] = m
    m.unit, m.spell, m.id, m.left = unit, nil, nil, nil
    local name = read(UnitName, unit)
    m.name = i == 1 and "You" or plainString(name) and name or "Party member " .. (i - 1)
    local _, class = read(UnitClass, unit)
    m.class = plainString(class) and class or nil
    local role = read(UnitGroupRolesAssigned, unit)
    m.role = i == 1 and "TANK" or plainString(role) and role or nil
    if read(UnitIsConnected, unit) == false then m.state = "offline"; return m end
    -- The client sends no buffs for a member who is too far away to be drawn, which would read as none.
    if i > 1 and read(UnitIsVisible, unit) == false then m.state = "away"; return m end
    local spell, id, left = R.partyBlessing(unit)
    if spell == nil then m.state = "hidden"
    elseif spell == false then m.state = "none"
    else
        m.spell, m.id, m.left = spell, id, left
        m.state = left and left < R.REFRESH_S and "renew" or "ok"
    end
    return m
end

-- Reads your buffs and the group's, out of combat. Fills P.party, P.need (your own buffs to cast), P.blessed, P.asked
-- (members whose buffs could be read) and P.missing (casts left). P.unread says why nothing could be read.
function P.readBuffs()
    P.unread, P.blessed, P.asked, P.missing, P.need = nil, 0, 0, 0, nil
    if busy() then P.unread = "combat"; return end
    local d = L.data()
    local profile = d and R.profile(d)
    local need = profile and R.buffs(profile)
    if not need or not R.lastAuras then P.unread = "hidden"; return end
    P.need, P.missing = need, #need
    local n = 1
    member(1, "player")
    for i = 1, 4 do
        local unit = "party" .. i
        if read(UnitExists, unit) == true then
            n = n + 1
            member(n, unit)
        end
    end
    for i = #P.party, n + 1, -1 do P.party[i] = nil end
    for i, m in ipairs(P.party) do
        if m.state == "ok" or m.state == "renew" or m.state == "none" then
            P.asked = P.asked + 1
            if m.state ~= "none" then P.blessed = P.blessed + 1 end
            if i > 1 and m.state ~= "ok" then P.missing = P.missing + 1 end     -- your own is in P.need
        end
    end
end

-- Rows ---------------------------------------------------------------------------------------------------

local function label(row, role, colour, wrap)
    local t = UI.optionsText(UI.text(row, role, colour or WHITE), SIZES[role])
    t:SetJustifyH("LEFT")
    t:SetWordWrap(wrap == true)
    return t
end
-- List rows keep their index when refreshed.
local function stripe(row, i)
    if i % 2 == 1 and not row.stripe then
        row.stripe = UI.fill(row, "BACKGROUND", { 0.02, 0.02, 0.02, 0.22 })
        row.stripe:SetAllPoints(row)
    end
end
local function colour(text, c) text:SetTextColor(c[1], c[2], c[3], c[4] or 1) end

-- An icon, a name with a line under it, and a word on the right.
local function unitRow(list)
    local row = CreateFrame("Frame", nil, list)
    row.icon = UI.icon(row, 30)
    row.icon:SetPoint("TOPLEFT", row, "TOPLEFT", 2, -6)
    row.action = label(row, "small")
    row.action:SetJustifyH("RIGHT")
    row.action:SetPoint("RIGHT", row, "RIGHT", -2, 0)
    row.name = label(row, "body", WHITE)
    row.name:SetPoint("TOPLEFT", row.icon, "TOPRIGHT", 10, 0)
    row.name:SetWidth(COL - 120)                -- 42 for the icon and 78 for the word on the right
    row.sub = label(row, "small", UI.C.muted, true)
    row.sub:SetPoint("TOPLEFT", row.name, "BOTTOMLEFT", 0, -3)
    row.sub:SetWidth(COL - 120)
    return row
end

local function height(text, least)
    local h = text:GetStringHeight()
    return plainNumber(h) and h > least and h or least
end

local function swapRow(row, s, i)
    stripe(row, i)
    local to, from = s.to or {}, s.from or {}
    row.icon:SetItem(to.link)
    row.name:SetText(to.name or "?")
    colour(row.name, UI.C.item)
    local names = ns.itemCompare and ns.itemCompare.SLOT_NAMES
    local slot = names and names[s.slot] or "slot"
    row.sub:SetText(slot:gsub("^%l", string.upper) .. (from.name and "  ·  Replace " .. from.name or "  ·  Empty now")
        .. (s.pulls and #s.pulls > 0 and "\nOn " .. (ns.gear.pullNames(s.pulls) or "every pull") or ""))
    local bank = plainString(to.where) and to.where:lower() == "bank"
    row.action:SetText(s.uncertain and "Uncertain" or bank and "In bank" or "Swap")
    colour(row.action, s.uncertain and UI.C.muted or UI.C.todo)
    return math.max(46, 34 + height(row.sub, 13))
end

local function buffRow(row, b, i)
    stripe(row, i)
    row.icon:SetSpell(b.id or b.name)
    row.name:SetText(b.name)
    colour(row.name, WHITE)
    row.sub:SetText(b.sub)
    row.action:SetText(b.active and "Active" or "Cast")
    colour(row.action, b.active and UI.C.ok or UI.C.todo)
    return math.max(46, 34 + height(row.sub, 13))
end

local function memberRow(list)
    local row = CreateFrame("Frame", nil, list)
    row.glyphs = {}
    row.name = label(row, "body")
    row.name:SetPoint("LEFT", row, "LEFT", 24, 0)
    row.name:SetWidth(COL * 0.42)
    row.icon = UI.icon(row, 20)
    row.icon:SetPoint("LEFT", row, "LEFT", 24 + COL * 0.46, 0)
    row.spell = label(row, "body")
    row.spell:SetPoint("LEFT", row.icon, "RIGHT", 8, 0)
    row.done = UI.glyph(row, "check", 13, UI.C.ok)
    row.done:SetPoint("RIGHT", row, "RIGHT", -4, 0)
    row.action = label(row, "small", UI.C.todo)
    row.action:SetJustifyH("RIGHT")
    row.action:SetPoint("RIGHT", row, "RIGHT", -2, 0)
    return row
end

local STATE = { hidden = "Hidden", away = "Too far away", offline = "Offline" }
local function paintMember(row, m, i)
    stripe(row, i)
    local class = m.class and type(RAID_CLASS_COLORS) == "table" and RAID_CLASS_COLORS[m.class]
    local r, g, b = 0.9, 0.87, 0.82
    if type(class) == "table" and plainNumber(class.r) then r, g, b = class.r, class.g, class.b end
    local role = ROLE[m.role] or "party"
    for name, glyph in pairs(row.glyphs) do glyph:SetShown(name == role) end
    if not row.glyphs[role] then
        row.glyphs[role] = UI.glyph(row, role, 14, UI.C.muted)
        row.glyphs[role]:SetPoint("LEFT", row, "LEFT", 2, 0)
    end
    row.name:SetText(m.name)
    row.name:SetTextColor(r, g, b)
    -- Your own missing blessing has a pick from the PC. The tables rate no blessing for the others.
    local spell, id = m.spell, m.id
    if i == 1 and m.state ~= "ok" and R.blessing then
        spell = R.blessing.name
        id = R.book and R.book[spell] and R.book[spell].spell_id
    end
    row.icon:SetShown(spell ~= nil)
    if spell then row.icon:SetSpell(id or spell) end
    row.spell:SetText(spell and spell:gsub("^.*Blessing of ", "") or STATE[m.state] or "None of yours")
    colour(row.spell, spell and UI.C.text or UI.C.muted)
    row.done:SetShown(m.state == "ok")
    row.action:SetText(m.state == "none" and "Cast" or m.state == "renew" and "Renew" or "")
    return 31
end

local function castRow(list)
    local row = CreateFrame("Frame", nil, list)
    row.number = label(row, "number", MUTED)
    row.number:SetPoint("LEFT", row, "LEFT", 4, 0)
    row.icon = UI.icon(row, 26)
    row.icon:SetPoint("LEFT", row, "LEFT", 22, 0)
    row.note = label(row, "small", UI.C.muted)
    row.note:SetJustifyH("RIGHT")
    row.note:SetPoint("RIGHT", row, "RIGHT", -2, 0)
    row.name = label(row, "body", WHITE)
    row.name:SetPoint("LEFT", row.icon, "RIGHT", 10, 0)
    return row
end
local function paintCast(row, c, i)
    stripe(row, i)
    local known = R.book and R.book[c.spell]
    row.number:SetText(i)
    row.icon:SetSpell(known and known.spell_id or c.spell)
    row.name:SetText(c.spell)
    row.note:SetText(c.note or "")
    return 40
end

local function noteRow(list)
    local row = CreateFrame("Frame", nil, list)
    row.icon = UI.icon(row, 26)
    row.icon:SetPoint("TOPLEFT", row, "TOPLEFT", 2, -4)
    row.name = label(row, "body", UI.C.gold)
    row.name:SetPoint("TOPLEFT", row, "TOPLEFT", 40, -2)
    row.text = label(row, "small", UI.C.text, true)
    row.text:SetPoint("TOPLEFT", row.name, "BOTTOMLEFT", 0, -3)
    row.text:SetWidth(COL - 44)
    return row
end
local function paintNote(row, n)
    local known = R.book and R.book[n.spell]
    row.icon:SetSpell(known and known.spell_id or n.spell)
    row.name:SetText(n.title)
    row.text:SetText(n.text)
    return math.max(38, 26 + height(row.text, 12))
end

-- The page -----------------------------------------------------------------------------------------------

-- The PC's lists for a dungeon (pipeline/dungeon_tips.py), in the words that fit what each list holds.
local NOTES = {
    { list = "long", spell = "Seal of the Crusader", title = "Enemies that live long",
        text = "Open with Seal of the Crusader and Judgement on %s." },
    { list = "exorcism", spell = "Exorcism", title = "Undead and demons", text = "Exorcism hits %s." },
    { list = "mana", spell = "Hammer of Justice", title = "Enemies with mana",
        text = "Most of these cast or heal: %s." },
}
function P.notes(zone)
    local tips = zone and R.d and type(R.d.dungeon_tips) == "table" and R.d.dungeon_tips[zone]
    local out = {}
    for _, n in ipairs(NOTES) do
        local names = type(tips) == "table" and tips[n.list]
        if type(names) == "table" and #names > 0 then
            local text = #names == 1 and names[1]
                or table.concat(names, ", ", 1, #names - 1) .. " and " .. names[#names]
            out[#out + 1] = { spell = n.spell, title = n.title, text = n.text:format(text) }
        end
    end
    return out
end

-- A section: its heading, a list of rows and one line of text for when there is nothing to list.
local function block(parent, glyph, title, make)
    local b = CreateFrame("Frame", nil, parent)
    b:SetWidth(COL)
    b.head = UI.section(b, glyph, title)
    UI.optionsText(b.head.text, 13)
    colour(b.head.text, MUTED)
    b.head.glyph:SetColor(MUTED)
    b.head.rule:SetColorTexture(1, 1, 1, 0.09)
    b.head:SetPoint("TOPLEFT", b, "TOPLEFT", 0, 0)
    b.head:SetPoint("RIGHT", b, "RIGHT", 0, 0)
    b.list = UI.list(b, make)
    b.line = label(b, "small", UI.C.muted, true)
    b.line:SetWidth(COL)
    return b
end
-- Lays out a section from `top` under its heading and returns its height.
local HEAD = 34                              -- the heading is 28 high
local function lay(b, top, listHeight, line)
    b.list:SetPoint("TOPLEFT", b, "TOPLEFT", 0, -(HEAD + top))
    b.list:SetPoint("RIGHT", b, "RIGHT", 0, 0)
    local y = HEAD + top + listHeight
    b.line:SetShown(line ~= nil)
    if line then
        b.line:SetText(line)
        b.line:SetPoint("TOPLEFT", b, "TOPLEFT", 0, -(y + 4))
        y = y + 8 + height(b.line, 12)
    end
    b:SetHeight(y)
    return y
end

local function pickScenario(i)
    P.scenario = i
    P.drawOpening()
    P.fit()
end

-- Use only the centre of the options texture. Its edges include the sidebar and window controls.
local function skin(win)
    local e = UI.elles()
    local path = e and plainString(e.MEDIA_PATH) and e.MEDIA_PATH .. "backgrounds\\eui-bg-forever-compressed.png"
    for _, t in ipairs({ win.grain, win.header.grain }) do
        t:SetShown(path and t:SetTexture(path) ~= false or false)
    end
    local screen = UIParent:GetWidth()
    if plainNumber(screen) and screen > 0 then win:SetScale(math.min(1, screen / (W + 24))) end
    P.refresh()
end

local function banner(win)
    local h = win.header
    win.skin.bg:SetColorTexture(0.11, 0.10, 0.095, 1)
    win.grain = win:CreateTexture(nil, "BACKGROUND", nil, -7)
    win.grain:SetAllPoints(win)
    win.grain:SetTexCoord(0.28, 0.80, 0.26, 0.80)
    win.grain:SetAlpha(0.82)
    win.footer.fill:SetColorTexture(0.05, 0.04, 0.04, 0.55)
    h.fill:Hide()
    h.width = W - 8
    h.grain = h:CreateTexture(nil, "BACKGROUND", nil, -3)
    h.grain:SetAllPoints(h)
    h.grain:SetTexCoord(0.28, 0.80, 0.09, 0.204)
    h.art = h:CreateTexture(nil, "BACKGROUND", nil, -2)
    h.art:SetAllPoints(h)
    h.art:SetAlpha(0.46)
    h.art:Hide()
    local glow = h:CreateTexture(nil, "BACKGROUND", nil, -1)
    glow:SetPoint("BOTTOMLEFT", h, "BOTTOMLEFT")
    glow:SetPoint("BOTTOMRIGHT", h, "BOTTOMRIGHT")
    glow:SetHeight(32)
    UI.gradient(glow, { 0.25, 0.69, 0.81, 0.24 }, { 0.25, 0.69, 0.81, 0 })
    local crest = UI.glyph(h, "guard", 42, UI.C.gold)
    crest:SetPoint("LEFT", h, "LEFT", PAD, 0)
    win.title:ClearAllPoints()
    win.title:SetPoint("LEFT", h, "LEFT", 84, 12)
    UI.optionsText(win.title, 30)
    win.title:SetText("Preparation")
    colour(win.title, WHITE)
    h.sub = label(h, "small", MUTED)
    h.sub:SetPoint("TOPLEFT", win.title, "BOTTOMLEFT", 0, -7)
    win.close:ClearAllPoints()
    win.close:SetPoint("TOPRIGHT", h, "TOPRIGHT", -12, -12)
    win.close:SetSize(32, 32)
    UI.edges(win.close, 0, 1, UI.C.inner)
    UI.fill(win.close, "BACKGROUND", DARK):SetAllPoints(win.close)
    P.menu = UI.menu(h, choices, P.chosen, P.choose)
    P.menu:SetPoint("RIGHT", h, "RIGHT", -64, 0)
    P.menu.fill:Hide()
    UI.fill(P.menu, "BACKGROUND", DARK):SetAllPoints(P.menu)
    UI.optionsText(P.menu.text, 14)
    colour(P.menu.text, WHITE)
    P.menu.text:SetWidth(220)
    P.menu.text:SetWordWrap(false)
    P.menu.Refresh = function(self)
        self.text:SetText(P.plan() or "Any dungeon")
        self:SetSize(260, 36)
    end
end

local function build()
    local win = UI.window("prep", { title = "Preparation", width = W, banner = 100 })
    P.win = win
    banner(win)
    local body = win.body
    P.gear = block(body, "gear", "Equipment", unitRow)
    P.gear.head:SetLink("Compare", P.openGear)
    P.buffs = block(body, "party", "Party buffs", memberRow)
    P.buffs.count = label(P.buffs.head, "small", UI.C.muted)
    P.buffs.count:SetPoint("RIGHT", P.buffs.head, "RIGHT", -2, 0)
    P.buffs.own = UI.list(P.buffs, unitRow)
    P.opening = block(body, "cross", "Opening sequence", castRow)
    P.opening.head:SetLink("Rotation", P.openRotation)
    P.dungeon = block(body, "notes", "Dungeon notes", noteRow)
    P.gear:SetPoint("TOPLEFT", body, "TOPLEFT", PAD, -12)
    P.buffs:SetPoint("TOPLEFT", P.gear, "BOTTOMLEFT", 0, -12)
    P.opening:SetPoint("TOPLEFT", body, "TOPLEFT", PAD + COL + 2 * GAP, -12)
    P.dungeon:SetPoint("TOPLEFT", P.opening, "BOTTOMLEFT", 0, -12)
    local rule = body:CreateTexture(nil, "ARTWORK")
    local c = UI.C.line
    rule:SetColorTexture(c[1], c[2], c[3], c[4] or 1)
    rule:SetWidth(1)
    rule:SetPoint("TOP", body, "TOPLEFT", PAD + COL + GAP, 0)
    rule:SetPoint("BOTTOM", body, "BOTTOMLEFT", PAD + COL + GAP, 0)
    win:SetFooter(58)
    P.bag = UI.button(win.footer, "Consumables", P.openConsumables)
    P.bag.fill:Hide()
    UI.fill(P.bag, "BACKGROUND", DARK):SetAllPoints(P.bag)
    UI.optionsText(P.bag.text, 14)
    P.bag:SetSize(144, 36)
    UI.glyph(P.bag, "flask", 16, UI.C.gold):SetPoint("LEFT", P.bag, "LEFT", 10, 0)
    P.bag.text:ClearAllPoints()
    P.bag.text:SetPoint("CENTER", P.bag, "CENTER", 10, 0)
    P.bag:SetPoint("LEFT", win.footer, "LEFT", PAD, 0)
    P.reminders = label(win.footer, "small", UI.C.muted)
    P.reminders:SetPoint("LEFT", P.bag, "RIGHT", 12, 0)
    P.why = UI.link(win.footer, "Why these picks?", P.explain)
    P.why:SetPoint("RIGHT", win.footer, "RIGHT", -PAD, 0)
    win:HookScript("OnShow", P.watch)
    win:HookScript("OnHide", P.unwatch)
    for _, link in ipairs({ P.gear.head.link, P.opening.head.link, P.why }) do
        UI.optionsText(link.text, 13)
        link:SetText(link.text:GetText())
    end
    win.OnOpen = function() skin(win) end
    return win
end

function P.chosen() return P.plan() or GENERAL end
function P.choose(value)
    P.pick = value
    P.refresh()
end
function P.openGear() UI.open("gear") end
function P.openRotation() UI.open("rotation") end
function P.openConsumables() UI.open("consumables") end

local own = { {}, {} }
local shown = {}
local function drawBuffs()
    local b = P.buffs
    for i = #shown, 1, -1 do shown[i] = nil end
    if P.unread then
        b.count:SetText("")
        b.own:Fill(shown, buffRow)
        return lay(b, 0, b.list:Fill(shown, paintMember), P.unread == "combat" and "Buffs are read after the fight."
            or "The game hides your buffs right now.")
    end
    for _, name in ipairs(P.need) do
        if name == "Righteous Fury" then
            local row = own[2]
            row.name, row.id, row.sub, row.active = name, R.book[name].spell_id, "Missing or under 5 minutes left", false
            shown[1] = row
        end
    end
    -- The aura that the tables pick, or the one you run when they pick none.
    local running
    for _, a in ipairs(R.lastAuras) do
        if a.mine and L.ALL_AURAS[a.name] then running = a.name end
    end
    local name = R.aura and R.aura.name or running
    if name then
        local row = own[1]
        row.name, row.id = name, R.book and R.book[name] and R.book[name].spell_id
        row.active = not R.aura or R.aura.running == name
        row.sub = not row.active and running and running ~= name and "Now " .. running or R.auraSplit(R.d) or "Party aura"
        shown[#shown + 1] = row
    end
    b.count:SetText(P.asked > 0 and P.blessed .. " of " .. P.asked .. " blessed" or "")
    b.own:SetPoint("TOPLEFT", b, "TOPLEFT", 0, -HEAD)
    b.own:SetPoint("RIGHT", b, "RIGHT", 0, 0)
    local top = b.own:Fill(shown, buffRow)
    return lay(b, top + 4, b.list:Fill(P.party, paintMember))
end

local few = {}
local function drawGear(swaps, why)
    for i = #few, 1, -1 do few[i] = nil end
    for i = 1, math.min(SWAPS, swaps and #swaps or 0) do few[i] = swaps[i] end
    local line = why
    if swaps and #swaps == 0 then line = "You wear the best set that the tables know."
    elseif swaps and #swaps > SWAPS then line = plural(#swaps - SWAPS, "more swap") .. " on the equipment page" end
    lay(P.gear, 0, P.gear.list:Fill(few, swapRow), line)
end

-- The tabs come from the installed tables, so they are made with the first answer that has any.
function P.drawOpening()
    local b, ref = P.opening, ns.reference
    local list = ref and ref.scenarios and read(ref.scenarios)
    if type(list) ~= "table" or #list == 0 then
        if P.tabs then P.tabs:Hide() end
        lay(b, 0, b.list:Fill({}, paintCast), "No opening from your PC yet.")
        return
    end
    if not P.tabs then
        local labels = {}
        -- The rotation page's names, shortened to fit a column.
        for i, s in ipairs(list) do labels[i] = s.label:gsub(" enemies$", ""):gsub(" with ", " + ") end
        P.tabs = UI.tabs(b, labels, pickScenario)
        P.tabs.flat, P.tabs.activeColor = true, WHITE
        local width = COL / #labels
        for i, tab in ipairs(P.tabs.tabs) do
            tab:ClearAllPoints()
            tab:SetPoint("LEFT", P.tabs, "LEFT", (i - 1) * width, 0)
            tab:SetWidth(width)
            UI.optionsText(tab.text, 14)
        end
        P.tabs:SetPoint("TOPLEFT", b, "TOPLEFT", 0, -HEAD)
        P.tabs:SetPoint("RIGHT", b, "RIGHT", 0, 0)
        P.scenario = P.scenario or list[2] and 2 or 1       -- 2-4 enemies: most pulls
        P.tabs:Select(P.scenario)
    end
    P.tabs:Show()
    local s = list[P.scenario] or list[1]
    local casts = s.available ~= false and ref.opening and read(ref.opening, s.key)
    local some = type(casts) == "table" and #casts > 0
    lay(b, 34, b.list:Fill(some and casts or {}, paintCast),
        not some and "The installed tables have no order for this kind of pull." or nil)
end

local function drawNotes(zone)
    local notes = P.notes(zone)
    lay(P.dungeon, 0, P.dungeon.list:Fill(notes, paintNote), #notes == 0
        and (zone and "Your PC has no notes on this dungeon." or "Choose a dungeon above for its enemies.") or nil)
end

function P.fit()
    local left = P.gear:GetHeight() + P.buffs:GetHeight()
    local right = P.opening:GetHeight() + P.dungeon:GetHeight()
    P.win:SetBodyHeight(math.max(left, right) + 36)
end

-- "2 swaps · 2 buffs", "Ready for pull", or that the buffs weren't read. A swap the tables call uncertain isn't counted.
function P.status(swaps)
    local n = 0
    for _, s in ipairs(swaps or {}) do if not s.uncertain then n = n + 1 end end
    local parts = {}
    if n > 0 then parts[1] = plural(n, "swap") end
    if P.missing > 0 then parts[#parts + 1] = plural(P.missing, "buff") end
    if #parts > 0 then return table.concat(parts, "  ·  "), UI.C.todo end
    if P.unread then return "Buffs not read", UI.C.muted end
    return "Ready for pull", UI.C.ok
end

function P.refresh()
    if not P.win then return end
    local zone = P.plan()
    P.readBuffs()
    local swaps, why = P.swaps()
    local hero = P.win.header
    P.menu:Refresh()
    UI.setZone(hero, zone)
    local level = read(UnitLevel, "player")
    local text, c = P.status(swaps)
    hero.sub:SetText((plainNumber(level) and "Level " .. level .. "  ·  " or "") .. "Protection Paladin  ·  "
        .. hex(c) .. text .. "|r")
    drawGear(swaps, why)
    drawBuffs()
    P.drawOpening()
    drawNotes(zone)
    P.fit()
    local bag = ns.consumablesView
    P.reminders:SetText(bag and bag.summary() or "")
end

-- Why these picks ----------------------------------------------------------------------------------------

function P.reasons()
    local d, scores, out = R.d, FPLGearScores, {}
    if d and d.from_pc and d.snapshot_id then
        out[1] = { title = "Where this comes from", text = "Your PC's simulator, from snapshot #" .. d.snapshot_id
            .. (d.level and " at level " .. d.level or "") .. (d.zone and ". The latest run it used is from "
            .. d.zone or "") .. "." }
    else
        out[1] = { title = "Where this comes from",
            text = "The orders built into the addon. Your PC hasn't sent tables for this character." }
    end
    if type(scores) == "table" then
        out[#out + 1] = { title = "Equipment", text = "Whole sets from your bags and bank are compared with what you wear, "
            .. "with the enchants and set bonuses you would lose. An item that you activate counts only for the uses "
            .. "the simulator expects." }
    end
    out[#out + 1] = { title = "Aura and blessings", text = "Your aura is the simulator's pick for the pull sizes, and your "
        .. "blessing the one that is worth most to you. The tables rate no blessing for other players, so the page only "
        .. "shows who has none of yours." }
    out[#out + 1] = { title = "Opening", text = "The seal for each pull size, then the simulated order. Once a pull starts, "
        .. "follow the highlight, which reacts to your cooldowns, mana and enemies." }
    out[#out + 1] = { title = "Dungeon notes", text = "Enemies from your logs, or from the dungeon's creature list where "
        .. "you haven't been. The game hides names inside a dungeon, so the addon can't mark them for you." }
    return out
end
local WHY = 400
local function reasonRow(list)
    local row = CreateFrame("Frame", nil, list)
    row.name = label(row, "body", UI.C.gold)
    row.name:SetPoint("TOPLEFT", row, "TOPLEFT", 0, -4)
    row.text = label(row, "small", UI.C.text, true)
    row.text:SetPoint("TOPLEFT", row.name, "BOTTOMLEFT", 0, -4)
    row.text:SetWidth(WHY - 8 - 2 * PAD)
    return row
end
local function paintReason(row, r)
    row.name:SetText(r.title)
    row.text:SetText(r.text)
    return 36 + height(row.text, 12)
end
function P.explain()
    if not P.whyWin then
        P.whyWin = UI.window("why", { title = "Why these picks?", glyph = "notes", width = WHY, height = 380 })
        P.whyList = UI.list(P.whyWin.body, reasonRow)
        P.whyList:SetPoint("TOPLEFT", P.whyWin.body, "TOPLEFT", PAD, -8)
        P.whyList:SetPoint("RIGHT", P.whyWin.body, "RIGHT", -PAD, 0)
    end
    P.whyWin:SetBodyHeight(P.whyList:Fill(P.reasons(), paintReason) + 16)
    P.whyWin:Open()
end

-- While the page is open ---------------------------------------------------------------------------------

-- Events come in bursts, so the page reads again at most five times a second, and only after one.
local EVENTS = { "UNIT_AURA", "GROUP_ROSTER_UPDATE", "PLAYER_ROLES_ASSIGNED", "UNIT_CONNECTION", "PLAYER_EQUIPMENT_CHANGED",
    "BAG_UPDATE_DELAYED", "PLAYER_REGEN_ENABLED", "PLAYER_ENTERING_WORLD", "PLAYER_LEVEL_UP", "SPELLS_CHANGED",
    "UPDATE_SHAPESHIFT_FORM" }
local OURS = { player = true, party1 = true, party2 = true, party3 = true, party4 = true }
local watcher
local function tick(self)
    if InCombatLockdown() then self:SetScript("OnUpdate", nil); return end      -- read after the fight
    local now = GetTime()
    if now < (P.next or 0) or busy() then return end
    P.next = now + 0.2
    self:SetScript("OnUpdate", nil)
    P.refresh()
end
local function onEvent(self, event, unit)
    if (event == "UNIT_AURA" or event == "UNIT_CONNECTION") and (secret(unit) or not OURS[unit]) then return end
    if InCombatLockdown() and event ~= "PLAYER_REGEN_ENABLED" then return end
    self:SetScript("OnUpdate", tick)
end
function P.watch()
    if not watcher then
        watcher = CreateFrame("Frame")
        watcher:SetScript("OnEvent", onEvent)
        P.watcher = watcher
    end
    for _, event in ipairs(EVENTS) do pcall(watcher.RegisterEvent, watcher, event) end
end
function P.unwatch()
    if not watcher then return end
    watcher:UnregisterAllEvents()
    watcher:SetScript("OnUpdate", nil)
end

-- Opens the page.
function P.open(arg)
    local win = P.win or build()
    win:Open(arg)
    return win
end
UI.register("prep", P.open)
