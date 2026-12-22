"""Bring the recorded histories (history_files.py) to this version's format when it starts, and take entries back from the
kept copies.

A file in an older format is left to its reader, which decides what it can use. prepare() runs before the service uses the
files and saves a copy of each file whose format differs from its own. An older version then goes back to the last copy in
its own format, and the newer file is kept. The PC can therefore return to an earlier version at any time. When a version
later finds kept copies in its own format, it adds the entries that are missing from its file. A file that can't be parsed is
kept, and the entries of all kept copies in this version's format take its place.

A kept copy must not harm the file in use: only a copy that still has the contents it was saved with is read (its name
holds their hash), and only entries that the file's own readers can use are taken from it (history_readers.py). The rest
stays in the copy.

A change to a format adds a converter for every format from READERS_HANDLE_BELOW on to CONVERTERS; without one a new
version is not confirmed."""
from collections.abc import Callable, Iterator
import copy
import hashlib
import json
import lzma
from pathlib import Path
from typing import Any

from pipeline import history_files as files, history_readers, ownership
from pipeline.generated import remove

JOINED = "joined"           # the subfolder for copies whose usable entries are all in the current file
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


def joinable(a: Any, b: Any, store: files.Store) -> bool:
    return isinstance(a, dict) and isinstance(b, dict) and all(a.get(k) == b.get(k) for k in store.same)


def cleaned(name: str, data: dict, store: files.Store) -> tuple[dict, int]:
    """A kept copy's data with only the entries that the file's readers can use each, and the number of those left out."""
    out, dropped = dict(data), 0

    def pick(group: str, held: Any) -> dict:
        nonlocal dropped
        if not isinstance(held, dict):
            dropped += held is not None
            return {}
        found = {key: entry for key, entry in held.items() if history_readers.usable(name, group, key, entry)}
        dropped += len(held) - len(found)
        return found
    for group in store.groups:
        held = data.get(group)
        if group != "value":
            if group in data:
                out[group] = pick(group, held)
        elif name == files.SNAPSHOTS:
            items = held if isinstance(held, list) else []
            out[group] = [item for item in items if history_readers.usable(name, group, "", item)]
            dropped += len(items) - len(out[group]) + (items is not held)
        else:
            out[group] = {kind: pick(group, texts) for kind, texts in held.items()} if isinstance(held, dict) else {}
            dropped += not isinstance(held, dict)
    return out, dropped


def join(data: dict, extra: dict, store: files.Store) -> int:
    """Add to data the entries only extra has, and return how many."""
    missing = files.entries(extra, store) - files.entries(data, store)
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


def only(data: dict, wanted: set[tuple[str, ...]], store: files.Store) -> dict:
    """The data with only these of its files.entries()."""
    out = dict(data)
    for group in store.groups:
        held = data.get(group)
        if isinstance(held, list):
            out[group] = [item for item in held if (str(item["id"]),) in wanted]
        elif isinstance(held, dict) and group == "value":
            out[group] = {kind: {k: v for k, v in items.items() if (kind, k) in wanted} for kind, items in held.items()}
        elif isinstance(held, dict):
            out[group] = {k: v for k, v in held.items() if (k,) in wanted}
    return out


