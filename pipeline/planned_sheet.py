"""The planned character: the sheet that scores and advice use, for you in a group.

CHAR.buff_independent keeps whatever buffs of your own the snapshot was saved with, so it differs between a snapshot
saved with Blessing of Kings and one saved without it. The planned character doesn't: it is the same sheet with your
own Kings on, the group priest's Fortitude on, and every other group, camp, world, consumable and proc buff off.

Recorded pulls, replays and validation use CHAR.recorded, CHAR.buff_independent or the log, never this sheet."""
from bisect import bisect_right
from collections import Counter
from math import ceil, floor
import re

from pipeline.fpl_buffs import stat_mult
from pipeline.fpl_char import with_buffs
from pipeline.fpl_common import STAT_NAMES
from pipeline.fpl_items import spell_text, spellbook
from pipeline.fpl_logvalues import pull_buff_ids
from pipeline.fpl_sv import as_list, helpful_auras, recorded_pulls, saved_num

KINGS = "Blessing of Kings"
FORTITUDE = ("Power Word: Fortitude", "Prayer of Fortitude")
# Your target holds one of your blessings at a time, so Kings takes the place of these two, which change the sheet.
OTHER_BLESSINGS = ("Blessing of Might", "Blessing of Wisdom")
# The rank to plan with is the most common one on this many of your latest pulls that had Fortitude. A judgement:
# under half a dungeon run, so a new rank takes over within a run and one low-level priest's buff doesn't.
FORTITUDE_PULLS = 20


def _is_kings(b):
    return b["name"].removeprefix("Greater ") == KINGS and "stat_mult" in b["effects"]


def own_kings(snap, kept):
    """Kings as a kept buff record: the one the snapshot has, else one from the learned spell's text, or None when
    the character hasn't learned it."""
    worn = next((b for b in kept if _is_kings(b)), None)
    if worn:
        return worn
    spell = spellbook(snap).get(KINGS)
    text = spell_text(spell) if spell else ""
    match = re.search(r"stats by (\d+)%", text, re.I) if isinstance(text, str) else None
    if not spell or not match:
        return None
    return dict(spell_id=spell.get("spell_id"), name=KINGS, rank=spell.get("rank"), kind="self", mine=True,
                source="planned", effects=dict(stat_mult=1 + int(match[1]) / 100), value_source="spellbook",
                notes=["not on the snapshot; the planned character has it"], parts=[])


def newest(snap, pulls):
    """Epoch time of the newest evidence in the export: its snapshot or its latest selected pull."""
    return max([saved_num(snap.get("time")) or 0, *(p["start"] for p in pulls)])


def _entries(table):
    """The values of a saved list, which can come back as a dict when some of it is damaged or missing."""
    return list(table.values()) if isinstance(table, dict) else as_list(table)


def _own_records(db, snaps, snap, until):
    """(pulls, snapshots) of the snapshot's character by `until`, oldest first. The save holds every character of the
    account and a pull doesn't name its own, so a pull belongs to the character of the snapshot before it. Records
    without a usable time are left out; one whose character isn't known counts."""
    def owner(s):
        header = s.get("header")
        guid = header.get("guid") if isinstance(header, dict) else None
        return guid if isinstance(guid, str) else None

    me = owner(snap)
    saved = [s for s in as_list(snaps) if isinstance(s, dict) and (saved_num(s.get("time")) or until + 1) <= until]
    saved.sort(key=lambda s: s["time"])
    known = [(s["time"], owner(s)) for s in saved if owner(s)]
    times = [t for t, _ in known]

    def mine(pull):
        i = bisect_right(times, pull["start"])
        return not (me and i) or known[i - 1][1] == me

    pulls = sorted((p for p in recorded_pulls(db) if p["start"] <= until), key=lambda p: p["start"])
    return [p for p in pulls if mine(p)], [s for s in saved if not me or owner(s) in (me, None)]


