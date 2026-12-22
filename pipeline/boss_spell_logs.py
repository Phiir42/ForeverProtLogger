"""Scan combat logs for the spells creatures cast and the spell damage they dealt to the player: per NPC ID, the
units seen and their seconds in combat, and per spell its casts, the seconds to the first cast and between casts,
hits and misses on the player with the amounts before and after mitigation. Spells that leave no cast event in the
log (Katerina the Cleaner's Grievous Garrote, poison procs) are counted by their uses: the hits, misses and debuffs
the unit landed on any player or pet, one use per USE_GAP seconds, and the uses that reached the player.
boss_spell_build.py reads the scan (inputs/auto/boss-spell-scan.json by default). A log already in the scan is
skipped unless it has grown since.
"""
import csv
import json
import os
from datetime import date
from pathlib import Path

from pipeline import history_files


# Seconds within which one unit's hits and debuffs of one spell on the group are one use: a volley or an area spell
# lands on every target in the same instant (the Alcaz Prison bosses' within 0.1 s), and no logged spell without a
# cast event repeats faster than every 3 seconds.
USE_GAP = 1.0


def _stamp(head):
    day, clock = head.split(" ", 1)
    month, dom, year = day.split("/")
    hh, mm, rest = clock.split(":")
    return (date(int(year), int(month), int(dom)).toordinal() * 86400 + int(hh) * 3600 + int(mm) * 60
            + float(rest.split("-")[0].split("+")[0]))


def _npc(guid):
    parts = guid.split("-")
    return parts[5] if guid.startswith("Creature-") and len(parts) > 6 else None


def _spell_row(npcs, npc, row):
    rec = npcs.setdefault(npc, {"name": None, "units": 0, "life": 0.0, "spells": {}})
    return rec["spells"].setdefault(row[9], {
        "name": row[10], "school": row[11], "start": 0, "success": 0, "hits": 0, "amount": 0, "base": 0,
        "absorbed": 0, "blocked": 0, "resisted": 0, "crits": 0, "aoe": 0, "periodic": 0, "miss": {},
        "first": [], "gaps": [], "hit_list": [], "uses": 0, "uses_me": 0, "use_first": [], "use_gaps": [],
        "applied_me": 0})


def _number(text):
    return int(text) if text not in ("nil", "") else 0


def _use(npcs, npc, row, t, me, seen, uses):
    """Count a hit, miss or debuff of a creature's spell on a player or pet as a use unless the same unit landed the
    spell within USE_GAP seconds."""
    s = _spell_row(npcs, npc, row)
    key = (row[1], row[9])
    prior = uses.get(key)
    if prior is None or t - prior[0] > USE_GAP:
        if prior is not None and t - prior[0] < 120 and len(s["use_gaps"]) < 400:
            s["use_gaps"].append(round(t - prior[0], 2))
        elif prior is None and len(s["use_first"]) < 200:
            s["use_first"].append(round(t - seen[row[1]][0], 2))
        s["uses"] = s.get("uses", 0) + 1
        prior = uses[key] = [t, False]
    if row[5] == me and not prior[1]:
        prior[1] = True
        s["uses_me"] = s.get("uses_me", 0) + 1


def _hit(s, amount, base, absorbed, periodic):
    s["hits"] += 1
    s["amount"] += amount
    s["base"] += base
    s["absorbed"] += absorbed
    s["periodic"] += periodic
    if len(s["hit_list"]) < 300:
        s["hit_list"].append([amount, base, int(periodic)])


def scan_log(path, me, npcs):
    """Add one log's creature spells on the player (me, a GUID) to npcs. Advanced combat logging puts the hit
    amount 11 fields from the end of a damage line, then the amount before mitigation, overkill, school, resisted,
    blocked, absorbed and the critical flag; the last field is ST or AOE."""
    seen: dict[str, list] = {}
    last: dict[tuple[str, str], float] = {}
    uses: dict[tuple[str, str], list] = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "Creature-" not in line:
                continue
            head, _, body = line.partition("  ")
            event = body[:body.find(",")]
            if not (event.startswith(("SPELL_", "RANGE_", "SWING_")) or event == "UNIT_DIED"):
                continue
            row = next(csv.reader([body.rstrip("\n")]))
            t = _stamp(head)
            for guid, name in ((row[1], row[2]), (row[5], row[6])):
                if _npc(guid):
                    unit = seen.setdefault(guid, [t, t, _npc(guid), name])
                    if event != "UNIT_DIED":
                        unit[1] = t
            npc = _npc(row[1])
            if not npc or len(row) < 13:
                continue
            if event in ("SPELL_CAST_START", "SPELL_CAST_SUCCESS"):
                _cast(npcs, npc, row, event, t, seen, last)
                continue
            if row[5].startswith(("Player-", "Pet-")) and (
                    event in ("SPELL_DAMAGE", "SPELL_MISSED", "RANGE_DAMAGE", "RANGE_MISSED")
                    or (event == "SPELL_AURA_APPLIED" and row[12] == "DEBUFF")):
                _use(npcs, npc, row, t, me, seen, uses)
                if event == "SPELL_AURA_APPLIED":
                    if row[5] == me:
                        s = _spell_row(npcs, npc, row)
                        s["applied_me"] = s.get("applied_me", 0) + 1
                    continue
            if row[5] == me:
                _hit_on_me(npcs, npc, row, event)
    for first, end, npc, name in seen.values():
        rec = npcs.setdefault(npc, {"name": None, "units": 0, "life": 0.0, "spells": {}})
        rec.update(name=name, units=rec["units"] + 1, life=rec["life"] + end - first)


