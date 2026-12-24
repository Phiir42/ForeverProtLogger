-- ForeverProtLogger: slash commands.
-- The .toc loads it after the files above it. The module tables, constants and DB come from
-- ForeverProtLogger.lua through the addon's private table (ns.core).
local ADDON_NAME, ns = ...
local C = ns.core
local VERSION, SCHEMA_VERSION, U, UI, Ev, P = C.VERSION, C.SCHEMA_VERSION, C.U, C.UI, C.Ev, C.P
local Probe, Snap, Pulls, Autolog, Cmd, Threat = C.Probe, C.Snap, C.Pulls, C.Autolog, C.Cmd, C.Threat
local DB
C.onDB(function(db) DB = db end)

-- =========================================================================
-- Commands
-- =========================================================================
function Cmd.help()
    U.say("commands:")
    print("  /fpl                        status")
    print("  /fpl snapshot [force]       take a snapshot now")
    print("  /fpl pulls [n]              the last n pulls (default 5)")
    print("  /fpl keep <n>               keep the last n pulls (now " .. tostring(DB.settings.keep_pulls) .. ")")
    print("  /fpl export [brief|pulls]   copy popup with the latest snapshot (or pulls) as JSON")
    print("  /fpl reset [snapshots|pulls|all]   delete recorded data (asks first)")
    print("  /fpl autolog [on|instance|off]  all zones, dungeons and raids, or manual (now " .. Autolog.mode() .. ")")
    print("  /fpl threat [on|off]        threat samples in pulls (now " .. (DB.settings.threat and "on" or "off") .. ")")
    print("  /fpl prep                   what to change before the next pull")
    print("  /fpl consumables            which consumables to be reminded of")
    print("  /fpl reference              the opening and ability order for each pull size")
    print("  /fpl gear                   suggested swaps and what to wear, keep or sell")
    print("  /fpl gear <goal>            the sets in chat: balanced, survival, damage, threat or mana")
    print("  /fpl gear list              bag and bank gear: wear, keep (when) or sell")
    print("  /fpl armor [on|off]         warn on cloth, leather and mail in tooltips (now "
        .. (DB.settings.armor_warning == false and "off" or "on") .. ")")
    print("  /fpl tooltips [on|off]      scores and comparisons in item tooltips")
    print("  /fpl rotation [help]        show or hide the rotation panel")
    print("  /fpl upcoming [on|off]      the two likely next abilities on the rotation panel")
    print("  /fpl targetmark [on|off]    a mark on the nameplate of an enemy worth switching to")
    print("  /fpl stuncue [on|off]       Hammer of Justice in blue while an enemy in reach casts")
    print("  /fpl review                 the review of your last dungeon run")
    print("  /fpl review auto [on|off]   let a new review open by itself")
    print("  /fpl options                settings (also Esc > Options > AddOns)")
    print("  /fpl minimap [on|off]       show or hide the minimap button")
    print("  /fpl debug on|off           debug mode (now " .. (DB.debug and "on" or "off") .. ")")
    print("  debug mode only: /fpl probe, /fpl probe show, /fpl probe cleu [stop], /fpl errors")
end

