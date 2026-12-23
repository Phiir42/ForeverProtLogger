"""The PC service's scheduled task runs a copy of this script: `pythonw -E -s service_launcher.py <service folder> <task name>`.

It chooses an installed version of the code (version_marks.py) and keeps that version's service running. The copy lies
outside every version with copies of version_marks.py and _paths.py, uses only the standard library and is run by the base
Python, so no update can break it."""
import argparse
from collections.abc import Callable
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import TypeVar

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.version_marks import HANDOVER, MAX_STARTS, PROBLEM, REST_S, SKIP, STEADY_S, STOPPED, UP, marked, may_run, \
    only_one, pick, put_mark, starts, waiting

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
START_LIMIT_S = 600         # a start that gives no sign for this long is ended
WAIT_S = 60
# A stopped task's launcher was still there 1.2 s after Windows said that the task had ended (22 December 2026).
LOCK_WAIT_S = 30
SCRIPT = Path("code", "pipeline", "version_service.py")
T = TypeVar("T")


class Returned(Exception):
    """The PC was given back to the checkout's own service after this launcher began."""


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
        try:
            came_up = up.stat() is not None
        except OSError:             # no file yet, or Windows doesn't say while the service writes it
            came_up = False
        if came_up:
            began = time.monotonic()
            return proc.wait(), time.monotonic() - began
        if time.monotonic() - began > START_LIMIT_S:
            end_tree(proc)
            return None, 0
        time.sleep(0.2)
    return proc.returncode, 0


