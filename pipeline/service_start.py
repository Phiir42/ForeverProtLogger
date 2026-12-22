"""Undo an update of the PC service's checkout that failed or was cut short, and read the record of it.

The scheduled task's launcher (tools/service_launcher.py) runs a copy of this file kept outside the checkout, so no
update can break it. It uses only the standard library, because an update may also have broken the installed
packages. fpl_service.py imports the same code to read the record, inputs/auto/update-state.json (its UpdateState) with
the second copy UNDO.

The installed copy changes only when tools/install-refresh-task.ps1 runs again, so a new version of the service must
keep writing what is read here (move_back_to, applying, packages_before and the checksum) as an older copy expects it.
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

SERVICE = "pipeline/fpl_service.py"
STATE = "update-state.json"
UNDO = "update-undo.json"        # a second copy while an update can still need undoing, for when STATE is damaged
CHECK = "check"                  # the field with the checksum of the others
LOCK = "requirements.lock"
UNKNOWN = "unknown"              # move_back_to when both copies are damaged: nothing is installed or built
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WAIT_S = 60
GIT_S = 120
GIT_LOCK_S = 600                 # a judgement: five times the limit of a git command here
PIP_S = 900
EDITS = "local-edits"            # the folder in inputs/auto for someone's changes to files that moving back resets
Run = subprocess.CompletedProcess[str]
Git = Callable[..., Run]         # git(*args), run in the checkout


def digest(state: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def sealed(state: dict[str, Any]) -> dict[str, Any]:
    """The state as the service saves it: with a checksum, so a copy with any field lost or changed is not used."""
    return {**state, CHECK: digest(state)}


def read(path: Path) -> dict[str, Any] | None:
    """The state in path without its checksum, or None when the file is missing or doesn't match it, whatever it holds.
    A file that can't be opened raises OSError: it may hold the record, so it must not count as empty."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        check = found.pop(CHECK)
        return found if check == digest(found) else None
    except FileNotFoundError:
        return None
    except OSError:
        raise
    except Exception:           # not JSON, not a table, nested too deeply
        return None


def load(work: Path) -> dict[str, Any]:
    """The update state. The service saves an undo record to UNDO and then to STATE before an update changes anything,
    and clears it in STATE before it deletes UNDO, so an intact STATE is always right, whatever UNDO says. UNDO counts
    only while STATE is missing, damaged or can't be opened. If it is then left over from an update that was kept or
    undone, moving back to its commit again is safe and that update is tried again. With UNDO unusable too the commit is
    UNKNOWN; with no UNDO, a damaged STATE starts empty. Raises OSError when a file can't be opened and the other
    copy doesn't answer."""
    problem = None
    for name in (STATE, UNDO):
        try:
            state = read(work / name)
        except OSError as exc:
            problem = exc
            continue
        if state is not None:
            return state
    if problem:
        raise problem
    return {"move_back_to": UNKNOWN} if (work / UNDO).exists() else unsealed(work / STATE)


def unsealed(path: Path) -> dict[str, Any]:
    """What still matters in the state of a service version that wrote no checksum and no UNDO: the commit to move back
    to. The rest is which commits it tried last."""
    try:
        head = json.loads(path.read_text(encoding="utf-8"))["move_back_to"]
        return {"move_back_to": head} if re.fullmatch(r"[0-9a-f]{40,64}", head) else {}
    except FileNotFoundError:
        return {}
    except OSError:
        raise
    except Exception:
        return {}


