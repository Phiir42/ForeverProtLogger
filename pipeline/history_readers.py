"""Whether the readers of a history file can use entries from a kept copy (history_files.py).

usable() gives an entry to the functions that read it at the next refresh, so the check can't differ from them. fit() gives
them all entries of a file together, because a reader can fail only where a wrong value meets those of other entries. Both
are asked only when entries are about to be added to a file: the entries of the file in use are left to its readers. This
module imports the readers, which import history_files.py, so that module imports it when it needs it."""
from collections.abc import Callable
import io
import json
from typing import Any

from pipeline import boss_spell_logs, defense_observations, enemy_observations, fpl_logvalues, fpl_sv, history_store, \
    recorded_encounters, recovery, recovery_archive, wisdom_observations


Entries = dict[str, Any]


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fingerprints(entries: Entries) -> bool:
    return all(isinstance(entry["fingerprint"], list) for entry in entries.values())


def _pulls(entries: Entries) -> bool:
    rows = [row for entry in entries.values() for row in entry["rows"]]
    history_store.profiles(rows)
    history_store.scores(rows)
    return _fingerprints(entries) and all(
        isinstance(row["zone"], str) and all(_number(row[k]) for k in ("start", "t0", "t1", "seconds"))
        and all(row[k] is None or _number(row[k]) for k in ("damage", "threat", "end", "mana", "cap")) for row in rows)


def _wisdom(entries: Entries) -> bool:
    history, checks = wisdom_observations.validate(entries, {})
    wisdom_observations.report(dict(sessions=entries, history=history, checks=checks))
    return _fingerprints(entries)


def _defense(entries: Entries) -> bool:
    counts, rows = defense_observations.summarize(entries)
    defense_observations.report(counts, rows)
    return _fingerprints(entries)


def _enemies(entries: Entries) -> bool:
    enemy_observations.unit_rows({key: entry["scan"] for key, entry in entries.items()})
    return _fingerprints(entries)


def _bosses(entries: Entries) -> bool:
    boss_spell_logs.merged(dict(logs=entries))
    return all(_number(entry["size"]) for entry in entries.values())


def _gaps(entries: Entries) -> bool:
    return _fingerprints(entries) and all(recovery._entry_gaps(entry) is not None for entry in entries.values())


def _snapshots(entries: Entries) -> bool:
    # The readers that go through every snapshot, also when another one is chosen for the tables.
    snaps = list(entries.values())
    db = dict(snapshots=snaps, pulls=[])
    fpl_sv.list_snapshots(db, io.StringIO())
    fpl_logvalues.spell_ranks(snaps)
    recorded_encounters.talent_names(db)
    recovery_archive._guid_at(snaps, 0)
    recovery.rates_for(snaps, 0)
    wisdom_observations.speeds(snaps)
    return all(type(snap["id"]) is int for snap in snaps)


def _texts(entries: Entries) -> bool:
    fpl_sv.merge_texts({"item": entries}, {"item": entries})
    return all(isinstance(entry, dict) for entry in entries.values())


CHECKS: dict[tuple[str, str], Callable[[Entries], bool]] = {
    ("dungeon-history.json", "sessions"): _pulls,
    ("wisdom.json", "sessions"): _wisdom,
    ("defense.json", "sessions"): _defense,
    ("defense.json", "legacy_sessions"): lambda entries: all(isinstance(e, dict) for e in entries.values()),  # not read
    ("enemy-scan.json", "logs"): _enemies,
    ("boss-spell-scan.json", "logs"): _bosses,
    ("recovery-history.json", "logs"): _gaps,
    ("save-copy/recovery-archive.json.xz", "pulls"): lambda entries: all(map(recovery_archive._valid, entries.values())),
    ("save-copy/snapshot-archive.json.xz", "value"): _snapshots,
    ("save-copy/text-archive.json.xz", "value"): _texts,
}


def _accepted(name: str, group: str, entries: Entries) -> bool:
    try:
        # The readers write the files without NaN, and some change the entries they are given.
        return CHECKS[name, group](json.loads(json.dumps(entries, allow_nan=False)))
    except Exception:       # whatever a reader raises for them would stop the refresh
        return False


def usable(name: str, group: str, key: str, entry: Any) -> bool:
    """Whether the readers accept the entry under key in the group. It is given twice, because some readers copy the first
    value and calculate with the next."""
    return _accepted(name, group, {key: entry}) and _accepted(name, group, {key: entry, f"{key} again": entry})


def fit(name: str, data: dict) -> bool:
    """Whether the readers accept all entries of the file's data together."""
    for file, group in CHECKS:
        held = data.get(group) if file == name else None
        if isinstance(held, list):
            held = {str(i): entry for i, entry in enumerate(held)}
        parts = held.values() if isinstance(held, dict) and name == "save-copy/text-archive.json.xz" else [held]
        if any(part and not _accepted(name, group, part) for part in parts):
            return False
    return True
