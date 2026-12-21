"""Scenario tests for ForeverProtLogger in the simulated WoW: Forever client.

One test method per scenario (or sub-scenario) of docs/addon-design.md, "Test scenarios"
1-21 (classes S01-S21); the comment above each
method names the design sections it checks. Every test ends with assertClean(): no Lua
error reached the client (Mock.errors is empty), no secret value is stored anywhere in
ForeverProtLoggerDB (Mock.isSecretAnywhere(DB) is nil), no two adjacent snapshots have the
same hash unless the later one was forced, snapshot and pull IDs increase, no snapshot was
taken inside a recorded pull and, unless the scenario provokes one, DB.errors is empty.

Where the design leaves a detail open (wording of chat lines, layout of a field), the test
uses the weaker reading and says so.

The mock removes everything 0.2.0's design assumed (most of it since confirmed) with
Game(unverified=False); that
includes "a C_Timer.After callback firing", so no timer callback runs at all (no login
snapshot, no debounced trigger). Tests that need the timers but none of the other assumed
APIs pass keep_unverified=[TIMERS].

Do not run this file against the addon while it is being rewritten; it is only compiled
(py_compile) and its use of the harness is checked by tests/test_mock_selftest.py.

Run from the repository root (PowerShell):
    .venv\\Scripts\\python -m unittest discover -s tests -p test_addon.py -v
"""

import json
import os
import re
import unittest

from harness import DEFAULT_STEP, FIXTURES_DIR, Game, parse_saved, saved_view, write_saved_variables

SV_V1 = os.path.join(FIXTURES_DIR, "sv_v1_real.lua")
ADDON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "addon", "ForeverProtLogger")
with open(os.path.join(ADDON_DIR, "ForeverProtLogger.toc"), encoding="utf-8") as _toc:
    VERSION = re.search(r"^## Version:\s*(\S+)", _toc.read(), re.M).group(1)    # the TOC is the version's source
SCHEMA = 3                  # SavedVariables schema (ForeverProtLogger.lua SCHEMA_VERSION)
# Design: "SavedVariables schema 2" > settings (all eight, with these defaults).
DEFAULT_SETTINGS = {"autolog": True, "keep_pulls": 300, "keep_full_snapshots": 3, "keep_snapshots": 30,
                    "keep_texts": 3000, "threat": True, "threat_max_samples": 600, "keep_threat_pulls": 100}
TIMERS = "C_Timer.After callback firing"     # the Mock.UNVERIFIED entry for timer callbacks
SLOW_FRAME = 0.4                             # seconds: a frame too long to anchor the clock on

# Values the real client returned (docs/probe/probe-0.1.3.txt, 2026-12-08).
LEVEL = 46
PLAYER_NAME = "Phiir"
PLAYER_GUID = "Player-6925-003DB1F8"
AURA_IDS = [2580, 10300, 20217, 25780, 1279399, 1283391]   # sorted by spell ID
KINGS = 20217
CAMPFIRE = 1283391          # the one aura with no source unit
MY_AURA_IDS = [2580, 10300, 20217, 25780, 1279399]          # sourceUnit == "player"
CONFIG_ID = 268209
TREE_ID = 1100
RANKED_NODES = 14
TALENT_POINTS = 37
HOLY_SHIELD_SLOT = 49
HOLY_SHIELD_ID = 20925
SPELLBOOK_SLOTS = 103
SPELLBOOK_TABS = 4
SLOT16 = {"item_id": 279886, "enchant_id": 853, "item_string": "item:279886:853:::::::46:1486::11:::::::"}
SLOT17 = {"item_id": 275051, "enchant_id": 463, "item_string": "item:275051:463:::::::46:1486::11:::::::"}

# SYNTHETIC mock data used to change the character.
OTHER_SHIELD = 7726          # Aegis of the Scarlet Commander, in bag 0 slot 6
OLD_SHIELD = 275051
DRINK, DRINK_BAG, DRINK_SLOT = 8766, 0, 2      # Morning Glory Dew x20
TARGET = {"name": "Ridge Stalker Patriarch", "level": 41}

# The design doc's "Assumed" API list, as bare names (scenario 14).
ASSUMED_NAMES = [
    "UnitDefenseSkill", "GetExpertisePercent", "GetNumUnspentTalents", "GetTraitDescription",
    "GetGroupDisplayInfoByTreeID", "GetSpecializationInfo", "GetSpellBaseCooldown", "GetUnitBuffByAuraInstanceID",
    "GetUnitAura", "GetBagItem", "GetHyperlink", "SetUnitAura", "SetBagItem", "IsEquippableItem",
    "RequestLoadItemDataByID", "GetInventoryItemDurability", "UnitHealth", "IsMounted", "IsResting",
    "GetRealZoneText", "GetSubZoneText", "GetBestMapForUnit", "UnitRace", "UnitFactionGroup", "GetRealmName",
    "GetCVar", "InCombatLockdown", "UnitAffectingCombat", "StaticPopup_Show", "StaticPopupDialogs",
]

DATE_RE = r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$"
HASH_RE = r"^[0-9a-fA-F]{16}$"
REMINDER_RE = r"/reload or log out to write it to disk\.?$"

SV_SCHEMA2_PARTIAL = "\r\n".join([
    "", "ForeverProtLoggerDB = {", '["schema_version"] = 2,', '["addon_version"] = "0.2.0",', '["debug"] = false,',
    '["settings"] = {', '["keep_pulls"] = 50,', "},", "}", ""])
SV_SCHEMA_NEWER = "\r\n".join([
    "", "ForeverProtLoggerDB = {", '["schema_version"] = 4,', '["addon_version"] = "0.9.0",', '["debug"] = false,',
    '["future_field"] = "kept as is",', '["settings"] = {', '["keep_pulls"] = 2,', "},", "}", ""])
# A schema-2 file that keeps one snapshot whole (scenario 18: slimming).
SV_KEEP_ONE_FULL = "\r\n".join([
    "", "ForeverProtLoggerDB = {", '["schema_version"] = 2,', '["addon_version"] = "0.2.0",', '["debug"] = false,',
    '["settings"] = {', '["keep_full_snapshots"] = 1,', "},", "}", ""])
TEMP_ENCHANT = "Sharpened (+8 Damage)"      # SYNTHETIC temporary weapon enchant (Mock.setTempEnchant)
# Lua run before the addon loads (Game(prelude=...)): C_TooltipInfo without its item
# functions, so item tooltips must come from the GameTooltip fallback.
NO_ITEM_TOOLTIPINFO = ("C_TooltipInfo.GetInventoryItem = nil C_TooltipInfo.GetBagItem = nil "
                       "C_TooltipInfo.GetHyperlink = nil")


def schema2_file(**settings):
    """A schema-2 SavedVariables file in the client's style with only these settings."""
    lines = ["", "ForeverProtLoggerDB = {", '["schema_version"] = 2,', '["addon_version"] = "0.2.0",',
             '["debug"] = false,', '["settings"] = {']
    lines += ['["%s"] = %s,' % (k, json.dumps(v)) for k, v in sorted(settings.items())]
    lines += ["},", "}", ""]
    return "\r\n".join(lines)

# Field names exactly as docs/addon-design.md writes them: (required, optional). Lua drops
# nil fields, so a key may be absent only if it is optional; no other key may appear.
SNAPSHOT_KEYS = ({"id", "schema_version", "addon_version", "reason", "time", "date", "hash", "complete", "header",
                  "stats", "auras", "talents", "spellbook", "equipped", "bags"},
                 {"missing", "api", "slim", "bank_seen"})
HEADER_KEYS = ({"name", "guid", "level", "class", "class_file", "class_id", "in_instance", "out_of_combat",
                "health_max", "full_health", "mana_max", "full_mana", "build"},
               {"realm", "race", "faction", "zone", "subzone", "map_id", "instance", "health", "mounted", "resting"})
HEADER_INSTANCE_KEYS = (set(), {"name", "type", "difficulty_id", "difficulty_name", "max_players", "map_id"})
BUILD_KEYS = ({"version", "build", "interface"}, {"date"})
STATS_KEYS = ({"UnitStat", "UnitArmor", "UnitAttackPower", "UnitDamage", "UnitAttackSpeed", "UnitHealthMax",
               "UnitPowerMax", "GetDodgeChance", "GetParryChance", "GetBlockChance", "GetShieldBlock", "GetCritChance",
               "GetHitModifier", "GetSpellHitModifier", "GetSpellBonusHealing", "GetSpellCritChance",
               "GetSpellBonusDamage", "GetManaRegen", "GetExpertise", "UnitResistance", "ratings"},
              {"UnitDefenseSkill", "GetExpertisePercent"})
RATING_KEYS = ({"index", "rating", "bonus"}, {"name"})
AURA_KEYS = ({"filter", "v_index", "spell_id", "name", "mine", "from_player"},
             {"rank", "source", "stacks", "duration", "v_remaining", "v_expiration", "v_instance", "points", "tooltip",
              "desc"})
TALENTS_KEYS = ({"config_id", "tree_ids", "points", "nodes"},
                {"spec_index", "unspent", "summary", "tab_source", "tabs", "staged", "unnamed", "groups_raw"})
TALENT_TAB_KEYS = ({"index", "points"}, {"name", "min_x", "max_x"})
NODE_KEYS = ({"node_id", "rank"},
             {"entry_id", "definition_id", "spell_id", "name", "max_rank", "x", "y", "tab", "group_ids", "type",
              "visible", "desc", "desc_rank", "rank_raw"})
RANK_RAW_KEYS = (set(), {"current", "active", "purchased", "increased", "entry"})
SPELLBOOK_KEYS = ({"tabs", "spells"}, set())
SPELLBOOK_TAB_KEYS = ({"index", "name", "offset", "count"}, set())
SPELL_KEYS = ({"slot", "tab", "name", "spell_id"},
              {"rank", "type", "passive", "cost", "base_cd", "v_cooldown", "tooltip"})
COST_KEYS = (set(), {"type", "name", "cost", "min_cost"})
COOLDOWN_KEYS = (set(), {"start", "duration"})
LINE_KEYS = ({"l"}, {"r", "c", "v", "v_left"})
ITEM_KEYS = ({"item_string", "item_id"},
             {"slot", "bag", "bag_slot", "count", "link", "enchant_id", "gem_ids", "suffix_id", "unique_id",
              "link_level", "spec_id", "context", "bonus_ids", "name", "quality", "item_level", "detailed_ilvl",
              "req_level", "class", "subclass", "class_id", "subclass_id", "max_stack", "equip_loc", "bind_type",
              "expansion", "set_id", "sell_price", "icon", "stats", "tooltip", "v_durability"})
DURABILITY_KEYS = ({"cur", "max"}, set())
BAGS_KEYS = ({"scanned", "gear", "consumables"}, set())
SCANNED_KEYS = ({"bag", "slots", "kind"}, set())
CONSUMABLE_KEYS = ({"item_id", "count"}, {"name", "subclass_id", "subclass", "use"})
PULL_KEYS = ({"id", "schema_version", "addon_version", "start", "stop", "duration", "clock", "date", "in_instance",
              "level", "logging", "buffs", "buffs_mine", "buffs_source", "died", "diag"},
             {"clock_err", "zone", "subzone", "instance", "advanced", "target", "threat",
              "holy_sp", "holy_sp_source", "holy_sp_age_s", "buffs_age_s", "recovery"})
# (The Pull list leaves out the header's max_players; tolerated if the same builder is used.)
PULL_INSTANCE_KEYS = (set(), {"name", "type", "difficulty_id", "difficulty_name", "map_id", "max_players"})
TARGET_KEYS = (set(), {"name", "level"})
DIAG_KEYS = ({"secrets", "logging"}, {"threat", "restricted"})
DIAG_LOGGING_KEYS = ({"start", "at_2s"}, set())
DIAG_SECRETS_KEYS = ({"health", "power", "aura", "threat"}, set())
# Design: "Threat samples" (0.3.0).
THREAT_KEYS = ({"v", "reads", "stored", "samples", "targets"}, {"stop", "value_samples",
    "aggro_losses", "zero_threat_losses", "pack"})
MOCK_TARGET_GUID = "Creature-0-3657-0-2229222-2734-F46CCDB5F0"   # the mock's default target GUID
BANK_KEYS = ({"time", "date", "addon_version", "schema_version", "containers"},
             {"gear", "consumables", "missing", "layout_source"})
CONTAINER_KEYS = ({"bag", "slots"}, {"kind"})
ERROR_KEYS = ({"time", "where", "msg"}, {"date", "addon_version", "schema_version"})
def whole(snaps):
    """Snapshots with each shared section ({same_as = newer id}, Snap.SHARED) replaced by the data it points to."""
    by_id = {s.get("id"): s for s in snaps}
    out = []
    for s in snaps:
        s = dict(s)
        for name in ("spellbook", "talents", "equipped", "bags"):
            v, hops = s.get(name), 0
            while isinstance(v, dict) and "same_as" in v and hops <= len(snaps):
                hops += 1
                v = (by_id.get(v["same_as"]) or {}).get(name)
            if name in s:
                s[name] = v
        out.append(s)
    return out


DB_KEYS = ({"schema_version", "addon_version", "debug", "settings", "next_id", "snapshots", "pulls", "texts",
            "buff_info", "errors"},
           {"autolog_owned", "bank", "probe", "probe_cleu", "migrated_from", "shared_sections"})
NEXT_ID_KEYS = ({"snapshot", "pull"}, set())
TEXTS_KEYS = ({"item", "spell", "talent", "aura"}, set())
TEXT_ENTRY_KEYS = {"first", "last", "first_time", "last_time"}     # plus the stable lines (layout open)
# Text archive keys: item_string#h, spell_id#h, entry_id:rank#h, spell_id#h (h = 8 hex digits).
TEXT_KEY_RES = {"item": r"^item:[-0-9:]*#[0-9a-fA-F]{8}$", "spell": r"^\d+#[0-9a-fA-F]{8}$",
                "talent": r"^\d+:\d+#[0-9a-fA-F]{8}$", "aura": r"^\d+#[0-9a-fA-F]{8}$"}


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------

def seq(v):
    """An addon array as a list (the harness turns an empty Lua table into {})."""
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, dict) and not v:
        return []
    raise AssertionError("expected an array, got %r" % (v,))


def plain(s):
    """A chat line without colour codes, hyperlinks, textures and atlases (wording checks only)."""
    s = re.sub(r"\|c(?:n[^:|]*:|[0-9a-fA-F]{8})", "", s)
    s = re.sub(r"\|H[^|]*\|h(.*?)\|h", r"\1", s)
    s = re.sub(r"\|T[^|]*\|t|\|A[^|]*\|a", "", s)
    return s.replace("|r", "").replace("|n", " ").strip()


def walk(v):
    """Every key and value inside plain data, v included."""
    yield v
    if isinstance(v, dict):
        for k, x in v.items():
            yield k
            for y in walk(x):
                yield y
    elif isinstance(v, list):
        for x in v:
            for y in walk(x):
                yield y


def dict_keys(v):
    out = set()
    if isinstance(v, dict):
        for k, x in v.items():
            out.add(k)
            out |= dict_keys(x)
    elif isinstance(v, list):
        for x in v:
            out |= dict_keys(x)
    return out


def strings(v):
    return {x for x in walk(v) if isinstance(x, str)}


def equipped(snap, slot):
    for rec in seq(snap.get("equipped")):
        if rec.get("slot") == slot:
            return rec
    raise AssertionError("snapshot has no equipped record for slot %d" % slot)


def without(d, *keys):
    return {k: v for k, v in d.items() if k not in keys}


