#!/usr/bin/env python3
"""Build the stat model's inputs from ForeverProtLogger's saved data and the combat logs.

    python pipeline/fpl_export.py                    # latest snapshot; pulls since the last level-up or gear change
    python pipeline/fpl_export.py --list-snapshots   # saved snapshots and which pulls ran under each one
    python pipeline/fpl_export.py --since 2026-12-09T02:00 --instance "Zul'Farrak"
    python pipeline/fpl_export.py --snapshot 9 --min-mobs 3 --no-write

1. Reads ForeverProtLogger.lua from the SavedVariables path in constants.yaml (or --sv).
2. Takes the latest complete snapshot (or --snapshot) and a set of the addon's pulls: by default every pull
   since the last level-up or gear change; --since, --until, --instance and --min-mobs choose others. The
   combat numbers for those pulls come from the combat logs that cover them (parse_combatlog.py).
3. Writes inputs/fpl_inputs_<date>.json: CHAR as recorded and buff-independent, FIGHT, TALENTS and
   ASSUMPTIONS, the per-pull list (start mana, length) and the item records for the gear mode. Every value
   carries its source (snapshot, tooltip, items, snapshots:n=..., pulls:n=..., constants.yaml, model) and its
   sample size; values measured from the logs carry a standard error (bootstrap over pulls).
4. Prints how each value differs from the one hard-coded in model/forever_prot_weights_model.py, flagging
   changes larger than their standard error. It never edits the model.

Stops (exit status 2) and lists them when an active buff isn't in constants.yaml's buff table.
"""
import argparse
import bisect
import collections
import copy
import datetime as dt
import glob
import importlib.util
import json
import math
import os
import random
import re
import statistics
import sys

from slpp import slpp as lua

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import parse_combatlog as pc  # noqa: E402

EXPORT_SCHEMA = 1
MODEL_PATH = os.path.join(REPO, "model", "forever_prot_weights_model.py")
STAT_NAMES = ("str", "agi", "sta", "int", "spi")          # UnitStat order
SECTIONS = ("CHAR", "FIGHT", "TALENTS", "ASSUMPTIONS")


class Stop(Exception):
    """Ends the export with a message (exit status 2)."""


class NoPulls(Stop):
    """No recorded pull matches the requested selection."""


def V(value, source, n=None, se=None, note=None):
    """One exported value: the number, where it came from, its sample size and standard error."""
    d = {"value": value, "source": source}
    if n is not None:
        d["n"] = n
    if se is not None:
        d["se"] = se
    if note:
        d["note"] = note
    return d


def rnd(x, nd=4):
    """x rounded to nd places when it is a float, None for NaN or infinity; other values unchanged."""
    if isinstance(x, float):
        if math.isnan(x) or math.isinf(x):
            return None
        return round(x, nd)
    return x


load_constants = pc.load_constants


# ---------------------------------------------------------------------------
# SavedVariables
# ---------------------------------------------------------------------------
def load_sv(path):
    """ForeverProtLoggerDB as plain Python data."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        raise Stop(f"can't read the saved data: {e}")
    # The file holds one assignment per saved table (ForeverProtLoggerDB, FPLRotationDB), in any order.
    m = re.search(r"^ForeverProtLoggerDB\s*=", text, re.M)
    if not m:
        raise Stop(f"{path} is not ForeverProtLogger's SavedVariables file (expected 'ForeverProtLoggerDB = {{...}}')")
    return resolve_shared(lua.decode(text[m.end():]))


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
    """The addon's text archive (DB.texts[kind]) as a list of entries, and whether pruning may have removed texts: the
    addon drops the texts last seen longest ago once a kind holds settings.keep_texts (3000 by default)."""
    store = (db.get("texts") or {}).get(kind) if isinstance(db.get("texts"), dict) else None
    entries = [e for e in (store.values() if isinstance(store, dict) else as_list(store)) if isinstance(e, dict)
               and saved_num(e.get("first")) is not None and saved_num(e.get("last")) is not None]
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


def restore_slimmed(db, snaps):
    """Give each slimmed snapshot back the item tooltips and spellbook that the addon's text archive (DB.texts)
    attributes to it. An equipped item keeps its item string, and its tooltip comes back when exactly one archived
    text for that string covers the snapshot. The spellbook is inferred: every spell with an archived text covering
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
        for it in as_list(s.get("equipped")):
            if not isinstance(it, dict) or it.get("tooltip") or not it.get("item_string"):
                continue
            got["items_of"] += 1
            cov = _covering(by_item.get(it["item_string"], []), k, items_pruned)
            if len(cov) == 1:
                it["tooltip"] = _lines(cov[0])
                got["items"] += 1
        if not s.get("spellbook") and by_spell:
            ranked = {n.get("name") for n in as_list((s.get("talents") or {}).get("nodes")) if isinstance(n, dict)}
            book = []
            for sid, entries in sorted(by_spell.items(), key=lambda kv: str(kv[0])):
                cov = _covering(entries, k, spells_pruned)
                if not cov:
                    continue
                name = cov[0].get("name")
                if name in talent_names and name not in ranked:
                    continue
                rec = dict(spell_id=sid, name=name, rank=cov[0].get("rank"))
                if len(cov) == 1:
                    rec["tooltip"] = _lines(cov[0])
                    got["spell_tooltips"] += 1
                book.append(rec)
            if book:
                s["spellbook"] = dict(spells=book, restored=True)
                got["spells"] = len(book)
        s["restored"] = got
        out[s["id"]] = got
    return out


SLIMMED = ("was slimmed by the addon, which keeps whole only the newest settings.keep_full_snapshots (20 by default): "
           "its spellbook, bags, item links and tooltips, aura texts and talent descriptions were removed, so its "
           "talents and weapon can't be read.")


def pick_snapshot(snaps, snap_id=None, restored=False):
    """restored: accept a slimmed snapshot that restore_slimmed gave back every equipped item tooltip, for callers that
    check an existing export against its saved gear and talents (build_item_scores.saved_character)."""
    if snap_id is not None:
        for s in snaps:
            if s.get("id") == snap_id:
                if not s.get("stats"):
                    raise Stop(f"snapshot #{snap_id} has no stats")
                if restored and s.get("slim") and s.get("restored") and all(
                        isinstance(i, dict) and i.get("tooltip") for i in as_list(s.get("equipped"))):
                    return s
                if s.get("slim"):
                    raise Stop(f"snapshot #{snap_id} {SLIMMED} Export a newer snapshot (see --list-snapshots).")
                return s
        raise Stop(f"no snapshot #{snap_id} (have {[s.get('id') for s in snaps]})")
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
    return tuple(sorted((n.get("name"), n.get("rank")) for n in as_list(t.get("nodes")) if isinstance(n, dict) and n.get("rank")))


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


def select_pulls(db, snaps, snap, args, consts):
    """The addon's pulls chosen by the flags, and a description of the rule. By default: the pulls between the last
    level-up or gear change at or before the snapshot and the next one after it (if a later snapshot shows one). A
    patch in constants.yaml that changed values measured from the logs is a change too: for the latest snapshot the
    pulls start after the last such patch so far, for an older one they stay between the patches around it."""
    pulls = recorded_pulls(db)
    pats = keyed_patches(consts)
    snap_t = snap.get("time", 0)
    newer = any(s.get("complete") and s.get("time", 0) > snap_t for s in snaps)
    anchor = snap_t if newer else dt.datetime.now().timestamp()      # the latest snapshot stands for now
    if args.since:
        since, rule = epoch_of(args.since), f"since {args.since} (--since)"
    else:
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
    until = epoch_of(args.until) if args.until else None
    if args.until:
        rule += f", until {args.until}"
    elif not args.since:
        ends = []
        nx = next_change(snaps, snap, consts)
        if nx:
            ends.append((nx[0]["time"], f"until the next one: snapshot #{nx[0]['id']} {nx[0].get('date')} ({nx[1]})"))
        after = [(t, p) for t, p in pats if t > anchor] if newer else []
        if after:
            ends.append((after[0][0], f"until the next patch: {after[0][1]['name']} ({after[0][1]['date']})"))
        if ends:
            until, txt = min(ends, key=lambda x: x[0])
            rule += ", " + txt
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


def list_snapshots(db, out):
    """Print the pulls that started while each saved snapshot was in effect."""
    snaps = snapshots(db)
    restored = restore_slimmed(db, snaps)
    if not snaps:
        print("No snapshots are recorded.", file=out)
        return
    total, logging = collections.Counter(), collections.Counter()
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


# ---------------------------------------------------------------------------
# Combat logs
# ---------------------------------------------------------------------------
LOG_NAME = re.compile(r"(?:Archive-)?WoWCombatLog-(\d{2})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})\.txt", re.I)


def archived_log_end(path):
    """Read backward from the final event because archive copies share a copy-time mtime."""
    with open(path, "rb") as fh:
        pos = fh.seek(0, os.SEEK_END)
        partial = b""
        while pos > 0:
            size = min(pos, 16384)
            pos -= size
            fh.seek(pos)
            lines = (fh.read(size) + partial).split(b"\n")
            partial = lines.pop(0) if pos else b""
            for line in reversed(lines):
                stamp, sep, event = line.partition(b"  ")
                if sep and event.strip():
                    try:
                        return pc.parse_time(stamp.decode("utf-8-sig")).timestamp()
                    except (ValueError, OSError, OverflowError):
                        continue
    return None


def find_logs(consts, extra, t_from, t_to):
    """Find overlapping current or archived logs, with current copies preferred."""
    if extra:
        missing = [p for p in extra if not os.path.isfile(p)]
        if missing:
            raise Stop(f"no such combat log: {', '.join(missing)}")
        return list(extra)
    margin = consts["export"]["log_margin_s"]
    by_session = {}
    for key in ("combat_logs_dir", "combat_log_archive"):
        d = consts["paths"].get(key)
        if not d:
            continue
        archived = key == "combat_log_archive"
        pattern = "*WoWCombatLog-*.txt" if archived else "WoWCombatLog-*.txt"
        for path in sorted(glob.glob(os.path.join(d, pattern))):
            name = LOG_NAME.fullmatch(os.path.basename(path))
            if not name:
                continue
            mo, day, year, hh, mi, ss = map(int, name.groups())
            session = (2000 + year, mo, day, hh, mi, ss)
            try:
                start = dt.datetime(*session).timestamp()
                if session in by_session or start > t_to + margin:
                    continue
                end = archived_log_end(path) if archived else os.path.getmtime(path)
            except (ValueError, OSError, OverflowError):
                continue
            if end is not None and end >= t_from - margin:
                by_session[session] = path
    return [by_session[session] for session in sorted(by_session)]


def parse_logs(paths, consts):
    """Pulls from native combat logs with their log name, epoch start (t0) and end (t1) and boss encounters,
    and one parse summary per log."""
    pulls, meta = [], []
    for path in paths:
        pr = pc.Parser(consts, combatant=True)
        got = pr.run(path)
        by_index = {p["index"]: p for p in got}
        for encounter in pr.encounters:
            for index in encounter["pulls"]:
                by_index[index].setdefault("_boss_encounters", []).append(encounter)
        for p in got:
            p["log"] = os.path.basename(path)
            p["t0"] = dt.datetime.fromisoformat(p["start"]).timestamp()
            p["t1"] = p["t0"] + p["duration_s"]
        pulls += got
        meta.append(dict(log=os.path.basename(path), pulls=len(got), header=pr.stats["header"],
                         combatant_errors=pr.stats["combatant_errors"],
                         unexpected_layout=dict(pr.stats["unexpected_layout"]), bad_lines=pr.stats["bad_lines"]))
    return pulls, meta


def boss_sheet_check(matched, snap, recorded):
    """Compare only bosses linked to selected log pulls with the sheet chosen for this export."""
    stat_names = ("strength", "agility", "stamina", "intellect", "spirit")
    stats = snap.get("stats") or {}
    sheet = {name: unit_stat(stats, i) for i, name in enumerate(stat_names)}
    sheet["armor"] = saved_num(recorded["ARMOR"]["value"])
    rows = {}
    for pull in matched:
        for enc in pull.get("_boss_encounters", []):
            key = (pull["log"], enc["index"])
            if key not in rows:
                player = enc.get("combatant") or {}
                values = dict(player["stats"], armor=player["armor"]) if player else {}
                prev = enc.get("me_at_start") or {}
                rows[key] = dict(log=pull["log"], name=enc["name"], start=enc["start"], encounter_id=enc["encounter_id"],
                                 selected_log_pulls=[], combatant_stats=values,
                                 difference_from_sheet={k: v - sheet[k] for k, v in values.items()
                                                        if v is not None and sheet.get(k) is not None},
                                 preceding_advanced={k: prev[k] for k in ("hp_max", "mana_max", "sp", "armor") if k in prev},
                                 advanced_age_s=enc.get("me_at_start_age_s"))
            rows[key]["selected_log_pulls"].append(pull["index"])
    return dict(snapshot_id=snap["id"], sheet=sheet, encounters=sorted(rows.values(), key=lambda r: r["start"]))


def match_pulls(addon_pulls, log_pulls, tol, min_len=0.0, min_cover=0.0):
    """Pairs each addon pull with the combat-log pull that overlaps it most (or None). When an older record has no end
    time or duration, use the closest log pull start within tol seconds. A match is turned down when the
    log pull is shorter than min_len seconds or covers less than min_cover of the addon's pull: a stray swing (while
    mounting up, say), not the fight the addon recorded. Returns (pairs, [(addon pull, log pull, reason)])."""
    out, rejected = [], []
    for a in addon_pulls:
        a0 = a["start"]
        a1 = saved_num(a.get("stop")) or (a0 + (saved_num(a.get("duration")) or 0))
        best, best_ov = None, 0.0
        if a1 <= a0:
            best = min((lp for lp in log_pulls if abs(lp["t0"] - a0) <= tol),
                       key=lambda lp: abs(lp["t0"] - a0), default=None)
        else:
            for lp in log_pulls:
                ov = min(a1, lp["t1"]) - max(a0, lp["t0"])
                if ov > best_ov:
                    best, best_ov = lp, ov
        if best is not None:
            why = None
            if best["duration_s"] < min_len:
                why = (f"the log has only {best['duration_s']:.3g} s of it (log pull {best['index']}), shorter than "
                       f"pulls.min_pull_s {min_len:g} s")
            elif a1 > a0 and best_ov / (a1 - a0) < min_cover:
                why = (f"the log covers only {100 * best_ov / (a1 - a0):.0f}% of the addon's {a1 - a0:.1f} s (log pull "
                       f"{best['index']}), less than export.min_match_cover {100 * min_cover:.0f}%")
            if why:
                rejected.append((a, best, why))
                best = None
        out.append((a, best))
    return out, rejected


def weapon_snapshot_evidence(snap, slot, known):
    """The main-hand identity and a temporary enchant read from a current weapon tooltip."""
    items = [i for i in as_list(snap.get("equipped")) if isinstance(i, dict)]
    main = next((i for i in items if i.get("slot") == slot and i.get("item_id")), None)
    if main is None:
        return None, None, None
    item_id = main["item_id"]
    unique_slot = sum(i.get("item_id") == item_id for i in items) == 1
    gear = (item_id, main.get("unique_id"), main.get("enchant_id"), unique_slot)
    tooltip = [line for line in as_list(main.get("tooltip")) if isinstance(line, dict)]
    timed = [line for line in tooltip if line.get("v_left")]
    if timed:
        if len(timed) == 1 and timed[0].get("l") in known:
            remaining = re.fullmatch(r"\((\d+) (sec(?:ond)?s?|min(?:ute)?s?|hours?|hrs?|days?)\)",
                                     str(timed[0]["v_left"]))
            if remaining:
                quantity, unit = remaining.groups()
                seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit[0]]
                # Allow one full displayed unit for countdown rounding.
                expires_at = snap["time"] + (int(quantity) + 1) * seconds
                return gear, ("active", timed[0]["l"]), expires_at
        return gear, ("unknown", None), None
    # A complete snapshot can still lack a loaded item tooltip.
    if any(re.fullmatch(r"\d+ - \d+ Damage", line) for line in lines_of(main)):
        return gear, ("none", None), None
    return gear, None, None


def weapon_enchant_history(snaps, events, consts):
    """Build one log's main-hand enchant history in epoch time. Equal-time conflicts remain unknown."""
    known = set(consts.get("weapon_buffs") or {})
    slot = consts["inventory_slots"]["main_hand"]
    by_time = collections.defaultdict(list)
    for snap in snaps:
        if snap.get("complete") and saved_num(snap.get("time")) is not None:
            gear, state, expiry = weapon_snapshot_evidence(snap, slot, known)
            if snap.get("slim"):              # a restored tooltip lacks the volatile temporary-enchant line
                state, expiry = None, None
            by_time[snap["time"]].append(("snapshot tooltip", gear, state, snap.get("id"), expiry))
            if expiry is not None:
                by_time.setdefault(expiry, [])
    for stamp, action, item_id, enchant in events:
        by_time[stamp].append((action, item_id, enchant, None, None))

    stamps, history = [], []
    previous_gear, expires_at = None, None
    for stamp, entries in sorted(by_time.items()):
        sheets = [(gear, state, sid, expiry) for source, gear, state, sid, expiry in entries
                  if source == "snapshot tooltip"]
        gears = {gear for gear, _, _, _ in sheets}
        gear = previous_gear if not sheets else (next(iter(gears)) if len(gears) == 1 else None)
        candidates = [(state, "snapshot tooltip", sid, expiry) for g, state, sid, expiry in sheets
                      if g == gear and gear is not None and state is not None]
        for source, item_id, enchant, _, _ in entries:
            if source == "log start":
                candidates.append((("unknown", None), source, None, None))
            elif source in {"ENCHANT_APPLIED", "ENCHANT_REMOVED"} and gear and gear[0] == item_id:
                if not gear[-1]:
                    candidates.append((("unknown", None), "matching item in another slot", None, None))
                elif sheets and gear != previous_gear:
                    candidates.append((("unknown", None), "simultaneous gear observation", None, None))
                else:
                    state = ("active", enchant) if source == "ENCHANT_APPLIED" else ("none", None)
                    candidates.append((state, source, None, None))
        if not candidates and gear == previous_gear:
            if stamp != expires_at:
                continue
            candidates.append((("unknown", None), "tooltip time elapsed", None, None))
        previous_gear = gear
        choices = {state for state, _, _, _ in candidates}
        if len(choices) == 1:
            # Prefer the native event when it agrees with a simultaneous snapshot.
            (state, name), source, sid, _ = candidates[-1]
            expires_at = max((expiry for _, _, _, expiry in candidates if expiry is not None), default=None)
        else:
            state, name, sid, expires_at = "unknown", None, None, None
            source = "conflicting evidence" if candidates else "gear observation"
        at = dt.datetime.fromtimestamp(stamp).isoformat(timespec="milliseconds")
        observation = dict(state=state, name=name, source=source, at=at, item_id=gear and gear[0])
        if sid is not None:
            observation["snapshot"] = sid
        stamps.append(stamp)
        history.append(observation)
    return stamps, history


def weapon_enchant_for_pull(log_pull, addon_pulls, timeline):
    """Main-hand enchant state at a pull's start, its changes during the pull, and the state at each
    addon pull's start. A time before the first observation, or with a change at that exact
    time, reads as unknown."""
    stamps, history = timeline
    def state_at(stamp):
        i = bisect.bisect_right(stamps, stamp) - 1
        if i < 0 or (stamps[i] == stamp and (i == 0 or
                     (history[i]["state"], history[i]["name"], history[i]["item_id"]) !=
                     (history[i-1]["state"], history[i-1]["name"], history[i-1]["item_id"]))):
            return dict(state="unknown", name=None, source="simultaneous observation" if i >= 0 else None)
        return history[i]

    start = log_pull["t0"]
    end = start + log_pull["duration_s"]
    first = bisect.bisect_left(stamps, start)
    last = bisect.bisect_right(stamps, end)
    changes = []
    for i in range(first, last):
        state = history[i]
        old = history[i - 1] if i else {}
        if any(old.get(key) != state.get(key) for key in ("state", "name", "item_id")):
            changes.append(state)
    return dict(start=state_at(start), changes=changes,
                addon_starts=[dict(id=p.get("id"), observation=state_at(p["start"])) for p in addon_pulls])


def record_resolve(pull, event, me, spell, max_delay):
    """Count self-heals in the pull and pair each heal with at most one recent melee block."""
    if not pull["t_start"] <= event.t <= pull["t_end"] or event.dst != me:
        return
    if event.ev in ("SWING_DAMAGE", "SWING_MISSED") and pc.is_hostile_npc(event.src, event.src_flags):
        blocked = (pc.damage_fields(event.sfx)["blocked"] if event.ev == "SWING_DAMAGE"
                   else event.sfx and event.sfx[0] == "BLOCK")
        if blocked:
            pull["_resolve_blocks"].append(event.t)
        return
    if event.ev != "SPELL_HEAL" or event.src != me or event.spell_id != spell or len(event.sfx) < 4:
        return
    amount, _, over, absorb = event.sfx[:4]
    raw, overheal, absorbed = (0 if v in ("", "nil") else pc.int_or_none(v)
                              for v in (amount, over, absorb))
    if any(value is None or value < 0 for value in (raw, overheal, absorbed)):
        return
    effective = max(0, raw - overheal - absorbed)
    totals = pull["_resolve"]
    totals.update(heals=1, raw=raw, overheal=overheal, absorbed=absorbed, effective=effective)
    blocks = pull["_resolve_blocks"]
    if blocks and 0 <= event.t - blocks[-1] <= max_delay:
        blocks.pop()
        totals.update(melee_heals=1, melee_effective=effective)


