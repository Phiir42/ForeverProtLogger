"""Reading ForeverProtLogger's SavedVariables: snapshots, pulls, patches and slimmed snapshots."""
import collections
import copy
import datetime as dt
import json
import lzma
import os
import re

from pipeline import lua_data
from pipeline.fpl_common import NoPulls, RejectedRun, Stop


# ---------------------------------------------------------------------------
# SavedVariables
# ---------------------------------------------------------------------------
def load_sv(path):
    """ForeverProtLoggerDB as plain Python data, with the snapshots of a snapshot archive beside the file added."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        raise Stop(f"can't read the saved data: {e}")
    # The file holds one assignment per saved table (ForeverProtLoggerDB, FPLRotationDB), in any order.
    m = re.search(r"^ForeverProtLoggerDB\s*=", text, re.M)
    if not m:
        raise Stop(f"{path} is not ForeverProtLogger's SavedVariables file (expected 'ForeverProtLoggerDB = {{...}}')")
    return with_archive(resolve_shared(lua_data.assigned(text, "ForeverProtLoggerDB")), path)


# The addon keeps the newest settings.keep_snapshots snapshots. The refresh keeps every snapshot it has read in this
# file beside its copy of the save (snapshot_archive.update), and load_sv adds the ones the save no longer holds.
ARCHIVE_NAME = "snapshot-archive.json.xz"


def archive_path(sv_path):
    return os.path.join(os.path.dirname(os.path.abspath(sv_path)), ARCHIVE_NAME)


def archived_snapshots(sv_path):
    """The snapshots in the archive beside sv_path, oldest first; [] without one."""
    try:
        return read_archive(archive_path(sv_path))
    except FileNotFoundError:
        return []


# The addon's text archive (DB.texts) as the PC has read it, in this file beside the save copy: every entry any read
# save held, with its first and last snapshot widened over all reads. The addon drops the entries the PC has read
# (Snap.archive), so load_sv adds them back.
TEXT_ARCHIVE_NAME = "text-archive.json.xz"
TEXT_KINDS = ("item", "spell", "talent", "aura")


def text_archive_path(sv_path):
    return os.path.join(os.path.dirname(os.path.abspath(sv_path)), TEXT_ARCHIVE_NAME)


def archived_text_store(sv_path):
    """{kind: {key: entry}} from the text archive beside sv_path; {} without one."""
    try:
        return read_archive(text_archive_path(sv_path))
    except FileNotFoundError:
        return {}


# Archives are written as {"format": ARCHIVE_FORMAT, "value": ...} (snapshot_archive.write_archive). A file without
# the mark was written while the save reader (slpp) left Lua escapes in strings; its strings are resolved on reading,
# and the next write stores them resolved with the mark, so they are never resolved twice.
ARCHIVE_FORMAT = 2


def read_archive(path):
    """The value stored in the archive file at path."""
    with lzma.open(path, "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict) and data.get("format") == ARCHIVE_FORMAT and "value" in data:
        return data["value"]
    if isinstance(data, dict) and isinstance(data.get("format"), int):
        raise OSError(f"{path} has format {data['format']}; this version reads {ARCHIVE_FORMAT}")
    return lua_data.resolve_escapes(data)


def text_store(db):
    """{kind: {key: entry}} of db["texts"], with empty kinds as {}."""
    texts = db.get("texts") if isinstance(db.get("texts"), dict) else {}
    return {kind: dict(texts[kind]) if isinstance(texts.get(kind), dict) else {} for kind in TEXT_KINDS}


def merge_texts(store, extra):
    """store with extra's entries added; an entry in both keeps the earliest first and the latest last snapshot."""
    for kind, entries in extra.items():
        mine = store.setdefault(kind, {})
        for key, e in entries.items():
            have = mine.get(key)
            if not isinstance(have, dict):
                mine[key] = e
                continue
            have = mine[key] = dict(have)
            if (saved_num(e.get("first")) or 0) < (saved_num(have.get("first")) or 0):
                have["first"], have["first_time"] = e.get("first"), e.get("first_time")
            if (saved_num(e.get("last")) or 0) > (saved_num(have.get("last")) or 0):
                have["last"], have["last_time"] = e.get("last"), e.get("last_time")
    return store


