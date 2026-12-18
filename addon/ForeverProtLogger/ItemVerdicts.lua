-- Wear, Keep or Sell for gear in the bags and bank: one tooltip line and /fpl gear list. The PC builds the
-- verdicts into FPLGearScores.verdicts (pipeline/inventory_verdicts.py), keyed by item variant; nothing here
-- scores items or runs outside a tooltip or the command.
local _, ns = ...
local E = ns.itemEstimate
local plain, read, itemKey = E.plain, E.read, E.itemKey
local shownTips = { GameTooltip = true, ItemRefTooltip = true }
local COLORS = { Wear = { 0.25, 1, 0.25 }, Keep = { 0.4, 0.75, 1 }, Sell = { 0.7, 0.7, 0.7 } }
local PREFIX = "FPL: "

local function text(entry)
    return PREFIX .. entry.verdict .. (entry.why and entry.why ~= "" and (" (" .. entry.why .. ")") or "")
end

local function verdictFor(link)
    local key = itemKey(link)
    local profession = E.professionOnly(key)
    if profession then return { verdict = "Keep", why = profession } end
    local cache = FPLGearScores
    if type(cache) ~= "table" or type(cache.verdicts) ~= "table" then return nil end
    local entry = key and cache.verdicts[key]
    if type(entry) == "table" and COLORS[entry.verdict] then return entry end
end

-- A character-pane tooltip shows a worn item: a bag verdict would describe a copy that is no longer in the bags.
local function onCharacterPane(tooltip)
    local info = read(tooltip.GetPrimaryTooltipInfo, tooltip)
    return plain(info, "table") and info.getterName == "GetInventoryItem"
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
    if not shownTips[name] or onCharacterPane(tooltip) then return end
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

-- /fpl gear list: every saved bag and bank item with its verdict, Wear first, and the Sell total.
function ns.showVerdicts(say)
    local cache = FPLGearScores
    if type(cache) ~= "table" or type(cache.verdicts) ~= "table" then
        say("No wear/keep/sell list yet: the PC builds it with the gear scores, then /reload.")
        return
    end
    local rows, total = {}, 0
    for key, saved in pairs(cache.verdicts) do
        if type(saved) == "table" and ORDER[saved.verdict] then
            local profession = E.professionOnly(key)
            local entry = profession and { name = saved.name, where = saved.where, verdict = "Keep", why = profession }
                or saved
            rows[#rows + 1] = entry
            if entry.verdict == "Sell" then total = total + (tonumber(entry.sell) or 0) end
        end
    end
    if #rows == 0 then say("No gear in the saved bags or bank."); return end
    table.sort(rows, function(a, b)
        if a.verdict ~= b.verdict then return ORDER[a.verdict] < ORDER[b.verdict] end
        return tostring(a.name) < tostring(b.name)
    end)
    say("Bags and bank from snapshot #" .. tostring(cache.snapshot_id) .. ":")
    for _, entry in ipairs(rows) do
        say("  " .. entry.verdict .. ": " .. tostring(entry.name) .. (entry.why and (" (" .. entry.why .. ")") or "")
            .. (entry.where == "bank" and " [bank]" or ""))
    end
    if total > 0 then say("  Selling all Sell items: " .. money(total)) end
end

local processor = TooltipDataProcessor
local itemType = Enum and Enum.TooltipDataType and Enum.TooltipDataType.Item
if processor and type(processor.AddTooltipPostCall) == "function" and itemType ~= nil then
    processor.AddTooltipPostCall(itemType, onItem)
end

ns.itemVerdicts = { text = text, verdictFor = verdictFor }
