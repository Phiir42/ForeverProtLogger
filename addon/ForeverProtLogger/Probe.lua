-- ForeverProtLogger: the probe and the combat-log capture test (debug mode).
-- The .toc loads it after the files above it. The module tables, constants and DB come from
-- ForeverProtLogger.lua through the addon's private table (ns.core).
local ADDON_NAME, ns = ...
local C = ns.core
local VERSION, SCHEMA_VERSION, U, API, API_CHOICE, Tip = C.VERSION, C.SCHEMA_VERSION, C.U, C.API, C.API_CHOICE, C.Tip
local UI, Ev, Clock, P, Probe, Snap = C.UI, C.Ev, C.Clock, C.P, C.Probe, C.Snap
local Bank, Pulls, Autolog, captureCall, sortedKeys = C.Bank, C.Pulls, C.Autolog, C.captureCall, C.sortedKeys
local DB
C.onDB(function(db) DB = db end)

-- =========================================================================
-- Probe (debug mode): what exists on this client, with sample returns
-- =========================================================================
function P.line(s) P.out[#P.out + 1] = s end
function P.section(s) P.line(""); P.line("== " .. s .. " ==") end

function P.fmtTable(t, depth)
    if depth > 2 then return "{...}" end
    local keys = sortedKeys(t)
    local parts = {}
    for i, k in ipairs(keys) do
        if i > 40 then parts[#parts + 1] = "...(" .. #keys .. " keys)"; break end
        parts[#parts + 1] = tostring(k) .. "=" .. P.fmtVal(t[k], depth + 1)
    end
    return "{" .. table.concat(parts, ", ") .. "}"
end

function P.fmtVal(v, depth)
    depth = depth or 0
    if U.isSecret(v) then
        local ok, s = pcall(tostring, v)
        if ok and type(s) == "string" and not U.isSecret(s) then return "<secret:" .. s .. ">" end
        return "<secret>"
    end
    local tv = type(v)
    if tv == "nil" then return "nil"
    elseif tv == "string" then return string.format("%q", v)
    elseif tv == "number" then
        if v == math.floor(v) and math.abs(v) < 1e15 then return string.format("%.0f", v) end
        return string.format("%.6g", v)
    elseif tv == "table" then return P.fmtTable(v, depth)
    elseif tv == "boolean" then return tostring(v)
    else return "<" .. tv .. ">" end
end

function P.fmtReturns(n, r)
    if n == 0 then return "(no return values)" end
    local parts = {}
    for i = 1, n do parts[i] = P.fmtVal(r[i]) end
    return table.concat(parts, ", ")
end

-- Call the function at path with the given args; print one line.
function P.call(label, path, ...)
    local fn = U.resolve(path)
    if fn == nil then P.line(label .. ": MISSING"); return nil end
    if type(fn) ~= "function" then P.line(label .. ": exists but is a " .. type(fn)); return nil end
    Ev.currentCall = label
    local ok, n, r = captureCall(pcall(fn, ...))
    Ev.currentCall = nil
    if not ok then P.line(label .. ": ERROR " .. tostring(r[1])); return nil end
    local okF, txt = pcall(P.fmtReturns, n, r)
    P.line(label .. ": " .. (okF and txt or ("FORMAT ERROR " .. tostring(txt))))
    return n, r
end

function P.exists(path)
    local v = U.resolve(path)
    P.line(path .. ": " .. (v == nil and "MISSING" or ("exists (" .. type(v) .. ")")))
    return v ~= nil
end

-- One section; an error ends that section only.
function P.sec(name, fn)
    P.section(name)
    local ok, err = pcall(fn)
    if not ok then P.line("SECTION CRASHED HERE: " .. tostring(err)) end
end

function P.dumpNamespace(nsName)
    local ns = U.resolve(nsName)
    if type(ns) ~= "table" then P.line(nsName .. ": MISSING"); return end
    local keys = {}
    for k, v in pairs(ns) do keys[#keys + 1] = tostring(k) .. (type(v) == "function" and "" or ("(" .. type(v) .. ")")) end
    table.sort(keys)
    P.line(nsName .. " (" .. #keys .. " keys): " .. table.concat(keys, ", "))
end

function P.searchGlobals(patterns)
    for _, pat in ipairs(patterns) do
        local hits = {}
        for k, v in pairs(_G) do
            if type(k) == "string" and type(v) == "function" and k:find(pat) then hits[#hits + 1] = k end
        end
        table.sort(hits)
        if #hits > 60 then
            local n = #hits
            for i = #hits, 61, -1 do hits[i] = nil end
            hits[#hits + 1] = "...(" .. n .. " in all)"
        end
        P.line("global functions matching '" .. pat .. "': " .. (#hits > 0 and table.concat(hits, ", ") or "none"))
    end
end

function P.tipLines(label, fnPath, ...)
    local fn = U.resolve(fnPath)
    if type(fn) ~= "function" then P.line(label .. ": MISSING"); return nil end
    local ok, data = pcall(fn, ...)
    if not ok then P.line(label .. ": ERROR " .. tostring(data)); return nil end
    if U.isSecret(data) or type(data) ~= "table" or U.isSecret(data.lines) or type(data.lines) ~= "table" then
        P.line(label .. ": " .. P.fmtVal(data)); return nil
    end
    P.line(label .. ": " .. #data.lines .. " lines")
    for _, l in ipairs(data.lines) do
        local okL, txt = pcall(function()
            local lt, rt = l.leftText, l.rightText
            if U.isSecret(lt) or U.isSecret(rt) then return "<secret line>" end
            return tostring(lt or "") .. ((rt and rt ~= "") and ("   >> " .. tostring(rt)) or "")
        end)
        P.line("      " .. (okL and txt or "<unreadable line>"))
    end
    return data
end

function P.scanLines(label, method, ...)
    local lines = Tip.scan(method, ...)
    P.line(label .. " -> " .. (lines and (#lines .. " lines (ID lines from other addons dropped)") or "nothing"))
    for _, l in ipairs(lines or {}) do P.line("    " .. l.l .. (l.r and ("   >> " .. l.r) or "")) end
end

function Probe.sections1()
    P.sec("Build", function()
        P.call("GetBuildInfo()", "GetBuildInfo")
        local okB, iface = pcall(function() return select(4, GetBuildInfo()) end)
        P.line("select(4, GetBuildInfo()) = " .. tostring(okB and U.clean(iface) or "ERROR") .. "   (use for ## Interface:)")
        P.line("_VERSION = " .. tostring(_VERSION))
        P.line("WOW_PROJECT_ID = " .. tostring(WOW_PROJECT_ID) .. ", WOW_PROJECT_CLASSIC = " .. tostring(WOW_PROJECT_CLASSIC))
        P.call("GetClassicExpansionLevel()", "GetClassicExpansionLevel")
        P.call("GetExpansionLevel()", "GetExpansionLevel")
    end)
    P.sec("Compatibility layer (confirmed on Forever 2026-12-08)", function()
        local names = {}
        for k in pairs(API_CHOICE) do names[#names + 1] = k end
        table.sort(names)
        for _, k in ipairs(names) do P.line("API." .. k .. " -> " .. API_CHOICE[k]) end
    end)
    P.sec("Stats", function()
        for i = 1, 5 do P.call("UnitStat(player," .. i .. ")", "UnitStat", "player", i) end
        P.call("UnitArmor(player)", "UnitArmor", "player")
        P.call("UnitDefenseSkill(player)", "UnitDefenseSkill", "player")
        P.call("UnitAttackPower(player)", "UnitAttackPower", "player")
        P.call("UnitDamage(player)", "UnitDamage", "player")
        P.call("UnitAttackSpeed(player)", "UnitAttackSpeed", "player")
        P.call("UnitHealthMax(player)", "UnitHealthMax", "player")
        P.call("UnitHealth(player)", "UnitHealth", "player")
        P.call("UnitPowerMax(player,0)", "UnitPowerMax", "player", 0)
        P.call("UnitPower(player,0)", "UnitPower", "player", 0)
        for _, f in ipairs({ "GetDodgeChance", "GetParryChance", "GetBlockChance", "GetShieldBlock", "GetCritChance" }) do
            P.call(f .. "()", f)
        end
        P.call("GetSpellCritChance(2)", "GetSpellCritChance", 2)
        for _, f in ipairs({ "GetHitModifier", "GetSpellHitModifier" }) do P.call(f .. "()", f) end
        P.call("GetSpellBonusDamage(2)", "GetSpellBonusDamage", 2)
        for _, f in ipairs({ "GetSpellBonusHealing", "GetManaRegen", "GetExpertise", "GetExpertisePercent" }) do
            P.call(f .. "()", f)
        end
        local names = Snap.crNames()
        local nz = {}
        for i = 1, 30 do
            local r, b = U.get("GetCombatRating", i), U.get("GetCombatRatingBonus", i)
            if (type(r) == "number" and r ~= 0) or (type(b) == "number" and b ~= 0) then
                nz[#nz + 1] = string.format("%d%s=%s/%s", i, names[i] and ("(" .. names[i] .. ")") or "", tostring(r), tostring(b))
            end
        end
        P.line("GetCombatRating/Bonus(1..30) non-zero: " .. (#nz > 0 and table.concat(nz, ", ") or "none"))
    end)
end

function Probe.sections2()
    P.sec("Talents", function()
        P.call("C_ClassTalents.GetActiveConfigID()", "C_ClassTalents.GetActiveConfigID")
        P.call("C_SpecializationInfo.GetSpecialization()", "C_SpecializationInfo.GetSpecialization")
        P.call("C_SpecializationInfo.GetSpecializationInfo(1)", "C_SpecializationInfo.GetSpecializationInfo", 1)
        P.call("GetNumUnspentTalents()", "GetNumUnspentTalents")
        Snap.cur = { missing = {}, api = {} }
        local okT, t = pcall(Snap.talents)
        Snap.cur = nil
        if not okT then P.line("Snap.talents ERROR " .. tostring(t)); return end
        P.line(string.format("talents: config %s, %d nodes, %s points, summary %s (%s)", tostring(t.config_id),
            #t.nodes, tostring(t.points), tostring(t.summary), tostring(t.tab_source)))
        for _, tab in ipairs(t.tabs) do
            P.line(string.format("  tab %d %s: %d points, x %s-%s", tab.index, tab.name, tab.points, tostring(tab.min_x), tostring(tab.max_x)))
        end
        local shown, named, ranked, rankedNamed, disagree, first = 0, 0, 0, 0, 0, nil
        for _, n in ipairs(t.nodes) do
            if n.name ~= nil then named = named + 1 end
            if n.rank > 0 then
                ranked = ranked + 1
                if n.name ~= nil then rankedNamed = rankedNamed + 1 end
                first = first or n
            end
            if n.rank_raw then disagree = disagree + 1 end
            if n.rank > 0 and shown < 3 then
                shown = shown + 1
                P.line(string.format("  %s %d/%s: desc=%s | desc_rank=%s", tostring(n.name), n.rank, tostring(n.max_rank),
                    P.fmtVal(n.desc), P.fmtVal(n.desc_rank)))
            end
        end
        P.line(string.format("  names: %d of %d nodes named, %d of %d ranked nodes named; rank fields disagree on %d node(s)",
            named, #t.nodes, rankedNamed, ranked, disagree))
        P.call("C_Traits.ConfigHasStagedChanges(config)", "C_Traits.ConfigHasStagedChanges", t.config_id)
        if first then
            -- Every field of one ranked node: which rank fields exist and agree.
            P.call("C_Traits.GetNodeInfo(config," .. tostring(first.node_id) .. ")", "C_Traits.GetNodeInfo",
                t.config_id, first.node_id)
        end
        P.line("  C_Traits.GetGroupDisplayInfoByTreeID: " .. P.fmtVal(t.groups_raw))
    end)
    P.sec("Spells", function()
        local slot, id
        Snap.eachSpellSlot(function(what, _, sp, s)
            if what == "slot" and not slot and U.strip(sp.name) == "Holy Shield" then slot, id = s, sp.spellID end
        end)
        local okN, n = pcall(API.GetNumSpellTabs)
        P.line("spellbook skill lines: " .. (okN and P.fmtVal(n) or "ERROR") .. ", signature length " .. #Snap.spellSig())
        P.line("spell bank used (Enum.SpellBookSpellBank.Player or \"spell\"): " .. P.fmtVal(Snap.spellBank()))
        if not slot then P.line("Holy Shield not found in the spellbook"); return end
        local idTxt = tostring(U.clean(id))
        P.line("Holy Shield: slot " .. slot .. ", spell " .. idTxt)
        P.call("GetSpellBaseCooldown(" .. idTxt .. ")", "GetSpellBaseCooldown", id)
        P.call("C_Spell.GetSpellCooldown(" .. idTxt .. ")", "C_Spell.GetSpellCooldown", id)
        P.tipLines("C_TooltipInfo.GetSpellBookItem(" .. slot .. ")", "C_TooltipInfo.GetSpellBookItem", slot, Snap.spellBank())
    end)
end

function Probe.sections3()
    P.sec("Items and bags", function()
        local link16 = U.get("GetInventoryItemLink", "player", 16)
        local link17 = U.get("GetInventoryItemLink", "player", 17)
        P.line("GetInventoryItemLink(player,17) = " .. P.fmtVal(link17))
        local data = P.tipLines("C_TooltipInfo.GetInventoryItem(player,16)", "C_TooltipInfo.GetInventoryItem", "player", 16)
        if type(data) == "table" and type(data.lines[1]) == "table" and not U.isSecret(data.lines[1]) then
            P.line("  line 1 leftColor = " .. P.fmtVal(data.lines[1].leftColor) .. ", type = " .. P.fmtVal(data.lines[1].type))
        end
        P.call("C_Item.IsEquippableItem(link17)", "C_Item.IsEquippableItem", link17)
        P.exists("C_Item.RequestLoadItemDataByID")
        P.call("GetInventoryItemDurability(17)", "GetInventoryItemDurability", 17)
        P.call("C_Item.GetItemInfo(link16) [reqLevel is the 5th]", "C_Item.GetItemInfo", link16)
        P.tipLines("C_TooltipInfo.GetBagItem(0,1)", "C_TooltipInfo.GetBagItem", 0, 1)
        P.scanLines("GameTooltip:SetBagItem(0,1)", "SetBagItem", 0, 1)
        P.tipLines("C_TooltipInfo.GetHyperlink(link17)", "C_TooltipInfo.GetHyperlink", link17)
        local bags = {}
        for _, b in ipairs(Snap.bagList()) do
            local ok, n = pcall(API.GetContainerNumSlots, b.bag)
            bags[#bags + 1] = b.bag .. "=" .. (ok and P.fmtVal(n) or "ERROR")
        end
        P.line("bag slots: " .. table.concat(bags, ", "))
        local bank = {}
        for _, b in ipairs(Bank.containers()) do
            local ok, n = pcall(API.GetContainerNumSlots, b.bag)
            bank[#bank + 1] = b.kind .. "(" .. b.bag .. ")=" .. (ok and P.fmtVal(n) or "ERROR")
        end
        P.line("bank containers (bank " .. (Bank.open and "open" or "closed") .. "): " .. table.concat(bank, ", "))
    end)
    P.sec("Auras", function()
        local okA, a = pcall(API.GetAura, "player", 1, "HELPFUL")
        if not okA or type(a) ~= "table" then P.line("no helpful aura at index 1"); return end
        P.line("aura 1: " .. P.fmtVal(a.name) .. " " .. P.fmtVal(a.spellID) .. " instance " .. P.fmtVal(a.auraInstanceID))
        P.tipLines("C_TooltipInfo.GetUnitBuffByAuraInstanceID(player,inst)", "C_TooltipInfo.GetUnitBuffByAuraInstanceID",
            "player", a.auraInstanceID, "HELPFUL")
        P.tipLines("C_TooltipInfo.GetUnitAura(player,1,HELPFUL)", "C_TooltipInfo.GetUnitAura", "player", 1, "HELPFUL")
        P.scanLines("GameTooltip:SetUnitAura(player,1,HELPFUL)", "SetUnitAura", "player", 1, "HELPFUL")
    end)
    P.sec("Unit, zone and combat state", function()
        for _, f in ipairs({ "IsMounted", "IsResting", "GetRealZoneText", "GetSubZoneText", "GetRealmName",
                             "InCombatLockdown", "LoggingCombat", "IsInInstance", "GetInstanceInfo" }) do
            P.call(f .. "()", f)
        end
        P.call("UnitRace(player)", "UnitRace", "player")
        P.call("UnitFactionGroup(player)", "UnitFactionGroup", "player")
        P.call("UnitAffectingCombat(player)", "UnitAffectingCombat", "player")
        P.call("C_Map.GetBestMapForUnit(player)", "C_Map.GetBestMapForUnit", "player")
        P.call("GetCVar(advancedCombatLogging)", "GetCVar", "advancedCombatLogging")
        P.exists("StaticPopup_Show")
        P.exists("StaticPopupDialogs")
        P.call("C_DamageMeter.IsDamageMeterAvailable()", "C_DamageMeter.IsDamageMeterAvailable")
        P.call("C_DamageMeter.GetAvailableCombatSessions()", "C_DamageMeter.GetAvailableCombatSessions")
        P.restrictions()
        P.call("C_Secrets.ShouldUnitPowerBeSecret(player)", "C_Secrets.ShouldUnitPowerBeSecret", "player")
        P.call("UnitDetailedThreatSituation(player,target)", "UnitDetailedThreatSituation", "player", "target")
        P.searchGlobals({ "Defense" })
    end)
end

function Probe.sections4()
    P.sec("Recorder state", function()
        if DB.detached then P.line("DETACHED: the SavedVariables file is from a newer schema; nothing is saved") end
        P.line("settings: " .. P.fmtVal(DB.settings))
        P.line("clock anchor: " .. P.fmtVal(Clock.anchor))
        if not UI.popup then                                    -- built now so the template shows
            local okB, f = pcall(UI.build)
            if okB and f then UI.popup = f; f:Hide() end
        end
        P.line("copy popup built with: " .. tostring(UI.template or "nothing (build failed)"))
        local counts = {}
        for _, kind in ipairs({ "item", "spell", "talent", "aura" }) do
            local c = 0
            for _ in pairs(DB.texts[kind] or {}) do c = c + 1 end
            counts[#counts + 1] = kind .. " " .. c
        end
        local b = 0
        for _ in pairs(DB.buff_info or {}) do b = b + 1 end
        P.line("text archive: " .. table.concat(counts, ", ") .. "; buff descriptions: " .. b)
        P.line(string.format("snapshots: %d stored, %d since login", #DB.snapshots, Snap.unsaved))
        local s = DB.snapshots[#DB.snapshots]
        if s then
            P.line(string.format("last snapshot #%s %s (%s), complete %s, hash %s", tostring(s.id), tostring(s.date),
                tostring(s.reason), tostring(s.complete), tostring(s.hash)))
            P.line("  api variants used: " .. P.fmtVal(s.api))
            for i, m in ipairs(s.missing or {}) do
                if i > 10 then P.line("  ...") break end
                P.line("  missing: " .. tostring(m))
            end
            if type(s.talents) == "table" then P.line("  talents " .. tostring(s.talents.summary)) end
        end
        P.line(string.format("pulls: %d stored (keep %s), %d since login", #DB.pulls, tostring(DB.settings.keep_pulls), Pulls.session))
        local p = DB.pulls[#DB.pulls]
        if p then
            P.line("  last pull: " .. Pulls.describe(p))
            P.line("  diag: " .. P.fmtVal(p.diag))
        end
        P.line(string.format("autolog: setting %s, owned %s, failed %s, logging now %s, advanced CVar %s",
            tostring(DB.settings.autolog), tostring(DB.autolog_owned), tostring(Autolog.failed),
            P.fmtVal((select(2, Autolog.read()))), P.fmtVal(Autolog.cvar())))
        P.line("bank: " .. (DB.bank and (DB.bank.date .. ", " .. #DB.bank.gear .. " gear item(s), containers "
            .. P.fmtVal(DB.bank.containers)) or "never scanned"))
        P.line("errors recorded: " .. #DB.errors)
    end)
    P.sec("Events (registered OK? fires since login)", function()
        P.line(string.format("%-30s %s", "COMBAT_LOG_EVENT_UNFILTERED", Ev.ok.COMBAT_LOG_EVENT_UNFILTERED == nil
            and "not tried (only by /fpl probe cleu)" or tostring(Ev.ok.COMBAT_LOG_EVENT_UNFILTERED)))
        local names = {}
        for ev in pairs(Ev.ok) do if ev ~= "COMBAT_LOG_EVENT_UNFILTERED" then names[#names + 1] = ev end end
        table.sort(names)
        for _, ev in ipairs(names) do
            local st = Ev.ok[ev]
            P.line(string.format("%-30s %s  fired %d", ev, st == true and "OK" or ("FAILED " .. tostring(st)), Ev.count[ev] or 0))
        end
    end)
    P.sec("Blocked (protected) calls since login", function()
        if #Ev.blocked == 0 then P.line("none") end
        for _, b in ipairs(Ev.blocked) do P.line(b) end
    end)
    P.sec("Samples since login", function()
        for _, kind in ipairs({ "nameplate", "spellcast", "power", "threat" }) do
            local list = Ev.samples[kind]
            P.line(kind .. ": " .. #list .. " sample(s)")
            for _, s in ipairs(list) do P.line("    " .. s) end
        end
    end)
end

-- C_RestrictedActions needs a type (confirmed on Forever 2026-12-09).  Lists the Enum
-- tables that could hold the types; calls per type when Pulls.restrictionTypes finds one.
function P.restrictions()
    local names = {}
    if type(Enum) == "table" then
        for k in pairs(Enum) do
            if type(k) == "string" and k:find("Restrict") then names[#names + 1] = k end
        end
    end
    table.sort(names)
    if #names == 0 then P.line("Enum tables matching 'Restrict': none") end
    for _, k in ipairs(names) do P.line("Enum." .. k .. " = " .. P.fmtVal(Enum[k])) end
    local okR, rt = pcall(Pulls.restrictionTypes)
    if not (okR and rt) then
        P.call("C_RestrictedActions.IsAddOnRestrictionActive()", "C_RestrictedActions.IsAddOnRestrictionActive")
        return
    end
    for _, name in ipairs(sortedKeys(rt.values)) do
        local v = rt.values[name]
        if type(name) == "string" and type(v) == "number" then
            P.call("C_RestrictedActions.IsAddOnRestrictionActive(" .. name .. ")",
                "C_RestrictedActions.IsAddOnRestrictionActive", v)
            P.call("C_RestrictedActions.GetAddOnRestrictionState(" .. name .. ")",
                "C_RestrictedActions.GetAddOnRestrictionState", v)
        end
    end
end

function Probe.run()
    P.out = {}
    P.line(string.format("ForeverProtLogger %s probe, schema %d, %s", VERSION, SCHEMA_VERSION, date("%Y-%m-%d %H:%M:%S")))
    local okC, _, c = U.pcallRaw("UnitClass", "player")
    P.line(string.format("%s, level %s %s", tostring(U.get("UnitName", "player")), tostring(U.get("UnitLevel", "player")),
        tostring(okC and U.clean(c[2]) or "?")))
    P.line("Note: game text is shown raw: | codes appear as text, not as colours or links.")
    Probe.sections1()
    Probe.sections2()
    Probe.sections3()
    Probe.sections4()
    DB.probe = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = P.out }
    return P.out
end

-- ---- CLEU capture test (debug) ------------------------------------------------
Probe.CLEU_PER_SUB, Probe.CLEU_TOTAL = 3, 80

function Probe.finishCleu(reason)
    local cap = Probe.cleuCap
    if not cap then return end
    Probe.cleuCap = nil
    local lines = cap.lines
    table.insert(lines, 1, string.format("ForeverProtLogger %s CLEU capture, %s, %d samples, stopped: %s",
        VERSION, date("%Y-%m-%d %H:%M:%S"), cap.total, reason))
    table.insert(lines, 2, "Source of args: " .. cap.source .. ". Note: | codes are shown raw.")
    local subs = {}
    for k, v in pairs(cap.perSub) do subs[#subs + 1] = k .. "=" .. v end
    table.sort(subs)
    table.insert(lines, 3, "Sub-events seen (captured count): " .. table.concat(subs, ", "))
    DB.probe_cleu = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = lines }
    pcall(Ev.frame.UnregisterEvent, Ev.frame, "COMBAT_LOG_EVENT_UNFILTERED")
    U.say("CLEU capture done (" .. reason .. "). /reload to save it to disk.")
    UI.showLines("ForeverProtLogger - CLEU capture", lines)
end

function Probe.onCLEU(_, ...)
    local cap = Probe.cleuCap
    if not cap then return end
    local n, r
    if type(CombatLogGetCurrentEventInfo) == "function" then
        local _
        _, n, r = captureCall(true, CombatLogGetCurrentEventInfo())
        cap.source = "CombatLogGetCurrentEventInfo()"
    else
        n, r = select("#", ...), { ... }
        cap.source = "event varargs"
    end
    local mine = false
    for i = 1, n do
        if not U.isSecret(r[i]) and r[i] == cap.guid then mine = true; break end
    end
    if not mine then return end
    local sub = "?"
    for i = 1, math.min(n, 3) do
        if not U.isSecret(r[i]) and type(r[i]) == "string" and r[i]:match("^[A-Z_]+$") then sub = r[i]; break end
    end
    local c = cap.perSub[sub] or 0
    if c >= Probe.CLEU_PER_SUB then return end
    cap.perSub[sub] = c + 1
    cap.total = cap.total + 1
    cap.lines[#cap.lines + 1] = string.format("[%d args] %s", n, P.fmtReturns(n, r))
    if cap.total >= Probe.CLEU_TOTAL then Probe.finishCleu("cap reached") end
end
Ev.on("COMBAT_LOG_EVENT_UNFILTERED", Probe.onCLEU)

function Probe.startCleu()
    if Ev.ok.COMBAT_LOG_EVENT_UNFILTERED == "FORBIDDEN" then
        U.say("|cffff6060the client blocks COMBAT_LOG_EVENT_UNFILTERED for addons, so there is nothing to capture.|r")
        return
    end
    -- Expect an error popup here if the event is protected; that is the test.
    local ok, err = U.guarded("RegisterEvent COMBAT_LOG_EVENT_UNFILTERED", Ev.frame.RegisterEvent, Ev.frame,
                              "COMBAT_LOG_EVENT_UNFILTERED")
    if Ev.ok.COMBAT_LOG_EVENT_UNFILTERED ~= "FORBIDDEN" then
        Ev.ok.COMBAT_LOG_EVENT_UNFILTERED = ok and true or tostring(err)
    end
    if Ev.ok.COMBAT_LOG_EVENT_UNFILTERED ~= true then
        U.say("|cffff6060COMBAT_LOG_EVENT_UNFILTERED: " .. tostring(Ev.ok.COMBAT_LOG_EVENT_UNFILTERED)
            .. ". No capture; the native combat log file is the only source.|r")
        pcall(Ev.frame.UnregisterEvent, Ev.frame, "COMBAT_LOG_EVENT_UNFILTERED")
        -- The refusal is the test's result: keep it like a capture, for /fpl probe cleu stop.
        local lines = { string.format("ForeverProtLogger %s CLEU capture, %s: not started", VERSION,
                            date("%Y-%m-%d %H:%M:%S")),
                        "RegisterEvent COMBAT_LOG_EVENT_UNFILTERED: " .. tostring(Ev.ok.COMBAT_LOG_EVENT_UNFILTERED) }
        for _, b in ipairs(Ev.blocked) do lines[#lines + 1] = "blocked: " .. b end
        DB.probe_cleu = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = lines }
        return
    end
    Probe.cleuCap = { guid = U.get("UnitGUID", "player"), perSub = {}, total = 0, lines = {}, source = "?" }
    U.say(string.format("CLEU capture started: up to %d per sub-event, %d in all. /fpl probe cleu stop ends it.",
        Probe.CLEU_PER_SUB, Probe.CLEU_TOTAL))
end

-- Diagnostic samples (shown by the probe).  Values go through P.fmtVal, which
-- never touches a secret value.
Ev.on("NAME_PLATE_UNIT_ADDED", function(_, unit)
    if #Ev.samples.nameplate >= Ev.SAMPLE_CAP then return end
    Ev.addSample("nameplate", string.format("unit=%s guid=%s name=%s level=%s class=%s", tostring(U.clean(unit)),
        P.fmtVal(U.get("UnitGUID", unit)), P.fmtVal(U.get("UnitName", unit)), P.fmtVal(U.get("UnitLevel", unit)),
        P.fmtVal(U.get("UnitClassification", unit))))
end)
Ev.on("UNIT_SPELLCAST_SUCCEEDED", function(_, unit, ...)
    if #Ev.samples.spellcast >= Ev.SAMPLE_CAP or U.isSecret(unit) or unit ~= "player" then return end
    local n, r = select("#", ...), { ... }
    Ev.addSample("spellcast", string.format("t=%.3f args=[%s] mana=%s", GetTime(), P.fmtReturns(n, r),
        P.fmtVal(U.get("UnitPower", "player", 0))))
end)
local function powerSample(event, unit, ...)
    if #Ev.samples.power >= Ev.SAMPLE_CAP or U.isSecret(unit) or unit ~= "player" then return end
    local n, r = select("#", ...), { ... }
    Ev.addSample("power", string.format("t=%.3f %s args=[%s] mana=%s", GetTime(), event, P.fmtReturns(n, r),
        P.fmtVal(U.get("UnitPower", "player", 0))))
end
Ev.on("UNIT_POWER_UPDATE", powerSample)
Ev.on("UNIT_POWER_FREQUENT", powerSample)