def with_archive(db, sv_path):
    """db with the archived snapshots older than its oldest snapshot put before its own, and the archived texts
    added to db["texts"]. A snapshot the save still holds is taken from the save, except that a snapshot the addon
    has slimmed is taken whole from the archive when the archive holds it whole (the addon slims a snapshot once the
    PC has archived it, Snap.slimOld). db["texts_capped"] records, per kind, whether the save's own store reached
    settings.keep_texts, where the addon drops the texts seen longest ago."""
    if not isinstance(db, dict):
        return db
    archived_texts_ = archived_text_store(sv_path)
    if archived_texts_:
        own_texts = text_store(db)
        cap = saved_num((db.get("settings") or {}).get("keep_texts")) or 3000
        db["texts_capped"] = {kind: len(own_texts[kind]) >= cap for kind in TEXT_KINDS}
        db["texts"] = merge_texts(own_texts, archived_texts_)
    own = [s for s in as_list(db.get("snapshots")) if isinstance(s, dict)]
    archived = archived_snapshots(sv_path)
    if not archived:
        return db
    first = min((s.get("id", 0) for s in own), default=float("inf"))
    whole = {s.get("id"): s for s in archived if not s.get("slim")}

    def fill(snap):
        # A retry replaces a snapshot under the same id with new content and a new hash: the archived copy then
        # holds the older content and stays unused.
        kept = whole.get(snap.get("id")) if snap.get("slim") else None
        return kept if kept is not None and kept.get("hash") == snap.get("hash") else snap
    own = [fill(s) for s in own]
    db["snapshots"] = [s for s in archived if s.get("id", 0) < first] + own
    return db


# Sections the addon stores once when consecutive snapshots are equal: the older snapshot holds
# {"same_as": <newer snapshot id>} (Snap.SHARED in the addon).
SHARED_SECTIONS = ("spellbook", "talents", "equipped", "bags")


def resolve_shared(db):
    """Replace each shared section reference with a copy of the data it points to, so readers see whole snapshots.
    A reference whose chain ends nowhere (its snapshot was dropped) becomes None, as a missing section."""
    if not isinstance(db, dict):
        return db
    snaps = [s for s in as_list(db.get("snapshots")) if isinstance(s, dict)]
    by_id = {s.get("id"): s for s in snaps}

    def target(value, name):
        for _ in range(len(snaps) + 1):
            if not (isinstance(value, dict) and "same_as" in value):
                return value
            holder = by_id.get(value.get("same_as"))
            value = holder.get(name) if holder else None
        return None

    resolved = {}
    for s in snaps:
        for name in SHARED_SECTIONS:
            v = s.get(name)
            if isinstance(v, dict) and "same_as" in v:
                resolved[(id(s), name)] = target(v, name)
    for s in snaps:
        for name in SHARED_SECTIONS:
            key = (id(s), name)
            if key in resolved:
                s[name] = copy.deepcopy(resolved[key])
    return db


def as_list(x):
    """Lua arrays come back as lists, or as int-keyed dicts when sparse; empty tables as {}."""
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        if not x:
            return []
        if all(isinstance(k, int) for k in x):
            return [x[k] for k in sorted(x)]
    return [] if x is None else [x]


def saved_num(x):
    """A plain number from saved data, or None (secret or missing values are strings)."""
    if isinstance(x, bool) or x is None:
        return None
    if isinstance(x, (int, float)):
        return x
    return None


def lines_of(rec):
    """Tooltip lines (left text) of a record."""
    out = []
    for ln in as_list(rec.get("tooltip") if isinstance(rec, dict) else None):
        if isinstance(ln, dict) and isinstance(ln.get("l"), str):
            out.append(ln["l"])
    return out


def snapshots(db):
    """The snapshot tables in the saved data, sorted by ID."""
    return sorted((s for s in as_list(db.get("snapshots")) if isinstance(s, dict)), key=lambda s: s.get("id", 0))


def archived_texts(db, kind):
    """The addon's text archive (DB.texts[kind], with the PC's text archive added) as a list of entries, and whether
    pruning may have removed texts: the addon drops the texts last seen longest ago once a kind holds
    settings.keep_texts (3000 by default)."""
    store = (db.get("texts") or {}).get(kind) if isinstance(db.get("texts"), dict) else None
    entries = [e for e in (store.values() if isinstance(store, dict) else as_list(store)) if isinstance(e, dict)
               and saved_num(e.get("first")) is not None and saved_num(e.get("last")) is not None]
    capped = db.get("texts_capped")
    if isinstance(capped, dict):
        return entries, bool(capped.get(kind))
    cap = saved_num((db.get("settings") or {}).get("keep_texts")) or 3000
    return entries, len(entries) >= cap


def _covering(entries, k, pruned):
    """The archived texts that can be the one a snapshot k held: those first and last seen around k. Each archived
    text is one tooltip seen from its first to its last snapshot, so exactly one covering text is the one k held,
    unless pruning removed k's own text; then only a text first or last seen at k itself is certain."""
    cov = [e for e in entries if e["first"] <= k <= e["last"]]
    return [e for e in cov if k in (e["first"], e["last"])] if pruned else cov


