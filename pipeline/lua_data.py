"""Reads the Lua data WoW writes to SavedVariables files: tables, strings, numbers, booleans and nil.

decode(text) returns plain Python data. A table whose entries were all written without keys ({ "a", "b" }) is a
list; an empty table is {}; any other table is a dict, with its keyless entries under 1, 2, ... as in Lua. Strings
have every Lua 5.1 escape resolved (\\n, \\\\, \\ddd, ...). Comments (WoW writes "-- [1]" after list entries) are
skipped."""
import re
from pathlib import Path
from typing import Union

_TOKEN = re.compile(r"""
    (?P<space>(?:\s+|--\[(?P<eq>=*)\[.*?\](?P=eq)\]|--[^\n]*)+)
  | (?P<string>"(?:[^"\\\n]|\\.|\\\n)*"|'(?:[^'\\\n]|\\.|\\\n)*')
  | (?P<long>\[(?P<leq>=*)\[.*?\](?P=leq)\])
  | (?P<number>-?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?))
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<punct>[{}\[\]=,;])
""", re.S | re.X)
_ESCAPE = re.compile(r"\\(?:(\d{1,3})|x([0-9a-fA-F]{2})|z\s*|(.))", re.S)
_SIMPLE = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", '"': '"',
           "'": "'", "\n": "\n"}
_WORDS = {"true": True, "false": False, "nil": None}
_NUMBER_WORDS = {"inf": float("inf"), "nan": float("nan")}


# A decoded value: nil -> None, booleans, numbers, strings; a table -> a list when it has only array items,
# otherwise a dict (an empty table -> {}).
LuaValue = Union[None, bool, int, float, str, list, dict]
Token = tuple[str, str]


class LuaDataError(ValueError):
    """The text is not Lua data this reader understands."""


def _escape_bytes(match: re.Match[str]) -> bytes:
    decimal, hexa, other = match.groups()
    if decimal is not None:
        code = int(decimal)
        if code > 255:
            raise LuaDataError(f"escape \\{decimal} is out of range")
        return bytes((code,))
    if hexa is not None:
        return bytes((int(hexa, 16),))
    if other is None:           # \z skips the following white space
        return b""
    if other not in _SIMPLE:
        raise LuaDataError(f"unknown escape \\{other}")
    return _SIMPLE[other].encode()


def _unescape(body: str) -> str:
    """body with its escapes resolved. A Lua string is bytes: \\ddd and \\xhh escapes are bytes of the UTF-8 text,
    so "\\195\\169" is one character. Bytes that are not UTF-8 are read as Latin-1, one character each."""
    if "\\" not in body:
        return body
    out, pos = bytearray(), 0
    for m in _ESCAPE.finditer(body):
        out += body[pos:m.start()].encode() + _escape_bytes(m)
        pos = m.end()
    out += body[pos:].encode()
    try:
        return out.decode()
    except UnicodeDecodeError:
        return _ESCAPE.sub(lambda m: _escape_bytes(m).decode("latin-1"), body)


def _string(token: str) -> str:
    if token.startswith("["):
        body = token[token.index("[", 1) + 1:token.rindex("]", 0, -1)]
        return body[1:] if body.startswith("\n") else body
    return _unescape(token[1:-1])


def _number(token: str) -> int | float:
    try:
        return int(token, 16) if token.lstrip("-")[:2] in ("0x", "0X") else (
            float(token) if any(c in token for c in ".eE") else int(token))
    except ValueError:
        raise LuaDataError(f"bad number {token!r}") from None


