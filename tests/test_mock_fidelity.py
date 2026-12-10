"""Fidelity check of the mock (deliverable 4).

Runs the previous release, tests/fixtures/ForeverProtLogger-0.1.3.lua (the code that
produced docs/probe/probe-0.1.3.txt on the real client), inside the mock: login, then
"/fpl probe". The probe lines it stores in ForeverProtLoggerDB.probe.lines must equal the
real client's output line for line, except for the lines in ALLOW_LIST below.

If this fails, the mock is wrong (fix the mock to match the probe text, not the code).

One normalization: trailing whitespace is stripped from both sides (the probe file has
none; the probe prints e.g. an empty tooltip line as six spaces). The comparison is
otherwise raw: the probe file has single "|" characters, as stored in the DB.
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Game, FIXTURES_DIR, REPO_DIR, read_text  # noqa: E402

FIXTURE_ADDON = os.path.join(FIXTURES_DIR, "ForeverProtLogger-0.1.3.lua")
PROBE_FILE = os.path.join(REPO_DIR, "docs", "probe", "probe-0.1.3.txt")

# The only lines allowed to differ, each with the reason. A pattern must match both the
# expected and the actual line; groups named "pin" must be equal on both sides.
# Everything else must be equal, including the global-name searches (they are the evidence
# that no other global function matching 'Talent', 'Defense', 'Secret' ... exists on
# Forever, so the mock must not define one), the namespace key dumps (exactly the printed
# keys) and the event fire counts (Game.login fires what the client fired after login).
ALLOW_LIST = [
    (re.compile(r"^ForeverProtLogger 0\.1\.3 probe, schema 1, \d{4}-\d\d-\d\d \d\d:\d\d:\d\d$"),
     "the date and time the probe ran"),
]

# Lines that must match exactly (the task's list); none of them may be allow-listed.
MUST_MATCH_SECTIONS = ("Build", "Compatibility layer", "Stats", "Spells", "Items", "Auras on player")
MUST_MATCH_PREFIXES = ("C_ClassTalents.GetActiveConfigID", "C_Traits.GetConfigInfo", "tree 1100",
                       "first GetNodeInfo", "nodes with points", "LoggingCombat", "IsInInstance",
                       "GetInstanceInfo", "UnitGUID(player)", "C_Secrets.ShouldUnitPowerBeSecret",
                       "UnitPowerPercent")


def expected_lines():
    return [line.rstrip() for line in read_text(PROBE_FILE).split("\n")]


def section_of(lines):
    """Section header name ("Build", "Stats", ...) for each line index."""
    out, current = [], None
    for line in lines:
        m = re.match(r"^== (.+?) ==$", line)
        if m:
            current = m.group(1)
        out.append(current)
    return out


def is_must_match(line, section):
    if section and any(section == s or section.startswith(s + " ") for s in MUST_MATCH_SECTIONS):
        return True
    return line.strip().startswith(MUST_MATCH_PREFIXES)


def allowed(expected, actual):
    for pattern, _reason in ALLOW_LIST:
        me, ma = pattern.match(expected), pattern.match(actual)
        if me and ma:
            pin_e = me.groupdict().get("pin")
            pin_a = ma.groupdict().get("pin")
            if pin_e == pin_a:
                return True
    return False


def run_probe(unverified=True):
    game = Game(addon_files=[FIXTURE_ADDON], toc=os.path.join(REPO_DIR, "addon", "ForeverProtLogger", "ForeverProtLogger.toc"),
                unverified=unverified)
    game.login()
    game.slash("/fpl probe")
    db = game.db()
    probe = db.get("probe") if isinstance(db, dict) else None
    lines = probe.get("lines") if isinstance(probe, dict) else None
    return game, lines


class MockFidelityTest(unittest.TestCase):
    maxDiff = None
    unverified = True

    @classmethod
    def setUpClass(cls):
        cls.game, cls.lines = run_probe(cls.unverified)

    def test_probe_ran_without_errors(self):
        self.assertEqual(self.game.errors, [], "Lua errors while running the 0.1.3 probe in the mock")
        self.assertIsNotNone(self.lines, "DB.probe.lines missing after /fpl probe; chat: %r" % (self.game.chat,))

    def test_popup_showed_as_on_the_client(self):
        # The popup showed on Forever (design, "Confirmed by 0.2.0"); its code runs under pcall and
        # only prints "popup failed" if a widget call fails, so check that explicitly.
        self.assertEqual([l for l in self.game.chat if "popup failed" in l], [])
        self.assertTrue((self.game.popup_text() or "").startswith("ForeverProtLogger 0.1.3 probe"))
        self.assertEqual([w for w in self.game.warnings if "has no method" in w], [],
                         "the 0.1.3 addon used a widget method the mock lacks")

    def test_allow_list_does_not_cover_must_match_lines(self):
        exp = expected_lines()
        for line, section in zip(exp, section_of(exp)):
            if is_must_match(line, section):
                for pattern, reason in ALLOW_LIST:
                    self.assertIsNone(pattern.match(line), "must-match line is allow-listed (%s): %r" % (reason, line))

    def test_probe_lines_match_real_client(self):
        self.assertIsNotNone(self.lines)
        exp = expected_lines()
        while exp and exp[-1] == "":
            exp.pop()
        act = [str(x).rstrip() for x in self.lines]
        while act and act[-1] == "":
            act.pop()
        sections = section_of(exp)
        problems, allowed_diffs = [], []
        for i in range(max(len(exp), len(act))):
            e = exp[i] if i < len(exp) else "<missing>"
            a = act[i] if i < len(act) else "<missing>"
            if e == a:
                continue
            sec = sections[i] if i < len(sections) else None
            if i < len(exp) and i < len(act) and not is_must_match(e, sec) and allowed(e, a):
                allowed_diffs.append((i + 1, e, a))
                continue
            problems.append("line %d [%s]\n  expected: %r\n  actual:   %r" % (i + 1, sec, e, a))
        if allowed_diffs:
            print("\nAllowed differences (%d):" % len(allowed_diffs))
            for n, e, a in allowed_diffs:
                print("  line %d\n    real: %s\n    mock: %s" % (n, e[:160], a[:160]))
        self.assertEqual(problems, [], "\n" + "\n".join(problems[:40]))
        self.assertEqual(len(exp), len(act), "line count differs (expected %d, actual %d)" % (len(exp), len(act)))



class MockFidelityWithoutAssumedApisTest(MockFidelityTest):
    """The same comparison after Mock.removeUnverified(): the probe calls no assumed API and
    only lists names, so removing them must not change a single line (the names the probe
    showed exist stay, see wowmock.lua section 9)."""
    unverified = False


if __name__ == "__main__":
    unittest.main()