def _lines(entry):
    return [dict(ln) for ln in as_list(entry.get("lines")) if isinstance(ln, dict)]


def observed_spell_ids(snap):
    """IDs read from the spellbook. None means only archive inference is possible."""
    book = snap.get("spellbook") or {}
    if book and not book.get("restored"):
        return {s["spell_id"] for s in as_list(book.get("spells"))
                if isinstance(s, dict) and isinstance(s.get("spell_id"), int)}
    ids = snap.get("spell_ids")
    if isinstance(ids, str):
        return {int(i) for i in ids.split(",") if i.isdecimal()}
    return None


def restore_slimmed(db, snaps):
    """Give each slimmed snapshot back the item tooltips and spellbook that the addon's text archive (DB.texts)
    attributes to it. An equipped item keeps its item string, and its tooltip comes back when exactly one archived
    text for that string covers the snapshot. Saved spell IDs restrict restoration to observed ranks.
    Without IDs the spellbook is inferred: every spell with an archived text covering
    the snapshot, with that text when exactly one covers it and without a tooltip otherwise. A talent spell is left
    out unless the snapshot's ranked talents name it, since a respec drops it from the spellbook. Spell costs,
    cooldowns and aura and talent texts aren't archived and stay gone. The snapshot stays slimmed: pick_snapshot
    still refuses it. Returns {snapshot id: what was restored}."""
    items, items_pruned = archived_texts(db, "item")
    spells, spells_pruned = archived_texts(db, "spell")
    by_item, by_spell = collections.defaultdict(list), collections.defaultdict(list)
    for e in items:
        by_item[e.get("item_string")].append(e)
    for e in spells:
        if e.get("spell_id") is not None:
            by_spell[e["spell_id"]].append(e)
    talent_names = {n.get("name") for s in snaps if not s.get("slim")
                    for n in as_list((s.get("talents") or {}).get("nodes")) if isinstance(n, dict) and n.get("name")}
    out = {}
    for s in snaps:
        k = saved_num(s.get("id"))
        if not s.get("slim") or k is None or s.get("restored"):
            continue
        got = dict(items=0, items_of=0, spells=0, spell_tooltips=0)
        _restore_items(s, k, by_item, items_pruned, got)
        if not s.get("spellbook") and by_spell:
            book = _restored_spellbook(s, k, by_spell, spells_pruned, talent_names, got)
            if book:
                s["spellbook"] = dict(spells=book, restored=True)
                got["spells"] = len(book)
        s["restored"] = got
        out[s["id"]] = got
    return out


def _restore_items(s, k, by_item, pruned, got):
    """Give each equipped item of snapshot s (id k) the one archived tooltip that covers it; count them in got."""
    for it in as_list(s.get("equipped")):
        if not isinstance(it, dict) or it.get("tooltip") or not it.get("item_string"):
            continue
        got["items_of"] += 1
        cov = _covering(by_item.get(it["item_string"], []), k, pruned)
        if len(cov) == 1:
            it["tooltip"] = _lines(cov[0])
            got["items"] += 1


def _restored_spellbook(s, k, by_spell, pruned, talent_names, got):
    """The spellbook entries of snapshot s (id k) from archived spell texts covering it: only its observed spell IDs
    when saved, otherwise every covered spell except talent spells the snapshot's ranked talents don't name."""
    ranked = {n.get("name") for n in as_list((s.get("talents") or {}).get("nodes")) if isinstance(n, dict)}
    book = []
    observed = observed_spell_ids(s)
    for sid, entries in sorted(by_spell.items(), key=lambda kv: str(kv[0])):
        if observed is not None and sid not in observed:
            continue
        cov = _covering(entries, k, pruned)
        if not cov:
            continue
        name = cov[0].get("name")
        if observed is None and name in talent_names and name not in ranked:
            continue
        rec = dict(spell_id=sid, name=name, rank=cov[0].get("rank"))
        if len(cov) == 1:
            rec["tooltip"] = _lines(cov[0])
            got["spell_tooltips"] += 1
        book.append(rec)
    return book


def _text_size(entry):
    return (sum(len(str(ln.get("l") or "")) + len(str(ln.get("r") or "")) for ln in _lines(entry))
            + len(str(entry.get("desc_rank") or entry.get("desc") or "")))


def json_key(lines):
    return tuple((ln.get("l"), ln.get("r")) for ln in lines)


