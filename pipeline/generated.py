"""Writing generated files: the atomic write every script uses and the Lua literal encoder for the addon's tables.

replace() and remove() change a shared result only while this code may publish (ownership.py). Every script uses them, so
that none can overwrite the results of another installed version.
"""
import math
import os
import re
import tempfile
import time
from pathlib import Path

from pipeline import ownership

# The layout version of each table the PC writes for the addon. Raise a number when the addon could misread the
# new layout (a field renamed, removed or given another meaning), and change TABLE_FORMATS in
# addon/ForeverProtLogger/ForeverProtLogger.lua in the same commit; tests/test_table_format.py compares them.
# A table without a format field was written before the field existed and has format 1's layout.
TABLE_FORMATS = {"FPLGearScores": 1, "FPLRotationData": 1, "FPLAdvice": 1, "FPLRunReview": 1, "FPLServiceHealth": 1}

# Windows refuses a rename with error 5 (access denied) or 32 (sharing violation) while another process, such as a
# virus scanner, the search indexer or the game, has the target open. Seen in a reproduction of
# tests/test_fpl_refresh_reliability.py's restore test on 17 December 2026; the handle closes within a second.
# The waits add to 3.1 s, a judgement: long enough for a scan, short enough not to hold up the build.
REPLACE_WAITS_S = (0.1, 0.2, 0.4, 0.8, 1.6)


def table_file(name: str, source: str, table: dict) -> str:
    """The text of a generated table file: a comment naming the script that wrote it and the global name set to
    table with its format number."""
    return f"-- Generated locally by {source}\n{name} = " + lua({**table, "format": TABLE_FORMATS[name]}) + "\n"


def replace(src: str | Path, dst: str | Path) -> None:
    """os.replace, tried again after each of REPLACE_WAITS_S when Windows refuses it with PermissionError. Any other
    error, or a refusal after the last wait, is raised: also ownership.NotPublisher."""
    with ownership.permit(dst):
        for wait in (*REPLACE_WAITS_S, None):
            try:
                os.replace(src, dst)
                return
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)


def remove(path: str | Path) -> None:
    """Delete the file if it is there."""
    with ownership.permit(path):
        Path(path).unlink(missing_ok=True)


def write_atomic(path: Path, content: str) -> None:
    """Write content to path with LF line endings through a temporary file in the same folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(content)
        replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _key_order(key: str | int | float) -> tuple[bool, str | int | float]:
    return isinstance(key, str), key


def lua(value: object) -> str:
    """A Lua literal for a string, bool, finite number, dict (keys sorted, numbers before strings) or list."""
    if isinstance(value, str):
        return '"' + re.sub(r'[\x00-\x1f"\\]', lambda m: "\\" + ("%03d" % ord(m[0]) if ord(m[0]) < 32 else m[0]),
                            value) + '"'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return "{" + ",\n".join(f"[{lua(k)}]={lua(value[k])}" for k in sorted(value, key=_key_order)) + "}"
    if isinstance(value, list):
        return "{" + ",\n".join(map(lua, value)) + "}"
    raise ValueError(f"Cannot encode {type(value).__name__} in a score table")
