-- Wear, Keep or Sell for gear in the bags and bank: one tooltip line, /fpl gear list and the list on the equipment page
-- (GearView.lua). The PC builds the verdicts into FPLGearScores.verdicts (pipeline/inventory_verdicts.py), keyed by item
-- variant, and the pieces a quest trades for better ones into FPLGearScores.trade_ups, keyed by item ID, so those show
-- the reason on a loot roll too. Nothing here scores items or runs outside a tooltip, the command or that page.
local _, ns = ...
local E = ns.itemEstimate
local plain, read, itemKey = E.plain, E.read, E.itemKey
local shownTips = { GameTooltip = true, ItemRefTooltip = true }
-- As on the equipment page.
local COLORS = { Wear = { 0.51, 0.86, 0.71 }, Keep = { 1, 0.77, 0.46 }, Sell = { 1, 0.58, 0.52 } }
local PREFIX = "FPL: "

local function text(entry)
    return PREFIX .. entry.verdict .. (entry.why and entry.why ~= "" and (" (" .. entry.why .. ")") or "")
end

-- Whether the table was built for the character logged in: true, false, or nil when the client doesn't say.
local function ownTable(cache)
    local guid = read(UnitGUID, "player")
    if not plain(guid, "string") then return nil end
    return guid == cache.character_guid
end

-- The saved verdict as far as the gear worn now supports it. Wear and Sell compare with the gear worn when the PC
-- built the table; when that gear has changed or can't be read the item is kept, unless it still loses to the gear
-- worn now. Selling can't be undone after the vendor's buyback list is gone, so doubt always ends in Keep.
local function supported(cache, key, entry, own)
    if entry.verdict == "Keep" then return entry end
    local why, loses
    if own == nil then why = "can't read your character now"
    else why, loses = ns.itemCompare.verdictDoubt(cache, key) end
    if not why or (loses and entry.verdict == "Sell") then return entry end
    return { name = entry.name, where = entry.where, verdict = "Keep", why = why, doubt = true }
end

local function verdictFor(link)
    local key = itemKey(link)
    local profession = E.professionOnly(key)
    if profession then return { verdict = "Keep", why = profession } end
    local cache = FPLGearScores
    if type(cache) ~= "table" or type(cache.verdicts) ~= "table" then return nil end
    local entry = key and cache.verdicts[key]
    local own = ownTable(cache)
    if own == false then return nil end
    if entry == nil and key and type(cache.trade_ups) == "table" then
        local why = cache.trade_ups[tonumber(key:match("^item:(%d+):"))]
        return type(why) == "string" and { verdict = "Keep", why = why } or nil
    end
    if type(entry) ~= "table" or not COLORS[entry.verdict] then return nil end
    return supported(cache, key, entry, own)
end

-- A character-pane tooltip shows a worn item: a bag verdict would describe a copy that is no longer in the bags.
local function onCharacterPane(tooltip)
    local info = read(tooltip.GetPrimaryTooltipInfo, tooltip)
    if not plain(info, "table") or info.getterName == nil then return false end
    -- a hidden name could be the character pane's
    return not plain(info.getterName, "string") or info.getterName == "GetInventoryItem"
end

local function alreadyShown(name, line)
    local count = read(_G[name].NumLines, _G[name])
    if not plain(count, "number") then return true end
    for i = count, 1, -1 do
        local label = _G[name .. "TextLeft" .. i]
        if label and read(label.GetText, label) == line then return true end
    end
    return false
end

local function onItem(tooltip, data)
    if not plain(tooltip, "table") or read(tooltip.IsForbidden, tooltip) then return end
    local name = read(tooltip.GetName, tooltip)
    if not shownTips[name] or not ns.itemCompare.tooltipsOn() or onCharacterPane(tooltip) then return end
    local link = plain(data, "table") and plain(data.hyperlink, "string") and data.hyperlink
    if not link then
        local ok, _, got = pcall(tooltip.GetItem, tooltip)
        link = ok and plain(got, "string") and got
    end
    if not link then return end
    local entry = verdictFor(link)
    if not entry then return end
    local line = text(entry)
    if alreadyShown(name, line) then return end
    local c = COLORS[entry.verdict]
    tooltip:AddLine(line, c[1], c[2], c[3], true)
end

local ORDER = { Wear = 1, Keep = 2, Sell = 3 }

local function money(copper)
    local g, s, c = math.floor(copper / 10000), math.floor(copper / 100) % 100, copper % 100
    local parts = {}
    if g > 0 then parts[#parts + 1] = g .. "g" end
    if s > 0 then parts[#parts + 1] = s .. "s" end
    if c > 0 or #parts == 0 then parts[#parts + 1] = c .. "c" end
    return table.concat(parts, " ")
end

-- Every saved bag and bank item with its verdict, Wear first, or nil and the reason there is no list. doubt marks an
-- item kept only because its saved verdict can't be trusted now.
local function list()
    local cache = FPLGearScores
    if type(cache) ~= "table" or type(cache.verdicts) ~= "table" then
        return nil, "No wear/keep/sell list yet: the PC builds it with the gear scores, then /reload."
    end
    local own = ownTable(cache)
    if own == false then return nil, "These gear scores are for another character." end
    local rows = {}
    for key, saved in pairs(cache.verdicts) do
        if type(saved) == "table" and ORDER[saved.verdict] then
            local profession = E.professionOnly(key)
            local entry = profession and { name = saved.name, where = saved.where, verdict = "Keep", why = profession }
                or supported(cache, key, saved, own)
            rows[#rows + 1] = { key = key, name = tostring(entry.name), where = entry.where, verdict = entry.verdict,
                why = entry.why, sell = entry.verdict == "Sell" and tonumber(entry.sell) or nil, doubt = entry.doubt }
        end
    end
    table.sort(rows, function(a, b)
        if a.verdict ~= b.verdict then return ORDER[a.verdict] < ORDER[b.verdict] end
        if a.name ~= b.name then return a.name < b.name end
        return a.key < b.key
    end)
    return rows
end

-- /fpl gear list: the list in chat, and the Sell total.
function ns.showVerdicts(say)
    local rows, why = list()
    if not rows then say(why); return end
    if #rows == 0 then say("No gear in the saved bags or bank."); return end
    say("Bags and bank from snapshot #" .. tostring(FPLGearScores.snapshot_id) .. ":")
    local total = 0
    for _, entry in ipairs(rows) do
        total = total + (entry.sell or 0)
        say("  " .. entry.verdict .. ": " .. entry.name .. (entry.why and (" (" .. entry.why .. ")") or "")
            .. (entry.where == "bank" and " [bank]" or ""))
    end
    if total > 0 then say("  Selling all Sell items: " .. money(total)) end
end

local processor = TooltipDataProcessor
local itemType = Enum and Enum.TooltipDataType and Enum.TooltipDataType.Item
if processor and type(processor.AddTooltipPostCall) == "function" and itemType ~= nil then
    processor.AddTooltipPostCall(itemType, onItem)
end

ns.itemVerdicts = { text = text, verdictFor = verdictFor, list = list, money = money }