def _archived_pick(entries, k):
    """(entry, how) for snapshot k from the archived texts of one item string, aura spell or talent rank: of the
    texts covering k the longest, else the one seen nearest to k in snapshot number."""
    cover = [e for e in entries if e["first"] <= k <= e["last"]]
    if cover:
        return max(cover, key=_text_size), "covering"
    return min(entries, key=lambda e: (min(abs(e["first"] - k), abs(e["last"] - k)), -_text_size(e))), "nearest"


def fill_for_replay(db, snaps, snap):
    """Complete a slimmed snapshot that restore_slimmed left short, so that a replay of its pulls can use its stats:
    the sheet a pull was fought with, not one from another day. Only for replays (fpl_export --restored); gear
    scores and advice never read such a snapshot.

    The addon archives every text once per distinct version (Snap.archive), keyed by item string, aura spell ID,
    talent entry and rank, or spell ID. An item, aura or ranked talent without its text takes an archived version
    of its own key, whose values that key fixes: of the versions covering the snapshot the longest, since they
    differ by lines the client had not loaded yet ("Set:" against "Set: +100 Armor.", 12 December save), and with
    none covering it the version seen nearest in snapshot number. A spell tooltip's damage moves with spell power,
    so a spell without one takes the version first seen at a snapshot of the same level, spell power and talents
    when that version is unique. Otherwise it takes a version chosen as for items, marked tooltip_inferred, with
    tooltip_sp holding the spell power of the snapshot that version was first seen at. Spell costs and cooldowns
    aren't archived: they come from an unslimmed snapshot's record of the same spell ID, else from an archived
    tooltip's "N Mana" and "N sec cooldown". Returns counts of what was filled, or None when the snapshot isn't
    slimmed or an equipped item has no archived text at all."""
    if not snap.get("slim"):
        return None
    k = saved_num(snap.get("id"))
    got: collections.Counter[str] = collections.Counter()
    if not _fill_texts(db, snap, k, got):
        return None
    _fill_spells(db, snaps, snap, k, got)
    snap["filled_for_replay"] = dict(got)
    return dict(got)


def _fill_texts(db, snap, k, got):
    """fill_for_replay's items, auras and talents. False when an equipped item has no archived text."""
    keyed: dict[str, collections.defaultdict[object, list[dict]]] = {}
    for kind, key in (("item", lambda e: e.get("item_string")), ("aura", lambda e: e.get("spell_id")),
                      ("talent", lambda e: (e.get("entry_id"), e.get("rank")))):
        keyed[kind] = collections.defaultdict(list)
        for e in archived_texts(db, kind)[0]:
            keyed[kind][key(e)].append(e)
    for it in as_list(snap.get("equipped")):
        if not isinstance(it, dict) or it.get("tooltip"):
            continue
        entries = keyed["item"].get(it.get("item_string"))
        if not entries:
            return False
        pick, how = _archived_pick(entries, k)
        it["tooltip"] = _lines(pick)
        got[f"items_{how}"] += 1
    for a in as_list(snap.get("auras")):
        if isinstance(a, dict) and not (a.get("tooltip") or a.get("desc")) and keyed["aura"].get(a.get("spell_id")):
            pick, how = _archived_pick(keyed["aura"][a["spell_id"]], k)
            a["tooltip"], a["desc"] = _lines(pick), pick.get("desc")
            got[f"auras_{how}"] += 1
    for n in as_list((snap.get("talents") or {}).get("nodes")):
        talent_entries = isinstance(n, dict) and keyed["talent"].get((n.get("entry_id"), n.get("rank")))
        if talent_entries and not (n.get("desc_rank") or n.get("desc")):
            pick, how = _archived_pick(talent_entries, k)
            n["desc"], n["desc_rank"] = pick.get("desc"), pick.get("desc_rank")
            got[f"talents_{how}"] += 1
    return True


def _whole_spells(snaps):
    """First unslimmed entry for each spell ID and name."""
    whole: dict[int | str | None, dict] = {}
    for s in snaps:
        if not s.get("slim"):
            for sp in as_list((s.get("spellbook") or {}).get("spells")):
                if isinstance(sp, dict) and sp.get("spell_id") is not None:
                    whole.setdefault(sp["spell_id"], sp)
                    whole.setdefault(sp.get("name"), sp)
    return whole