def resolve_check(pulls, snaps, worn_sets, config):
    """Use one recorded zone with a confirmed active set to calibrate healing per incoming melee block."""
    sid, pieces = config["set_id"], config["pieces"]
    equipped = any(s["set_id"] == sid and s["pieces"] >= pieces for s in worn_sets)
    known = {s["id"] for s in snaps
             if s.get("complete") and sum(i.get("set_id") == sid for i in as_list(s.get("equipped")) if isinstance(i, dict)) >= pieces}
    total = collections.Counter()
    zones = collections.defaultdict(collections.Counter)
    for pull in pulls:
        totals = pull.get("_resolve")
        if totals is None:
            continue
        total.update(totals)
        if pull.get("_snapshot") in known:
            z = zones[pull["zone"]]
            z.update(totals)
            z.update(pulls=1, blocks=sum(oc.get(k, 0) for oc in pull["incoming_melee"].values()
                                         for k in ("block_partial", "block_full", "crit_blocked")))
    eligible = [(zone, t) for zone, t in zones.items() if t["blocks"]]
    value = None
    if len({p["zone"] for p in pulls}) == 1 and len(eligible) == 1:
        _, t = eligible[0]
        if t["blocks"] >= config["min_blocks"] and t["melee_heals"]:
            value = t["melee_effective"] / t["blocks"]
    return dict(equipped=equipped, all_heals=dict(total), by_zone=dict(zones), healing_per_block=rnd(value, 3))


AURA_UP = ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_APPLIED_DOSE")


class TargetAuras:
    """The auras on each NPC through a log, from any caster: {guid: {(spell id, caster guid): name}}. Feed it every
    event in order. A log restart (COMBAT_LOG_VERSION) and a unit's death (UNIT_DIED) clear what it holds. NPCs are
    followed whatever their reaction flags, so an aura that went up before a mob turned hostile still counts.

    A dying mob's auras are logged as removed before the killing blow: SPELL_AURA_REMOVED for each, PARTY_KILL, the
    blow itself (dealt with the auras up), then UNIT_DIED. The auras removed within DYING_WINDOW seconds before a
    PARTY_KILL therefore stay on the mob until it dies."""

    DYING_WINDOW = 0.05

    def __init__(self):
        self.on = collections.defaultdict(dict)
        self.removed = {}       # guid -> [(t, key, name)]: the latest removals, within DYING_WINDOW of each other
        self.dying = {}         # guid -> {key: name}: auras removed just before a PARTY_KILL

    def update(self, e):
        """Take the next log event. Returns whether it is one the tracker reads: a log restart, a death, a kill, or an
        aura event on an NPC."""
        if e.ev == "COMBAT_LOG_VERSION":
            for held in (self.on, self.removed, self.dying):
                held.clear()
        elif e.ev == "UNIT_DIED":
            for held in (self.on, self.removed, self.dying):
                held.pop(e.dst, None)
        elif e.ev == "PARTY_KILL":
            self.dying[e.dst] = {key: name for t, key, name in self.removed.pop(e.dst, ())
                                 if e.t - t <= self.DYING_WINDOW}
        elif e.ev.startswith("SPELL_AURA") and e.spell_id is not None and e.dst.startswith(("Creature-", "Vehicle-")):
            held = self.on[e.dst]
            if e.ev == "SPELL_AURA_REMOVED":
                # a removal whose caster doesn't match the application's takes every copy of that aura
                gone = [(e.spell_id, e.src)] if (e.spell_id, e.src) in held else [k for k in held if k[0] == e.spell_id]
                recent = [r for r in self.removed.get(e.dst, ()) if e.t - r[0] <= self.DYING_WINDOW]
                self.removed[e.dst] = recent + [(e.t, key, held.pop(key)) for key in gone]
            elif e.ev in AURA_UP:
                held[(e.spell_id, e.src)] = e.spell_name
        else:
            return False
        return True

    def held(self, guid):
        """{(spell id, caster guid): name} on this unit now."""
        dying = self.dying.get(guid)
        return {**dying, **self.on.get(guid, {})} if dying else self.on.get(guid, {})

    def ids(self, guid):
        return {sid for sid, _ in self.held(guid)}

    def names(self, guid):
        return set(self.held(guid).values())


def target_effects_config(consts):
    """constants.yaml's target_effects: the listed auras by spell ID and by name, and the rounding tolerance."""
    te = consts.get("target_effects") or {}
    auras = {int(k): v.get("name") for k, v in (te.get("auras") or {}).items()}
    names = set(te.get("by_name") or ()) | {consts["names"]["crusader_debuff"]}
    return dict(ids=auras, names=names, tol=te.get("tolerance", 3), frac=te.get("tolerance_frac", 0.05))


def target_effects_check(matched, top=8):
    """What the target left out of the damage values, over the matched log pulls: hits on mobs under a listed aura
    (and how many of those differ from the base, which shows the aura was up), hits whose damage differed from the
    base by more than rounding on mobs without a listed aura (with the auras those mobs had), and hits kept without a
    base figure."""
    listed = collections.defaultdict(lambda: dict(hits=0, differ_from_base=0, abilities=collections.Counter()))
    changed, by_ability, auras, no_base = 0, collections.Counter(), collections.Counter(), 0
    for lp in matched:
        te = lp.get("_target_effects") or {}
        for ability, names, differs in te.get("listed") or ():
            row = listed[" + ".join(names)]
            row["hits"] += 1
            row["differ_from_base"] += bool(differs)
            row["abilities"][ability] += 1
        for ability, full, base, names in te.get("changed") or ():
            changed += 1
            by_ability[ability] += 1
            auras.update(names)
        no_base += te.get("no_base") or 0
    out = dict(listed={k: dict(v, abilities=dict(v["abilities"].most_common())) for k, v in sorted(listed.items())},
               changed=dict(hits=changed, abilities=dict(by_ability.most_common()),
                            auras_on_those_mobs=dict(auras.most_common(top))),
               no_base=no_base)
    parts = [f"{v['hits']} on mobs under {k} ({v['differ_from_base']} of them away from the log's base)"
             for k, v in out["listed"].items()]
    if changed:
        parts.append(f"{changed} whose damage was away from the log's base on mobs without a listed aura (auras on "
                     f"those mobs: {', '.join(f'{k} {n}' for k, n in auras.most_common(top)) or 'none'})")
    out["note"] = ("hits left out of the damage values: " + "; ".join(parts)) if parts else None
    return out


def listed_target_auras(tgt, guid, cfg):
    """Names of the listed damage-changing auras on this unit (empty when none)."""
    found = {cfg["ids"][sid] or str(sid) for sid in tgt.ids(guid) if sid in cfg["ids"]}
    return found | (tgt.names(guid) & cfg["names"])


def changed_on_target(d, cfg):
    """For a non-crit hit's damage fields: None when the log gives no base figure; else whether the damage dealt, with
    partial resists, blocks and absorbs added back, is further from the base than whole-number rounding explains.
    The base is the damage before the target's own modifiers (Shield Wall on the mob leaves it whole)."""
    if not d["base"]:
        return None
    full = (d["amount"] or 0) + (d["resisted"] or 0) + (d["blocked"] or 0) + (d["absorbed"] or 0)
    return abs(full - d["base"]) > max(cfg["tol"], cfg["frac"] * d["base"])


def scan_logs(paths, matched, consts, snaps, weapon_events=None):
    """One more pass over the logs for what the parser doesn't keep, attached to each log pull:
      _absorbed  Light's Fury absorbs on me
      _hits      {ability: [(spell power, base, amount, attack power)]}: non-crit hits on mobs without a listed
                 damage-changing aura (target_effects in constants.yaml: Shield Wall, Judgement of the Crusader from
                 anyone, ...) whose damage is within rounding of the base. `amount` is the damage dealt; `base` is the
                 log's figure before the target's modifiers.
      _target_effects  what the target left out of _hits: listed [(ability, aura names, differs from base)],
                 changed [(ability, damage with partials added back, base, aura names on the mob)], and no_base (hits
                 kept without a base figure, so they couldn't be checked)
      _swings    [(attack power, base)]: plain white hits (no crit, glance or crush), to calibrate the log's attack power
      _taken     [(amount, base, my armor, attacker level, swing time, RF observation, segment start)]:
                 whole mob swings paired with their player armor block for the Improved Righteous Fury check.
                 The RF observation is the last (epoch, active) pair at the swing, or None if no aura event is known.
      _mana_first (mana, max mana, seconds after the start): the first reading of your own state in the pull
    Hits count on hostile NPCs only, as the parser's attempts do.
    Returns attack-power readings near snapshots. The optional weapon_events dictionary receives enchant events."""
    me, names = consts["character"]["guid"], consts["names"]
    margin = consts["export"]["window_margin_s"]
    absorb_name, window = consts["seal_absorb"], consts["export"]["ap_calibration_window_s"]
    rf_spell_id = names["righteous_fury_spell_id"]
    wanted = set(consts.get("abilities") or {}) | {consts.get("shield_spike")}
    resolve = consts.get("kroldok_resolve")
    te_cfg = target_effects_config(consts)
    snap_pts = sorted((s["time"], sum(x for x in as_list(s["stats"].get("UnitAttackPower")) if saved_num(x) is not None))
                      for s in snaps if s.get("complete") and s.get("stats") and s.get("time"))
    snap_t = [t for t, _ in snap_pts]
    by_log = collections.defaultdict(list)
    for lp in matched:
        lp["_absorbed"], lp["_hits"], lp["_swings"], lp["_taken"] = 0, collections.defaultdict(list), [], []
        lp["_target_effects"] = dict(listed=[], changed=[], no_base=0)
        lp.pop("_mana_first", None)
        if resolve:
            lp["_resolve_blocks"] = collections.deque(maxlen=8)
            lp["_resolve"] = collections.Counter()
        by_log[lp["log"]].append(lp)
    offsets = {}
    weapon_buffs = consts.get("weapon_buffs") or {}
    for path in paths:
        base = os.path.basename(path)
        enchant_events = weapon_events.setdefault(base, []) if weapon_events is not None else None
        wins = sorted(by_log.get(base, []), key=lambda p: p["t_start"])
        stats = dict(bad_lines=0, events=collections.Counter(), unexpected_layout=collections.Counter())
        i, sp_now, ap_now, tgt, best, lvl = 0, None, None, TargetAuras(), {}, {}
        rf_observation, segment_start = None, None
        damage_swings, landed_armor = collections.defaultdict(list), collections.defaultdict(list)
        for e in pc.iter_events(path, stats):
            if e.ev == "COMBAT_LOG_VERSION":
                rf_observation = None
                segment_start = e.ts.timestamp()
                if enchant_events is not None:
                    enchant_events.append((segment_start, "log start", None, None))
                lvl.clear()
            elif e.dst == me:
                if (enchant_events is not None and e.ev in {"ENCHANT_APPLIED", "ENCHANT_REMOVED"} and len(e.row) >= 12
                        and e.row[9] in weapon_buffs):
                    item_id = pc.int_or_none(e.row[10])
                    if item_id is not None:
                        enchant_events.append((e.ts.timestamp(), e.ev, item_id, e.row[9]))
                if e.ev == "UNIT_DIED":
                    rf_observation = (e.ts.timestamp(), False)
                elif e.src == me and e.spell_id == rf_spell_id:
                    if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_REMOVED"):
                        rf_observation = (e.ts.timestamp(), e.ev != "SPELL_AURA_REMOVED")
            if e.ev == "ENVIRONMENTAL_DAMAGE":
                continue
            if e.adv and e.adv[pc.A_GUID] == me:
                ap_now, sp_now = saved_num(pc.log_num(e.adv[pc.A_AP])), saved_num(pc.log_num(e.adv[pc.A_SP]))
                t = e.ts.timestamp()
                j = bisect.bisect_left(snap_t, t)
                for k in (j - 1, j):
                    if 0 <= k < len(snap_t) and abs(snap_t[k] - t) <= window and ap_now is not None:
                        if k not in best or abs(snap_t[k] - t) < best[k][0]:
                            best[k] = (abs(snap_t[k] - t), ap_now - snap_pts[k][1])
            elif e.adv and e.adv[pc.A_GUID].startswith(("Creature-", "Vehicle-")) and pc.log_num(e.adv[pc.A_LEVEL]):
                lvl[e.adv[pc.A_GUID]] = pc.log_num(e.adv[pc.A_LEVEL])
            tgt.update(e)
            while i < len(wins) and e.t > wins[i]["t_end"] + margin:
                i += 1
            if i >= len(wins) or e.t < wins[i]["t_start"] - margin:
                continue
            w = wins[i]
            if resolve:
                record_resolve(w, e, me, resolve["spell_id"], resolve["match_s"])
            if e.adv and e.adv[pc.A_GUID] == me and "_mana_first" not in w and e.t >= w["t_start"] \
                    and pc.log_num(e.adv[pc.A_PTYPE]) == 0 and pc.log_num(e.adv[pc.A_POWMAX]):
                w["_mana_first"] = (pc.log_num(e.adv[pc.A_POW]), pc.log_num(e.adv[pc.A_POWMAX]), round(e.t - w["t_start"], 3))
            if e.ev == "SPELL_ABSORBED" and e.dst == me:
                row = e.row        # ..., absorber GUID, name, flags, raid flags, absorb spell id, name, school, amount
                for j in range(9, len(row) - 2):
                    if row[j] == absorb_name and row[j - 5] == me:
                        try:
                            w["_absorbed"] += int(float(row[j + 2]))
                        except ValueError:
                            pass
                        break
            elif e.ev in ("SWING_DAMAGE", "SWING_DAMAGE_LANDED") and e.dst == me and pc.is_hostile_npc(e.src, e.src_flags):
                if not w["t_start"] <= e.t <= w["t_end"]:
                    continue
                key = (segment_start, e.t, e.src, e.dst, tuple(e.sfx))
                if e.ev == "SWING_DAMAGE":
                    d = pc.damage_fields(e.sfx)
                    if d["base"] and d["amount"] > 0 and lvl.get(e.src) and not (
                            d["resisted"] or d["blocked"] or d["absorbed"] or d["crit"] or
                            d["crushing"] or d["glancing"]):
                        damage_swings[key].append((w, d["amount"], d["base"], lvl[e.src],
                                                   e.ts.timestamp(), rf_observation))
                elif e.adv and e.adv[pc.A_GUID] == me:
                    armor = pc.int_or_none(e.adv[pc.A_ARMOR])
                    if armor is not None and armor >= 0:
                        landed_armor[key].append(armor)
            elif e.src != me:
                continue
            elif e.ev in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD") and e.spell_name in wanted \
                    and pc.is_hostile_npc(e.dst, e.dst_flags):
                d = pc.damage_fields(e.sfx)
                if d["crit"] or not d["amount"] or sp_now is None:
                    continue
                listed = listed_target_auras(tgt, e.dst, te_cfg)
                changed = changed_on_target(d, te_cfg)
                if listed:
                    w["_target_effects"]["listed"].append((e.spell_name, tuple(sorted(listed)), bool(changed)))
                    continue
                if changed:
                    full = d["amount"] + (d["resisted"] or 0) + (d["blocked"] or 0) + (d["absorbed"] or 0)
                    w["_target_effects"]["changed"].append((e.spell_name, full, d["base"],
                                                            tuple(sorted(tgt.names(e.dst)))))
                    continue
                if changed is None:
                    w["_target_effects"]["no_base"] += 1
                w["_hits"][e.spell_name].append((sp_now, d["base"] if d["base"] is not None else d["amount"],
                                                 d["amount"], ap_now))
            elif e.ev == "SWING_DAMAGE" and ap_now is not None:
                d = pc.damage_fields(e.sfx)
                if d["base"] and not (d["crit"] or d["glancing"] or d["crushing"]):
                    w["_swings"].append((ap_now, d["base"]))
        for key, swings in damage_swings.items():
            for (w, amount, base_hit, level, stamp, observed), armor in zip(swings, landed_armor.get(key, ())):
                w["_taken"].append((amount, base_hit, armor, level, stamp, observed, key[0]))
        offsets[base] = [x[1] for x in best.values()]
    return offsets


def ap_offsets(matched, snap_offsets, consts):
    """Per log: how far the log's attack power is above the game's (UnitAttackPower, which UnitDamage and the
    snapshots use). From log readings next to a snapshot when there are any, else from white swings: a plain
    swing's pre-armor size averages the weapon's mean damage + attack power / 14 x weapon speed."""
    per_dps, out = consts["conversions"]["AP_PER_DPS"], {}
    for log in sorted({lp["log"] for lp in matched}):
        r = {}
        offs = snap_offsets.get(log) or []
        if offs:
            r["snapshots"] = dict(median=statistics.median(offs), readings=offs)
        vals = []
        for lp in matched:
            w = lp.get("_weapon")
            if lp["log"] != log or not (w and w.get("speed")):
                continue
            vals += [ap - (b - (w["min"] + w["max"]) / 2) * per_dps / w["speed"] for ap, b in lp.get("_swings") or []]
        if len(vals) >= consts["export"]["min_swings_ap"]:
            r["swings"] = dict(offset=round(statistics.mean(vals), 1),
                               se=round(statistics.stdev(vals) / math.sqrt(len(vals)), 1), n=len(vals))
        if "snapshots" in r:
            r["used"], r["from"] = r["snapshots"]["median"], "snapshots"
        elif "swings" in r:
            r["used"], r["from"] = r["swings"]["offset"], "swings"
        else:
            r["used"], r["from"] = None, None
        out[log] = r
    return out


# ---------------------------------------------------------------------------
# Snapshot: talents, spellbook
# ---------------------------------------------------------------------------
def talents(snap):
    """name -> (rank, rank text) for ranked talents."""
    out = {}
    for n in as_list((snap.get("talents") or {}).get("nodes")):
        if isinstance(n, dict) and n.get("rank"):
            out[n.get("name")] = (n.get("rank"), n.get("desc_rank") or n.get("desc") or "")
    return out


def rank_no(rank):
    """The number in a spell rank text such as "Rank 3", or 0."""
    m = re.search(r"(\d+)", rank or "")
    return int(m.group(1)) if m else 0


def spellbook(snap):
    """name -> the highest-rank spellbook record."""
    out = {}
    for sp in as_list((snap.get("spellbook") or {}).get("spells")):
        if not isinstance(sp, dict) or not sp.get("name"):
            continue
        cur = out.get(sp["name"])
        if cur is None or rank_no(sp.get("rank")) > rank_no(cur.get("rank")):
            out[sp["name"]] = sp
    return out


def spell_text(sp):
    """Tooltip text of a spellbook record, or its description."""
    return " ".join(lines_of(sp)) or (sp.get("desc") or "")


def mana_cost(sp):
    """Mana cost of a spellbook record, or 0 when it has none."""
    for c in as_list(sp.get("cost")):
        if isinstance(c, dict) and c.get("name") == "MANA":
            return c.get("cost")
    return 0


def ratings_table(snap, consts):
    """Rating points per 1%: the snapshot's own (rating / bonus) where it has them, else constants.yaml."""
    rp = dict(consts.get("ratings_per_pct") or {})
    src = {k: "constants.yaml" for k in rp}
    for r in as_list((snap.get("stats") or {}).get("ratings")):
        rating, bonus = (saved_num(r.get("rating")), saved_num(r.get("bonus"))) if isinstance(r, dict) else (None, None)
        if rating and bonus:                 # "<secret>" and zero values are left to constants.yaml
            rp[r["name"]] = rating / bonus
            src[r["name"]] = "snapshot"
    return rp, src


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------
# Equip lines -> model stats. Forever prints hit, parry, dodge and block as % lines; where an item has such a
# line it wins over the GetItemStats rating for that stat (no rating conversion needed).
EQUIP_LINES = [
    (re.compile(r"Improves your chance to hit by (\d+(?:\.\d+)?)%"), "Hit (1%)"),
    (re.compile(r"chance to [Pp]arry an attack by (\d+(?:\.\d+)?)%"), "Parry (1%)"),
    (re.compile(r"chance to [Dd]odge an attack by (\d+(?:\.\d+)?)%"), "Dodge (1%)"),
    (re.compile(r"chance to block attacks with a shield by (\d+(?:\.\d+)?)%"), "Block (1%)"),
    (re.compile(r"chance to get a critical strike(?: with all spells and attacks)? by (\d+(?:\.\d+)?)%"), "Crit (1%)"),
    (re.compile(r"(?:attacks|chance) to be dodged or parried by (\d+(?:\.\d+)?)%"), "Expertise (1%)"),
    (re.compile(r"Increased Defense \+(\d+)"), "Defense"),
    (re.compile(r"[Bb]lock [Vv]alue of your shield by (\d+)"), "Block value"),
    (re.compile(r"damage and healing done by magical spells and effects by up to (\d+)"), "Spell power"),
    (re.compile(r"damage done by up to (\d+) for all magical spells"), "Spell power"),
    (re.compile(r"damage done by Holy spells and effects by up to (\d+)"), "Spell power"),
    (re.compile(r"Restores (\d+) mana per 5 sec"), "MP5"),
    (re.compile(r"^(?:Equip|Set): \+(\d+) Attack Power"), "Attack power"),
    (re.compile(r"^Set: \+(\d+) Armor"), "Armor"),
]
ENCHANT_NAMES = {"Stamina": ["Stamina"], "Strength": ["Strength"], "Agility": ["Agility"], "Intellect": ["Intellect"],
                 "Spirit": ["Spirit"], "Armor": ["Armor"], "Defense": ["Defense"], "Block Value": ["Block value"],
                 "Spell Power": ["Spell power"], "Attack Power": ["Attack power"],
                 "All Stats": ["Stamina", "Strength", "Agility", "Intellect", "Spirit"]}
ENCHANT_PAIR = re.compile(r"(" + "|".join(ENCHANT_NAMES) + r") \+(\d+)|\+(\d+) (" + "|".join(ENCHANT_NAMES) + r")")


def enchant_fully_read(text):
    """True when every part of an "Enchanted:" line is a stat ENCHANT_PAIR reads: nothing but "and", commas and
    slashes is left (a movement speed or proc part is not)."""
    rest = ENCHANT_PAIR.sub("", text[len("Enchanted:"):] if text.startswith("Enchanted:") else text)
    return not re.sub(r"\band\b|[,/&\s]", "", rest)


def equip_stats(texts):
    """Model stats from Equip:/Set: lines, and the lines that aren't scored."""
    got, unscored = collections.Counter(), []
    for t in texts:
        hit = False
        for rx, stat in EQUIP_LINES:
            for m in rx.finditer(t):
                got[stat] += float(m.group(1))
                hit = True
        if not hit:
            unscored.append(t)
    return got, unscored


RESIST_LINE = re.compile(r"[+-]\d+ (?:to )?Holy Resistance")   # the other schools are scored (RESISTANCE<n>_NAME)


