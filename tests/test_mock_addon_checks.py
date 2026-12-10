"""Checks on tests/test_addon.py that need no addon.

test_addon.py is only compiled while the addon is being rewritten, so nothing runs it. These
tests make sure it would run as written: every name resolves, every call to a harness method,
test helper or module function binds to its signature, every attribute it reads from a Game,
from Mock or from the client's globals exists, every regular expression compiles, and the
mock controls the scenarios drive behave as the scenarios expect (on a client without the
addon: Game(addon_files=[])).

Run from the repository root:
    .venv\\Scripts\\python -m unittest discover -s tests -p "test_mock_*.py" -v
"""

import ast
import builtins
import inspect
import os
import py_compile
import re
import symtable
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import DEFAULT_STEP, TESTS_DIR, Game, parse_sv_with_slpp, read_text, to_py  # noqa: E402
import test_addon as T  # noqa: E402  (defines constants and classes only; nothing runs on import)

ADDON_TESTS = os.path.join(TESTS_DIR, "test_addon.py")
SOURCE = read_text(ADDON_TESTS)
TREE = ast.parse(SOURCE, ADDON_TESTS)

# Variables of test_addon.py that hold a Game (checked to be complete below).
GAME_VARS = {"g", "g2", "full", "stripped", "owned", "mine", "user", "game"}
RE_FUNCS = {"search", "match", "fullmatch", "sub", "compile", "findall", "split"}


def bare(**kw):
    return Game(addon_files=[], **kw)


def is_game_expr(node):
    """g, owned, ... or self.g (S03 keeps its client on the class)."""
    if isinstance(node, ast.Name):
        return node.id in GAME_VARS
    return (isinstance(node, ast.Attribute) and node.attr == "g" and isinstance(node.value, ast.Name)
            and node.value.id == "self")


