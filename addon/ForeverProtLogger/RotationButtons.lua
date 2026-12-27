-- Action bar buttons: which button holds which spell or macro, and the glow on the next ability.
-- Part of the rotation display: Rotation.lua describes the whole and the table the files share.
local _, ns = ...
local L = type(ns) == "table" and ns.rotation
if not L then return end
local R = L.R
local GROUND, secret, note, call, plainNumber = L.GROUND, L.secret, L.note, L.call, L.plainNumber
local plainString, settings, spellName = L.plainString, L.settings, L.spellName


-- Action bar buttons --------------------------------------------------------------------------------------

-- Default bars, then Bartender4 and ElvUI by their button names. Each button's `action` (or its "action"
-- attribute) is the slot; GetActionInfo names the spell or macro in it. Only our own child frame is shown
-- or hidden on a button, never the button itself, so nothing protected is touched in combat.
local BARS = { "ActionButton", "MultiBarBottomLeftButton", "MultiBarBottomRightButton", "MultiBarRightButton",
    "MultiBarLeftButton", "MultiBar5Button", "MultiBar6Button", "MultiBar7Button", "BT4Button",
    "ElvUI_Bar1Button", "ElvUI_Bar2Button", "ElvUI_Bar3Button", "ElvUI_Bar4Button", "ElvUI_Bar5Button",
    "ElvUI_Bar6Button", "EABButton" }
local COUNT = { BT4Button = 120, EABButton = 180 }

-- A conditional macro can change spells when equipment changes without a bar edit.
-- False keeps an unreadable macro in the cache so a later refresh can recognize it.
local function macroSpell(id)
    local ok, spell = pcall(GetMacroSpell, id)
    return ok and plainNumber(spell) and spell or false
end

local function actionInfo(slot)
    local ok, kind, id, subtype = pcall(GetActionInfo, slot)
    if not ok then note("action_info", "error"); return end
    if secret(kind) or secret(id) or secret(subtype) then note("action_info", "secret"); return end
    note("action_info", "plain")
    return kind, id, subtype
end

local function macroIndex(slot)
    local text = GetActionText or (C_ActionBar and C_ActionBar.GetActionText)
    local ok, name = pcall(text, slot)
    if not ok or not plainString(name) or name == "" then return end
    local found, index = pcall(GetMacroIndexByName, name)
    if found and plainNumber(index) and index > 0 then return index end
end

-- The slot's spell name, spell ID and macro index, or as a fourth result the item ID of a slot that holds an item.
local resolvedSlots = {}
local function slotSpell(slot, macros, checked)
    local kind, id, subtype = actionInfo(slot)
    local macro
    if kind == "macro" then
        -- A resolved macro reports the spell or item ID in place of the macro index.
        macro = macroIndex(slot)
        if subtype == "item" then return nil, nil, macro, plainNumber(id) and id or nil end
        if subtype == "spell" then
            if macros then resolvedSlots[slot] = plainNumber(id) and id or false end
            if plainNumber(id) then return R.d and spellName(id, R.d), id, macro end
        elseif not macro and plainNumber(id) and id > 0 then
            macro = id
        end
        if not macro then return nil end
        local spell = macros and macros[id]
        if spell == nil and checked then spell = checked[id] end
        if spell == nil then spell = macroSpell(id) end
        if macros then macros[id] = spell end
        id = spell
    elseif kind == "item" then
        return nil, nil, nil, plainNumber(id) and id or nil
    elseif kind ~= "spell" then
        id = nil
    end
    if not plainNumber(id) then return nil, nil, macro end
    return R.d and spellName(id, R.d), id, macro
end

function R.macroBody(macro)
    local ok, body = pcall(GetMacroBody, macro)
    if ok and plainString(body) then return body end
    local found, _, _, text = pcall(GetMacroInfo, macro)
    if found and plainString(text) then return text end
end

