"""Test harness: a simulated WoW: Forever client (tests/wowmock.lua) driven from Python.

    from harness import Game
    g = Game()                    # loads ForeverProtLogger as listed in its .toc
    g.login()                     # ADDON_LOADED ... and 10 s of game time
    g.slash("/fpl snapshot")
    db = g.db()                   # ForeverProtLoggerDB as plain Python data

Load order is the client's: the addon's files (in .toc order), then its SavedVariables
file, then ADDON_LOADED (fired by login()).

Run the tests from the repository root (PowerShell):
    .venv\\Scripts\\python -m unittest discover -s tests -v
"""

import math
import os
import re

import lupa  # noqa: F401  (lupa.lua51 is the runtime used)
from lupa.lua51 import LuaError, LuaRuntime, lua_type as _lua_type

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(TESTS_DIR)
MOCK_PATH = os.path.join(TESTS_DIR, "wowmock.lua")
FIXTURES_DIR = os.path.join(TESTS_DIR, "fixtures")
ADDON_NAME = "ForeverProtLogger"
# Default frame length of advance(), as Mock.DEFAULT_STEP (see wowmock.lua: a 50 ms frame
# would sit exactly on the design's "frame of 50 ms or less" clock-anchor bound).
DEFAULT_STEP = 0.025
ADDON_DIR = os.path.join(REPO_DIR, "addon", ADDON_NAME)
TOC_PATH = os.path.join(ADDON_DIR, ADDON_NAME + ".toc")


class LuaLoadError(Exception):
    """A file (mock, addon or SavedVariables) failed to compile or raised while loading."""


class Secret(object):
    """Stands for a secret value found in Lua data (it should never be in the DB)."""

    def __repr__(self):
        return "<secret>"

    def __eq__(self, other):
        return isinstance(other, Secret)

    def __hash__(self):
        return 0


SECRET = Secret()


def read_text(path):
    with open(path, "rb") as fh:
        data = fh.read()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8")


def parse_toc(path):
    """Returns (metadata dict, list of file names, list of SavedVariables names)."""
    meta, files, saved = {}, [], []
    for raw in read_text(path).splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("##"):
            m = re.match(r"##\s*([^:]+?)\s*:\s*(.*)$", line)
            if m:
                key, value = m.group(1), m.group(2).strip()
                meta[key] = value
                if key == "SavedVariables":
                    saved.extend(v.strip() for v in value.split(",") if v.strip())
            continue
        if line.startswith("#"):
            continue
        files.append(line.replace("\\", "/"))
    return meta, files, saved


# The recorder's files: the .toc entries before ItemEstimate.lua, the first of the addon's other modules.
_TOC_FILES = parse_toc(TOC_PATH)[1]
CORE_FILES = [os.path.join(ADDON_DIR, f) for f in _TOC_FILES[:_TOC_FILES.index("ItemEstimate.lua")]]
# The tooltip scores: ItemEstimate.lua and ItemScores.lua.
ITEM_SCORE_FILES = [os.path.join(ADDON_DIR, f)
                    for f in _TOC_FILES[_TOC_FILES.index("ItemEstimate.lua"):_TOC_FILES.index("Rotation.lua")]]
# The rotation display: Rotation.lua and its parts, up to the file the .toc lists before Workarounds.lua.
ROTATION_FILES = [os.path.join(ADDON_DIR, f)
                  for f in _TOC_FILES[_TOC_FILES.index("Rotation.lua"):_TOC_FILES.index("Workarounds.lua")]]


def lua_type(v):
    return _lua_type(v)


def to_py(v):
    """Converts a Lua value to plain Python: tables with keys exactly 1..n become lists,
    other tables dicts (an empty table is {}), secrets become harness.SECRET."""
    t = lua_type(v)
    if t is None:
        return v
    if t == "table":
        items = list(v.items())
        if not items:
            return {}
        n = len(items)
        keys = [k for k, _ in items]
        if all(isinstance(k, int) and not isinstance(k, bool) for k in keys) and sorted(keys) == list(range(1, n + 1)):
            return [to_py(v[i]) for i in range(1, n + 1)]
        out = {}
        for k, val in items:
            out[to_py(k)] = to_py(val)
        return out
    if t == "userdata":
        return SECRET
    if t == "function":
        return "<function>"
    return "<%s>" % t