def end_stale(work: Path, name: str) -> int | None:
    """End the process named in work/name (a service or watcher that an ended supervisor left) with its child
    processes, if it still runs as Python and isn't this process. Returns its number when it was ended."""
    try:
        pid = int((work / name).read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None
    if os.name != "nt" or pid in (os.getpid(), os.getppid()):       # the parent is the venv's python.exe stub
        return None
    try:
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                text=True, creationflags=NO_WINDOW, timeout=60).stdout
        if re.match(r'^"pythonw?\.exe"', listed.strip(), re.IGNORECASE):
            kill_tree(pid)
            return pid
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def kill_tree(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW,
                       timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def run(root: Path, command: list[str], limit: float) -> str | None:
    """The command's output, or None when it failed, timed out or could not start."""
    done = call(root, command, limit)
    return done.stdout.strip() if done.returncode == 0 else None


def call(root: Path, command: list[str], limit: float) -> Run:
    try:
        return subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=limit, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(command, 1, "", str(exc))


def git_locks(root: Path) -> list[Path]:
    """The lock files in the checkout's git folder. A git at work holds one; a git that was ended leaves it, and every
    later command that writes the same file fails on it. refs also holds those of an interrupted fetch."""
    git = root / ".git"
    return [*git.glob("*.lock"), *(git / "refs").rglob("*.lock")]


def clear_git_locks(root: Path) -> None:
    """Delete the lock files older than GIT_LOCK_S that no running git can hold. The service calls this before each
    update check, so a lock too young to judge is looked at again."""
    for path in git_locks(root):
        try:
            made = path.stat().st_mtime
            if time.time() - made > GIT_LOCK_S and not git_running(root, made):
                path.unlink()
        except OSError:
            pass


def git_running(root: Path, since: float) -> bool:
    """True when a git that runs now had started by the given time, so it may have made a lock then (`git commit -a`
    keeps one while its editor is open), or when Windows doesn't answer. Git's file watcher stays running and holds
    none. The service runs only on Windows; elsewhere only the age counts."""
    if os.name != "nt":
        return False
    by = int((since + 2 + 11_644_473_600) * 10_000_000)          # a Windows file time: 100 ns units since 1601
    query = ("@(Get-CimInstance Win32_Process -Filter \"Name='git.exe'\" -ErrorAction Stop | Where-Object { "
             f"$_.CommandLine -notmatch 'fsmonitor--daemon' -and $_.CreationDate.ToFileTimeUtc() -le {by} }}).Count")
    return run(root, ["powershell", "-NoProfile", "-Command", query], GIT_S) != "0"


def names(done: Run) -> list[str]:
    """The paths a git command with -z printed. Raises OSError when it failed, since no answer isn't an empty one."""
    if done.returncode:
        raise OSError(f"git failed: {done.stderr.strip()[-200:]}")
    return [name for name in done.stdout.split("\0") if name]


def has_commit(git: Git, commit: str) -> bool:
    """False when the checkout doesn't have the commit, so no git can have written its files. Raises OSError when git
    doesn't work at all."""
    if git("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}").returncode == 0:
        return True
    names(git("rev-parse", "--verify", "--quiet", "HEAD^{commit}"))
    return False


def added(git: Git, head: str, target: str) -> list[str]:
    """The paths that target has and head doesn't, less those where head has a folder or, as on Windows, the same name
    in other case: whatever lies there is the checkout's own."""
    ours = set()
    for name in names(git("ls-tree", "-r", "-z", "--name-only", head)):
        parts = name.casefold().split("/")
        ours |= {"/".join(parts[:n]) for n in range(1, len(parts) + 1)}
    new = names(git("diff", "-z", "--no-renames", "--name-only", "--diff-filter=A", head, target))
    return [name for name in new if name.casefold() not in ours]


def in_the_way(git: Git, root: Path, head: str, target: str) -> list[str]:
    """Local files where the update to target would put its own. Git refuses to overwrite one, or overwrites it when
    .gitignore names it, so the update waits. After this, a file at such a path came from the update."""
    return [name for name in added(git, head, target) if os.path.lexists(root / name)]


def written_by(root: Path, commit: str, name: str) -> bool:
    """True when the file is the commit's version or the first part of it, as a git ended while writing leaves."""
    done = subprocess.run(["git", "cat-file", "--filters", f"{commit}:{name}"], cwd=root, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=GIT_S, creationflags=NO_WINDOW)
    return done.returncode == 0 and done.stdout.startswith((root / name).read_bytes())


def at_commit(git: Git, sha: str) -> bool:
    """True when HEAD is sha and no tracked file differs from it. A git command that fails answers False."""
    status = git("status", "--porcelain", "--untracked-files=no")
    return git("rev-parse", "HEAD").stdout.strip() == sha and status.returncode == 0 and not status.stdout.strip()


def keep_edits(git: Git, root: Path, head: str, target: str) -> None:
    """Copy each tracked file that is neither commit's version to EDITS before a reset discards it. The update began
    with no local changes, so someone edited it since. The copy's name ends in a hash of its content, so repeated
    attempts keep every version once."""
    for name in sorted(set(names(git("diff", "-z", "--no-renames", "--name-only", head)))
                       & set(names(git("diff", "-z", "--no-renames", "--name-only", target)))):
        path = root / name
        if path.is_file() and not written_by(root, target, name):
            data = path.read_bytes()
            copy = root / "inputs" / "auto" / EDITS / f"{name}.{hashlib.sha256(data).hexdigest()[:8]}"
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(data)


def move_back(git: Git, root: Path, state: dict[str, Any]) -> str:
    """Put the checkout back at the record's commit so that the next update can go in: HEAD, the index, the tracked
    files, and none of the files the update added. Returns "" when that is done, else why not; it is safe to repeat
    after being cut short at any point. Someone's own edits are copied first and files the update didn't write stay."""
    head = state["move_back_to"]
    if head == UNKNOWN:
        return "both copies of the update record are damaged"
    try:
        target = state.get("applying") or "HEAD"
        if not has_commit(git, target):
            target = head                        # nothing of the update was written
        if not at_commit(git, head):
            clear_git_locks(root)
            keep_edits(git, root, head, target)
            # --keep leaves alone what it can; it refuses or keeps a file that a fast-forward changed partway.
            for mode in ("--keep", "--hard"):
                back = git("reset", mode, head)
                if back.returncode == 0 and at_commit(git, head):
                    break
            else:
                lines = (back.stderr or back.stdout).strip().splitlines()
                return lines[-1] if lines else "files still differ after git reset"
        # Git writes new files before it records them, so after a cut short update they are untracked.
        for name in added(git, head, target):
            path = root / name
            if path.is_file() and not path.is_symlink() and written_by(root, target, name):
                path.unlink()
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{type(exc).__name__}: {exc}"
    return ""


def restore(root: Path, state: dict[str, Any]) -> bool:
    """Move the checkout back, and restore that commit's packages when the update installed others. The record stays,
    so the service then finishes the recovery (fpl_service.stuck_moved_back)."""
    if move_back(lambda *args: call(root, ["git", *args], GIT_S), root, state):
        return False
    return "packages_before" not in state or run(
        root, [sys.executable, "-m", "pip", "install", "--quiet", "--require-hashes", "-r", LOCK], PIP_S) is not None


def recover(root: Path, lock: Callable[[Path], AbstractContextManager[None]],
            wait: Callable[[float], None] = time.sleep) -> None:
    """Return once the checkout may run: no update was under way, or the checkout and packages from before it are
    back and the service loads. None of the update's own code runs before that, because it may load and
    still be the code whose tests failed. Ending the scheduled task leaves its service and watcher running, so they are
    ended first: an update they had begun must not go on while it is undone. lock is
    checkout_lock.recovery_lock, passed in because the launcher imports it from outside the checkout."""
    work = root / "inputs" / "auto"
    logged = False
    while True:
        for name in ("service.pid", "watcher.pid"):
            end_stale(work, name)
        try:
            if not load(work).get("move_back_to"):
                return
            with lock(work):
                state = load(work)
                if restore(root, state) and run(root, [sys.executable, str(root / SERVICE), "--help"],
                                                GIT_S) is not None:
                    return
        except Exception:               # a held lock or a file in use; nothing may end the launcher
            pass
        if not logged:
            logged = True
            try:
                with (work / "service.log").open("a", encoding="utf-8") as log:
                    log.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} The service can't start: an update was not "
                              "finished and the checkout or its packages can't be restored yet. Trying every minute.\n")
            except OSError:
                pass
        wait(WAIT_S)
