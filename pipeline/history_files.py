"""The recorded histories: their formats, and the rules under which code may replace one of these files.

Some sessions exist only in these files: the game deletes old combat logs, and the addon drops old snapshots and pulls.
write_json() and publish() refuse to replace a file that a newer version of the code wrote, and save a copy of the old file
first whenever the new one would lack some of its entries. The copies are in inputs/auto/history-kept. The code never
deletes or changes one, and only history_recover.py, which nothing starts by itself, takes entries back from them.

A new format gets a new file name (dungeon-history-4.json), and the code that brings it also takes the entries that only the
old file holds. An earlier version that the PC returns to then goes on with its own file. tests/test_history_files.py holds
the names and formats, and tests/test_version_faults.py goes back and forth between two of them."""
import datetime as dt
import hashlib
import json
import lzma
import os
from pathlib import Path
from typing import Any, NamedTuple

from pipeline import child_process
from pipeline.generated import replace, write_atomic

KEPT = "history-kept"
RECOVERED = "history-recovered"
NOTICES = "history-notices"
WRITER = "history.lock"     # held from guard() to the replacement, so that no other process changes the file between them
WAIT_S = 60                 # for another process that writes a history; a judgement


class Store(NamedTuple):
    """A file under inputs/auto: its format number, the key that number is under, and the keys that hold its entries. A
    session in any of the groups counts as held. Entries go from one file to another only when the values under `same` are
    equal: another character's sessions, or times converted with another clock, don't belong in this file."""
    format: int
    key: str
    groups: tuple[str, ...]
    same: tuple[str, ...] = ("guid",)


STORES = {
    "dungeon-history.json": Store(3, "version", ("sessions",)),
    "wisdom.json": Store(1, "version", ("sessions",)),
    "defense.json": Store(7, "version", ("sessions", "legacy_sessions")),
    "enemy-scan.json": Store(4, "version", ("logs",)),
    "boss-spell-scan.json": Store(2, "version", ("logs",), ()),
    "recovery-history.json": Store(5, "version", ("logs",), ("guid", "clock")),
    "save-copy/recovery-archive.json.xz": Store(1, "format", ("pulls",), ()),
    "save-copy/snapshot-archive.json.xz": Store(2, "format", ("value",), ()),
    "save-copy/text-archive.json.xz": Store(2, "format", ("value",), ()),
}


class HistoryError(OSError):
    """The history can't be used without losing part of it; nothing was changed."""


def load(path: Path) -> Any:
    """The file's data. ValueError when it can't be parsed, FileNotFoundError when there is none, another OSError when it
    can't be read now."""
    try:
        if path.suffix == ".xz":
            with lzma.open(path, "rt", encoding="utf-8") as fh:
                return json.load(fh)
        return json.loads(path.read_text(encoding="utf-8"))
    except (lzma.LZMAError, EOFError) as exc:
        raise ValueError(str(exc)) from exc


def read(path: Path) -> dict:
    """The data of a .json history for a scan that goes on from it: {} when there is no file, or a damaged one, which guard()
    keeps. OSError when it can't be read now, because the scan would then replace it with the logs that are left."""
    try:
        data = load(path)
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def format_of(data: Any, store: Store) -> int:
    """The data's format number, 0 when it has none."""
    found = data.get(store.key) if isinstance(data, dict) else None
    return found if isinstance(found, int) else 0


def items(data: Any, store: Store) -> dict[tuple[str, ...], tuple[str, Any]]:
    """Every entry of the file: {its identity: (the group it is in, the entry)}. Snapshots are a list with ids, whose JSON is
    the identity, so that a damaged id can't stand for a good one; texts are entries by kind."""
    out: dict[tuple[str, ...], tuple[str, Any]] = {}
    for group in reversed(store.groups):        # a session in two groups counts as the first one's
        held = data.get(group) if isinstance(data, dict) else None
        if isinstance(held, list):
            out.update({(json.dumps(item["id"] if isinstance(item, dict) and "id" in item else [item]),): (group, item)
                        for item in held})
        elif isinstance(held, dict) and group == "value":
            out.update({(kind, key): (group, text) for kind, texts in held.items() if isinstance(texts, dict)
                        for key, text in texts.items()})
        elif isinstance(held, dict):
            out.update({(key,): (group, entry) for key, entry in held.items()})
    return out


