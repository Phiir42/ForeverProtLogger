"""Whether the readers of a history file accept entries from a kept copy (history_recover.py).

Entries that many scripts read, each other fields, must have the types that their writer gives them. The others are given to
the functions that read every entry at the next refresh: usable() gives them one entry and fit() all entries of a file
together, because a reader can fail only where a wrong value meets those of other entries."""
from collections.abc import Callable
import io
import json
from typing import Any

from pipeline import boss_spell_logs, defense_observations, enemy_observations, fpl_logvalues, fpl_sv, \
    recorded_encounters, recovery, recovery_archive, wisdom_observations


Entries = dict[str, Any]

# Shapes of data after JSON: "number", "text" and "flag", with "?" also null; [x] a list of x; (x, y) a list of exactly
# these; {"*": x} a table with any names; a table's key with "?" can be missing. First what
# history_store.observation() writes. The keys that can be missing came with later scans of the same format. A session
# whose log was gone by then has none of them, and every reader has a value for a missing one.
SECONDS = AMOUNT = "number"
ENEMY_SHAPE = dict(
    id="number", unit="number", name="text", life="number?", armor="number?", hits="number", damage=AMOUNT, peak=AMOUNT,
    spells={"*": "number"}, schools={"*": {"*": AMOUNT}}, resisted={"*": "number"},
    health_events=[(SECONDS, "flag", AMOUNT, AMOUNT)], hp="number?", first=SECONDS, focus="number?", level="number?",
    swing_times=[SECONDS], raw="number?", other=[(SECONDS, AMOUNT)]) | {
    "heals?": [(SECONDS, AMOUNT, "number?")], "corrections?": [("number", AMOUNT)], "sides?": ["flag?"],
    "swing_bases?": ["number?"], "switches?": [SECONDS], "rolls?": "number", "misses?": "number", "offhand?": "flag",
    "magic?": [(SECONDS, AMOUNT)], "contacts?": [SECONDS], "died?": "number?"}
LOST_SHAPE = dict(
    max_hp="number?", start_hp="number?", hits=[(SECONDS, AMOUNT, "number?")], heals=[(SECONDS, AMOUNT, AMOUNT, "number")],
    self_heals=[(SECONDS, "text", AMOUNT, AMOUNT)], casts=[(SECONDS, "text")], before=[(SECONDS, "text")],
    auras=[(SECONDS, "text", "text")], party_hits=[("number", AMOUNT)], deaths=[(SECONDS, "number?")])
PULL_SHAPE = dict(
    start="text", index="number", zone="text", profile="text", seconds=SECONDS, boss_exclusion="text?",
    level="number?", swings="number", raw="number?", t0=SECONDS, t1=SECONDS, duration_s=SECONDS, damage=AMOUNT,
    threat="number?", cap="number?", mana="number?", end="number?", enemies=[ENEMY_SHAPE]) | {
    "supplemental?": {"*": AMOUNT}, "arcs?": {"*": {"*": "number"}}, "other_hits?": [(SECONDS, AMOUNT)],
    "lf?": dict(n="number", damage=AMOUNT, shield=AMOUNT), "ogre_open?": ("number", SECONDS),
    "died?": "flag", "lost?": LOST_SHAPE, "group?": "number", "partner?": "text?"}
# The addon's archived texts (Snap.archive in SnapshotStore.lua) by kind, and the snapshots that first and last showed each.
SEEN = {"first": "number", "first_time?": "number?", "last": "number", "last_time?": "number?", "name?": "text"}
LINES = [{"l": "text", "r?": "text", "c?": "text"}]
TEXT_SHAPES = {
    "item": {**SEEN, "item_string": "text", "lines": LINES},
    "spell": {**SEEN, "spell_id": "number", "rank?": "text", "lines": LINES},
    "talent": {**SEEN, "entry_id": "number", "spell_id?": "number", "rank?": "number", "desc?": "text", "desc_rank?": "text"},
    "aura": {**SEEN, "spell_id": "number", "rank?": "text", "desc?": "text", "lines": LINES}}
SCALARS = {"number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
           "text": lambda v: isinstance(v, str), "flag": lambda v: isinstance(v, bool)}