def methods_of(class_node):
    return [n for n in class_node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


class StaticChecksTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.g = bare()
        cls.g.save_sv()         # sets g.sv_skipped, an attribute the tests read

    def test_compiles(self):
        py_compile.compile(ADDON_TESTS, doraise=True)

    def test_every_name_resolves(self):
        top = symtable.symtable(SOURCE, ADDON_TESTS, "exec")
        module_names = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported()}
        known = module_names | set(dir(builtins)) | {"__file__", "__name__"}
        bad = []

        def walk(table):
            for sym in table.get_symbols():
                if not sym.is_referenced() or sym.is_assigned() or sym.is_imported() or sym.is_parameter():
                    continue
                if (table.get_type() == "module" or sym.is_global()) and sym.get_name() not in known:
                    bad.append("%s: %s" % (table.get_name(), sym.get_name()))
            for child in table.get_children():
                walk(child)
        walk(top)
        self.assertEqual(bad, [], "names that resolve nowhere")

    def test_game_variables_are_the_known_ones(self):
        makers = {"Game", "start", "load_sv"}
        for node in ast.walk(TREE):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                f = node.value.func
                name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else None)
                if name in makers:
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            self.assertIn(target.id, GAME_VARS, "line %d" % node.lineno)
                        else:
                            self.assertTrue(isinstance(target, ast.Attribute) and target.attr == "g",
                                            "line %d" % node.lineno)

    def test_game_mock_and_global_attributes_exist(self):
        g = self.g
        game_attrs = set(dir(Game)) | set(vars(g))
        missing = []
        for node in ast.walk(TREE):
            if not isinstance(node, ast.Attribute):
                continue
            where = "line %d: " % node.lineno
            if is_game_expr(node.value):
                if node.attr not in game_attrs and g.mock[node.attr] is None:
                    missing.append(where + "Game/Mock has no %r" % node.attr)
            elif isinstance(node.value, ast.Attribute) and is_game_expr(node.value.value):
                holder = node.value.attr
                if holder == "mock" and g.mock[node.attr] is None:
                    missing.append(where + "Mock has no %r" % node.attr)
                elif holder == "G" and g.G[node.attr] is None:
                    missing.append(where + "the client has no global %r" % node.attr)
        self.assertEqual(missing, [])

    def test_calls_bind_to_their_signatures(self):
        """Arity and keyword names of calls to Game methods, test helpers (self.x) and module
        functions."""
        problems = []
        checked = 0
        for cls_node in [n for n in TREE.body if isinstance(n, ast.ClassDef)]:
            cls = getattr(T, cls_node.name)
            for node in ast.walk(cls_node):
                problems += self.bind_problems(node, cls)
                checked += 1
        for node in ast.walk(TREE):
            problems += self.bind_problems(node, None)
        self.assertEqual(sorted(set(problems)), [])
        self.assertGreater(checked, 1000)

    def bind_problems(self, node, cls):
        if not isinstance(node, ast.Call):
            return []
        if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
            return []
        f, fn, bound = node.func, None, False
        if cls is None and isinstance(f, ast.Name) and inspect.isfunction(getattr(T, f.id, None)):
            fn = getattr(T, f.id)
        elif cls is None and isinstance(f, ast.Name) and f.id == "Game":
            fn, bound = Game.__init__, True
        elif cls is not None and isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                and f.value.id == "self" and callable(getattr(cls, f.attr, None)) \
                and inspect.isfunction(getattr(cls, f.attr)):
            fn, bound = getattr(cls, f.attr), True
        elif cls is None and isinstance(f, ast.Attribute) and is_game_expr(f.value) \
                and inspect.isfunction(getattr(Game, f.attr, None)):
            fn, bound = getattr(Game, f.attr), True
        if fn is None:
            return []
        args = [None] * (len(node.args) + (1 if bound else 0))
        try:
            inspect.signature(fn).bind(*args, **{k.arg: None for k in node.keywords})
        except TypeError as e:
            return ["line %d: %s(): %s" % (node.lineno, fn.__name__, e)]
        return []

    def test_self_attributes_resolve(self):
        assigned = {}
        for cls_node in [n for n in TREE.body if isinstance(n, ast.ClassDef)]:
            names = set()
            for node in ast.walk(cls_node):
                if isinstance(node, (ast.Assign, ast.AugAssign)):
                    for t in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) \
                                and t.value.id in ("cls", "self"):
                            names.add(t.attr)
            assigned[cls_node.name] = names
        missing = []
        for cls_node in [n for n in TREE.body if isinstance(n, ast.ClassDef)]:
            cls = getattr(T, cls_node.name)
            known = set()
            for base in cls.__mro__:
                known |= assigned.get(base.__name__, set())
            for node in ast.walk(cls_node):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
                    if not hasattr(cls, node.attr) and node.attr not in known:
                        missing.append("%s line %d: self.%s" % (cls_node.name, node.lineno, node.attr))
        self.assertEqual(missing, [])

    def test_regular_expressions_compile(self):
        patterns = []
        for node in ast.walk(TREE):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            f = node.func
            arg = None
            if isinstance(f.value, ast.Name) and f.value.id == "re" and f.attr in RE_FUNCS and node.args:
                arg = node.args[0]
            elif f.attr in ("assertRegex", "assertNotRegex") and len(node.args) > 1:
                arg = node.args[1]
            if arg is None:
                continue
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                patterns.append((node.lineno, arg.value))
            elif isinstance(arg, ast.Name) and isinstance(getattr(T, arg.id, None), str):
                patterns.append((node.lineno, getattr(T, arg.id)))
            elif isinstance(arg, ast.Name) and arg.id == "pattern":
                continue        # the loop over TEXT_KEY_RES, compiled below
            elif isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Mod) and isinstance(arg.left, ast.Constant):
                patterns.append((node.lineno, arg.left.value.replace("%s", "X").replace("%d", "1")))
            else:
                self.fail("line %d: a pattern this check can't read" % node.lineno)
        for name in dir(T):
            if name.endswith("_RE") and isinstance(getattr(T, name), str):
                patterns.append((name, getattr(T, name)))
        patterns += [("TEXT_KEY_RES[%s]" % k, v) for k, v in T.TEXT_KEY_RES.items()]
        for where, pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as e:
                self.fail("%s: %r: %s" % (where, pattern, e))
        self.assertGreater(len(patterns), 15)

    def test_expected_values_match_the_mock(self):
        """Constants the scenarios compare with, checked against the mock (and so the probe)."""
        g = self.g
        auras = to_py(g.lua.execute(
            "local out = {} for i = 1, 40 do local a = C_UnitAuras.GetAuraDataByIndex('player', i, 'HELPFUL') "
            "if not a then break end out[#out + 1] = { a.spellId, a.sourceUnit or '' } end return out"))
        self.assertEqual(sorted(a[0] for a in auras), T.AURA_IDS)
        self.assertEqual(sorted(a[0] for a in auras if a[1] == "player"), T.MY_AURA_IDS)
        self.assertEqual(g.lua.execute("return select('#', UnitAttackSpeed('player')), UnitAttackSpeed('player')"),
                         (3, 1.9, None, None), "probe 0.1.3 l.36: 1.9, nil, nil")
        for slot, want in ((16, T.SLOT16), (17, T.SLOT17)):
            self.assertIn("|H" + want["item_string"] + "|h", g.G.GetInventoryItemLink("player", slot))
        # talents: clusters of node x (gap > 1200) give the design's "0/25/12"
        xs = sorted(to_py(g.lua.execute(
            "local out = {} for _, id in ipairs(C_Traits.GetTreeNodes(%d)) do "
            "local n = C_Traits.GetNodeInfo(%d, id) out[#out + 1] = { n.posX, n.currentRank } end return out"
            % (T.TREE_ID, T.CONFIG_ID))))
        clusters = [[xs[0]]]
        for a, b in zip(xs, xs[1:]):
            (clusters.append([b]) if b[0] - a[0] > 1200 else clusters[-1].append(b))
        self.assertEqual("/".join(str(sum(r for _, r in c)) for c in clusters), "0/25/12")
        self.assertEqual(sum(1 for x in xs if x[1] > 0), T.RANKED_NODES)


