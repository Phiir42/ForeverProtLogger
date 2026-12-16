"""Size limits from docs/repo-standard.md: a Python module or addon Lua file stays under FILE_LIMIT lines and a
Python or Lua function under FUNCTION_LIMIT lines."""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE_LIMIT = 1000
FUNCTION_LIMIT = 100

def sources():
    """Every checked file: Python in pipeline/ and model/, Lua in the addon except the generated tables."""
    for folder in ("pipeline", "model"):
        yield from sorted((ROOT / folder).glob("*.py"))
    yield from sorted(p for p in (ROOT / "addon" / "ForeverProtLogger").glob("*.lua")
                      if not p.name.endswith("Data.lua"))


def function_lengths():
    """{module.function: lines} of every Python function, the longest of a repeated name."""
    out = {}
    for path in sources():
        if path.suffix != ".py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                key = f"{path.stem}.{node.name}"
                out[key] = max(out.get(key, 0), node.end_lineno - node.lineno + 1)
    return out


# Long strings and comments can contain any Lua keyword. Match their exact bracket depth.
LUA_TOKENS = re.compile(
    r"(?:--)?\[(?P<depth>=*)\[.*?\](?P=depth)\]|--[^\n]*|"
    r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|"""
    r"\b(function|if|do|repeat|until|end)\b", re.S)


def lua_lengths(source):
    """Yield (first line, inclusive length) of each Lua function, including anonymous callbacks."""
    blocks = []
    line, pos = 1, 0
    for token in LUA_TOKENS.finditer(source):
        word = token[2]
        if not word:
            continue
        line += source.count("\n", pos, token.start())
        pos = token.start()
        if word not in ("end", "until"):
            blocks.append((word, line))
            continue
        kind, first = blocks.pop()
        if (word == "until") != (kind == "repeat"):
            raise ValueError(f"Unmatched {word} on line {line}")
        if kind == "function":
            yield first, line - first + 1
    if blocks:
        raise ValueError(f"Unclosed Lua blocks {blocks}")


class SizeLimits(unittest.TestCase):
    def test_lua_functions(self):
        over = {}
        for path in sources():
            if path.suffix == ".lua":
                for first, length in lua_lengths(path.read_text(encoding="utf-8")):
                    if length > FUNCTION_LIMIT:
                        over[f"{path.name}:{first}"] = length
        self.assertEqual(over, {}, f"split these below {FUNCTION_LIMIT} lines")

    def test_lua_nested_callbacks_and_literal_keywords(self):
        source = """function a()
    --[=[ end ]] function ]=]
    if ok then
        call(function()
            repeat print('end', "until", [[function]]) until done
        end)
    end -- function
end"""
        self.assertEqual(list(lua_lengths(source)), [(4, 3), (1, 8)])

    def test_files(self):
        over = {}
        for path in sources():
            name = path.relative_to(ROOT).as_posix()
            lines = len(path.read_text(encoding="utf-8").splitlines())
            if lines > FILE_LIMIT:
                over[name] = lines
        self.assertEqual(over, {}, f"split these below {FILE_LIMIT} lines")

    def test_functions(self):
        lengths = function_lengths()
        over = {k: n for k, n in lengths.items() if n > FUNCTION_LIMIT}
        self.assertEqual(over, {}, f"split these below {FUNCTION_LIMIT} lines")


if __name__ == "__main__":
    unittest.main()