def folder(work: Path, name: str) -> Path:
    return work / KEPT / Path(name).name


def keep(work: Path, name: str, label: str) -> Path:
    """Save a copy of the file, written completely before it gets its name. The same content is saved once."""
    data = (work / name).read_bytes()
    digest = hashlib.sha256(data).hexdigest()[:12]
    for old in folder(work, name).glob(f"*-{digest}.{label}.*"):
        if not old.name.endswith(".part") and old.read_bytes() == data:
            return old
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%f")
    target = folder(work, name) / f"{stamp}-{digest}.{label}.{Path(name).name}"
    write_bytes(target, data)
    return target


def write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f"{target.name}.{os.getpid()}.part")
    try:
        with part.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        replace(part, target)
    finally:
        part.unlink(missing_ok=True)


def guard(path: Path, new: dict) -> None:
    """Before new replaces the history file at path: raise HistoryError when a newer version wrote it, and keep a copy when
    new lacks some of its entries, or when it has an older format or is damaged, because its entries then can't all be
    compared. OSError when it can't be read, so that a file that is only in use now is not replaced by a scan of the logs
    that are left."""
    path = Path(path)
    name = next((n for n in STORES if Path(n).name == path.name), None)
    if name is None:
        return
    store = STORES[name]
    work = path.parent.parent if "/" in name else path.parent
    name = path.relative_to(work).as_posix()
    try:
        old = load(path)
    except FileNotFoundError:
        return
    except ValueError:
        remember(work, name, "damaged", f"{path.name} was damaged.")
        return
    found = format_of(old, store)
    if found > store.format:
        raise HistoryError(f"{path.name} was written by a newer version (format {found}; this version writes {store.format}). "
                           "It was left as it is.")
    # Identical keys from different characters or clock settings identify different records.
    held = items(old, store).keys()
    same = isinstance(old, dict) and all(old.get(key) == new.get(key) for key in store.same)
    gone = held - items(new, store).keys() if same else set(held)
    if gone or found != store.format:
        remember(work, name, f"format-{found}", f"{path.name} (format {found}): {len(gone)} recorded entries "
                 "are not in the new file.")


def remember(work: Path, name: str, label: str, reason: str) -> None:
    """Save the latest notice for each history before replacement. A failed refresh can retry in another process."""
    copy = keep(work, name, label)
    notice = work / NOTICES / (Path(name).name + ".md")
    write_atomic(notice, f"{reason} Copy kept as {copy.relative_to(work).as_posix()}.\n")


def notices(work: Path) -> list[str]:
    """The latest saved copy of each history on this PC. All copies remain available to history_recover."""
    try:
        return [p.read_text(encoding="utf-8").strip() for p in sorted((work / NOTICES).glob("*.md"))]
    except (OSError, UnicodeError):
        return [f"Cannot read all copy notices. Check {KEPT} for saved histories."]


def report_kept(work: Path, folder: Path | None = None, extra: tuple[str, ...] = ()) -> bool:
    """Include this PC's copies in its refresh report, even when the builder sent the report."""
    lines = [*extra, *notices(work)]
    if not lines:
        return False
    report = (folder or work) / "last-refresh.md"
    try:
        text = report.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = "# Refresh"
    missing = [line for line in lines if line not in text.splitlines()]
    if missing:
        write_atomic(report, text.rstrip() + "\n\n" + "\n".join(missing) + "\n")
    return True


def write_json(path: Path, data: dict, text: str) -> None:
    """Replace the history file at path with text, the JSON of data, under guard()'s rules."""
    with child_process.only_one(Path(path).parent / WRITER, WAIT_S):
        guard(path, data)
        write_atomic(path, text)


def publish(part: str | Path, path: Path, data: dict) -> None:
    """Replace the history file at path with the finished file part, which holds data, under guard()'s rules."""
    with child_process.only_one(Path(path).parent / WRITER, WAIT_S):
        guard(path, data)
        replace(part, path)
