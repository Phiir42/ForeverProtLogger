"""Keep every between-pull record the PC has read, so a record outlives its pull in the save.

The addon keeps its newest settings.keep_pulls pulls (300 by default) and each pull's `recovery` record goes with it.
update(sv, db) adds the records of db to recovery-archive.json.xz beside the save copy sv, one entry per character
and pull, with the pull's context (level, zone, instance, addon version, the character from the snapshot before it).
pulls(sv, db) gives the archived pulls and the save's own, for recovery.addon_gaps. The archive holds the records as
the addon saved them, so a later reader can parse them again; nothing in it is derived.

Reconciling two copies of one pull's record (repeated refreshes, a reload that saved an unfinished record, another PC's
archive) keeps the more complete one: a closed record before an "open" one, then the one that recorded for longer.
A missing record stays missing: a pull without one has no entry, which a reader must not count as a gap with nothing
in it.

A damaged archive is moved aside to recovery-archive.damaged.json.xz (the newest damaged copy) and rebuilt from the
save, so the readable part of history can still be recovered by hand and a refresh never stops on it.
"""
from __future__ import annotations

import json
import lzma
import os
from pathlib import Path

from pipeline import fpl_sv
from pipeline import history_files
from pipeline.generated import replace

ARCHIVE_NAME = "recovery-archive.json.xz"
DAMAGED_NAME = "recovery-archive.damaged.json.xz"
FORMAT = 1
# The pull fields kept beside each record: where and at what level it was, and which addon wrote it.
CONTEXT = ("id", "start", "stop", "level", "zone", "subzone", "in_instance", "date", "addon_version", "schema_version")


def path(sv) -> Path:
    return Path(os.path.abspath(sv)).parent / ARCHIVE_NAME


def _valid(entry) -> bool:
    return (isinstance(entry, dict) and isinstance(entry.get("recovery"), dict)
            and isinstance(fpl_sv.saved_num(entry.get("start")), (int, float))
            and isinstance(fpl_sv.saved_num(entry.get("stop")), (int, float))
            and (entry.get("guid") is None or isinstance(entry.get("guid"), str)))


def read(file) -> dict:
    """{key: entry} from the archive file; entries that don't read back whole are left out. Raises DAMAGE on a damaged
    file and OSError when it can't be read now or a newer version wrote it."""
    file = Path(file)
    if not file.is_file():
        return {}
    with lzma.open(file, "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, dict) and isinstance(data.get("format"), int) and data["format"] > FORMAT:
        raise history_files.HistoryError(f"{file.name} was written by a newer version (format {data['format']})")
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("pulls"), dict):
        raise ValueError("not a recovery archive")
    return {k: v for k, v in data["pulls"].items() if isinstance(k, str) and _valid(v)}


def _write(file: Path, pulls: dict) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    # Named per process: the background refresh and recovery_report.py may write the same archive.
    partial = file.with_name(f"{file.name}.{os.getpid()}.part")
    with lzma.open(partial, "wt", encoding="utf-8") as fh:
        json.dump(dict(format=FORMAT, pulls=pulls), fh, separators=(",", ":"), sort_keys=True)
    history_files.publish(partial, file, dict(format=FORMAT, pulls=pulls))


def key(guid, start) -> str:
    return f"{guid or '?'}|{float(start):.3f}"


def _guid_at(snaps, start):
    """The character of the newest snapshot taken at or before start, else of the oldest one, else None."""
    best = None
    for s in snaps:
        t = fpl_sv.saved_num(s.get("time"))
        guid = (s.get("header") or {}).get("guid") if isinstance(s.get("header"), dict) else None
        if not isinstance(guid, str) or t is None:
            continue
        if t <= start and (best is None or t >= best[0]):
            best = (t, guid)
        elif best is None:
            best = (-1.0, guid)
    return best[1] if best else None


def entries(db) -> dict:
    """{key: entry} for the save's pulls that carry a recovery record."""
    snaps = fpl_sv.snapshots(db)
    out = {}
    for p in fpl_sv.recorded_pulls(db):
        rec, start, stop = p.get("recovery"), fpl_sv.saved_num(p.get("start")), fpl_sv.saved_num(p.get("stop"))
        if not isinstance(rec, dict) or start is None or stop is None:
            continue
        entry = {k: p[k] for k in CONTEXT if k in p and not isinstance(p[k], (dict, list))}
        instance = p.get("instance")
        if isinstance(instance, dict) and isinstance(instance.get("name"), str):
            entry["instance_name"] = instance["name"]
        entry.update(start=start, stop=stop, guid=_guid_at(snaps, start), recovery=rec)
        out[key(entry["guid"], start)] = entry
    return out


def _rank(entry):
    rec = entry["recovery"]
    ended = fpl_sv.saved_num(rec.get("ended"))
    return (rec.get("why") not in (None, "open"), ended if isinstance(ended, (int, float)) else -1.0)


def merge(old: dict, new: dict) -> tuple[dict, int]:
    """(merged, entries added or replaced): each key keeps the more complete of its two copies (_rank); a tie keeps
    the old copy, so repeating a merge changes nothing."""
    merged, changed = dict(old), 0
    for k, entry in new.items():
        if k not in merged or _rank(entry) > _rank(merged[k]):
            merged[k] = entry
            changed += 1
    return merged, changed


# A file that reads back wrong. An OSError (locked, denied) is a failure to read now, not damage: it propagates, so
# the archive is neither set aside nor replaced by the save's subset.
DAMAGE = (ValueError, EOFError, lzma.LZMAError)


def _load(file: Path) -> dict:
    try:
        return read(file)
    except DAMAGE:
        replace(file, file.with_name(DAMAGED_NAME))
        return {}


def update(sv, db) -> int:
    """Add the save's records to the archive beside sv; returns the entries added or replaced."""
    file = path(sv)
    merged, changed = merge(_load(file), entries(db))
    if changed or not file.is_file():
        _write(file, merged)
    return changed


def absorb(dest_sv, source_file) -> int:
    """Merge the archive file source_file (another PC's, received with a paired build) into the archive beside dest_sv;
    returns the entries added or replaced. A damaged source changes nothing."""
    try:
        incoming = read(source_file)
    except (OSError, ValueError, EOFError, lzma.LZMAError):
        return 0
    file = path(dest_sv)
    merged, changed = merge(_load(file), incoming)
    if changed:
        file.parent.mkdir(parents=True, exist_ok=True)
        _write(file, merged)
    return changed


def pulls(sv, db) -> list[dict]:
    """The archived entries and the save's own, the more complete copy of each, oldest first: pull-like dicts with
    `start`, `stop`, `guid`, the context fields and `recovery`."""
    try:
        archived = read(path(sv)) if sv else {}
    except DAMAGE:
        archived = {}
    merged, _ = merge(archived, entries(db))
    return sorted(merged.values(), key=lambda e: e["start"])
