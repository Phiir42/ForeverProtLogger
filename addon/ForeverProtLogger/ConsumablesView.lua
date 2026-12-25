-- The consumables checklist: which potions may give a cue in a pull and which effects the panel reminds you of between
-- pulls. Every reminder is opt-in, because the scores assume no routine consumables. It lists what your bags hold first,
-- then what they lack, with the PC's buying choice before the rest. It reads the bags only while it is open.
local _, ns = ...
local L, UI = ns.rotation, ns.ui
local R = L and L.R
if not (R and UI) then return end
local C = {}
ns.consumablesView = C
local plainNumber, secret = L.plainNumber, L.secret

local W, PAD = 420, 16
local LACKING = 3       -- rows for what the bags lack; the rest is one line of names

local function read(fn, ...)
    if type(fn) ~= "function" then return end
    local ok, a = pcall(fn, ...)
    if ok and not secret(a) then return a end
end
local function silent() end

-- Potions ------------------------------------------------------------------------------------------------

-- The cue's own settings (ItemCues.lua), switched through the same command as the settings page.
local POTIONS = {
    { potion = "health", title = "Healing potion", setting = "health_potion", command = "healthpotion" },
    { potion = "mana", title = "Mana potion", setting = "mana_potion", command = "manapotion" },
}
local function potionOn(p)
    local v = R.savedSettings()[p.setting]
    if p.potion == "health" then return v ~= false end
    return v == true
end
-- The potion that the cue would name: the first you carry and may drink, else the first you may drink.
local function findPotion(p)
    local list, level = R.itemCues and R.itemCues.POTIONS[p.potion], read(UnitLevel, "player")
    p.item, p.name, p.count = nil, p.title, 0
    for _, e in ipairs(list or {}) do
        if plainNumber(level) and level >= e[2] then
            local count = read(C_Item and C_Item.GetItemCount, e[1])
            count = plainNumber(count) and count or 0
            if count > 0 or not p.item then p.item, p.name, p.count = e[1], e[3], count end
            if count > 0 then break end
        end
    end
end

-- Rows ---------------------------------------------------------------------------------------------------

local function isOn(e)
    if e.potion then return potionOn(e) end
    return e.on == true
end
local function switch(e, on)
    if e.potion then
        if potionOn(e) ~= on then R.command(e.command, silent) end
        if FPLOptions and FPLOptions.refresh then FPLOptions.refresh() end
    else
        R.remind(e.group, on)
        e.on = on
    end
    C.count()
end

-- The rows are pooled, so the two functions are made once per row and read the item that it shows now.
local function tickRow(list)
    local row = CreateFrame("Frame", nil, list)
    row.icon = UI.icon(row, 30)
    row.icon:SetPoint("LEFT", row, "LEFT", 2, 0)
    row.check = UI.check(row, "", "", function() return row.entry ~= nil and isOn(row.entry) end,
        function(on) switch(row.entry, on == true) end)
    row.check:SetPoint("LEFT", row.icon, "RIGHT", 10, 0)
    row.check:SetPoint("RIGHT", row, "RIGHT", -2, 0)
    return row
end
local function bags(n) return n > 0 and n .. " in bags" or "Out of stock" end
local function paintTick(row, e)
    row.entry = e
    row.icon:SetItem(e.item)
    row.check.text:SetText(e.name)
    local sub = bags(e.count or 0)
    if e.potion and R.itemCues then
        local share = e.potion == "health" and R.itemCues.HEALTH_SHARE or R.itemCues.MANA_SHARE
        sub = string.format("Below %d%% %s  ·  %s", share * 100, e.potion, sub)
    elseif e.kind == "kit" then
        sub = "For " .. (e.slots or "armor") .. "  ·  " .. sub
    end
    row.check.sub:SetText(e.up and "Active  ·  " .. sub or sub)
    row.check:Refresh()
    return 42
end