def _fill_spells(db, snaps, snap, k, got):
    """fill_for_replay's spell tooltips, costs and cooldowns."""
    spells = collections.defaultdict(list)
    for e in archived_texts(db, "spell")[0]:
        spells[e.get("spell_id")].append(e)
    whole = _whole_spells(snaps)
    by_id = {saved_num(s.get("id")): s for s in snaps}

    def sheet(i):
        other = by_id.get(i) or {}
        return level_of(other), holy_sp(other), talent_key(other) if other else None

    for sp in as_list((snap.get("spellbook") or {}).get("spells")):
        if not isinstance(sp, dict):
            continue
        versions = spells.get(sp.get("spell_id")) or []
        if not sp.get("tooltip") and versions:
            # A version's numbers are those of the snapshot it was first seen at; slimmed snapshots keep their
            # stats and ranked talents, so a version first seen at the same level, spell power and talents as this
            # snapshot states this snapshot's numbers.
            match = {json_key(_lines(e)): e for e in versions
                     if e["first"] <= k <= e["last"] and sheet(e["first"]) == sheet(k) and None not in sheet(k)}
            if len(match) == 1:
                sp["tooltip"] = _lines(next(iter(match.values())))
                got["spell_tooltips_same_power"] += 1
            else:
                # Its cast time, duration and cooldown text hold at any spell power; its damage numbers don't, so
                # the tooltip coefficient fits (fpl_fits.tooltip_series) leave it out.
                pick = _archived_pick(versions, k)[0]
                sp["tooltip"], sp["tooltip_inferred"] = _lines(pick), True
                sp["tooltip_sp"] = sheet(pick["first"])[1]       # the spell power its numbers were read at
                if sp.get("name") == "Holy Strike":
                    sp["strike_talent"] = snapshot_strike_talent(by_id.get(pick["first"]) or {})
                got["spell_tooltips_other_power"] += 1
        if sp.get("cost") is None:
            _fill_cost(sp, whole, versions, k, got)


def _fill_cost(sp, whole, versions, k, got):
    """A slimmed spell's cost and cooldown: from an unslimmed record of the same rank, else its tooltip's text."""
    same = whole.get(sp.get("spell_id"))
    # Every archived version of a spell states the same cost and cooldown.
    lines = sp.get("tooltip") or (_lines(_archived_pick(versions, k)[0]) if versions else [])
    text = " ".join(f"{ln.get('l') or ''} {ln.get('r') or ''}" for ln in lines)
    if same is not None:
        # A spell ID is one rank, and a rank's cost and cooldown don't change with level.
        sp.update({key: same[key] for key in ("cost", "base_cd", "passive", "tab", "type") if key in same})
        got["spell_costs_same_rank"] += 1
    elif text:
        # Another rank: the cost and cooldown its tooltip states, and the global cooldown of the same spell.
        mana = re.search(r"(\d+) Mana\b", text)
        cd = re.search(r"([\d.]+) (sec|min) cooldown", text)
        other = whole.get(sp.get("name")) or {}
        gcd = as_list(other.get("base_cd"))[1:2] or [0]
        sp["cost"] = [dict(cost=int(mana.group(1)), min_cost=int(mana.group(1)), type=0, name="MANA")] if mana else []
        sp["base_cd"] = [round(float(cd.group(1)) * (60 if cd.group(2) == "min" else 1) * 1000) if cd else 0,
                         gcd[0]]
        got["spell_costs_tooltip"] += 1


SLIMMED = ("was slimmed by the addon, which keeps whole only the newest settings.keep_full_snapshots (3 by default): "
           "its spellbook, bags, item links and tooltips, aura texts and talent descriptions were removed, so its "
           "talents and weapon can't be read.")


def pick_snapshot(snaps, snap_id=None, restored=False):
    """restored: accept a slimmed snapshot that restore_slimmed gave back every equipped item tooltip, for callers that
    check an existing export against its saved gear and talents (build_item_scores.saved_character)."""
    if snap_id is not None:
        for s in snaps:
            if s.get("id") == snap_id:
                if not s.get("stats"):
                    raise RejectedRun(f"snapshot #{snap_id} has no stats")
                if restored and s.get("slim") and s.get("restored") and all(
                        isinstance(i, dict) and i.get("tooltip") for i in as_list(s.get("equipped"))):
                    return s
                if s.get("slim"):
                    raise RejectedRun(f"snapshot #{snap_id} {SLIMMED} Export a newer snapshot (see --list-snapshots).")
                return s
        raise RejectedRun(f"no snapshot #{snap_id} (have {[s.get('id') for s in snaps]})")
    done = [s for s in snaps if s.get("complete") and s.get("stats")]
    if not done:
        raise Stop("no complete snapshot in the saved data: log in or type /fpl snapshot in game")
    if done[-1].get("slim"):            # the newer snapshots are all incomplete
        raise Stop(f"the newest complete snapshot, #{done[-1]['id']}, {SLIMMED} Type /fpl snapshot in game for a new "
                   "one, then /reload.")
    return done[-1]