LINE = {"l": "Holy Shield", "r": "10 sec cooldown", "c": "ffffff"}
ITEM = {"slot": 16, "item_string": T.SLOT16["item_string"], "item_id": 279886, "enchant_id": 853, "name": "Sacrificial Sword",
        "link": "<link>", "stats": {"ITEM_MOD_STAMINA_SHORT": 8}, "tooltip": [LINE, {"l": "Durability 90 / 90", "v": True}],
        "v_durability": {"cur": 90, "max": 90}}


def valid_snapshot(sid, digest, when, reason="login"):
    """A hand-built snapshot with every required field (values don't matter here)."""
    stats = {k: 1 for k in T.STATS_KEYS[0]}
    stats["ratings"] = [{"index": 4, "name": "CR_PARRY", "rating": 15, "bonus": 1}]
    return {
        "id": sid, "schema_version": 2, "addon_version": "0.2.0", "reason": reason, "time": when,
        "date": "2026-12-08 22:00:08", "hash": digest, "complete": True, "missing": [], "api": {"anything": "goes"},
        "header": {"name": "Phiir", "guid": T.PLAYER_GUID, "level": 46, "class": "Paladin", "class_file": "PALADIN",
                   "class_id": 2, "in_instance": False, "out_of_combat": True, "health_max": 3956, "health": 3956,
                   "full_health": True, "mana_max": 1949, "full_mana": "unknown",
                   "instance": {"name": "Eastern Kingdoms", "type": "none", "max_players": 0},
                   "build": {"version": "1.60.1", "build": "71346", "date": "Nov 1 2026", "interface": 16001}},
        "stats": stats,
        "auras": [{"filter": "HELPFUL", "v_index": 4, "spell_id": 20217, "name": "Blessing of Kings", "mine": True,
                   "from_player": True, "source": "player", "tooltip": [LINE]}],
        "talents": {"config_id": 268209, "tree_ids": [1100], "points": 37, "summary": "0/25/12",
                    "tabs": [{"index": 1, "name": "Holy", "points": 0, "min_x": 1620, "max_x": 3420}],
                    "nodes": [{"node_id": 105320, "rank": 1, "max_rank": 1, "rank_raw": {"current": 1, "active": 0}}]},
        "spellbook": {"tabs": [{"index": 1, "name": "General", "offset": 0, "count": 10}],
                      "spells": [{"slot": 49, "tab": 2, "name": "Holy Shield", "spell_id": 20925, "rank": "Rank 1",
                                  "cost": [{"type": 0, "name": "MANA", "cost": 90, "min_cost": 90}],
                                  "v_cooldown": {"start": 0, "duration": 0}, "tooltip": [LINE]}]},
        "equipped": [dict(ITEM)],
        "bags": {"scanned": [{"bag": 0, "slots": 20, "kind": "Backpack"}], "gear": [dict(ITEM, slot=None, bag=0, bag_slot=6)],
                 "consumables": [{"item_id": 8766, "count": 26, "name": "Morning Glory Dew", "use": "Use: ..."}]},
    }