-- An explicit fallback stays at its written rank when the player learns a higher one.
-- More complex conditions still use the spell the client reports for the current keys.
local function groundModifiers(macro)
    local body = R.macroBody(macro)
    if not body then return end
    local cast
    for line in body:lower():gmatch("[^\r\n]+") do
        line = line:match("^%s*(.-)%s*$")
        if line ~= "" and line ~= "#showtooltip" and line ~= "#showtooltip consecration" then
            if cast then return end
            cast = line:match("^/cast%s+(.+)$")
            if not cast then return end
        end
    end
    if not cast then return end
    local keys, ranks = {}, {}
    while cast ~= "consecration" do
        local normal = cast:match("^consecration%s*%(rank%s+(%d+)%)$")
        if normal then
            for _, row in ipairs(R.d.ground_ranks or {}) do
                if row.rank == tonumber(normal) and row.spell_id and not ranks[row.spell_id] then
                    ranks[row.spell_id] = true
                    ranks.normal = row.rank
                    return ranks
                end
            end
            return
        end
        local key, rank, rest = cast:match("^%[mod:(%a+)%]%s*consecration%s*%(rank%s+(%d+)%)%s*;%s*(.+)$")
        if (key ~= "shift" and key ~= "ctrl") or keys[key] then return end
        local id
        for _, row in ipairs(R.d.ground_ranks or {}) do
            if row.rank == tonumber(rank) then id = row.spell_id end
        end
        if not id or ranks[id] or id == R.d.spells[GROUND].spell_id then return end
        keys[key], ranks[id], cast = true, key:upper(), rest
    end
    if next(ranks) then
        ranks[R.d.spells[GROUND].spell_id] = true
        return ranks
    end
end

-- The action slot a button shows: its `action` field (Blizzard bars), LibActionButton's `_state_action`, or its
-- "action" attribute. Nil for anything else.
-- The "action" attribute comes first: EllesmereUI rewrites it when a bar pages, and its buttons' `action` field is
-- protected (hidden in combat, and reading it there taints). The field is read only out of combat, for Blizzard's
-- own buttons, which carry no attribute. A hidden or changed binding invalidates a cached field.
local function slotOf(button)
    if type(button.GetAttribute) == "function" then
        local ok, value = pcall(button.GetAttribute, button, "action")
        if not ok or secret(value) or value ~= nil then
            R.slots[button] = nil
            if ok and plainNumber(value) then return value, "attribute" end
            return nil, secret(value) and "secret" or "unavailable"
        end
    end
    local state = button._state_type
    if secret(state) or state ~= nil then
        R.slots[button] = nil
        if plainString(state) and state == "action" and plainNumber(button._state_action) then
            return button._state_action, "state"
        end
        return nil
    end
    if InCombatLockdown and InCombatLockdown() then
        local slot = R.slots[button]
        return slot, slot and "cached field" or "unavailable"
    end
    local slot = button.action
    if not plainNumber(slot) then
        R.slots[button] = nil
        return nil, secret(slot) and "secret" or "unavailable"
    end
    R.slots[button] = slot
    return slot, "field"
end

-- Every button that holds an action slot: the known bar names, then any other frame in the UI (bar addons such as
-- EllesmereUI name their own buttons). The whole-UI scan is costly: it runs again only out of combat, after a bar
-- event or once a minute while no button has been found.
local list, seen                     -- the candidate list being filled and the frames already looked at
local function consider(f)
    if type(f) == "table" and not seen[f] and type(f.GetObjectType) == "function" then
        local ok, kind = pcall(f.GetObjectType, f)
        local button = ok and (kind == "Button" or kind == "CheckButton")
        local slot = button and slotOf(f)
        if slot then table.insert(list, f) end
        seen[f] = not button or slot ~= nil     -- a button with no slot yet is looked at again
    end