local function lackRow(list)
    local row = CreateFrame("Frame", nil, list)
    row.icon = UI.icon(row, 24)
    row.icon:SetPoint("LEFT", row, "LEFT", 5, 0)
    row.name = UI.text(row, "body", UI.C.text)
    row.name:SetPoint("TOPLEFT", row.icon, "TOPRIGHT", 13, 1)
    row.sub = UI.text(row, "small", UI.C.muted)
    row.sub:SetPoint("TOPLEFT", row.name, "BOTTOMLEFT", 0, -2)
    return row
end
local function paintLack(row, e)
    row.icon:SetItem(e.item)
    row.name:SetText(e.name)
    row.sub:SetText(e.budget and "Within budget" or "Optional")
    return 34
end

-- The page -----------------------------------------------------------------------------------------------

local function build()
    local win = UI.window("consumables", { title = "Consumables", glyph = "flask", width = W, height = 480 })
    C.win = win
    local body = win.body
    local function text(role, colour)
        local t = UI.text(body, role, colour)
        t:SetJustifyH("LEFT")
        t:SetWordWrap(true)
        t:SetWidth(W - 8 - 2 * PAD)
        return t
    end
    C.intro = text("small", UI.C.muted)
    C.intro:SetPoint("TOPLEFT", body, "TOPLEFT", PAD, -12)
    C.intro:SetText("Choose which consumables to track. Potions light up in combat. Buff reminders appear between pulls.")
    C.cueHead = UI.section(body, "bolt", "Potions in combat")
    C.cues = UI.list(body, tickRow)
    C.keepHead = UI.section(body, "flask", "Buffs between pulls")
    C.master = UI.check(body, "Reminders between pulls", "Turn this on to resume the reminders below and the trinket reminder.",
        function() return R.savedSettings().prep ~= false end,
        function(on)
            if (R.savedSettings().prep ~= false) ~= (on == true) then R.command("prep", silent) end
            C.refresh()
        end)
    C.keep = UI.list(body, tickRow)
    C.keepLine = text("small", UI.C.muted)
    C.lackHead = UI.section(body, "loot", "Missing from your bags")
    C.lack = UI.list(body, lackRow)
    C.lackLine = text("small", UI.C.muted)
    win:SetFooter(40)
    C.total = UI.text(win.footer, "small", UI.C.muted)
    C.total:SetPoint("LEFT", win.footer, "LEFT", PAD, 0)
    C.done = UI.button(win.footer, "Done", C.close)
    C.done:SetPoint("RIGHT", win.footer, "RIGHT", -PAD, 0)
    C.watcher = CreateFrame("Frame")
    C.watcher:SetScript("OnEvent", C.onEvent)
    win:HookScript("OnShow", C.watch)
    win:HookScript("OnHide", C.unwatch)
    win.OnOpen = C.refresh
    return win
end

function C.close() C.win:Hide() end