def item_record(item, consts, rp, level):
    """An item in the model's stat names, with what couldn't be scored."""
    stats, unscored = collections.Counter(), []
    mapping, ignored = consts["item_stats"], set(consts.get("item_stats_ignored") or [])
    for k, v in (item.get("stats") or {}).items():
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        m = mapping.get(k)
        if m is None:
            if k not in ignored:
                unscored.append(f"{k} {v}")
            continue
        if isinstance(m, str):
            stats[m] += v
        else:
            per = rp.get(m["rating"])
            if not per:
                unscored.append(f"{m['stat']} rating {v} (rating conversion unknown)")
                continue
            stats[m["stat"]] += v / per
    lines = [ln for ln in as_list(item.get("tooltip")) if isinstance(ln, dict) and isinstance(ln.get("l"), str)]
    equip_texts = [ln["l"] for ln in lines if ln["l"].startswith("Equip:")]
    from_lines, other = equip_stats(equip_texts)
    other += [ln["l"] for ln in lines if ln["l"].startswith(("Use:", "Chance on hit:"))]   # not permanent stats
    # Holy resistance isn't modelled: its stat token is ignored, so name the tooltip line
    other += [ln["l"] for ln in lines if RESIST_LINE.fullmatch(ln["l"])]
    for stat, v in from_lines.items():
        stats[stat] = v                    # the tooltip's own number wins over the rating conversion
    weapon = None
    for ln in lines:
        m = re.match(r"^(\d+) Block$", ln["l"])
        if m:
            stats["Block value"] += int(m.group(1))
        m = re.match(r"^(\d+) - (\d+) Damage$", ln["l"])
        if m:
            sp = re.match(r"^Speed (\d+(?:\.\d+)?)$", ln.get("r") or "")
            weapon = dict(min=int(m.group(1)), max=int(m.group(2)), speed=float(sp.group(1)) if sp else None)
    enchant, ench_unscored, ench_partial = collections.Counter(), [], []
    for t in (ln["l"] for ln in lines if ln["l"].startswith("Enchanted:")):
        pairs = ENCHANT_PAIR.findall(t)
        if not pairs:
            ench_unscored.append(t)
        elif not enchant_fully_read(t):
            ench_partial.append(t)
        for a, n1, n2, b in pairs:
            for st in ENCHANT_NAMES[a or b]:
                enchant[st] += int(n1 or n2)
    set_name = next((re.sub(r" \(\d+/\d+\)$", "", ln["l"]) for ln in lines
                     if re.search(r" \(\d+/\d+\)$", ln["l"]) and not ln["l"].startswith("(")), None)
    colours = consts["tooltip_colours"]
    active_set, red_rx = {c.lower() for c in colours["active_set"]}, re.compile(colours["red"], re.I)
    set_lines = []
    resolve = consts.get("kroldok_resolve") or {}
    for ln in lines:
        m = re.match(r"^(?:\((\d+)\) )?(Set: .*)$", ln["l"])
        if m:
            st_, _ = equip_stats([m.group(2)])
            set_lines.append(dict(text=ln["l"], active=(ln.get("c") or "").lower() in active_set,
                                  pieces=(int(m.group(1)) if m.group(1) else
                                          (consts.get("set_thresholds") or {}).get(item.get("set_id"), {}).get(m.group(2))),
                                  stats={k: rnd(float(v), 3) for k, v in st_.items()}))
            if item.get("set_id") == resolve.get("set_id") and m.group(2) == resolve.get("tooltip"):
                set_lines[-1]["effect"] = "Krol'dok Resolve healing"
    temp = [dict(name=ln["l"], left=ln["v_left"]) for ln in lines if ln.get("v_left")]   # oils and stones (the addon
                                                                                        # moves their countdown here)
    red = [ln["l"] for ln in lines if red_rx.match(ln.get("c") or "")]
    req = item.get("req_level") or 0
    sub = item.get("subclass")
    if item.get("class") == "Weapon":
        prof = sub in consts["gear"]["weapon_subclasses"]
    elif item.get("class") == "Armor":
        prof = sub in consts["gear"]["armor_subclasses"]
    else:
        prof = False
    why = None
    if not prof:
        why = f"can't use {item.get('class')} / {sub}"
    elif red:
        why = "; ".join(red[:2])
    elif level and req > level:
        why = f"requires level {req}"
    # A slimmed snapshot keeps the item string but not the link; the item string identifies the same variant.
    record = dict(name=item.get("name"), item_id=item.get("item_id"), link=item.get("link") or item.get("item_string"),
                  slot=item.get("slot"),
                  bag=item.get("bag"), bag_slot=item.get("bag_slot"), equip_loc=item.get("equip_loc"),
                  cls=item.get("class"), subclass=sub, req_level=req, item_level=item.get("item_level"),
                  usable=why is None, why_not=why, stats={k: rnd(float(v), 3) for k, v in stats.items() if v},
                  enchant=dict(enchant), **(dict(enchant_partial=ench_partial) if ench_partial else {}),
                  unscored=unscored + other + ench_unscored, set_id=item.get("set_id"),
                  set_name=set_name, set_lines=set_lines, weapon=weapon, temp_enchants=temp)
    if len(lines) > 1:
        record["equip_limit"] = False
    for line in lines:
        restriction = re.fullmatch(r"Unique(?:-Equipped)?(?:: (.+?))?(?: \((\d+)\))?", line["l"], re.I)
        if restriction:
            group, count = restriction.groups()
            record["equip_limit"] = dict(group=group.casefold() if group else None, count=int(count or 1))
            break
    use = (consts.get("use_effects") or {}).get(saved_num(item.get("item_id")))
    if use and (use.get("heal") or use.get("mana")):
        record["use_effect"] = {k: use[k] for k in ("cooldown_s", "heal", "mana") if use.get(k) is not None}
        record["unscored"] = [u for u in record["unscored"] if not u.startswith("Use:")]
    spike_id = consts["gear"].get("mithril_spike_enchant_id")
    enchant_id = saved_num(item.get("enchant_id"))
    if item.get("equip_loc") == "INVTYPE_SHIELD" and enchant_id is not None and spike_id is not None:
        record["mithril_spike"] = enchant_id == spike_id
    return record


def set_bonuses(records):
    """Active set bonuses of the equipped items, counted once per set."""
    out = {}
    for r in records:
        if not r.get("set_id"):
            continue
        s = out.setdefault(r["set_id"], dict(set_id=r["set_id"], name=r.get("set_name"), pieces=0,
                                              active=[], inactive=[], active_lines=[]))
        s["pieces"] += 1
        for ln in r.get("set_lines") or []:
            key = "active" if ln["active"] else "inactive"
            if ln["text"] not in s[key]:
                s[key].append(ln["text"])
                if ln["active"]:
                    s["active_lines"].append(ln)
    for s in out.values():
        st, uns = equip_stats([re.sub(r"^\(\d+\) ", "", line) for line in s["active"]])
        s["stats"] = {k: rnd(float(v), 3) for k, v in st.items()}
        s["unscored"] = uns
    return list(out.values())


def items_section(db, snap, consts, rp):
    """Item records for equipped gear, active set bonuses, bags and bank, with level, bag scan and gear slots."""
    lvl = level_of(snap)
    eq = [item_record(i, consts, rp, lvl) for i in as_list(snap.get("equipped")) if isinstance(i, dict)]
    bags = [item_record(i, consts, rp, lvl) for i in as_list((snap.get("bags") or {}).get("gear")) if isinstance(i, dict)]
    bank_db = db.get("bank") if isinstance(db.get("bank"), dict) else {}
    bank = [item_record(i, consts, rp, lvl) for i in as_list(bank_db.get("gear")) if isinstance(i, dict)]
    return dict(equipped=eq, sets=set_bonuses(eq), bags=bags, bank=bank, bank_date=bank_db.get("date"), level=lvl,
                bags_scanned=(snap.get("bags") or {}).get("scanned"), slots=consts["gear"]["slots"])


def main_hand(snap, consts, rp):
    """Weapon fields of the equipped main-hand item record, or None."""
    for i in as_list(snap.get("equipped")):
        if isinstance(i, dict) and i.get("slot") == consts["inventory_slots"]["main_hand"]:
            return item_record(i, consts, rp, level_of(snap)).get("weapon")
    return None


def weapon_lost(snap, consts):
    """A slimmed snapshot whose main-hand tooltip the text archive didn't give back (restore_slimmed)."""
    if not snap.get("slim"):
        return False
    return not any(isinstance(i, dict) and i.get("slot") == consts["inventory_slots"]["main_hand"] and i.get("tooltip")
                   for i in as_list(snap.get("equipped")))


# ---------------------------------------------------------------------------
# Buffs
# ---------------------------------------------------------------------------
_N = r"(\d+)(?!\d|%|\.\d)"       # a whole number: not a percentage, not the start of a decimal
EFFECT_PATTERNS = [
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Stamina by " + _N, "sta"),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Strength by " + _N, "str"),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Agility by " + _N, "agi"),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Intellect by " + _N, "int"),
    (r"(?:Increases|increasing)(?: (?:their|your|the target's))? Spirit by " + _N, "spi"),
    (r"\bStamina (?:is )?increased by " + _N, "sta"),
    (r"\bStrength (?:is )?increased by " + _N, "str"),
    (r"\bAgility (?:is )?increased by " + _N, "agi"),
    (r"\bIntellect (?:is )?increased by " + _N, "int"),
    (r"\bSpirit (?:is )?increased by " + _N, "spi"),
    (r"\b[Aa]ll (?:attributes|stats) (?:are )?increased by " + _N, "all_stats"),
    (r"\b(?:[Ii]ncreases (?:all )?stats|[Aa]ll stats increased) by (\d+)%", "stat_mult_pct"),
    (r"\b[Aa]rmor (?:is )?increased by " + _N, "armor"),
    (r"\bIncreases (?:the target's |your )?[Aa]rmor by " + _N, "armor"),
    (r"\bRestores (\d+) [Mm]ana every 5 sec", "mp5"),
    (r"\b(\d+) mana regen every 5 seconds", "mp5"),
    (r"\b[Hh]it ?points by " + _N, "hp"),
    (r"(?<![Rr]anged )\b(?:[Mm]elee )?[Aa]ttack [Pp]ower (?:is )?increased by " + _N, "ap"),
    (r"\b[Ss]pell (?:damage|power) (?:is )?increased by (?:up to )?" + _N, "sp"),
    (r"\b[Cc]ritical strike chance with all spells and attacks (?:is )?increased by (\d+(?:\.\d+)?)%", "crit_pct"),
    # Rallying Cry of the Dragonslayer on Forever: "Increases critical chance of all spells and attacks by 10%,
    # increases Attack Power by 140, and increases spell damage and healing by up to 80."
    (r"\b[Ii]ncreases critical (?:strike )?chance (?:of|with) all spells and attacks by (\d+(?:\.\d+)?)%", "crit_pct"),
    (r"\b[Ii]ncreases spell damage and healing by (?:up to )?" + _N, "sp"),
    (r"\b(\d+)% haste", "haste_pct"),
    (r"\ball resistances (?:are )?increased by " + _N, "resist"),
    # one school: resist_fire, resist_shadow, ... ("resist" alone is all of them)
    *((rf"\b{sch} resistance (?:is )?increased by " + _N, "resist_" + sch.lower())
      for sch in ("Shadow", "Fire", "Frost", "Nature", "Arcane")),
    (r"\b[Ii]ncreases (?:the target's |your |their )?(?:melee )?[Aa]ttack [Pp]ower by " + _N, "ap"),
    (r"\b[Rr]anged [Aa]ttack [Pp]ower (?:is )?increased by " + _N, None),
    (r"\bIncreases (?:the target's |your |their )?[Rr]anged [Aa]ttack [Pp]ower by " + _N, None),
    *((rf"\bIncreases {sch} [Rr]esistance by " + _N, "resist_" + sch.lower())
      for sch in ("Shadow", "Fire", "Frost", "Nature", "Arcane")),
    # a paladin aura's own description: "Gives 30 additional Fire resistance to all party members ..."
    *((r"\bGives " + _N + rf" additional {sch} resistance\b", "resist_" + sch.lower())
      for sch in ("Shadow", "Fire", "Frost", "Nature", "Arcane")),
    (r"\bGives " + _N + r" additional armor\b", "armor"),
    (r"\b[Cc]hance for a melee, ranged,? or spell critical(?: strike)? by (\d+(?:\.\d+)?)%", "crit_pct"),
    (r"\b[Cc]hance to hit (?:with all spells and attacks )?by (\d+(?:\.\d+)?)%", "hit_pct"),
]
MANA_TICK = re.compile(r"Gain (\d+) mana every (\d+(?:\.\d+)?) seconds")
STAT_WORDS = {"stamina": "sta", "strength": "str", "agility": "agi", "intellect": "int", "spirit": "spi",
              "armor": "armor", "all attributes": "all_stats", "all stats": "all_stats", "all resistances": "resist"}
_STAT = r"(?:" + "|".join(STAT_WORDS) + r")"
_STAT_LIST = rf"({_STAT}(?:(?:,? and |, )" + _STAT + r")+)"
# "Stamina and Spirit increased by 12", "Strength, Agility and Stamina are increased by 5",
# "Increases Stamina and Spirit by 12"
MULTI_STAT = (
    re.compile(r"\bIncreases (?:your |their |the target's )?" + _STAT_LIST + r" by " + _N, re.I),
    re.compile(r"\b" + _STAT_LIST + r" (?:are |is )?increased by " + _N, re.I),
)
# the tail of "Increases Stamina by 12 and Spirit by 12", "Increases armor by 285, all attributes by 8 and ..."
AND_STAT = re.compile(r"(?:,? and |, )(?:(?:their|your) )?(" + _STAT + r") by " + _N, re.I)
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
DURATION = re.compile(r"\d+(?:\.\d+)? ?(?:sec|min|hour|hr|day)", re.I)


def parse_effects(text, spans=None):
    """Stat effects named in a buff's text. Collect spans for understood effects when requested."""
    eff = {}
    text = text or ""
    conflicts, ends = set(), set()
    candidates = []

    def take(m, key, v):
        if spans is not None:
            candidates.append((key, m.span()))
        if key in conflicts:
            return
        if key is not None:
            if key in eff and eff[key] != v:
                conflicts.add(key)
                del eff[key]
                return
            eff[key] = v
        ends.add(m.end())

    for m in MANA_TICK.finditer(text):
        if float(m.group(2)) > 0:
            take(m, "mana_per_s", int(m.group(1)) / float(m.group(2)))
    for pat in MULTI_STAT:
        for m in pat.finditer(text):
            for w in re.split(r",? and |, ", m.group(1).lower()):
                take(m, STAT_WORDS[w], int(m.group(2)))
    for pat, key in EFFECT_PATTERNS:
        for m in re.finditer(pat, text):
            v = float(m.group(1))
            take(m, key, int(v) if v.is_integer() else v)
    for m in AND_STAT.finditer(text):
        if m.start() in ends:
            take(m, STAT_WORDS[m.group(1).lower()], int(m.group(2)))
    if "stat_mult_pct" in eff:
        eff["stat_mult"] = round(1 + eff.pop("stat_mult_pct") / 100, 4)
    if spans is not None:
        spans.extend(span for key, span in candidates if key not in conflicts)
    return eff


def unread_numbers(text):
    """Numbers in a buff's text that no pattern read (durations aside): a text the export only half understands."""
    spans = []
    parse_effects(text, spans)
    out = []
    for m in NUMBER.finditer(text or ""):
        if any(a <= m.start() and m.end() <= b for a, b in spans) or DURATION.match(text, m.start()):
            continue
        out.append(m.group(0))
    return out


def camp_parts(text):
    """'Name: effect' parts of the Camp Benefits tooltip."""
    parts = []
    for seg in re.split(r"(?:\\r\\n|\r\n|\n|\\n)+", text or ""):
        seg = seg.strip()
        m = re.match(r"^([A-Z][A-Za-z' ]+): (.+)$", seg)
        if m:
            parts.append((m.group(1).strip(), m.group(2)))
    return parts


def aura_text(aura, buff_info):
    """Description of an aura from its tooltip or buff_info, without spell ID and time-left lines."""
    info = buff_info.get(aura.get("spell_id")) or buff_info.get(str(aura.get("spell_id"))) or {}
    lines = lines_of(aura)[1:] or lines_of(info)[1:]
    lines = [ln for ln in lines if not re.match(r"^(Spell ID: \d+|.*remaining$)", ln)]
    return " ".join(lines) or aura.get("desc") or info.get("desc") or ""


class UnknownBuffs(Stop):
    """Stop that lists active buffs missing from the buff table or whose text the export can't fully read."""
    def __init__(self, items, known=()):
        self.items, self.known = items, list(known)        # the snapshot's other auras, classified
        rows = []
        for u in items:
            what = f"spell {u['spell_id']}" if u.get("spell_id") is not None else "weapon enchant"
            rows.append(f"  - {what} {u['name']}{(' ' + u['rank']) if u.get('rank') else ''}"
                        f" (from {u.get('source')}): {u['why']}\n      text: {u['text'][:200]!r}\n"
                        f"      the text reads as: {u['parsed'] or 'nothing'}")
        super().__init__("active buffs that aren't in constants.yaml's buff table (buffs:, or weapon_buffs: for "
                         "oils and stones), or whose text the export can't fully read; add them (kind and effects) "
                         "and rerun:\n" + "\n".join(rows))


def classify_auras(snap, consts, buff_info):
    """Every helpful aura on the snapshot with its kind and effects; raises UnknownBuffs listing unknown ones."""
    table = consts.get("buffs") or {}
    by_name = {}
    for kind, names in (consts.get("buffs_by_name") or {}).items():
        for n in names:
            by_name[n] = kind
    camp_tab = consts.get("camp") or {}
    known, unknown = [], []
    for a in as_list(snap.get("auras")):
        if not isinstance(a, dict) or (a.get("filter") or "HELPFUL") != "HELPFUL":
            continue
        sid, name = a.get("spell_id"), a.get("name")
        text = aura_text(a, buff_info)
        ent = table.get(sid)
        if ent is None and name in by_name:
            kind = by_name[name]
            notes = []
            eff, vs = {}, None
            if kind == "self" and a.get("mine") and name.endswith(" Aura"):
                # your own aura stays in the character; its stats are recorded so the aura values can take it off
                eff = parse_effects(text)
                vs = "tooltip" if eff else None
            elif kind == "self" and not a.get("mine"):
                # another paladin's aura (Devotion, Retribution, ...): taken off with whatever stats its text names
                kind, eff = "group", parse_effects(text)
                vs = "tooltip" if eff else None
                notes.append(f"cast by {a.get('source') or 'someone else'}, not you")
                left = unread_numbers(text)
                if left:
                    notes.append(f"numbers {left} in its text aren't stats the model uses")
            known.append(dict(spell_id=sid, name=name, rank=a.get("rank"), kind=kind, mine=a.get("mine"),
                              source=a.get("source"), effects=eff, value_source=vs, notes=notes, parts=[]))
            continue
        if ent is None:
            same = [k for k, e in table.items() if e.get("name") == name]
            unknown.append(dict(spell_id=sid, name=name, rank=a.get("rank"), source=a.get("source"), text=text,
                                parsed=parse_effects(text),
                                why=(f"this rank isn't in the table (have spell IDs {same})" if same else "not in the table")))
            continue
        kind = ent.get("kind")
        if kind == "class_buff":
            kind = "self" if a.get("mine") else "group"
        rec = dict(spell_id=sid, name=name, rank=a.get("rank"), kind=kind, mine=a.get("mine"), source=a.get("source"),
                   effects={}, value_source="constants.yaml", notes=[], parts=[])
        eff = ent.get("effects")
        if eff == "camp":
            tot = collections.Counter()
            parts = camp_parts(text)
            for part, ptxt in parts:
                if part.lower().startswith("gained the following"):
                    continue
                want = camp_tab.get(part)
                got = parse_effects(ptxt)
                if want is None:
                    unknown.append(dict(spell_id=sid, name=f"{name}: {part}", rank=None, source=a.get("source"),
                                        text=ptxt, parsed=got, why="camp part not in constants.yaml camp:"))
                    continue
                missing = [k for k in want if k not in got]
                extra = [k for k in got if k not in want]
                left = unread_numbers(ptxt)
                if missing or extra or left:
                    why = "; ".join(x for x in (f"couldn't read {missing} from the text" if missing else "",
                                                f"the text also names {extra}, which camp: doesn't list" if extra else "",
                                                f"numbers {left} in the text weren't read" if left else "") if x)
                    unknown.append(dict(spell_id=sid, name=f"{name}: {part}", rank=None, source=a.get("source"),
                                        text=ptxt, parsed=got, why=why))
                    continue
                for k in want:
                    if k == "stat_mult":
                        tot[k] = tot.get(k, 1.0) * got[k] if k in tot else got[k]
                    else:
                        tot[k] += got[k]
                rec["parts"].append(dict(name=part, effects={k: got[k] for k in want}))
            if not rec["parts"]:
                unknown.append(dict(spell_id=sid, name=name, rank=None, source=a.get("source"), text=text,
                                    parsed={}, why="Camp Benefits without readable parts"))
            rec["effects"], rec["value_source"] = dict(tot), "tooltip"
        elif eff == "tooltip":
            got, left = parse_effects(text), unread_numbers(text)
            if not got or left:
                why = ("its values are read from the tooltip, and it has none the export can read" if not got else
                       f"its values are read from the tooltip, and the numbers {left} in it weren't read")
                unknown.append(dict(spell_id=sid, name=name, rank=a.get("rank"), source=a.get("source"), text=text,
                                    parsed=got, why=why))
                continue
            rec["effects"], rec["value_source"] = got, "tooltip"
        else:
            eff = dict(eff or {})
            got = parse_effects(text)
            used = False
            for k in list(eff):
                if k in got:
                    if abs(got[k] - eff[k]) > 1e-9:
                        rec["notes"].append(f"tooltip {k} {got[k]} differs from the table's {eff[k]}: using the tooltip")
                    eff[k] = got[k]
                    used = True
            if used:
                rec["value_source"] = "tooltip"
            rec["effects"] = eff
        if ent.get("per_stack"):
            stacks = a.get("stacks") if isinstance(a.get("stacks"), (int, float)) and a.get("stacks") > 0 else 1
            rec["effects"] = {k: v * stacks for k, v in rec["effects"].items()}
            rec["notes"].append(f"{stacks:g} stack{'s' if stacks != 1 else ''}")
        known.append(rec)
    # Oils and stones on the weapons: the tooltip line names them; their values come from constants.yaml.
    wtab = consts.get("weapon_buffs") or {}
    for it in as_list(snap.get("equipped")):
        if not isinstance(it, dict):
            continue
        for ln in as_list(it.get("tooltip")):
            if not (isinstance(ln, dict) and ln.get("v_left") and isinstance(ln.get("l"), str)):
                continue
            ent, where = wtab.get(ln["l"]), f"{it.get('name')} (slot {it.get('slot')})"
            if ent is None:
                unknown.append(dict(spell_id=None, name=ln["l"], rank=None, source=where, text=f"{ln['l']} {ln['v_left']}",
                                    parsed={}, why="an oil or stone on the weapon that isn't in constants.yaml's weapon_buffs"))
                continue
            known.append(dict(spell_id=None, name=ln["l"], rank=None, kind=ent.get("kind", "consumable"), mine=True,
                              source=where, effects=dict(ent.get("effects") or {}), value_source="constants.yaml",
                              notes=[f"{ln['v_left']} left"] + ([ent["note"]] if ent.get("note") else []), parts=[]))
    if unknown:
        raise UnknownBuffs(unknown, known)
    return known


