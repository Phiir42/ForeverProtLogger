"""Run a pipeline script and record every file it reads, lists, checks or writes, for step_cache.py.

Usage: step_trace.py MANIFEST SCRIPT [ARGS...]. The script runs in this process as __main__ with sys.argv set to
SCRIPT ARGS, as if started directly (sys.path[0] is pipeline/ either way). An audit hook (sys.addaudithook) sees
each file open, including the imports of Python modules, and each directory listing; os.stat is wrapped to see the
existence checks (os.path.exists, isfile and isdir go through it). On exit MANIFEST holds:

- reads: {path: [hash, size, mtime_ns]} for each file whose contents the script read, hashed when it was first
  opened ([null, null, null] when it didn't exist);
- listed: {directory: hash of its sorted names};
- checked: {path: state} for paths only stat'ed: "missing", "dir" or [size, mtime_ns];
- writes: the files it opened for writing, under the name it moved them to (os.replace);
- untraced: why the run's inputs can't be known (it started a process or opened a socket), or null.

Python's own library is left out: the cache key names the interpreter and the installed packages. A module
imported from its compiled __pycache__ file is recorded as its source file, which Python checked to use it. The modules
of the code that this script loads before its hook are recorded as read, because the traced script gets them without
opening them.
"""
import atexit
import json
import os
from pathlib import Path
import runpy
import stat as stat_mod
import sys
import sysconfig
import threading
from collections.abc import Callable
from typing import Any

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations, ownership
from pipeline.step_cache import MISSING, file_hash, listing_hash

WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
UNTRACED_EVENTS = {"subprocess.Popen": "started a process", "os.system": "started a process",
                   "os.posix_spawn": "started a process", "os.spawn": "started a process",
                   "os.exec": "started a process", "os.startfile": "started a process",
                   "socket.connect": "opened a network connection"}


