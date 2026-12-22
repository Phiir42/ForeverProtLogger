-- ForeverProtLogger: how stored snapshots are kept small. The text archive (DB.texts), slimming of old
-- snapshots, and sections shared with the next snapshot. Snapshots.lua captures and stores them.
-- The .toc loads it after Snapshots.lua; Snap and the DB come from ForeverProtLogger.lua through ns.core.
local _, ns = ...
local C = ns.core
local U, Snap = C.U, C.Snap
local DB
C.onDB(function(db) DB = db end)

-- ---- Text archive ------------------------------------------------------------
-- Every distinct text a stored snapshot holds (item and spell tooltips, talent
-- and buff descriptions) is also kept once in DB.texts, with the first and last
-- snapshot it was seen in.  Slimming old snapshots then loses no text: an old
-- snapshot's texts are found by item string or spell/entry ID and its id or time.
-- Volatile lines (v = true) and v_* fields are left out.
function Snap.stableLines(lines)
    if type(lines) ~= "table" then return nil end
    local out = {}
    for _, ln in ipairs(lines) do
        if type(ln) == "table" and not ln.v then out[#out + 1] = { l = ln.l, r = ln.r, c = ln.c } end
    end
    return out
end

function Snap.keepText(kind, idKey, rec, s)
    local key = tostring(idKey) .. "#" .. U.hash(U.json(rec, U.CANON)):sub(1, 8)
    local store = DB.texts[kind]
    local e = store[key]
    if e then
        if (tonumber(e.last) or 0) < s.id then e.last, e.last_time = s.id, s.time end
    else
        rec.first, rec.first_time, rec.last, rec.last_time = s.id, s.time, s.id, s.time
        store[key] = rec
    end
end

function Snap.archive(s)
    local function item(it)
        if it.item_string and it.tooltip then
            Snap.keepText("item", it.item_string, { item_string = it.item_string, name = it.name,
                                                     lines = Snap.stableLines(it.tooltip) }, s)
        end
    end
    for _, it in ipairs(s.equipped or {}) do item(it) end
    for _, it in ipairs(s.bags and s.bags.gear or {}) do item(it) end
    for _, sp in ipairs(s.spellbook and s.spellbook.spells or {}) do
        if type(sp.spell_id) == "number" and sp.tooltip then
            Snap.keepText("spell", sp.spell_id, { spell_id = sp.spell_id, name = sp.name, rank = sp.rank,
                                                  lines = Snap.stableLines(sp.tooltip) }, s)
        end
    end
    for _, n in ipairs(s.talents and s.talents.nodes or {}) do
        if type(n.entry_id) == "number" and (n.desc or n.desc_rank) then
            Snap.keepText("talent", n.entry_id .. ":" .. tostring(n.rank), { entry_id = n.entry_id,
                spell_id = n.spell_id, name = n.name, rank = n.rank, desc = n.desc, desc_rank = n.desc_rank }, s)
        end
    end
    for _, a in ipairs(s.auras or {}) do
        if type(a.spell_id) == "number" and (a.tooltip or a.desc) then
            Snap.keepText("aura", a.spell_id, { spell_id = a.spell_id, name = a.name, rank = a.rank, desc = a.desc,
                                                lines = Snap.stableLines(a.tooltip) }, s)
        end
    end
    local cap = math.max(math.floor(tonumber(DB.settings.keep_texts) or 3000), 1)
    for _, store in pairs(DB.texts) do Snap.pruneTexts(store, cap) end
    Snap.dropArchivedTexts(s)
end

-- Texts last seen at or before the snapshot the installed gear scores were built from are on the PC
-- (inputs/auto/save-copy/text-archive.json.xz, pipeline/snapshot_archive.py), which reads them back into each
-- export. Measured on the 16 December 2026 save: DB.texts held 3.5 MB of Lua memory.
function Snap.dropArchivedTexts(s)
    local through = Snap.archivedThrough(s)
    if not through or type(FPLGearScores) ~= "table" or FPLGearScores.texts_archived ~= true then return end
    for _, store in pairs(DB.texts) do
        if type(store) == "table" then
            for key, e in pairs(store) do
                if type(e) == "table" and (tonumber(e.last) or math.huge) <= through then store[key] = nil end
            end
        end
    end
end

-- Over the cap, the texts last seen longest ago go first.
function Snap.pruneTexts(store, cap)
    if type(store) ~= "table" then return end
    local keys = {}
    for k in pairs(store) do keys[#keys + 1] = k end
    if #keys <= cap then return end
    local function last(k) return type(store[k]) == "table" and tonumber(store[k].last) or 0 end
    table.sort(keys, function(a, b)
        local la, lb = last(a), last(b)
        if la ~= lb then return la < lb end
        return tostring(a) < tostring(b)
    end)
    for i = 1, #keys - cap do store[keys[i]] = nil end
end

-- The newest snapshot the PC has archived whole: the snapshot the installed gear scores were built from. The refresh
-- adds every snapshot of its save copy to inputs/auto/save-copy/snapshot-archive.json.xz (pipeline/snapshot_archive.py)
-- before it builds, so every snapshot up to that one is on the PC whole. nil without scores for this character.
function Snap.archivedThrough(s)
    local cache = FPLGearScores
    if type(cache) ~= "table" or type(s) ~= "table" or type(s.header) ~= "table" then return nil end
    if s.header.guid == nil or s.header.guid ~= cache.character_guid then return nil end
    return tonumber(cache.snapshot_id)
end

-- Older snapshots keep header, stats, auras, ranked talents and equipped items
-- (item strings and stats), so gear and level history stay; tooltips, spellbook,
-- bags, raw links and unranked talent nodes go (the texts are in DB.texts).
-- With gear scores installed, a snapshot newer than the one they were built from stays whole until the PC has
-- archived it, up to Snap.WAIT_FULL whole snapshots. Without them (no PC refresh) the newest
-- settings.keep_full_snapshots stay whole.
-- Beyond settings.keep_snapshots the oldest are dropped.
-- The PC builds from the newest complete snapshot (pipeline/fpl_sv.py pick_snapshot), so that one stays, whole, while
-- every newer one is incomplete: one snapshot more than these limits.
-- Measured in the mock with the 16 December 2026 save (30 snapshots): Lua memory 14.8 MB with 20 whole and 9.8 MB
-- with 3 whole; the written file 5.0 MB and 3.0 MB.
Snap.WAIT_FULL = 20

-- The index of the newest complete snapshot when it is older than the newest `keep`, else nil. It then holds its own
-- copy of the sections it shared, because the newer snapshots that hold them can be slimmed or dropped before it.
local function lastComplete(list, keep)
    for i = #list, 1, -1 do
        local s = list[i]
        if type(s) == "table" and s.complete and s.stats then
            if i > #list - keep or s.slim then return nil end
            for _, name in ipairs(Snap.SHARED) do
                if type(s[name]) == "table" and s[name].same_as ~= nil then s[name] = U.copy(Snap.section(s, name)) end
            end
            return i
        end
    end
end

function Snap.slimOld()
    local list = DB.snapshots
    -- At least the newest stays whole: its texts are archived after it is stored.
    local keep = math.max(math.floor(tonumber(DB.settings.keep_full_snapshots) or 3), 1)
    local needed = lastComplete(list, keep)
    for i = 1, #list - keep do
        local s = list[i]
        local through = Snap.archivedThrough(s)
        local archived = through == nil or (tonumber(s.id) or math.huge) <= through or i <= #list - Snap.WAIT_FULL
        if type(s) == "table" and not s.slim and archived and i ~= needed then
            -- Archived tooltips can span a respec. Keep the observed ranks
            -- separately so the exporter can exclude spells lost in between.
            local book, ids = Snap.section(s, "spellbook"), {}
            for _, spell in ipairs(book and book.spells or {}) do
                if type(spell.spell_id) == "number" then ids[#ids + 1] = spell.spell_id end
            end
            if book then s.spell_ids = table.concat(ids, ",") end
            s.spellbook, s.bags = nil, nil
            -- Shared with a whole snapshot: a copy of its own, slimmed below (a slim snapshot never points to a
            -- whole one, so slimming that one later can't change this one).
            for _, name in ipairs({ "equipped", "talents" }) do
                if type(s[name]) == "table" and s[name].same_as ~= nil then s[name] = U.copy(Snap.section(s, name)) end
            end
            for _, it in ipairs(s.equipped or {}) do it.tooltip, it.link = nil, nil end
            for _, a in ipairs(s.auras or {}) do a.tooltip, a.desc = nil, nil end
            if type(s.talents) == "table" then
                s.talents.groups_raw = nil
                local ranked = {}
                for _, n in ipairs(s.talents.nodes or {}) do
                    n.desc, n.desc_rank = nil, nil
                    if type(n.rank) == "number" and n.rank > 0 then ranked[#ranked + 1] = n end
                end
                s.talents.nodes = ranked
            end
            s.slim = true
            if i > 1 then Snap.share(list[i - 1], s) end      -- slim neighbours share their slimmed sections
        end
    end
    local cap = math.max(tonumber(DB.settings.keep_snapshots) or 30, keep, 1)
    while #list > cap + (needed and 1 or 0) do
        if needed == 1 then
            table.remove(list, 2)
        else
            table.remove(list, 1)
            needed = needed and needed - 1
        end
    end
end

-- Shared sections: a large section equal to the next snapshot's is stored once, in the newer snapshot, and the
-- older one holds { same_as = <newer id> } (chains end at the snapshot holding the data, the newest always does).
-- Readers resolve it with Snap.section; the PC exporter resolves it when it loads the file. The comparison leaves
-- out a spell's cooldown state (v_cooldown), an item's durability (v_durability) and tooltip lines marked v = true
-- (durability, sell price, cooldown remaining and the rest of Tip.VOLATILE), so an older snapshot that differs only
-- in those reads the newer one's. No PC script reads them; the snapshot hash leaves them out too. Everything else,
-- a weapon oil's time left (v_left) included, is compared exactly.
-- On the 15 December 2026 save (200 snapshots, 6.9 MB) exact comparison kept 4.2 MB of these sections and this one
-- keeps 2.7 MB.
Snap.SHARED = { "spellbook", "talents", "equipped", "bags" }
Snap.SHARE_VERSION = 2          -- DB.shared_sections below this: share the stored snapshots again at login

local IGNORED = { v_cooldown = true, v_durability = true }

-- The next index from i whose element is not a volatile tooltip line.
local function kept(t, i)
    while type(t[i]) == "table" and t[i].v == true do i = i + 1 end
    return i
end

-- a and b equal apart from the parts named above. The array part is walked with volatile lines skipped; other
-- keys are compared one by one.
function Snap.sameContent(a, b)
    if type(a) ~= "table" or type(b) ~= "table" then return a == b end
    local i, j = kept(a, 1), kept(b, 1)
    while a[i] ~= nil and b[j] ~= nil do
        if not Snap.sameContent(a[i], b[j]) then return false end
        i, j = kept(a, i + 1), kept(b, j + 1)
    end
    if a[i] ~= nil or b[j] ~= nil then return false end
    for k, x in pairs(a) do
        local walked = type(k) == "number" and k >= 1 and k < i and k == math.floor(k)
        if not walked and not IGNORED[k] and not Snap.sameContent(x, b[k]) then return false end
    end
    for k in pairs(b) do
        local walked = type(k) == "number" and k >= 1 and k < j and k == math.floor(k)
        if not walked and not IGNORED[k] and a[k] == nil then return false end
    end
    return true
end

function Snap.section(s, name, list)
    local v, seen = s and s[name], 0
    list = list or (DB and DB.snapshots) or {}
    while type(v) == "table" and v.same_as ~= nil and seen < #list do
        seen = seen + 1
        local target
        for i = #list, 1, -1 do
            if type(list[i]) == "table" and list[i].id == v.same_as then target = list[i]; break end
        end
        v = target and target[name]
    end
    if type(v) == "table" and v.same_as ~= nil then return nil end
    return v
end

-- older's sections that equal newer's become references to newer.
function Snap.share(older, newer)
    if type(older) ~= "table" or type(newer) ~= "table" or newer.id == nil or older.slim ~= newer.slim then return end
    for _, name in ipairs(Snap.SHARED) do
        local a, b = older[name], Snap.section(newer, name)
        if type(a) == "table" and a.same_as == nil and type(b) == "table" and Snap.sameContent(a, b) then
            older[name] = { same_as = newer.id }
        end
    end
end

-- older's references to `gone` (about to be replaced or dropped) take gone's own data back.
function Snap.unshare(older, gone)
    if type(older) ~= "table" or type(gone) ~= "table" then return end
    for _, name in ipairs(Snap.SHARED) do
        local a = older[name]
        if type(a) == "table" and a.same_as ~= nil and a.same_as == gone.id then
            older[name] = Snap.section(gone, name)
        end
    end
end

-- Once per comparison rule: share the sections of the snapshots stored before it, newest first.
function Snap.shareAll()
    local list = DB.snapshots
    if (tonumber(DB.shared_sections) or 0) >= Snap.SHARE_VERSION then return end
    if Snap.inCombat() then                          -- try again once out of combat
        U.after(10, Snap.shareAll, "shared sections")
        return
    end
    for i = #list - 1, 1, -1 do Snap.share(list[i], list[i + 1]) end
    DB.shared_sections = Snap.SHARE_VERSION
end