def buff_sum(auras, key):
    return sum(b["effects"].get(key, 0) for b in auras)


def stat_mult(auras):
    """Product of the stat_mult effects of auras."""
    m = 1.0
    for b in auras:
        m *= b["effects"].get("stat_mult", 1.0)
    return m


# ---------------------------------------------------------------------------
# Conversion factors measured across snapshots
# ---------------------------------------------------------------------------
def slope_fit(points):
    """Least-squares slope and intercept of (x, y) points; se None unless there are more than two distinct x."""
    xs = sorted({p[0] for p in points})
    if len(xs) < 2:
        return None
    n = len(points)
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    b = sum((p[0] - mx) * (p[1] - my) for p in points) / sxx
    a = my - b * mx
    se = None
    if len(xs) > 2:
        sse = sum((p[1] - a - b * p[0]) ** 2 for p in points)
        se = math.sqrt(sse / (n - 2) / sxx)
    return b, a, se, len(xs)


CONVERSION_LABELS = {"HP_PER_STA": ("Stamina", "health"), "MANA_PER_INT": ("Intellect", "mana"),
                     "AGI_PER_CRIT": ("Agility", "melee crit"), "AGI_PER_DODGE": ("Agility", "dodge"),
                     "INT_PER_SPELL_CRIT": ("Intellect", "Holy spell crit"), "AP_PER_STR": ("Strength", "attack power")}


def change_fit(points):
    """Slope of y on x from the changes between consecutive points (x, y, snapshot id), oldest first. A change in y
    with x unchanged is a step from something the snapshots don't record (a skill-up, an aura that wasn't read). So is
    a return to an x seen since the last step with a different y: the step is somewhere between the two points. The
    changes from the first point of a step to its last, and the changes on either side of them, are left out. A step
    that comes with a change in x and is never followed by a return to an earlier x can't be seen. Returns slope, se
    (None unless more than two distinct x and two changes), the distinct x and the points used, the number of changes
    in x, and the steps as (point, point)."""
    steps, moves, near, last_at = [], [], set(), {}
    for i, (x, y, _) in enumerate(points):
        k = last_at.get(x)                   # the last point at this x since the last step
        if k is not None and abs(y - points[k][1]) > 1e-6 * max(1.0, abs(points[k][1])):
            steps.append((k, i))
            near.update(range(k, i + 1))
            last_at = {}
        last_at[x] = i
        if i and x != points[i - 1][0]:
            moves.append(i - 1)
    used = [i for i in moves if i not in near and i + 1 not in near]
    out = dict(slope=None, se=None, nx=0, n=0, changes=len(moves), steps=[(points[k], points[j]) for k, j in steps])
    if not used:
        return out
    d = [(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]) for i in used]
    sxx = sum(dx * dx for dx, _ in d)
    b = sum(dx * dy for dx, dy in d) / sxx
    idx = {j for i in used for j in (i, i + 1)}
    xs = {points[j][0] for j in idx}
    if len(xs) > 2 and len(d) > 1:
        out["se"] = math.sqrt(sum((dy - b * dx) ** 2 for dx, dy in d) / (len(d) - 1) / sxx)
    out.update(slope=b, nx=len(xs), n=len(idx))
    return out


def measure_conversions(snaps, snap, consts, buff_info):
    """Conversion factors from snapshots at the snapshot's level with the same talents. Each slope comes from the
    changes between consecutive snapshots (change_fit), so a step in something the snapshots don't record, such as a
    skill-up, doesn't enter it. The Spirit regeneration fit, which needs its intercept, takes one point per state.
    A conversion whose changes are all in or next to steps gets the constants.yaml value, with a note naming them.
    A snapshot with an unknown buff can't be cleared of it and is left out; so is one that lists no aura while its
    stats show buffs (unread_aura_evidence). The notes name both."""
    lvl, tk = level_of(snap), talent_key(snap)
    series, seen = [], set()
    for s in snaps:
        if not (s.get("complete") and s.get("stats") and level_of(s) == lvl and talent_key(s) == tk):
            continue
        k = s.get("hash") or s.get("id")
        series.append((s, k not in seen))     # every snapshot in order for the changes; one per state for the pooled fit
        seen.add(k)
    pts, unread, unknown = collections.defaultdict(list), collections.defaultdict(list), []
    dpp = consts["conversions"]["DEFENSE_PER_PCT"]
    for s, new_state in series:
        st = s["stats"]
        try:
            auras = classify_auras(s, consts, buff_info)
        except UnknownBuffs:
            unknown.append(s.get("id"))   # a snapshot with an unknown buff can't be corrected for it
            continue
        sink = pts                    # nor can one whose buffs weren't read: its points only go into the notes
        if not helpful_auras(s):
            weapon = None if weapon_lost(s, consts) else main_hand(s, consts, ratings_table(s, consts)[0])
            if unread_aura_evidence(s, snaps, consts, buff_info, weapon):
                sink = unread
        stat = {n: unit_stat(st, i) for i, n in enumerate(STAT_NAMES)}
        hp, mana = saved_num(st.get("UnitHealthMax")), saved_num(st.get("UnitPowerMax"))
        ds = as_list(st.get("UnitDefenseSkill"))
        defense = sum(ds[:2]) if ds else None
        crit_buff = buff_sum(auras, "crit_pct")
        sid = s.get("id")
        if hp is not None and stat["sta"] is not None:
            sink["HP_PER_STA"].append((stat["sta"], hp - buff_sum(auras, "hp"), sid))
        if mana is not None and stat["int"] is not None:
            sink["MANA_PER_INT"].append((stat["int"], mana - buff_sum(auras, "mana"), sid))
        crit = saved_num(st.get("GetCritChance"))
        if crit is not None and stat["agi"] is not None:
            sink["AGI_PER_CRIT"].append((stat["agi"], crit - crit_buff, sid))
        dodge = saved_num(st.get("GetDodgeChance"))
        if dodge is not None and defense is not None and stat["agi"] is not None:
            base_def = consts["conversions"]["DEFENSE_PER_LEVEL"] * lvl
            from_agi = dodge - buff_sum(auras, "dodge_pct") - (defense - base_def) / dpp
            sink["AGI_PER_DODGE"].append((stat["agi"], from_agi, sid))
        sc = saved_num(lua_array_value(st.get("GetSpellCritChance"), 2))
        if sc is not None and stat["int"] is not None:
            sink["INT_PER_SPELL_CRIT"].append((stat["int"], sc - crit_buff, sid))
        reg = as_list(st.get("GetManaRegen"))
        if (new_state and len(reg) > 1 and saved_num(reg[0]) is not None and saved_num(reg[1]) is not None
                and stat["spi"] is not None):
            sink["SPI_REGEN"].append((stat["spi"], reg[0] - reg[1], sid))     # not-casting minus casting = Spirit regen
        ap = [x for x in as_list(st.get("UnitAttackPower")) if saved_num(x) is not None]
        if ap and stat["str"] is not None:
            sink["AP_PER_STR"].append((stat["str"], sum(ap) - buff_sum(auras, "ap"), sid))

    def left_out(key):
        parts, ids = [], sorted({q[2] for q in unread.get(key, [])})
        if ids:
            parts.append(", ".join(f"#{i}" for i in ids)
                         + (" is left out: it lists no aura while its" if len(ids) == 1 else
                            " are left out: they list no aura while their") + " stats show buffs")
        if unknown:
            parts.append(", ".join(f"#{i}" for i in unknown)
                         + (" is left out: it lists a buff" if len(unknown) == 1 else " are left out: they list buffs")
                         + " that constants.yaml doesn't have")
        return "; ".join(parts)

    out = {}
    for key in list(pts) + [k for k in unread if k not in pts]:
        p, lo = pts.get(key, []), left_out(key)
        if key == "SPI_REGEN":
            f = slope_fit(p) if p else None
            if f:
                b, a, se, nx = f
                src = f"snapshots:n={len(p)}"
                out["SPI_REGEN"] = V(rnd(b, 4), src, n=nx, se=rnd(se, 4), note=f"level {lvl}: mana per second per "
                                     "Spirit outside the five-second rule (GetManaRegen)" + (f"; {lo}" if lo else ""))
                out["REGEN_BASE"] = V(rnd(a, 3), src, n=nx, note=f"level {lvl}: the same fit's intercept, mana per "
                                                                  "second" + (f"; {lo}" if lo else ""))
            elif lo:
                why = f"not measured from the snapshots at level {lvl} (it needs two with different values); {lo}"
                for k in ("SPI_REGEN", "REGEN_BASE"):
                    out[k] = V(consts["conversions"][k], "constants.yaml", note=why)
            continue
        f = change_fit(p)
        b, se, nx = f["slope"], f["se"], f["nx"]
        xl, yl = CONVERSION_LABELS[key]
        steps = step_text(f["steps"], p, xl, yl)
        spans = "that span" if len(f["steps"]) == 1 else "those spans"
        if b is None:
            if f["changes"]:               # every change in the stat is in or next to a step
                note = (f"not measured from the snapshots at level {lvl}: {steps}, and every change between "
                        f"consecutive snapshots is in or next to {spans}")
            else:
                note = f"not measured from the snapshots at level {lvl} (it needs two with different values)"
                if steps:
                    note += f"; {steps}"
            if lo:
                note += f"; {lo}"
            if f["changes"] or steps or lo:
                out[key] = V(consts["conversions"][key], "constants.yaml", note=note)
            continue
        src = f"snapshots:n={f['n']}"
        note = f"level {lvl}: {nx} distinct values, from the changes between consecutive snapshots"
        if steps:
            note += f"; {steps}, so the changes in and next to {spans} are left out"
        if lo:
            note += f"; {lo}"
        if key in ("HP_PER_STA", "MANA_PER_INT", "AP_PER_STR"):
            out[key] = V(rnd(b, 3), src, n=nx, se=rnd(se, 4), note=note)
        elif b > 0:
            out[key] = V(rnd(1.0 / b, 3), src, n=nx, se=rnd(se / b / b, 3) if se else None, note=note)
    return out


def step_text(steps, points, xl, yl):
    """change_fit's steps as note text: a change between consecutive snapshots at the same stat value, or a return to
    a value seen before with a different result."""
    pos = {q[2]: i for i, q in enumerate(points)}
    same = [(a, c) for a, c in steps if pos[c[2]] == pos[a[2]] + 1]
    parts = [f"{yl} changed with {xl} unchanged between "
             + ", ".join(f"#{a[2]} and #{c[2]} ({c[1] - a[1]:+.4g})" for a, c in same)] if same else []
    parts += [f"{yl} at #{c[2]} is {c[1] - a[1]:+.4g} from #{a[2]}'s at the same {xl}"
              for a, c in steps if pos[c[2]] != pos[a[2]] + 1]
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# Tooltip damage values (Forever's tooltips include spell power)
# ---------------------------------------------------------------------------
def tooltip_value(rec, tip):
    """(value, rounding sd, other part) from a spell's tooltip, or None."""
    m = re.search(tip["pattern"], spell_text(rec), re.S)
    if not m:
        return None
    nums = [int(x) for x in m.groups()]
    d = tip.get("divisor", 1)
    if tip.get("combine") == "mean":
        v, sd = sum(nums) / len(nums), math.sqrt(len(nums) / 12) / len(nums)
    else:
        v, sd = sum(nums), math.sqrt(len(nums) / 12)
    other = nums[tip["other_part"]] / d if "other_part" in tip else None
    return v / d, sd / d, other


def tooltip_series(snaps, snap, consts):
    """Per ability: the tooltip damage at each level, talent set and spell power seen with the current rank; the spell
    power coefficient as the slope within a level and talent set (the base can rise with level); and the damage at
    0 spell power by level."""
    out = {}
    book_now, lvl_now, tal_now = spellbook(snap), level_of(snap), talent_key(snap)
    for name, keys in (consts.get("abilities") or {}).items():
        tip = keys.get("tooltip")
        cur = book_now.get(tip["spell"]) if tip else None
        tv_now = tooltip_value(cur, tip) if cur else None
        if not tv_now:
            continue
        groups = collections.defaultdict(lambda: collections.defaultdict(set))   # (level, talents) -> sp -> values
        for s in snaps:
            if not (s.get("complete") and s.get("stats")):
                continue
            rec = spellbook(s).get(tip["spell"])
            if not rec or rec.get("rank") != cur.get("rank"):
                continue
            tv, sp = tooltip_value(rec, tip), holy_sp(s)
            if tv is not None and sp is not None:
                groups[(level_of(s), talent_key(s))][sp].add(round(tv[0], 4))
        e = dict(spell=tip["spell"], rank=cur.get("rank"), value_now=tv_now[0], sp_now=holy_sp(snap), level_now=lvl_now,
                 other_tick=tv_now[2], rounding_sd=round(tv_now[1], 4),
                 points=[dict(level=g[0], talents_as_now=g[1] == tal_now, sp=sp, values=sorted(v))
                         for g, d in sorted(groups.items(), key=lambda kv: kv[0][0] or 0) for sp, v in sorted(d.items())])
        if any(len(v) > 1 for d in groups.values() for v in d.values()):
            e["note"] = "tooltips disagree at the same level, talents and spell power"
            out[name] = e
            continue
        sxx = sxy = 0.0
        used, n_sp = [], 0
        for g, d in groups.items():
            if len(d) < 2:
                continue
            xs = sorted(d)
            ys = [next(iter(d[x])) for x in xs]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            sxx += sum((x - mx) ** 2 for x in xs)
            sxy += sum((x - mx) * (y - my) for x, y in zip(xs, ys))
            used.append((g, xs, ys, mx, my))
            n_sp += len(xs)
        if sxx > 0:
            b = sxy / sxx
            se = tv_now[1] / math.sqrt(sxx)               # from the tooltips' rounding
            dof = n_sp - len(used) - 1
            if dof > 0:
                rss = sum((y - my - b * (x - mx)) ** 2 for g, xs, ys, mx, my in used for x, y in zip(xs, ys))
                se = max(se, math.sqrt(rss / dof / sxx))
            by_level = collections.defaultdict(list)
            for (lvl, _), d in groups.items():
                by_level[lvl] += [next(iter(v)) - b * x for x, v in d.items()]
            b0 = {lvl: sum(v) / len(v) for lvl, v in by_level.items()}
            lv_used = sorted({g[0] for g, *_ in used}, key=lambda x: x or 0)
            e.update(coef=b, coef_se=se, n_sp=n_sp, base0=b0.get(lvl_now), base0_by_level=dict(sorted(b0.items())),
                     scope=("level " if len(lv_used) == 1 else "levels ") + ", ".join(str(x) for x in lv_used)
                     + (" (each talent set apart)" if len(used) > len(lv_used) else ""))
        else:
            e["scope"] = "no level and talent set has two spell powers"
        out[name] = e
    return out


def tooltip_level_shift(tip, pull_level):
    """How much the tooltip's damage at 0 spell power rises from the pulls' level to the snapshot's, or None."""
    b0 = (tip or {}).get("base0_by_level") or {}
    now = (tip or {}).get("level_now")
    if pull_level is None or now is None or pull_level == now or pull_level not in b0 or now not in b0:
        return None
    return b0[now] - b0[pull_level]


# ---------------------------------------------------------------------------
# CHAR
# ---------------------------------------------------------------------------
RES_SCHOOLS = ("FIRE", "NATURE", "FROST", "SHADOW", "ARCANE")   # UnitResistance order, schools 2-6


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


def snapshot_resistances(snap):
    """{school: total resistance} from a snapshot's UnitResistance rows (schools 2-6), where readable."""
    st = snap.get("stats") or {}
    out = {}
    for i, sch in enumerate(RES_SCHOOLS, start=3):
        r = saved_num(lua_array_value(lua_array_value(st.get("UnitResistance"), i), 2))
        if r is not None:
            out[sch] = r
    return out


def resistances_in_pulls(snaps, in_effect):
    """Pull-weighted mean resistance per school over the snapshots in effect at the pulls: the resistance the
    logged magic damage already passed."""
    by_id = {s.get("id"): s for s in snaps}
    sums, weights = {}, {}
    for sid, k in in_effect.items():
        for sch, r in snapshot_resistances(by_id.get(sid) or {}).items():
            sums[sch] = sums.get(sch, 0) + r * k
            weights[sch] = weights.get(sch, 0) + k
    return {sch: sums[sch] / weights[sch] for sch in sums}


def char_recorded(snap, auras):
    """CHAR values as recorded in a snapshot's stats, buffs included. MP5 adds the camp's Mana Well."""
    st, h = snap.get("stats") or {}, snap.get("header") or {}
    c = {}
    S = "snapshot"
    c["LEVEL"] = V(h.get("level"), S)
    c["HP"] = V(saved_num(st.get("UnitHealthMax")), S)
    c["ARMOR"] = V(saved_num(lua_array_value(st.get("UnitArmor"), 2)), S)
    ds = as_list(st.get("UnitDefenseSkill"))
    c["DEF"] = V(sum(ds[:2]) if ds else None, S, note="base skill + modifier")
    ap = [x for x in as_list(st.get("UnitAttackPower")) if saved_num(x) is not None]
    c["AP"] = V(sum(ap) if ap else None, S)
    c["SP"] = V(holy_sp(snap), S, note="Holy spell damage bonus")
    c["DODGE"] = V(rnd(saved_num(st.get("GetDodgeChance"))), S)
    c["PARRY"] = V(rnd(saved_num(st.get("GetParryChance"))), S)
    c["BLOCK"] = V(rnd(saved_num(st.get("GetBlockChance"))), S)
    c["STR"] = V(unit_stat(st, 0), S)
    hit = saved_num(st.get("GetHitModifier")) or 0
    hr = [r.get("bonus") for r in as_list(st.get("ratings")) if isinstance(r, dict) and r.get("name") == "CR_HIT_MELEE"]
    if hr and hr[0] is not None and saved_num(hr[0]) is None:
        c["HIT"] = V(None, S, note=f"GetHitModifier {hit} + hit from items, which the addon recorded as {hr[0]!r}")
    else:
        item_hit = (hr[0] or 0) if hr else 0
        c["HIT"] = V(rnd(hit + item_hit), S, note=f"GetHitModifier {hit} + hit from items {item_hit}%")
    c["CRIT"] = V(rnd(saved_num(st.get("GetCritChance"))), S)
    c["HOLY_CRIT"] = V(rnd(saved_num(lua_array_value(st.get("GetSpellCritChance"), 2))), S,
                       note="Holy school critical strike chance, including Intellect and active buffs")
    ep = as_list(st.get("GetExpertisePercent"))
    c["EXP"] = V(rnd(saved_num(ep[0])) if ep and saved_num(ep[0]) is not None else 0.0, S)
    dmg = as_list(st.get("UnitDamage"))
    c["W_MIN"] = V(rnd(dmg[0], 2) if dmg else None, S, note="UnitDamage: weapon damage with attack power")
    c["W_MAX"] = V(rnd(dmg[1], 2) if len(dmg) > 1 else None, S)
    spd = st.get("UnitAttackSpeed")
    spd = as_list(spd)[0] if isinstance(spd, (list, dict)) else spd
    c["SPEED"] = V(rnd(saved_num(spd), 3), S, note="UnitAttackSpeed, with any haste")
    c["INT"] = V(unit_stat(st, 3), S)
    for i, sch in enumerate(RES_SCHOOLS, start=3):     # UnitResistance schools 2-6, one-based rows 3-7: total
        c["RES_" + sch] = V(saved_num(lua_array_value(lua_array_value(st.get("UnitResistance"), i), 2)), S,
                            note=f"UnitResistance {sch.lower()} total, buffs included")
    c["SPI"] = V(unit_stat(st, 4), S)
    c["MANA"] = V(saved_num(st.get("UnitPowerMax")), S)
    reg = as_list(st.get("GetManaRegen"))
    stat_mp5 = round(5 * reg[1], 1) if len(reg) > 1 and saved_num(reg[1]) is not None else 0
    periodic = sum(b["effects"].get("mp5", 0) for b in auras if b["kind"] == "camp")
    c["MP5"] = V(stat_mp5 + periodic, S, note=f"{stat_mp5} from items and auras (GetManaRegen while casting x 5)"
                                               + (f" + {periodic} from the camp's Mana Well" if periodic else ""))
    return c


# Buffs the buff-independent CHAR takes off. "proc" is a gear effect whose average the model already adds (a set
# bonus in set_thresholds), so the stacks up when the snapshot was taken would count twice.
REMOVED_KINDS = frozenset(("group", "camp", "world", "consumable", "proc"))


def helpful_auras(snap):
    """A snapshot's auras with filter HELPFUL, the default when none is saved."""
    return [a for a in as_list(snap.get("auras")) if isinstance(a, dict) and (a.get("filter") or "HELPFUL") == "HELPFUL"]