def group_fortitude(db, snaps, consts, snap, until):
    """Fortitude as a buff record at the rank your group's priest casts: the most common on the latest pulls that
    recorded it by `until` (epoch), else the latest snapshot's. None without either. Every saved record is read, so
    a damaged ID or time only leaves out itself."""
    ranks = {sid: row for sid, row in (consts.get("buffs") or {}).items()
             if row.get("name") in FORTITUDE and isinstance(row.get("effects"), dict) and row["effects"].get("sta")}

    def best(ids):
        known = [i for i in ids if saved_num(i) is not None and i in ranks]
        return max(known, key=lambda i: ranks[i]["effects"]["sta"], default=None)

    def at_start(pull):
        ids = [i for i in _entries(pull.get("buffs")) if saved_num(i) is not None]
        return best(pull_buff_ids({**pull, "buffs": ids}) or ())

    pulls, saved = _own_records(db, snaps, snap, until)
    seen = [i for i in map(at_start, pulls) if i is not None][-FORTITUDE_PULLS:]
    where = f"the latest {len(seen)} pulls that had it"
    if not seen:
        worn = [best(a.get("spell_id") for a in helpful_auras({"auras": _entries(s.get("auras"))})) for s in saved]
        seen = [i for i in worn if i is not None][-1:]
        where = "the latest snapshot that had it"
    if not seen:
        return None
    # Two spell IDs can give the same Stamina (Fortitude rank 5 and Prayer of Fortitude rank 1).
    points = Counter(ranks[i]["effects"]["sta"] for i in seen)
    newest = {ranks[i]["effects"]["sta"]: n for n, i in enumerate(seen)}
    stamina = max(points, key=lambda v: (points[v], newest[v]))
    sid = seen[newest[stamina]]
    return dict(spell_id=sid, name=ranks[sid]["name"], rank=f"Rank {ranks[sid]['rank']}", kind="group", mine=False,
                source="planned", effects=dict(sta=stamina), value_source="constants.yaml",
                notes=[f"{stamina} Stamina on {points[stamina]} of {where}"], parts=[])


def _points(now, mult):
    """A stat's points before its multiplier. The client shows floor(points x multiplier), so the whole number of
    points can be recovered; a value no whole number gives is divided instead."""
    whole = ceil(now / mult - 1e-9)
    return whole if floor(whole * mult + 1e-9) == now else now / mult


def _deltas(rec, items, auras, removed, kept, added):
    """Each primary stat's change from the sheet, rounded down as the client does."""
    shown = {"str": rec["STR"]["value"], "int": rec["INT"]["value"], "spi": rec["SPI"]["value"],
             "sta": items["unit_stat"].get("sta"), "agi": items["unit_stat"].get("agi")}
    out: dict[str, float | None] = {}
    for n in STAT_NAMES:
        change = (sum(b["effects"].get(k, 0) for b in added for k in (n, "all_stats"))
                  - sum(b["effects"].get(k, 0) for b in removed for k in (n, "all_stats")))
        mult = stat_mult(kept, n)
        if shown[n] is None:
            out[n] = None if n in ("str", "int", "spi") else change * mult
            continue
        out[n] = floor((_points(shown[n], stat_mult(auras, n)) + change) * mult + 1e-9) - shown[n]
    return out


def planned_character(snap, rec, auras, removed, kept, fortitude, consts, conv, items, weapon, armor_reference=None):
    """(CHAR, buffs) of the planned character. `removed` and `kept` are buff_independent's; `fortitude` is
    group_fortitude's record. buffs: kept (your own buffs with Kings), fortitude and dropped (your blessing that Kings
    replaces)."""
    kings = own_kings(snap, kept)
    dropped = [b for b in kept if kings and b["kind"] == "self"
               and b["name"].removeprefix("Greater ") in OTHER_BLESSINGS]
    own = [b for b in kept if b not in dropped]
    if kings and kings not in own:
        own.append(kings)
    added = [fortitude] if fortitude else []
    off = [*removed, *dropped]
    char, _, _ = with_buffs(rec, auras, off, own, consts, conv, items, weapon, armor_reference,
                             deltas=_deltas(rec, items, auras, off, own, added), source="planned")
    return char, dict(kept=own, fortitude=fortitude, dropped=dropped)


def note(buffs):
    """What the export prints about the planned character's buffs."""
    kings = next((b for b in buffs["kept"] if _is_kings(b)), None)
    parts = [("Blessing of Kings, " + ("which the snapshot lacks" if kings["source"] == "planned" else
                                       "as on the snapshot")) if kings else
             "no Blessing of Kings, which the snapshot's spellbook lacks"]
    fortitude = buffs["fortitude"]
    parts.append(f"{fortitude['name']} {fortitude['rank']} ({fortitude['notes'][0]})" if fortitude else
                 "no Fortitude, because no pull or snapshot recorded a rank")
    if buffs["dropped"]:
        parts.append("not " + ", ".join(b["name"] for b in buffs["dropped"]) + ", which Kings replaces")
    return "the planned character: " + "; ".join(parts)