def added(name: str, data: dict, extra: dict, store: files.Store) -> tuple[dict, int, int]:
    """data with the entries that only extra, a cleaned() copy, has; how many were added; and how many were not, because the
    readers can't use them beside the others. ValueError when they can't use data itself."""
    out = copy.deepcopy(data)
    count = join(out, extra, store)
    if not count or history_readers.fit(name, out):
        return out, count, 0
    if not history_readers.fit(name, data):
        raise ValueError("its readers can't use the present file")
    # Halves instead of single entries, because each trial reads the whole file.
    out, refused = copy.deepcopy(data), 0
    parts = [sorted(files.entries(extra, store) - files.entries(data, store))]
    while parts:
        part = parts.pop()
        trial = copy.deepcopy(out)
        join(trial, only(extra, set(part), store), store)
        if history_readers.fit(name, trial):
            out = trial
        elif len(part) == 1:
            refused += 1
        else:
            parts += [part[len(part) // 2:], part[:len(part) // 2]]
    return out, count - refused, refused


def readable(name: str, found: int) -> bool:
    """Whether this version can bring the older format to its own."""
    return found in CONVERTERS.get(name, {}) or found < READERS_HANDLE_BELOW.get(name, 0)


def copies(work: Path, name: str, number: int) -> Iterator[Path]:
    """The kept copies in format number, newest first."""
    yield from sorted((p for at in ("", JOINED) for p in (files.folder(work, name) / at).glob(f"*.format-{number}.*")
                       if not p.name.endswith(".part")), key=lambda p: p.name, reverse=True)


def intact(path: Path) -> bool:
    """Whether a kept copy still has the contents that files.keep() saved under its name."""
    return path.name.partition(".")[0].endswith("-" + hashlib.sha256(path.read_bytes()).hexdigest()[:12])


def dump(path: Path, data: dict) -> None:
    text = json.dumps(data, allow_nan=False)
    files.write_bytes(path, lzma.compress(text.encode()) if path.suffix == ".xz" else (text + "\n").encode())


def check(work: Path, last_resort: bool = False) -> list[str]:
    """Why this version can't use the files under work, one line each; empty when it can. Changes nothing. last_resort: see
    prepare()."""
    problems = []
    for name, store in files.STORES.items():
        path = work / name
        if not path.is_file():
            continue
        try:
            data = files.load(path)
        except ValueError:
            continue            # restore()
        found = files.format_of(data, store)
        if found > store.format and not last_resort and kept_data(work, name, data) is None:
            problems.append(f"{name} has the newer format {found} and no copy in format {store.format} was kept")
        if found < store.format and not readable(name, found):
            problems.append(f"{name} has format {found} and this version has no converter from it to {store.format}")
    return problems


def load_copy(name: str, path: Path) -> tuple[dict, int] | None:
    """The contents of a kept copy that the readers can use and the number of entries left out; None when it is damaged."""
    try:
        found = files.load(path) if intact(path) else None
    except ValueError:
        return None
    if not isinstance(found, dict):
        return None
    store = files.STORES[name]
    good, dropped = cleaned(name, found, store)
    empty = {**good, **{group: type(good[group])() for group in store.groups if group in good}}
    whole, _, refused = added(name, empty, good, store)
    return whole, dropped + refused


def kept_data(work: Path, name: str, data: Any) -> dict | None:
    """The usable contents of the newest kept copy in this version's format that belongs with data."""
    for path in copies(work, name, files.STORES[name].format):
        found = load_copy(name, path)
        if found and joinable(found[0], data, files.STORES[name]):
            return found[0]
    return None


def join_copy(work: Path, name: str, kept: Path) -> list[str]:
    """Add the entries that only the kept copy holds to the file. When that fails the copy stays where it is and the file
    goes on as it was: a problem with old entries must not keep the service from starting. Returns lines for the log."""
    done, path, store = [], work / name, files.STORES[name]
    try:
        found = load_copy(name, kept)
        if found is None:
            return [f"{name}: the kept copy {kept.name} is damaged and stays unused"]
        (extra, left_out), data = found, files.load(path)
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
        files.replace(kept, kept.parent / JOINED / kept.name)
    except ownership.NotPublisher:
        raise
    except Exception as exc:
        return [f"{path.name}: the kept copy {kept.name} was not joined ({type(exc).__name__}: {exc})"]
    return done


def restore(work: Path, name: str, why: ValueError) -> list[str]:
    """Replace a file that can't be parsed with the newest kept copy, or remove it when there is none: some readers stop at
    such a file, and without it they scan the logs or the save again. Copies that were joined into the file wait again
    first, so prepare() joins them, now or when a reader has written a file that they belong to. Returns lines for the log."""
    path, store = work / name, files.STORES[name]
    files.keep(work, name, "damaged")
    for kept in list(copies(work, name, store.format)):
        if kept.parent.name == JOINED:
            files.replace(kept, files.folder(work, name) / kept.name)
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
        raise files.HistoryError("; ".join(problems))
    done = []
    for name, store in files.STORES.items():
        path = work / name
        if not path.is_file():
            continue
        try:
            data = files.load(path)
        except ValueError as exc:
            done += restore(work, name, exc)
            if not path.is_file():
                continue
            data = files.load(path)
        found = files.format_of(data, store)
        if found != store.format:
            files.keep(work, name, f"format-{found}")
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