def weapon_buff_names(snap):
    """Oils and stones named on the snapshot's equipped items' tooltips (the lines with a time left)."""
    return {ln["l"] for it in as_list(snap.get("equipped")) if isinstance(it, dict)
            for ln in as_list(it.get("tooltip"))
            if isinstance(ln, dict) and ln.get("v_left") and isinstance(ln.get("l"), str)}


def shows_in_stats(buff):
    """Whether a classified buff changes a stat char_recorded compares: not resistances or periodic mana, and not a
    camp's mana per 5 seconds, which GetManaRegen leaves out."""
    keys = {k for k in buff["effects"] if not k.startswith("resist")} - {"mana_per_s"}
    if buff["kind"] == "camp":
        keys.discard("mp5")
    return bool(keys)


def unread_aura_evidence(snap, snaps, consts, buff_info, weapon):
    """Why a snapshot that lists no helpful aura probably had buffs it didn't read, or []. The addon keeps only the
    auras it could read and records no failure, so an empty list can mean either. Evidence: an attack speed faster than
    the main-hand weapon's, or another complete snapshot at the same level that recorded the same stats while listing
    buffs, your own included, that change them. An oil or stone that the snapshot's own weapon carries doesn't count."""
    if helpful_auras(snap):
        return []
    why = []
    mine = {k: v["value"] for k, v in char_recorded(snap, []).items()}
    speed, w_speed = mine.get("SPEED"), (weapon or {}).get("speed")
    if speed and w_speed and w_speed - speed > consts["export"]["speed_check_s"]:
        why.append(f"its attack speed {speed:g} s is faster than the main-hand weapon's {w_speed:g} s")
    carried = weapon_buff_names(snap)
    for other in sorted(snaps, key=lambda o: abs((o.get("time") or 0) - (snap.get("time") or 0))):
        if other is snap or not other.get("complete") or not other.get("stats") or level_of(other) != level_of(snap):
            continue
        try:
            listed = classify_auras(other, consts, buff_info)
        except UnknownBuffs as e:
            listed = e.known                 # its known buffs still change its stats
        changing = sorted({b["name"] for b in listed if shows_in_stats(b)
                           and not (b["spell_id"] is None and b["name"] in carried)})
        if changing and {k: v["value"] for k, v in char_recorded(other, []).items()} == mine:
            why.append(f"its recorded stats are the same as snapshot #{other['id']}'s, which listed {', '.join(changing)}")
            break
    return why


def buff_independent(rec, auras, consts, conv, items, weapon):
    """CHAR with group, camp, world and consumable buffs taken off (your own buffs kept)."""
    removed = [b for b in auras if b["kind"] in REMOVED_KINDS]
    kept = [b for b in auras if b["kind"] not in REMOVED_KINDS]
    if any("stat_mult" in b["effects"] and b["name"] == "Blessing of Kings" for b in removed):
        raise Stop("Blessing of Kings from another paladin is active; the buff-independent character keeps only your "
                   "own Kings. Take a snapshot with your own Kings (or none) and rerun.")
    c = {k: dict(v) for k, v in rec.items()}
    val = {k: v["value"] for k, v in rec.items()}
    m_now, m_kept = stat_mult(auras), stat_mult(kept)

    def g(key):
        x = conv.get(key)
        return x["value"] if isinstance(x, dict) and x.get("value") else consts["conversions"][key]

    def flat(key):
        return sum(b["effects"].get(key, 0) for b in removed)

    # effective stat now = (base + all buff points) x m_now; without the removed buffs: (base + kept points) x m_kept
    st = {}
    for i, n in enumerate(STAT_NAMES):
        pts = flat(n) + flat("all_stats")
        st[n] = pts
    d = {}
    us = {"str": val["STR"], "int": val["INT"], "spi": val["SPI"]}
    for n in STAT_NAMES:
        if n in us and us[n] is not None:
            d[n] = (us[n] / m_now - st[n]) * m_kept - us[n]
        else:
            d[n] = None
    # stamina and agility aren't CHAR keys; their changes come from the snapshot's UnitStat via items["now"]
    for n in ("sta", "agi"):
        x = items["unit_stat"].get(n)
        d[n] = (x / m_now - st[n]) * m_kept - x if x is not None else -st[n] * m_kept

    def setv(key, value, why):
        if value is None or val.get(key) is None:
            return
        c[key] = V(rnd(float(value), 3), "snapshot-minus-buffs", note=f"{val[key]} as recorded; {why}")

    names = ", ".join(sorted({b["name"] for b in removed})) or "none"
    if d["str"]:
        setv("STR", val["STR"] + d["str"], f"{d['str']:+.1f} Strength")
    if d["int"]:
        setv("INT", val["INT"] + d["int"], f"{d['int']:+.1f} Intellect")
    if d["spi"]:
        setv("SPI", val["SPI"] + d["spi"], f"{d['spi']:+.1f} Spirit")
    hp_sta, mana_int, ap_str = g("HP_PER_STA"), g("MANA_PER_INT"), g("AP_PER_STR")
    if d["sta"] or flat("hp"):
        setv("HP", val["HP"] + hp_sta * d["sta"] - flat("hp"),
             f"{d['sta']:+.1f} Stamina x {hp_sta}" + (f", {-flat('hp'):+} health" if flat("hp") else ""))
    if d["int"] or flat("mana"):
        setv("MANA", val["MANA"] + mana_int * d["int"] - flat("mana"), f"{d['int']:+.1f} Intellect x {mana_int}")
    dap = ap_str * d["str"] - flat("ap")
    if dap:
        setv("AP", val["AP"] + dap, f"{dap:+.1f} attack power")
        spd = (weapon or {}).get("speed") or val["SPEED"]
        dw = dap / consts["conversions"]["AP_PER_DPS"] * spd
        setv("W_MIN", val["W_MIN"] + dw, f"{dw:+.2f} weapon damage from attack power")
        setv("W_MAX", val["W_MAX"] + dw, f"{dw:+.2f} weapon damage from attack power")
    # a percent armor buff (Sayge's Dark Fortune of Armor) multiplies all armor: divide it out first
    arm_mult = 1.0
    for b in removed:
        arm_mult *= 1 + b["effects"].get("armor_pct", 0) / 100
    darm = (val["ARMOR"] / arm_mult - val["ARMOR"] if val.get("ARMOR") is not None else 0) \
        + consts["conversions"]["ARMOR_PER_AGI"] * d["agi"] - flat("armor")
    if darm:
        setv("ARMOR", val["ARMOR"] + darm, f"{-flat('armor'):+} armor, {d['agi']:+.1f} Agility"
             + (f", / {arm_mult:g} without the percent armor buff" if arm_mult != 1.0 else ""))
    dcrit = d["agi"] / g("AGI_PER_CRIT") - flat("crit_pct")
    if abs(dcrit) > 1e-9:
        setv("CRIT", val["CRIT"] + dcrit, f"{d['agi']:+.1f} Agility / {g('AGI_PER_CRIT')}"
             + (f", {-flat('crit_pct'):+}% crit" if flat("crit_pct") else ""))
    if val.get("HOLY_CRIT") is not None and (d["int"] or flat("crit_pct")):
        delta_int = d["int"] or 0
        setv("HOLY_CRIT", val["HOLY_CRIT"] + delta_int / g("INT_PER_SPELL_CRIT") - flat("crit_pct"),
             f"{delta_int:+.1f} Intellect / {g('INT_PER_SPELL_CRIT')}, {-flat('crit_pct'):+}% crit from buffs")
    ddod = d["agi"] / g("AGI_PER_DODGE") - flat("dodge_pct")
    if abs(ddod) > 1e-9:
        setv("DODGE", val["DODGE"] + ddod, f"{d['agi']:+.1f} Agility / {g('AGI_PER_DODGE')}")
    for key, fk in (("PARRY", "parry_pct"), ("BLOCK", "block_pct"), ("HIT", "hit_pct"), ("DEF", "defense")):
        if flat(fk) and val[key] is not None:        # None: the addon couldn't read it
            setv(key, val[key] - flat(fk), f"{-flat(fk):+} from buffs")
    if flat("mp5"):
        setv("MP5", val["MP5"] - flat("mp5"), f"{-flat('mp5'):+} MP5 from buffs")
    if flat("sp"):
        setv("SP", val["SP"] - flat("sp"), f"{-flat('sp'):+} spell power from buffs")
    for sch in RES_SCHOOLS:                     # Shadow Protection, Mark of the Wild and the like
        dres = flat("resist") + flat("resist_" + sch.lower())
        if dres and val.get("RES_" + sch) is not None:
            setv("RES_" + sch, max(0, val["RES_" + sch] - dres), f"{-dres:+} {sch.lower()} resistance from buffs")
    haste = 1.0
    for b in removed:
        haste *= 1 + b["effects"].get("haste_pct", 0) / 100
    speed_note = None
    if val.get("SPEED"):
        s_bi = val["SPEED"] * haste
        if haste != 1.0:
            setv("SPEED", s_bi, f"x {haste:.3f} without the haste buffs")
        if weapon and weapon.get("speed") and abs(s_bi - weapon["speed"]) > consts["export"]["speed_check_s"]:
            speed_note = (f"the attack speed without the removed buffs, {s_bi:.3f} s, differs from the weapon's own "
                          f"{weapon['speed']} s")
    # spell power no listed buff explains (a party or instance effect with no visible aura)
    # an enchant's spell power (a Mystic armor kit) is part of the item's
    sp_items = sum(i["stats"].get("Spell power", 0) + (i.get("enchant") or {}).get("Spell power", 0)
                   for i in items["equipped"]) + sum(
        s["stats"].get("Spell power", 0) for s in items["sets"])
    sp_self = sum(b["effects"].get("sp", 0) for b in kept)
    left = (c["SP"]["value"] or 0) - sp_items - sp_self
    sp_check = dict(recorded=val["SP"], items=rnd(sp_items, 1), self_buffs=sp_self, unexplained=rnd(float(left), 1))
    if abs(left) >= consts["export"]["sp_unexplained_min"]:
        c["SP"] = V(rnd(sp_items + sp_self, 1), "items", note=f"{val['SP']} as recorded; {left:+.0f} spell power that no "
                    "listed buff explains (a party or instance effect) is left out")
    return c, removed, kept, sp_check, dict(removed=names, stat_mult_now=m_now, stat_mult_kept=m_kept,
                                            speed_check=speed_note)


# ---------------------------------------------------------------------------
# Block value check
# ---------------------------------------------------------------------------
def block_value_check(items, strength, consts, shield_spec):
    """GetShieldBlock against shield_spec x (shield block + item block value) + Str / STR_PER_BV + BV_OFFSET."""
    shield = [i for i in items["equipped"] if i.get("equip_loc") == "INVTYPE_SHIELD"]
    sh_block = 0
    for i in shield:
        for ln in i.get("_lines", []):
            m = re.match(r"^(\d+) Block$", ln)
            if m:
                sh_block = int(m.group(1))
    total_bv = sum(i["stats"].get("Block value", 0) for i in items["equipped"]) + sum(
        s["stats"].get("Block value", 0) for s in items["sets"])
    other = total_bv - sh_block
    offset = consts["conversions"]["BV_OFFSET"]
    pred = shield_spec * (sh_block + other) + strength / consts["conversions"]["STR_PER_BV"] + offset
    got = items.get("GetShieldBlock")
    return dict(GetShieldBlock=got, predicted=rnd(pred, 2), difference=rnd(got - pred, 2) if got is not None else None,
                formula=f"{shield_spec} x (shield block {sh_block} + item block value {rnd(float(other), 1)}) + Str {strength}/"
                        f"{consts['conversions']['STR_PER_BV']} {offset:+}",
                shield_block=sh_block, item_block_value=rnd(float(other), 1))


# ---------------------------------------------------------------------------
# Values from the combat logs (computed on the selected pulls and on bootstrap resamples)
# ---------------------------------------------------------------------------
def spell_ranks(snaps):
    """Spell ID -> rank, for every rank the snapshots' spellbooks have shown."""
    out = {}
    for s in snaps:
        for rec in as_list((s.get("spellbook") or {}).get("spells")):
            if isinstance(rec, dict) and rec.get("spell_id") is not None and rec.get("rank"):
                out[rec["spell_id"]] = rec.get("rank")
    return out


def pull_ranks(lp, snap, consts, rank_of):
    """{spell: (rank, where it was read)} for the spells whose tooltips the abilities use: from the spell IDs cast in
    the pull when they name one rank, else from the snapshot in effect."""
    book = spellbook(snap) if snap else {}
    out = {}
    for keys in (consts.get("abilities") or {}).values():
        spell = (keys.get("tooltip") or {}).get("spell")
        if not spell or spell in out:
            continue
        ids = ((lp.get("casts") or {}).get(spell) or {}).get("ids") or []
        seen = {rank_of[i] for i in ids if i in rank_of}
        unknown = sorted({i for i in ids if i not in rank_of})
        if unknown:
            out[spell] = ("unverified", f"spell IDs not in recorded spellbooks: {', '.join(map(str, unknown))}")
        elif len(seen) == 1:
            out[spell] = (seen.pop(), "cast in the pull")
        elif len(seen) > 1:
            out[spell] = ("mixed: " + ", ".join(sorted(seen)), "cast in the pull")
        elif spell in book and book[spell].get("rank"):
            out[spell] = (book[spell].get("rank"), f"snapshot #{snap['id']}")
        elif snap and snap.get("slim"):                 # its spellbook is gone
            out[spell] = ("unverified", f"snapshot #{snap['id']}, in effect for the pull, was slimmed by the addon, "
                                        "and the text archive doesn't give back this spell")
        else:
            out[spell] = ("unverified", "no recorded rank at the start of the pull")
    return out


def prepare_pulls(pairs, snaps, consts, rp):
    """Per log pull: the snapshot in effect, its main-hand weapon, the swing interval (weapon speed with haste) and the
    rank of each ability."""
    haste_by_id = {sid: e["effects"].get("haste_pct", 0) for sid, e in (consts.get("buffs") or {}).items()
                   if isinstance(e.get("effects"), dict) and e["effects"].get("haste_pct")}
    by_log = {}
    for a, lp in pairs:
        if lp is not None:
            by_log.setdefault(id(lp), (lp, []))[1].append(a)
    weapons, rank_of = {}, spell_ranks(snaps)
    for lp, addon_pulls in by_log.values():
        sheets = [snapshot_at(snaps, a["start"]) for a in addon_pulls]
        s = sheets[0] if all(other is sheets[0] for other in sheets) else None
        lp["_ranks"] = pull_ranks(lp, s, consts, rank_of)
        if s is None:
            lp["_no_weapon_why"] = ("no snapshot for their pull" if all(x is None for x in sheets) else
                                    "different snapshots in effect for the addon pulls matched to their log pull")
            continue
        lp["_snapshot"] = s["id"]
        if weapon_lost(s, consts):            # its tooltips are gone, so its weapon can't be read
            lp["_no_weapon_why"] = (f"snapshot #{s['id']}, in effect for the pull, was slimmed by the addon, and its "
                                    "weapon's tooltip isn't in the text archive")
            w = None
        else:
            if s["id"] not in weapons:
                weapons[s["id"]] = main_hand(s, consts, rp)
            w = lp["_weapon"] = weapons[s["id"]]
        # A missing buff list leaves the hasted swing interval unknown.
        haste = set()
        for pull in addon_pulls:
            buffs = pull_buff_ids(pull)
            multiplier = (math.prod(1 + pct / 100 for sid, pct in haste_by_id.items() if sid in buffs)
                          if buffs is not None else None)
            haste.add(multiplier)
        if len(haste) == 1 and None not in haste:
            lp["_haste"] = h = haste.pop()
            if w and w.get("speed"):
                lp["_speed"] = w["speed"] / h


def start_mana(lp, max_age):
    """(share of max mana at the pull's start, where it was read). The parser's start reading is the last one before
    the pull's first event; when a mob's swing opens the pull that reading can be much older, so past max_age seconds
    the first reading in the pull (or the mana at the first cast) is used instead."""
    m = lp["mana"]
    age = m.get("start_age_s")
    if m.get("start") is not None and m.get("max") and age is not None and age <= max_age:
        return m["start"] / m["max"], "the last reading before the pull" + (f" ({age:g} s before)" if age else "")
    old = f"; the last reading before it was {age:g} s old" if age is not None else ""
    f = lp.get("_mana_first")
    if f and f[1]:
        return f[0] / f[1], f"the first reading in the pull, {f[2]:g} s in{old}"
    if m.get("first_cast") is not None and m.get("max"):
        return m["first_cast"] / m["max"], f"the mana at the first cast{old}"
    if m.get("start") is not None and m.get("max"):
        return m["start"] / m["max"], f"a reading {age:g} s old (nothing newer)" if age is not None else "the start reading"
    return None, None


def pull_spell_power(addon_pulls, log_pull):
    """Keep the addon's Holy spell power and the log's most recent spell power as separate readings."""
    readings = []
    for pull in addon_pulls:
        value = saved_num(pull.get("holy_sp"))
        if value is None:
            continue
        readings.append(dict(addon_id=pull.get("id"), holy_sp=value, source=pull.get("holy_sp_source"),
                             age_s=saved_num(pull.get("holy_sp_age_s"))))
    state = log_pull.get("me_at_start") or {}
    log_sp = saved_num(state.get("sp"))
    if not readings and log_sp is None:
        return None
    return dict(addon=readings, log_sp=log_sp,
                log_age_s=(log_pull.get("mana") or {}).get("start_age_s") if log_sp is not None else None)


def buckets(points):
    """(sp, n, sum, sumsq) buckets of (sp, value) points."""
    b = collections.defaultdict(lambda: [0, 0.0, 0.0])
    for sp, v in points:
        x = b[float(sp)]
        x[0] += 1
        x[1] += v
        x[2] += v * v
    return [(sp, x[0], x[1], x[2]) for sp, x in sorted(b.items())]


def finite(x):
    return x if isinstance(x, (int, float)) and math.isfinite(x) else None