-- What the checklist shows: C.keepRows (carried, active or ticked) and C.lackRows. C.unread is why the bags and buffs
-- couldn't be read; the rows of the last reading then stay.
C.keepRows, C.lackRows = {}, {}
function C.gather()
    for _, p in ipairs(POTIONS) do findPotion(p) end
    local rows, why = R.consumables()
    C.unread = not rows and why or nil
    if not rows then return end
    local keep, lack = C.keepRows, C.lackRows
    for i = #keep, 1, -1 do keep[i] = nil end
    for i = #lack, 1, -1 do lack[i] = nil end
    for _, e in ipairs(rows) do
        local list = ((e.count or 0) > 0 or e.up or e.on) and keep or lack
        list[#list + 1] = e
    end
    -- The PC's buying choice first; both parts keep the order of their value.
    local n = 0
    for i, e in ipairs(lack) do
        if e.budget then
            n = n + 1
            table.insert(lack, n, table.remove(lack, i))
        end
    end
end

-- "1 of 4 reminders on", for the footers of this page and of the preparation page.
local function tally()
    local on, all = 0, 0
    for _, p in ipairs(POTIONS) do
        all = all + 1
        if potionOn(p) then on = on + 1 end
    end
    local master = R.savedSettings().prep ~= false
    for _, e in ipairs(C.keepRows) do
        all = all + 1
        if e.on and master then on = on + 1 end
    end
    return on .. " of " .. all .. " reminders on"
end
function C.summary()
    C.gather()
    return tally()
end
function C.count()
    if C.win then C.total:SetText(tally()) end
    local prep = ns.prepView
    if prep and prep.reminders then prep.reminders:SetText(tally()) end
end

local few = {}
function C.refresh()
    if not C.win then return end
    C.gather()
    local y = 12 + C.intro:GetStringHeight() + 12
    local function place(f, h, gap)
        f:ClearAllPoints()
        f:SetPoint("TOPLEFT", C.win.body, "TOPLEFT", PAD, -y)
        f:SetPoint("RIGHT", C.win.body, "RIGHT", -PAD, 0)
        f:Show()
        y = y + h + (gap or 0)
    end
    place(C.cueHead, 30)
    place(C.cues, C.cues:Fill(POTIONS, paintTick), 12)
    place(C.keepHead, 30)
    local master = R.savedSettings().prep ~= false
    C.master:SetShown(not master)
    C.master:Refresh()
    if not master then place(C.master, 42) end
    place(C.keep, C.keep:Fill(C.keepRows, paintTick))
    local line = C.unread == "combat" and "Your bags and buffs will update after the fight."
        or C.unread and "Can't check your bags or buffs yet. Try again shortly."
        or #C.keepRows == 0 and "You don't have any of the suggested buffs in your bags." or nil
    C.keepLine:SetShown(line ~= nil)
    if line then
        C.keepLine:SetText(line)
        place(C.keepLine, C.keepLine:GetStringHeight(), 4)
    end
    y = y + 12
    for i = #few, 1, -1 do few[i] = nil end
    for i = 1, math.min(LACKING, #C.lackRows) do few[i] = C.lackRows[i] end
    C.lackHead:SetShown(#few > 0)
    if #few > 0 then place(C.lackHead, 30) end
    place(C.lack, C.lack:Fill(few, paintLack))
    C.lackLine:SetShown(#C.lackRows > LACKING)
    if #C.lackRows > LACKING then
        local names = {}
        for i = LACKING + 1, #C.lackRows do names[#names + 1] = C.lackRows[i].name end
        C.lackLine:SetText("Other options include " .. table.concat(names, ", ") .. ".")
        y = y + 4
        place(C.lackLine, C.lackLine:GetStringHeight(), 4)
    end
    C.count()
    C.win:SetBodyHeight(y + 10)
end

-- While the page is open ---------------------------------------------------------------------------------

local EVENTS = { "BAG_UPDATE_DELAYED", "UNIT_AURA", "PLAYER_REGEN_ENABLED", "PLAYER_EQUIPMENT_CHANGED", "PLAYER_LEVEL_UP" }
local function tick(self)
    if InCombatLockdown() then self:SetScript("OnUpdate", nil); return end
    local now = GetTime()
    if now < (C.next or 0) or R.pull then return end
    C.next = now + 0.5
    self:SetScript("OnUpdate", nil)
    C.refresh()
end
function C.onEvent(self, event, unit)
    if event == "UNIT_AURA" and (secret(unit) or unit ~= "player") then return end
    if InCombatLockdown() and event ~= "PLAYER_REGEN_ENABLED" then return end
    self:SetScript("OnUpdate", tick)
end
function C.watch()
    for _, event in ipairs(EVENTS) do pcall(C.watcher.RegisterEvent, C.watcher, event) end
end
function C.unwatch()
    C.watcher:UnregisterAllEvents()
    C.watcher:SetScript("OnUpdate", nil)
end

function C.open(arg)
    local win = C.win or build()
    win:Open(arg)
    return win
end
UI.register("consumables", C.open)