def valid_pull(pid, start, stop, clock="anchored"):
    return {"id": pid, "schema_version": 2, "addon_version": "0.2.0", "start": start, "stop": stop,
            "duration": stop - start, "clock": clock, "clock_err": 0.0125, "date": "2026-12-08 22:01:00",
            "zone": "Searing Gorge", "subzone": "", "in_instance": True, "level": 46, "logging": True, "advanced": "1",
            "instance": {"name": "Krol'dok Stronghold", "type": "party", "difficulty_id": 1,
                         "difficulty_name": "Normal", "map_id": 2821},
            "buffs": [20217], "buffs_mine": [20217], "buffs_source": "cache", "target": {"name": "Mob", "level": 41},
            "died": False, "diag": {"secrets": {"health": True, "power": True, "aura": True, "threat": True},
                                    "threat": {}, "restricted": {}, "logging": {"start": True, "at_2s": True}}}


def drop_none(d):
    return {k: v for k, v in d.items() if v is not None}


class HelperLogicTest(unittest.TestCase):
    """test_addon.py's own checks, fed hand-built records: the valid ones pass, each broken
    one fails."""

    def setUp(self):
        self.t20 = T.S20SchemaNamesTest("test_20a_field_names_are_the_designs")
        self.t06 = T.S06IncompleteTest("test_06d_retries_stop_after_three_attempts")

    def test_field_name_checks(self):
        s = valid_snapshot(1, "a" * 16, 100)
        s["equipped"] = [drop_none(r) for r in s["equipped"]]
        s["bags"]["gear"] = [drop_none(r) for r in s["bags"]["gear"]]
        self.t20.check_snapshot(s)
        slim = {k: v for k, v in s.items() if k not in ("spellbook", "bags")}
        slim["slim"] = True
        self.t20.check_snapshot(slim)
        self.t20.check_pull(valid_pull(1, 150.5, 160.25))
        self.t20.check_pull({k: v for k, v in valid_pull(2, 1, 2, "coarse").items()
                             if k not in ("clock_err", "target", "instance", "advanced", "zone", "subzone")})

        def broken(path, change):
            bad = valid_snapshot(1, "a" * 16, 100)
            bad["equipped"] = [drop_none(r) for r in bad["equipped"]]
            bad["bags"]["gear"] = [drop_none(r) for r in bad["bags"]["gear"]]
            change(bad)
            with self.assertRaises(AssertionError, msg=path):
                self.t20.check_snapshot(bad)
        broken("misnamed header field", lambda b: b["header"].update(healthMax=b["header"].pop("health_max")))
        broken("unknown snapshot field", lambda b: b.update(foo=1))
        broken("missing hash", lambda b: b.pop("hash"))
        broken("tooltip line field", lambda b: b["auras"][0]["tooltip"].append({"text": "x"}))
        broken("item field", lambda b: b["equipped"][0].update(itemID=1))
        broken("stats key", lambda b: b["stats"].update(UnitPower=1))
        broken("rating field", lambda b: b["stats"]["ratings"][0].pop("rating"))
        broken("node field", lambda b: b["talents"]["nodes"][0].update(currentRank=1))
        broken("spell cost field", lambda b: b["spellbook"]["spells"][0]["cost"][0].update(minCost=1))
        broken("bag consumable field", lambda b: b["bags"]["consumables"][0].update(itemID=1))
        broken("slim spellbook not optional in a full snapshot", lambda b: b.pop("spellbook"))
        for change in (lambda p: p.pop("buffs_mine"), lambda p: p["diag"]["secrets"].pop("threat"),
                       lambda p: p.update(clockErr=0.1), lambda p: p["target"].update(guid="x")):
            p = valid_pull(1, 150.5, 160.25)
            change(p)
            with self.assertRaises(AssertionError):
                self.t20.check_pull(p)

    def test_record_consistency_checks(self):
        def db(snaps, pulls=(), version=T.SCHEMA):
            return {"schema_version": version, "snapshots": list(snaps), "pulls": list(pulls)}
        ok = db([valid_snapshot(1, "a", 100), valid_snapshot(2, "b", 200), valid_snapshot(3, "b", 300, "force")],
                [valid_pull(1, 150.5, 160.25), valid_pull(2, 250, 260, "coarse")])
        self.t20.assertRecordsConsistent(ok)
        self.t20.assertRecordsConsistent(db([valid_snapshot(1, "a", 250)], [valid_pull(1, 250, 260, "coarse")]))
        self.t20.assertRecordsConsistent(db([valid_snapshot(2, "a", 1), valid_snapshot(1, "a", 1)], version=T.SCHEMA + 1))
        for bad in (db([valid_snapshot(1, "a", 100), valid_snapshot(2, "a", 200, "equipment")]),     # duplicate
                    db([valid_snapshot(1, "a", 155)], [valid_pull(1, 150.5, 160.25)]),            # in combat
                    db([valid_snapshot(1, "a", 252)], [valid_pull(1, 250, 260, "coarse")]),         # in combat
                    db([valid_snapshot(2, "a", 100), valid_snapshot(1, "b", 200)]),                 # IDs
                    db([valid_snapshot(1, "a", 100)], [valid_pull(2, 1, 2), valid_pull(1, 3, 4)])):  # pull IDs
            with self.assertRaises(AssertionError):
                self.t20.assertRecordsConsistent(bad)

    def test_request_frames(self):
        g = bare()
        link = g.G.GetInventoryItemLink("player", 17)
        g.setUncached(T.OLD_SHIELD, "never")
        g.G.C_Item.GetItemInfo(link)
        after = g.mock.now()
        for _ in range(3):
            g.advance(1.0)
            g.G.C_Item.GetItemInfo(link)
            g.G.C_Item.GetItemInfo(link)        # twice in a frame: one frame
        frames = self.t06.request_frames(g, T.OLD_SHIELD, after)
        self.assertEqual(len(frames), 3)
        self.assertEqual(frames, sorted(frames))
        self.assertEqual(self.t06.request_frames(g, T.OLD_SHIELD, -1), sorted(set([frames[0] - 40] + frames)))
        self.assertEqual(self.t06.request_frames(g, T.DRINK, -1), [])

    def test_warnings_in_the_failure_message(self):
        g = bare()
        g.lua.execute("CreateFrame('Frame'):SetToplevel(true)")
        self.assertIn("SetToplevel", self.t20.warning_text(g))
        self.assertEqual(self.t20.warning_text(bare()), "")


