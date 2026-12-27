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
import errno
import multiprocessing
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Seconds to wait for the tree to exit after it was told to end. taskkill /F and SIGKILL can't be refused, so this
# only covers the time the system takes; a process still there afterwards is left, and the caller is not held.
END_WAIT_S = 30
WATCHER_LOCK = "watcher.lock"
AT = 1024                   # the locked byte of a lock file. Windows lets no other process read it, so it lies behind the text
_job: object = None          # this process's job object
LEAVE_S = 5                 # for a process that is ending by itself; a judgement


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


def end_with_parent() -> None:
    """Call this in a pool's worker process: it ends as soon as the process that started it ends, however that happens.
    The workers of a ProcessPoolExecutor wait for their next piece on a pipe that they hold open themselves, so after a
    crash of the script they waited, with their memory, until the watcher ended."""
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def leave() -> None:
        parent.join()
        os._exit(1)
    threading.Thread(target=leave, daemon=True).start()


def tests_failed(done: subprocess.CompletedProcess[str]) -> bool:
    """Whether unittest ended with failures. A run of the tests that was stopped, ended from outside or not started has no
    such result, so it says nothing about the code."""
    return done.returncode != 0 and any(line.startswith("FAILED (") for line in (done.stdout + done.stderr).splitlines()[-30:])


@contextmanager
def only_one(path: Path, wait_s: float = 0) -> Iterator[None]:
    """Hold the file's lock, which the system releases when the process ends, and write this process's number into the
    file. BlockingIOError when another process still holds it after wait_s: only a lock that was taken proves that the
    process which held it is gone or gave it up."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)), "r+b", buffering=0) as lock:
        end = time.monotonic() + wait_s
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    lock.seek(AT)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= end:
                    raise BlockingIOError(f"{path.name} is held by another process") from exc
            time.sleep(0.2)
        lock.seek(0)
        lock.write(f"{os.getpid():<20}".encode("ascii"))
        yield


def holder(path: Path) -> int | None:
    """The number of the process that wrote it into the lock file last. It is that process's own only while the lock is held."""
    try:
        return int(path.read_bytes()[:20])
    except (OSError, ValueError):
        return None


def end_previous_service(work: Path, script: Path) -> None:
    """A checkout service from before service.lock wrote only its PID. Only end that checkout's Python child."""
    if os.name != "nt":
        return
    try:
        pid = int((work / "service.pid").read_text(encoding="ascii"))
    except (FileNotFoundError, ValueError):
        return
    if not 1 < pid < 2**31 or pid == os.getpid():
        return
    # Keep a handle to the same process while checking its command. A recycled PID alone identifies nobody.
    command = r"""
$ErrorActionPreference = 'Stop'
try { $old = Get-Process -Id $env:FPL_OLD_PID }
catch { if ($_.FullyQualifiedErrorId -like 'NoProcessFoundForGivenId*') { exit 0 }; throw }
if ($old.ProcessName -notin 'python', 'pythonw') { exit 0 }
$null = $old.Handle
if ($old.HasExited) { exit 0 }
$line = (Get-CimInstance Win32_Process -Filter "ProcessId=$($old.Id)").CommandLine
if ($old.HasExited) { exit 0 }
if (!$line) { throw 'Cannot identify previous Python process' }
foreach ($suffix in @($env:FPL_OLD_CHILD, "$env:FPL_OLD_CHILD --no-update")) {
    if ($line.EndsWith(" $suffix", [StringComparison]::OrdinalIgnoreCase)) {
        $old.Kill()
        if (!$old.WaitForExit(10000)) { throw 'Old service still running' }
        break
    }
}
"""
    env = dict(os.environ, FPL_OLD_PID=str(pid), FPL_OLD_CHILD=subprocess.list2cmdline([str(script), "--child"]))
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        subprocess.run([str(shell), "-NonInteractive", "-NoProfile", "-Command", command], env=env, check=True,
                       timeout=END_WAIT_S, creationflags=NO_WINDOW, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise BlockingIOError("Could not exclude a previous checkout service") from exc


def end_holder(path: Path) -> None:
    """Try to end the process that holds the lock file, with those it started. Call it only while the lock is held, so that
    the number in the file is that process's own. Whether it worked, only taking the lock shows."""
    pid = holder(path)
    if pid is None or not 1 < pid < 2**31 or pid == os.getpid():
        return
    # A process can leave between the timeout and this read. The file keeps its old number.
    try:
        with only_one(path):
            return
    except BlockingIOError:
        if holder(path) != pid:
            return
    except OSError:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW,
                           timeout=END_WAIT_S)
        else:
            os.kill(pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


@contextmanager
def alone(path: Path) -> Iterator[None]:
    """only_one() for a process that takes the place of another: a holder that doesn't end by itself is ended.
    BlockingIOError when the lock stays held, whatever the reason."""
    lock = only_one(path, LEAVE_S)
    try:
        lock.__enter__()
    except BlockingIOError:
        end_holder(path)
        lock = only_one(path, END_WAIT_S)
        lock.__enter__()
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def only_watcher(work: Path, watch: Callable[[], None]) -> None:
    """Run the watcher as the only one of the data folder. It holds its own lock, so that a watcher which outlives its
    service is known, and its builds end with it. BlockingIOError while another one is there."""
    with only_one(work / WATCHER_LOCK, LEAVE_S):
        if not end_children_with_this_process() and sys.platform == "win32":
            print("Windows refused a job object: a build can outlive this watcher.", flush=True)
        watch()


def end_children_with_this_process() -> bool:
    """Have Windows end every process that this one starts from now on, and theirs, when this one ends for any reason. A
    job object does this without a list of processes. False when Windows refuses, and on other systems. Done once in a
    process, because each job lies inside the one before and Windows limits how deep they go."""
    global _job
    if sys.platform != "win32":
        return False
    if _job is not None:
        return True
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
                    ("smallest", ctypes.c_size_t), ("largest", ctypes.c_size_t), ("processes", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = wintypes.HANDLE
    job = wintypes.HANDLE(kernel.CreateJobObjectW(None, None))
    limits = Extended()
    limits.basic.flags = 0x2000                 # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    # The handle stays open and isn't inherited, so Windows closes it, and with it the job, when this process ends.
    if not (job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, wintypes.HANDLE(kernel.GetCurrentProcess()))):
        return False
    _job = job
    return True
