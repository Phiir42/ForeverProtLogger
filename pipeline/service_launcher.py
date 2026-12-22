"""The PC service's scheduled task runs a copy of this script: `pythonw -E -s service_launcher.py <service folder>`.

It chooses an installed version of the code (version_marks.py) and keeps that version's service running. The copy lies
outside every version with copies of version_marks.py and _paths.py, uses only the standard library and is run by the base
Python, so no update can break it."""
import argparse
from collections.abc import Callable
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.version_marks import HANDOVER, MAX_STARTS, REST_S, SKIP, STEADY_S, STOPPED, UP, marked, may_run, only_one, \
    pick, put_mark, starts

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
START_LIMIT_S = 600         # a start that gives no sign for this long is ended
WAIT_S = 60
# A stopped task's launcher was still there 1.2 s after Windows said that the task had ended (22 December 2026).
LOCK_WAIT_S = 30
SCRIPT = Path("code", "pipeline", "version_service.py")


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


def run_checkout(base: Path) -> int | None:
    """Run the checkout's own service until it ends, when no version can run: a move that was cut short by a restart has no
    installer that puts the earlier task back. The service claims the PC (pc_service.claim), so no version may publish
    until a launcher starts anew. Returns the exit code, or None when the checkout has no service that got that far."""
    settings = json.loads((base / "settings.json").read_text(encoding="utf-8"))
    home = Path(settings["home"])
    script = home / "pipeline" / "fpl_service.py"
    if not script.is_file():
        return None
    scripts = home / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    code = subprocess.run([str(scripts / ("python.exe" if os.name == "nt" else "python")), str(script), "--child",
                           *([] if settings["update"] else ["--no-update"])], cwd=home, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW).returncode
    return code if (home / "inputs" / "auto" / "versions-stopped").exists() else None


class Launcher:
    """The choice of version, and what this process remembers when a mark can't be written."""

    def __init__(self, base: Path, wait: Callable[[float], None] = time.sleep,
                 run: Callable[[Path, Path], tuple[int | None, float]] = run_version,
                 checkout: Callable[[Path], int | None] = run_checkout) -> None:
        self.base, self.wait, self.run, self.checkout = base, wait, run, checkout
        self.gave_up = False
        self.failures = 0
        self.last: Path | None = None
        self.skip: dict[Path, float] = {}

    def once(self) -> None:
        """Choose a version, run it until it ends and note a failure."""
        now = time.time()
        self.skip = {version: until for version, until in self.skip.items() if now < until}
        version = None if self.gave_up else pick(self.base, now, tuple(self.skip))
        # pick() names a version that rests, or that is skipped, when there is no better one. A service that works comes first.
        if version is None or version in self.skip or not may_run(version, now):
            note(self.base, "No installed version can run. Starting the checkout's own service.")
            try:
                code = self.checkout(self.base)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                note(self.base, f"Cannot start it ({type(exc).__name__}): {exc}")
                code = None
            # Once that service has claimed the PC, only a new launcher may start a version.
            self.gave_up = code is not None
            note(self.base, "The checkout has no service that works." if code is None else f"It ended with exit code {code}.")
            if version is None or self.gave_up:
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
        os.environ[SKIP] = ";".join(f"{path.name}={until}" for path, until in self.skip.items())
        try:
            code, lasted = self.run(self.base, version)
        except (OSError, ValueError) as exc:        # ValueError: a mark with damaged text
            note(self.base, f"Cannot start {version.name}: {exc}")
            code, lasted = None, 0
        if code == STOPPED:
            note(self.base, "The checkout's own service runs now; the launcher ended.")
            sys.exit(0)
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


def claim(base: Path) -> None:
    """Let the versions run again: the scheduled task started this process, so the checkout's own service is no longer the
    one in charge (pc_service.claim). Until a version takes over, the checkout stays the owner of the shared results,
    because the version named before is forgotten first. Done once, so a launcher that outlives a return to the
    checkout's service can't claim the PC back."""
    work = Path(json.loads((base / "settings.json").read_text(encoding="utf-8"))["home"]) / "inputs" / "auto"
    if (work / "versions-stopped").exists():
        for name in ("publisher", "versions-stopped"):
            for wait in (0.1, 0.4, 1.5, None):
                try:
                    (work / name).unlink(missing_ok=True)
                    break
                except PermissionError:             # Windows, while another program has the file open
                    if wait is None:
                        raise
                    time.sleep(wait)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", type=Path, help="the service folder")
    base = ap.parse_args().base.resolve()
    if not (base / "versions").is_dir():
        ap.error(f"{base} holds no versions")
    try:
        with only_one(base / "launcher.lock", LOCK_WAIT_S):
            try:
                claim(base)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                note(base, f"Cannot claim the PC for the versions ({type(exc).__name__}): {exc}")
                sys.exit(1)             # the task starts the launcher again
            launcher = Launcher(base)
            while True:
                try:
                    launcher.once()
                except Exception as exc:        # a folder that can't be read now
                    note(base, f"{type(exc).__name__}: {exc}")
                    time.sleep(WAIT_S)
    except BlockingIOError:
        note(base, "Another launcher is running; this one ended.")
        sys.exit(1)                         # the task starts it again, in case that one ends too


if __name__ == "__main__":
    main()