def gear_key(snap, consts):
    """Equipped items (slot, item, enchant), the slots in inventory_slots.not_gear (shirt, tabard) left out."""
    skip = set(consts["inventory_slots"]["not_gear"])
    return tuple(sorted((i.get("slot"), i.get("item_id"), i.get("enchant_id") or 0)
                        for i in as_list(snap.get("equipped")) if isinstance(i, dict) and i.get("slot") not in skip))


def talent_key(snap):
    """Sorted (talent name, rank) pairs for a snapshot's ranked talents."""
    t = snap.get("talents") or {}
    return tuple(sorted((n.get("name"), n.get("rank")) for n in as_list(t.get("nodes"))
        if isinstance(n, dict) and n.get("rank")))


def strike_talent(ranks):
    """Sacred Arbiter's factor on Holy Strike's damage from {talent name: (rank, rank text)}; 1.0 without it."""
    rank, text = ranks.get("Sacred Arbiter") or (0, "")
    m = re.search(r"Holy Strike ability by (\d+)%", text or "")
    return 1 + (float(m[1]) if m else 20.0 * rank) / 100 if rank else 1.0


def snapshot_strike_talent(snap):
    """strike_talent for the talents in the snapshot."""
    nodes = as_list((snap.get("talents") or {}).get("nodes"))
    return strike_talent({n.get("name"): (n.get("rank"), n.get("desc_rank")) for n in nodes
                          if isinstance(n, dict) and n.get("rank")})


def shown_strike_talent(snap):
    """The Sacred Arbiter factor that the snapshot's Holy Strike tooltips already include: at all seven ranks the
    talented tooltip is 1.2 times the plain one (46% and 55.2% at rank 7, snapshots 361 and 381). It is the
    snapshot's own talent unless the tooltip or the talents came from elsewhere, which the spell's strike_talent
    then says (mark_strike_talent)."""
    for spell in as_list((snap.get("spellbook") or {}).get("spells")):
        if isinstance(spell, dict) and spell.get("name") == "Holy Strike" and "strike_talent" in spell:
            return spell["strike_talent"]
    return snapshot_strike_talent(snap)


def mark_strike_talent(snap):
    """Record on the Holy Strike spells which talent factor their tooltips include, before the talents change."""
    shown = shown_strike_talent(snap)
    for spell in as_list((snap.get("spellbook") or {}).get("spells")):
        if isinstance(spell, dict) and spell.get("name") == "Holy Strike":
            spell["strike_talent"] = shown


def level_of(snap):
    """Character level from a snapshot's header."""
    return (snap.get("header") or {}).get("level")


def holy_sp(snap):
    """Holy spell damage bonus from a snapshot (GetSpellBonusDamage school 2), or None."""
    return saved_num(lua_array_value((snap.get("stats") or {}).get("GetSpellBonusDamage"), 2))


def patch_time(p):
    """When a patch in constants.yaml went live (epoch, local time); a date alone means the start of that day."""
    d = str(p.get("date") or "")
    return epoch_of(d if "T" in d else d + "T00:00")


def keyed_patches(consts):
    """[(time, patch)], oldest first, for the patches in constants.yaml that changed values the export measures from
    the logs (the ones that list keys). A patch without keys is on record only."""
    return sorted(((patch_time(p), p) for p in consts.get("patches") or [] if p.get("keys")), key=lambda x: x[0])


def patches_spanned(pulls, consts):
    """The keyed patches that went live between the first and the last of these pulls."""
    if not pulls:
        return []
    t0, t1 = min(p["start"] for p in pulls), max(p["start"] for p in pulls)
    return [p for t, p in keyed_patches(consts) if t0 < t <= t1]


def model_predates(pulls, consts):
    """The keyed patches that went live after the logs the model's own numbers come from (model_logs_until) and before
    the last of these pulls: the model's values for their keys were measured before the patch changed them."""
    until = consts.get("model_logs_until")
    if not until or not pulls:
        return []
    t_model, t1 = epoch_of(str(until)), max(p["start"] for p in pulls)
    return [p for t, p in keyed_patches(consts) if t_model < t <= t1]


def patch_brief(p):
    """Name, date and keys of a constants.yaml patch."""
    return dict(name=p.get("name"), date=str(p.get("date")), keys=list(p.get("keys") or []))


def changes(snaps, consts):
    """(snapshot, why) for every complete snapshot whose level or equipped gear differs from the complete one before."""
    prev, out = None, []
    for s in snaps:
        if not s.get("complete"):
            continue
        if prev is not None:
            why = []
            if level_of(s) != level_of(prev):
                why.append(f"level {level_of(prev)} -> {level_of(s)}")
            if gear_key(s, consts) != gear_key(prev, consts):
                why.append("gear change")
            if why:
                out.append((s, ", ".join(why)))
        prev = s
    return out