class AddonTest(unittest.TestCase):
    maxDiff = None

    def start(self, advance=10.0, **kw):
        """A client with the addon loaded and logged in, `advance` seconds after login. The
        login snapshot is due 8 s after the first PLAYER_ENTERING_WORLD."""
        g = Game(**kw)
        g.login(advance=advance)
        return g

    def snapshots(self, g):
        return seq((g.db() or {}).get("snapshots"))

    def pulls(self, g):
        return seq((g.db() or {}).get("pulls"))

    def last_snapshot(self, g):
        snaps = self.snapshots(g)
        self.assertTrue(snaps, "no snapshot stored")
        return snaps[-1]

    def last_pull(self, g):
        pulls = self.pulls(g)
        self.assertTrue(pulls, "no pull stored")
        return pulls[-1]

    def pull(self, g, seconds=3.0, settle=1.0, step=DEFAULT_STEP):
        """One combat window of `seconds`, then `settle` seconds out of combat, in frames of
        `step` seconds."""
        g.enter_combat()
        g.advance(seconds, step)
        g.leave_combat()
        g.advance(settle, step)

    def new_lines(self, g, *actions):
        """Chat lines printed while running the actions (callables, in order)."""
        n = len(g.chat)
        for action in actions:
            action()
        return g.chat[n:]

    def set_calls(self, g, value):
        """LoggingCombat calls that asked for `value`."""
        return [c for c in g.logging_calls if c.get("nargs", 0) > 0 and c.get("arg") is value]

    def warning_text(self, g):
        w = g.warnings
        return ("\nmock warnings:\n  " + "\n  ".join(w)) if w else ""

    def assertClean(self, g, db_errors=True):
        errs = g.errors
        self.assertEqual(errs, [], "Lua errors reached the client:\n" + "\n".join(
            "%s: %s" % (e.get("where"), e.get("msg")) for e in errs) + self.warning_text(g))
        path = g.secret_path()
        self.assertIsNone(path, "secret value stored in the DB at %s" % path)
        db = g.db() or {}
        if db_errors:
            self.assertEqual(seq(db.get("errors")), [], "DB.errors")
        self.assertRecordsConsistent(db)

    def assertRecordsConsistent(self, db):
        """What must hold for every schema-2 DB: IDs increase, no duplicate snapshot unless
        forced ("Automatic snapshots" > Dedupe) and no snapshot taken in combat (a snapshot's
        whole second [time, time + 1) never lies inside a pull's [start, stop])."""
        if not isinstance(db, dict) or db.get("schema_version") != SCHEMA:
            return          # no DB yet, or a file from another schema (left alone)
        snaps, pulls = seq(db.get("snapshots")), seq(db.get("pulls"))
        ids = [s.get("id") for s in snaps]
        self.assertTrue(all(isinstance(i, int) for i in ids), "snapshot IDs: %r" % ids)
        self.assertEqual(ids, sorted(set(ids)), "snapshot IDs increase")
        pull_ids = [p.get("id") for p in pulls]
        self.assertTrue(all(isinstance(i, int) for i in pull_ids), "pull IDs: %r" % pull_ids)
        self.assertEqual(pull_ids, sorted(set(pull_ids)), "pull IDs increase")
        for a, b in zip(snaps, snaps[1:]):
            if a.get("hash") is not None and a.get("hash") == b.get("hash"):
                self.assertIn("force", b.get("reason") or "", "snapshot %r duplicates snapshot %r (same hash, "
                              "not forced)" % (b.get("id"), a.get("id")))
        number = (int, float)
        for s in snaps:
            t = s.get("time")
            for p in pulls:
                start, stop = p.get("start"), p.get("stop")
                if isinstance(t, number) and isinstance(start, number) and isinstance(stop, number):
                    if p.get("clock") == "coarse":
                        start += 1          # time() at the start: up to 1 s early
                    self.assertFalse(start <= t and t + 1 <= stop, "snapshot %r (time %r) was taken during pull %r "
                                     "(%r - %r)" % (s.get("id"), t, p.get("id"), start, stop))

    def assertKeys(self, record, spec, what):
        """record's keys: every required one, and nothing the design doesn't name."""
        required, optional = spec
        self.assertIsInstance(record, dict, what)
        keys = set(record)
        self.assertEqual(required - keys, set(), "%s: required fields missing" % what)
        self.assertEqual(keys - required - optional, set(), "%s: fields the design doesn't name" % what)

    def assertNothingStored(self, g, what):
        """Both a manual and an automatic trigger leave the snapshot list unchanged."""
        before = self.snapshots(g)
        self.assertTrue(before, "%s: no snapshot to compare with" % what)
        latest = before[-1]
        lines = self.new_lines(g, lambda: g.slash("/fpl snapshot"), lambda: g.advance(0.5))
        self.assertEqual(len(self.snapshots(g)), len(before), "%s: /fpl snapshot stored a duplicate" % what)
        # "Skipped (with a message naming the matching snapshot)": by its id or its date.
        text = " ".join(plain(l) for l in lines)
        self.assertTrue(str(latest.get("id")) in text or (latest.get("date") or "?") in text, lines)
        g.fire("TRAIT_CONFIG_UPDATED", CONFIG_ID)
        g.advance(3.0)
        self.assertEqual(len(self.snapshots(g)), len(before), "%s: an automatic trigger stored a duplicate" % what)
        self.assertEqual(self.last_snapshot(g).get("hash"), latest.get("hash"))


# --------------------------------------------------------------------------------------
# 1. Loading, /fpl, login output
# --------------------------------------------------------------------------------------

class S01LoadTest(AddonTest):
    # Design: "Test scenarios" 1; "Platform rules" (Lua 5.1, ForeverProtLogger.lua plus .toc).
    def test_01a_addon_loads_under_lua51_without_error(self):
        g = Game()      # raises harness.LuaLoadError if a file fails to compile or run
        self.assertTrue(g.addon_files)
        self.assertEqual(g.toc_meta.get("Version"), VERSION)
        self.assertClean(g)

    # Design: "Test scenarios" 1; "Commands" (/fpl or /fpl status: version and counts).
    def test_01b_fpl_command_exists_and_shows_status(self):
        g = self.start(advance=2.0)
        lines = g.slash("/fpl")         # KeyError if no handler is registered for /fpl
        self.assertTrue(lines, "/fpl prints the status")
        self.assertIn(VERSION, " ".join(lines))
        self.assertTrue(g.slash("/fpl status"))
        self.assertClean(g)

    # Design: "Test scenarios" 1 ("login prints one line"); "Platform rules" (normal mode is quiet).
    def test_01c_login_prints_one_line(self):
        g = self.start(advance=2.0)     # before the login snapshot (8 s)
        self.assertEqual(len(g.chat), 0, g.chat)   # quiet outside debug mode (Chris, 2026-12-10)
        self.assertClean(g)

    # Design: "Commands" (/fpl help lists commands).
    def test_01d_help_lists_the_commands(self):
        g = self.start(advance=2.0)
        text = " ".join(plain(l) for l in g.slash("/fpl help")).lower()
        for word in ("snapshot", "pulls", "keep", "export", "reset", "autolog", "debug"):
            self.assertIn(word, text)
        self.assertClean(g)

    # Design: "Commands" > chat reminders (one line after a snapshot is stored).
    def test_01e_login_snapshot_prints_one_reminder_line(self):
        g = self.start(advance=2.0, sv_text='ForeverProtLoggerDB = { settings = { autolog = false } }')
        lines = self.new_lines(g, lambda: g.advance(8.0))
        self.assertEqual(len(self.snapshots(g)), 1)
        self.assertEqual(lines, [])                    # an automatic snapshot is quiet outside debug mode
        g.slash("/fpl debug on")
        lines = self.new_lines(g, lambda: g.slash("/fpl snapshot force"), lambda: g.advance(8.0))
        self.assertTrue([l for l in lines if re.search(REMINDER_RE, plain(l))], lines)
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 2. Schema 1 -> 2
# --------------------------------------------------------------------------------------

class S02MigrationTest(AddonTest):
    # Design: "Test scenarios" 2; "SavedVariables schema 2" > migration from schema 1.
    def test_02a_real_schema1_file_upgrades_and_keeps_debug_and_probe(self):
        original = Game(addon_files=[], sv_file=SV_V1).db()
        self.assertEqual(original["schema_version"], 1)
        g = self.start(sv_file=SV_V1)
        db = g.db()
        self.assertEqual(db["schema_version"], SCHEMA)
        self.assertEqual(db["addon_version"], VERSION)
        self.assertEqual(db["debug"], original["debug"])
        self.assertEqual(db["probe"], original["probe"])
        self.assertEqual(db.get("settings"), DEFAULT_SETTINGS)
        self.assertIsInstance(db.get("next_id"), dict)
        self.assertClean(g)

    # Design: "SavedVariables schema 2" ("Missing settings are always filled with defaults").
    def test_02b_missing_settings_are_filled_with_defaults(self):
        g = self.start(sv_text=SV_SCHEMA2_PARTIAL)
        settings = g.db().get("settings") or {}
        self.assertEqual(settings.get("keep_pulls"), 50, "a stored setting is kept")
        self.assertEqual(settings, dict(DEFAULT_SETTINGS, keep_pulls=50))
        self.assertClean(g)

    # Design: "SavedVariables schema 2" ("A file from a newer schema is left alone and a
    # warning shown"). The warning is in /fpl status, not chat.
    def test_02c_newer_schema_is_left_alone_with_a_warning(self):
        before = Game(addon_files=[], sv_text=SV_SCHEMA_NEWER).db()
        g = self.start(advance=2.0, sv_text=SV_SCHEMA_NEWER)
        self.assertEqual(g.db(), before)
        self.assertEqual(g.chat, [])
        self.assertTrue(any(re.search(r"schema|newer|version", plain(l), re.I) for l in g.slash("/fpl status")))
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 3. Baseline snapshot holds the probe's values
# --------------------------------------------------------------------------------------

class S03BaselineSnapshotTest(AddonTest):
    @classmethod
    def setUpClass(cls):
        cls.g = Game()
        cls.g.login()
        snaps = seq((cls.g.db() or {}).get("snapshots"))
        cls.snap = snaps[-1] if snaps else {}
        cls.count = len(snaps)

    # Design: "Test scenarios" 3; "Automatic snapshots" (login, 8 s); "Snapshot" record fields.
    def test_03a_one_complete_login_snapshot(self):
        s = self.snap
        self.assertEqual(self.count, 1)
        # The first SPELLS_CHANGED after login may join its reason ("login+spells").
        self.assertIn("login", (s.get("reason") or "").split("+"))
        self.assertIs(s.get("complete"), True)
        self.assertEqual((s.get("schema_version"), s.get("addon_version")), (SCHEMA, VERSION))
        self.assertRegex(s.get("hash", ""), HASH_RE)
        self.assertRegex(s.get("date", ""), DATE_RE)
        self.assertIsInstance(s.get("time"), int)
        self.assertNotIn("slim", s)
        self.assertClean(self.g)

    # Design: "Snapshot" > header (full_health and full_mana are "unknown": current health and
    # mana are hidden on Forever, even out of combat).
    def test_03b_header(self):
        h = self.snap.get("header") or {}
        self.assertEqual((h.get("name"), h.get("guid"), h.get("level")), (PLAYER_NAME, PLAYER_GUID, LEVEL))
        self.assertEqual(h.get("class_file"), "PALADIN")
        self.assertEqual((h.get("health_max"), h.get("mana_max")), (3956, 1949))
        self.assertEqual(h.get("full_mana"), "unknown")
        self.assertEqual(h.get("health"), "<secret>")
        self.assertEqual(h.get("full_health"), "unknown")
        self.assertIs(h.get("out_of_combat"), True)
        self.assertIs(h.get("in_instance"), False)
        build = h.get("build") or {}
        self.assertEqual((build.get("version"), build.get("build"), build.get("interface")), ("1.60.1", "71346", 16001))
        self.assertClean(self.g)

    # Design: "Snapshot" > stats table (probe values, positions as the API returns them).
    def test_03c_stats_hold_the_probe_values(self):
        st = self.snap.get("stats") or {}
        self.assertEqual(seq(st.get("UnitStat")), [[147, 147, 69, 0], [63, 63, 14, 0], [228, 228, 151, 0],
                                                   [71, 71, 19, 0], [91, 91, 28, 0]])
        self.assertEqual(st.get("UnitArmor"), [537, 4273, 4273, 3736])
        self.assertEqual(st.get("UnitAttackPower"), [412, 0, 0])
        self.assertEqual(st.get("UnitDamage"), [80.9143, 102.914, 0, 0, 0, 0, 1])
        # The client returned 1.9, nil, nil (probe 0.1.3 l.36): trailing nils are dropped and
        # "a single return is stored as a scalar", so 1.9 (the design's table says `1.9`).
        self.assertEqual(st.get("UnitAttackSpeed"), 1.9)
        self.assertEqual((st.get("UnitHealthMax"), st.get("UnitPowerMax")), (3956, 1949))
        self.assertEqual([st.get(k) for k in ("GetDodgeChance", "GetParryChance", "GetBlockChance", "GetShieldBlock")],
                         [5.6306, 6.69125, 5.76, 58])
        self.assertEqual([st.get(k) for k in ("GetCritChance", "GetHitModifier", "GetSpellHitModifier",
                                              "GetSpellBonusHealing")], [10.8306, 3, 3, 73])
        self.assertEqual(seq(st.get("GetSpellCritChance"))[1], 11.0691)
        self.assertEqual(seq(st.get("GetSpellBonusDamage"))[1], 67)
        self.assertEqual(st.get("GetManaRegen"), [17.626, 0.001])
        self.assertEqual(st.get("GetExpertise"), [0, 0, 0])
        res = seq(st.get("UnitResistance"))
        self.assertEqual(len(res), 7)
        self.assertEqual(res[0], [537, 4273, 4273, 3736])
        self.assertEqual(res[5], [5, 5, 5, 0])
        ratings = {r.get("index"): r for r in seq(st.get("ratings"))}
        self.assertEqual(sorted(ratings), [4, 6, 7, 8])
        self.assertEqual({i: ratings[i].get("rating") for i in ratings}, {4: 15, 6: 15, 7: 15, 8: 15})
        self.assertEqual((ratings[4].get("name"), ratings[4].get("bonus")), ("CR_PARRY", 1))
        self.assertEqual((ratings[6].get("name"), ratings[6].get("bonus")), ("CR_HIT_MELEE", 1.5))
        self.assertEqual((ratings[8].get("name"), ratings[8].get("bonus")), ("CR_HIT_SPELL", 1.5))
        self.assertClean(self.g)

    # Design: "Snapshot" > auras (sorted by filter then spell ID; mine = source is "player").
    def test_03d_six_auras_with_kings_from_player(self):
        auras = seq(self.snap.get("auras"))
        self.assertEqual([a.get("spell_id") for a in auras], AURA_IDS)
        self.assertEqual({a.get("filter") for a in auras}, {"HELPFUL"})
        kings = [a for a in auras if a.get("spell_id") == KINGS][0]
        self.assertEqual(kings.get("name"), "Blessing of Kings")
        self.assertEqual(kings.get("source"), "player")
        self.assertIs(kings.get("mine"), True)
        campfire = [a for a in auras if a.get("spell_id") == CAMPFIRE][0]
        self.assertIsNone(campfire.get("source"))
        self.assertFalse(campfire.get("mine"))
        self.assertClean(self.g)

    # Design: "Snapshot" > talents (one trait tree 1100; summary "0/25/12"; tabs by x cluster).
    def test_03e_talents_14_ranked_nodes_and_37_points(self):
        t = self.snap.get("talents") or {}
        self.assertEqual(t.get("config_id"), CONFIG_ID)
        self.assertEqual(seq(t.get("tree_ids")), [TREE_ID])
        self.assertEqual(t.get("points"), TALENT_POINTS)
        ranked = [n for n in seq(t.get("nodes")) if (n.get("rank") or 0) > 0]
        self.assertEqual(len(ranked), RANKED_NODES)
        self.assertEqual(sum(n["rank"] for n in ranked), TALENT_POINTS)
        hs = [n for n in ranked if n.get("spell_id") == HOLY_SHIELD_ID]
        self.assertEqual([(n.get("name"), n.get("rank"), n.get("max_rank")) for n in hs], [("Holy Shield", 1, 1)])
        # Tabs: the three clusters of node x (gap > 1200) named Holy, Protection, Retribution
        # from left to right; the design gives the result for this character, "0/25/12".
        # (The 14 ranked nodes' positions are the probe's, l.101; the others are SYNTHETIC.
        # The mock's SYNTHETIC C_Traits.GetGroupDisplayInfoByTreeID groups give the same
        # split, whichever tab_source the addon uses.)
        self.assertEqual(t.get("summary"), "0/25/12")
        self.assertEqual([(x.get("name"), x.get("points")) for x in seq(t.get("tabs"))],
                         [("Holy", 0), ("Protection", 25), ("Retribution", 12)])
        self.assertClean(self.g)

    # Design: "Snapshot" > spellbook (every slot) and tooltip lists (markup stripped, empty
    # lines and injected SpellID/IconID lines dropped).
    def test_03f_holy_shield_at_slot_49_with_its_4_tooltip_lines(self):
        sb = self.snap.get("spellbook") or {}
        spells = seq(sb.get("spells"))
        self.assertEqual(len(spells), SPELLBOOK_SLOTS)
        self.assertEqual(len(seq(sb.get("tabs"))), SPELLBOOK_TABS)
        hs = [s for s in spells if s.get("slot") == HOLY_SHIELD_SLOT]
        self.assertEqual(len(hs), 1)
        hs = hs[0]
        self.assertEqual((hs.get("name"), hs.get("rank"), hs.get("spell_id")),
                         ("Holy Shield", "Rank 1", HOLY_SHIELD_ID))
        tip = seq(hs.get("tooltip"))
        self.assertEqual(len(tip), 4, tip)
        self.assertEqual([x.get("l") for x in tip[:3]], ["Holy Shield", "90 Mana", "Instant"])
        self.assertEqual(tip[2].get("r"), "10 sec cooldown")
        self.assertTrue((tip[3].get("l") or "").startswith("Increases chance to block by 30%"))
        self.assertClean(self.g)

    # Design: "Snapshot" > item record (item string, enchant ID, raw link, tooltip).
    def test_03g_slots_16_and_17_with_item_strings_enchants_and_block_line(self):
        for slot, want in ((16, SLOT16), (17, SLOT17)):
            rec = equipped(self.snap, slot)
            for key, value in want.items():
                self.assertEqual(rec.get(key), value, "slot %d %s" % (slot, key))
            self.assertEqual(rec.get("link"), self.g.G.GetInventoryItemLink("player", slot))
            for line in seq(rec.get("tooltip")):
                for side in ("l", "r"):
                    self.assertNotIn("|", line.get(side) or "", "markup left in slot %d: %r" % (slot, line))
                self.assertNotIn(line.get("l"), ("ItemID", "SpellID", "IconID"))
        self.assertEqual(equipped(self.snap, 16).get("name"), "Sacrificial Sword")
        self.assertIn("21 Block", [x.get("l") for x in seq(equipped(self.snap, 17).get("tooltip"))])
        self.assertClean(self.g)

    # Design: "Snapshot" > bags (gear = class 2 or 4 with an equip location; consumables
    # summed by item ID). The bag contents are SYNTHETIC mock data.
    def test_03h_bag_gear_and_consumables(self):
        bags = self.snap.get("bags") or {}
        self.assertEqual(sorted(r.get("item_id") for r in seq(bags.get("gear"))), [1156, 7717, 7726])
        counts = {c.get("item_id"): c.get("count") for c in seq(bags.get("consumables"))}
        self.assertEqual((counts.get(DRINK), counts.get(3928)), (26, 7))
        self.assertClean(self.g)

    # Design: "Automatic snapshots" > Text archive (filled after a snapshot is stored; keys
    # item_string#h, spell_id#h, entry_id:rank#h, spell_id#h; stable lines only).
    def test_03i_text_archive_after_the_first_snapshot(self):
        texts = (self.g.db() or {}).get("texts") or {}
        self.assertKeys(texts, TEXTS_KEYS, "DB.texts")
        sid = self.snap.get("id")
        for kind, pattern in TEXT_KEY_RES.items():
            entries = texts.get(kind) or {}
            self.assertTrue(entries, "DB.texts.%s is empty after a snapshot" % kind)
            for key, entry in entries.items():
                self.assertRegex(key, pattern, "DB.texts.%s key" % kind)
                self.assertEqual(TEXT_ENTRY_KEYS - set(entry), set(), "DB.texts.%s[%r]" % (kind, key))
                self.assertEqual((entry.get("first"), entry.get("last")), (sid, sid))
                self.assertNotIn("v", dict_keys(entry), "volatile lines are not archived")
                self.assertNotIn("v_left", dict_keys(entry))
        item_keys = [k for k in texts.get("item") or {}]
        for slot, want in ((16, SLOT16), (17, SLOT17)):
            self.assertEqual(len([k for k in item_keys if k.startswith(want["item_string"] + "#")]), 1, slot)
        self.assertEqual(len([k for k in texts.get("spell") or {} if k.startswith("%d#" % HOLY_SHIELD_ID)]), 1)
        self.assertTrue([k for k in texts.get("aura") or {} if k.startswith("%d#" % KINGS)])
        self.assertClean(self.g)