function Cmd.status()
    U.say(string.format("v%s%s (schema %d), debug %s", VERSION, C.BUILD and (" build " .. C.BUILD) or "",
        SCHEMA_VERSION, DB.debug and "on" or "off"))
    for _, issue in ipairs(U.problems()) do print("  |cffff6060" .. issue .. "|r") end
    local s = DB.snapshots[#DB.snapshots]
    print(string.format("  snapshots: %d stored%s", #DB.snapshots,
        s and string.format(", last #%s %s (%s)%s", tostring(s.id), tostring(s.date), tostring(s.reason),
            s.complete == false and ", incomplete" or "") or ""))
    print(string.format("  pulls: %d stored (keeping %s), %d this session%s", #DB.pulls,
        tostring(DB.settings.keep_pulls), Pulls.session, Pulls.cur and ", in a pull now" or ""))
    print(string.format("  autolog: %s. The game reports combat logging is %s%s", Autolog.mode(),
        Autolog.word(), DB.autolog_owned and " (switched on by FPL)" or ""))
    print("  bank: " .. (DB.bank and ("scanned " .. tostring(DB.bank.date)) or "not scanned yet (open the bank)"))
    print("  " .. Threat.describe())
    local R = ns.rotation and ns.rotation.R
    if R and R.trainerCheck then
        local check = R.trainerCheck()
        if check then print("  " .. check) end
    end
    if not DB.detached and (Snap.unsaved > 0 or Pulls.session > 0) then
        print(string.format("  not on disk yet: %d snapshot(s), %d pull(s). %s",
            Snap.unsaved, math.min(Pulls.session, #DB.pulls), U.diskNote("them")))
    end
end

function Cmd.pulls(n)
    n = math.floor(math.max(1, math.min(tonumber(n) or 5, 100)))
    local list = DB.pulls
    if #list == 0 then U.say("no pulls recorded yet."); return end
    for i = math.max(1, #list - n + 1), #list do U.say(Pulls.describe(list[i])) end   -- one line per pull
end

function Cmd.keep(n)
    n = tonumber(n)
    if not n or n < 1 or n > 5000 or n ~= math.floor(n) then
        U.say("usage: /fpl keep <n>, n from 1 to 5000 (now " .. tostring(DB.settings.keep_pulls) .. ")")
        return
    end
    DB.settings.keep_pulls = n
    local before = #DB.pulls
    Pulls.trim()
    U.say(string.format("keeping the last %d pulls%s.", n,
        before > #DB.pulls and string.format(" (%d older ones dropped)", before - #DB.pulls) or ""))
end

Cmd.EXPORT = { pretty = 3, strip = true, dropKey = function(k) return k == "link" end }
-- The pulls export leaves the threat samples out (only the SavedVariables file has them).
Cmd.EXPORT_PULLS = { pretty = 3, strip = true,
                     dropKey = function(k) return k == "link" or k == "samples" or k == "targets" or k == "pack" end }
Cmd.BRIEF_DROP = { link = true, tooltip = true, spellbook = true, desc = true, desc_rank = true, groups_raw = true }

function Cmd.export(arg)
    local text, title
    if arg == "pulls" then
        text = U.json({ addon_version = VERSION, schema_version = SCHEMA_VERSION, pulls = DB.pulls }, Cmd.EXPORT_PULLS)
        title = string.format("ForeverProtLogger - %d pulls (JSON)", #DB.pulls)
    else
        local s = DB.snapshots[#DB.snapshots]
        if not s then U.say("no snapshot yet: /fpl snapshot"); return end
        local o = Cmd.EXPORT
        if arg == "brief" then
            o = { pretty = 3, strip = true, dropKey = function(k) return Cmd.BRIEF_DROP[k] == true end }
        end
        text = U.json(s, o)
        title = string.format("ForeverProtLogger - snapshot #%s %s (JSON%s)", tostring(s.id), tostring(s.date),
            arg == "brief" and ", brief" or "")
    end
    UI.showText(string.format("%s, %.1f KB", title, #text / 1024), text)
end

Cmd.RESET_TEXT = { snapshots = "all snapshots and their text archive", pulls = "all pulls and the buff descriptions",
                   all = "all recorded data (snapshots, text archive, pulls, buff descriptions, bank scan, "
                         .. "probe output, errors)" }

-- Snapshot and pull IDs keep counting up after a reset, so exports never reuse one.
function Cmd.doReset(what)
    if not Cmd.RESET_TEXT[what] then return end
    if what == "snapshots" or what == "all" then
        DB.snapshots, Snap.unsaved = {}, 0
        DB.texts = { item = {}, spell = {}, talent = {}, aura = {} }
    end
    if what == "pulls" or what == "all" then
        DB.pulls, DB.buff_info = {}, {}
        Pulls.session, Pulls.instancePulls = 0, 0
    end
    if what == "all" then
        DB.bank, DB.probe, DB.probe_cleu, DB.errors = nil, nil, nil, {}
    end
    U.say("deleted " .. Cmd.RESET_TEXT[what] .. ". " .. U.diskNote("the change"))
end

-- The confirm dialog (StaticPopup: exists on Forever, not yet shown).  If it can't be shown, a typed
-- "/fpl reset <what> confirm" within 30 s does the same.
if type(StaticPopupDialogs) == "table" then
    StaticPopupDialogs["FPL_RESET_CONFIRM"] = {
        text = "ForeverProtLogger: delete %s? This cannot be undone.",
        button1 = YES or "Yes", button2 = NO or "No",
        OnAccept = function(self, data) Cmd.doReset(data or (self and self.data)) end,
        timeout = 0, whileDead = true, hideOnEscape = true, preferredIndex = 3,
    }
end

function Cmd.reset(what, confirm)
    what = what or "all"
    if not Cmd.RESET_TEXT[what] then U.say("usage: /fpl reset [snapshots|pulls|all]"); return end
    if confirm == "confirm" then
        local p = Cmd.pendingReset
        if p and p.what == what and GetTime() <= p.expires then Cmd.pendingReset = nil; Cmd.doReset(what)
        else U.say("nothing to confirm; type /fpl reset " .. what) end
        return
    end
    local shown = false
    if type(StaticPopup_Show) == "function" and type(StaticPopupDialogs) == "table" and StaticPopupDialogs.FPL_RESET_CONFIRM then
        local ok, dialog = pcall(StaticPopup_Show, "FPL_RESET_CONFIRM", Cmd.RESET_TEXT[what], nil, what)
        shown = ok and dialog ~= nil
        if shown and type(dialog) == "table" then dialog.data = what end
    end
    if not shown then
        Cmd.pendingReset = { what = what, expires = GetTime() + 30 }
        U.say("type /fpl reset " .. what .. " confirm within 30 s to delete " .. Cmd.RESET_TEXT[what] .. ".")
    end
end

function Cmd.threat(arg)
    if arg == "on" then
        DB.settings.threat = true
    elseif arg == "off" then
        DB.settings.threat = false
        if Threat.cur and Threat.cur.pack then
            local out = Threat.cur.pack.out
            out.stop = out.stop or "off"
        end
        if Threat.cur and not Threat.cur.stop then Threat.cur.stop = "off" end
    elseif arg ~= nil then
        U.say("/fpl threat on|off")
        return
    end
    U.say(Threat.describe())
    if not arg and not Pulls.cur and not Snap.inCombat() then
        local ids = Pulls.readBuffs()
        U.say("Righteous Fury now: " .. Threat.furyAtStart({ buffs = ids, buffs_source = "live" })
            .. "; combat logging: " .. Autolog.word() .. ".")
    end
end

-- Off hands any logging FPL started over to the user, who can stop it with /combatlog.
function Cmd.autolog(arg)
    local handed = false
    if arg == "on" or arg == "all" then
        DB.settings.autolog = true
    elseif arg == "instance" then
        DB.settings.autolog = "instance"
    elseif arg == "off" then
        handed = DB.autolog_owned and Autolog.isLogging()
        DB.settings.autolog, DB.autolog_owned = false, false
    elseif arg ~= nil then
        U.say("/fpl autolog on|instance|off")
        return
    end
    local mode = Autolog.mode()
    if mode == "off" then
        U.say(string.format("autolog off. Use /combatlog to control logging. Logging is %s now%s.",
            Autolog.word(), handed and " and stays on until you stop it" or ""))
    else
        if arg then Autolog.check() end
        U.say(string.format("autolog: %s. Logging is %s now%s.", mode,
            Autolog.word(), DB.autolog_owned and " (switched on by FPL)" or ""))
    end
end

function Cmd.errors()
    if #DB.errors == 0 then U.say("no errors recorded."); return end
    U.say(#DB.errors .. " error(s), newest last:")
    for i = math.max(1, #DB.errors - 9), #DB.errors do
        local e = DB.errors[i]
        print(string.format("  %s v%s %s: %s", tostring(e.date), tostring(e.addon_version), tostring(e.where), tostring(e.msg)))
    end
end

function Cmd.probe(sub, sub2)
    if sub == "show" then
        if DB.probe then UI.showLines("ForeverProtLogger - probe", DB.probe.lines) else U.say("no probe yet") end
    elseif sub == "cleu" then
        if sub2 == "stop" then
            if Probe.cleuCap then Probe.finishCleu("stopped by user")
            elseif DB.probe_cleu then UI.showLines("ForeverProtLogger - CLEU capture", DB.probe_cleu.lines)
            else U.say("no CLEU capture running") end
        else
            Probe.startCleu()
        end
    else
        local ok, res = pcall(Probe.run)
        if not ok then
            U.say("|cffff6060probe crashed:|r " .. tostring(res))
            if P.out and #P.out > 0 then
                P.out[#P.out + 1] = "PROBE CRASHED HERE: " .. tostring(res)
                DB.probe = { time = time(), addon_version = VERSION, schema_version = SCHEMA_VERSION, lines = P.out }
                UI.showLines("ForeverProtLogger - probe (partial)", P.out)
            end
            return
        end
        U.say(string.format("probe done: %d lines. Popup open; saved to SavedVariables after /reload.", #res))
        UI.showLines("ForeverProtLogger - probe", res)
    end
end

-- Commands that open a page (ns.ui.register), by the page's name.
Cmd.PAGES = { prep = "prep", consumables = "consumables", reference = "rotation" }

local function openPage(name) return ns.ui ~= nil and ns.ui.open(name) end

-- Commands that turn one of Options.lua's switches on or off, or over without a word after them.
Cmd.SWITCHES = { upcoming = "upcoming", tooltips = "item_tooltips", targetmark = "target_mark",
    stuncue = "stun_cue" }

function Cmd.run(msg)
    local args = {}
    for w in (msg or ""):gmatch("%S+") do args[#args + 1] = w:lower() end
    local cmd = args[1] or "status"
    if cmd == "status" then Cmd.status()
    elseif cmd == "help" then Cmd.help()
    elseif cmd == "snapshot" then
        local force = args[2] == "force"
        Snap.take(force and "force" or "manual", { manual = true, force = force })
    elseif cmd == "pulls" then Cmd.pulls(args[2])
    elseif cmd == "keep" then Cmd.keep(args[2])
    elseif cmd == "export" then Cmd.export(args[2])
    elseif cmd == "reset" then Cmd.reset(args[2], args[3])
    elseif cmd == "autolog" then Cmd.autolog(args[2])
    elseif cmd == "threat" then Cmd.threat(args[2])
    elseif cmd == "armor" then
        if args[2] == "on" then DB.settings.armor_warning = nil
        elseif args[2] == "off" then DB.settings.armor_warning = false
        elseif args[2] ~= nil then U.say("/fpl armor on|off"); return end
        U.say("armor type warning in item tooltips " .. (DB.settings.armor_warning == false and "off" or "on"))
    elseif Cmd.PAGES[cmd] then
        if not openPage(Cmd.PAGES[cmd]) then U.say("this page can't open; /fpl errors has the reason in debug mode.") end
    elseif cmd == "gear" and args[2] == nil and openPage("gear") then return
    elseif cmd == "gear" and args[2] == "list" then
        if type(ns.showVerdicts) == "function" then ns.showVerdicts(U.say)
        else U.say("Install ItemVerdicts.lua to see the wear/keep/sell list.") end
    elseif cmd == "gear" then
        if type(ns.showGear) == "function" then ns.showGear(U.say, args[2], table.concat(args, " ", 3))
        else U.say("Install ItemScores.lua to see gear sets.") end
    elseif cmd == "rotation" then
        local R = ns.rotation and ns.rotation.R
        if type(R) == "table" then R.command(args[2], U.say, args[3])
        else U.say("the rotation panel (Rotation.lua) is not installed") end
    elseif Cmd.SWITCHES[cmd] or (cmd == "review" and args[2] == "auto") then
        local key = Cmd.SWITCHES[cmd] or "review_popup"
        local value = args[cmd == "review" and 3 or 2]
        if value ~= nil and value ~= "on" and value ~= "off" then
            U.say("/fpl " .. (cmd == "review" and "review auto" or cmd) .. " on|off"); return
        end
        if type(FPLOptions) == "table" then FPLOptions.set(key, value and value == "on", U.say)
        else U.say("the settings page (Options.lua) is not installed") end
    elseif cmd == "review" then
        local RV = ns.runReview
        if not (RV and RV.show()) then
            U.say("no run review installed yet: the PC writes one about 35 minutes after a dungeon run, then /reload.")
        end
    elseif cmd == "options" or cmd == "config" then
        if type(FPLOptions) == "table" then FPLOptions.open(U.say)
        else U.say("the settings page (Options.lua) is not installed") end
    elseif cmd == "minimap" then
        if type(FPLLauncher) == "table" then
            local on = args[2] == "on" or (args[2] ~= "off" and not FPLLauncher.shown())
            FPLLauncher.setShown(on)
            U.say("minimap button " .. (FPLLauncher.shown() and "shown" or "hidden"))
        else U.say("the minimap button (Launcher.lua) is not installed") end
    elseif cmd == "debug" then
        if args[2] == "on" then DB.debug = true elseif args[2] == "off" then DB.debug = false
        else DB.debug = not DB.debug end
        Ev.registerDebug()                        -- the probe's events, from now until the next /reload
        U.say("debug " .. (DB.debug and "on" or "off"))
    elseif cmd == "probe" or cmd == "errors" then
        if not DB.debug then
            U.say("/fpl " .. cmd .. " is a diagnostic command: turn on debug mode first with /fpl debug on.")
        elseif cmd == "probe" then Cmd.probe(args[2], args[3])
        else Cmd.errors() end
    else
        U.say("unknown command '" .. cmd .. "'; /fpl help lists the commands.")
    end
end

-- For Options.lua: the saved settings it shows. It changes them through /fpl itself.
FPLSettings = {
    get = function(key)
        if not DB then return nil end
        if key == "debug" then return DB.debug == true end
        if type(DB.settings) ~= "table" then return nil end
        return DB.settings[key]
    end,
}

SLASH_FPL1 = "/fpl"
SlashCmdList["FPL"] = function(msg)
    if not DB then U.say("still loading; try again in a moment."); return end
    local ok, err = pcall(Cmd.run, msg)
    if not ok then U.error("/fpl " .. tostring(msg), err) end
    -- An open settings page reads the changed setting again.
    if type(FPLOptions) == "table" and type(FPLOptions.refresh) == "function" then pcall(FPLOptions.refresh) end
end
