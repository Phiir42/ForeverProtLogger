"""Where this copy of the code finds its data.

A checkout keeps its data in its own inputs/ and config/local.yaml. A version the PC service installed (versions.py)
is replaced by the next one, so its data lives elsewhere: the file .data-home at the version's root names the folder
that holds inputs/ and config/local.yaml. The setting is a file and not an environment variable because a script
starts others from a different copy of the code (a paired build's sandbox, a worktree), which must not inherit it.

publisher() tells a version whether it is the one that may write results: the service names its version in
inputs/auto/publisher once the version's start is confirmed. A checkout without .data-home always may.

This module uses only the standard library and imports nothing from the checkout."""
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
HOME_FILE = ".data-home"
PUBLISHER = "publisher"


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


def publisher(code: Path = CODE) -> bool:
    """True when the code in `code` may write results: tables, the addon, history and paired files."""
    if not (code / HOME_FILE).exists():
        return True
    try:
        return (home(code) / "inputs" / "auto" / PUBLISHER).read_text(encoding="utf-8").strip() == code.parent.name
    except (OSError, ValueError):
        return False


def require_publisher() -> None:
    if not publisher():
        raise OSError("Another installed version publishes results now; this one stopped.")