def json_safe(x):
    """x with NaN and infinite numbers as None: strict JSON has no NaN. The parser's rates are NaN when they have no
    denominator, such as the crit rate of an ability that never landed."""
    if isinstance(x, float):
        return finite(x)
    if isinstance(x, dict):
        return {k: json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    return x


def pull_interval(pulls, consts):
    """Mean time from one pull's start to the next pull's start in the same log, each gap capped at
    export.pull_gap_cap_s (a longer gap is a break), and the number of gaps. The dungeon's pace: how often a use effect
    with a long cooldown is ready."""
    cap = (consts.get("export") or {}).get("pull_gap_cap_s", 600)
    starts = collections.defaultdict(set)
    for p in pulls:
        if saved_num(p.get("t_start")) is not None:
            starts[p.get("log")].add(p["t_start"])
    gaps = [min(b - a, cap) for ts in starts.values() for a, b in zip(sorted(ts), sorted(ts)[1:])]
    return (statistics.mean(gaps) if gaps else None), len(gaps)


def log_values(pulls, consts, ctx):
    """Every scalar the export takes from the logs, for one set of pulls."""
    s = pc.summarize(pulls, consts)
    out = {"summary": s, "pulls": len(pulls)}
    T = s.get("combat_s") or 0
    # FIGHT
    att = [a for p in pulls for a in p["attackers"].values()]
    out["MOB_LVL"] = s.get("attacker_level_median")
    out["MOB_LVL|n"] = sum(1 for a in att if a.get("level") and a["level"] > 0)
    out["N_MOBS_mean"] = s.get("attackers_per_pull_mean")
    rate = s.get("swings_per_s_all")
    out["swings_per_s_all"] = rate
    n_mobs = ctx.get("n_mobs", max(1, int(round(out["N_MOBS_mean"] or 1))))
    out["MOB_SPEED"] = (n_mobs / rate) if rate else None
    raw = s.get("swing_base_median_all_landed")
    out["MOB_RAW_HIT"] = raw
    out["MOB_RAW_HIT|n"] = sum(1 for p in pulls for r in p["incoming_landed"] if r[1])
    ns = s.get("nonswing_landed_per_swing")
    out["PHYS_SHARE"] = raw / (raw + ns) if raw and ns is not None else None
    by_school = s.get("nonswing_landed_by_school") or {}
    total = sum(by_school.values())
    for sch in RES_SCHOOLS:
        out["MAG_" + sch] = by_school.get(sch.lower(), 0) / total if total else None
    out["MOB_ARMOR"] = s.get("attacker_armor_median")
    # TALENTS: block bonuses
    br = s.get("block_by_state") or {}
    for st, key in (("hs", "HS_BLOCK"), ("redoubt", "REDOUBT")):
        if st in br and "bonus_pct" in br[st]:
            out[key] = br[st]["bonus_pct"] / 100
            out[key + "|se"] = br[st]["bonus_se_pct"] / 100
            out[key + "|n"] = br[st]["n"]
    inc = collections.Counter()
    for p in pulls:
        for oc in p["incoming_melee"].values():
            inc.update(oc)
    out["crits_taken"] = inc["crit"] + inc["crit_blocked"]
    out["crits_blocked"] = inc["crit_blocked"]
    out["blocks"] = inc["block_partial"] + inc["block_full"] + inc["crit_blocked"]
    # white swings
    wo = collections.Counter()
    active_swings = 0
    expected = 0.0
    for p in pulls:
        outcomes = p["outgoing_white"]["outcomes"]
        wo.update(outcomes)
        if p.get("_speed"):
            expected += p["duration_s"] / p["_speed"]
            active_swings += sum(outcomes.values()) - sum(p["extra_attacks"].values())
    nw = sum(wo.values())
    for key, oc, scale in (("OWN_MISS", "miss", 100), ("MOB_DODGE", "dodge", 100), ("MOB_PARRY", "parry", 100),
                           ("GLANCE", "glancing", 1)):
        out[key] = scale * wo[oc] / nw if nw else None
        out[key + "|x"], out[key + "|n"] = wo[oc], nw
    out["GLANCE_DMG"] = s.get("glance_dmg_ratio") if wo["glancing"] >= consts["export"]["min_glances"] else None
    if expected:
        out["MELEE_ACTIVE"] = active_swings / expected
    # abilities
    ab = s.get("abilities") or {}
    ranks_now = ctx.get("ranks_now") or {}
    for name, keys in (consts.get("abilities") or {}).items():
        a = ab.get(name)
        if not a:
            continue
        # hits at another rank than the snapshot's are left out of the damage values
        spell = (keys.get("tooltip") or {}).get("spell")
        want, use, other, unverified = ranks_now.get(spell), [], 0, collections.Counter()
        for p in pulls:
            r = (p.get("_ranks") or {}).get(spell)
            if want and r and r[0] != want:
                k = len((p.get("_hits") or {}).get(name) or [])
                other += k
                if k:                          # why each hit is left out, so the reasons add up to the total
                    unverified[r[1] if r[0] == "unverified" else f"cast at {r[0]}"] += k
            else:
                use.append(p)
        out[f"{name}|other_rank_hits"] = other
        out[f"{name}|unverified_rank_why"] = dict(unverified)
        misses = sum(a["misses"].values())
        out[f"{name}|attempts"] = a["hits"] + a["crits"] + misses
        if "miss" in keys:
            out[keys["miss"]] = finite(a.get("miss_pct"))
            out[keys["miss"] + "|x"], out[keys["miss"] + "|n"] = misses, a["hits"] + a["crits"] + misses
        if "crit" in keys:
            out[keys["crit"]] = finite(a.get("crit_pct"))         # the parser's rate is NaN when nothing landed
            out[keys["crit"] + "|x"], out[keys["crit"] + "|n"] = a["crits"], a["hits"] + a["crits"]
        if "crit_mult" in keys and a.get("crit_mult"):
            out[keys["crit_mult"]] = a["crit_mult"]
            out[keys["crit_mult"] + "|n"] = a["crits"]
        pts = [h for p in use for h in ((p.get("_hits") or {}).get(name) or [])]
        out[f"{name}|hits"] = 0
        if not pts:
            continue
        sb, sa = sum(h[1] for h in pts), sum(h[2] for h in pts)
        # damage dealt runs a flat ~1 per hit above the log's base figure, whatever the hit's size; the base and
        # coefficient below are in damage dealt, so the extra lands in the base
        out[f"{name}|extra"], out[f"{name}|extra_n"] = (sa - sb) / len(pts), len(pts)
        out[f"{name}|raw_mean"] = sa / len(pts)
        vals = [(h[0], h[2], h[1]) for h in pts]          # (spell power, amount, base)
        if name == consts["names"]["consecration"] and ctx.get("cons_split") is not None:
            # ticks on the first four targets carry the extra damage; ticks below the split are the base part alone
            lo = [v for v in vals if v[2] < ctx["cons_split"]]
            vals = [v for v in vals if v[2] >= ctx["cons_split"]]
            out[f"{name}|other_frac"] = len(lo) / len(pts)
            out[f"{name}|other_n"] = len(lo)
            out[f"{name}|other_mean"] = statistics.mean(v[1] for v in lo) if lo else None
        elif name == "Holy Strike" and ctx.get("hstrike_wpn") is not None:
            # take off the weapon part: the weapon's damage at the hit's attack power (the log's, less its offset)
            per_dps, v2, ws, no_weapon = consts["conversions"]["AP_PER_DPS"], [], [], collections.Counter()
            for p in use:
                w, off = p.get("_weapon"), p.get("_ap_offset")
                hits = (p.get("_hits") or {}).get(name) or []
                why = (p.get("_no_weapon_why") or (None if w and w.get("speed") else "no main-hand weapon in the snapshot")
                       or (None if off is not None else "no attack power calibration for their log"))
                if why:
                    if hits:
                        no_weapon[why] += len(hits)
                    continue
                for sp, b, amount, ap in hits:
                    if ap is None:
                        no_weapon["no attack power reading"] += 1
                        continue
                    wd = (w["min"] + w["max"]) / 2 + (ap - off) / per_dps * w["speed"]
                    v2.append((sp, amount - ctx["hstrike_wpn"] * wd, b - ctx["hstrike_wpn"] * wd))
                    ws.append(wd)
            out[f"{name}|w_mean"] = statistics.mean(ws) if ws else None
            out[f"{name}|no_weapon_hits"] = sum(no_weapon.values())
            out[f"{name}|no_weapon_why"] = dict(no_weapon)
            vals = v2
        if not vals:
            continue
        n = len(vals)
        bk = buckets([(v[0], v[1]) for v in vals])
        msp = sum(v[0] for v in vals) / n
        mean = sum(v[1] for v in vals) / n
        out[f"{name}|hits"] = n
        out[f"{name}|mean_sp"], out[f"{name}|mean"] = msp, mean
        out[f"{name}|base_mean"] = sum(v[2] for v in vals) / n
        out[f"{name}|sp_range"] = max(v[0] for v in vals) - min(v[0] for v in vals)
        fit = pc.linfit(bk)
        if fit:
            out[f"{name}|fit_base"], out[f"{name}|fit_coef"], out[f"{name}|fit_se"] = fit
    # casts (the model's fixed-rate mode). JUDGE_CD counts Judgements of Fury, so Swift Judgement's count too.
    cs = s.get("casts") or {}
    jof = ab.get(consts["names"]["judgement_damage"])
    j_att = (jof["hits"] + jof["crits"] + sum(jof["misses"].values())) if jof else 0
    if j_att and T:
        out["JUDGE_CD"], out["JUDGE_CD|n"] = T / j_att, j_att
    if (cs.get("Holy Strike") or {}).get("n") and T:
        out["HSTRIKE_CD"], out["HSTRIKE_CD|n"] = T / cs["Holy Strike"]["n"], cs["Holy Strike"]["n"]
    if T:
        n_cons = (cs.get("Consecration") or {}).get("n", 0)
        out["CONS_UPTIME"] = min(1.0, n_cons * consts["conversions"]["TICKS_PER_CONSECRATION"] / T)
        out["CONS_UPTIME|n"] = n_cons
    for name in ("Judgement", "Holy Strike", "Consecration", "Holy Shield", "Seal of Fury"):
        if name in cs:
            out[f"cast|{name}|log_cost"] = cs[name].get("mean_cost")
    out["OUT5_FRAC"] = s.get("OUT5_FRAC")
    spike = ab.get(consts.get("shield_spike") or "")
    if spike and (spike.get("hits") or spike.get("crits")):
        out["SPIKE_DMG"], out["SPIKE_DMG|n"] = spike.get("mean_hit"), spike.get("hits")
        out["SPIKE_PER_BLOCK"] = (spike["hits"] + spike.get("crits", 0)) / out["blocks"] if out["blocks"] else None
    tot = collections.Counter()
    for p in pulls:
        for name, who in (consts.get("const_dps") or {}).items():
            a = p["abilities"].get(name)
            if a:
                tot[who] += a["dmg"] + a["crit_dmg"]
    if T:
        out["CONST_DPS"] = sum(tot.values()) / T
        out["CONST_DPS_self"] = tot["self"] / T
    seal = sum((p["abilities"].get("Seal of Fury") or {}).get("dmg", 0)
               + (p["abilities"].get("Seal of Fury") or {}).get("crit_dmg", 0) for p in pulls)
    absorbed = sum(p.get("_absorbed", 0) for p in pulls)
    out["seal_damage"], out["absorbed"] = seal, absorbed
    out["ABSORB_EFF"] = absorbed / seal if seal and ctx.get("absorbs_read") else None
    g = s.get("mana_gains") or {}
    ss = g.get(consts["names"]["shield_spec"])
    maxes = [p["mana"]["max"] for p in pulls if p["mana"]["max"]]
    if ss and maxes:
        out["ss_refund_log"] = ss["per_proc"] / statistics.mean(maxes)
    ms = g.get("Mana Spring")
    out["MANA_SPRING"] = (ms["total"] / T) if ms and T else 0.0
    durs = [p["duration_s"] for p in pulls]
    out["T_PULL"] = statistics.mean(durs) if durs else None
    out["PULL_INTERVAL"], out["PULL_INTERVAL|n"] = pull_interval(pulls, consts)
    sm = [x for x in ((p["_start_mana"][0] if "_start_mana" in p else start_mana(p, float("inf"))[0]) for p in pulls)
          if x is not None]
    out["START_MANA"] = statistics.mean(sm) if sm else None
    out["START_MANA|n"] = len(sm)
    return out


def bootstrap(pulls, consts, ctx, keys, B, seed):
    """Values of each key over B resamples of the pulls (with replacement)."""
    rng = random.Random(seed)
    vals = collections.defaultdict(list)
    for _ in range(B):
        smp = [pulls[rng.randrange(len(pulls))] for _ in pulls]
        v = log_values(smp, consts, ctx)
        for k in keys:
            x = v.get(k)
            if isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(x):
                vals[k].append(x)
    return vals


def rate_se(x, n, scale):
    """Agresti-Coull standard error of a proportion x/n (not zero when x is 0 or n)."""
    if not n:
        return None
    nt = n + 4
    p = (x + 2) / nt
    return scale * math.sqrt(p * (1 - p) / nt)


def combined_se(lv, se, key, scale=None):
    """Bootstrap error, raised to the binomial error for rates and the parser's error for block bonuses."""
    s = se.get(key)
    if scale is not None and lv.get(key + "|n"):
        b = rate_se(lv[key + "|x"], lv[key + "|n"], scale)
        s = b if s is None else max(s, b)
    if lv.get(key + "|se") is not None:
        s = lv[key + "|se"] if s is None else max(s, lv[key + "|se"])
    return s


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------
def choose_coefs(tips, probe, consts, model, bootstrap_errors=None):
    """Spell power coefficient per ability, from the logs' fit of damage dealt on spell power (when its spread and
    t-value pass constants.yaml's fit_min_sp_range and fit_min_t) and the tooltips' slope within a level and talent
    set. When both exist and agree within export.coef_agree_se combined standard errors they are combined by inverse
    variance; when they disagree the log fit is used: it measures the damage the model needs, and a tooltip that
    stays the same across spell powers shows the damage without spell power. With one of them, that one; with
    neither, the model's. Use the larger of the fit's and the pull bootstrap's standard errors."""
    ex, out = consts["export"], {}
    for name, keys in (consts.get("abilities") or {}).items():
        t = tips.get(name) or {}
        c, s, rng = probe.get(f"{name}|fit_coef"), probe.get(f"{name}|fit_se"), probe.get(f"{name}|sp_range", 0)
        if s is not None:
            s = max(s, (bootstrap_errors or {}).get(f"{name}|fit_coef") or 0)
        log_ok = c is not None and bool(s) and rng >= ex["fit_min_sp_range"] and c > ex["fit_min_t"] * s
        why_log = ("" if log_ok else f"the logs' spell power spread is {rng:.0f}" if rng < ex["fit_min_sp_range"]
                   else f"the log fit {c:.3f} +/- {s:.3f} isn't resolved" if c is not None and s else "no log fit")
        n_log = probe.get(f"{name}|hits")
        if t.get("coef") is None:
            if log_ok:
                out[name] = dict(value=c, source="log", se=s, n=n_log,
                                 note=f"fitted to damage dealt over spell power {rng:.0f} apart")
            else:
                out[name] = dict(value=model.ASSUMPTIONS[keys["coef"]], source="model", se=None, n=None,
                                 note=f"kept from the model: {why_log}, and no level of the tooltips shows two spell powers")
            continue
        by_lvl = collections.defaultdict(dict)
        for p in t["points"]:
            by_lvl[p["level"]][p["sp"]] = "/".join(f"{v:g}" for v in p["values"])
        pts = "; ".join(f"level {lvl}: " + ", ".join(f"{v} at {sp:g}" for sp, v in sorted(d.items()))
                        for lvl, d in sorted(by_lvl.items(), key=lambda kv: kv[0] or 0))
        tip_note = f"the tooltips' slope {t['coef']:.4f} +/- {t['coef_se']:.4f} within {t['scope']} ({pts})"
        if not log_ok:
            out[name] = dict(value=t["coef"], source="tooltip", se=t["coef_se"], n=t["n_sp"],
                             note=f"{tip_note}; no log fit to compare: {why_log}")
            continue
        z = abs(c - t["coef"]) / math.sqrt(s ** 2 + t["coef_se"] ** 2)
        if z <= ex["coef_agree_se"]:
            w_log, w_tip = 1 / s ** 2, 1 / t["coef_se"] ** 2
            out[name] = dict(value=(w_log * c + w_tip * t["coef"]) / (w_log + w_tip), source="log+tooltip",
                             se=math.sqrt(1 / (w_log + w_tip)), n=n_log,
                             note=f"the log fit {c:.4f} +/- {s:.4f} (spell power {rng:.0f} apart) and {tip_note}, "
                                  f"{z:.1f} standard errors apart, combined by inverse variance")
        else:
            flat = all(len({v for p in t["points"] if p["level"] == lvl for v in p["values"]}) == 1 for lvl in by_lvl)
            out[name] = dict(value=c, source="log", se=s, n=n_log,
                             note=f"fitted to damage dealt over spell power {rng:.0f} apart; {tip_note} is {z:.1f} "
                                  f"standard errors away, so the log fit is used"
                                  + ("; the tooltip doesn't move with spell power: it shows the damage without it"
                                     if flat else ""))
    return out


def talent_values(tal, book, lv, se, n_pulls):
    """TALENTS values from talent ranks and texts, spellbook cooldowns and the pulls' block and crit counts."""
    t = {}
    S, T = "snapshot", "tooltip"
    P = f"pulls:n={n_pulls}"

    def rank(name):
        return tal.get(name, (0, ""))[0]

    def text(name):
        return tal.get(name, (0, ""))[1]

    t["HOLY_SHIELD"] = V(bool(rank("Holy Shield")), S, note=f"talent rank {rank('Holy Shield')}")
    if rank("Holy Shield") and lv.get("HS_BLOCK") is not None:
        t["HS_BLOCK"] = V(rnd(lv["HS_BLOCK"]), P, n=lv.get("HS_BLOCK|n"), se=rnd(combined_se(lv, se, "HS_BLOCK")),
                          note="block rate per swing with Holy Shield up, minus the rate with nothing up")
    hsp = book.get("Holy Shield")
    if hsp and hsp.get("base_cd"):
        t["HS_INTERVAL"] = V(as_list(hsp["base_cd"])[0] / 1000, T, note="cooldown: cast on cooldown (the model's rotation)")
    if rank("Redoubt") and lv.get("REDOUBT") is not None:
        t["REDOUBT"] = V(rnd(lv["REDOUBT"]), P, n=lv.get("REDOUBT|n"), se=rnd(combined_se(lv, se, "REDOUBT")),
                         note="block rate per swing with Redoubt up, minus the rate with nothing up")
    elif not rank("Redoubt"):
        t["REDOUBT"] = V(0.0, S, note="not talented")
    m = re.search(r"(\d+)% chance after Blocking and a (\d+)% chance after receiving a non-periodic critical", text("Reckoning"))
    if m:
        t["RECK_BLOCK"] = V(int(m.group(1)) / 100, T, note=f"Reckoning {rank('Reckoning')}")
        t["RECK_CRIT"] = V(int(m.group(2)) / 100, T, note=f"Reckoning {rank('Reckoning')}")
    elif not rank("Reckoning"):
        t["RECK_BLOCK"], t["RECK_CRIT"] = V(0.0, S, note="not talented"), V(0.0, S, note="not talented")
    m = re.search(r"armor value from items by (\d+)%", text("Toughness"))
    t["TOUGHNESS"] = V(1 + int(m.group(1)) / 100, T) if m else V(1.0, S, note="not talented")
    m = re.search(r"absorbed by your shield by (\d+)%", text("Shield Specialization"))
    t["SHIELD_SPEC"] = V(1 + int(m.group(1)) / 100, T) if m else V(1.0, S, note="not talented")
    m = re.search(r"threat generated by your Holy Strike(?: ability)? by (\d+)%", text("Iron Creed"))
    if m:
        t["HSTRIKE_THREAT"] = V(1 + int(m.group(1)) / 100, T, note=f"Iron Creed {rank('Iron Creed')}")
    elif not rank("Iron Creed"):
        t["HSTRIKE_THREAT"] = V(1.0, S, note="not talented")
    m = re.search(r"damage taken is reduced by (\d+)%", text("Improved Righteous Fury"))
    t["IMP_RF"] = V(int(m.group(1)) / 100, T) if m else V(0.0, S, note="not talented")
    if lv.get("crits_taken"):
        t["TWO_ROLL"] = V(bool(lv.get("crits_blocked")), P, n=lv["crits_taken"],
                          note=f"{lv.get('crits_blocked', 0)} of the {lv['crits_taken']} crits you took were blocked")
    return t


def kings_value(auras, whose):
    """ASSUMPTIONS.KINGS: the product of every stat multiplier in auras (Blessing of Kings, the camp's Fish Bowl)."""
    parts = []
    for b in auras:
        m = b["effects"].get("stat_mult", 1.0)
        if m != 1.0:
            src = ", ".join(p["name"] for p in b.get("parts") or [] if "stat_mult" in p["effects"]) or b["name"]
            parts.append(f"{src} x{m:g}")
    m = stat_mult(auras)
    return V(rnd(m, 4), "snapshot", note=(f"{whose} stat multipliers: " + ", ".join(parts)) if parts
             else f"no stat multiplier in {whose} buffs")


def char_vs_pulls(snap, auras, pairs, consts, buff_info, snaps):
    """How the snapshot's buffs compare with the buffs at the start of the selected pulls: {text, ...}."""
    used = [(a, lp) for a, lp in pairs if lp is not None]
    known = [buffs for a, _ in used if (buffs := pull_buff_ids(a)) is not None]
    n = len(known)
    cnt = collections.Counter(sid for buffs in known for sid in buffs)
    in_effect = collections.Counter(s["id"] for a, _ in used if (s := snapshot_at(snaps, a["start"])) is not None)
    by_id = {s.get("id"): s for s in snaps}
    unknown_buffs = len(used) - n
    no_snapshot = len(used) - sum(in_effect.values())
    table, by_name = consts.get("buffs") or {}, {}
    for kind, names in (consts.get("buffs_by_name") or {}).items():
        for nm in names:
            by_name[nm] = kind
    removable = {"group", "camp", "world", "consumable", "class_buff", "proc"}

    def name_of(sid):
        info = buff_info.get(sid) or buff_info.get(str(sid)) or {}
        return info.get("name") or (table.get(sid) or {}).get("name") or f"spell {sid}"

    def matters(sid, name=None):
        # a snapshot aura brings its own name; a pull's spell ID only has buff_info's
        kind = (table.get(sid) or {}).get("kind") or by_name.get(name or name_of(sid))
        return kind is None or kind in removable

    snap_ids = {b["spell_id"] for b in auras if b.get("spell_id") is not None}
    only_snap = [dict(name=b["name"], pulls=cnt.get(b["spell_id"], 0)) for b in auras
                 if b.get("spell_id") is not None and (b["kind"] in removable or matters(b["spell_id"], b.get("name")))
                 and cnt.get(b["spell_id"], 0) < n / 2]
    weapon = [b["name"] for b in auras if b.get("spell_id") is None]
    only_pulls = [dict(name=name_of(sid), pulls=k) for sid, k in cnt.most_common()
                  if sid not in snap_ids and matters(sid) and k >= 1]
    parts = []
    if only_snap:
        parts.append(f"the snapshot (#{snap.get('id')}) has " + ", ".join(f"{x['name']} (in {x['pulls']} of {n} pulls)"
                                                                         for x in only_snap))
    if only_pulls:
        parts.append("the pulls had " + ", ".join(f"{x['name']} ({x['pulls']} of {n})" for x in only_pulls)
                     + ", which the snapshot doesn't")
    if unknown_buffs:
        parts.append(f"{unknown_buffs} pull(s) had no available starting buff list")
    if weapon:
        parts.append(f"the snapshot's weapon has {', '.join(weapon)}")
    weapon_counts = collections.Counter()
    for lp in {id(lp): lp for _, lp in used}.values():
        observed = (lp.get("_weapon_enchant") or {}).get("start") or {}
        weapon_counts[observed.get("name") or observed.get("state") or "unknown"] += 1
    labels = {"none": "no tracked temporary enchant", "unknown": "unverified"}
    if weapon_counts and (weapon or set(weapon_counts) != {"unknown"}):
        parts.append("main-hand enchant at log pull start: " + ", ".join(
            f"{labels.get(state, state)} in {count}" for state, count in sorted(weapon_counts.items())))
    if any(sid != snap.get("id") for sid in in_effect):
        parts.append("the pulls were taken with snapshot " + ", ".join(f"#{sid} ({k} pulls)" for sid, k in
                                                                     sorted(in_effect.items()))
                     + " in effect")
        most, count = in_effect.most_common(1)[0]
        if most != snap.get("id") and count > len(used) / 2 and not by_id.get(most, {}).get("slim"):
            parts.append(f"--snapshot {most} exports the sheet used in most pulls")
    def lost(sid):
        x = by_id.get(sid, {})
        return x.get("slim") and (weapon_lost(x, consts) or not x.get("spellbook"))
    restored = [(sid, k) for sid, k in sorted(in_effect.items()) if by_id.get(sid, {}).get("slim") and not lost(sid)]
    if restored:
        one = len(restored) == 1
        parts.append(("snapshot " if one else "snapshots ") + ", ".join(f"#{sid}" for sid, _ in restored)
                     + f", in effect for {sum(k for _, k in restored)} pulls, "
                     + ("was" if one else "were") + " slimmed by the addon: the weapon and spell ranks come from the "
                     "addon's text archive")
    slimmed = [(sid, k) for sid, k in sorted(in_effect.items()) if lost(sid)]
    if slimmed:
        one = len(slimmed) == 1
        parts.append(("snapshot " if one else "snapshots ") + ", ".join(f"#{sid}" for sid, _ in slimmed)
                     + f", in effect for {sum(k for _, k in slimmed)} pulls, "
                     + ("was slimmed by the addon: its item tooltips (the weapon's damage and speed) and its "
                        "spellbook are" if one else "were slimmed by the addon: their item tooltips (the weapons' "
                        "damage and speed) and their spellbooks are")
                     + " gone, so the values that need them leave those pulls out")
    if no_snapshot:
        parts.append(f"{no_snapshot} pull(s) started before any complete snapshot")
    text = ("; ".join(parts) + ".") if parts else "the snapshot's buffs match the pulls'."
    return dict(text=text[0].upper() + text[1:], snapshot_only=only_snap, pulls_only=only_pulls,
                weapon_enchants=weapon, weapon_enchants_at_log_start=dict(weapon_counts),
                snapshots_in_effect=dict(sorted(in_effect.items())), pulls=len(used),
                pulls_with_buff_data=n, pulls_without_snapshot=no_snapshot)


def slimmed_snapshots(snaps):
    """The complete snapshots the addon slimmed, and what their loss changes, or None."""
    ids = [s.get("id") for s in snaps if s.get("slim") and s.get("complete")]
    if not ids:
        return None
    one = len(ids) == 1
    restored = {s["id"]: s["restored"] for s in snaps if s.get("id") in ids and s.get("restored")}
    if restored:
        back = [f"#{sid}: {r['items']} of {r['items_of']} item tooltips, {r['spells']} spells, "
                f"{r['spell_tooltips']} with their tooltip" for sid, r in sorted(restored.items())]
        return dict(ids=ids, restored=restored, note=f"the addon has slimmed snapshot{'' if one else 's'} "
                    + ", ".join(f"#{i}" for i in ids) + "; the export restored from the addon's text archive "
                    + "; ".join(back) + ". Spell costs, cooldowns and aura and talent texts stay gone, and a spell "
                    "tooltip that isn't restored leaves that snapshot out of the tooltip coefficients")
    return dict(ids=ids, note=f"the addon has slimmed snapshot{'' if one else 's'} " + ", ".join(f"#{i}" for i in ids)
                + f": {'its' if one else 'their'} spell tooltips are gone, so the tooltip coefficients, the damage "
                  "bases and their level shifts use only the other snapshots")


def reason_counts(why):
    """' (reason: count; ...)' for a note, or ''."""
    return " (" + "; ".join(f"{k}: {v}" for k, v in sorted(why.items())) + ")" if why else ""


def assumption_values(tal, book, lv, se, n_pulls, conv, items, auras, consts, model, rec, coefs, tips):
    """ASSUMPTIONS values from tooltips, the snapshot and the pulls, or kept from the model with a reason."""
    a = {}
    T, S = "tooltip", "snapshot"
    P = f"pulls:n={n_pulls}"
    MA = model.ASSUMPTIONS

    def logv(key, nd=4, n=None, note=None, rate_scale=None, src_key=None):
        x = lv.get(src_key or key)
        if x is None:
            return False
        s = combined_se(lv, se, src_key or key, rate_scale)
        a[key] = V(rnd(float(x), nd), P, n=n if n is not None else lv.get((src_key or key) + "|n"),
                   se=rnd(s, nd) if s is not None else None, note=note)
        return True

    def keep(key, why):
        a[key] = V(MA[key], "model", note=f"kept from the model: {why}")

    bv = items["bv_check"]
    a["SHIELD_BV"] = V(bv["shield_block"], T, note="the shield's 'N Block' line")
    a["BV_FLAT"] = V(bv["item_block_value"], "items", note="block value on your other gear")
    a["BV_OFFSET"] = V(consts["conversions"]["BV_OFFSET"], "constants.yaml",
                       note=f"GetShieldBlock {bv['GetShieldBlock']} vs the formula's {bv['predicted']}")
    # abilities: damage per hit = BASE + C x spell power
    ex = consts["export"]
    for name, keys in (consts.get("abilities") or {}).items():
        ch = coefs[name]
        src = {"log": P, "log+tooltip": f"{P}+tooltip"}.get(ch["source"], ch["source"])
        a[keys["coef"]] = V(rnd(ch["value"], 4), src, n=ch.get("n"),
                            se=rnd(ch["se"], 4) if ch.get("se") is not None else None, note=ch.get("note"))
        n = lv.get(f"{name}|hits") or 0
        tip = tips.get(name) or {}
        other = lv.get(f"{name}|other_rank_hits") or 0
        spell = (keys.get("tooltip") or {}).get("spell")
        rank_now = (book.get(spell) or {}).get("rank") if spell else None
        rank_note = (f"; {other} hits without a verified match to your {rank_now} left out"
                     + reason_counts(lv.get(f"{name}|unverified_rank_why"))) if other else ""
        no_weapon = lv.get(f"{name}|no_weapon_hits") or 0
        if no_weapon:
            rank_note += (f"; {no_weapon} hits left out because their weapon damage is unknown"
                          + reason_counts(lv.get(f"{name}|no_weapon_why")))
        if n >= ex["fit_min_hits"] and lv.get(f"{name}|base") is not None:
            msp = lv[f"{name}|mean_sp"]
            base = lv[f"{name}|base"]
            bse = se.get(f"{name}|base")
            if bse is not None and ch.get("se"):
                bse = math.sqrt(bse ** 2 + (msp * ch["se"]) ** 2)
            note = f"mean damage dealt per non-crit hit {lv[f'{name}|mean']:.1f} at spell power {msp:.0f}, less the coefficient x spell power"
            if lv.get(f"{name}|w_mean") is not None:
                note = (f"mean damage dealt per non-crit hit less HSTRIKE_WPN x weapon damage (mean {lv[f'{name}|w_mean']:.1f}) "
                        f"is {lv[f'{name}|mean']:.1f} at spell power {msp:.0f}; less the coefficient x spell power")
            if lv.get(f"{name}|other_frac") is not None:
                note += (f"; ticks on the first four targets only ({100 * lv[f'{name}|other_frac']:.0f}% of ticks were "
                         f"the base part alone, mean {lv.get(f'{name}|other_mean') or 0:.1f})")
            shift = tooltip_level_shift(tip, lv.get("pull_level"))
            if shift:
                base += shift
                note += (f"; {shift:+.2f} for level {tip['level_now']}: the tooltip's damage at 0 spell power moves that "
                         f"much from level {lv['pull_level']}, where the pulls were")
            a[keys["base"]] = V(rnd(base, 2), P, n=n, se=rnd(bse, 2) if bse is not None else None, note=note + rank_note)
        elif tip.get("base0") is not None:
            a[keys["base"]] = V(rnd(tip["base0"], 2), T, n=tip.get("n_sp"),
                                note=f"only {n} hits in the logs{rank_note}: the tooltip's damage at 0 spell power")
        else:
            keep(keys["base"], f"only {n} hits in the logs{rank_note}")
        for f in ("miss", "crit"):
            if f in keys and not logv(keys[f], nd=3, rate_scale=100):
                keep(keys[f], "no attempts in the logs" if f == "miss" else "no hits in the logs")
        if "crit_mult" in keys and not logv(keys["crit_mult"], nd=3, note="mean crit / mean non-crit hit; n = crits"):
            keep(keys["crit_mult"], "no crits in the logs")
    hstrike = book.get("Holy Strike")
    m = re.search(r"(\d+)% weapon damage", spell_text(hstrike)) if hstrike else None
    if m:
        a["HSTRIKE_WPN"] = V(int(m.group(1)) / 100, T, note=f"{m.group(1)}% weapon damage")
    logv("JUDGE_CD", nd=2, note="combat seconds per Judgement of Fury (hits, crits and misses; Swift Judgement's "
                                "included) in the pulls (the model's fixed-rate mode)")
    logv("HSTRIKE_CD", nd=2, note="combat seconds per Holy Strike cast in the pulls (the model's fixed-rate mode)")
    logv("CONS_UPTIME", nd=3, note=f"Consecration casts x {consts['conversions']['TICKS_PER_CONSECRATION']} ticks of "
                                   f"1 s / combat time (the model's fixed-rate mode)")
    cons = consts["names"]["consecration"]
    extra_ticks = lv.get(f"{cons}|other_n", 0)
    if extra_ticks >= ex["fit_min_hits"]:
        logv("CONS_EXTRA_TARGET_TICK", nd=3, n=extra_ticks, src_key=f"{cons}|other_mean",
             note="mean non-critical damage in the lower Consecration tick group, beyond the first four targets")
    elif (tips.get(cons) or {}).get("other_tick") is not None:
        a["CONS_EXTRA_TARGET_TICK"] = V(tips[cons]["other_tick"], T,
                                        note=f"base tick beyond the first four targets, {extra_ticks} measured ticks")
    hsp = book.get("Holy Shield")
    m = re.search(r"causes (\d+)% additional threat", spell_text(hsp)) if hsp else None
    if m:
        a["HS_THREAT"] = V(1 + int(m.group(1)) / 100, T)
    rf = book.get(consts["names"]["righteous_fury"])
    m = RF_TEXT.search(spell_text(rf)) if rf else None
    if m:
        a["RF_ALL"] = V(int(m.group(1)) / 100, T, note="Righteous Fury: all threat")
        a["RF_HOLY"] = V(int(m.group(2)) / 100, T, note="Righteous Fury: Holy threat, on top of RF_ALL")
    ret = [b for b in auras if b["name"] == "Retribution Aura" and b.get("mine")]
    a["RET"] = V(bool(ret), S, note="your Retribution Aura is active" if ret else "no Retribution Aura of yours is active")
    logv("OUT5_FRAC", nd=3, note="share of pull time 5 s or more after spending mana")
    logv("SPIKE_DMG", nd=1, note="mean shield spike hit (crits left out)")
    logv("SPIKE_PER_BLOCK", nd=3, n=lv.get("blocks"), note="shield spike hits per block")
    logv("CONST_DPS", nd=2, note="Touch of the Grave, group damage procs (Windfury, Fire Shield) and weapon oil procs "
                                 "(Shadow Oil's Shadow Bolt) per combat second")
    for key in ("OWN_MISS", "MOB_DODGE", "MOB_PARRY"):
        logv(key, nd=2, rate_scale=100, note="% of your white swings")
    logv("GLANCE", nd=4, rate_scale=1, note="share of your white swings that glanced")
    if not logv("GLANCE_DMG", nd=3, n=lv.get("GLANCE|x")):
        keep("GLANCE_DMG", f"{lv.get('GLANCE|x', 0)} glancing blows, fewer than {ex['min_glances']}")
    if not logv("MELEE_ACTIVE", nd=3, note="regular white swings / (combat time / swing interval at the pull's weapon speed and haste)"):
        keep("MELEE_ACTIVE", "no weapon speed for the pulls")
    if lv.get("ABSORB_EFF") is not None:
        logv("ABSORB_EFF", nd=3, note=f"{lv['absorbed']} absorbed by Light's Fury / {lv['seal_damage']} Seal of Fury damage")
    else:
        keep("ABSORB_EFF", "no Seal of Fury damage or absorbs read")
    a["KINGS"] = kings_value(auras, "the snapshot's")
    for key, v in consts["conversions"].items():     # conversion factors the model uses: measured, else constants.yaml
        if key not in MA or key in a:
            continue
        a[key] = conv.get(key) or V(v, "constants.yaml", note="not measured from the snapshots (it needs two at this "
                                                                "level with different values)")
    imp_j = re.search(r"cooldown of your Judgement ability by (\d+) sec", tal.get("Improved Judgement", (0, ""))[1])
    for key, name in consts["spellbook"]["cooldowns"].items():
        sp = book.get(name)
        if sp and sp.get("base_cd"):
            cd = as_list(sp["base_cd"])[0] / 1000
            note = None
            if name == "Judgement" and imp_j:
                note = f"spellbook {cd:g} s minus Improved Judgement {imp_j.group(1)} s"
                cd -= int(imp_j.group(1))
            a[key] = V(cd, T, note=note)
    seal = book.get("Seal of Fury")
    m = re.search(r"for (\d+) sec", spell_text(seal)) if seal else None
    if m:
        a["SEAL_DUR"] = V(float(m.group(1)), T)
    for key, name in consts["spellbook"]["costs"].items():
        sp = book.get(name)
        if sp:
            logc = lv.get(f"cast|{name}|log_cost")
            a[key] = V(mana_cost(sp), S, note=(f"{sp.get('rank') or ''} spellbook cost; the combat log shows {logc}, "
                                                f"its cost before talent discounts").strip() if logc else sp.get("rank"))
    ss = tal.get("Shield Specialization")
    if ss:
        m = re.search(r"restore (\d+)% of your maximum Mana", ss[1])
        if m:
            chk = lv.get("ss_refund_log")
            a["SS_REFUND"] = V(int(m.group(1)) / 100, T, note=f"the logs show {chk:.4f} of max mana per proc" if chk else None)
        m = re.search(r"once every (\d+(?:\.\d+)?) sec", ss[1])
        if m:
            a["SS_ICD"] = V(float(m.group(1)), T)
    logv("MANA_SPRING", nd=3, note="mana per second from Mana Spring in the pulls")
    logv("T_PULL", nd=1, note="mean pull length, s")
    logv("PULL_INTERVAL", nd=1, note="mean time from a pull's start to the next one's in the same log, gaps capped at "
         f"{(consts.get('export') or {}).get('pull_gap_cap_s', 600)} s")
    logv("START_MANA", nd=3, note="mean mana at the start of a pull, as a share of max")
    return a


def ability_checks(lv, tips, coefs, consts):
    """Per ability: what the logs show next to what the tooltip says, at the pulls' level."""
    out, pl = {}, lv.get("pull_level")
    for name, keys in (consts.get("abilities") or {}).items():
        t = tips.get(name) or {}
        n = lv.get(f"{name}|hits")
        r = dict(hits=n, attempts=lv.get(f"{name}|attempts"), coefficient=dict(coefs[name]))
        if n:
            r.update(mean_sp=rnd(lv[f"{name}|mean_sp"], 1), mean_dealt=rnd(lv[f"{name}|mean"], 2),
                     mean_base=rnd(lv[f"{name}|base_mean"], 2), dealt_minus_base=rnd(lv.get(f"{name}|extra"), 3),
                     sp_range=lv.get(f"{name}|sp_range"), other_frac=rnd(lv.get(f"{name}|other_frac"), 3),
                     weapon_mean=rnd(lv.get(f"{name}|w_mean"), 1))
            if lv.get(f"{name}|fit_coef") is not None:
                r["log_fit"] = dict(base=rnd(lv[f"{name}|fit_base"], 2), coef=rnd(lv[f"{name}|fit_coef"], 4),
                                    se=rnd(lv[f"{name}|fit_se"], 4))
        if t:
            r["tooltip"] = {k: (rnd(v, 4) if isinstance(v, float) else v) for k, v in t.items()}
            b0 = (t.get("base0_by_level") or {}).get(pl)
            if t.get("coef") is not None and n and b0 is not None:
                pred = b0 + t["coef"] * lv[f"{name}|mean_sp"]
                r["tooltip_at_log_sp"] = rnd(pred, 2)
                r["log_base_over_tooltip"] = rnd(lv[f"{name}|base_mean"] / pred, 3) if pred else None
        out[name] = r
    return out


RF_TEXT = re.compile(r"all threat generated by (\d+)%.*?Holy attacks by an additional (\d+)%")


def pull_buff_ids(pull):
    """Recorded start buff IDs, or None if the start state is unavailable."""
    buffs = pull.get("buffs")
    source = pull.get("buffs_source")
    if not isinstance(buffs, (list, dict)) or source == "unknown":
        return None
    if source == "cache" and not buffs and saved_num(pull.get("buffs_age_s")) is None:
        return None
    return set(as_list(buffs))


def pull_buff_names(pull, buff_info, consts):
    """Names of the recorded start buffs, or None if the start state is unavailable."""
    buffs = pull_buff_ids(pull)
    if buffs is None:
        return None
    known_rf = consts["names"].get("righteous_fury_spell_id")
    return {consts["names"]["righteous_fury"] if known_rf is not None and str(sid) == str(known_rf)
            else (buff_info.get(sid) or buff_info.get(str(sid)) or {}).get("name") for sid in buffs}


def rf_mitigation(pairs, consts, buff_info, tooltip):
    """Compare armor-adjusted whole swings by the Righteous Fury state at each swing.

    Use the most recent observation at or before each swing, from native aura events or addon buff reads.
    A cached addon read is dated when it was recorded. Conflicting addon reads at the same time are ambiguous,
    and evidence before the last combat log header cannot establish the current state.
    """
    name, cv = consts["names"]["righteous_fury"], consts["conversions"]
    k0, k1, min_base = cv["ARMOR_K_BASE"], cv["ARMOR_K_PER_LEVEL"], consts["export"]["imp_rf_min_base"]
    groups, pulls, down, unknown = {True: [], False: []}, 0, [], []
    windows = {}
    for a, lp in pairs:
        if lp is None:
            continue
        pulls += 1
        names = pull_buff_names(a, buff_info, consts)
        up = name in names if names is not None else None
        if up is None:
            unknown.append(a.get("id"))
        elif not up:
            down.append(a.get("id"))
        _, states, readings = windows.setdefault(id(lp), (lp, set(), collections.defaultdict(set)))
        states.add(up)
        stamp = saved_num(a.get("start"))
        if a.get("buffs_source") == "cache":
            age = saved_num(a.get("buffs_age_s"))
            stamp = stamp - age if stamp is not None and age is not None and age >= 0 else None
        if up is not None and stamp is not None:
            readings[stamp].add(up)
    mixed = []
    native_swings = unresolved_swings = 0
    for lp, states, readings in windows.values():
        if len(states) > 1:
            mixed.append(dict(log=lp.get("log"), index=lp.get("index")))
        stamps = sorted(readings)
        for amount, base, armor, level, stamp, observed, segment_start in lp.get("_taken") or []:
            if base < min_base:
                continue
            idx = bisect.bisect_right(stamps, stamp) - 1
            addon_time = stamps[idx] if idx >= 0 else None
            if addon_time is not None and segment_start is not None and addon_time < segment_start:
                addon_time = None
            if observed is not None and observed[0] <= stamp and (addon_time is None or observed[0] >= addon_time):
                up = observed[1]
                native_swings += 1
            else:
                candidates = readings.get(addon_time, set())
                up = next(iter(candidates)) if len(candidates) == 1 else None
            if up is None:
                unresolved_swings += 1
                continue
            groups[up].append(amount / base / (1 - armor / (armor + k0 + k1 * level)))
    out = dict(tooltip=tooltip, pulls=pulls, pulls_without_rf=down, pulls_unknown_rf=unknown,
               mixed_log_pulls=mixed, native_state_swings=native_swings, unresolved_state_swings=unresolved_swings)
    for up, qs in groups.items():
        if len(qs) >= 2:
            m, s = statistics.mean(qs), statistics.stdev(qs) / math.sqrt(len(qs))
            out["with_rf" if up else "without_rf"] = dict(ratio=rnd(m, 4), se=rnd(s, 4), n=len(qs),
                                                           reduction=rnd(1 - m, 4))
    w = out.get("with_rf")
    if w:
        out["note"] = (f"swings you took with Righteous Fury up landed at {w['ratio']} +/- {w['se']} of the armor formula "
                       f"({100 * w['reduction']:.1f}% less; Improved Righteous Fury's tooltip says "
                       f"{'nothing' if tooltip is None else f'{100 * tooltip:g}%'}), n = {w['n']}"
                       + (f"; without it {out['without_rf']['ratio']} (n = {out['without_rf']['n']})"
                          if out.get("without_rf") else ""))
    return out


def not_filled(asm):
    """Keys the export doesn't measure, with the reason: fixed modelling choices and values kept from the model."""
    out = {
        "RF": "Whether Righteous Fury's extra Holy threat (RF_HOLY) adds to its bonus to all threat (RF_ALL: x2.7 with "
              "the tooltip's 80% and 90%) or multiplies it (x3.42). The first threat samples beside a log (9 Dec, 13 "
              "solo pulls in Durotar, threat_join.py) read white swings x1.80 and Holy damage x3.42, the multiplying "
              "reading, and the 31 Wailing Caverns pulls of 9 Dec confirm it (Holy 1.92 x physical, 'mult' predicts 1.90 and "
              "'add' 1.50), so the model multiplies.",
        "LAM": "How much threat counts against survival: a choice, not a measurement.",
        "MANA_LIMITED": "Casts limited by mana (v3) or fixed rates (v2): a modelling choice.",
    }
    for k, v in asm.items():
        if v.get("source") == "model":
            out[k] = v["note"]
    return out


# ---------------------------------------------------------------------------
# Model and diff
# ---------------------------------------------------------------------------
def load_model(path=MODEL_PATH):
    """The weights model file at path, loaded as a module."""
    spec = importlib.util.spec_from_file_location("forever_prot_weights_model", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def diff_rows(export, model, tol):
    """Rows (section, key, model, export, change, se, flag, source). The flag is "*" for a change larger than its
    standard error, "new" for a key the model lacks, plus "P" when the model's value predates a patch that changed it."""
    stale = {k for p in ((export.get("checks") or {}).get("patches") or {}).get("model_predates") or []
             for k in p.get("keys") or []}
    rows = []
    for sec in SECTIONS:
        cur = getattr(model, sec)
        new = export[sec]["recorded"] if sec == "CHAR" else export[sec]
        for key in list(cur.keys()) + [k for k in new if k not in cur]:
            old, ent = cur.get(key), new.get(key)
            if ent is None:
                rows.append((sec, key, old, None, None, None, "", "not filled"))
                continue
            v, s = ent["value"], ent.get("se")
            numeric = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (v, old))
            delta = v - old if numeric else None
            if old is None:
                flag = "new"
            elif not numeric:
                flag = "*" if v != old else ""
            elif s:
                flag = "*" if abs(delta) > s else ""
            else:
                flag = "*" if abs(delta) > tol * max(1.0, abs(old)) else ""
            rows.append((sec, key, old, v, delta, s, flag + ("P" if key in stale else ""), ent.get("source")))
    return rows


def print_diff(rows, out=None, patches=None):
    """Print diff_rows as a table, the flagged count, and the patches that changed values after the model's logs."""
    out = out or sys.stdout
    def fmt(x):
        return "-" if x is None else (f"{x:.4g}" if isinstance(x, float) else str(x))

    print("\nDifferences from the values hard-coded in the model (* = a change larger than its standard error, or any"
          "\nchange for a value without one). The model file is not edited.", file=out)
    print(f"  {'':4} {'key':18} {'model':>10} {'export':>10} {'change':>10} {'s.e.':>8}  source", file=out)
    sec = None
    for r in rows:
        if r[0] != sec:
            sec = r[0]
            print(f"  {sec}", file=out)
        print(f"  {r[6]:>4} {r[1]:18} {fmt(r[2]):>10} {fmt(r[3]):>10} {fmt(r[4]):>10} {fmt(r[5]):>8}  {r[7]}", file=out)
    print(f"  {sum(1 for r in rows if r[6].startswith('*'))} flagged.", file=out)
    pre = (patches or {}).get("model_predates") or []
    if pre:
        print(f"  P = the model's value was measured before a patch changed it (the model's numbers come from logs up "
              f"to {patches.get('model_logs_until')}): "
              + "; ".join(f"{p['name']} ({p['date']}): {', '.join(p['keys'])}" for p in pre), file=out)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def build(args, consts, out=None):
    """The export and the loaded model for the selected snapshot and pulls. Prints the selection and notes to out."""
    out = out or sys.stdout
    sv_path = args.sv or consts["paths"]["saved_variables"]
    db = load_sv(sv_path)
    buff_info = db.get("buff_info") or {}
    snaps = snapshots(db)
    snap = pick_snapshot(snaps, args.snapshot)
    restore_slimmed(db, snaps)
    try:
        sel, rule = select_pulls(db, snaps, snap, args, consts)
    except NoPulls as e:
        raise Stop(f"{e}{earlier_snapshot_hint(db, snaps, snap, args, consts)}") from e
    model = load_model(args.model or MODEL_PATH)
    auras = classify_auras(snap, consts, buff_info)          # stops on unknown buffs
    rp, rp_src = ratings_table(snap, consts)
    items = items_section(db, snap, consts, rp)
    st = snap.get("stats") or {}
    for i, raw in zip(items["equipped"], [x for x in as_list(snap.get("equipped")) if isinstance(x, dict)]):
        i["_lines"] = lines_of(raw)
    items["GetShieldBlock"] = saved_num(st.get("GetShieldBlock"))
    items["unit_stat"] = {n: unit_stat(st, k) for k, n in enumerate(STAT_NAMES)}
    tal, book = talents(snap), spellbook(snap)
    ss_m = re.search(r"absorbed by your shield by (\d+)%", tal.get("Shield Specialization", (0, ""))[1])
    items["bv_check"] = block_value_check(items, unit_stat(st, 0), consts, 1 + int(ss_m.group(1)) / 100 if ss_m else 1.0)
    conv = measure_conversions(snaps, snap, consts, buff_info)
    weapon = main_hand(snap, consts, rp)
    unread = unread_aura_evidence(snap, snaps, consts, buff_info, weapon)
    if unread:
        raise Stop(f"snapshot #{snap['id']} lists no auras, but {' and '.join(unread)}. Its auras were probably not read "
                   "(the addon keeps only the auras it could read), so its stats can't be cleared of buffs. Export "
                   "another snapshot with --snapshot (see --list-snapshots).")
    rec = char_recorded(snap, auras)
    bi, removed, kept, sp_check, bi_info = buff_independent(rec, auras, consts, conv, items, weapon)
    tips = tooltip_series(snaps, snap, consts)

    # pulls
    t_from, t_to = sel[0]["start"], max(saved_num(p.get("stop")) or p["start"] for p in sel)
    logs = find_logs(consts, args.logs, t_from, t_to)
    log_pulls, log_meta = parse_logs(logs, consts)
    pairs, rejected = match_pulls(sel, log_pulls, consts["export"]["match_tolerance_s"], consts["pulls"]["min_pull_s"],
                                  consts["export"]["min_match_cover"])
    turned_down = {id(a): why for a, lp, why in rejected}
    if args.min_mobs:
        pairs = [(a, lp) for a, lp in pairs if lp is None or lp["n_attackers"] >= args.min_mobs]
    matched, seen = [], set()
    for a, lp in pairs:
        if lp is not None and (lp["log"], lp["index"]) not in seen:
            seen.add((lp["log"], lp["index"]))
            matched.append(lp)
    no_log = [(a.get("id"), turned_down.get(id(a)) or ("logging was off" if a.get("logging") is False
                                                       else "not in the logs (too short?)"))
              for a, lp in pairs if lp is None]
    print(f"snapshot #{snap['id']} {snap.get('date')} ({snap.get('reason')}), level {level_of(snap)}, "
          f"{(snap.get('header') or {}).get('zone')}", file=out)
    print(f"pulls: {rule}: {len(pairs)} recorded, {len(matched)} found in the combat logs", file=out)
    if bi_info["speed_check"]:
        print(f"  note: {bi_info['speed_check']}", file=out)
    slimmed = slimmed_snapshots(snaps)
    if slimmed:
        print(f"  note: {slimmed['note']}", file=out)
    for pid, why in no_log:
        print(f"  pull #{pid}: {why}", file=out)
    spanned, predates = patches_spanned(sel, consts), model_predates(sel, consts)
    for p in spanned:
        print(f"  note: the pulls span the patch {p['name']} ({p['date']}), which changed {', '.join(p['keys'])}: those "
              f"values mix pulls from before and after it (--since {p['date']} takes only the later ones)", file=out)
    for m in log_meta:
        print(f"  log {m['log']}: {m['pulls']} pulls"
              + (f"; unexpected layouts {m['unexpected_layout']}" if m['unexpected_layout'] else ""), file=out)
    if not matched:
        raise Stop("none of the selected pulls is in a combat log (logging was off?), so FIGHT and ASSUMPTIONS can't "
                   f"be measured.{earlier_snapshot_hint(db, snaps, snap, args, consts)}")
    pull_levels = sorted({a.get("level") for a, lp in pairs if lp is not None})
    if pull_levels and pull_levels != [level_of(snap)]:
        print(f"  note: the pulls were at level {pull_levels}, the snapshot is at level {level_of(snap)}", file=out)
    prepare_pulls(pairs, snaps, consts, rp)
    # values from the logs
    absorbs_read, snap_offs, weapon_events = False, {}, {}
    try:
        snap_offs = scan_logs(logs, matched, consts, snaps, weapon_events)
        absorbs_read = True
    except (OSError, ValueError) as e:
        print(f"  note: couldn't read absorbs and per-hit damage from the logs ({e})", file=out)
    addon_by_log = collections.defaultdict(list)
    for addon, log_pull in pairs:
        if log_pull is not None:
            addon_by_log[id(log_pull)].append(addon)
    if absorbs_read:
        weapon_history = {log: weapon_enchant_history(snaps, events, consts) for log, events in weapon_events.items()}
        for lp in matched:
            timeline = weapon_history.get(lp["log"], ([], []))
            lp["_weapon_enchant"] = weapon_enchant_for_pull(lp, addon_by_log[id(lp)], timeline)

    vs_pulls = char_vs_pulls(snap, auras, pairs, consts, buff_info, snaps)
    if (vs_pulls["snapshot_only"] or vs_pulls["pulls_only"] or vs_pulls["weapon_enchants"]
            or set(vs_pulls["weapon_enchants_at_log_start"]) != {"unknown"}
            or vs_pulls["pulls_without_snapshot"] or vs_pulls["pulls_with_buff_data"] < vs_pulls["pulls"]
            or any(sid != snap["id"] for sid in vs_pulls["snapshots_in_effect"])):
        print(f"  note: {vs_pulls['text']}", file=out)
    apo = ap_offsets(matched, snap_offs, consts)
    for log, r in apo.items():
        sn, sw = r.get("snapshots"), r.get("swings")
        if sn and max(sn["readings"]) - min(sn["readings"]) > consts["export"]["ap_offset_tolerance"]:
            print(f"  note: {log}: the log's attack power is above the snapshots' by {sorted(sn['readings'])}", file=out)
        if sn and sw and abs(sw["offset"] - sn["median"]) > consts["export"]["ap_offset_se_mult"] * sw["se"] \
                + consts["export"]["ap_offset_tolerance"]:
            print(f"  note: {log}: white swings put the log's attack power {sw['offset']} +/- {sw['se']} above the game's, "
                  f"the snapshots {sn['median']}", file=out)
        if r["used"] is None:
            print(f"  note: {log}: no snapshot nearby and too few white swings to calibrate its attack power; Holy "
                  f"Strike's weapon part leaves its pulls out", file=out)
    for lp in matched:
        lp["_ap_offset"] = apo[lp["log"]]["used"]
        lp["_start_mana"] = start_mana(lp, consts["export"]["start_mana_max_age_s"])
    wpn_m = re.search(r"(\d+)% weapon damage", spell_text(book["Holy Strike"])) if "Holy Strike" in book else None
    cons_tip = tips.get(consts["names"]["consecration"]) or {}
    other_tick = cons_tip.get("other_tick")
    if other_tick is None:
        other_tick = consts["conversions"]["CONS_EXTRA_TARGET_TICK"]
    first4 = cons_tip.get("value_now") or (model.ASSUMPTIONS["CONS_TICK"] + model.ASSUMPTIONS["C_CONS"] * (holy_sp(snap) or 0))
    ctx = dict(absorbs_read=absorbs_read, hstrike_wpn=int(wpn_m.group(1)) / 100 if wpn_m else None,
               cons_split=(other_tick + first4) / 2, cons_other_tick=other_tick,
               ranks_now={k["tooltip"]["spell"]: (book.get(k["tooltip"]["spell"]) or {}).get("rank")
                          for k in (consts.get("abilities") or {}).values() if k.get("tooltip")})
    lv = log_values(matched, consts, ctx)
    ctx["n_mobs"] = max(1, int(round(lv["N_MOBS_mean"] or 1)))
    lv["hstrike_wpn"] = ctx["hstrike_wpn"]
    lv["pull_level"] = statistics.mode([a.get("level") for a, lp in pairs if lp is not None])
    keys = [k for k, v in lv.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and "|x" not in k]
    B = args.bootstrap if args.bootstrap is not None else consts["export"]["bootstrap_samples"]
    samples = bootstrap(matched, consts, ctx, keys, B, consts["export"]["bootstrap_seed"]) if B > 1 else {}
    se = {key: statistics.stdev(values) for key, values in samples.items() if len(values) > 1}
    coefs = choose_coefs(tips, lv, consts, model, bootstrap_errors=se)
    for name, ch in coefs.items():
        mean, mean_sp, base = f"{name}|mean", f"{name}|mean_sp", f"{name}|base"
        if mean in lv:
            lv[base] = lv[mean] - ch["value"] * lv[mean_sp]
        if len(samples.get(mean, [])) > 1:
            se[base] = statistics.stdev(damage - ch["value"] * sp
                                       for damage, sp in zip(samples[mean], samples[mean_sp], strict=True))
    n = len(matched)
    P = f"pulls:n={n}"
    summ = lv["summary"]
    log_res = resistances_in_pulls(snaps, vs_pulls["snapshots_in_effect"])
    fight = {
        "MOB_LVL": V(lv["MOB_LVL"], P, n=lv.get("MOB_LVL|n"), se=rnd(se.get("MOB_LVL"), 2),
                     note="median level of the mobs that attacked you (those whose level the log shows)"),
        "N_MOBS": V(ctx["n_mobs"], P, n=n, note=f"mean attackers per pull {lv['N_MOBS_mean']} (median "
                                                f"{summ.get('attackers_per_pull_median')}), rounded"),
        "MOB_SPEED": V(rnd(lv["MOB_SPEED"], 3), P, n=summ.get("incoming_swings"), se=rnd(se.get("MOB_SPEED"), 3),
                       note=f"N_MOBS / {lv['swings_per_s_all']} swings per second at you, all outcomes (the model rolls "
                            f"misses, dodges and parries itself; {summ.get('swings_per_s_landed')} landed)"),
        "MOB_RAW_HIT": V(lv["MOB_RAW_HIT"], P, n=lv.get("MOB_RAW_HIT|n"), se=rnd(se.get("MOB_RAW_HIT"), 1),
                         note="median pre-mitigation size of the swings that landed"),
        "PHYS_SHARE": V(rnd(lv["PHYS_SHARE"], 3), P, se=rnd(se.get("PHYS_SHARE"), 3),
                        note=f"swing / (swing + {summ.get('nonswing_landed_per_swing')} other damage landed per swing), "
                             f"the model's definition"),
    }
    if lv.get("MOB_ARMOR") is not None:
        fight["MOB_ARMOR"] = V(lv["MOB_ARMOR"], P, se=rnd(se.get("MOB_ARMOR"), 0), note="median armor of the attackers")
    for sch in RES_SCHOOLS:
        if lv.get("MAG_" + sch) is not None:
            fight["MAG_" + sch] = V(rnd(lv["MAG_" + sch], 3), P,
                                    note=f"{sch.lower()} share of the non-swing damage you took (landed + absorbed)")
            if sch in log_res:
                fight["LOG_RES_" + sch] = V(rnd(log_res[sch], 1), "snapshot",
                                            note=f"{sch.lower()} resistance in the snapshots in effect at the pulls "
                                                 "(buffs at snapshot time included)")
    tal_v = talent_values(tal, book, lv, se, n)
    te_check = target_effects_check(matched) if absorbs_read else None
    if te_check and te_check["note"]:
        print(f"  note: {te_check['note']}", file=out)
    imp_rf = rf_mitigation(pairs, consts, buff_info, (tal_v.get("IMP_RF") or {}).get("value"))
    if imp_rf.get("note"):
        print(f"  Improved Righteous Fury: {imp_rf['note']}", file=out)
    if imp_rf["pulls_without_rf"]:
        print(f"  note: Righteous Fury was down at the start of {len(imp_rf['pulls_without_rf'])} of {imp_rf['pulls']} "
              f"pulls ({', '.join(f'#{i}' for i in imp_rf['pulls_without_rf'])}); the model assumes it is always up",
              file=out)
    if imp_rf["pulls_unknown_rf"]:
        print(f"  note: no starting buff data for {len(imp_rf['pulls_unknown_rf'])} pull(s). "
              "The Improved Righteous Fury check uses the log aura events where available.", file=out)
    if imp_rf["mixed_log_pulls"]:
        print(f"  note: {len(imp_rf['mixed_log_pulls'])} log pull(s) matched to addon pulls with different starting "
              "buff states. The check uses the latest unambiguous observation at each swing.", file=out)
    asm = assumption_values(tal, book, lv, se, n, conv, items, auras, consts, model, rec, coefs, tips)
    resolve = resolve_check(matched if absorbs_read else [], snaps, items["sets"], consts["kroldok_resolve"]) \
        if consts.get("kroldok_resolve") else {}
    if resolve.get("equipped") and resolve.get("healing_per_block") is not None:
        zone, values = next((z, v) for z, v in resolve["by_zone"].items() if v["blocks"])
        asm["KROLDOK_HEAL_PER_BLOCK"] = V(resolve["healing_per_block"], f"pulls:n={values['pulls']}",
                                         n=values["blocks"], note=f"{zone}, effective melee-linked Resolve healing")
    bi_over = {"MANA_SPRING": V(0.0, "buff-independent", note="no shaman's Mana Spring"),
               "KINGS": kings_value(kept, "your own")}
    if lv.get("CONST_DPS_self") is not None:
        bi_over["CONST_DPS"] = V(rnd(lv["CONST_DPS_self"], 2), P,
                                 note="without group and weapon oil damage procs (Windfury, Fire Shield, Shadow Oil)")
    per_pull = []
    for lp in sorted(matched, key=lambda p: p["t0"]):
        addon_pulls = addon_by_log[id(lp)]
        ids = [a.get("id") for a in addon_pulls]
        sm, sm_src = lp.get("_start_mana") or (None, None)
        record = dict(addon_ids=ids, log=lp["log"], index=lp["index"], start=lp["start"], zone=lp["zone"],
                      length=lp["duration_s"], start_mana=rnd(sm, 4), start_mana_from=sm_src,
                      n_attackers=lp["n_attackers"], snapshot=lp.get("_snapshot"),
                      swing_interval=rnd(lp.get("_speed"), 3), haste=rnd(lp.get("_haste"), 3))
        if lp.get("_weapon_enchant"):
            record["weapon_enchant"] = lp["_weapon_enchant"]
        spell_power = pull_spell_power(addon_pulls, lp)
        if spell_power is not None:
            record["spell_power_at_start"] = spell_power
        per_pull.append(record)
    for a, lp, why in rejected:           # kept in the list, marked so --per-pull and --gear leave them out
        per_pull.append(dict(addon_ids=[a.get("id")], log=lp["log"], index=lp["index"], start=lp["start"],
                             zone=lp["zone"], length=lp["duration_s"], start_mana=None, n_attackers=lp["n_attackers"],
                             skip=why))
    missing_reasons = dict(no_log)
    for a, lp in pairs:
        if lp is None and id(a) not in turned_down:
            per_pull.append(dict(addon_ids=[a.get("id")], log=None, index=None,
                                 start=dt.datetime.fromtimestamp(a["start"]).isoformat(timespec="milliseconds"),
                                 zone=a.get("zone"), length=a.get("duration"), start_mana=None, n_attackers=None,
                                 skip=missing_reasons[a.get("id")]))
    per_pull.sort(key=lambda r: r["start"])
    pull_state = {}
    for k in ("hp_max", "ap", "sp", "armor", "mana_max"):
        xs = [lp["me_at_start"][k] for lp in matched if lp.get("me_at_start") and lp["me_at_start"].get(k) is not None]
        if xs:
            pull_state[k] = statistics.median(xs)
    for i in items["equipped"]:
        i.pop("_lines", None)
    bv_check = items.pop("bv_check")
    for k in ("GetShieldBlock", "unit_stat"):
        items.pop(k, None)
    export = {
        "schema_version": EXPORT_SCHEMA,
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "exporter": "pipeline/fpl_export.py",
        "sources": {"snapshot": "the addon's snapshot (game API)", "tooltip": "text of a spell, talent, buff or item",
                    "items": "sum over the equipped items", "snapshots:n=K": "fitted across K snapshots",
                    "pulls:n=K": "K combat-log pulls; se = bootstrap over pulls (binomial floor for rates)",
                    "pulls:n=K+tooltip": "a log fit and the tooltips' slope, combined by inverse variance",
                    "constants.yaml": "the constants file", "model": "kept from the model (see not_filled)",
                    "snapshot-minus-buffs": "the snapshot with group, camp, world and consumable buffs taken off",
                    "buff-independent": "a fixed choice for the buff-independent character"},
        "saved_variables": sv_path,
        "snapshot": dict(id=snap.get("id"), date=snap.get("date"), reason=snap.get("reason"), level=level_of(snap),
                         zone=(snap.get("header") or {}).get("zone"), hash=snap.get("hash"),
                         addon_version=snap.get("addon_version")),
        "selection": dict(rule=rule, since=args.since, until=args.until, instance=args.instance, min_mobs=args.min_mobs,
                          addon_pulls=[a.get("id") for a, lp in pairs], not_in_logs=[dict(id=i, why=w) for i, w in no_log],
                          log_pulls=n, logs=log_meta, pull_levels=pull_levels,
                          patches_spanned=[patch_brief(p) for p in spanned]),
        "CHAR": {"recorded": rec, "buff_independent": bi},
        "buffs": {"removed": removed, "kept": kept, "summary": bi_info},
        "buff_independent_overrides": bi_over,
        "FIGHT": fight,
        "TALENTS": tal_v,
        "ASSUMPTIONS": asm,
        "per_pull": per_pull,
        "checks": {"block_value": bv_check, "spell_power": sp_check, "in_pull_state": pull_state,
                   "boss_encounters": boss_sheet_check(matched, snap, rec),
                   "kroldok_resolve": resolve,
                   "char_vs_pulls": vs_pulls,
                   "imp_rf": imp_rf, "target_effects": te_check,
                   "patches": dict(model_logs_until=str(consts.get("model_logs_until")),
                                   model_predates=[patch_brief(p) for p in predates],
                                   spanned=[patch_brief(p) for p in spanned]),
                   "log_attack_power_offset": apo,
                   "slimmed_snapshots": slimmed_snapshots(snaps),
                   "abilities": ability_checks(lv, tips, coefs, consts),
                   "ratings_per_pct": {k: dict(value=rnd(float(v), 3), source=rp_src.get(k)) for k, v in rp.items() if v}},
        "log_summary": summ,
        "items": items,
        "not_filled": not_filled(asm),
    }
    return export, model


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sv", help="SavedVariables file (default: paths.saved_variables in constants.yaml)")
    snapshot_args = ap.add_mutually_exclusive_group()
    snapshot_args.add_argument("--snapshot", type=int, help="snapshot id (default: the latest complete one)")
    snapshot_args.add_argument("--list-snapshots", action="store_true", help="list saved snapshots and their recorded pulls")
    ap.add_argument("--since", help="pulls starting at or after this local time, e.g. 2026-12-09T02:00")
    ap.add_argument("--until", help="pulls starting at or before this local time")
    ap.add_argument("--instance", help="only pulls in this instance (or zone); 'any' = any instance")
    ap.add_argument("--min-mobs", type=int, default=0, help="only logged pulls with at least this many attackers")
    ap.add_argument("--logs", nargs="+", help="explicit combat log files (default: overlapping current and archived logs)")
    ap.add_argument("--out", help="output file (default: inputs/fpl_inputs_<date>.json)")
    ap.add_argument("--no-write", action="store_true", help="don't write the JSON file")
    ap.add_argument("--no-diff", action="store_true", help="don't print the differences from the model")
    ap.add_argument("--bootstrap", type=int, help="bootstrap resamples (default: export.bootstrap_samples)")
    ap.add_argument("--model", help=argparse.SUPPRESS)
    ap.add_argument("--constants", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    consts = load_constants(args.constants)
    try:
        if args.list_snapshots:
            list_snapshots(load_sv(args.sv or consts["paths"]["saved_variables"]), sys.stdout)
            return 0
        export, model = build(args, consts)
    except Stop as e:
        print(f"fpl_export: {e}", file=sys.stderr)
        return 2
    if not args.no_write:
        path = args.out or os.path.join(REPO, consts["paths"]["inputs_dir"],
                                        consts["export"]["output"].format(date=dt.date.today().isoformat()))
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(json_safe(export), fh, indent=1, default=str, allow_nan=False)
        print(f"wrote {path}")
    if not args.no_diff:
        print_diff(diff_rows(export, model, consts["export"]["flag_exact_tolerance"]),
                   patches=(export.get("checks") or {}).get("patches"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