end
-- The known bars' button names, built once rather than joined on every look. Every name is looked at each time:
-- a bar addon can number one bar's buttons from 61 (EllesmereUI) or make them after the first look.
local NAMES
local function named()
    if not NAMES then
        NAMES = {}
        for _, prefix in ipairs(BARS) do
            local names = {}
            for i = 1, (COUNT[prefix] or 12) do names[i] = prefix .. i end
            table.insert(NAMES, names)
        end
    end
    for _, names in ipairs(NAMES) do
        for _, name in ipairs(names) do consider(_G[name]) end
    end
end

local LOADED = GetTime()
local function candidates()
    local now = GetTime()
    list, seen = R.cands, R.cands_seen
    if R.cands and ((InCombatLockdown and InCombatLockdown())
        or (not R.bars_changed and (#R.cands > 0 or now - R.cands_time < 60))) then
        -- Buttons of the known bars made since the last look. Bar addons make theirs in the first minute after
        -- loading; later a look every 30 s is enough.
        if now - LOADED < 60 or now - (R.named_time or 0) >= 30 then
            R.named_time = now
            named()
        end
        return R.cands
    end
    R.bars_changed = nil
    list, seen = {}, {}
    named()
    if type(EnumerateFrames) == "function" then
        local f = EnumerateFrames()
        while f do
            consider(f)
            f = EnumerateFrames(f)
        end
    end
    R.cands, R.cands_seen, R.cands_time = list, seen, now
    return list
end

local AURA_NAMES = { ["Devotion Aura"] = true, ["Retribution Aura"] = true, ["Concentration Aura"] = true,
    ["Sanctity Aura"] = true, ["Fire Resistance Aura"] = true, ["Frost Resistance Aura"] = true,
    ["Shadow Resistance Aura"] = true, ["Nature Resistance Aura"] = true, ["Arcane Resistance Aura"] = true }

-- Blizzard and EllesmereUI use stance buttons without action slots. A stance selects the
-- learned aura, even when the form API reports its base spell ID.
local function formAura(icon, id)
    if plainNumber(id) then
        for name in pairs(AURA_NAMES) do
            if R.book and R.book[name] and R.book[name].spell_id == id then return name end
        end
        local info = call("stance_spell", C_Spell and C_Spell.GetSpellInfo, id)
        if type(info) == "table" and plainString(info.name) then
            if AURA_NAMES[info.name] and R.book and R.book[info.name] then return info.name end
            return
        end
    end
    if not plainNumber(icon) then return end
    local match
    for name in pairs(AURA_NAMES) do
        local entry = R.book and R.book[name]
        if entry and call("stance_icon", C_Spell and C_Spell.GetSpellTexture, entry.spell_id) == icon then
            if match then return end
            match = name
        end
    end
    return match
end

local function visibleButton(button)
    if type(button) ~= "table" then return end
    if type(button.IsVisible) ~= "function" then return button end
    local ok, shown = pcall(button.IsVisible, button)
    if ok and not secret(shown) and shown == true then return button end
end

local function stanceButtons(map, ids)
    if type(GetShapeshiftFormInfo) ~= "function" then return end
    local count = call("stance_count", GetNumShapeshiftForms)
    for i = 1, plainNumber(count) and math.min(count, 10) or 10 do
        local button = visibleButton(_G["StanceButton" .. i]) or visibleButton(_G["ShapeshiftButton" .. i])
        if button then
            local ok, icon, _, _, id = pcall(GetShapeshiftFormInfo, i)
            local name = ok and formAura(icon, id)
            if name then
                map[name] = map[name] or {}
                table.insert(map[name], button)
                ids[button] = R.book[name].spell_id
            end
        end
    end
end

-- Only visible macros need another spell check between bar events and the five-second slot scan.
local macros = {}
-- Only claim a conflict when the plain key resolves to the visible macro button.
function R.groundBindings(modifiers)
    local blocked = {}
    if not next(modifiers) or type(GetBindingAction) ~= "function" then return blocked end
    local function binding(key)
        local ok, command = pcall(GetBindingAction, key, true)
        if ok and plainString(command) then return command end
    end
    local function target(command)
        if not command then return end
        local n = command:match("^ACTIONBUTTON(%d+)$")
        local name = n and ("ActionButton" .. n) or command:match("^CLICK ([%w_]+):LeftButton$")
        if name then return _G[name] end
    end
    for key in ("1234567890-="):gmatch(".") do
        local button = target(binding(key))
        local ranks = button and modifiers[button]
        if ranks then
            for _, mod in ipairs({ "SHIFT", "CTRL" }) do
                local command = binding(mod .. "-" .. key)
                if command and command ~= "" and target(command) ~= button then
                    blocked[button] = blocked[button] or {}
                    blocked[button][mod] = mod .. "+" .. key
                end
            end
        end
    end
    return blocked
end

R.itemBar, R.macroBar = {}, {}
local function buttonsByName()
    local now = GetTime()
    local checked
    if R.bar and R.bar_time and not R.slots_changed and now - R.bar_time < 5 then
        local changed = false
        for slot, previous in pairs(resolvedSlots) do
            local kind, id, subtype = actionInfo(slot)
            if kind ~= "macro" or subtype ~= "spell" or id ~= previous then changed = true end
        end
        for id, spell in pairs(macros) do
            macros[id] = macroSpell(id)
            if macros[id] ~= spell then changed = true end
        end
        if not changed then return R.bar end
        -- Reuse this refresh's readings even when a macro became unreadable.
        checked, macros = macros, {}
    else
        for id in pairs(macros) do macros[id] = nil end
    end
    for slot in pairs(resolvedSlots) do resolvedSlots[slot] = nil end
    R.slots_changed = nil
    local map, ids = R.bar or {}, R.bar_ids or {}           -- refilled in place
    local items = R.itemBar                                 -- item ID -> the buttons that use it (ItemCues.lua)
    local indexes = R.macroBar                              -- button -> its macro's index (TrinketPlan.lua)
    local modifiers, parsed = {}, {}
    for _, buttons in pairs(map) do for k = #buttons, 1, -1 do buttons[k] = nil end end
    for id in pairs(items) do items[id] = nil end
    for button in pairs(ids) do ids[button] = nil end
    for button in pairs(indexes) do indexes[button] = nil end
    for _, button in ipairs(candidates()) do
        local slot = slotOf(button)
        local name, id, macro, item
        if slot and visibleButton(button) then name, id, macro, item = slotSpell(slot, macros, checked) end
        if item then
            items[item] = items[item] or {}
            table.insert(items[item], button)
        end
        indexes[button] = macro
        if (name == GROUND or not id) and macro and not item and R.d and R.d.spells[GROUND] then
            if parsed[macro] == nil then parsed[macro] = groundModifiers(macro) or false end
            modifiers[button] = parsed[macro]
            if parsed[macro] then name = GROUND end
        end
        if name then
            map[name] = map[name] or {}
            table.insert(map[name], button)
            ids[button] = id
        end
    end
    stanceButtons(map, ids)
    for name, buttons in pairs(map) do if #buttons == 0 then map[name] = nil end end
    R.bar, R.bar_ids, R.bar_time = map, ids, now
    R.groundModifiers = modifiers
    R.blockedKeys = R.groundBindings(modifiers)
    return map
end

R.buttonMap = buttonsByName

-- One animated highlight per button (UIGlow.lua), shared by everything that marks a button. The callers say what Lua
-- knows, each in its own field: `advice` for the rotation (R.glow), `item` for potions and worn items (ItemCues.lua),
-- `stun` (StunCue.lua), and `swap` for a macro that puts a trinket back on (TrinketPlan.lua). Gold wins over blue. The
-- red cues that hang on hidden health or mana are armed on the same highlight by Emergency.lua and ItemCues.lua, and win
-- over both while the client shows them.
local BAR_LEVEL = 40            -- frame levels above the button: EllesmereUI raises its borders by up to 30
function R.glowOf(button)
    local g = R.glows[button]
    if g then return g end
    local UI = ns.ui
    if not (UI and UI.glow) then return end
    local ok, made = pcall(UI.glow, button, nil, BAR_LEVEL)
    if not ok or not made then R.glow_error = tostring(made); return end
    R.glows[button] = made
    return made
end

-- `kind` is "gold", "blue" or nil. The same answer again costs one comparison.
function R.light(button, owner, kind)
    local g = R.glows[button] or kind and R.glowOf(button)
    if not g or g[owner] == kind then return end
    g[owner] = kind
    local a, b = g.advice, g.item
    g:Set((a == "gold" or b == "gold") and "gold" or a or b or g.swap or g.stun)
    R.glow_style = ns.ui.glowStyle or R.glow_style
end

-- A gold highlight that the client shows only above a share of your hidden mana (RotationSolo.lua). `set` comes from
-- UI.armed; nil takes it away.
local function lightOnMana(button, set)
    local g = R.glows[button] or set and R.glowOf(button)
    if not g or g.mana == set then return end
    g.mana = set
    g:Arm(set)
    if set and not g:Paint(R.soloPlay.mana) then note("solo_mana", "no colour") end
end

-- The words over a highlight: the key of a macro's Consecration rank, or the pull sizes of a seal.
local function label(g, text)
    if type(text) == "string" then
        if not g.modifier then
            local top = CreateFrame("Frame", nil, g)            -- over the highlight's own three layers
            top:SetAllPoints(g)
            top:SetFrameLevel((g:GetFrameLevel() or 0) + 4)
            g.modifier = top:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
            g.modifier:SetPoint("CENTER", g, "CENTER", 0, 0)
            g.modifier:SetShadowColor(0, 0, 0, 1)
            g.modifier:SetShadowOffset(1, -1)
        end
        g.modifier:SetText(text)
        g.modifier:Show()
    elseif g.modifier then g.modifier:Hide() end
end

local ONE, WANT, KIND, EMPTY = {}, {}, {}, {}
-- The self-check (SelfCheck.lua): read each highlighted button's slot again and count a button whose slot now holds
-- another spell. A slot that reads as nothing (an unresolved macro, a secret value) is not counted.
local requested = {}
local function verifyGlows(want, names)
    for name in pairs(requested) do requested[name] = nil end
    for _, name in ipairs(names) do requested[name] = true end
    local checked, wrong, detail = 0, 0, nil
    for button in pairs(want) do
        local slot = slotOf(button)
        local name = plainNumber(slot) and slotSpell(slot) or nil
        if plainString(name) then
            checked = checked + 1
            if not requested[name] then
                wrong = wrong + 1
                detail = detail or (name .. " in slot " .. slot .. " highlighted for " .. tostring(names[1]))
            end
        end
    end
    R.selfCheck.glowResult(checked, wrong, detail)
end

-- Lights the buttons holding `names` and clears the rest. `kinds[name]` is "blue" for something to consider, "gold",
-- the default, for what to press now, or a set of UI.armed for gold that depends on your mana.
function R.glow(names, kinds)
    R.groundMatch, R.blockedKey, R.groundHelp = nil, nil, nil
    if type(names) ~= "table" then ONE[1] = names; names = ONE end
    local on = settings().buttons ~= false and L.frame and L.frame:IsShown()
    local want = WANT
    local ground, modifier, conflict
    for button in pairs(want) do want[button], KIND[button] = nil, nil end
    -- Read slots before combat and after bar changes. With no requested
    -- highlights, the next request can check the age of the existing map.
    if on and (names[1] or not R.bar or R.slots_changed or R.bars_changed) then
        local map = buttonsByName()
        for _, name in ipairs(names) do
            local list = map[name] or EMPTY
            -- an aura is valued at the spellbook's rank, and a lower rank doesn't count as running it: only a
            -- button with that rank glows, and none when the bars hold only lower ranks
            local top = AURA_NAMES[name] and R.book and R.book[name] and R.book[name].spell_id
            if name == GROUND then
                top = R.groundID
                ground = #list == 0 and "unmapped" or "rank missing"
            end
            for _, button in ipairs(list) do
                local ranks = name == GROUND and R.groundModifiers and R.groundModifiers[button]
                if ranks then
                    local target = top or R.d.spells[GROUND].spell_id
                    want[button] = ranks[target]
                elseif not top or (R.bar_ids or {})[button] == top then
                    want[button] = R.glowLabels and R.glowLabels[name] or true
                end
                if want[button] and KIND[button] ~= "gold" then KIND[button] = kinds and kinds[name] or "gold" end
                if name == GROUND and want[button] then
                    ground = "matched"
                    if type(want[button]) == "string" then
                        if modifier and modifier ~= want[button] then conflict = true end
                        modifier = want[button]
                        local blocked = R.blockedKeys and R.blockedKeys[button]
                        if blocked and blocked[modifier] then R.blockedKey = blocked[modifier] end
                    end
                end
            end
        end
    end
    if ground then
        R.groundMatch = ground
        note("ground_button", ground)
        if ground == "rank missing" and R.groundID then
            if R.groundID == R.d.spells[GROUND].spell_id then
                for _, ranks in pairs(R.groundModifiers or {}) do
                    if ranks and ranks.normal and not ranks[R.groundID] then
                        R.groundHelp = "End the macro with Consecration (omit the rank)"
                        break
                    end
                end
            elseif R.groundRank then
                R.groundHelp = "No button matched Consecration Rank " .. R.groundRank
            end
        end
    end
    for button, g in pairs(R.glows) do
        if not want[button] then
            R.light(button, "advice", nil)
            lightOnMana(button, nil)
            label(g, nil)
        end
    end
    for button, key in pairs(want) do
        local kind = KIND[button]
        local set = type(kind) == "table" and kind or nil
        R.light(button, "advice", not set and kind or nil)
        lightOnMana(button, set)
        if R.glows[button] then label(R.glows[button], key) end
        local ranks = R.groundModifiers and R.groundModifiers[button]
        if ranks then
            local plain = ranks.normal and not ranks[R.d.spells[GROUND].spell_id] and ("rank " .. ranks.normal) or "full"
            note("ground_macro", key == true and plain or key)
        end
    end
    if R.selfCheck and next(want) and R.selfCheck.glowDue() then verifyGlows(want, names) end
    -- A single panel hint cannot describe two macros with opposite key assignments.
    if not conflict then return modifier end
end
R.glows, R.slots = {}, {}

local function checkBinding(key, add)
    if key and key ~= "" then
        key = key:upper()
        if not key:match("^[A-Z0-9]+$") or #key > 20 then
            add("Use a single key, for example /fpl rotation check 1")
        else
            local function read(combo, overrides)
                if type(GetBindingAction) ~= "function" then return end
                local ok, command = pcall(GetBindingAction, combo, overrides)
                if ok and plainString(command) then return command:gsub("|", "||") end
            end
            local function label(command)
                if not command then return "unavailable" end
                if command == "" then return "unbound" end
                return command:gsub("^ACTIONPAGE(%d+)$", "Action Page %1")
                              :gsub("^BONUSACTIONBUTTON(%d+)$", "Pet Action Button %1")
            end
            local base
            for _, prefix in ipairs({ "", "SHIFT-", "CTRL-" }) do
                local combo = prefix .. key
                local active, saved = read(combo, true), read(combo, false)
                if prefix == "" then base = active end
                local line = combo .. " -> " .. label(active)
                if saved and saved ~= active then line = line .. " (configured " .. label(saved) .. ")" end
                if base and base ~= "" and active and active ~= "" and active ~= base then
                    line = line .. " uses a different action"
                end
                add(line)
            end
        end
    end
end

-- What the highlight can read on the bars, said in chat and saved in FPLRotationDB.button_check.
function R.checkButtons(say, key)
    local out = {}
    local function add(line) table.insert(out, line); say(line) end
    add("GetActionInfo: " .. type(GetActionInfo) .. ", GetMacroSpell: " .. type(GetMacroSpell)
        .. ", C_ActionBar: " .. type(C_ActionBar))
    local found = 0
    for _, prefix in ipairs(BARS) do
        local n, slots, sample = 0, 0, nil
        for i = 1, (COUNT[prefix] or 12) do
            local button = _G[prefix .. i]
            if type(button) == "table" then
                n = n + 1
                local slot, from = slotOf(button)
                if plainNumber(slot) then
                    slots = slots + 1
                    if not sample then
                        local ok, kind, id, subtype = pcall(GetActionInfo, slot)
                        sample = string.format("%s%d slot %d (%s): %s %s %s -> %s", prefix, i, slot, from,
                            ok and "ok" or "error", secret(kind) and "secret" or tostring(kind),
                            secret(id) and "secret" or tostring(id), tostring(slotSpell(slot)))
                        if ok and not secret(kind) and kind == "macro" then
                            local _, _, macro = slotSpell(slot)
                            local ranks = macro and R.d and R.d.spells[GROUND] and groundModifiers(macro)
                            sample = sample .. " (" .. (plainString(subtype) and subtype or "macro")
                                .. ", index " .. tostring(macro or "unknown") .. (ranks and ", ranks found)" or ")")
                        end
                    end
                elseif not sample then
                    sample = prefix .. i .. ": slot " .. (from or "unavailable")
                end
            end
        end
        if n > 0 then
            found = found + n
            add(string.format("%s: %d buttons, %d with a slot. %s", prefix, n, slots, sample or ""))
        end
    end
    if found == 0 then add("No known action bar buttons found.") end
    R.bars_changed, R.bar_time = true, nil
    local visible, other = 0, {}
    for _, button in ipairs(candidates()) do
        if visibleButton(button) and slotOf(button) then
            visible = visible + 1
            local ok, name = pcall(button.GetName, button)
            local prefix = ok and plainString(name) and name:gsub("%d+$", "") or "unnamed"
            other[prefix] = (other[prefix] or 0) + 1
        end
    end
    local kinds = {}
    for prefix, n in pairs(other) do table.insert(kinds, prefix .. " x" .. n) end
    table.sort(kinds)
    add(string.format("EnumerateFrames: %s. Shown buttons with a slot: %d (%s)", type(EnumerateFrames), visible,
        table.concat(kinds, ", ")))
    local names = {}
    for name, list in pairs(buttonsByName()) do table.insert(names, name .. " x" .. #list) end
    table.sort(names)
    add("Spells on buttons: " .. (#names > 0 and table.concat(names, ", ") or "none"))
    for button, ranks in pairs(R.groundModifiers or {}) do
        if ranks then
            local slot = slotOf(button)
            local parts = { "normal rank " .. (ranks.normal or "highest") }
            for _, row in ipairs(R.d.ground_ranks or {}) do
                local key = ranks[row.spell_id]
                if type(key) == "string" then table.insert(parts, key .. " rank " .. row.rank) end
            end
            add("Consecration slot " .. tostring(slot or "?") .. "  " .. table.concat(parts, ", "))
            if not ranks[R.d.spells[GROUND].spell_id] then
                add("For full rank, end this macro with Consecration without a rank number.")
            end
        end
    end
    if ns.trinkets then ns.trinkets.checkMacros(add) end
    local shown = 0
    for _, g in pairs(R.glows) do if g.kind then shown = shown + 1 end end
    add(string.format("Highlight: %s. Made: %d, shown: %d, setting: %s, frame shown: %s, last error: %s",
        R.glow_style or "none yet",
        (function() local c = 0; for _ in pairs(R.glows) do c = c + 1 end; return c end)(), shown,
        tostring(settings().buttons ~= false), tostring(L.frame and L.frame:IsShown() or false), R.glow_error or "none"))
    checkBinding(key, add)
    local db = FPLRotationDB
    if type(db) == "table" then db.button_check = { time = time(), lines = out } end
end

L.AURA_NAMES, L.formAura = AURA_NAMES, formAura