class Trace:
    def __init__(self, manifest: str):
        self.manifest = os.path.abspath(manifest)
        # path -> [content hash, size, modification time in ns], each None for a file that was missing
        self.reads: dict[str, list[str | int | None]] = {}
        self.listed: dict[str, str | None] = {}         # folder -> listing_hash
        self.checked: dict[str, str | list[int]] = {}   # path -> "missing", "dir" or [size, mtime ns]
        self.writes: set[str] = set()
        self.untraced: str | None = None
        self.local = threading.local()
        stdlib = {sysconfig.get_paths()[k] for k in ("stdlib", "platstdlib")}
        self.skip_prefixes = tuple(os.path.normcase(os.path.abspath(p)) + os.sep for p in stdlib)
        self.real_stat = os.stat
        # Which version may publish decides whether a result is written, and not what is in it.
        self.owner = {os.path.normcase(os.path.abspath(locations.WORK / name))
                      for name in (locations.PUBLISHER, locations.STOPPED, ownership.LOCK)}

    def path(self, value: Any) -> str | None:
        """The normalized absolute path for an audited path argument, or None when it isn't recorded."""
        if isinstance(value, int) or value is None:
            return None
        try:
            path = os.path.normcase(os.path.abspath(os.fsdecode(value)))
        except (TypeError, ValueError):
            return None
        if path.endswith(".pyc"):
            # A module imported from its compiled file: Python checked the source's size and time without
            # opening it, so the source is the input.
            folder, name = os.path.split(path)
            if os.path.basename(folder) != "__pycache__":
                return None
            path = os.path.join(os.path.dirname(folder), name.split(".", 1)[0] + ".py")
        if "__pycache__" in path or path == os.path.normcase(self.manifest) or path in self.owner:
            return None
        if path.startswith(self.skip_prefixes) and "site-packages" not in path:
            return None
        return path

    def hook(self, event: str, args: tuple) -> None:
        if getattr(self.local, "busy", False):
            return
        if event == "open":
            self.local.busy = True
            try:
                self.opened(*args[:3])
            finally:
                self.local.busy = False
        elif event in ("os.listdir", "os.scandir"):
            self.local.busy = True
            try:
                path = self.path("." if args[0] is None else args[0])
                if path and path not in self.listed:
                    try:
                        self.listed[path] = listing_hash(path)
                    except OSError as exc:
                        self.unknown(path, exc)
            finally:
                self.local.busy = False
        elif event == "os.rename":          # os.rename and os.replace: a file written then moved into place
            src, dst = self.path(args[0]), self.path(args[1])
            if src in self.writes:
                self.writes.discard(src)
                if dst:
                    self.writes.add(dst)
        elif event in UNTRACED_EVENTS and self.untraced is None:
            self.untraced = UNTRACED_EVENTS[event]

    def opened(self, value: object, mode: str | None, flags: int) -> None:
        path = self.path(value)
        if path is None:
            return
        if mode is None:            # os.open
            writing = bool(flags & WRITE_FLAGS)
            keeps = not flags & os.O_TRUNC
        else:
            writing = any(c in mode for c in "wax+")
            keeps = "w" not in mode and "x" not in mode
        if path not in self.reads and path not in self.writes and keeps:
            # The first open decides: a file the script reads, appends to or updates depends on what was there.
            self.reads[path] = self.state(path)
        if writing:
            self.writes.add(path)

    def state(self, path: str) -> list[str | int | None]:
        try:
            info = self.real_stat(path)
            return [file_hash(path), info.st_size, info.st_mtime_ns]
        except MISSING:
            pass
        except OSError as exc:
            self.unknown(path, exc)
        return [None, None, None]

    def unknown(self, path: object, exc: OSError) -> None:
        """An input that can't be read now is not a missing one, so nobody knows what the script's result depends on."""
        self.untraced = self.untraced or f"could not read {path} ({exc})"

    def loaded(self) -> None:
        """Record the modules of this code that are loaded already."""
        for module in list(sys.modules.values()):
            file = getattr(module, "__file__", None)
            if file and Path(file).resolve().is_relative_to(locations.CODE):
                self.opened(file, "r", 0)

    def traced_stat(self, value: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        try:
            info = self.real_stat(value, *args, **kwargs)
        except MISSING:
            self.check(value, "missing")
            raise
        except OSError as exc:
            if not getattr(self.local, "busy", False) and self.path(value):
                self.unknown(value, exc)
            raise
        self.check(value, "dir" if stat_mod.S_ISDIR(info.st_mode) else [info.st_size, info.st_mtime_ns])
        return info

    def test(self, path: Any, passes: Callable[[os.stat_result], bool]) -> bool:
        """os.path.exists, isfile and isdir through traced_stat: False for a missing or unusable path."""
        try:
            return passes(self.traced_stat(path))
        except (OSError, ValueError):
            return False

    def check(self, value: object, state: str | list[int]) -> None:
        if getattr(self.local, "busy", False):
            return
        path = self.path(value)
        if path and path not in self.checked:
            self.checked[path] = state

    def save(self) -> None:
        checked = {p: s for p, s in self.checked.items() if p not in self.reads and p not in self.writes}
        data = dict(reads=self.reads, listed=self.listed, checked=checked, writes=sorted(self.writes),
                    untraced=self.untraced)
        self.local.busy = True
        with open(self.manifest, "w", encoding="utf-8") as out:
            json.dump(data, out)


def main() -> None:
    manifest, script = sys.argv[1], sys.argv[2]
    sys.argv = [script, *sys.argv[3:]]
    trace = Trace(manifest)
    trace.loaded()
    atexit.register(trace.save)
    os.stat = trace.traced_stat  # type: ignore[assignment]
    # On Windows some of these call the system directly instead of os.stat; through traced_stat they are recorded.
    os.path.exists = lambda path: trace.test(path, lambda info: True)
    os.path.isfile = lambda path: trace.test(path, lambda info: stat_mod.S_ISREG(info.st_mode))
    os.path.isdir = lambda path: trace.test(path, lambda info: stat_mod.S_ISDIR(info.st_mode))  # type: ignore
    sys.addaudithook(trace.hook)
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