def _cast(npcs, npc, row, event, t, seen, last):
    """Count a creature's cast start or success, with the gap since that unit's last success of the spell (under
    120 s) or, for its first, the time since the unit appeared."""
    s = _spell_row(npcs, npc, row)
    s["start" if event == "SPELL_CAST_START" else "success"] += 1
    if event == "SPELL_CAST_SUCCESS":
        key = (row[1], row[9])
        if key in last and t - last[key] < 120 and len(s["gaps"]) < 400:
            s["gaps"].append(round(t - last[key], 2))
        elif key not in last and len(s["first"]) < 200:
            s["first"].append(round(t - seen[row[1]][0], 2))
        last[key] = t


def _hit_on_me(npcs, npc, row, event):
    """Count a creature spell's hit, whole absorb or miss on you."""
    missed = event in ("SPELL_MISSED", "SPELL_PERIODIC_MISSED", "RANGE_MISSED")
    if missed and row[12] == "ABSORB" and len(row) >= 16:
        # A hit absorbed whole (a priest's shield, Light's Fury) is logged as a miss with the amount absorbed
        # and the amount before mitigation: it counts as a hit that landed into the absorb, as the absorbed
        # part of a partly absorbed hit does.
        s = _spell_row(npcs, npc, row)
        base = _number(row[15]) or _number(row[14])
        _hit(s, 0, base, _number(row[14]), event == "SPELL_PERIODIC_MISSED")
    elif event in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "RANGE_DAMAGE"):
        s = _spell_row(npcs, npc, row)
        _hit(s, int(row[-11]), int(row[-10]), _number(row[-5]), event == "SPELL_PERIODIC_DAMAGE")
        s["resisted"] += _number(row[-7])
        s["blocked"] += _number(row[-6])
        s["crits"] += row[-4] == "1"
        s["aoe"] += row[-1] == "AOE"
    elif missed:
        s = _spell_row(npcs, npc, row)
        s["miss"][row[12]] = s["miss"].get(row[12], 0) + 1


# Raised when the scan's layout changes, so that an older scan is rebuilt instead of read with missing counts.
VERSION = 2
# Lists kept per spell, at most this many entries each (they feed medians and quartiles).
LIST_CAP = {"first": 200, "gaps": 400, "use_first": 200, "use_gaps": 400, "hit_list": 300}


def scan(logs, me, out):
    """Scan the logs not yet in the scan file at out, or grown since, and write it. The file keeps each log's counts
    apart ({"version", "logs": {name: {"size", "npcs"}}}), so a log the game is still writing is scanned again alone,
    and a log no longer on disk keeps its counts. Returns the counts of every log in the file merged (merged())."""
    path = Path(out)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if data.get("version") != VERSION:
        data = {"version": VERSION, "logs": {}}
    changed = False
    for log in logs:
        # The archive keeps a copy of a log under "Archive-" plus its name: one session, counted once.
        name, size = os.path.basename(log).removeprefix("Archive-"), os.path.getsize(log)
        if data["logs"].get(name, {}).get("size") == size:
            continue
        npcs: dict[str, dict] = {}
        scan_log(log, me, npcs)
        data["logs"][name] = {"size": size, "npcs": npcs}
        changed = True
    if changed or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        history_files.guard(path, data)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    return merged(data)


def merged(data):
    """{"logs": [names], "npcs": {npc: counts}} summed over the logs of a scan file. A scan of the version 1 layout
    (one "npcs" for all its logs) is returned as it is."""
    if "npcs" in data:
        return data
    npcs: dict[str, dict] = {}
    for log in data["logs"].values():
        for npc, rec in log["npcs"].items():
            into = npcs.setdefault(npc, {"name": rec["name"], "units": 0, "life": 0.0, "spells": {}})
            into["name"] = rec["name"] or into["name"]
            into["units"] += rec["units"]
            into["life"] += rec["life"]
            for sid, spell in rec["spells"].items():
                total = into["spells"].get(sid)
                if total is None:
                    into["spells"][sid] = json.loads(json.dumps(spell))
                    continue
                for key, value in spell.items():
                    if key in LIST_CAP:
                        total[key] = (total.get(key, []) + value)[:LIST_CAP[key]]
                    elif key == "miss":
                        for kind, count in value.items():
                            total["miss"][kind] = total["miss"].get(kind, 0) + count
                    elif isinstance(value, (int, float)) and not isinstance(value, bool):
                        total[key] = total.get(key, 0) + value
    return {"logs": sorted(data["logs"]), "npcs": npcs}