# --------------------------------------------------------------------------------------
# 4. Dedupe
# --------------------------------------------------------------------------------------

class S04DedupeTest(AddonTest):
    # Design: "Test scenarios" 4; "Automatic snapshots" > Dedupe (header except level left out).
    def test_04a_only_time_changed_stores_nothing(self):
        g = self.start()
        g.advance(65.0)
        self.assertNothingStored(g, "time")
        self.assertClean(g)

    # Design: Dedupe (v_ keys: aura time left; v = true tooltip lines: time left).
    def test_04b_only_aura_time_left_changed_stores_nothing(self):
        g = self.start()
        g.advance(600.0)
        self.assertNothingStored(g, "aura time left")
        self.assertClean(g)

    # Design: Dedupe (v_durability; durability tooltip lines are volatile).
    def test_04c_only_durability_changed_stores_nothing(self):
        g = self.start()
        g.setDurability(16, 45, 90)
        g.setDurability(17, 80, 85)
        g.advance(1.0)
        self.assertNothingStored(g, "durability")
        self.assertClean(g)

    # Design: Dedupe (v_cooldown; "cooldown remaining" tooltip lines are volatile).
    def test_04d_only_a_spell_cooldown_changed_stores_nothing(self):
        g = self.start()
        g.setCooldown(HOLY_SHIELD_ID, None, 10)
        self.assertNothingStored(g, "spell cooldown")
        self.assertClean(g)

    # Design: Dedupe (bags.consumables is left out of the hash).
    def test_04e_only_a_consumable_count_changed_stores_nothing(self):
        g = self.start()
        g.setBagItem(DRINK_BAG, DRINK_SLOT, DRINK, 19)
        g.advance(1.0)
        self.assertNothingStored(g, "consumable count")
        self.assertClean(g)

    # Design: "Test scenarios" 4 (equipping another item stores one); triggers table
    # (PLAYER_EQUIPMENT_CHANGED, 2 s debounced, reason "equipment").
    def test_04f_equipping_another_item_stores_one(self):
        g = self.start()
        g.equip(17, OTHER_SHIELD)
        g.setBagItem(0, 6, OLD_SHIELD, 1)      # the old shield goes into the bag
        g.advance(3.0)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 2)
        self.assertIn("equipment", (snaps[-1].get("reason") or "").split("+"))
        self.assertEqual(equipped(snaps[-1], 17).get("item_id"), OTHER_SHIELD)
        self.assertNotEqual(snaps[-1].get("hash"), snaps[0].get("hash"))
        self.assertClean(g)

    # Design: "Commands" (/fpl snapshot force stores it even if unchanged; reason "force").
    def test_04g_snapshot_force_stores_an_unchanged_snapshot(self):
        g = self.start()
        g.slash("/fpl snapshot force")
        g.advance(0.5)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 2)
        self.assertIn("force", snaps[-1].get("reason") or "")
        self.assertEqual(snaps[-1].get("hash"), snaps[0].get("hash"))
        self.assertClean(g)

    # Design: triggers table (SPELLS_CHANGED only when the spellbook's spell IDs changed;
    # LEARNED_SPELL_IN_SKILL_LINE: reason "spells").
    def test_04h_spells_changed_stores_only_when_a_spell_was_learned(self):
        g = self.start()
        g.fire("SPELLS_CHANGED")
        g.advance(4.0)
        self.assertEqual(len(self.snapshots(g)), 1)
        g.learnSpell({"id": 20928, "name": "Holy Shield", "rank": "Rank 3", "icon": 135880, "cost": 175, "cd": 10000})
        g.advance(4.0)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 2)
        self.assertIn("spells", snaps[-1].get("reason") or "")
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 5. Nothing captured in combat
# --------------------------------------------------------------------------------------

class S05CombatTest(AddonTest):
    # Design: "Test scenarios" 5; "Automatic snapshots" (in combat nothing is captured; the
    # reasons are queued and the snapshot runs 2 s after PLAYER_REGEN_ENABLED).
    def test_05a_trigger_in_combat_runs_after_regen_enabled(self):
        g = self.start()
        g.enter_combat()
        g.advance(1.0)
        g.equip(17, OTHER_SHIELD)
        g.advance(6.0)
        self.assertEqual(len(self.snapshots(g)), 1, "nothing is captured in combat")
        g.leave_combat()
        g.advance(3.0)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 2)
        self.assertIn("equipment", snaps[-1].get("reason") or "")
        self.assertIs((snaps[-1].get("header") or {}).get("out_of_combat"), True)
        self.assertEqual(equipped(snaps[-1], 17).get("item_id"), OTHER_SHIELD)
        self.assertClean(g)

    # Design: same section; the debounce timer runs out while in combat.
    def test_05b_debounce_ending_in_combat_is_queued(self):
        g = self.start()
        g.equip(17, OTHER_SHIELD)
        g.advance(1.0)
        g.enter_combat()
        g.advance(5.0)
        self.assertEqual(len(self.snapshots(g)), 1)
        g.leave_combat()
        g.advance(3.0)
        self.assertEqual(len(self.snapshots(g)), 2)
        self.assertClean(g)

    # Design: same section (applies to /fpl snapshot too: nothing is captured in combat).
    def test_05c_manual_snapshot_in_combat_captures_nothing(self):
        g = self.start()
        g.enter_combat()
        g.advance(1.0)
        g.slash("/fpl snapshot force")
        g.advance(1.0)
        self.assertEqual(len(self.snapshots(g)), 1)
        self.assertIsNone(g.secret_path())
        g.leave_combat()
        g.advance(3.0)
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 6. Incomplete snapshots
# --------------------------------------------------------------------------------------

class S06IncompleteTest(AddonTest):
    # Design: "Test scenarios" 6; "Automatic snapshots" > Incomplete snapshots (item info nil:
    # complete = false, data requested, retry after 3 s replaces it in place, reason +retry).
    def test_06a_uncached_item_gives_incomplete_then_retry_completes_in_place(self):
        g = Game()
        g.setUncached(OLD_SHIELD)
        g.login(advance=8.5)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1)
        first = snaps[0]
        self.assertIs(first.get("complete"), False)
        self.assertTrue(seq(first.get("missing")))
        g.advance(4.0)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1, "the retry replaces the incomplete snapshot in place")
        done = snaps[0]
        self.assertEqual(done.get("id"), first.get("id"))
        self.assertIs(done.get("complete"), True)
        self.assertIn("retry", done.get("reason") or "")
        self.assertEqual(equipped(done, 17).get("name"), "Twilight Barrier")
        self.assertClean(g)

    # Design: same section (talent config not ready).
    def test_06b_talent_config_not_ready_then_retry(self):
        g = Game()
        g.setTalentsReady(False)
        g.login(advance=8.5)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1)
        self.assertIs(snaps[0].get("complete"), False)
        self.assertTrue(seq(snaps[0].get("missing")))
        g.setTalentsReady(True)
        g.advance(4.0)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1)
        self.assertIs(snaps[0].get("complete"), True)
        self.assertEqual((snaps[0].get("talents") or {}).get("points"), TALENT_POINTS)
        self.assertClean(g)

    # Design: same section ("if the completed result equals the snapshot before it, the
    # incomplete one is removed instead"). Only the end state is checked.
    def test_06c_retry_equal_to_the_previous_snapshot_removes_the_incomplete_one(self):
        g = self.start()
        first = self.last_snapshot(g)
        g.setUncached(OLD_SHIELD)
        g.fire("TRAIT_CONFIG_UPDATED", CONFIG_ID)
        g.advance(12.0)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0].get("id"), first.get("id"))
        self.assertIs(snaps[0].get("complete"), True)
        self.assertClean(g)

    # Design: same section ("retried after 3 s (at most 3 times)"). The item never loads
    # (Mock.setUncached(id, "never")). Every capture asks for it, so the frames with a request
    # (Mock.itemRequests) after the login capture are that capture and its retries: at least
    # one retry, at most three, and then nothing more.
    def test_06d_retries_stop_after_three_attempts(self):
        g = Game()
        g.setUncached(OLD_SHIELD, "never")
        g.login(advance=7.5)
        self.assertEqual(self.snapshots(g), [], "the login snapshot is due 8 s after login")
        t_before = g.mock.now()
        g.advance(1.0)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1)
        self.assertIs(snaps[0].get("complete"), False)
        g.advance(12.0)                 # retries due at about 11, 14 and 17 s
        frames = self.request_frames(g, OLD_SHIELD, t_before)
        self.assertGreaterEqual(len(frames), 2, "the incomplete capture is retried")
        self.assertLessEqual(len(frames), 4, "the first capture and at most 3 retries: %r" % frames)
        g.advance(60.0)
        self.assertEqual(self.request_frames(g, OLD_SHIELD, t_before), frames, "no attempt after the third retry")
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1, "the retries replaced the snapshot in place")
        self.assertIs(snaps[0].get("complete"), False)
        self.assertTrue(seq(snaps[0].get("missing")))
        self.assertClean(g)

    def request_frames(self, g, item_id, after):
        """Frame numbers (sorted, distinct) in which the item was requested after `after`."""
        log = g.mock.itemRequests
        reqs = [log[i] for i in range(1, len(log) + 1)]
        return sorted({r.frame for r in reqs if r.id == item_id and r.time > after})


# --------------------------------------------------------------------------------------
# 7. SavedVariables round trip
# --------------------------------------------------------------------------------------

class S07SavedVariablesTest(AddonTest):
    # Design: "Test scenarios" 7 (the DB written in WoW's format parses with lua_data to the same
    # data; floats compared at the 14 significant digits the file keeps).
    def test_07a_db_round_trips_through_lua_data(self):
        g = self.start()
        self.pull(g, 4.0)
        text = g.save_sv()
        self.assertEqual(g.sv_skipped, [], "values the client cannot save (functions, secrets)")
        self.assertTrue(text.startswith("\r\nForeverProtLoggerDB = {\r\n"))
        self.assertEqual(parse_saved(text), saved_view(g.db()))
        self.assertClean(g)

    # Design: same; "Automatic snapshots" > Dedupe (after /reload the login snapshot equals
    # the stored one and is not stored again).
    def test_07b_reload_keeps_the_data(self):
        g = self.start()
        self.pull(g, 4.0)
        db = g.db()
        g.logout()
        g2 = g.load_sv(g.save_sv())
        self.assertEqual(saved_view(g2.db()), saved_view(g.db()))
        g2.login()
        db2 = g2.db()
        self.assertEqual(db2.get("schema_version"), SCHEMA)
        self.assertEqual(len(seq(db2.get("snapshots"))), len(seq(db.get("snapshots"))))
        self.assertEqual(len(seq(db2.get("pulls"))), len(seq(db.get("pulls"))))
        self.assertClean(g)
        self.assertClean(g2)


# --------------------------------------------------------------------------------------
# 8. Export
# --------------------------------------------------------------------------------------

