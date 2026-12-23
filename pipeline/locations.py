"""Where this copy of the code finds its data.

A checkout keeps its data in its own inputs/ and config/local.yaml. A version the PC service installed (versions.py)
is replaced by the next one, so its data lives elsewhere: the file .data-home at the version's root names the folder
that holds inputs/ and config/local.yaml. The setting is a file and not an environment variable because a script
starts others from a different copy of the code (a paired build's sandbox, a worktree), which must not inherit it.

publisher() tells whether this code may change the shared results (ownership.py). There is one owner at any time:

- the version named in inputs/auto/publisher, which its service writes once the version's start is confirmed;
- the checkout itself, while no version is named there or while inputs/auto/versions-stopped exists.

The PC passes to the versions when the scheduled task starts their launcher, which removes versions-stopped
(service_launcher.claim). It goes back to the checkout only through tools/install-refresh-task.ps1, which writes that
file; the checkout's service never takes it. While the file exists, no version starts.

This module uses only the standard library and imports nothing from the checkout."""
import os
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
HOME_FILE = ".data-home"
PUBLISHER = "publisher"
STOPPED = "versions-stopped"
RECORD = "installation.json"        # where the installation may write (destinations.py)
TRY_RECORD = "FPL_TRY_RECORD"       # set by version_setup.py for one check: the record it will install if that passes


def home(code: Path) -> Path:
    """The folder that holds the data of the code in `code`. Raises OSError when .data-home names no usable folder,
    because falling back to the version's own folder would start an empty history."""
    try:
        text = (code / HOME_FILE).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return code
    found = Path(text)
    if not text or not found.is_absolute() or not (found / "inputs").is_dir():
        raise OSError(f"{code / HOME_FILE} names no folder with inputs/: {text!r}")
    return found


HOME = home(CODE)
INPUTS = HOME / "inputs"
WORK = INPUTS / "auto"
LOCAL = HOME / "config" / "local.yaml"


def there(path: Path) -> bool:
    """Whether the file exists. OSError when the system doesn't say: that is no answer, and never a missing file."""
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def record_path(folder: Path) -> Path:
    """The record of the installation whose data lies in the folder."""
    tried = os.environ.get(TRY_RECORD) if folder == HOME else None
    return Path(tried) if tried else folder / "inputs" / "auto" / RECORD


def publisher(code: Path | None = None) -> bool:
    """True when the code in `code`, by default this code, may write results: tables, the addon, history and paired files.
    OSError when the files that say so can't be read now. A caller may take that neither for yes nor for no."""
    work = home(code) / "inputs" / "auto" if code else WORK
    code = code or CODE
    stopped = there(work / STOPPED)
    try:
        named = (work / PUBLISHER).read_text(encoding="utf-8", errors="replace").strip()
    except FileNotFoundError:
        named = None
    if not there(code / HOME_FILE):
        return stopped or named is None
    return not stopped and named == code.parent.name


def require_publisher() -> None:
    if not publisher():
        raise OSError("Another installed version publishes results now; this one stopped.")
