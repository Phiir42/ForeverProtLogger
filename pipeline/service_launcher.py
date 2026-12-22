"""The PC service's scheduled task runs a copy of this script: `pythonw -I service_launcher.py <service folder>`.

It chooses an installed version of the code and keeps that version's service running. The copy lies outside every version,
imports only the standard library and is run by the base Python, so no update can break it.

    <service folder>/versions/0007-1a2b3c4d5e6f/code/     a clone at that commit
    <service folder>/versions/0007-1a2b3c4d5e6f/marks/    what happened to it, one file each
    <service folder>/env/<name>/                          Python environments, shared by versions

A mark is created once and not changed, except `resting`, so ending the PC at any moment leaves the marks readable:

    ready      its checks passed; the text names its environment
    start-N    the launcher started it for the Nth time before it was confirmed
    confirmed  its service checked the PC's data and settings and may now publish results
    rejected   its tests failed
    resting    confirmed, but its last starts failed; tried again REST_S after the file was written
    removed    its code is gone or being deleted

The newest version that may run is chosen, so a new version that can't start gives way to the one before it."""
import argparse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_STARTS = 3
REST_S = 4 * 3600           # a judgement: a fault outside the version has probably passed, and a try takes minutes
START_LIMIT_S = 300         # a start that gives no sign for this long is ended
STEADY_S = 600              # a service that ran this long did not fail to start
WAIT_S = 60
HANDOVER = 3                # the service's exit code when another version should run
UP = "up"                   # the service writes its process number to this file once it is confirmed
SCRIPT = Path("code", "pipeline", "version_service.py")


def marked(version: Path, mark: str) -> bool:
    return (version / "marks" / mark).exists()


def put_mark(version: Path, mark: str, text: str = "") -> None:
    """Create or replace a mark. It appears under its name only with its whole text. Raises OSError."""
    folder = version / "marks"
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f".{mark}.{os.getpid()}"
    with part.open("w", encoding="utf-8") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    os.replace(part, folder / mark)


def recent(path: Path, now: float) -> bool:
    """Whether the file was written in the last REST_S. A time in the future, after a clock change, doesn't count."""
    try:
        return 0 <= now - path.stat().st_mtime < REST_S
    except OSError:
        return False


def number(version: Path) -> int:
    first = version.name.partition("-")[0]
    return int(first) if first.isdigit() else 0


def versions(base: Path) -> list[Path]:
    """Every version folder, newest first."""
    try:
        found = [path for path in (base / "versions").iterdir() if number(path)]
    except FileNotFoundError:
        return []
    return sorted(found, key=number, reverse=True)


def starts(version: Path) -> int:
    n = 0
    while marked(version, f"start-{n + 1}"):
        n += 1
    return n


def may_run(version: Path, now: float) -> bool:
    if not marked(version, "ready") or marked(version, "rejected") or marked(version, "removed"):
        return False
    if marked(version, "confirmed"):
        return not recent(version / "marks" / "resting", now)
    n = starts(version)
    return n < MAX_STARTS or not recent(version / "marks" / f"start-{n}", now)


def pick(base: Path, now: float, skip: tuple[Path, ...] = ()) -> Path | None:
    """The version to run now: the newest that may run, else the newest confirmed one even while it rests."""
    found = versions(base)
    for version in found:
        if version not in skip and may_run(version, now):
            return version
    for version in found:
        if marked(version, "ready") and marked(version, "confirmed") and not marked(version, "removed"):
            return version
    return None


def python(base: Path, version: Path, windowless: bool = False) -> Path:
    """The interpreter of the environment that the version's ready mark names."""
    env = base / "env" / (version / "marks" / "ready").read_text(encoding="utf-8").strip()
    if os.name == "nt":
        return env / "Scripts" / ("pythonw.exe" if windowless else "python.exe")
    return env / "bin" / "python"


def note(base: Path, message: str) -> None:
    try:
        path = base / "launcher.log"
        if path.exists() and path.stat().st_size > 256 * 1024:
            os.replace(path, base / "launcher.old.log")
        with path.open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


