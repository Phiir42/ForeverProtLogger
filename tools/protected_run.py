"""Run a command on a Windows PC while Windows refuses its writes to existing folders, including the live ones.

    python tools/protected_run.py python -m unittest discover -s tests

Windows gives each process an integrity level, and a process at the low level can't change files or folders at the
normal (medium) level, whatever their permissions say. The command and every process it starts run at the low level, so
the block also covers old code and code whose own checks fail. The command can write only to a new temporary folder,
which TEMP and TMP name and which is removed afterwards.

It does not stop a command from ending other processes, or from asking a program that already runs, such as Task
Scheduler, to do the writing. Work of that kind runs on GitHub's Windows machines (workflow/PC.md)."""
import ctypes
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

LOW = "S-1-16-4096"   # the low mandatory level (Windows, "Well-known SIDs")
REFUSED = 3           # exit code when the command was not started


def lower_this_process() -> None:
    """Put this process at the low integrity level. Children inherit it, and it can't be raised again."""
    from ctypes import wintypes

    class Label(ctypes.Structure):   # TOKEN_MANDATORY_LABEL
        _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)   # type: ignore[attr-defined,unused-ignore]
    security = ctypes.WinDLL("advapi32", use_last_error=True)   # type: ignore[attr-defined,unused-ignore]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    security.GetLengthSid.argtypes = [ctypes.c_void_p]
    security.SetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]

    def check(ok: int) -> None:
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())   # type: ignore[attr-defined,unused-ignore]

    token, sid = wintypes.HANDLE(), ctypes.c_void_p()
    check(security.OpenProcessToken(kernel.GetCurrentProcess(), 0x0080 | 0x0008, ctypes.byref(token)))   # adjust, query
    check(security.ConvertStringSidToSidW(LOW, ctypes.byref(sid)))
    label = Label(sid, 0x20)   # SE_GROUP_INTEGRITY
    size = ctypes.sizeof(label) + security.GetLengthSid(sid)
    check(security.SetTokenInformation(token, 25, ctypes.byref(label), size))   # 25 = TokenIntegrityLevel


def can_change(path: Path) -> bool:
    """Whether Windows lets this process open path for writing. Nothing is written."""
    try:
        path.open("r+b").close()
    except PermissionError:
        return False
    return True


def remove(folder: str) -> None:
    def writable_first(function, path, _error):   # Git marks its object files read-only
        os.chmod(path, stat.S_IWRITE)
        function(path)
    try:
        shutil.rmtree(folder, onerror=writable_first)
    except OSError as error:
        print(f"protected_run: {folder} was not removed: {error}", file=sys.stderr)


def main(command: list[str]) -> int:
    if not command:
        print(__doc__)
        return 2
    if sys.platform != "win32":
        print("protected_run: this protection exists only on Windows; the command was not started", file=sys.stderr)
        return REFUSED
    scratch = tempfile.mkdtemp(prefix="fpl-protected-")
    try:
        here = Path(__file__).resolve()
        if not can_change(here):
            raise OSError(f"{here} can't be opened for writing before the change, so the block can't be verified")
        subprocess.run(["icacls", scratch, "/setintegritylevel", "(OI)(CI)L"], check=True, capture_output=True)
        lower_this_process()
        if can_change(here):
            raise OSError(f"{here} can still be changed")
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"protected_run: the command was not started: {error}", file=sys.stderr)
        remove(scratch)
        return REFUSED
    try:
        # Without the bytecode setting Python would try, and fail, to write a cache file for each module it loads.
        return subprocess.run(command, env={**os.environ, "TEMP": scratch, "TMP": scratch,
                                            "PYTHONDONTWRITEBYTECODE": "1"}).returncode
    except OSError as error:
        print(f"protected_run: {command[0]} could not start: {error}", file=sys.stderr)
        return REFUSED
    finally:
        remove(scratch)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