# --------------------------------------------------------------------------------------
# SavedVariables writer (the client's format, as in tests/fixtures/sv_v1_real.lua)
# --------------------------------------------------------------------------------------

def _quote(s):
    s = (s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "\\r")
         .replace("\0", "\\000"))
    return "\"" + s + "\""


def _number(v):
    if isinstance(v, int):
        return str(v)
    if math.isnan(v):
        return "nan"
    if math.isinf(v):
        return "inf" if v > 0 else "-inf"
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return "%.14g" % v


def _scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return _number(v)
    if isinstance(v, str):
        return _quote(v)
    return None


def _key(k):
    if isinstance(k, bool):
        return "[" + ("true" if k else "false") + "]"
    if isinstance(k, (int, float)):
        return "[" + _number(k) + "]"
    if isinstance(k, str):
        return "[" + _quote(k) + "]"
    return None


def _emit_table(tbl, out, skipped, path):
    items = list(tbl.items())       # the client writes in next() order
    n = 0
    present = {k for k, _ in items if isinstance(k, int) and not isinstance(k, bool)}
    while (n + 1) in present:
        n += 1
    for i in range(1, n + 1):       # array part: bare values
        _emit_value(None, tbl[i], out, skipped, "%s[%d]" % (path, i))
    for k, v in items:
        if isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= n:
            continue
        ks = _key(k)
        if ks is None:
            skipped.append(path + "[<%s key>]" % lua_type(k))
            continue
        _emit_value(ks, v, out, skipped, path + ks)


def _emit_value(keytext, v, out, skipped, path):
    prefix = (keytext + " = ") if keytext is not None else ""
    if lua_type(v) == "table":
        out.append(prefix + "{")
        _emit_table(v, out, skipped, path)
        out.append("},")
        return
    s = _scalar(v)
    if s is None:   # functions, userdata (secrets): the client does not save them
        skipped.append(path)
        return
    out.append(prefix + s + ",")


def write_saved_variables(lua_globals, names):
    """Returns (text, skipped paths) for the given SavedVariables names."""
    lines, skipped = [""], []
    for name in names:
        v = lua_globals[name]
        if v is None:
            continue
        if lua_type(v) == "table":
            lines.append(name + " = {")
            _emit_table(v, lines, skipped, name)
            lines.append("}")
        else:
            s = _scalar(v)
            if s is None:
                skipped.append(name)
                continue
            lines.append(name + " = " + s)
    return "\r\n".join(lines) + "\r\n", skipped


def parse_sv_with_slpp(text, name=None):
    """Parses a SavedVariables text with slpp (as the project's Python side does) and
    returns the value of the first (or the named) variable, exactly as slpp gives it.

    slpp quirks (slpp 1.2): an empty table is {}; in a table with both an array part and
    other keys, the array part gets 0-based integer keys; in strings only \\" is decoded,
    the escapes \\\\ \\n \\r \\000 stay as written. slpp_view() applies the same quirks to
    plain data, so parse_sv_with_slpp(g.save_sv()) == slpp_view(g.db()) is the round-trip
    check."""
    from slpp import slpp
    pattern = re.compile(r"^(\w+)\s*=\s*", re.M)
    matches = list(pattern.finditer(text))
    for i, m in enumerate(matches):
        if name is not None and m.group(1) != name:
            continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        return slpp.decode(text[m.end():end].strip())
    raise ValueError("no SavedVariables assignment%s found" % ("" if name is None else " for " + name))


