"""Reuse a refresh step's outputs when nothing it read has changed since an earlier run.

fpl_refresh.step runs each cached script through step_trace.py, which records the files the script read
(Python modules included), the directories it listed, the paths it only checked and the files it wrote. After a
successful run the written files are stored here under a key made of the script, its arguments and the
interpreter. The next run with the same key checks every recorded input against the disk; when all match, the
stored files are written back instead of running the script. A changed module, save, log, export or calibration
file makes the step run again. The outputs are the ones the script wrote, so they are byte-identical to a new run
of a deterministic script.

The build folder's random name is stored as <BUILD>, so a later build's folder matches. The folder of the running code
is stored as <CODE>: each installed version has its own (versions.py), so an entry always compares the files of the code
that runs now, never those of the version that wrote it. A code file the script only checked is compared by its
contents, because each version's copies have new times. Step outputs are written to
<name>.<uuid>.part<ext> files (fpl_refresh.part_outputs); they are stored under their final names.
"""
import functools
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import TypedDict
from uuid import uuid4

from pipeline.generated import remove, replace


VERSION = 2
# The steps worth keeping: each takes from seconds (the export, kept so that its output and so the later steps'
# inputs stay the same) to minutes. advice_data.py is left out: its talent search starts worker processes.
CACHED = {"fpl_export.py", "performance_report.py", "build_item_scores.py", "rotation_report.py", "gear_plan.py"}
KEEP = 6                  # entries kept per script, newest first
BUILD = "<BUILD>"
CODE = "<CODE>"
CODE_ROOT = os.path.normcase(str(Path(__file__).resolve().parents[1]))
MISSING = (FileNotFoundError, NotADirectoryError)      # any other error leaves open what is there, so nothing is reused
# checked(): "missing", "dir", or a file's [size, modification time in ns]
CheckState = str | list[int] | list[str]
Outputs = list[tuple[Path, Path]]      # (part file a step writes, final path)


class Entry(TypedDict):
    """One stored run: the files it wrote and the inputs it read, by path with the build folder as <BUILD>."""
    version: int
    created: float
    stdout: str
    writes: dict[str, str]             # path -> blob digest
    reads: dict[str, str | None]       # path -> content digest, None for a file that was missing
    listed: dict[str, str | None]      # folder -> listing_hash
    checked: dict[str, CheckState]     # path -> checked()


def file_hash(path: str | Path) -> str | None:
    """blake2b of the file's contents, or None when there is none. OSError when it can't be read."""
    digest = hashlib.blake2b(digest_size=20)
    try:
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
    except MISSING:
        return None
    return digest.hexdigest()


def listing_hash(path: str | Path) -> str | None:
    try:
        names = sorted(name for name in os.listdir(path) if name != "__pycache__")
    except MISSING:
        return None
    return hashlib.blake2b("\n".join(names).encode("utf-8", "surrogatepass"), digest_size=20).hexdigest()


@functools.lru_cache(maxsize=1)
def packages() -> list[str]:
    """The installed distributions and their versions: compiled modules such as numpy's are not traced."""
    return sorted(f"{d.metadata['Name']}=={d.version}" for d in importlib.metadata.distributions())


