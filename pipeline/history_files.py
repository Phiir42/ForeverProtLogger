"""Keep recorded history whole when the code that reads it changes its file format, in either direction.

Some sessions exist only in these files: the game deletes old combat logs, and the addon drops old snapshots and pulls.
A file in an older format is left to its reader, which decides what it can use. Four rules hold the entries:

- write_json() refuses to replace a file that a newer version of the code wrote, and saves a copy of the old file first
  whenever the new one would hold fewer entries.
- prepare(), which an installed version runs before it uses the files (versions.py), saves a copy of each file whose
  format differs from its own. An older version then goes back to the last copy in its own format, and the newer file
  is kept. The PC can therefore return to an earlier version at any time.
- When a version later finds kept copies in its own format, prepare() adds the entries that are missing from its file.
- A file that can't be parsed is kept, and the entries of all kept copies in this version's format take its place.

A kept copy must not harm the file in use: only a copy that still has the contents it was saved with is read (its name
holds their hash), and only entries that the file's own readers can use are taken from it (history_readers.py). The rest
stays in the copy.

Copies are in inputs/auto/history-kept and are never deleted by the code. A change to a format here adds a converter for
every format from READERS_HANDLE_BELOW on to CONVERTERS; without one a new version is not confirmed."""
from collections.abc import Callable, Iterator
import copy
import datetime as dt
import hashlib
import json
import lzma
import os
from pathlib import Path
from typing import Any, NamedTuple

from pipeline import ownership
from pipeline.generated import remove, replace, write_atomic

KEPT = "history-kept"
JOINED = "joined"           # the subfolder for copies whose usable entries are all in the current file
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
# Each file's format on 22 December 2026. The readers handle every earlier one, and a file without a number (0), themselves:
# they convert it or scan the logs again. Entries whose logs are gone then stay only in the kept copy. The snapshot and
# text archives never had a format 1, and fpl_sv.read_archive refuses it.
READERS_HANDLE_BELOW = {
    "dungeon-history.json": 3, "wisdom.json": 1, "defense.json": 7, "enemy-scan.json": 4, "boss-spell-scan.json": 2,
    "recovery-history.json": 5, "save-copy/recovery-archive.json.xz": 1, "save-copy/snapshot-archive.json.xz": 1,
    "save-copy/text-archive.json.xz": 1,
}
Converter = Callable[[dict], dict]
CONVERTERS: dict[str, dict[int, Converter]] = {}     # {file: {older format: function from the old data to the new}}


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


def joinable(a: Any, b: Any, store: Store) -> bool:
    return isinstance(a, dict) and isinstance(b, dict) and all(a.get(k) == b.get(k) for k in store.same)


def usable(name: str, group: str, key: str, entry: Any) -> bool:
    from pipeline import history_readers        # which import this module
    return history_readers.usable(name, group, key, entry)


def fit(name: str, data: dict) -> bool:
    from pipeline import history_readers
    return history_readers.fit(name, data)


def cleaned(name: str, data: dict, store: Store) -> tuple[dict, int]:
    """A kept copy's data with only the entries that the file's readers can use each, and the number of those left out."""
    out, dropped = dict(data), 0

    def pick(group: str, held: Any) -> dict:
        nonlocal dropped
        if not isinstance(held, dict):
            dropped += held is not None
            return {}
        found = {key: entry for key, entry in held.items() if usable(name, group, key, entry)}
        dropped += len(held) - len(found)
        return found
    for group in store.groups:
        held = data.get(group)
        if group != "value":
            if group in data:
                out[group] = pick(group, held)
        elif name == SNAPSHOTS:
            items = held if isinstance(held, list) else []
            out[group] = [item for item in items if usable(name, group, "", item)]
            dropped += len(items) - len(out[group]) + (items is not held)
        else:
            out[group] = {kind: pick(group, texts) for kind, texts in held.items()} if isinstance(held, dict) else {}
            dropped += not isinstance(held, dict)
    return out, dropped


