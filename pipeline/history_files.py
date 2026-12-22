"""The recorded histories: their formats, and the rules under which code may replace one of these files.

Some sessions exist only in these files: the game deletes old combat logs, and the addon drops old snapshots and pulls.
write_json() and publish() refuse to replace a file that a newer version of the code wrote, and save a copy of the old file
first whenever the new one would hold fewer entries. history_restore.py brings the files to a version's format when it starts
and takes entries back from the copies.

Copies are in inputs/auto/history-kept and are never deleted by the code."""
import datetime as dt
import hashlib
import json
import lzma
import os
from pathlib import Path
from typing import Any, NamedTuple

from pipeline import ownership
from pipeline.generated import replace, write_atomic

KEPT = "history-kept"
SNAPSHOTS = "save-copy/snapshot-archive.json.xz"


class Store(NamedTuple):
    """A file under inputs/auto: its format number, the key that number is under, and the keys that hold its entries. A
    session in any of the groups counts as held. Two files can be joined only when the values under `same` are equal:
    another character's sessions, or times converted with another clock, don't belong in this file."""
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
    """The file's data. ValueError when it can't be parsed, OSError when it can't be read."""
    try:
        if path.suffix == ".xz":
            with lzma.open(path, "rt", encoding="utf-8") as fh:
                return json.load(fh)
        return json.loads(path.read_text(encoding="utf-8"))
    except (lzma.LZMAError, EOFError) as exc:
        raise ValueError(str(exc)) from exc


def format_of(data: Any, store: Store) -> int:
    """The data's format number, 0 when it has none."""
    found = data.get(store.key) if isinstance(data, dict) else None
    return found if isinstance(found, int) else 0


def entries(data: Any, store: Store) -> set[tuple[str, ...]]:
    """The identity of every entry in the file. Snapshots are a list with ids; texts are entries by kind."""
    out: set[tuple[str, ...]] = set()
    for group in store.groups:
        held = data.get(group) if isinstance(data, dict) else None
        if isinstance(held, list):
            out.update((str(item["id"]),) for item in held if isinstance(item, dict) and "id" in item)
        elif isinstance(held, dict) and group == "value":
            out.update((kind, key) for kind, items in held.items() if isinstance(items, dict) for key in items)
        elif isinstance(held, dict):
            out.update((key,) for key in held)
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
    new lacks some of its entries or it can't be parsed. OSError when it can't be read, so that a file that is only in
    use now is not replaced by a scan of the logs that are left."""
    path = Path(path)
    name = next((n for n in STORES if Path(n).name == path.name), None)
    if name is None or not path.is_file():
        return
    store = STORES[name]
    work = path.parent.parent if "/" in name else path.parent
    name = path.relative_to(work).as_posix()
    try:
        old = load(path)
    except ValueError:
        keep(work, name, "damaged")
        return
    if format_of(old, store) > store.format:
        raise HistoryError(f"{path.name} was written by a newer version (format {format_of(old, store)}; this version "
                           f"writes {store.format}). It was left as it is.")
    if entries(old, store) - entries(new, store):
        keep(work, name, f"format-{format_of(old, store)}")


def write_json(path: Path, data: dict, text: str) -> None:
    """Replace the history file at path with text, the JSON of data, under guard()'s rules."""
    with ownership.permit(path):        # so that no other version changes the file between the two
        guard(path, data)
        write_atomic(path, text)


def publish(part: str | Path, path: Path, data: dict) -> None:
    """Replace the history file at path with the finished file part, which holds data, under guard()'s rules."""
    with ownership.permit(path):
        guard(path, data)
        replace(part, path)