def last_change(snaps, upto, consts):
    """The latest level-up or gear change (snapshot, why) at or before the snapshot upto, or None."""
    found = None
    for s, why in changes(snaps, consts):
        if s.get("time", 0) <= upto.get("time", 0):
            found = (s, why)
    return found


def next_change(snaps, after, consts):
    """The first level-up or gear change (snapshot, why) after the snapshot `after`, or None."""
    for s, why in changes(snaps, consts):
        if s.get("time", 0) > after.get("time", 0):
            return s, why
    return None


def snapshot_at(snaps, t):
    """The latest complete snapshot taken at or before t, if available."""
    return next((s for s in reversed(snaps) if s.get("complete") and s.get("stats")
                 and s.get("time") and s["time"] <= t), None)


def epoch_of(iso):
    """Epoch seconds of a local ISO time; raises Stop for unreadable text."""
    try:
        return dt.datetime.fromisoformat(iso).timestamp()
    except (ValueError, OverflowError, OSError):
        raise Stop(f"can't read the time {iso!r}: use YYYY-MM-DDTHH:MM (local time)")


def recorded_pulls(db):
    """The addon's saved pulls that have a start time, sorted by start."""
    return sorted((p for p in as_list(db.get("pulls")) if isinstance(p, dict) and saved_num(p.get("start"))),
                  key=lambda p: p["start"])


def pull_in_instance(pull, instance):
    """True when a saved pull passes the lowercase --instance filter: none, "any" instance, or an
    instance or zone name."""
    if not instance:
        return True
    if instance == "any":
        return bool(pull.get("in_instance"))
    name = ((pull.get("instance") or {}).get("name") or "").lower()
    return instance in (name, (pull.get("zone") or "").lower())


def _selection_window(snaps, snap, args, consts):
    """Apply explicit flags and the default level, gear and patch boundaries."""
    pats = keyed_patches(consts)
    snap_t = snap.get("time", 0)
    newer = any(s.get("complete") and s.get("time", 0) > snap_t for s in snaps)
    anchor = snap_t if newer else dt.datetime.now().timestamp()      # the latest snapshot stands for now
    if args.since:
        since, rule = epoch_of(args.since), f"since {args.since} (--since)"
    else:
        since, rule = _default_start(snaps, snap, consts, pats, anchor)
    until = epoch_of(args.until) if args.until else None
    if args.until:
        rule += f", until {args.until}"
    elif not args.since:
        end = _default_end(snaps, snap, consts, pats if newer else (), anchor)
        if end:
            until, txt = end
            rule += ", " + txt
    return since, until, rule


def select_pulls(db, snaps, snap, args, consts):
    """The addon's pulls chosen by the flags, and a description of the rule. By default: the pulls between the last
    level-up or gear change at or before the snapshot and the next one after it (if a later snapshot shows one). A
    patch in constants.yaml that changed values measured from the logs is a change too: for the latest snapshot the
    pulls start after the last such patch so far, for an older one they stay between the patches around it."""
    pulls = recorded_pulls(db)
    since, until, rule = _selection_window(snaps, snap, args, consts)
    instance = args.instance.lower() if args.instance else None
    sel = [p for p in pulls if p["start"] >= since
           and (until is None or p["start"] < until or (args.until and p["start"] == until))
           and pull_in_instance(p, instance)]
    if args.instance:
        rule += f"; instance {args.instance}"
    if not sel:
        last = pulls[-1] if pulls else None
        hint = (f" The latest recorded pull is #{last.get('id')} at {last.get('date')} in {last.get('zone')}."
                if last else " No pulls are recorded yet.")
        raise NoPulls(f"no pulls match: {rule}.{hint}")
    return sel, rule


def _default_start(snaps, snap, consts, pats, anchor):
    """(start time, rule text) of the default selection: the last level-up or gear change at or before the snapshot,
    or the last patch at or before anchor that changed values measured from the logs, whichever is later."""
    ch = last_change(snaps, snap, consts)
    if ch:
        since = ch[0]["time"]
        rule = f"since the last level-up or gear change: snapshot #{ch[0]['id']} {ch[0].get('date')} ({ch[1]})"
    else:
        since, rule = 0, f"all pulls (no level-up or gear change up to snapshot #{snap.get('id')})"
    before = [(t, p) for t, p in pats if t <= anchor]
    if before and before[-1][0] > since:
        since, p = before[-1]
        rule = f"since the last patch that changed values measured from the logs: {p['name']} ({p['date']})"
    return since, rule


