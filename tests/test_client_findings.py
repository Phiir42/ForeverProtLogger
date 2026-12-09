"""Tests for what 0.2.0 showed on the real client (WoW: Forever, 2026-12-09, Zul'Farrak):
plural codes in tooltip data, LoggingCombat() answers that can't be used, and the pull
diagnostics taken 2 s into a pull (aura read, threat, restriction types).

Run from the repository root:
    .venv\\Scripts\\python -m unittest discover -s tests -v

FPL_ADDON_FILE=<path> runs them against another copy of the addon (see tests/README.md);
against 0.2.0 every test here fails except test_threat_values_are_kept, which checks the
plain threat values the client returned (0.2.0 already kept those).
"""

import os
import re
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
if not os.path.exists(os.path.join(_HERE, "harness.py")):
    _HERE = os.path.join(os.getcwd(), "tests")
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from harness import Game  # noqa: E402

ADDON_FILE = os.environ.get("FPL_ADDON_FILE")


def game(**kw):
    if ADDON_FILE:
        kw.setdefault("addon_files", [ADDON_FILE])
    return Game(**kw)


def strings(x):
    """Every string in plain Python data."""
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from strings(k)
            yield from strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from strings(v)


def set_calls(g):
    """LoggingCombat calls that asked for a state."""
    return [c for c in g.logging_calls if c.get("nargs", 0) > 0 and c.get("arg") is not None]


def failure_lines(g):
    return [l for l in g.chat if "could not" in l]


# LoggingCombat() read without arguments gives an unusable answer while FPL_TEST.unusable > 0:
# nil, or a hidden value when FPL_TEST.answer == "secret". FPL_TEST.afterSet unusable reads
# follow every call that sets a state. Calls that set a state go to the mock (and its record).
UNUSABLE_LOGGING_READS = """
FPL_TEST = { unusable = 0, afterSet = 0, answer = "nil" }
local real = LoggingCombat
LoggingCombat = function(...)
  if select("#", ...) > 0 and (...) ~= nil then
    local r = real(...)
    FPL_TEST.unusable = FPL_TEST.unusable + FPL_TEST.afterSet
    return r
  end
  if FPL_TEST.unusable > 0 then
    FPL_TEST.unusable = FPL_TEST.unusable - 1
    if FPL_TEST.answer == "secret" then return Mock.secret("boolean", "LoggingCombat") end
    return nil
  end
  return real(...)
end
"""

# From the moment combat lockdown starts (after PLAYER_REGEN_DISABLED), the aura read by
# index fails the way FPL_TEST_AURA says: "nil", "error" or "secret" (a hidden record).
AURA_READ_IN_LOCKDOWN = """
FPL_TEST_AURA = "nil"
local real = C_UnitAuras.GetAuraDataByIndex
C_UnitAuras.GetAuraDataByIndex = function(unit, i, filter)
  if InCombatLockdown() then
    if FPL_TEST_AURA == "error" then error("aura data is restricted") end
    if FPL_TEST_AURA == "secret" then return Mock.secret("table", "aura record") end
    return nil
  end
  return real(unit, i, filter)
end
"""

NO_THREAT_VALUES = "UnitDetailedThreatSituation = function() end\n"

ONE_RESTRICTION_ENUM = "Enum.AddOnRestrictionType = { Combat = 0, Encounter = 1 }\n"
TWO_RESTRICTION_ENUMS = ONE_RESTRICTION_ENUM + "Enum.RestrictedActionType = { Protected = 0 }\n"
TYPE_AND_STATE_ENUMS = ONE_RESTRICTION_ENUM + "Enum.AddOnRestrictionState = { Inactive = 0, Active = 1 }\n"