def has_shape(value: Any, shape: Any) -> bool:
    if isinstance(shape, str):
        return value is None and shape.endswith("?") or SCALARS[shape.removesuffix("?")](value)
    if isinstance(shape, tuple):
        return isinstance(value, list) and len(value) == len(shape) and all(map(has_shape, value, shape))
    if isinstance(shape, list):
        return isinstance(value, list) and all(has_shape(v, shape[0]) for v in value)
    if not isinstance(value, dict):
        return False
    if "*" in shape:
        return all(has_shape(v, shape["*"]) for v in value.values())
    return all(has_shape(value[name], inner) if (name := key.removesuffix("?")) in value else name != key
               for key, inner in shape.items())


def session(entry: Any) -> bool:
    """Whether an entry of dungeon-history.json holds what history_store.scan() writes."""
    return (isinstance(entry, dict) and isinstance(entry.get("fingerprint"), list)
            and has_shape(entry.get("rows"), [PULL_SHAPE])
            and all(len(e.get(name, e["swing_times"])) == len(e["swing_times"]) for row in entry["rows"]
                    for e in row["enemies"] for name in ("sides", "swing_bases"))
            and all("misses" in e or "rolls" not in e for row in entry["rows"] for e in row["enemies"]))


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fingerprints(entries: Entries) -> bool:
    return all(isinstance(entry["fingerprint"], list) for entry in entries.values())


def _pulls(entries: Entries) -> bool:
    return all(map(session, entries.values()))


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
    held = [recovery.entry_gaps(entry) for entry in entries.values()]
    if None in held:
        return False
    # The report covers the gaps in dungeons without a fight, with a mana regeneration when a snapshot has one.
    snaps = [dict(time=1, stats=dict(GetManaRegen=[2.0, 1.0]))]
    recovery.report(recovery.analyse([gap for gaps in held for gap in gaps or ()], [], snaps))
    return _fingerprints(entries)


def _snapshots(entries: Entries) -> bool:
    # The readers that go through every snapshot, also when another one is chosen for the tables.
    snaps = list(entries.values())
    db = dict(snapshots=snaps, pulls=[])
    fpl_sv.list_snapshots(db, io.StringIO())
    fpl_logvalues.spell_ranks(snaps)
    recorded_encounters.talent_names(db)
    recovery_archive.guid_at(snaps, 0)
    recovery.rates_for(snaps, 0)
    wisdom_observations.speeds(snaps)
    return all(type(snap["id"]) is int for snap in snaps)


def _texts(kinds: Entries) -> bool:
    # An empty Lua table comes as {}, also where the others are lists.
    return all(has_shape({**entry, "lines": entry.get("lines") or []}, TEXT_SHAPES[kind])
               for kind, entries in kinds.items() for entry in entries.values())


CHECKS: dict[tuple[str, str], Callable[[Entries], bool]] = {
    ("dungeon-history.json", "sessions"): _pulls,
    ("wisdom.json", "sessions"): _wisdom,
    ("defense.json", "sessions"): _defense,
    ("defense.json", "legacy_sessions"): lambda entries: all(isinstance(e, dict) for e in entries.values()),  # not read
    ("enemy-scan.json", "logs"): _enemies,
    ("boss-spell-scan.json", "logs"): _bosses,
    ("recovery-history.json", "logs"): _gaps,
    ("save-copy/recovery-archive.json.xz", "pulls"): lambda entries: all(map(recovery_archive.valid, entries.values())),
    ("save-copy/snapshot-archive.json.xz", "value"): _snapshots,
    ("save-copy/text-archive.json.xz", "value"): _texts,
}


def _accepted(name: str, group: str, entries: Entries) -> bool:
    try:
        # Some readers change the entries they are given. Only the archives (.xz) are written with NaN.
        return CHECKS[name, group](json.loads(json.dumps(entries, allow_nan=name.endswith(".xz"))))
    except Exception:       # whatever a reader raises for them would stop the refresh
        return False


def usable(name: str, group: str, identity: tuple[str, ...], entry: Any) -> bool:
    """Whether the readers accept the entry with this identity in the group. It is given alone and twice, because some
    readers copy the first value and calculate with the next."""
    *kind, key = identity
    given: list[Entries] = [{key: entry}, {key: entry, f"{key} again": entry}]
    return all(_accepted(name, group, {kind[0]: entries} if kind else entries) for entries in given)


def fit(name: str, data: dict) -> bool:
    """Whether the readers accept all entries of the file's data together."""
    for file, group in CHECKS:
        held = data.get(group) if file == name else None
        if isinstance(held, list):
            held = {str(i): entry for i, entry in enumerate(held)}
        if held and not _accepted(name, group, held):
            return False
    return True
