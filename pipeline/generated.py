"""Writing generated files: the atomic write every script uses and the Lua literal encoder for the addon's tables.

This module imports nothing from the checkout, so any script can use it without depending on another script.
"""
import math
import os
import re
import tempfile
from pathlib import Path


# The layout version of each table the PC writes for the addon. Raise a number when the addon could misread the
# new layout (a field renamed, removed or given another meaning), and change TABLE_FORMATS in
# addon/ForeverProtLogger/ForeverProtLogger.lua in the same commit; tests/test_table_format.py compares them.
# A table without a format field was written before the field existed and has format 1's layout.
TABLE_FORMATS = {"FPLGearScores": 1, "FPLRotationData": 1, "FPLAdvice": 1, "FPLRunReview": 1}


def table_file(name: str, source: str, table: dict) -> str:
    """The text of a generated table file: a comment naming the script that wrote it and the global name set to
    table with its format number."""
    return f"-- Generated locally by {source}\n{name} = " + lua({**table, "format": TABLE_FORMATS[name]}) + "\n"


def write_atomic(path: Path, content: str) -> None:
    """Write content to path with LF line endings through a temporary file in the same folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(content)
        os.replace(temp.name, path)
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