class PluralCodes(unittest.TestCase):
    """C_TooltipInfo hands "|4one:many;" over unresolved: "(1 |4Hr:Hr; Cooldown)" on the
    client, which GameTooltip shows as "(1 Hr Cooldown)". 53 such codes reached the 0.2.0 file."""

    def test_no_plural_code_reaches_the_saved_data(self):
        g = game().login(advance=12)
        db = g.db()
        found = [s for s in strings(db) if "|4" in s]
        self.assertEqual(found, [])
        lines = [s for s in strings(db.get("snapshots")) if s.endswith(" remaining")]
        self.assertTrue(lines, "the mock's buffs with a duration show their time left")
        for s in lines:
            self.assertRegex(s, r"^\d+ (minutes?|seconds?) remaining$")
        self.assertEqual(g.errors, [])

    def test_the_singular_only_for_exactly_one(self):
        g = game().login(advance=12)
        g.addAura({"spellId": 999001, "name": "Test Oath", "duration": 0,
                   "desc": "For 1 |4hour:hrs;, 1.5 |4hour:hrs;, 21 |4hour:hrs;, 1,001 |4hour:hrs; "
                           "and 0 |4Min:Min; (1 |4Hr:Hr; Cooldown); then |4hour:hrs;."})
        g.slash("/fpl snapshot force")
        snap = g.db()["snapshots"][-1]
        aura = [a for a in snap["auras"] if a.get("spell_id") == 999001]
        self.assertEqual(len(aura), 1, [a.get("name") for a in snap["auras"]])
        texts = [ln.get("l") for ln in aura[0].get("tooltip") or []]
        self.assertIn("For 1 hour, 1.5 hrs, 21 hrs, 1,001 hrs and 0 Min (1 Hr Cooldown); then hrs.", texts)
        self.assertEqual(g.errors, [])


class LoggingAnswers(unittest.TestCase):
    """On the client a read right after a reload didn't answer true while the log file was
    being written. An answer that isn't a clean true or false is never acted on."""

    def start(self):
        return game(prelude=UNUSABLE_LOGGING_READS,
                    sv_text='ForeverProtLoggerDB = { settings = { autolog = "instance" } }').login(advance=12)

    def test_an_unusable_answer_while_logging_is_on_is_never_acted_on(self):
        for answer in ("nil", "secret"):
            with self.subTest(answer=answer):
                g = self.start()
                g.setLogging(True)                       # another addon switched it on
                g.lua.execute('FPL_TEST.unusable = 1000 FPL_TEST.answer = "%s"' % answer)
                g.setInstance(None)
                g.advance(40)                            # the first look and every retry
                self.assertEqual(set_calls(g), [])
                self.assertFalse(g.db().get("autolog_owned"))
                self.assertEqual(failure_lines(g), [])
                self.assertTrue(g.isLogging())
                g.leaveInstance()
                g.advance(10)
                self.assertEqual(set_calls(g), [])
                self.assertTrue(g.isLogging())
                self.assertEqual(g.errors, [])

    def test_after_a_few_unusable_answers_a_clean_off_still_switches_logging_on(self):
        g = self.start()
        g.lua.execute("FPL_TEST.unusable = 2")
        g.setInstance(None)
        g.advance(30)
        self.assertEqual(len(set_calls(g)), 1)
        self.assertTrue(g.isLogging())
        self.assertIs(g.db().get("autolog_owned"), True)
        self.assertEqual(failure_lines(g), [])

    def test_switched_on_only_after_a_second_clean_off(self):
        g = self.start()
        g.setInstance(None)
        g.advance(3.5)                                   # the first look found it off
        self.assertEqual(set_calls(g), [])
        g.setLogging(True)                               # another addon goes first
        g.advance(5)
        self.assertEqual(set_calls(g), [])
        self.assertFalse(g.db().get("autolog_owned"))
        self.assertTrue(g.isLogging())

    def test_an_unusable_answer_after_switching_on_is_neither_claimed_nor_a_failure(self):
        g = self.start()
        g.lua.execute("FPL_TEST.afterSet = 1")
        g.setInstance(None)
        g.advance(6)
        self.assertEqual(len(set_calls(g)), 1)
        self.assertTrue(g.isLogging())
        self.assertFalse(g.db().get("autolog_owned"))
        self.assertEqual(failure_lines(g), [])
        g.lua.execute("FPL_TEST.afterSet = 0")
        g.advance(20)
        self.assertEqual(len(set_calls(g)), 1, "no second attempt: it is on")
        self.assertEqual(g.errors, [])

    def test_the_pull_leaves_logging_out_when_the_answer_is_unusable(self):
        g = self.start()
        g.setLogging(True)
        g.lua.execute("FPL_TEST.unusable = 1")           # the read at the start of the pull
        g.enter_combat(); g.advance(3); g.leave_combat(); g.advance(1)
        p = g.db()["pulls"][-1]
        self.assertNotIn("logging", p)
        self.assertNotIn("advanced", p)
        self.assertEqual(p["diag"]["logging"], {"start": "nil", "at_2s": True})
        g.enter_combat(); g.advance(3); g.leave_combat(); g.advance(1)
        p = g.db()["pulls"][-1]
        self.assertIs(p["logging"], True)
        self.assertEqual(p["diag"]["logging"], {"start": True, "at_2s": True})
        self.assertEqual(g.errors, [])

    def test_status_says_the_state_is_unknown_rather_than_off(self):
        g = self.start()
        g.setLogging(True)
        g.lua.execute("FPL_TEST.unusable = 1000")       # no time passes, so no check runs
        status = " ".join(g.slash("/fpl"))
        self.assertIn("combat logging is unknown", status)
        self.assertNotIn("combat logging is off", status)
        autolog = " ".join(g.slash("/fpl autolog"))
        self.assertIn("Logging is unknown", autolog)
        self.assertNotIn("Logging is off", autolog)
        g.lua.execute("FPL_TEST.unusable = 0")
        self.assertIn("combat logging is on", " ".join(g.slash("/fpl")))
        self.assertEqual(g.errors, [])