def join(data: dict, extra: dict, store: Store) -> int:
    """Add to data the entries only extra has, and return how many."""
    missing = entries(extra, store) - entries(data, store)
    for group in store.groups:
        held = extra.get(group)
        if isinstance(held, list):
            mine = [*data.get(group, []), *(i for i in held if isinstance(i, dict) and (str(i.get("id")),) in missing)]
            data[group] = sorted(mine, key=lambda item: item.get("id", 0))
        elif isinstance(held, dict) and group == "value":
            for kind, items in held.items():
                if isinstance(items, dict):
                    data[group].setdefault(kind, {}).update({k: v for k, v in items.items() if (kind, k) in missing})
        elif isinstance(held, dict):
            data.setdefault(group, {}).update({k: v for k, v in held.items() if (k,) in missing})
    return len(missing)


def alone(data: dict, entry: tuple[str, ...], store: Store) -> dict:
    """The data with a single one of its entries()."""
    out = dict(data)
    for group in store.groups:
        held = data.get(group)
        if isinstance(held, list):
            out[group] = [item for item in held if (str(item["id"]),) == entry]
        elif isinstance(held, dict) and group == "value":
            out[group] = {kind: {k: v for k, v in items.items() if (kind, k) == entry} for kind, items in held.items()}
        elif isinstance(held, dict):
            out[group] = {k: v for k, v in held.items() if (k,) == entry}
    return out


def added(name: str, data: dict, extra: dict, store: Store) -> tuple[dict, int, int]:
    """data with the entries that only extra, a cleaned() copy, has; how many were added; and how many were not, because the
    readers can't use them beside the others. ValueError when they can't use data itself."""
    out = copy.deepcopy(data)
    count = join(out, extra, store)
    if not count or fit(name, out):
        return out, count, 0
    if not fit(name, data):
        raise ValueError("its readers can't use the present file")
    out, count, refused = copy.deepcopy(data), 0, 0
    for entry in sorted(entries(extra, store) - entries(data, store)):
        trial = copy.deepcopy(out)
        join(trial, alone(extra, entry, store), store)
        if fit(name, trial):
            out, count = trial, count + 1
        else:
            refused += 1
    return out, count, refused


def readable(name: str, found: int) -> bool:
    """Whether this version can bring the older format to its own."""
    return found in CONVERTERS.get(name, {}) or found < READERS_HANDLE_BELOW.get(name, 0)


def folder(work: Path, name: str) -> Path:
    return work / KEPT / Path(name).name


def copies(work: Path, name: str, number: int) -> Iterator[Path]:
    """The kept copies in format number, newest first."""
    yield from sorted((p for at in ("", JOINED) for p in (folder(work, name) / at).glob(f"*.format-{number}.*")
                       if not p.name.endswith(".part")), key=lambda p: p.name, reverse=True)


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


def intact(path: Path) -> bool:
    """Whether a kept copy still has the contents that keep() saved under its name."""
    return path.name.partition(".")[0].endswith("-" + hashlib.sha256(path.read_bytes()).hexdigest()[:12])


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


def dump(path: Path, data: dict) -> None:
    text = json.dumps(data, allow_nan=False)
    write_bytes(path, lzma.compress(text.encode()) if path.suffix == ".xz" else (text + "\n").encode())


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


def check(work: Path, last_resort: bool = False) -> list[str]:
    """Why this version can't use the files under work, one line each; empty when it can. Changes nothing. last_resort: see
    prepare()."""
    problems = []
    for name, store in STORES.items():
        path = work / name
        if not path.is_file():
            continue
        try:
            data = load(path)
        except ValueError:
            continue            # restore()
        found = format_of(data, store)
        if found > store.format and not last_resort and kept_data(work, name, data) is None:
            problems.append(f"{name} has the newer format {found} and no copy in format {store.format} was kept")
        if found < store.format and not readable(name, found):
            problems.append(f"{name} has format {found} and this version has no converter from it to {store.format}")
    return problems


def load_copy(name: str, path: Path) -> tuple[dict, int] | None:
    """The contents of a kept copy that the readers can use and the number of entries left out; None when it is damaged."""
    try:
        found = load(path) if intact(path) else None
    except ValueError:
        return None
    if not isinstance(found, dict):
        return None
    store = STORES[name]
    good, dropped = cleaned(name, found, store)
    empty = {**good, **{group: type(good[group])() for group in store.groups if group in good}}
    whole, _, refused = added(name, empty, good, store)
    return whole, dropped + refused