class ScenarioControlsReplayTest(unittest.TestCase):
    """The controls scenarios 6, 8, 14-19 drive, on a client without the addon."""

    def test_prelude_takes_c_tooltipinfo_item_functions_away(self):
        g = bare(prelude=T.NO_ITEM_TOOLTIPINFO)
        for name in ("GetInventoryItem", "GetBagItem", "GetHyperlink"):
            self.assertIsNone(g.G.C_TooltipInfo[name], name)
        self.assertIsNotNone(g.G.C_TooltipInfo.GetSpellByID)
        lines = g.lua.execute(
            "local t = CreateFrame('GameTooltip', 'FplTestTip', nil, 'GameTooltipTemplate') "
            "t:SetOwner(WorldFrame, 'ANCHOR_NONE') t:SetInventoryItem('player', 16) local out = {} "
            "for i = 1, t:NumLines() do out[i] = _G['FplTestTipTextLeft' .. i]:GetText() end return out")
        lines = to_py(lines)
        self.assertEqual(len(lines), 14)
        self.assertTrue(lines[11].startswith("Sell Price: 1|A:coin-gold:14:14:2:0|a"))
        self.assertEqual(lines[12:], ["ItemID", "IconID"])
        self.assertIsNone(g.load_sv(g.save_sv()).G.C_TooltipInfo.GetInventoryItem, "load_sv keeps the prelude")
        self.assertEqual(g.errors, [])

    def test_item_that_never_loads_and_the_request_log(self):
        g = bare()
        link = g.G.GetInventoryItemLink("player", 17)
        g.setUncached(T.OLD_SHIELD, "never")
        for _ in range(3):
            self.assertIsNone(g.G.C_Item.GetItemInfo(link))
            g.advance(2.0)
        self.assertIsNone(g.G.C_Item.GetItemInfo(link), "never loads")
        log = to_py(g.mock.itemRequests)
        self.assertEqual([r["id"] for r in log], [T.OLD_SHIELD] * 4)
        self.assertEqual(len({r["frame"] for r in log}), 4)
        self.assertEqual([r["time"] for r in log], sorted(r["time"] for r in log))
        g.setUncached(T.OLD_SHIELD, False)
        self.assertEqual(g.G.C_Item.GetItemInfo(link)[0], "Twilight Barrier")
        g.setUncached(T.OLD_SHIELD)
        self.assertIsNone(g.G.C_Item.GetItemInfo(link))
        g.advance(1.0)
        self.assertEqual(g.G.C_Item.GetItemInfo(link)[0], "Twilight Barrier", "an ordinary uncached item loads in 1 s")
        self.assertRaises(Exception, g.setUncached, T.OLD_SHIELD, "sometimes")
        self.assertEqual(g.errors, [])

    def test_unverified_with_and_without_timer_callbacks(self):
        for keep, fires in (([T.TIMERS], True), (None, False)):
            g = bare(unverified=False, keep_unverified=keep)
            g.lua.execute("FIRED = false C_Timer.After(1, function() FIRED = true end)")
            g.advance(2.0)
            self.assertIs(g.G.FIRED, fires, keep)
            self.assertIsNone(g.G.ITEM_ENCHANT_TIME_LEFT_MIN)
            self.assertIsNone(g.G.TRANSMOGRIFIED_HEADER)
            self.assertIsNone(g.G.StaticPopup_Show)
            self.assertEqual(g.errors, [])

    def test_frames(self):
        g = bare()
        g.lua.execute("D = {} local prev = GetTime() F = CreateFrame('Frame') F:SetScript('OnUpdate', "
                      "function(self, e) local t = GetTime() D[#D + 1] = { e, t - prev } prev = t end)")
        g.advance(30.0, T.SLOW_FRAME)
        slow = to_py(g.G.D)
        self.assertEqual(len(slow), 75)
        self.assertTrue(all(abs(e - 0.4) < 1e-9 and abs(d - 0.4) < 1e-6 for e, d in slow))
        g.lua.execute("D = {}")
        g.advance(3.0)
        fast = to_py(g.G.D)
        self.assertEqual(len(fast), round(3.0 / DEFAULT_STEP))
        self.assertTrue(all(d < 0.05 for _, d in fast), "every default frame is clearly under 50 ms")

    def test_combat_secrecy_switches(self):
        g = bare()
        g.enter_combat()
        self.assertTrue(g.mock.isSecret(g.lua.execute(
            "return C_UnitAuras.GetAuraDataByIndex('player', 1, 'HELPFUL').spellId")))
        g.lua.execute("PAYLOAD = nil EV = CreateFrame('Frame') EV:RegisterEvent('UNIT_AURA') "
                      "EV:SetScript('OnEvent', function(_, _, unit, info) PAYLOAD = info end)")
        g.addAura({"spellId": 20911, "name": "Blessing of Sanctuary", "icon": 135911, "duration": 300})
        self.assertTrue(g.mock.isSecret(g.G.PAYLOAD.addedAuras[1].spellId), "the event payload is secret too")
        g.mock.secretAurasInCombat = False
        self.assertEqual(g.lua.execute("return C_UnitAuras.GetAuraDataByIndex('player', 1, 'HELPFUL').spellId"),
                         2580)
        g.leave_combat()
        g.addAura({"spellId": 19740, "name": "Blessing of Might", "icon": 135908, "duration": 300})
        self.assertEqual(g.G.PAYLOAD.addedAuras[1].spellId, 19740)
        self.assertEqual(g.errors, [])

    def test_cosmetic_controls(self):
        g = bare()

        def left(slot):
            return to_py(g.lua.execute(
                "local d = C_TooltipInfo.GetInventoryItem('player', %d) local t = {} "
                "for i, l in ipairs(d.lines) do t[i] = l.leftText or '' end return t" % slot))
        g.setTempEnchant(16, T.TEMP_ENCHANT, 3600)
        self.assertIn(T.TEMP_ENCHANT + " (1 hour)", left(16))
        g.advance(600.0)
        self.assertIn(T.TEMP_ENCHANT + " (50 min)", left(16))
        g.setTempEnchant(16, T.TEMP_ENCHANT, 7200)
        self.assertIn(T.TEMP_ENCHANT + " (2 hrs)", left(16))
        g.setTempEnchant(16, T.TEMP_ENCHANT, 45)
        self.assertIn(T.TEMP_ENCHANT + " (45 sec)", left(16))
        g.setTransmog(16, "Ashbringer")
        self.assertEqual(left(16)[1:3], ["Transmogrified to:", "Ashbringer"])
        g.setEquipmentSet(16, "Tank")
        self.assertIn("Equipment Sets: |cFFFFFFFFTank|r", left(16))
        self.assertEqual(g.errors, [])

    def test_savedvariables_texts_of_the_scenarios(self):
        for text, settings in ((T.SV_SCHEMA_NEWER, {"keep_pulls": 2}), (T.SV_KEEP_ONE_FULL, {"keep_full_snapshots": 1}),
                               (T.schema2_file(keep_texts=2), {"keep_texts": 2}),
                               (T.SV_SCHEMA2_PARTIAL, {"keep_pulls": 50})):
            g = bare(sv_text=text)
            self.assertEqual(g.db()["settings"], settings)
            out = g.save_sv()
            self.assertEqual(parse_sv_with_slpp(out), parse_sv_with_slpp(text))
            self.assertEqual(bare(sv_text=text).save_sv(), out, "the same file is written the same way")
        self.assertEqual(bare(sv_text=T.SV_SCHEMA_NEWER).db()["schema_version"], 4)

    def test_logging_instance_and_reload_controls(self):
        g = bare()
        g.setLogging(True)
        self.assertTrue(g.isLogging())
        self.assertEqual(g.logging_calls, [], "setLogging calls nothing")
        g.setInstance()
        self.assertEqual(g.lua.execute("return IsInInstance()"), (True, "party"))
        g.leaveInstance()
        self.assertEqual(g.lua.execute("return IsInInstance()"), (False, "none"))
        g2 = g.load_sv(g.save_sv())
        self.assertFalse(g2.isLogging(), "a reloaded client starts with the mock's defaults")
        g2.setLogging(True)
        g2.login()
        self.assertTrue(g2.isLogging())
        self.assertEqual(g.errors + g2.errors, [])

    def test_forbidden_event_names_the_addon(self):
        g = bare()
        g.lua.execute("CreateFrame('Frame'):RegisterEvent('COMBAT_LOG_EVENT_UNFILTERED')")
        self.assertEqual([f["addon"] for f in g.forbidden], ["ForeverProtLogger"])


if __name__ == "__main__":
    unittest.main()