class S08ExportTest(AddonTest):
    def export(self, g, command):
        g.slash(command)
        g.advance(0.2)
        text = g.popup_text()
        self.assertIsNotNone(text, "%s: no text in the popup" % command)
        self.assertNotIn("|", text, "%s: '|' in the export" % command)
        return text, json.loads(text)

    # Design: "Test scenarios" 8; "Commands" > export (valid JSON, no '|', links omitted,
    # display strings stripped of markup).
    def test_08a_export_is_json_without_pipes(self):
        g = self.start()
        # The game strings do carry the markup (preconditions on the mock): the item link
        # (probe 0.1.3 l.155) and the "Equipment Sets: |cFFFFFFFF...|r" line (l.170). The sell
        # price with |A:coin-gold...|a atlases (l.171) is only in GameTooltip; C_TooltipInfo
        # has an empty line there (l.213), so test_08e covers the atlases.
        self.assertIn("|cnIQ3:", g.G.GetInventoryItemLink("player", 16))
        tip16 = g.lua.execute("local d = C_TooltipInfo.GetInventoryItem('player', 16) local t = {} "
                              "for i, l in ipairs(d.lines) do t[i] = l.leftText or '' end return table.concat(t, '#')")
        self.assertIn("|cFFFFFFFF", tip16)
        text, data = self.export(g, "/fpl export")
        self.assertNotIn("link", dict_keys(data))
        self.assertIn("Equipment Sets: Protection", text)
        self.assertIn("Sacrificial Sword", strings(data))
        self.assertClean(g)

    # Design: "Commands" (/fpl export brief: without tooltips and the spellbook).
    def test_08b_export_brief_has_no_tooltips_or_spellbook(self):
        g = self.start()
        text, data = self.export(g, "/fpl export brief")
        keys = dict_keys(data)
        self.assertNotIn("tooltip", keys)
        self.assertNotIn("spellbook", keys)
        self.assertNotIn("link", keys)
        self.assertClean(g)

    # Design: "Commands" (/fpl export pulls).
    def test_08c_export_pulls_is_json_without_pipes(self):
        g = self.start()
        self.pull(g, 3.0)
        self.pull(g, 3.0)
        text, data = self.export(g, "/fpl export pulls")
        if isinstance(data, list):
            self.assertEqual(len(data), 2)
        elif isinstance(data, dict) and isinstance(data.get("pulls"), list):
            self.assertEqual(len(data["pulls"]), 2)
        self.assertClean(g)

    # Design: "Commands" (any '|' left after stripping markup is written as a JSON escape).
    def test_08d_a_plain_pipe_in_game_text_is_escaped(self):
        g = self.start()
        g.setZone("Bad|lands")
        g.slash("/fpl snapshot force")
        g.advance(0.5)
        text, data = self.export(g, "/fpl export")
        self.assertTrue(any("Bad" in s and "lands" in s for s in strings(data)))
        self.assertClean(g)

    # Design: "Snapshot" > tooltip lists ("C_TooltipInfo is used first ...; the hidden
    # GameTooltip is the fallback"; markup stripped; injected ItemID/SpellID/IconID lines
    # dropped) and scenario 8. Without C_TooltipInfo's item functions (removed before the
    # addon loads) the item lines come from GameTooltip, which has the sell price with
    # |A:coin-gold...|a atlases and the injected ItemID/IconID lines (probe 0.1.3 l.160-173).
    def test_08e_gametooltip_fallback_strips_atlases_and_injected_lines(self):
        g = self.start(prelude=NO_ITEM_TOOLTIPINFO)
        self.assertIsNone(g.G.C_TooltipInfo.GetInventoryItem)
        tip = g.lua.execute("local t = CreateFrame('GameTooltip', 'FplTestTip', nil, 'GameTooltipTemplate') "
                            "t:SetOwner(WorldFrame, 'ANCHOR_NONE') t:SetInventoryItem('player', 16) "
                            "return FplTestTipTextLeft12:GetText()")
        self.assertIn("|A:coin-gold", tip)
        snap = self.last_snapshot(g)
        for slot in (16, 17):
            lines = seq(equipped(snap, slot).get("tooltip"))
            self.assertTrue(lines, "slot %d has a tooltip from GameTooltip" % slot)
            for line in lines:
                for side in ("l", "r"):
                    self.assertNotIn("|", line.get(side) or "", "markup left in slot %d: %r" % (slot, line))
                self.assertNotIn(line.get("l"), ("ItemID", "SpellID", "IconID"), "injected line kept")
            sell = [x for x in lines if (x.get("l") or "").startswith("Sell Price")]
            self.assertEqual(len(sell), 1, "slot %d: the sell price line" % slot)
            self.assertIs(sell[0].get("v"), True, "the sell price is volatile")
        text, data = self.export(g, "/fpl export")
        self.assertIn("Sacrificial Sword", strings(data))
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 9. No secrets in the DB
# --------------------------------------------------------------------------------------

class S09SecretsTest(AddonTest):
    # Design: "Test scenarios" 9; "Platform rules" (a secret is never written to
    # SavedVariables); "Pull windows" > diag (UnitPower is secret on Forever, probe 0.1.3).
    def test_09a_no_secret_in_the_db_in_or_out_of_combat(self):
        g = self.start()
        self.assertIsNone(g.secret_path())
        g.setTarget(TARGET)
        g.enter_combat()
        for _ in range(4):
            g.advance(1.0)
            self.assertIsNone(g.secret_path(), "in combat")
        g.slash("/fpl snapshot")
        g.slash("/fpl status")
        g.advance(1.0)
        self.assertIsNone(g.secret_path(), "in combat, after commands")
        g.leave_combat()
        g.advance(3.0)
        secrets = (self.last_pull(g).get("diag") or {}).get("secrets") or {}
        for key in ("health", "power", "aura", "threat"):
            self.assertIn(key, secrets)
        self.assertIs(secrets.get("power"), True)
        g.save_sv()
        self.assertEqual(g.sv_skipped, [])
        self.assertClean(g)

    # Design: "Snapshot" > header (health "<secret>" if secret; full_health "unknown").
    def test_09b_secret_health_is_stored_as_the_string_secret(self):
        g = Game()
        g.setHealth(g.mock.secret("number", "UnitHealth"))
        g.login()
        header = self.last_snapshot(g).get("header") or {}
        self.assertEqual(header.get("health"), "<secret>")
        self.assertEqual(header.get("full_health"), "unknown")
        self.assertClean(g)

    # Design: "Snapshot" > header (full_health = health >= health_max when health can be read).
    def test_09c_readable_health(self):
        for health, full in ((3956, True), (3000, False)):
            with self.subTest(health=health):
                g = Game()
                g.setHealth(health)
                g.login()
                header = self.last_snapshot(g).get("header") or {}
                self.assertEqual(header.get("health"), health)
                self.assertIs(header.get("full_health"), full)
                self.assertClean(g)


# --------------------------------------------------------------------------------------
# 10. No combat log registration, nothing forbidden
# --------------------------------------------------------------------------------------

class S10ForbiddenTest(AddonTest):
    # Design: "Test scenarios" 10; "Platform rules" (never register COMBAT_LOG_EVENT_UNFILTERED
    # except in /fpl probe cleu). The mock raises ADDON_ACTION_FORBIDDEN when it is registered.
    def test_10a_normal_use_registers_no_combat_log_and_nothing_is_forbidden(self):
        g = self.start()
        for cmd in ("/fpl", "/fpl help", "/fpl snapshot force", "/fpl autolog"):
            g.slash(cmd)
            g.advance(0.5)
        g.setTarget(TARGET)
        self.pull(g, 5.0)
        g.setInstance()
        g.advance(3.0)
        self.pull(g, 4.0)
        g.leaveInstance()
        g.advance(3.0)
        g.openBank()
        g.advance(2.0)
        g.closeBank()
        g.advance(1.0)
        g.equip(17, OTHER_SHIELD)
        g.advance(3.0)
        for cmd in ("/fpl pulls", "/fpl export", "/fpl export brief", "/fpl export pulls", "/fpl keep 300"):
            g.slash(cmd)
            g.advance(0.5)
        self.assertEqual(g.forbidden, [])
        self.assertEqual([c for c in g.logging_calls if c.get("forbidden")], [])
        self.assertClean(g)

    # Design: "Commands" (/fpl probe cleu is debug-only and expected to be forbidden).
    def test_10b_only_debug_probe_cleu_registers_the_combat_log(self):
        g = self.start()
        g.slash("/fpl probe cleu")
        g.advance(1.0)
        self.assertEqual(g.forbidden, [], "debug off: /fpl probe cleu does nothing")
        g.slash("/fpl debug on")
        g.slash("/fpl probe cleu")
        g.advance(2.0)
        self.assertTrue(g.forbidden)
        # (The function name the client passes with the event was not recorded; the mock's
        # "UNKNOWN()" is SYNTHETIC, so only the addon is checked.)
        self.assertEqual({f.get("addon") for f in g.forbidden}, {"ForeverProtLogger"})
        g.slash("/fpl probe cleu stop")
        g.advance(1.0)
        self.assertTrue(seq((g.db().get("probe_cleu") or {}).get("lines")))
        self.assertClean(g, db_errors=False)


# --------------------------------------------------------------------------------------
# 11. Auto-logging
# --------------------------------------------------------------------------------------

class S11AutologTest(AddonTest):
    def start_instance_mode(self):
        return self.start(sv_text='ForeverProtLoggerDB = { settings = { autolog = "instance" } }')

    def test_defaults_on_outdoors_and_stays_on_across_instance_transitions(self):
        g = self.start()
        self.assertTrue(g.isLogging())
        self.assertTrue(g.db().get("autolog_owned"))
        self.assertIn("all zones", " ".join(g.slash("/fpl autolog")))
        self.enter(g)
        self.leave(g)
        self.assertEqual(len(self.set_calls(g, True)), 1)
        self.assertEqual(self.set_calls(g, False), [])
        self.assertTrue(g.isLogging())
        self.pull(g)
        self.assertIs(self.last_pull(g)["logging"], True)
        self.assertClean(g)

    def test_previous_boolean_settings_are_honored(self):
        g = self.start(sv_text='ForeverProtLoggerDB = { settings = { autolog = true } }')
        self.assertTrue(g.isLogging())
        user = Game(sv_text='ForeverProtLoggerDB = { settings = { autolog = false }, autolog_owned = true }')
        user.setLogging(True)
        user.login()
        self.enter(user)
        self.leave(user)
        self.assertTrue(user.isLogging())
        self.assertFalse(user.db().get("autolog_owned"))
        self.assertEqual(self.set_calls(user, False), [])
        user.setLogging(False)
        self.enter(user)
        self.assertFalse(user.isLogging())
        self.assertEqual(self.set_calls(user, True), [])
        self.assertClean(g)
        self.assertClean(user)

    def test_outdoor_pull_detects_logging_stopped_between_zone_checks(self):
        g = self.start()
        g.setLogging(False)
        g.enter_combat()
        g.advance(3)
        self.assertFalse(g.isLogging())
        self.assertFalse(g.db().get("autolog_owned"))
        g.leave_combat()
        g.advance(5)
        self.assertIs(self.last_pull(g)["logging"], False)
        self.assertTrue(g.isLogging())
        self.assertTrue(g.db().get("autolog_owned"))
        self.assertClean(g)

    def test_selecting_instance_mode_stops_only_logging_owned_by_fpl(self):
        g = self.start()
        self.assertIn("dungeons and raids", " ".join(g.slash("/fpl autolog instance")))
        self.assertFalse(g.isLogging())
        self.assertEqual(len(self.set_calls(g, False)), 1)
        self.assertEqual(g.db()["settings"]["autolog"], "instance")
        g.setLogging(True)
        self.enter(g)
        self.leave(g)
        self.assertTrue(g.isLogging())
        self.assertEqual(len(self.set_calls(g, False)), 1)
        self.assertFalse(g.db().get("autolog_owned"))
        self.assertClean(g)

    def enter(self, g, instance=None):
        g.setInstance(instance)
        g.advance(6.0)      # the check runs 2 s after PLAYER_ENTERING_WORLD / ZONE_CHANGED_NEW_AREA,
                            # and switches on after a second clean "off" 3 s later

    def leave(self, g):
        g.leaveInstance()
        g.advance(3.0)

    # Design: "Test scenarios" 11; "Auto-logging" (want, not logging: LoggingCombat(true),
    # read back, autolog_owned = true, one line).
    def test_11a_entering_a_party_instance_turns_logging_on_and_owns_it(self):
        g = self.start_instance_mode()
        lines = self.new_lines(g, lambda: self.enter(g))
        self.assertTrue(g.isLogging())
        self.assertIs(g.db().get("autolog_owned"), True)
        self.assertEqual(lines, [])                    # quiet outside debug mode
        self.assertClean(g)

    # Design: "Auto-logging" (not want, owned, logging: LoggingCombat(false), clear owned).
    def test_11b_leaving_the_instance_turns_owned_logging_off(self):
        g = self.start_instance_mode()
        self.enter(g)
        self.leave(g)
        self.assertFalse(g.isLogging())
        self.assertFalse(g.db().get("autolog_owned"))
        self.assertClean(g)

    # Design: "Auto-logging" ("Logging that something else switched on is never switched off").
    def test_11c_logging_already_on_is_left_on(self):
        g = self.start_instance_mode()
        g.setLogging(True)
        self.enter(g)
        self.assertTrue(g.isLogging())
        self.assertFalse(g.db().get("autolog_owned"))
        self.leave(g)
        self.assertTrue(g.isLogging())
        self.assertEqual(self.set_calls(g, False), [])
        self.assertClean(g)

    # Design: "Auto-logging" (ADDON_ACTION_FORBIDDEN during the call: report once, stop trying
    # for the session). The mock forbids LoggingCombat(true) when Mock.loggingAllowed is false.
    def test_11d_forbidden_logging_call_is_reported_once_and_not_retried(self):
        g = self.start_instance_mode()
        g.mock.loggingAllowed = False
        first = self.new_lines(g, lambda: self.enter(g))
        self.assertFalse(g.isLogging())
        self.assertEqual(len(self.set_calls(g, True)), 1)
        self.assertEqual([f.get("func") for f in g.forbidden], ["LoggingCombat()"])
        self.assertEqual(first, [], "the failure goes to the status display, not chat")
        self.leave(g)
        again = self.new_lines(g, lambda: self.enter(g))
        self.assertEqual(len(self.set_calls(g, True)), 1, "no further attempts this session")
        self.assertEqual(len(g.forbidden), 1)
        self.assertEqual(again, [])
        status = [plain(l) for l in g.slash("/fpl status") if "could not switch combat logging on" in plain(l).lower()]
        self.assertEqual(len(status), 1, "listed once: %r" % status)
        self.assertTrue(g.lua.eval("FPLLauncher.warned"), "the minimap icon turns red")
        self.assertClean(g, db_errors=False)

    # Design: "Auto-logging" ("In combat: wait for PLAYER_REGEN_ENABLED").
    def test_11e_in_combat_waits_for_regen_enabled(self):
        g = self.start_instance_mode()
        g.enter_combat()
        self.enter(g)
        self.assertEqual(self.set_calls(g, True), [])
        self.assertFalse(g.isLogging())
        g.leave_combat()
        g.advance(5.0)      # 1 s after combat, then the second look 3 s later
        self.assertTrue(g.isLogging())
        self.assertIs(g.db().get("autolog_owned"), True)
        self.assertClean(g)

    # Design: "Auto-logging" (warn when advancedCombatLogging is not "1"). The warning goes to the status display
    # (minimap tooltip and /fpl status), never to chat (Chris, 19 December 2026), and is listed once.
    def test_11f_advanced_logging_off_is_listed_once_in_status_not_chat(self):
        def run(cvar):
            g = self.start_instance_mode()
            g.mock.cvars.advancedCombatLogging = cvar
            chat = self.new_lines(g, lambda: self.enter(g), lambda: self.leave(g), lambda: self.enter(g))
            self.assertTrue(g.isLogging())
            self.assertClean(g)
            status = [plain(l) for l in g.slash("/fpl status") if "advanced combat logging" in plain(l).lower()]
            return chat, status
        chat_off, status_off = run("0")
        chat_on, status_on = run("1")
        self.assertEqual(chat_off, chat_on)
        self.assertEqual(chat_off, [])
        self.assertEqual(len(status_off), 1, status_off)
        self.assertEqual(status_on, [])

    # Design: "Auto-logging" (/fpl autolog off hands logging FPL started over to the user).
    def test_11g_autolog_off_hands_logging_over(self):
        g = self.start_instance_mode()
        self.enter(g)
        g.slash("/fpl autolog off")
        db = g.db()
        self.assertIs((db.get("settings") or {}).get("autolog"), False)
        self.assertFalse(db.get("autolog_owned"))
        self.assertTrue(g.isLogging())
        self.leave(g)
        self.assertTrue(g.isLogging(), "FPL does not switch it off on leaving")
        self.assertClean(g)

    # Design: "Auto-logging" (want = setting on and instance type "party" or "raid").
    def test_11h_raid_yes_battleground_no_setting_off_no(self):
        g = self.start_instance_mode()
        self.enter(g, {"name": "Molten Core", "type": "raid", "maxPlayers": 40, "difficultyID": 9,
                       "difficultyName": "40 Player", "instanceID": 409, "mapID": 409})
        self.assertTrue(g.isLogging())
        self.leave(g)
        self.assertFalse(g.isLogging())
        self.enter(g, {"name": "Warsong Gulch", "type": "pvp", "maxPlayers": 10, "difficultyID": 0,
                       "difficultyName": "", "instanceID": 489, "mapID": 489})
        self.assertFalse(g.isLogging())
        self.leave(g)
        g.slash("/fpl autolog off")
        calls = len(self.set_calls(g, True))
        self.enter(g)
        self.assertFalse(g.isLogging())
        self.assertEqual(len(self.set_calls(g, True)), calls)
        self.assertClean(g)

    # Design: "Auto-logging" ("not want, DB.autolog_owned, logging: call LoggingCombat(false)";
    # "Logging that something else switched on is never switched off"). autolog_owned is in
    # the SavedVariables, so it holds across a /reload (the client keeps logging on).
    def test_11i_ownership_is_saved_across_a_reload(self):
        g = self.start_instance_mode()
        self.enter(g)
        self.assertIs(g.db().get("autolog_owned"), True)
        g.logout()
        owned = g.load_sv(g.save_sv())          # /reload outside the instance, logging still on
        owned.setLogging(True)
        owned.login()
        self.assertFalse(owned.isLogging(), "FPL started it, so FPL switches it off")
        self.assertFalse(owned.db().get("autolog_owned"))
        self.assertEqual(len(self.set_calls(owned, False)), 1)

        mine = self.start_instance_mode()
        mine.setLogging(True)                   # the user switched it on
        self.enter(mine)
        self.assertFalse(mine.db().get("autolog_owned"))
        mine.logout()
        user = mine.load_sv(mine.save_sv())
        user.setLogging(True)
        user.login()
        self.assertTrue(user.isLogging(), "logging FPL didn't start is never switched off")
        self.assertEqual(self.set_calls(user, False), [])
        for game in (g, owned, mine, user):
            self.assertClean(game)