def kept_data(work: Path, name: str, data: Any) -> dict | None:
    """The usable contents of the newest kept copy in this version's format that belongs with data."""
    for path in copies(work, name, STORES[name].format):
        found = load_copy(name, path)
        if found and joinable(found[0], data, STORES[name]):
            return found[0]
    return None


def join_copy(work: Path, name: str, kept: Path) -> list[str]:
    """Add the entries that only the kept copy holds to the file. When that fails the copy stays where it is and the file
    goes on as it was: a problem with old entries must not keep the service from starting. Returns lines for the log."""
    done, path, store = [], work / name, STORES[name]
    try:
        found = load_copy(name, kept)
        if found is None:
            return [f"{name}: the kept copy {kept.name} is damaged and stays unused"]
        (extra, left_out), data = found, load(path)
        if not joinable(extra, data, store):
            return []
        data, count, refused = added(name, data, extra, store)
        left_out += refused
        if count:
            dump(path, data)
            done.append(f"{path.name}: added {count} entries that only a kept copy held")
        if left_out:
            done.append(f"{path.name}: {left_out} entries of the kept copy {kept.name} can't be used and stay there")
        (kept.parent / JOINED).mkdir(exist_ok=True)
        replace(kept, kept.parent / JOINED / kept.name)
    except ownership.NotPublisher:
        raise
    except Exception as exc:
        return [f"{path.name}: the kept copy {kept.name} was not joined ({type(exc).__name__}: {exc})"]
    return done


def restore(work: Path, name: str, why: ValueError) -> list[str]:
    """Replace a file that can't be parsed with the newest kept copy, or remove it when there is none: some readers stop at
    such a file, and without it they scan the logs or the save again. Copies that were joined into the file wait again
    first, so prepare() joins them, now or when a reader has written a file that they belong to. Returns lines for the log."""
    path, store = work / name, STORES[name]
    keep(work, name, "damaged")
    for kept in list(copies(work, name, store.format)):
        if kept.parent.name == JOINED:
            replace(kept, folder(work, name) / kept.name)
    for kept in copies(work, name, store.format):
        found = load_copy(name, kept)
        if found is None:
            continue
        dump(path, found[0])
        return [f"{name}: kept the damaged file ({why}) and went back to {kept.name}"]
    remove(path)
    return [f"{name}: kept the damaged file ({why}) and removed it; no usable copy was kept"]


def prepare(work: Path, last_resort: bool = False) -> list[str]:
    """Bring every history file to this version's format without losing an entry; see the module's rules. The caller holds
    the refresh lock. Returns what was done, for the log. Safe to repeat after an interruption at any point: a file is
    replaced only after its copy is saved, and a kept copy counts as joined only after the joined file is written.

    A version refuses a file in a newer format when no usable copy in its own was kept, because the version before can run
    instead. With last_resort there is none: the newer file is kept and the readers begin a new one."""
    problems = check(work, last_resort)
    if problems:
        raise HistoryError("; ".join(problems))
    done = []
    for name, store in STORES.items():
        path = work / name
        if not path.is_file():
            continue
        try:
            data = load(path)
        except ValueError as exc:
            done += restore(work, name, exc)
            if not path.is_file():
                continue
            data = load(path)
        found = format_of(data, store)
        if found != store.format:
            keep(work, name, f"format-{found}")
        if found > store.format:
            older = kept_data(work, name, data)
            if older is None:
                remove(path)
                done.append(f"{name}: kept the newer format {found}; no usable copy in format {store.format} was kept, so a "
                            "new file begins")
                continue
            data = older
            dump(path, data)
            done.append(f"{name}: kept the newer format {found} and went back to the copy in format {store.format}")
        elif found < store.format:
            convert = CONVERTERS.get(name, {}).get(found)
            if convert is None:
                done.append(f"{name}: kept a copy in format {found}; its reader replaces it")
                continue
            data = convert(data)
            dump(path, data)
            done.append(f"{name}: converted format {found} to {store.format}")
        for kept in list(copies(work, name, store.format)):
            if kept.parent.name != JOINED:
                done += join_copy(work, name, kept)
    return done