def slpp_view(data):
    """What slpp should return for plain data (from Game.db()) written by save_sv():
    floats at the writer's 14 significant digits, strings with \\\\ \\n \\r \\000 left
    escaped, mixed tables with a 0-based array part."""
    if isinstance(data, bool) or data is None:
        return data
    if isinstance(data, float):
        return float(_number(data)) if not (math.isnan(data) or math.isinf(data)) else data
    if isinstance(data, int):
        return data
    if isinstance(data, str):
        return (data.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\0", "\\000"))
    if isinstance(data, list):
        return [slpp_view(v) for v in data]
    if isinstance(data, dict):
        n = 0
        while (n + 1) in data:
            n += 1
        out = {}
        for k, v in data.items():
            if isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= n:
                out[k - 1] = slpp_view(v)
            else:
                out[slpp_view(k) if isinstance(k, str) else k] = slpp_view(v)
        return out
    return data


# --------------------------------------------------------------------------------------
# Game
# --------------------------------------------------------------------------------------

class Game(object):
    """One simulated client session with the addon loaded.

    addon_files: None = the files listed in the addon's .toc; a list of paths = load those
                 instead (chunk names "@<Addon>/<file name>"); [] = no addon at all.
    sv_file / sv_text: a SavedVariables file to run after the addon's files.
    unverified: False calls Mock.removeUnverified() before anything is loaded.
    keep_unverified: with unverified=False, the Mock.UNVERIFIED entries to keep (all others
                 are removed), e.g. ["C_Timer.After callback firing"].
    prelude:     Lua source run after the mock is set up (and after removeUnverified) and
                 before the addon's files load, e.g. "C_TooltipInfo.GetInventoryItem = nil"
                 to take away an API the addon would otherwise capture at load time.
    """

    def __init__(self, addon_files=None, sv_file=None, unverified=True, sv_text=None, toc=None,
                 addon_name=ADDON_NAME, echo=False, keep_unverified=None, prelude=None):
        self.addon_name = addon_name
        self.unverified = unverified
        self.toc_path = toc or os.path.join(REPO_DIR, "addon", addon_name, addon_name + ".toc")
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.G = self.lua.globals()
        self._load_mock()
        self.mock = self.G.Mock
        self.mock.addonName = addon_name
        self.mock.echo = bool(echo)
        if not unverified:
            if keep_unverified:
                self.mock.removeUnverified(self.to_lua(list(keep_unverified)))
            else:
                self.mock.removeUnverified()
        elif keep_unverified:
            raise ValueError("keep_unverified needs unverified=False")
        if prelude:
            try:
                self.lua.execute(prelude)
            except LuaError as e:
                raise LuaLoadError("prelude failed: %s" % e)

        meta, toc_files, saved = {}, [], []
        if os.path.exists(self.toc_path):
            meta, toc_files, saved = parse_toc(self.toc_path)
        self.toc_meta = meta
        self.saved_variables = saved or [addon_name + "DB"]
        meta_table = self.lua.table()
        for k, v in meta.items():
            meta_table[k] = v
        self.mock.addonMeta[addon_name] = meta_table

        if addon_files is None:
            base = os.path.dirname(self.toc_path)
            addon_files = [os.path.join(base, f) for f in toc_files]
        self.addon_files = list(addon_files)
        self.ns = self.lua.table()
        self.mock.addon = self.ns
        for path in self.addon_files:
            chunk = "@%s/%s" % (addon_name, os.path.basename(path))
            res = self.mock.loadChunk(read_text(path), chunk, addon_name, self.ns)
            ok, err = (res if isinstance(res, tuple) else (res, None))
            if not ok:
                raise LuaLoadError("loading %s failed: %s" % (chunk, err))

        if sv_file is not None:
            sv_text = read_text(sv_file)
        self.sv_text = sv_text
        if sv_text is not None:
            res = self.mock.runSavedVariables(sv_text, "@WTF/SavedVariables/%s.lua" % addon_name)
            ok, err = (res if isinstance(res, tuple) else (res, None))
            if not ok:
                raise LuaLoadError("SavedVariables failed: %s" % err)
        self._init_args = dict(addon_files=self.addon_files, unverified=unverified, toc=toc,
                               addon_name=addon_name, echo=echo, keep_unverified=keep_unverified,
                               prelude=prelude)

    def _load_mock(self):
        f = self.G.loadstring(read_text(MOCK_PATH), "@tests/wowmock.lua")
        if isinstance(f, tuple):
            raise LuaLoadError("wowmock.lua: %s" % (f[1],))
        try:
            f()
        except LuaError as e:
            raise LuaLoadError("wowmock.lua: %s" % e)

    # ---- driving the client -------------------------------------------------------------
    def login(self, advance=10.0):
        """The client's login sequence, then `advance` seconds of game time. Besides the
        task's sequence it fires UPDATE_INSTANCE_INFO and the two UNIT_THREAT events once,
        as the real client did (probe 0.1.3 counted each once after login)."""
        m = self.mock
        m.fire("ADDON_LOADED", self.addon_name)
        m.fire("PLAYER_LOGIN")
        m.fire("PLAYER_ENTERING_WORLD", True, False)
        m.fire("SPELLS_CHANGED")
        m.fire("BAG_UPDATE_DELAYED")
        m.fire("UPDATE_INSTANCE_INFO")
        m.fire("UNIT_THREAT_LIST_UPDATE", "player")
        m.fire("UNIT_THREAT_SITUATION_UPDATE", "player")
        if advance:
            self.advance(advance)
        return self

    def logout(self):
        self.mock.logout()

    def to_lua(self, value):
        """Python dicts/lists/tuples to Lua tables (recursively); other values unchanged."""
        if isinstance(value, dict):
            return self.lua.table_from({k: self.to_lua(v) for k, v in value.items()})
        if isinstance(value, (list, tuple)):
            t = self.lua.table()
            for i, v in enumerate(value):
                t[i + 1] = self.to_lua(v)
            return t
        return value

    def fire(self, event, *args):
        return self.mock.fire(event, *[self.to_lua(a) for a in args])

    def advance(self, seconds, step=DEFAULT_STEP):
        self.mock.advance(seconds, step)

    def enter_combat(self):
        self.mock.enterCombat()

    def leave_combat(self):
        self.mock.leaveCombat()

    def slash(self, text):
        """Runs a slash command; returns the chat lines it printed (synchronously)."""
        before = len(self.mock.chat)
        res = self.mock.runSlash(text)
        ok, info = (res if isinstance(res, tuple) else (res, None))
        if not ok and isinstance(info, str) and info.startswith("no handler"):
            raise KeyError("%s: %s" % (text, info))
        return self.chat[before:]

    def __getattr__(self, name):
        # Mock pass-through: g.setTarget({...}), g.openBank(), ...
        if name.startswith("_") or name in ("mock", "lua", "G"):
            raise AttributeError(name)
        value = self.mock[name]
        if value is None:
            raise AttributeError("Mock has no %r" % name)
        if lua_type(value) == "function":
            def call(*args):
                return value(*[self.to_lua(a) for a in args])
            call.__name__ = name
            return call
        return value

    # ---- observations -------------------------------------------------------------------
    def _list(self, tbl):
        return [tbl[i] for i in range(1, len(tbl) + 1)]

    @property
    def chat(self):
        return [str(x) for x in self._list(self.mock.chat)]

    @property
    def errors(self):
        return [to_py(e) for e in self._list(self.mock.errors)]

    @property
    def forbidden(self):
        return [to_py(e) for e in self._list(self.mock.forbidden)]

    @property
    def warnings(self):
        return [str(x) for x in self._list(self.mock.warnings)]

    @property
    def logging_calls(self):
        return [to_py(e) for e in self._list(self.mock.loggingCalls)]

    def popup_text(self):
        """Text of the addon's popup: the last text put into an EditBox."""
        return self.mock.lastEditBoxText()

    def static_popup(self):
        """(which, text) of the StaticPopup shown now, or None."""
        res = self.mock.popupShown()
        if res is None:
            return None
        return res if isinstance(res, tuple) else (res, None)

    def accept_popup(self):
        return self.mock.acceptPopup()

    def cancel_popup(self):
        return self.mock.cancelPopup()

    def db_lua(self):
        return self.G[self.saved_variables[0]]

    def db(self):
        """The addon's SavedVariables table as plain Python data."""
        return to_py(self.db_lua())

    def secret_path(self, value=None, name="DB"):
        """Path of the first secret value inside `value` (default: the DB), or None."""
        if value is None:
            value = self.db_lua()
        return self.mock.isSecretAnywhere(value, name)

    # ---- SavedVariables -----------------------------------------------------------------
    def save_sv(self, path=None):
        """Writes the SavedVariables like the client (CRLF, '["key"] = value,' lines).
        Returns the text; writes it to `path` too if given."""
        text, skipped = write_saved_variables(self.G, self.saved_variables)
        self.sv_skipped = skipped
        if path is not None:
            with open(path, "wb") as fh:
                fh.write(text.encode("utf-8"))
        return text

    def load_sv(self, text):
        """A fresh Game (same addon files and options) that starts from this SavedVariables
        text, as after /reload."""
        args = dict(self._init_args)
        return Game(sv_text=text, **args)


__all__ = ["Game", "LuaLoadError", "DEFAULT_STEP", "SECRET", "Secret", "to_py", "parse_toc",
           "parse_sv_with_slpp", "slpp_view",
           "write_saved_variables", "read_text", "REPO_DIR", "TESTS_DIR", "FIXTURES_DIR", "ADDON_NAME"]