# --------------------------------------------------------------------------------------
# 12. Pull windows
# --------------------------------------------------------------------------------------

class S12PullsTest(AddonTest):
    # Design: "Test scenarios" 12; "Pull windows" (anchored epoch times with ms, buffs at the
    # start) and "Pull" record fields; "Platform rules" (at most one line per pull).
    def test_12a_one_record_per_combat_window_with_buffs_and_duration(self):
        g = self.start()
        g.setTarget(TARGET)
        t0 = g.mock.epochNow()
        lines = self.new_lines(g, lambda: self.pull(g, 12.5))
        self.assertLessEqual(len(lines), 1, lines)
        pulls = self.pulls(g)
        self.assertEqual(len(pulls), 1)
        p = pulls[0]
        self.assertEqual(p.get("clock"), "anchored")
        self.assertAlmostEqual(p.get("start"), t0, delta=0.25)
        self.assertAlmostEqual(p.get("stop") - p.get("start"), 12.5, delta=0.11)
        self.assertAlmostEqual(p.get("duration"), 12.5, delta=0.11)
        self.assertRegex(p.get("date") or "", DATE_RE)
        self.assertEqual(sorted(seq(p.get("buffs"))), AURA_IDS)
        self.assertIn(p.get("buffs_source"), ("live", "cache"))
        self.assertEqual(p.get("level"), LEVEL)
        self.assertIs(p.get("died"), False)
        self.assertIs(p.get("in_instance"), False)
        self.assertIs(p.get("logging"), True)
        target = p.get("target") or {}
        self.assertEqual((target.get("name"), target.get("level")), (TARGET["name"], TARGET["level"]))
        self.assertIsInstance(p.get("diag"), dict)
        self.assertClean(g)

    # Design: "Pull windows" (one record per window, ids from next_id).
    def test_12b_two_windows_give_two_records(self):
        g = self.start()
        self.pull(g, 3.0)
        g.advance(5.0)
        self.pull(g, 6.0)
        pulls = self.pulls(g)
        self.assertEqual(len(pulls), 2)
        self.assertLess(pulls[0].get("id"), pulls[1].get("id"))
        self.assertLess(pulls[0].get("stop"), pulls[1].get("start"))
        self.assertAlmostEqual(pulls[1].get("duration"), 6.0, delta=0.11)
        self.assertClean(g)

    # Design: "Pull windows" (buffs from the last out-of-combat read, kept current on UNIT_AURA).
    def test_12c_buffs_follow_aura_changes_out_of_combat(self):
        g = self.start()
        g.addAura({"spellId": 20911, "name": "Blessing of Sanctuary", "icon": 135911, "duration": 300})
        self.assertTrue(g.removeAura(25780))
        g.advance(1.0)
        self.pull(g, 3.0)
        buffs = set(seq(self.last_pull(g).get("buffs")))
        self.assertIn(20911, buffs)
        self.assertNotIn(25780, buffs)
        self.assertClean(g)

    # Design: "Pull" (died: PLAYER_DEAD during the pull).
    def test_12d_death_ends_the_pull_and_is_recorded(self):
        g = self.start()
        g.enter_combat()
        g.advance(3.0)
        g.die()
        g.advance(1.0)
        pulls = self.pulls(g)
        self.assertEqual(len(pulls), 1)
        self.assertIs(pulls[0].get("died"), True)
        g.revive()
        g.advance(1.0)
        self.assertClean(g)

    # Design: "Commands" (/fpl keep <n> trims immediately); "Pull windows" (keep_pulls).
    def test_12e_keep_trims_immediately(self):
        g = self.start()
        for _ in range(4):
            self.pull(g, 2.0)
        ids = [p.get("id") for p in self.pulls(g)]
        self.assertEqual(len(ids), 4)
        g.slash("/fpl keep 2")
        self.assertEqual([p.get("id") for p in self.pulls(g)], ids[-2:])
        self.assertEqual((g.db().get("settings") or {}).get("keep_pulls"), 2)
        self.pull(g, 2.0)
        self.assertEqual(len(self.pulls(g)), 2)
        self.assertClean(g)

    # Design: "Test scenarios" 12 (/fpl pulls 3 prints three lines); "Commands" (default 5).
    def test_12f_pulls_n_prints_n_lines(self):
        g = self.start()
        for _ in range(6):
            self.pull(g, 2.0)
        self.assertEqual(len(g.slash("/fpl pulls 3")), 3)
        self.assertEqual(len(g.slash("/fpl pulls")), 5)
        self.assertClean(g)

    # Design: "Commands" > chat reminders (leaving an instance after pulls there: one line
    # with how many pulls are not yet on disk). Autolog is off so it prints nothing here.
    # Design: "Pulls" > damage meter fallback (totals read once the fight ends, never secret ones).
    def test_12h_a_pull_keeps_the_damage_meter_totals_after_combat(self):
        g = self.start()
        g.lua.execute("""
            Enum.DamageMeterSessionType = { Current = 0, Overall = 1 }
            Enum.DamageMeterType = { DamageDone = 0, DamageTaken = 2, HealingDone = 3, Absorbs = 5 }
            C_DamageMeter = { GetCombatSessionFromType = function(st, mt)
                if InCombatLockdown() then return { durationSeconds = issecretvalue and 1 or 1 } end
                return { durationSeconds = 3, totalAmount = 100 + mt,
                         combatSources = { { name = "Other", totalAmount = 40 },
                                           { name = UnitName("player"), totalAmount = 60 + mt } } }
            end }
        """)
        self.pull(g, 3.0)
        meter = self.last_pull(g).get("meter")
        self.assertEqual(meter["seconds"], 3)
        self.assertEqual(meter["damage_done"], {"total": 100, "mine": 60})
        self.assertEqual(meter["damage_taken"], {"total": 102, "mine": 62})
        self.assertEqual(set(meter), {"seconds", "damage_done", "damage_taken", "healing_done", "absorbs"})
        self.assertClean(g)

    def test_12i_a_meter_session_from_a_later_pull_is_not_kept(self):
        g = self.start()
        g.lua.execute("""
            Enum.DamageMeterSessionType = { Current = 0, Overall = 1 }
            Enum.DamageMeterType = { DamageDone = 0, DamageTaken = 2, HealingDone = 3, Absorbs = 5 }
            C_DamageMeter = { GetCombatSessionFromType = function(st, mt)
                return { durationSeconds = 20, totalAmount = 200 }
            end }
        """)
        self.pull(g, 3.0)                     # the meter's current session is a 20 s fight: not this one
        self.assertIsNone(self.last_pull(g).get("meter"))
        g.enter_combat()
        g.advance(0.2)
        g.leave_combat()
        g.enter_combat()                      # a second pull ends within the first one's half second
        g.advance(0.2)
        g.leave_combat()
        g.advance(1.0)
        self.assertIsNone(self.pulls(g)[-2].get("meter"))
        self.assertClean(g)

    def test_12g_leaving_an_instance_reports_pulls_not_on_disk(self):
        g = self.start()
        g.slash("/fpl autolog off")
        g.setInstance()
        g.advance(3.0)
        self.pull(g, 3.0)
        self.pull(g, 3.0)
        g.slash("/fpl debug on")                       # the reminder shows only in debug mode
        lines = self.new_lines(g, g.leaveInstance, lambda: g.advance(3.0))
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(plain(lines[0]), r"\b2\b")
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 13. Reset with a confirm dialog
# --------------------------------------------------------------------------------------

class BankCaptureTest(AddonTest):
    def test_quick_close_and_unreadable_tabs_preserve_the_last_scan(self):
        g = self.start()
        g.openBank()
        g.advance(2)
        g.closeBank()
        saved = g.db()["bank"]
        self.assertTrue(saved["containers"])
        g.openBank()
        g.closeBank()
        g.advance(2)
        self.assertEqual(g.db()["bank"], saved)
        g.fire("BANKFRAME_OPENED")  # no containers are readable yet, including at the retry
        g.advance(5)
        self.assertEqual(g.db()["bank"], saved)
        g.fire("BANKFRAME_CLOSED")
        self.assertClean(g)


class S13ResetTest(AddonTest):
    def prepared(self):
        """Schema-1 file (so DB.probe exists), the login snapshot, two pulls, a bank scan."""
        g = self.start(sv_file=SV_V1)
        self.pull(g, 3.0)
        self.pull(g, 3.0)
        g.openBank()
        g.advance(2.0)
        g.closeBank()
        g.advance(1.0)
        self.assertEqual(len(self.pulls(g)), 2)
        return g

    # Design: "Test scenarios" 13; "Commands" (/fpl reset: confirm dialog, then delete;
    # pulls takes the buff descriptions with it; IDs keep counting).
    def test_13a_reset_pulls_waits_for_the_dialog_then_deletes_only_pulls(self):
        g = self.prepared()
        before = g.db()
        self.assertTrue(before.get("buff_info"), "the pulls' buffs were described")
        g.slash("/fpl reset pulls")
        self.assertIsNotNone(g.static_popup(), "a confirm dialog is shown")
        self.assertEqual(g.db(), before, "nothing is deleted before the dialog is accepted")
        g.accept_popup()
        after = g.db()
        self.assertEqual(seq(after.get("pulls")), [])
        self.assertFalse(after.get("buff_info"), "the buff descriptions go with the pulls")
        self.assertEqual(after.get("next_id"), before.get("next_id"), "IDs keep counting")
        self.assertEqual(without(after, "pulls", "buff_info"), without(before, "pulls", "buff_info"))
        self.assertClean(g)

    # Design: same (cancelling deletes nothing).
    def test_13b_cancelled_reset_deletes_nothing(self):
        g = self.prepared()
        before = g.db()
        g.slash("/fpl reset pulls")
        self.assertIsNotNone(g.static_popup())
        g.cancel_popup()
        self.assertEqual(g.db(), before)
        self.assertClean(g)

    # Design: "Commands" (default all = snapshots, text archive, pulls, buff descriptions,
    # bank scan, probe output and errors; settings are kept).
    def test_13c_reset_all_keeps_the_settings(self):
        g = self.prepared()
        g.slash("/fpl keep 50")
        g.slash("/fpl reset")
        self.assertIsNotNone(g.static_popup())
        self.assertEqual(len(self.pulls(g)), 2)
        g.accept_popup()
        db = g.db()
        for key in ("snapshots", "pulls", "errors"):
            self.assertEqual(seq(db.get(key)), [], key)
        for kind in sorted(TEXTS_KEYS[0]):
            self.assertFalse((db.get("texts") or {}).get(kind), "texts." + kind)
        self.assertFalse(db.get("buff_info"))
        self.assertFalse(db.get("bank"))
        self.assertFalse(db.get("probe"))
        self.assertEqual((db.get("settings") or {}).get("keep_pulls"), 50)
        self.assertEqual(db.get("schema_version"), SCHEMA)
        self.assertClean(g)

    # Design: "Commands" (/fpl reset snapshots takes the text archive with it; IDs keep
    # counting).
    def test_13d_reset_snapshots_deletes_only_snapshots(self):
        g = self.prepared()
        before = g.db()
        self.assertTrue((before.get("texts") or {}).get("item"), "the login snapshot's texts were archived")
        g.slash("/fpl reset snapshots")
        self.assertIsNotNone(g.static_popup())
        g.accept_popup()
        after = g.db()
        self.assertEqual(seq(after.get("snapshots")), [])
        for kind in sorted(TEXTS_KEYS[0]):
            self.assertFalse((after.get("texts") or {}).get(kind), "texts." + kind)
        self.assertEqual(after.get("next_id"), before.get("next_id"), "IDs keep counting")
        self.assertEqual(without(after, "snapshots", "texts"), without(before, "snapshots", "texts"))
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 14. Without the assumed APIs
# --------------------------------------------------------------------------------------

class S14AssumedApisTest(AddonTest):
    # Design: "Test scenarios" 14; "API inventory and provenance" (each assumed API is called
    # under pcall; a missing one is never an error). Everything assumed is removed, timer
    # callbacks included (no C_Timer callback runs; the addon may or may not have another way
    # to delay), and nothing fails. /fpl snapshot has no delay ("Automatic snapshots" table),
    # so it still stores one.
    def test_14a_nothing_fails_without_any_assumed_api(self):
        g = self.start(unverified=False)
        self.assertTrue(g.mock.unverifiedRemoved)
        for cmd in ("/fpl", "/fpl help", "/fpl snapshot", "/fpl autolog", "/fpl status"):
            g.slash(cmd)
            g.advance(0.5)
        self.assertGreaterEqual(len(self.snapshots(g)), 1, "/fpl snapshot needs no timer")
        g.setTarget(TARGET)
        self.pull(g, 5.0)
        g.setInstance()
        g.advance(3.0)
        self.pull(g, 3.0)
        g.leaveInstance()
        g.advance(3.0)
        g.openBank()
        g.advance(2.0)
        g.closeBank()
        g.equip(17, OTHER_SHIELD)
        g.advance(3.0)
        for cmd in ("/fpl pulls", "/fpl export", "/fpl export brief", "/fpl export pulls", "/fpl keep 300",
                    "/fpl snapshot force"):
            g.slash(cmd)
            g.advance(0.5)
        before = g.db()
        g.slash("/fpl reset")           # no StaticPopup: whatever the fallback, nothing is deleted yet
        g.advance(1.0)
        self.assertEqual(g.db(), before)
        self.assertEqual(g.forbidden, [])
        self.assertClean(g)

    # Design: same, with timer callbacks kept: the automatic flow runs without the other
    # assumed APIs (login snapshot, debounced equipment snapshot with an uncached item).
    def test_14c_automatic_flow_runs_without_the_other_assumed_apis(self):
        g = self.start(unverified=False, keep_unverified=[TIMERS])
        self.assertEqual(len(self.snapshots(g)), 1, "the login snapshot")
        for cmd in ("/fpl", "/fpl help", "/fpl snapshot force", "/fpl autolog"):
            g.slash(cmd)
            g.advance(0.5)
        g.setTarget(TARGET)
        self.pull(g, 5.0)
        g.setInstance()
        g.advance(3.0)
        self.pull(g, 3.0)
        g.leaveInstance()
        g.advance(3.0)
        g.openBank()
        g.advance(2.0)
        g.closeBank()
        g.setUncached(OTHER_SHIELD)
        g.equip(17, OTHER_SHIELD)
        g.advance(12.0)
        for cmd in ("/fpl pulls", "/fpl export", "/fpl export brief", "/fpl export pulls", "/fpl keep 300"):
            g.slash(cmd)
            g.advance(0.5)
        n = len(self.pulls(g))
        g.slash("/fpl reset pulls")     # no StaticPopup: whatever the fallback, nothing is deleted yet
        g.advance(1.0)
        self.assertEqual(len(self.pulls(g)), n)
        self.assertGreaterEqual(n, 2)
        self.assertGreaterEqual(len(self.snapshots(g)), 3)      # login, force, equipment
        self.assertEqual(g.forbidden, [])
        self.assertClean(g)

    # Design: same ("recorded in the snapshot's missing or api fields"). Weaker reading of the
    # layout: missing/api differ from a full client's and name at least one assumed API.
    # Timer callbacks are kept so that both clients take the login snapshot.
    def test_14b_the_gaps_show_up_in_missing_or_api(self):
        full = self.start()
        stripped = self.start(unverified=False, keep_unverified=[TIMERS])
        a = self.last_snapshot(full)
        b = self.last_snapshot(stripped)
        gaps_full = strings([a.get("missing"), a.get("api")])
        gaps = strings([b.get("missing"), b.get("api")])
        self.assertNotEqual(gaps, gaps_full)
        text = " ".join(sorted(gaps))
        named = [n for n in ASSUMED_NAMES if re.search(r"(?<![A-Za-z_])%s(?![A-Za-z_])" % n, text)]
        self.assertTrue(named, "missing/api name none of the assumed APIs: %r" % sorted(gaps))
        self.assertClean(full)
        self.assertClean(stripped)


