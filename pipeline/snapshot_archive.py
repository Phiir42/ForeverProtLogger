"""Keep every character snapshot the PC has read, so the addon can keep only its newest settings.keep_snapshots.

load(sv) reads the save file sv and writes the archive beside it: the snapshots it already held plus every snapshot
of sv, each kept as first archived (the addon later slims old snapshots in the save; the archive keeps them whole).
fpl_sv.load_sv adds the archived snapshots older than the save's oldest when it reads that save file. The refresh
reads its copy of the save with load(), so the archive holds every snapshot before the addon drops it.
"""
import json
import lzma
import os

import fpl_sv


def load(sv):
    """fpl_sv.load_sv(sv), after adding the save's snapshots to the archive beside it."""
    db = fpl_sv.load_sv(sv)
    update(sv, db)
    return db


def update(sv, db=None):
    """Add the snapshots of db (default: the save file sv) to the archive beside sv. Returns the number added."""
    archived = {s["id"]: s for s in fpl_sv.archived_snapshots(sv) if isinstance(s.get("id"), int)}
    added = 0
    for snap in fpl_sv.snapshots(fpl_sv.load_sv(sv) if db is None else db):
        if isinstance(snap.get("id"), int) and snap["id"] not in archived:
            archived[snap["id"]] = snap
            added += 1
    if added:
        path = fpl_sv.archive_path(sv)
        partial = path + ".part"
        with lzma.open(partial, "wt", encoding="utf-8") as fh:
            json.dump([archived[k] for k in sorted(archived)], fh, separators=(",", ":"))
        os.replace(partial, path)
    return added
