-- ForeverProtLogger: checks the addon records about itself during normal play, so the PC can compare the real
-- client with the mock client tests (pipeline/self_checks.py writes inputs/auto/in-game-checks.md). Nothing is shown
-- or printed; /fpl debug on prints a one-line summary at logout.
--
-- A session row (FPLRotationDB.self_checks.sessions, the last SESSIONS logins) holds the version and build that
-- loaded (the build is the commit tools/deploy.ps1 installed from, so builds that share a version stay apart), the
-- generated tables the client loaded with their snapshot IDs, whether the styled panel attached, and at logout the
-- client's blocked-action reports, the errors raised in this addon's handlers since login and the worn slot reads
-- (ItemEstimate.lua wornReads). Each pull row in
-- FPLRotationDB.pulls gains `check`: the version and build that ran it, the panel refreshes, their time in milliseconds (debugprofilestop) and the
-- action bar highlight checks (R.glow), where a highlighted button whose slot no longer holds the highlighted spell
-- counts as wrong.
local _, ns = ...
local R = ns.rotation and ns.rotation.R
if not R then return end
local core = ns.core or {}
local SC = {}
R.selfCheck = SC

-- Login rows kept, a judgement: two weeks of daily play.
local SESSIONS = 20
-- Seconds between highlight checks in a pull. Each check reads one action slot per highlighted button, so this bounds
-- the cost to about one slot read a second per glow (a judgement).
SC.GLOW_INTERVAL = 2

local function store()
    local db = type(FPLRotationDB) == "table" and FPLRotationDB or nil
    if not db then return end
    if type(db.self_checks) ~= "table" then db.self_checks = {} end
    if type(db.self_checks.sessions) ~= "table" then db.self_checks.sessions = {} end
    return db.self_checks
end

local function snapshotOf(t)
    if type(t) ~= "table" then return nil end
    return type(t.snapshot_id) == "number" and t.snapshot_id or true
end

local function errorCount()
    local DB = type(ForeverProtLoggerDB) == "table" and ForeverProtLoggerDB or nil
    return DB and type(DB.errors) == "table" and #DB.errors or 0
end

-- Slots the addon takes as empty (ItemEstimate.lua wornSlot), and those where the client's own tooltip of the slot names
-- an item: a wrong "empty" would turn a comparison with that slot into a false upgrade.
local function emptySlots()
    local E = ns.itemEstimate
    if not E or not (C_TooltipInfo and C_TooltipInfo.GetInventoryItem) then return nil end
    local out = { checked = 0, wrong = 0 }
    for slot = 1, 18 do
        if E.wornSlot(slot) == "empty" then
            out.checked = out.checked + 1
            local data = E.read(C_TooltipInfo.GetInventoryItem, "player", slot)
            if E.plain(data, "table") and (E.plain(data.hyperlink, "string") or (E.plain(data.id, "number") and data.id > 0)) then
                out.wrong = out.wrong + 1
                out.slot = out.slot or slot
            end
        end
    end
    return out
end

local session
-- The session row: written a few seconds after login, once the panel and the tables have loaded.
function SC.begin()
    local checks = store()
    if not checks then return end
    session = { time = time(), version = core.VERSION, build = core.BUILD, rotation_data = snapshotOf(FPLRotationData),
                gear_scores = snapshotOf(FPLGearScores), advice = snapshotOf(FPLAdvice), view = R.view ~= nil,
                view_error = R.view_error and tostring(R.view_error):sub(1, 200) or nil, errors_before = errorCount() }
    local list = checks.sessions
    list[#list + 1] = session
    while #list > SESSIONS do table.remove(list, 1) end
    session.empty_slots = emptySlots()
end

-- Logout: what the client blocked and what failed since login.
function SC.finish()
    if not session then return end
    local blocked = core.Ev and core.Ev.blocked or {}
    session.blocked = #blocked
    if #blocked > 0 then
        session.blocked_first = {}
        for i = 1, math.min(5, #blocked) do session.blocked_first[i] = tostring(blocked[i]):sub(1, 200) end
    end
    session.errors = math.max(0, errorCount() - (session.errors_before or 0))
    session.glow_error = R.glow_error and tostring(R.glow_error):sub(1, 200) or nil
    session.worn_reads = ns.itemEstimate and ns.itemEstimate.wornReadCounts() or nil
    session.ended = time()
    local DB = type(ForeverProtLoggerDB) == "table" and ForeverProtLoggerDB or nil
    if DB and DB.debug and core.U and core.U.say then
        core.U.say(string.format("self-check: %d blocked, %d errors this session", session.blocked, session.errors))
    end
end

-- Pull counters, attached to the pull's row by R.endPull.
local pull
function SC.startPull()
    pull = { version = core.VERSION, build = core.BUILD, refreshes = 0, ms = 0, max_ms = 0, glow_checked = 0,
             glow_wrong = 0 }
end

function SC.endPull()
    local p = pull
    pull = nil
    if not p then return end
    p.ms, p.max_ms = math.floor(p.ms * 100 + 0.5) / 100, math.floor(p.max_ms * 100 + 0.5) / 100
    return p
end

function SC.refreshed(ms)
    if not pull or type(ms) ~= "number" then return end
    pull.refreshes = pull.refreshes + 1
    pull.ms = pull.ms + ms
    if ms > pull.max_ms then pull.max_ms = ms end
end

local nextGlowCheck = 0
-- Whether R.glow should check its buttons now (in a pull, at most every GLOW_INTERVAL seconds).
function SC.glowDue()
    if not pull then return false end
    local now = GetTime()
    if now < nextGlowCheck then return false end
    nextGlowCheck = now + SC.GLOW_INTERVAL
    return true
end

function SC.glowResult(checked, wrong, detail)
    if not pull then return end
    pull.glow_checked = pull.glow_checked + checked
    pull.glow_wrong = pull.glow_wrong + wrong
    if wrong > 0 and not pull.wrong then pull.wrong = detail end
end

local events = CreateFrame("Frame")
events:RegisterEvent("PLAYER_LOGIN")
events:RegisterEvent("PLAYER_LOGOUT")
events:SetScript("OnEvent", function(_, event)
    if event == "PLAYER_LOGIN" then
        if C_Timer and C_Timer.After then C_Timer.After(10, function() pcall(SC.begin) end) else pcall(SC.begin) end
    else
        pcall(SC.finish)
    end
end)