# --------------------------------------------------------------------------------------
# 15. /fpl probe
# --------------------------------------------------------------------------------------

class S15ProbeTest(AddonTest):
    def run_probe(self, g):
        g.slash("/fpl debug on")
        self.assertIs(g.db().get("debug"), True)
        g.slash("/fpl probe")
        g.advance(5.0)
        probe = g.db().get("probe") or {}
        lines = seq(probe.get("lines"))
        self.assertTrue(lines, "the probe stored its lines")
        self.assertEqual([l for l in lines if "SECTION CRASHED" in l], [])
        return probe, lines

    # Design: "Test scenarios" 15; "Platform rules" (debug mode gates /fpl probe).
    def test_15a_probe_refused_with_debug_off(self):
        g = self.start()
        self.assertFalse(g.db().get("debug"))
        lines = g.slash("/fpl probe")
        g.advance(2.0)
        self.assertTrue(lines, "the refusal is said in chat")
        self.assertIsNone(g.db().get("probe"))
        self.assertClean(g)

    # Design: "Test scenarios" 15; "Commands" (/fpl probe: saved to DB.probe, shown in the popup).
    def test_15b_probe_with_debug_on_has_no_crashed_section(self):
        g = self.start()
        probe, lines = self.run_probe(g)
        self.assertEqual(probe.get("addon_version"), VERSION)
        self.assertIn(lines[0], g.popup_text() or "")
        self.assertClean(g)

    # Design: "Commands" (/fpl probe show reopens the last probe; /fpl errors).
    def test_15c_probe_show_and_errors(self):
        g = self.start()
        probe, lines = self.run_probe(g)
        g.slash("/fpl export brief")       # another text in the popup
        g.advance(0.5)
        g.slash("/fpl probe show")
        g.advance(0.5)
        self.assertIn(lines[0], g.popup_text() or "")
        self.assertTrue(g.slash("/fpl errors"))
        self.assertClean(g)

    # Design: scenarios 14 and 15 together (the probe reports a missing API, never crashes).
    def test_15d_probe_without_the_assumed_apis(self):
        g = self.start(unverified=False, keep_unverified=[TIMERS])
        self.run_probe(g)
        self.assertClean(g)

    # Design: same, with timer callbacks removed too: whatever the probe can't finish without
    # a timer, nothing fails and no section crashes.
    def test_15e_probe_without_any_assumed_api_or_timer(self):
        g = self.start(unverified=False)
        g.slash("/fpl debug on")
        g.slash("/fpl probe")
        g.advance(5.0)
        lines = seq((g.db().get("probe") or {}).get("lines"))
        self.assertEqual([l for l in lines if "SECTION CRASHED" in l], [])
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 16. A file from a newer schema
# --------------------------------------------------------------------------------------

class S16NewerSchemaTest(AddonTest):
    # Design: "Test scenarios" 16; "SavedVariables schema 2" ("A file from a newer schema is
    # never modified: a warning is printed, and the session records into a detached in-memory
    # table (with settings and debug copied) that is never saved; /fpl and every 'write to
    # disk' line say so"); "Commands" > chat reminders ("Not saved: ..."). g.db() is the
    # file's own table here, so the session is observed through commands.
    def test_16a_newer_file_is_written_back_byte_for_byte(self):
        expected = Game(addon_files=[], sv_text=SV_SCHEMA_NEWER).save_sv()
        g = self.start(advance=2.0, sv_text=SV_SCHEMA_NEWER)
        lines = self.new_lines(g, lambda: g.advance(8.0))      # the login snapshot, in memory
        self.assertEqual(lines, [], "the automatic snapshot is quiet; the status display says nothing is saved")
        status = " ".join(plain(l) for l in g.slash("/fpl"))
        self.assertRegex(status, r"(?i)not saved|newer|schema")
        g.setTarget(TARGET)
        self.pull(g, 3.0)
        g.setInstance()
        g.advance(3.0)
        self.pull(g, 3.0)
        g.leaveInstance()
        g.advance(3.0)
        g.openBank()
        g.advance(2.0)
        g.closeBank()
        g.equip(17, OTHER_SHIELD)
        g.advance(3.0)
        for cmd in ("/fpl snapshot force", "/fpl keep 10", "/fpl debug on", "/fpl autolog off", "/fpl autolog on",
                    "/fpl export", "/fpl export pulls", "/fpl errors"):
            g.slash(cmd)
            g.advance(0.5)
        g.slash("/fpl reset")
        if g.static_popup() is not None:
            g.accept_popup()
        g.advance(1.0)
        g.logout()
        self.assertEqual([l for l in g.chat if re.search(REMINDER_RE, plain(l))], [],
                         "no line may promise that /reload writes the session to disk")
        # ForeverProtLoggerDB's own text; the rotation display's FPLRotationDB is a separate table.
        text, _ = write_saved_variables(g.G, ["ForeverProtLoggerDB"])
        self.assertEqual(parse_saved(text), parse_saved(expected), "the newer file's data changed")
        self.assertEqual(text, expected, "the newer file is not written back byte for byte")
        self.assertClean(g)

    # Design: same ("the session records into a detached in-memory table (with settings and
    # debug copied)": the file's keep_pulls = 2 applies to the session).
    def test_16b_the_session_still_records_in_memory(self):
        g = self.start(sv_text=SV_SCHEMA_NEWER)
        for _ in range(3):
            self.pull(g, 3.0)
        pull_lines = [l for l in g.slash("/fpl pulls") if not re.search(r"(?i)not saved|newer|schema", plain(l))]
        self.assertEqual(len(pull_lines), 2, "3 pulls recorded, keep_pulls = 2 copied from the file")
        g.slash("/fpl export")
        g.advance(0.2)
        text = g.popup_text()
        self.assertIsNotNone(text, "/fpl export shows the session's snapshot")
        self.assertNotIn("|", text)
        self.assertIn(PLAYER_NAME, strings(json.loads(text)))
        g.slash("/fpl export pulls")
        g.advance(0.2)
        text = g.popup_text()
        self.assertNotIn("|", text)
        data = json.loads(text)
        pulls = data if isinstance(data, list) else (data.get("pulls") if isinstance(data, dict) else None)
        self.assertIsInstance(pulls, list, "the stored pulls: %r" % (data,))
        self.assertEqual(len(pulls), 2)
        self.assertEqual(g.db(), Game(addon_files=[], sv_text=SV_SCHEMA_NEWER).db(), "the file's table is untouched")
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 17. A retry that falls in combat
# --------------------------------------------------------------------------------------

class S17RetryInCombatTest(AddonTest):
    # Design: "Test scenarios" 17; "Automatic snapshots" ("A retry that falls in combat keeps
    # its state (attempt, replace), so it still replaces the incomplete snapshot it belongs to").
    def test_17a_retry_in_combat_replaces_its_snapshot_after_combat(self):
        g = Game()
        g.setUncached(OLD_SHIELD)       # loads 1 s after the first request
        g.login(advance=9.0)
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1)
        first = snaps[0]
        self.assertIs(first.get("complete"), False)
        g.enter_combat()                # the retry is due 3 s after the login capture
        g.advance(10.0)
        self.assertEqual(self.snapshots(g), [first], "nothing is captured in combat")
        g.leave_combat()
        g.advance(4.0)                  # the queued capture runs 2 s after PLAYER_REGEN_ENABLED
        snaps = self.snapshots(g)
        self.assertEqual(len(snaps), 1, "the retry replaced its incomplete snapshot")
        done = snaps[0]
        self.assertEqual(done.get("id"), first.get("id"))
        self.assertIs(done.get("complete"), True)
        self.assertIn("retry", done.get("reason") or "")
        self.assertEqual(equipped(done, 17).get("name"), "Twilight Barrier")
        self.assertEqual(len(self.pulls(g)), 1)
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 18. Cosmetic tooltip lines, the text archive, slimming
# --------------------------------------------------------------------------------------

class S18CosmeticLinesAndTextsTest(AddonTest):
    # Design: "Test scenarios" 18; Dedupe ("Transmogrified to:" (or TRANSMOGRIFIED_HEADER)
    # with the appearance's name on the next line, and "Equipment Sets:", are v = true lines);
    # Text archive (stable lines only). Preconditions: slot 17 shows a transmog (probe 0.1.3
    # l.185-186), slot 16 the "Protection" equipment set (l.170).
    def test_18a_transmog_and_equipment_set_lines_do_not_change_the_hash(self):
        g = self.start()
        snap = self.last_snapshot(g)
        tip17 = seq(equipped(snap, 17).get("tooltip"))
        left = [x.get("l") for x in tip17]
        self.assertIn("Transmogrified to:", left)
        i = left.index("Transmogrified to:")
        self.assertEqual(left[i + 1], "Warrior's Shield")
        self.assertEqual([tip17[i].get("v"), tip17[i + 1].get("v")], [True, True])
        sets = [x for x in seq(equipped(snap, 16).get("tooltip")) if (x.get("l") or "").startswith("Equipment Sets:")]
        self.assertEqual([x.get("v") for x in sets], [True], "one Equipment Sets: line, marked v")
        g.setTransmog(17, "Kite Shield")
        g.setEquipmentSet(16, "Tank")
        self.assertNothingStored(g, "transmog and equipment set changed")
        g.setTransmog(17, None)
        g.setEquipmentSet(16, None)
        self.assertNothingStored(g, "transmog and equipment set removed")
        g.setTransmog(16, "Ashbringer")
        self.assertNothingStored(g, "transmog added to another item")
        # A stored snapshot with other cosmetic lines adds no text archive entry.
        g.slash("/fpl snapshot force")
        g.advance(0.5)
        items = list(((g.db() or {}).get("texts") or {}).get("item") or {})
        for want in (SLOT16, SLOT17):
            self.assertEqual(len([k for k in items if k.startswith(want["item_string"] + "#")]), 1, want["item_id"])
        self.assertClean(g)

    # Design: Dedupe ("a temporary weapon enchant's time left ... keeps the name in l and
    # moves the time left to v_left"). Applying the enchant adds a line, so it is stored
    # first; then only the time left changes.
    def test_18b_temporary_enchant_time_left_does_not_change_the_hash(self):
        g = self.start()
        self.check_temp_enchant(g)
        self.assertClean(g)

    # Design: same, without the assumed ITEM_ENCHANT_TIME_LEFT_* and TRANSMOGRIFIED_HEADER
    # strings ("or the English '<name> (<n> sec|min|hour(s)|hr(s)|day(s))'").
    def test_18c_time_left_and_transmog_without_the_client_strings(self):
        g = self.start(unverified=False, keep_unverified=[TIMERS])
        self.assertIsNone(g.G.ITEM_ENCHANT_TIME_LEFT_MIN)
        self.assertIsNone(g.G.TRANSMOGRIFIED_HEADER)
        self.check_temp_enchant(g)
        g.setTransmog(17, "Kite Shield")
        self.assertNothingStored(g, "transmog changed (English header)")
        self.assertClean(g)

    def check_temp_enchant(self, g):
        g.setTempEnchant(16, TEMP_ENCHANT, 3600)
        g.slash("/fpl snapshot force")
        g.advance(0.5)
        lines = [x for x in seq(equipped(self.last_snapshot(g), 16).get("tooltip"))
                 if (x.get("l") or "").startswith(TEMP_ENCHANT)]
        self.assertEqual(len(lines), 1, "the enchant's line")
        self.assertEqual(lines[0].get("l"), TEMP_ENCHANT, "the name stays in l")
        self.assertTrue(lines[0].get("v_left"), "the time left moves to v_left")
        self.assertIsNot(lines[0].get("v"), True, "the enchant itself is not volatile")
        g.advance(600.0)                                # "1 hour" left -> "50 min"
        self.assertNothingStored(g, "temporary enchant time left")
        g.setTempEnchant(16, TEMP_ENCHANT, 7200)        # renewed: "2 hrs"
        self.assertNothingStored(g, "temporary enchant renewed")
        g.setTempEnchant(16, TEMP_ENCHANT, 45)          # "45 sec"
        self.assertNothingStored(g, "temporary enchant about to run out")

    # Design: "Automatic snapshots" > Size (older snapshots are slimmed: spellbook, all
    # tooltip lists, bags, raw item links and unranked talent nodes removed; header, stats,
    # auras, talents (ranked nodes, without descriptions) and equipped stay) and Text archive
    # ("every distinct text in it is kept once, so slimming loses no text"; first, last).
    # keep_full_snapshots = 1 comes from the file.
    def test_18d_text_archive_keeps_one_entry_per_text_and_survives_slimming(self):
        g = self.start(sv_text=SV_KEEP_ONE_FULL)
        first = self.last_snapshot(g)
        texts1 = g.db().get("texts") or {}
        g.slash("/fpl snapshot force")
        g.advance(0.5)
        second = self.last_snapshot(g)
        texts2 = g.db().get("texts") or {}
        self.assertEqual({k: sorted(v or {}) for k, v in texts2.items()},
                         {k: sorted(v or {}) for k, v in texts1.items()}, "the same texts add no entry")
        for kind in sorted(TEXTS_KEYS[0]):
            for key, entry in (texts2.get(kind) or {}).items():
                self.assertEqual((entry.get("first"), entry.get("last")), (first.get("id"), second.get("id")), key)
        g.equip(17, OTHER_SHIELD)
        g.setBagItem(0, 6, OLD_SHIELD, 1)
        g.advance(3.0)
        snaps = whole(self.snapshots(g))                 # equal slim neighbours store a section once
        self.assertEqual(len(snaps), 3)
        for s in snaps[:-1]:
            what = "snapshot %r" % s.get("id")
            self.assertIs(s.get("slim"), True, what)
            self.assertEqual(s["spell_ids"], ",".join(str(sp["spell_id"]) for sp in first["spellbook"]["spells"]
                                                       if isinstance(sp.get("spell_id"), int)))
            for gone in ("spellbook", "bags"):
                self.assertNotIn(gone, s, what)
            self.assertNotIn("tooltip", dict_keys(s), what)
            self.assertNotIn("link", dict_keys(s), what)
            for kept in ("header", "stats", "auras", "talents", "equipped", "hash"):
                self.assertIn(kept, s, what)
            nodes = seq((s.get("talents") or {}).get("nodes"))
            self.assertEqual(len(nodes), RANKED_NODES, "%s: only the ranked talent nodes stay" % what)
            self.assertNotIn("desc", dict_keys(s.get("talents")), what)
            self.assertEqual(equipped(s, 16).get("item_string"), SLOT16["item_string"])
        self.assertNotIn("slim", snaps[-1])
        texts3 = g.db().get("texts") or {}
        for kind in sorted(TEXTS_KEYS[0]):
            self.assertEqual(set(texts2.get(kind) or {}) - set(texts3.get(kind) or {}), set(),
                             "slimming lost %s texts" % kind)
        # OTHER_SHIELD was already in bag 0 at login, so its text was archived then and is
        # only seen again; the shield put into the bag (OLD_SHIELD without its enchant) is a
        # new item string, so a new text.
        latest = snaps[-1].get("id")
        others = {k: v for k, v in (texts3.get("item") or {}).items() if k.startswith("item:%d:" % OTHER_SHIELD)}
        self.assertTrue(others, "the equipped shield's text")
        self.assertEqual({v.get("last") for v in others.values()}, {latest}, "seen again in the newest snapshot")
        new_items = set(texts3.get("item") or {}) - set(texts2.get("item") or {})
        self.assertTrue([k for k in new_items if k.startswith("item:%d::" % OLD_SHIELD)], new_items)
        self.assertClean(g)

    # Design: Text archive ("At most settings.keep_texts (default 3000) per kind; past that,
    # the entries with the oldest last go first").
    def test_18e_keep_texts_caps_each_kind(self):
        g = self.start(sv_text=schema2_file(keep_texts=2))
        g.equip(17, OTHER_SHIELD)
        g.advance(3.0)
        self.assertEqual(len(self.snapshots(g)), 2, "login and equipment")
        latest = self.last_snapshot(g)
        texts = g.db().get("texts") or {}
        for kind in sorted(TEXTS_KEYS[0]):
            entries = texts.get(kind) or {}
            self.assertTrue(entries, kind)
            self.assertLessEqual(len(entries), 2, kind)
            for key, entry in entries.items():
                self.assertEqual(entry.get("last"), latest.get("id"), "%s %s: an older entry was kept" % (kind, key))
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 19. Pull details: buffs_mine, clock_err, buff_info
# --------------------------------------------------------------------------------------

