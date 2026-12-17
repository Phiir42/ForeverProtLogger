"""Writing generated files: the atomic write every script uses and the Lua literal encoder for the addon's tables.

This module imports nothing from the checkout, so any script can use it without depending on another script.
"""
import math
import os
import re
import tempfile
from pathlib import Path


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