def report(base: Path, version: Path | None) -> None:
    """Say in the data folder that no installed version works, and what a person can do. The game shows a red minimap button
    because the service's heartbeat stops. The service that runs next deletes the file (pc_service.clear_problem)."""
    try:
        home = Path(json.loads((base / "settings.json").read_text(encoding="utf-8-sig"))["home"])
        try:
            said = (base / "start.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-15:]
        except OSError:
            said = []
        now = "None is tried again before its rest ends." if version is None else f"The launcher goes on trying: {version.name}."
        text = "\n".join((
            "# The PC service does not run", "",
            f"{time.strftime('%Y-%m-%d %H:%M')}: no installed version starts and keeps running. {now} "
            "The addon and tables in the game stay as they are; they are not refreshed.", "",
            f"What happened: `{base / 'launcher.log'}` and `{home / 'inputs' / 'auto' / 'service.log'}`. "
            "The last start said:", "", "```", *said, "```", "",
            "To repair it, run in PowerShell:", "", "```", f"& '{home / 'tools' / 'install-refresh-task.ps1'}'", "```", "",
            "This makes and tests a new version from the checkout's commit and starts it. When that fails too, the same "
            "command with `-Rollback` returns to the service in the checkout. See docs/tools/refresh.md, "
            '"When no version runs".', ""))
        path = home / "inputs" / "auto" / PROBLEM
        part = path.with_name(f"{path.name}.{os.getpid()}")
        part.write_text(text, encoding="utf-8")
        os.replace(part, path)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        note(base, f"Cannot write {PROBLEM} ({type(exc).__name__}): {exc}")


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
        self.skip = {version: until for version, until in self.skip.items() if waiting(until, now)}
        version = pick(self.base, now, deferred=self.skip)
        if version is None or version in self.skip or not may_run(version, now):
            note(self.base, "No installed version works.")
            report(self.base, version)
        if version is None:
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
            if version in self.skip:
                self.wait(WAIT_S)
            self.skip[version] = now + REST_S
            return
        self.skip.pop(version, None)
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
            if pick(self.base, time.time(), deferred=self.skip) == version:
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


def stopped_file(base: Path) -> Path:
    """versions-stopped, the file with which tools/install-refresh-task.ps1 gives the PC to the checkout's own service. The
    installer writes a new number into it each time, and once more after the task no longer starts a launcher."""
    settings = base / "settings.json"
    try:
        home = Path(json.loads(settings.read_text(encoding="utf-8-sig"))["home"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{settings} is damaged ({type(exc).__name__})") from exc
    return home / "inputs" / "auto" / "versions-stopped"


def returned(base: Path) -> str | None:
    """The text of versions-stopped, None when there is none."""
    path = stopped_file(base)           # missing settings are no answer
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None


TASK_QUERY = r"""
$ErrorActionPreference = 'Stop'
try { $task = Get-ScheduledTask -TaskPath '\' -TaskName $env:FPL_TASK }
catch {
    if ($_.FullyQualifiedErrorId -like 'CmdletizationQuery_NotFound*') { 'checkout'; exit 0 }
    throw
}
if (@($task).Count -ne 1 -or @($task.Actions).Count -ne 1 -or !$task.Actions[0].Execute) { throw 'Unexpected task' }
if ($task.Actions[0].Execute -eq $env:FPL_PYTHON -and $task.Actions[0].Arguments -eq $env:FPL_ACTION) { 'launcher' }
else { 'checkout' }
"""


def check_task(base: Path, task: str) -> None:
    """Only the registered launcher can take back a stopped installation. Retry an unreadable task."""
    action = f'-E -s "{Path(__file__).resolve()}" "{base}" "{task}"'
    env = dict(os.environ, FPL_TASK=task, FPL_PYTHON=sys.executable, FPL_ACTION=action)
    shell = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    answer = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", TASK_QUERY],
                            capture_output=True, timeout=15, creationflags=NO_WINDOW, env=env)
    if answer.returncode or answer.stdout.strip() not in (b"launcher", b"checkout"):
        raise OSError(f"Windows did not identify the action of task {task}")
    if answer.stdout.strip() == b"checkout":
        raise Returned("the scheduled task no longer starts this launcher")


def claim(base: Path, seen: str | None, task: str | None = None) -> None:
    """When the task starts this launcher again, clear the previous return under the installer's publication lock.
    A different token means the checkout took ownership while this launcher waited. Forget the old publisher first
    so the checkout keeps control until a version takes over."""
    if seen is None:
        return              # when the file is there by now, the version's service ends with STOPPED
    work = stopped_file(base).parent
    with only_one(work / "publish.lock", LOCK_WAIT_S):
        now = returned(base)
        if now is None:
            return
        if now != seen:
            raise Returned("the PC was returned to the checkout's own service again")
        if task is not None:
            check_task(base, task)
        for name in ("publisher", "versions-stopped"):
            for wait in (0.1, 0.4, 1.5, None):
                try:
                    (work / name).unlink(missing_ok=True)
                    break
                except PermissionError:             # Windows, while another program has the file open
                    if wait is None:
                        raise
                    time.sleep(wait)


def lasting(base: Path, part: Callable[[], T]) -> T:
    """What the part returns, after as many tries as that takes. A file that can't be read now, or a lock that another
    process holds, must not end the launcher: whatever the exit code and the task's settings say, Windows started no program
    again that had ended (22 December 2026), so nothing would run until the next logon."""
    said = None
    while True:
        try:
            return part()
        except Returned:
            raise
        except Exception as exc:
            if said != f"{type(exc).__name__}: {exc}":
                said = f"{type(exc).__name__}: {exc}"
                note(base, f"{said}. The launcher tries again every {WAIT_S} s.")
            time.sleep(WAIT_S)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", type=Path, help="the service folder")
    ap.add_argument("task", nargs="?", default="ForeverProtLogger refresh", help="the Windows task that started the launcher")
    args = ap.parse_args()
    base = args.base.resolve()

    def look() -> str | None:
        if not (base / "versions").is_dir():
            ap.error(f"{base} holds no versions")
        return returned(base)

    with ExitStack() as held:
        try:
            seen = lasting(base, look)          # before anything that waits for another process
            lasting(base, lambda: held.enter_context(only_one(base / "launcher.lock", LOCK_WAIT_S)))
            lasting(base, lambda: claim(base, seen, args.task))
            launcher = Launcher(base)
            while True:
                lasting(base, launcher.once)
        except Returned as exc:
            note(base, f"This launcher ended: {exc}.")


if __name__ == "__main__":
    main()