class S19PullDetailsTest(AddonTest):
    # Design: "Test scenarios" 19; "Pull windows" (buffs_mine = sourceUnit "player"; the clock
    # anchor's error is frame / 2, at most 0.125). Every frame here is DEFAULT_STEP long.
    def test_19a_pulls_store_buffs_mine_and_the_clock_error(self):
        g = self.start()
        self.pull(g, 3.0)
        p = self.last_pull(g)
        self.assertEqual(sorted(seq(p.get("buffs"))), AURA_IDS)
        self.assertEqual(sorted(seq(p.get("buffs_mine"))), MY_AURA_IDS)
        self.assertEqual(p.get("clock"), "anchored")
        err = p.get("clock_err")
        self.assertIsInstance(err, (int, float))
        self.assertGreater(err, 0)
        self.assertLessEqual(err, DEFAULT_STEP / 2 + 1e-6, "frame / 2")
        self.assertClean(g)

    # Design: "Pull windows" ("Buffs at the start: read live; if any value is secret, use the
    # lists from the last out-of-combat read"). In combat every aura field but
    # auraInstanceID is secret by default (Mock.secretAurasInCombat).
    def test_19b_buffs_come_from_the_cache_when_auras_are_secret(self):
        g = self.start()
        self.assertTrue(g.mock.secretAurasInCombat)
        self.pull(g, 3.0)
        p = self.last_pull(g)
        self.assertEqual(p.get("buffs_source"), "cache")
        self.assertGreater(p["buffs_age_s"], 0)
        self.assertEqual(sorted(seq(p.get("buffs"))), AURA_IDS)
        self.assertEqual(sorted(seq(p.get("buffs_mine"))), MY_AURA_IDS)
        g.mock.secretAurasInCombat = False
        self.pull(g, 3.0)
        p = self.last_pull(g)
        self.assertEqual(p.get("buffs_source"), "live")
        self.assertNotIn("buffs_age_s", p)
        self.assertEqual(sorted(seq(p.get("buffs"))), AURA_IDS)
        self.assertEqual(sorted(seq(p.get("buffs_mine"))), MY_AURA_IDS)
        self.assertClean(g)

    # Design: "Pull windows" ("Until the anchor is set, clock = 'coarse' and time() is used";
    # "A tick seen in a frame of 50 ms or less is used at once; otherwise the best tick of the
    # next 10 s is used if its frame was 250 ms or less, and if not, watching goes on").
    # With 400 ms frames no tick qualifies; with short frames the next tick does.
    def test_19c_slow_frames_leave_the_clock_coarse_until_a_good_tick(self):
        g = Game()
        g.login(advance=0)
        g.advance(30.0, SLOW_FRAME)
        self.pull(g, 4.0, 2.0, step=SLOW_FRAME)
        p = self.last_pull(g)
        self.assertEqual(p.get("clock"), "coarse")
        self.assertIsNone(p.get("clock_err"), "clock_err is for anchored pulls only")
        self.assertEqual(p.get("start"), int(p.get("start")), "coarse: time() (whole seconds)")
        g.advance(13.0)                 # short frames, longer than a 10 s window in any reading
        self.pull(g, 3.0)
        p = self.last_pull(g)
        self.assertEqual(p.get("clock"), "anchored")
        self.assertLessEqual(p.get("clock_err"), DEFAULT_STEP / 2 + 1e-6)
        self.assertClean(g)

    # Design: "Pull windows" ("The out-of-combat read also fills DB.buff_info for every spell
    # ID not seen before (name, rank, description, tooltip lines, first seen)").
    def test_19d_buff_info_fills_out_of_combat_only(self):
        g = self.start()
        info = g.db().get("buff_info") or {}
        self.assertEqual(set(AURA_IDS) - set(info), set(), "every buff seen out of combat")
        kings = info.get(KINGS) or {}
        self.assertEqual(kings.get("name"), "Blessing of Kings")
        self.assertIsNotNone(kings.get("first"), "first seen")
        for spell_id, entry in info.items():
            self.assertKeys(entry, ({"name", "first"}, {"rank", "desc", "tooltip"}), "DB.buff_info[%r]" % spell_id)
        g.enter_combat()
        g.advance(1.0)
        g.addAura({"spellId": 20911, "name": "Blessing of Sanctuary", "icon": 135911, "duration": 300})
        g.advance(1.0)
        self.assertNotIn(20911, g.db().get("buff_info") or {}, "auras are not read in combat")
        g.leave_combat()
        g.advance(1.0)
        g.addAura({"spellId": 19740, "name": "Blessing of Might", "icon": 135908, "duration": 300})
        g.advance(1.0)
        info = g.db().get("buff_info") or {}
        self.assertEqual((info.get(20911) or {}).get("name"), "Blessing of Sanctuary")
        self.assertEqual((info.get(19740) or {}).get("name"), "Blessing of Might")
        self.assertEqual(info.get(KINGS), kings, "an entry is written once, when first seen")
        self.assertClean(g)


# --------------------------------------------------------------------------------------
# 20. Field names as the design writes them
# --------------------------------------------------------------------------------------

class S20SchemaNamesTest(AddonTest):
    # Design: "SavedVariables schema 2", "Snapshot", "Pull windows" > Pull, "Bank scan": every
    # stored field has the design's name; a field may be missing only where the design makes
    # it optional (or Lua drops a nil).
    def test_20a_field_names_are_the_designs(self):
        g = self.start(sv_file=SV_V1)
        g.setTarget(TARGET)
        g.setInstance()
        g.advance(3.0)
        self.pull(g, 4.0)
        g.leaveInstance()
        g.advance(3.0)
        self.pull(g, 3.0)
        g.openBank()
        g.advance(2.0)
        g.closeBank()
        g.advance(1.0)
        db = g.db()
        self.assertKeys(db, DB_KEYS, "DB")
        self.assertEqual(db.get("settings"), DEFAULT_SETTINGS)
        self.assertKeys(db.get("next_id"), NEXT_ID_KEYS, "DB.next_id")
        self.assertKeys(db.get("texts"), TEXTS_KEYS, "DB.texts")
        for spell_id, entry in (db.get("buff_info") or {}).items():
            self.assertKeys(entry, ({"name", "first"}, {"rank", "desc", "tooltip"}), "DB.buff_info[%r]" % spell_id)
        for e in seq(db.get("errors")):
            self.assertKeys(e, ERROR_KEYS, "DB.errors[]")
        snaps = self.snapshots(g)
        self.assertTrue(snaps)
        for s in snaps:
            self.check_snapshot(s)
        pulls = self.pulls(g)
        self.assertEqual(len(pulls), 2)
        for p in pulls:
            self.check_pull(p)
        self.assertIsInstance(pulls[0].get("instance"), dict, "the pull in the instance names it")
        bank = db.get("bank")
        self.assertKeys(bank, BANK_KEYS, "DB.bank")
        for c in seq(bank.get("containers")):
            self.assertKeys(c, CONTAINER_KEYS, "DB.bank.containers[]")
        for rec in seq(bank.get("gear")):
            self.check_item(rec, "DB.bank.gear[]")
        for c in seq(bank.get("consumables")):
            self.assertKeys(c, CONSUMABLE_KEYS, "DB.bank.consumables[]")
        self.assertClean(g)

    def check_lines(self, lines, what):
        for line in seq(lines):
            self.assertKeys(line, LINE_KEYS, what + " tooltip line")

    def check_item(self, rec, what):
        self.assertKeys(rec, ITEM_KEYS, what)
        if rec.get("v_durability") is not None:
            self.assertKeys(rec["v_durability"], DURABILITY_KEYS, what + ".v_durability")
        self.check_lines(rec.get("tooltip"), what)

    def check_snapshot(self, s):
        what = "snapshot %r" % s.get("id")
        required, optional = SNAPSHOT_KEYS
        if s.get("slim"):
            required, optional = required - {"spellbook", "bags"}, optional | {"spellbook", "bags"}
        self.assertKeys(s, (required, optional), what)
        h = s.get("header")
        self.assertKeys(h, HEADER_KEYS, what + ".header")
        if isinstance(h.get("instance"), dict):
            self.assertKeys(h["instance"], HEADER_INSTANCE_KEYS, what + ".header.instance")
        self.assertKeys(h.get("build"), BUILD_KEYS, what + ".header.build")
        st = s.get("stats")
        self.assertKeys(st, STATS_KEYS, what + ".stats")
        for r in seq(st.get("ratings")):
            self.assertKeys(r, RATING_KEYS, what + ".stats.ratings[]")
        for a in seq(s.get("auras")):
            self.assertKeys(a, AURA_KEYS, what + ".auras[]")
            self.check_lines(a.get("tooltip"), what + ".auras[]")
        t = s.get("talents")
        self.assertKeys(t, TALENTS_KEYS, what + ".talents")
        for tab in seq(t.get("tabs")):
            self.assertKeys(tab, TALENT_TAB_KEYS, what + ".talents.tabs[]")
        for n in seq(t.get("nodes")):
            self.assertKeys(n, NODE_KEYS, what + ".talents.nodes[]")
            if n.get("rank_raw") is not None:
                self.assertKeys(n["rank_raw"], RANK_RAW_KEYS, what + ".talents.nodes[].rank_raw")
        sb = s.get("spellbook")
        if sb is not None:
            self.assertKeys(sb, SPELLBOOK_KEYS, what + ".spellbook")
            for tab in seq(sb.get("tabs")):
                self.assertKeys(tab, SPELLBOOK_TAB_KEYS, what + ".spellbook.tabs[]")
            for sp in seq(sb.get("spells")):
                self.assertKeys(sp, SPELL_KEYS, what + ".spellbook.spells[]")
                for c in seq(sp.get("cost")):
                    self.assertKeys(c, COST_KEYS, what + ".spellbook.spells[].cost[]")
                if sp.get("v_cooldown") is not None:
                    self.assertKeys(sp["v_cooldown"], COOLDOWN_KEYS, what + ".spellbook.spells[].v_cooldown")
                self.check_lines(sp.get("tooltip"), what + ".spellbook.spells[]")
        for rec in seq(s.get("equipped")):
            self.check_item(rec, what + ".equipped[]")
        bags = s.get("bags")
        if bags is not None:
            self.assertKeys(bags, BAGS_KEYS, what + ".bags")
            for b in seq(bags.get("scanned")):
                self.assertKeys(b, SCANNED_KEYS, what + ".bags.scanned[]")
            for rec in seq(bags.get("gear")):
                self.check_item(rec, what + ".bags.gear[]")
            for c in seq(bags.get("consumables")):
                self.assertKeys(c, CONSUMABLE_KEYS, what + ".bags.consumables[]")

    def check_pull(self, p):
        what = "pull %r" % p.get("id")
        self.assertKeys(p, PULL_KEYS, what)
        if p.get("instance") is not None:
            self.assertKeys(p["instance"], PULL_INSTANCE_KEYS, what + ".instance")
        if p.get("target") is not None:
            self.assertKeys(p["target"], TARGET_KEYS, what + ".target")
        self.assertKeys(p.get("diag"), DIAG_KEYS, what + ".diag")
        self.assertKeys(p["diag"].get("secrets"), DIAG_SECRETS_KEYS, what + ".diag.secrets")
        self.assertKeys(p["diag"].get("logging"), DIAG_LOGGING_KEYS, what + ".diag.logging")
        if p.get("threat") is not None:
            self.assertKeys(p["threat"], THREAT_KEYS, what + ".threat")