def _default_end(snaps, snap, consts, pats, anchor):
    """(end time, rule text) of the default selection: the next level-up or gear change, or the next patch after
    anchor (pats is empty for the latest snapshot), whichever comes first; None when there is neither."""
    ends = []
    nx = next_change(snaps, snap, consts)
    if nx:
        ends.append((nx[0]["time"], f"until the next one: snapshot #{nx[0]['id']} {nx[0].get('date')} ({nx[1]})"))
    after = [(t, p) for t, p in pats if t > anchor]
    if after:
        ends.append((after[0][0], f"until the next patch: {after[0][1]['name']} ({after[0][1]['date']})"))
    return min(ends, key=lambda x: x[0]) if ends else None


def list_snapshots(db, out):
    """Print the pulls that started while each saved snapshot was in effect."""
    snaps = snapshots(db)
    restored = restore_slimmed(db, snaps)
    if not snaps:
        print("No snapshots are recorded.", file=out)
        return
    total: collections.Counter[int | None] = collections.Counter()
    logging: collections.Counter[int | None] = collections.Counter()
    for p in recorded_pulls(db):
        snap = snapshot_at(snaps, p["start"])
        sid = snap["id"] if snap is not None else None
        total[sid] += 1
        if p.get("logging") is True:
            logging[sid] += 1
    print("Saved snapshots (pulls starting while each was in effect):", file=out)
    for snap in reversed(snaps):
        sid = snap["id"]
        zone = (snap.get("header") or {}).get("zone")
        status = "incomplete"
        if snap.get("slim"):
            status = "slimmed: tooltips, spellbook, bags and talent texts removed, can't be exported"
            r = restored.get(sid)
            if r and (r["items"] or r["spells"]):
                status += (f"; the text archive gives back {r['items']} of {r['items_of']} item tooltips and "
                           f"{r['spells']} spells for its pulls")
        elif snap.get("complete"):
            status = "complete" if snap.get("spellbook") else "spellbook unavailable"
            if snap.get("stats") and not helpful_auras(snap):
                status += ", no auras listed"
        print(f"  #{sid}  {snap.get('date') or '?'}  level {level_of(snap) or '?'}  {zone or '?'}  "
              f"{snap.get('reason') or '?'} ({status}): {total[sid]} pull(s), {logging[sid]} with logging on", file=out)
    if total[None]:
        print(f"  Before the first complete snapshot: {total[None]} pull(s), {logging[None]} with logging on. The "
              "export uses them except for values that need the snapshot: the weapon, set bonuses, and the ranks of "
              "spells not cast in the pull.", file=out)
    print("Use --snapshot ID to export an earlier level and gear window. Matching requires a combat log.", file=out)


def earlier_snapshot_hint(db, snaps, snap, args, consts):
    """Find a previous sheet with an eligible pull recorded while logging was on."""
    generic = " Use --list-snapshots to see the saved history."
    if args.since or args.until:
        return generic
    instance = args.instance.lower() if args.instance else None
    checked = {}
    for pull in reversed(recorded_pulls(db)):
        if pull.get("logging") is not True or not pull_in_instance(pull, instance):
            continue
        earlier = snapshot_at(snaps, pull["start"])
        if (earlier is None or earlier.get("slim") or not earlier.get("spellbook")
                or earlier["time"] >= snap.get("time", 0)):
            continue
        sid = earlier["id"]
        if sid not in checked:
            try:
                chosen, _ = select_pulls(db, snaps, earlier, args, consts)
                checked[sid] = {id(p) for p in chosen}
            except NoPulls:
                checked[sid] = set()
        if id(pull) in checked[sid]:
            return f" Try --snapshot {sid} for an earlier window with logging on.{generic}"
    return generic


def lua_array_value(values, position):
    """Read a one-based Lua array position without shifting sparse values into gaps."""
    if isinstance(values, dict):
        return values.get(position)
    if isinstance(values, list) and len(values) >= position:
        return values[position - 1]
    return None


def unit_stat(st, i):
    """Stat i (0 Strength to 4 Spirit) from a snapshot's stats: the second value of UnitStat row i + 1, or None."""
    row = lua_array_value(st.get("UnitStat"), i + 1)
    return saved_num(lua_array_value(row, 2))


def helpful_auras(snap):
    """A snapshot's auras with filter HELPFUL, the default when none is saved."""
    return [a for a in as_list(snap.get("auras"))
        if isinstance(a, dict) and (a.get("filter") or "HELPFUL") == "HELPFUL"]