class PullDiagnostics(unittest.TestCase):
    """On the client the 2 s aura read gave "n/a" in all 18 pulls (no record or an error:
    unknown which), threat came back plain, and the restriction calls raised for want of a type."""

    def pull(self, g, target=True):
        if target:
            g.setTarget({"name": "Sandfury Witch Doctor", "level": 45})
        g.enter_combat(); g.advance(3); g.leave_combat(); g.advance(1)
        return g.db()["pulls"][-1]["diag"]

    def test_the_aura_read_says_what_happened(self):
        g = game(prelude=AURA_READ_IN_LOCKDOWN).login(advance=12)
        for how, want in (("nil", "nil"), ("secret", "secret record")):
            g.lua.execute('FPL_TEST_AURA = "%s"' % how)
            self.assertEqual(self.pull(g)["secrets"]["aura"], want, how)
        g.lua.execute('FPL_TEST_AURA = "error"')
        self.assertRegex(self.pull(g)["secrets"]["aura"], r"^error: .*aura data is restricted")
        self.assertEqual(g.errors, [])

    def test_threat_with_no_values_says_so(self):
        g = game(prelude=NO_THREAT_VALUES).login(advance=12)
        d = self.pull(g)
        self.assertEqual(d["secrets"]["threat"], "no values")
        self.assertNotIn("threat", d)

    def test_threat_values_are_kept(self):
        g = game().login(advance=12)
        d = self.pull(g)
        self.assertIs(d["secrets"]["threat"], False)
        self.assertEqual(d["threat"], [True, 3, 100, 255, 1099])

    def test_the_restriction_check_is_left_out_without_a_type_table(self):
        for prelude in (None, TWO_RESTRICTION_ENUMS):
            with self.subTest(prelude=prelude):
                g = game(prelude=prelude).login(advance=12)
                d = self.pull(g)
                self.assertNotIn("restricted", d)
                self.assertFalse([s for s in strings(d) if "Usage" in s])
                self.assertEqual(g.errors, [])

    def test_the_restriction_check_runs_per_type(self):
        g = game(prelude=ONE_RESTRICTION_ENUM).login(advance=12)
        d = self.pull(g)
        self.assertEqual(d["restricted"], {"enum": "AddOnRestrictionType",
                                           "Combat": {"active": True, "state": 2},
                                           "Encounter": {"active": True, "state": 2}})

    def test_of_a_type_and_a_state_table_the_type_table_is_used(self):
        g = game(prelude=TYPE_AND_STATE_ENUMS).login(advance=12)
        d = self.pull(g)
        self.assertEqual(d["restricted"]["enum"], "AddOnRestrictionType")
        self.assertEqual(set(d["restricted"]), {"enum", "Combat", "Encounter"})
        self.assertEqual(g.errors, [])

    def test_the_probe_lists_restriction_types(self):
        g = game().login(advance=12)
        g.slash("/fpl debug on")
        g.slash("/fpl probe")
        lines = g.db()["probe"]["lines"]
        self.assertIn("Enum tables matching 'Restrict': none", lines)
        g = game(prelude=ONE_RESTRICTION_ENUM).login(advance=12)
        g.slash("/fpl debug on")
        g.slash("/fpl probe")
        lines = g.db()["probe"]["lines"]
        self.assertIn("Enum.AddOnRestrictionType = {Combat=0, Encounter=1}", lines)
        self.assertIn("C_RestrictedActions.IsAddOnRestrictionActive(Combat): false", lines)
        self.assertFalse([l for l in lines if "Usage" in l], "no call without a type")
        self.assertFalse([l for l in lines if "shown doubled" in l])


if __name__ == "__main__":
    unittest.main()