class S21ThreatSamplesTest(AddonTest):
    # Design: "Threat samples" (0.3.0); "Test scenarios" 21.

    def pack_game(self):
        g = self.start()
        g.lua.execute("""
            ids = {player="P", party1="A", nameplate1="M", party1target="M", nameplate2="N"}
            UnitGUID = function(u) return ids[u] end
            UnitExists = function(u) return ids[u] ~= nil end
            UnitIsDead = function() return false end
            UnitDetailedThreatSituation = function(a,u)
                if u == "target" then return Mock.secret("boolean") end
                if a == "player" then return true,3,100,100,0 end
                return false,1,80,80,hidden and Mock.secret("number") or 123
            end
        """)
        return g

    def test_pack_identity_changes_gaps_and_secret_fields(self):
        g = self.pack_game()
        g.enter_combat()
        g.advance(1.2)
        g.lua.execute('hidden=true; ids.nameplate2=nil')
        g.advance(1)
        g.lua.execute('ids.nameplate2="O"; ids.party1="B"; ids.target="M"; hidden=false')
        g.fire("PLAYER_TARGET_CHANGED")
        g.advance(1.2)
        g.leave_combat()
        t = self.last_pull(g)["threat"]
        self.assertEqual(t["stop"], "secret")
        pack = t["pack"]
        self.assertGreater(pack["hidden"], 0)
        self.assertEqual(pack["player"], 1)
        self.assertClean(g)
        self.assertEqual(pack["stored"], 6)
        self.assertEqual(pack["ids"], "P A M N B O")
        rows = [r.split()[1:] for r in pack["samples"].split(";")]
        self.assertIn(["3", "1", "1", "3", "0", "2", "0", "1", "123"], rows)
        self.assertIn(["3", "1", "1", "3", "0", "2", "0", "1", "?"], rows)
        self.assertIn(["4"], rows)
        self.assertIn(["6", "1", "1", "3", "0", "5", "0", "1", "123"], rows)

    def test_pack_round_trip_preserves_target_reader(self):
        from pipeline.threat_observations import parse_threat

        g = self.start()
        g.setTarget(TARGET)
        self.pull(g)
        t = self.last_pull(g)["threat"]
        self.assertEqual(parse_saved(g.save_sv()), saved_view(g.db()))
        self.assertEqual(t["pack"]["stored"], 1)
        self.assertEqual(parse_threat(t), parse_threat({k: v for k, v in t.items() if k != "pack"}))
        self.assertClean(g)

    def test_pack_party_only_and_hidden_identity(self):
        g = self.pack_game()
        g.lua.execute("""
            ids.nameplate1 = Mock.secret("string")
            UnitDetailedThreatSituation = function(a,u)
                if a == "party1" then return true,3,100,100,80 end
            end
        """)
        self.pull(g)
        pack = self.last_pull(g)["threat"]["pack"]
        self.assertGreater(pack["unknown_ids"], 0)
        self.assertEqual(pack["stored"], 2)
        self.assertEqual(pack["samples"].count("1 ? ? ? 2 1 3 80"), 2)
        self.assertClean(g)

    def test_pack_off_stops_even_if_enabled_again(self):
        g = self.pack_game()
        g.enter_combat()
        g.slash("/fpl threat off")
        g.slash("/fpl threat on")
        g.advance(2)
        g.leave_combat()
        pack = self.last_pull(g)["threat"]["pack"]
        self.assertEqual((pack["scans"], pack["stop"]), (1, "off"))
        self.assertClean(g)

    def test_pack_cap_and_retention(self):
        g = self.pack_game()
        g.db_lua()["settings"]["threat_max_samples"] = 1
        self.pull(g)
        pack = self.last_pull(g)["threat"]["pack"]
        self.assertEqual((pack["stored"], pack["stop"]), (1, "cap"))
        g.db_lua()["settings"]["keep_threat_pulls"] = 1
        g.db_lua()["settings"]["threat"] = False
        self.pull(g)
        self.assertTrue(all("threat" not in p for p in self.pulls(g)))

    def threat(self, p):
        """The pull's threat record, its samples split into [t, values..., serial] lists and its
        targets into [serial, t, guid, level] lists."""
        t = p.get("threat")
        self.assertIsInstance(t, dict, "pull %r has no threat record" % p.get("id"))
        self.assertKeys(t, THREAT_KEYS, "pull.threat")
        self.assertEqual(t.get("v"), 1)
        samples = [x.split(" ") for x in t["samples"].split(";")] if t.get("samples") else []
        targets = [x.split(" ") for x in t["targets"].split(";")] if t.get("targets") else []
        self.assertEqual(len(samples), t.get("stored"))
        times = [float(x[0]) for x in samples]
        self.assertEqual(times, sorted(times), "samples in time order")
        return t, samples, targets

    def update(self, g, values=None, wait=0.15):
        if values is not None:
            g.setThreat(values)
        g.fire("UNIT_THREAT_LIST_UPDATE", "target")
        g.advance(wait)

    def test_target_aggro_changes_require_continuous_readings_on_one_target(self):
        g = self.start()
        g.setTarget(TARGET)
        g.enter_combat()
        self.update(g, [False, 1, 80, 90, 500])
        self.update(g, [True, 3, 100, 120, 700])
        g.setThreat("none")
        self.update(g)
        self.update(g, [False, 1, 50, 65, 800])
        self.update(g, [True, 3, 100, 150, 900])
        g.setThreat([False, 1, 50, 65, 300])
        g.fire("PLAYER_TARGET_CHANGED")
        g.advance(0.3)
        self.assertIn("target aggro losses: 1", " ".join(g.slash("/fpl threat")))
        g.leave_combat()
        t = self.last_pull(g)["threat"]
        self.assertEqual(t["aggro_losses"], 1)
        self.assertEqual(t["value_samples"], 6)
        self.assertClean(g)

    def test_zero_threat_losses_remain_in_raw_total_but_display_separately(self):
        g = self.start()
        g.setTarget(TARGET)
        g.setThreat([True, 3, 100, 100, 0])
        g.enter_combat()
        self.update(g, [False, 1, 0, 0, 0])
        self.update(g, [True, 3, 100, 100, 500])
        self.update(g, [False, 1, 0, 0, 0])
        check = "target aggro losses: 0, uncertain with zero threat: 2"
        self.assertIn(check, " ".join(g.slash("/fpl threat")))
        g.leave_combat()
        t = self.last_pull(g)["threat"]
        self.assertEqual((t["aggro_losses"], t["zero_threat_losses"]), (2, 2))
        self.assertIn(check, " ".join(g.slash("/fpl threat")))
        self.assertClean(g)

    def test_threat_readiness_and_stopped_sampling(self):
        g = self.start()
        self.assertIn("Righteous Fury now: on", " ".join(g.slash("/fpl threat")))
        g.removeAura(25780)
        self.assertIn("Righteous Fury now: off", " ".join(g.slash("/fpl threat")))
        g.advance(1)
        g.setTarget(TARGET)
        g.setThreat("secret")
        g.enter_combat()
        text = " ".join(g.slash("/fpl threat"))
        self.assertIn("0 numeric samples", text)
        self.assertIn("stopped: secret", text)
        self.assertIn("Righteous Fury at start: off", text)
        self.assertClean(g)

    def test_pull_before_first_buff_cache_keeps_unknown_state(self):
        g = Game()
        g.login(advance=0)
        g.lua.execute("GetSpellBonusDamage = function() return nil end")
        g.setTarget(TARGET)
        g.enter_combat()
        self.assertIn("Righteous Fury at start: unknown", " ".join(g.slash("/fpl threat")))
        g.leave_combat()
        self.assertEqual(self.last_pull(g)["buffs_source"], "unknown")
        self.assertNotIn("holy_sp", self.last_pull(g))

    def test_pull_spell_power_live_and_cached_are_distinguishable(self):
        g = self.start()
        g.lua.execute("GetSpellBonusDamage = function(school) if school == 2 then return 89 end end")
        self.pull(g, 1.5)
        p = self.last_pull(g)
        self.assertEqual((p["holy_sp"], p["holy_sp_source"]), (89, "live"))
        self.assertNotIn("holy_sp_age_s", p)
        # UnitHealth returns a hidden value here. The combat read must discard it before arithmetic.
        g.lua.execute("GetSpellBonusDamage = function() return UnitHealth('player') end")
        self.pull(g, 1.5)
        p = self.last_pull(g)
        self.assertEqual((p["holy_sp"], p["holy_sp_source"]), (67, "cache"))
        self.assertGreater(p["holy_sp_age_s"], 0)
        self.assertClean(g)

    def test_21a_changes_only_in_order_with_reads_counted(self):
        g = self.start()
        g.setTarget(TARGET)
        g.advance(0.5)
        g.enter_combat()                        # read at the start: the mock's default values
        g.advance(0.3)
        self.update(g)                          # the same values: a read, nothing stored
        self.update(g, [True, 3, 100, 255, 1500.5])
        g.setThreat([True, 3, 100, 255, 1800])
        g.fire("UNIT_THREAT_LIST_UPDATE", "target")
        g.fire("UNIT_THREAT_LIST_UPDATE", "target")   # inside 0.1 s: one read at the gap's end
        g.advance(0.3)
        g.advance(1.5)                          # the 1 s tick reads; nothing changed
        g.leave_combat()
        g.advance(1.0)
        t, samples, targets = self.threat(self.last_pull(g))
        self.assertEqual([x[1:] for x in samples],
                         [["1", "3", "100", "255", "1099", "0"], ["1", "3", "100", "255", "1500.5", "0"],
                          ["1", "3", "100", "255", "1800", "0"]])
        self.assertLess(float(samples[0][0]), 0.05, "the first read is at the pull's start")
        self.assertGreaterEqual(t["reads"], 6)
        self.assertNotIn("stop", t)
        self.assertEqual(targets, [["0", targets[0][1], MOCK_TARGET_GUID, "41"]])
        self.assertClean(g)

    def test_21b_a_new_target_starts_a_serial_and_no_target_reads_as_a_dash(self):
        g = self.start()
        g.setTarget(TARGET)
        g.enter_combat()
        g.advance(0.5)
        g.setTarget({"name": "Sandfury Shadowcaster", "level": 45, "guid": "Creature-0-6821-209-32174-5650-001D18F28E"})
        g.advance(0.5)
        g.clearTarget()
        g.advance(0.5)
        g.leave_combat()
        g.advance(1.0)
        t, samples, targets = self.threat(self.last_pull(g))
        self.assertEqual([x[1:] for x in samples], [["1", "3", "100", "255", "1099", "0"],
                                                     ["1", "3", "100", "255", "1099", "1"], ["-", "2"]])
        self.assertEqual([(x[0], x[2], x[3]) for x in targets],
                         [("0", MOCK_TARGET_GUID, "41"), ("1", "Creature-0-6821-209-32174-5650-001D18F28E", "45"),
                          ("2", "-", "-")])
        self.assertAlmostEqual(float(targets[1][1]), float(samples[1][0]), delta=0.11)
        self.assertClean(g)

    def test_21c_a_hidden_value_ends_the_sampling_and_nothing_hidden_is_stored(self):
        g = self.start()
        g.setTarget(TARGET)
        g.enter_combat()
        g.advance(0.5)
        self.update(g, "secret")
        self.update(g, [True, 3, 100, 255, 2000])     # after the stop: not read
        g.advance(2.0)
        g.leave_combat()
        g.advance(1.0)
        t, samples, _ = self.threat(self.last_pull(g))
        self.assertEqual(t.get("stop"), "secret")
        self.assertEqual([x[5] for x in samples], ["1099"])
        reads = t["reads"]
        self.assertEqual(reads, 2, "no read after the hidden one")
        self.assertClean(g)

    def test_21d_an_error_ends_the_sampling_and_is_kept_on_the_pull(self):
        g = self.start()
        g.setTarget(TARGET)
        g.enter_combat()
        g.advance(0.5)
        self.update(g, "error")
        g.advance(1.5)
        g.leave_combat()
        g.advance(1.0)
        t, samples, _ = self.threat(self.last_pull(g))
        self.assertTrue(str(t.get("stop")).startswith("error: "), t.get("stop"))
        self.assertIn("UnitDetailedThreatSituation failed", t["stop"])
        self.assertEqual(len(samples), 1)
        self.assertClean(g)

    def test_21e_no_return_values_read_as_a_dash_and_sampling_goes_on(self):
        g = self.start()
        g.setTarget(TARGET)
        g.enter_combat()
        g.advance(0.5)
        self.update(g, "none")
        self.update(g, [True, 3, 100, 255, 99])
        g.leave_combat()
        g.advance(1.0)
        t, samples, _ = self.threat(self.last_pull(g))
        self.assertEqual([x[1:] for x in samples], [["1", "3", "100", "255", "1099", "0"], ["-", "0"],
                                                     ["1", "3", "100", "255", "99", "0"]])
        self.assertNotIn("stop", t)
        self.assertClean(g)

    def test_21f_the_cap_holds(self):
        g = self.start()
        g.db_lua()["settings"]["threat_max_samples"] = 3
        g.setTarget(TARGET)
        g.enter_combat()
        for v in (10, 20, 30, 40, 50):
            self.update(g, [True, 3, 100, 255, v])
        g.leave_combat()
        g.advance(1.0)
        t, samples, _ = self.threat(self.last_pull(g))
        self.assertEqual(t["stored"], 3)
        self.assertEqual(t.get("stop"), "cap")
        self.assertEqual([x[5] for x in samples], ["1099", "10", "20"])
        self.assertClean(g)

    def test_21g_the_tick_reads_without_events(self):
        g = self.start()
        g.setTarget(TARGET)
        g.enter_combat()
        g.advance(0.5)
        g.setThreat([True, 3, 100, 255, 300])
        g.advance(1.0)
        g.setThreat([True, 3, 100, 255, 700])
        g.advance(1.0)
        g.leave_combat()
        g.advance(1.0)
        t, samples, _ = self.threat(self.last_pull(g))
        self.assertEqual([x[5] for x in samples], ["1099", "300", "700"])
        self.assertGreaterEqual(t["reads"], 3)
        self.assertClean(g)

    def test_21h_threat_off_stops_it_and_on_brings_it_back(self):
        g = self.start()
        g.setTarget(TARGET)
        lines = g.slash("/fpl threat")
        self.assertTrue(any("threat samples: on" in l for l in lines), lines)
        g.enter_combat()
        g.advance(0.5)
        lines = g.slash("/fpl threat off")
        self.assertTrue(any("threat samples: off" in l for l in lines), lines)
        self.update(g, [True, 3, 100, 255, 5])
        g.leave_combat()
        g.advance(1.0)
        t, samples, _ = self.threat(self.last_pull(g))
        self.assertEqual(t.get("stop"), "off")
        self.assertEqual(len(samples), 1)
        self.pull(g, 2.0)
        self.assertNotIn("threat", self.last_pull(g), "no samples while off")
        self.assertIs(g.db()["settings"]["threat"], False)
        g.slash("/fpl threat on")
        self.pull(g, 2.0)
        self.threat(self.last_pull(g))
        lines = g.slash("/fpl threat")
        self.assertTrue(any("pull #3" in l and "samples from" in l for l in lines), lines)
        self.assertTrue(any("threat samples" in l for l in g.slash("/fpl")))
        self.assertClean(g)

    def test_21i_samples_stay_on_the_last_keep_threat_pulls_only(self):
        g = self.start()
        g.db_lua()["settings"]["keep_threat_pulls"] = 2
        g.setTarget(TARGET)
        for _ in range(4):
            self.pull(g, 1.5)
        pulls = self.pulls(g)
        self.assertEqual(len(pulls), 4)
        self.assertEqual(["threat" in p for p in pulls], [False, False, True, True])
        self.assertClean(g)

    def test_21j_the_pulls_export_leaves_the_samples_out(self):
        g = self.start()
        g.setTarget(TARGET)
        self.pull(g, 2.0)
        g.slash("/fpl export pulls")
        data = json.loads(g.popup_text())
        t = data["pulls"][0]["threat"]
        self.assertEqual(set(t), {"v", "reads", "stored", "value_samples", "aggro_losses", "zero_threat_losses"})
        self.assertIn("samples", self.last_pull(g)["threat"])
        self.assertClean(g)

    def test_21k_death_and_a_reload_keep_the_record(self):
        g = self.start()
        g.setTarget(TARGET)
        g.enter_combat()
        g.advance(1.0)
        self.update(g, [False, 1, 80, 90, 12.25])
        g.die()
        g.advance(1.0)
        t, samples, _ = self.threat(self.last_pull(g))
        self.assertEqual(samples[-1][1:], ["0", "1", "80", "90", "12.25", "0"])
        g.revive()
        text = g.save_sv()
        g2 = g.load_sv(text)
        g2.login()
        t2 = self.last_pull(g2)["threat"]
        self.assertEqual(t2["samples"], t["samples"])
        self.assertClean(g)
        self.assertClean(g2)

    def test_21l_without_the_assumed_apis_or_timers_nothing_fails(self):
        g = self.start(unverified=False)
        g.setTarget(TARGET)
        g.enter_combat()
        g.advance(0.5)
        self.update(g)
        g.leave_combat()
        g.advance(1.0)
        t, samples, _ = self.threat(self.last_pull(g))
        self.assertNotIn("stop", t)
        self.assertGreaterEqual(t["reads"], 2)
        self.assertClean(g, db_errors=False)


# --------------------------------------------------------------------------------------
# Warnings stay out of chat (Chris, 19 December 2026): routine warnings and errors go to the status display (minimap
# button, its tooltip and /fpl status); chat gets one line only when the addon failed to start and that display can't
# show it.
# --------------------------------------------------------------------------------------

MINIMAP_STUB = """
local m = CreateFrame("Frame", "Minimap", UIParent)
m:SetSize(140, 140)
"""


class SilentWarningsTest(AddonTest):
    def status_lines(self, g, text):
        return [plain(l) for l in g.slash("/fpl status") if text in plain(l)]

    def test_an_error_outside_debug_mode_is_counted_in_status_not_chat(self):
        g = self.start(prelude=MINIMAP_STUB)
        g.lua.eval("function(ns) ns.core.Ev.on('BAG_UPDATE_DELAYED', function() error('boom') end) end")(g.ns)
        chat = self.new_lines(g, lambda: g.fire("BAG_UPDATE_DELAYED"), lambda: g.fire("BAG_UPDATE_DELAYED"))
        self.assertEqual(chat, [])
        self.assertEqual(len(seq(g.db().get("errors"))), 2, "both errors are kept for /fpl errors")
        lines = self.status_lines(g, "Lua error")
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("2 Lua error(s) this session, the last in BAG_UPDATE_DELAYED", lines[0])
        self.assertTrue(g.lua.eval("FPLLauncher.warned"), "the minimap icon turns red")
        g.slash("/fpl debug on")
        chat = self.new_lines(g, lambda: g.fire("BAG_UPDATE_DELAYED"))
        self.assertEqual(len(chat), 1, "debug mode prints each error: %r" % chat)
        self.assertIn("boom", chat[0])

    def test_opening_the_bank_prints_nothing(self):
        g = self.start()
        chat = self.new_lines(g, g.openBank, lambda: g.advance(2.0), g.closeBank, lambda: g.advance(1.0))
        self.assertTrue(g.db().get("bank"))
        self.assertEqual(chat, [])
        self.assertClean(g)

    def failing_start(self, sv_text=None):
        g = Game(prelude=MINIMAP_STUB, sv_text=sv_text)
        g.lua.eval("function(ns) ns.core.Ev.login = function() error('broken login') end end")(g.ns)
        return g

    def test_a_failed_start_shows_on_the_minimap_without_chat(self):
        g = self.failing_start().login(advance=3.0)
        self.assertEqual(g.chat, [])
        self.assertTrue(g.lua.eval("FPLLauncher.warned"))
        notices = g.ns.core.U.notices
        self.assertIn("broken login", notices[1])

    def test_a_failed_start_prints_one_line_when_the_minimap_button_is_hidden(self):
        g = self.failing_start().login(advance=0)
        g.lua.execute("FPLLauncher.setShown(false)")
        g.advance(3.0)
        self.assertEqual(len(g.chat), 1, g.chat)
        self.assertIn("failed to start", plain(g.chat[0]))
        self.assertIn("broken login", g.chat[0])


if __name__ == "__main__":
    unittest.main()
