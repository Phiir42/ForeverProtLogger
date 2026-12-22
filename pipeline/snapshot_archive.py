"""Keep every character snapshot the PC has read, so the addon can keep only its newest settings.keep_snapshots.

load(sv) reads the save file sv and writes the archive beside it: the snapshots it already held plus every snapshot
of sv, each kept as first archived (the addon later slims old snapshots in the save; the archive keeps them whole).
fpl_sv.load_sv adds the archived snapshots older than the save's oldest when it reads that save file. The refresh
reads its copy of the save with load(), so the archive holds every snapshot before the addon drops it. The texts of
DB.texts go the same way into text-archive.json.xz (fpl_sv.merge_texts), and load_sv adds them back.
"""
import json
import lzma
import os
from pathlib import Path

from pipeline import fpl_sv
from pipeline import history_files


def load(sv: str) -> dict:
    """fpl_sv.load_sv(sv), after adding the save's snapshots to the archive beside it."""
    db = fpl_sv.load_sv(sv)
    update(sv, db)
    return db


def update(sv: str, db: dict | None = None) -> int:
    """Add the snapshots of db (default: the save file sv) to the archive beside sv, and its texts (DB.texts) to the
    text archive beside sv. Returns the number of snapshots added."""
    db = fpl_sv.load_sv(sv) if db is None else db
    archived = {s["id"]: s for s in fpl_sv.archived_snapshots(sv) if isinstance(s.get("id"), int)}
    added = 0
    for snap in fpl_sv.snapshots(db):
        if isinstance(snap.get("id"), int) and snap["id"] not in archived:
            archived[snap["id"]] = snap
            added += 1
    old_format = os.path.isfile(fpl_sv.archive_path(sv)) and not _marked(fpl_sv.archive_path(sv))
    if added or old_format:
        _write(fpl_sv.archive_path(sv), [archived[k] for k in sorted(archived)])
    texts = fpl_sv.archived_text_store(sv)
    merged = fpl_sv.merge_texts(fpl_sv.text_store({"texts": texts}), fpl_sv.text_store(db))
    text_path = fpl_sv.text_archive_path(sv)
    if merged != fpl_sv.text_store({"texts": texts}) or (os.path.isfile(text_path) and not _marked(text_path)):
        _write(text_path, merged)
    return added


def _write(path: str, value: object) -> None:
    history_files.guard(Path(path), dict(format=fpl_sv.ARCHIVE_FORMAT, value=value))
    partial = path + ".part"
    with lzma.open(partial, "wt", encoding="utf-8") as fh:
        json.dump(dict(format=fpl_sv.ARCHIVE_FORMAT, value=value), fh, separators=(",", ":"))
    os.replace(partial, path)


def _marked(path: str) -> bool:
    """Whether the archive at path carries the current format mark (fpl_sv.read_archive)."""
    with lzma.open(path, "rt", encoding="utf-8") as fh:
        return fh.read(len('{"format":')) == '{"format":'