class _Reader:
    """Reads tokens one at a time, so text after the first value is never looked at."""

    def __init__(self, text: str):
        self.text, self.pos = text, 0
        self.queue: list[Token] = []

    def _next(self) -> Token:
        while self.pos < len(self.text):
            m = _TOKEN.match(self.text, self.pos)
            if not m:
                raise LuaDataError(f"unexpected text at offset {self.pos}: {self.text[self.pos:self.pos + 20]!r}")
            self.pos = m.end()
            if not m["space"]:
                kind = next(k for k in ("string", "long", "number", "name", "punct") if m[k] is not None)
                return kind, m[kind]
        return "end", ""

    def peek(self, ahead: int = 0) -> Token:
        while len(self.queue) <= ahead:
            self.queue.append(self._next())
        return self.queue[ahead]

    def take(self, value: str | None = None) -> Token:
        token = self.peek()
        if token[0] == "end" or (value is not None and token[1] != value):
            raise LuaDataError(f"expected {value or 'a value'}, found {token[1] or 'the end'!r}")
        self.queue.pop(0)
        return token

    def value(self) -> LuaValue:
        kind, token = self.take()
        if kind == "punct" and token == "{":
            return self.table()
        if kind in ("string", "long"):
            return _string(token)
        if kind == "number":
            return _number(token)
        if kind == "name" and token in _WORDS:
            return _WORDS[token]
        if kind == "name" and token in _NUMBER_WORDS:
            return _NUMBER_WORDS[token]
        raise LuaDataError(f"unexpected {token!r}")

    def table(self) -> list | dict:
        listed: list = []
        keyed: dict = {}
        while self.peek() != ("punct", "}"):
            kind, token = self.peek()
            if kind == "punct" and token == "[":
                self.take()
                key = self.value()
                self.take("]")
                self.take("=")
                _put(keyed, key, self.value())
            elif kind == "name" and self.peek(1) == ("punct", "="):
                self.take()
                self.take()
                keyed[token] = self.value()
            else:
                listed.append(self.value())
            if self.peek()[1] in (",", ";"):
                self.take()
            elif self.peek() != ("punct", "}"):
                raise LuaDataError(f"expected , or }} in a table, found {self.peek()[1]!r}")
        self.take("}")
        if not keyed:
            return listed if listed else {}
        for i, item in enumerate(listed, 1):
            _put(keyed, i, item)
        return keyed


def _put(keyed: dict, key: LuaValue, value: LuaValue) -> None:
    """keyed[key] = value. Python counts True as 1 and False as 0, so a table holding both [true] and [1] cannot be
    returned as a dict; it is refused rather than losing one value. A table or nil key is refused too."""
    if key is None or isinstance(key, (dict, list)):
        raise LuaDataError(f"unsupported table key {key!r}")
    if key in keyed and isinstance(key, bool) != isinstance(next(k for k in keyed if k == key), bool):
        raise LuaDataError(f"table has both [{key!r}] and a number key equal to it")
    keyed[key] = value


def decode(text: str) -> LuaValue:
    """The value of the Lua data in text, which must hold nothing else."""
    reader = _Reader(text)
    result = reader.value()
    if reader.peek()[0] != "end":
        raise LuaDataError(f"unexpected {reader.peek()[1]!r} after the value")
    return result


def assigned(text: str, name: str) -> LuaValue:
    """The value assigned to the global name in a SavedVariables or generated file (other assignments may follow),
    or None when text assigns nothing to name."""
    m = re.search(rf"^{re.escape(name)}\s*=", text, re.M)
    return _Reader(text[m.end():]).value() if m else None


def read_table(path: Path, name: str) -> dict:
    """The table a generated file (RotationData.lua, AdviceData.lua, ItemScoreData.lua) assigns to name. Raises
    ValueError when the file has no such table, or one in a format other than generated.TABLE_FORMATS[name]
    (a table with no format field has format 1's layout)."""
    from pipeline.generated import TABLE_FORMATS
    value = assigned(path.read_text(encoding="utf-8"), name)
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} assigns no table to {name}")
    if value.get("format", 1) != TABLE_FORMATS[name]:
        raise ValueError(f"{path.name} has format {value.get('format')}; this code reads format {TABLE_FORMATS[name]}")
    return value


def resolve_escapes(value: LuaValue) -> LuaValue:
    """value with the Lua escapes left in its strings resolved. For archives written when the reader (slpp) left
    \\n, \\\\ and \\ddd in strings as written; fpl_sv applies it only to archives without the current format mark.
    A string with an escape this reader does not know is kept as it is."""
    if isinstance(value, str):
        try:
            return _unescape(value)
        except LuaDataError:
            return value
    if isinstance(value, list):
        return [resolve_escapes(v) for v in value]
    if isinstance(value, dict):
        return {resolve_escapes(k): resolve_escapes(v) for k, v in value.items()}
    return value