def write_bytes(path: str | Path, data: bytes) -> None:
    """Write data to path through a .part file in the same folder."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{uuid4().hex}.part")
    try:
        part.write_bytes(data)
        replace(part, path)
    finally:
        part.unlink(missing_ok=True)


class StepCache:
    def __init__(self, folder: str | Path, build: str | Path, code: str | Path = CODE_ROOT):
        self.folder = Path(folder)
        self.code = os.path.normcase(os.path.abspath(code))
        self.data = os.path.normcase(str(self.folder.resolve().parents[1]))       # inputs/, not code
        self.build = os.path.normcase(os.path.abspath(build))
        self.hashes_path = self.folder / "hashes.json"
        try:
            found = json.loads(self.hashes_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = None
        self.hashes: dict[str, list] = {path: known for path, known in (found.items() if isinstance(found, dict) else ())
                                        if isinstance(known, list) and len(known) == 3}
        self.hashes_changed = False
        self.lock = threading.Lock()          # a Background step stores beside the main one

    # Paths

    def norm(self, value: object) -> str:
        """A path or argument with this build's folder written as <BUILD> and the code's as <CODE>."""
        text = str(value)
        path = os.path.normcase(os.path.abspath(text)) if os.path.isabs(text) else None
        if path and (path == self.build or path.startswith(self.build + os.sep)):
            return BUILD + path[len(self.build):]
        if path and self.is_code(path):
            return CODE + path[len(self.code):]
        return path or text

    def is_code(self, path: str) -> bool:
        """Whether path is in the code's folder. A checkout holds its own inputs/, which is data."""
        path = os.path.normcase(path)
        inside = path == self.code or path.startswith(self.code + os.sep)
        return inside and path != self.data and not path.startswith(self.data + os.sep)

    def real(self, path: str) -> str:
        for mark, folder in ((BUILD, self.build), (CODE, self.code)):
            if path.startswith(mark):
                return folder + path[len(mark):]
        return path

    # Keys and entries

    def key(self, script: str, args: list) -> str:
        """The entry name for a run of script with args (the final output paths, before part_outputs)."""
        named = [VERSION, sys.executable, sys.version, packages(), os.environ.get("TZ"),
                 os.environ.get("PYTHONHASHSEED"), list(time.tzname), script, [self.norm(a) for a in args]]
        return f"{script}-{hashlib.blake2b(json.dumps(named).encode('utf-8'), digest_size=16).hexdigest()}"

    def entry_path(self, key: str) -> Path:
        return self.folder / "entries" / f"{key}.json"

    def blob_path(self, digest: str) -> Path:
        return self.folder / "blobs" / digest

    def lookup(self, key: str) -> Entry | None:
        """The stored entry for key when every input it recorded is unchanged, else None, also when one can't be read."""
        try:
            entry: Entry = json.loads(self.entry_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        try:
            if entry.get("version") != VERSION or not isinstance(entry["stdout"], str) or not self.unchanged(entry):
                return None
            if not all(self.blob_path(digest).is_file() for digest in entry["writes"].values()):
                return None
        except (OSError, AttributeError, KeyError, TypeError):      # the last three: damaged, yet JSON
            return None
        return entry

    def unchanged(self, entry: Entry) -> bool:
        for path, digest in entry["reads"].items():
            if self.content(self.real(path)) != digest:
                return False
        for path, digest in entry["listed"].items():
            if listing_hash(self.real(path)) != digest:
                return False
        for path, state in entry["checked"].items():
            if self.checked(self.real(path)) != state:
                return False
        return True

    def content(self, path: str) -> str | None:
        """The file's hash, from hashes.json while its size and modification time are the ones hashed."""
        try:
            info = os.stat(path)
        except MISSING:
            return None
        # Installed source copies can share both timestamps and sizes despite a code change.
        if self.is_code(path):
            return file_hash(path)
        known = self.hashes.get(path)
        if known and known[:2] == [info.st_size, info.st_mtime_ns]:
            return known[2]
        digest = file_hash(path)
        self.remember(path, digest, info.st_size, info.st_mtime_ns)
        return digest

    def remember(self, path: str, digest: str | None, size: int | None, mtime_ns: int) -> None:
        if digest is not None and size is not None and not self.is_code(path):
            self.hashes[path] = [size, mtime_ns, digest]
            self.hashes_changed = True

    def checked(self, path: str) -> CheckState:
        try:
            info = os.stat(path)
        except MISSING:
            return "missing"
        if os.path.isdir(path):
            return "dir"
        if self.is_code(path) and (digest := self.content(path)):
            return [digest]
        return [info.st_size, info.st_mtime_ns]

    def recorded(self, path: str, state: CheckState) -> CheckState:
        """The state to store for a path the trace checked: a code file's contents if it is still the file checked."""
        if isinstance(state, list) and self.is_code(path):
            try:
                info = os.stat(path)
            except OSError:
                return state
            if state == [info.st_size, info.st_mtime_ns]:
                return self.checked(path)
        return state

    # Restoring and storing

    def restore(self, entry: Entry, outputs: Outputs) -> None:
        """Write the entry's files back. A step output goes to its part file, which fpl_refresh.step moves into
        place as it does after a run."""
        parts = {self.norm(final): part for part, final in outputs}
        for path, digest in entry["writes"].items():
            target = Path(parts.get(path) or self.real(path))
            target.parent.mkdir(parents=True, exist_ok=True)
            write_bytes(target, self.blob_path(digest).read_bytes())

    def store(self, key: str, manifest: str | Path, outputs: Outputs, stdout: str) -> str | None:
        """Keep the files a successful run wrote (now at their final paths) and its recorded inputs. Returns why the
        run can't be stored, or None."""
        with self.lock:
            try:
                return self._store(key, manifest, outputs, stdout)
            except OSError as exc:
                return f"could not store it ({exc})"

    def _store(self, key: str, manifest: str | Path, outputs: Outputs, stdout: str) -> str | None:
        try:
            trace = json.loads(Path(manifest).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return f"no trace ({exc})"
        if trace.get("untraced"):
            return f"the script {trace['untraced']}"
        finals = {os.path.normcase(os.path.abspath(part)): final for part, final in outputs}
        writes: dict[str, str] = {}
        for path in trace["writes"]:
            real = finals.get(path, path)
            if os.path.isdir(real):
                continue                       # tempfile.NamedTemporaryFile opens the folder that it makes a file in
            try:
                data = Path(real).read_bytes()
            except MISSING:
                continue                       # a temporary file the script removed
            digest = hashlib.blake2b(data, digest_size=20).hexdigest()
            if not self.blob_path(digest).is_file():
                write_bytes(self.blob_path(digest), data)
            writes[self.norm(real)] = digest
        missing = [final.name for part, final in outputs if self.norm(final) not in writes]
        if missing:
            return f"the trace does not show it writing {', '.join(missing)}"
        written = set(trace["writes"])
        reads: dict[str, str | None] = {}
        for path, (digest, size, mtime_ns) in trace["reads"].items():
            if path in written and digest is None:
                continue                       # a file the script created; its absence before is not an input
            reads[self.norm(path)] = digest
            self.remember(path, digest, size, mtime_ns)
        entry = Entry(version=VERSION, created=time.time(), stdout=stdout, writes=writes, reads=reads,
                     listed={self.norm(p): h for p, h in trace["listed"].items()},
                     checked={self.norm(p): self.recorded(p, s) for p, s in trace["checked"].items()})
        self.entry_path(key).parent.mkdir(parents=True, exist_ok=True)
        write_bytes(self.entry_path(key), json.dumps(entry).encode("utf-8"))
        self.prune(key.rsplit("-", 1)[0])
        return None

    def prune(self, script: str) -> None:
        """Keep the newest KEEP entries of script, and the blobs that some entry names."""
        entries = sorted((self.folder / "entries").glob(f"{script}-*.json"), key=lambda p: p.stat().st_mtime,
                         reverse=True)
        for old in entries[KEEP:]:
            remove(old)
        named: set[str] = set()
        for path in (self.folder / "entries").glob("*.json"):
            try:
                named.update(json.loads(path.read_text(encoding="utf-8"))["writes"].values())
            except (OSError, ValueError, KeyError, AttributeError, TypeError):
                continue
        for blob in (self.folder / "blobs").glob("*"):
            if blob.name not in named and not blob.name.endswith(".part"):
                remove(blob)

    def manifest_path(self) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        return self.folder / f"trace-{uuid4().hex}.json"

    def close(self) -> None:
        if self.hashes_changed:
            known = {p: v for p, v in self.hashes.items() if os.path.exists(p)}
            try:
                write_bytes(self.hashes_path, json.dumps(known).encode("utf-8"))
            except OSError:
                pass
