"""List the kept copies of the recorded histories, and put the entries of one copy back into its file.

history_files.guard() keeps a copy of a history file before one that lacks some of its entries replaces it, and of a damaged
file. Nothing reads these copies by itself: entries come back only when a person runs this script.

    python pipeline/history_recover.py               what each file holds and what each copy could add; changes nothing
    python pipeline/history_recover.py --add COPY    put the entries that only this copy holds into the file

The file's own entries stay as they are. Entries that the file's readers refuse are named and stay in the copy
(history_readers.py). The file as it was is kept as well, so copying that copy over the file takes the addition back. No
copy is ever changed or deleted.

Only the code that publishes results now may change a history. docs/tools/refresh.md gives the commands for a version that
the PC service installed."""
import argparse
import hashlib
import json
import lzma
import os
import uuid
from pathlib import Path
import sys
from typing import Any, NamedTuple

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import history_files as files, history_readers, locations, ownership
from pipeline.checkout_lock import RefreshBusy, checkout_lock


class Refused(Exception):
    """The copy can't be added. Nothing was changed; the text says why."""


class Plan(NamedTuple):
    """What adding a copy does."""
    data: dict              # the file's contents afterwards
    new: list[str]          # the entries that come back
    refused: list[str]      # those that the file's readers can't use
    other: int              # entries that both hold with different contents, where the file's own stay


def copies(work: Path, name: str) -> list[Path]:
    """The kept copies of the file, oldest first."""
    return sorted(path for path in files.folder(work, name).glob("*") if not path.name.endswith(".part"))


def present(path: Path) -> Any | None:
    """The file's contents; None when there is no file or it is damaged."""
    try:
        return files.load(path)
    except (FileNotFoundError, ValueError):
        return None


def put(data: dict, group: str, identity: tuple[str, ...], entry: Any) -> None:
    held = data.setdefault(group, {})
    if isinstance(held, list):              # snapshots, oldest first
        held.append(entry)
        held.sort(key=lambda snapshot: snapshot["id"])
    elif len(identity) == 2:                # texts by kind
        held.setdefault(identity[0], {})[identity[1]] = entry
    else:
        held[identity[0]] = entry


def plan(work: Path, name: str, copy: Path) -> Plan:
    """What the file would hold with the entries that only the copy has. Refused when they can't be added."""
    store = files.STORES[name]
    if not copy.name.partition(".")[0].endswith("-" + hashlib.sha256(copy.read_bytes()).hexdigest()[:12]):
        raise Refused("the copy no longer has the contents it was saved with")
    try:
        extra = files.load(copy)
    except ValueError as exc:
        raise Refused(f"the copy can't be parsed ({exc})") from exc
    data = present(work / name)
    for contents, what in ((extra, "the copy"), (extra if data is None else data, "the file")):
        if files.format_of(contents, store) != store.format:
            raise Refused(f"{what} has format {files.format_of(contents, store)} and this version reads {store.format}")
    if data is None:
        data = {**extra, **{group: [] if isinstance(extra.get(group), list) else {} for group in store.groups}}
    if any(data.get(key) != extra.get(key) for key in store.same):
        raise Refused(f"the copy and the file differ in {' or '.join(store.same)}")
    held, new, refused, other = files.items(data, store), [], [], 0
    try:
        for identity, (group, entry) in files.items(extra, store).items():
            if identity in held:
                other += held[identity][1] != entry
            elif history_readers.usable(name, group, identity, entry):
                put(data, group, identity, entry)
                new.append(" ".join(identity))
            else:
                refused.append(" ".join(identity))
    except (AttributeError, KeyError, TypeError) as exc:
        raise Refused(f"the file is not as its readers expect ({type(exc).__name__}: {exc})") from exc
    if new and not history_readers.fit(name, data) and history_readers.fit(name, present(work / name) or {}):
        raise Refused("the file's readers can't use it together with these entries")
    return Plan(data, new, refused, other)


def add(work: Path, name: str, copy: Path) -> Plan:
    """Put the entries that only the copy holds into the file. OSError when this code may not or can't change it."""
    path = work / name
    with checkout_lock(work), ownership.permit(path):       # no refresh reads or replaces the file meanwhile
        found = plan(work, name, copy)
        if found.new:
            if present(path) is not None:       # guard() keeps a damaged one
                files.keep(work, name, f"format-{files.STORES[name].format}")
            text = json.dumps(found.data).encode("utf-8")
            part = path.with_name(f"{path.name}.{os.getpid()}.part")
            try:
                files.write_bytes(part, lzma.compress(text) if path.suffix == ".xz" else text + b"\n")
                # Between two watcher ticks the builder can still be using the previous history.
                # Invalidate that request before publishing so even an interrupted recovery is safe.
                files.write_atomic(work / files.RECOVERED, uuid.uuid4().hex)
                files.publish(part, path, found.data)
            finally:
                part.unlink(missing_ok=True)
    return found


def described(found: Plan) -> str:
    return (f"{len(found.new)} entries to add" + f", {len(found.refused)} that the readers refuse" * bool(found.refused)
            + f", {found.other} that the file holds with other contents" * bool(found.other))


def listing(work: Path) -> list[str]:
    out = [f"The kept copies are in {work / files.KEPT}."]
    for name, store in files.STORES.items():
        try:
            out.append(f"{name}: {len(files.items(files.load(work / name), store))} entries")
        except FileNotFoundError:
            out.append(f"{name}: no file")
        except (OSError, ValueError) as exc:
            out.append(f"{name}: can't be read ({exc})")
        for copy in copies(work, name):
            try:
                out.append(f"    {copy.name}: {described(plan(work, name, copy))}")
            except (OSError, Refused) as exc:
                out.append(f"    {copy.name}: can't be added: {exc}")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--add", metavar="COPY", help="the name of the kept copy whose missing entries go back into the file")
    wanted, work = parser.parse_args().add, locations.WORK
    if not wanted:
        print("\n".join(listing(work)))
        return 0
    try:
        found = [(name, copy) for name in files.STORES for copy in copies(work, name) if copy.name == Path(wanted).name]
        if not found:
            raise Refused(f"no kept copy has the name {Path(wanted).name}")
        name, copy = found[0]
        done = add(work, name, copy)
    except ownership.NotPublisher as exc:
        print(f"Nothing was changed. {exc} Use that version's copy of this script (docs/tools/refresh.md).", file=sys.stderr)
        return 1
    except (OSError, Refused, RefreshBusy) as exc:
        print(f"Nothing was changed: {exc}", file=sys.stderr)
        return 1
    print(f"{name}: added {len(done.new)} entries.")
    if done.other:
        print(f"{done.other} entries are in both with different contents. The file's own stay.")
    if done.refused:
        print(f"{len(done.refused)} entries can't be used by the file's readers and stay in the copy: {', '.join(done.refused)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