@contextmanager
def only_one(path: Path) -> Iterator[None]:
    """Hold the file's lock, which the system releases when the process ends. BlockingIOError when another holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BlockingIOError(f"{path.name} is held by another process") from exc
        yield


def end_tree(proc: subprocess.Popen[bytes]) -> None:
    """End the process and those it started. On Windows a virtual environment's Python runs the interpreter as a child."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=60,
                           creationflags=NO_WINDOW)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
        proc.wait(30)
    except (OSError, subprocess.SubprocessError):
        pass


def run_version(base: Path, version: Path) -> tuple[int | None, float]:
    """Run the version's service until it ends. Returns its exit code (None when it gave no sign of life in time) and the
    seconds since it came up (0 when it never did). OSError when it can't be started."""
    up = base / UP
    up.unlink(missing_ok=True)
    with (base / "start.log").open("wb") as out:        # what a version that can't even load its modules says
        proc = subprocess.Popen([str(python(base, version)), str(version / SCRIPT), str(base)], cwd=version / "code",
                                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                start_new_session=sys.platform != "win32")
    began = time.monotonic()
    while proc.poll() is None:
        if up.exists():
            began = time.monotonic()
            return proc.wait(), time.monotonic() - began
        if time.monotonic() - began > START_LIMIT_S:
            end_tree(proc)
            return None, 0
        time.sleep(0.2)
    return proc.returncode, 0


class Launcher:
    """The choice of version, and what this process remembers when a mark can't be written."""

    def __init__(self, base: Path, wait: Callable[[float], None] = time.sleep,
                 run: Callable[[Path, Path], tuple[int | None, float]] = run_version) -> None:
        self.base, self.wait, self.run = base, wait, run
        self.failures = 0
        self.last: Path | None = None
        self.skip: dict[Path, float] = {}

    def once(self) -> None:
        """Choose a version, run it until it ends and note a failure."""
        now = time.time()
        self.skip = {version: until for version, until in self.skip.items() if now < until}
        version = pick(self.base, now, tuple(self.skip))
        if version is None:
            note(self.base, "No installed version can run.")
            self.wait(WAIT_S)
            return
        if version != self.last:
            self.last, self.failures = version, 0
        confirmed = marked(version, "confirmed")
        try:
            if not confirmed:
                put_mark(version, f"start-{starts(version) + 1}")
        except OSError as exc:
            # Without the mark a version that always fails would be started for ever.
            note(self.base, f"Not starting {version.name}: {exc}")
            self.skip[version] = now + REST_S
            return
        note(self.base, f"Starting {version.name}.")
        try:
            code, lasted = self.run(self.base, version)
        except OSError as exc:
            note(self.base, f"Cannot start {version.name}: {exc}")
            code, lasted = None, 0
        if code == HANDOVER:
            self.failures = 0
            if pick(self.base, time.time(), tuple(self.skip)) == version:
                self.wait(WAIT_S)
            return
        note(self.base, f"{version.name} ended with exit code {code} after running {lasted:.0f} s.")
        self.failures = 1 if lasted >= STEADY_S else self.failures + 1
        if confirmed and self.failures >= MAX_STARTS:
            self.failures = 0
            try:
                put_mark(version, "resting")
            except OSError:
                self.skip[version] = time.time() + REST_S
            return
        self.wait(WAIT_S if confirmed or lasted else 5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", type=Path, help="the service folder")
    base = ap.parse_args().base.resolve()
    if not (base / "versions").is_dir():
        ap.error(f"{base} holds no versions")
    try:
        with only_one(base / "launcher.lock"):
            launcher = Launcher(base)
            while True:
                try:
                    launcher.once()
                except Exception as exc:        # a folder that can't be read now
                    note(base, f"{type(exc).__name__}: {exc}")
                    time.sleep(WAIT_S)
    except BlockingIOError:
        note(base, "Another launcher is running; this one ended.")


if __name__ == "__main__":
    main()
