"""Run a command with a time limit and, when it runs over, end every process it started.

subprocess.run(timeout=...) ends only the process it started. On Windows that process is the venv's python.exe, a
launcher whose child is the interpreter that runs the script, and the script's own children (sim_pool's workers)
are that interpreter's children. After the timeout subprocess.run kills the launcher and then calls communicate()
with no time limit, which waits until every holder of the output pipes has closed them. The interpreter and the
workers inherited those pipes and keep running, so the call never returns. On 19 December 2026 a 900 s timeout of
build_item_scores.py left eight sim_pool workers running and the watcher waiting in that call with the checkout
lock held, so the service installed none of the 17 commits merged after it.

run() here writes the output to temporary files, which no surviving process can keep the caller waiting on, and on
a timeout ends the whole process tree before it raises: taskkill /T on Windows, which follows parent process ids
from the launcher down while the launcher still runs, and the process group on other systems.
"""
import os
import signal
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Seconds to wait for the tree to exit after it was told to end. taskkill /F and SIGKILL can't be refused, so this
# only covers the time the system takes; a process still there afterwards is left, and the caller is not held.
END_WAIT_S = 30


def end_tree(proc: subprocess.Popen) -> None:
    """End proc and every process below it. Safe to call on a process that has already exited."""
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=NO_WINDOW, timeout=END_WAIT_S)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)   # run() started proc as the leader of its own group
        except (OSError, ProcessLookupError):
            pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(END_WAIT_S)
    except subprocess.TimeoutExpired:
        pass


def _read(file) -> str:
    """The file's text with line ends made "\\n", as subprocess.run(text=True) gives it."""
    file.seek(0)
    return file.read().decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")


def run(cmd: list[str], timeout: float, cwd: str | Path | None = None, env: Mapping[str, str] | None = None,
        creationflags: int = 0) -> subprocess.CompletedProcess[str]:
    """subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout) that
    ends the whole process tree on a timeout. Raises subprocess.TimeoutExpired, with the output written so far, only
    after the tree was told to end; it never waits on a process that outlives the one it started."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, cwd=cwd, env=None if env is None else dict(env), stdin=subprocess.DEVNULL,
                                stdout=out, stderr=err, creationflags=creationflags,
                                start_new_session=sys.platform != "win32")   # Windows ignores it
        try:
            code = proc.wait(timeout)
        except subprocess.TimeoutExpired:
            end_tree(proc)
            raise subprocess.TimeoutExpired(cmd, timeout, output=_read(out), stderr=_read(err)) from None
        except BaseException:
            end_tree(proc)
            raise
        return subprocess.CompletedProcess(cmd, code, _read(out), _read(err))


def began(pid: int) -> float | None:
    """When the process with this number began on Windows, as a time stamp. None when no process has it (and on other
    systems), 0 when Windows doesn't say."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    times = [wintypes.FILETIME() for _ in range(4)]
    handle = wintypes.HANDLE(kernel.OpenProcess(0x1000, False, pid))        # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return 0.0 if ctypes.get_last_error() == 5 else None        # ERROR_ACCESS_DENIED: it exists
    try:
        if not kernel.GetProcessTimes(handle, *map(ctypes.byref, times)):
            return 0.0
    finally:
        kernel.CloseHandle(handle)
    # 100 ns steps since 1601, 11644473600 s before the time stamps' zero
    return ((times[0].dwHighDateTime << 32) + times[0].dwLowDateTime) / 1e7 - 11644473600
