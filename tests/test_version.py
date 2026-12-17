"""The addon's version is written only in the TOC; the addon reads it from there at load."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "addon" / "ForeverProtLogger"


def toc_version():
    return re.search(r"^## Version:\s*(\S+)", (ADDON / "ForeverProtLogger.toc").read_text(encoding="utf-8"), re.M)[1]


class Version(unittest.TestCase):
    def test_no_other_file_writes_the_version(self):
        version = re.escape(toc_version())
        places = [*ADDON.glob("*.lua"), ROOT / "README.md", ROOT / "AGENTS.md", *(ROOT / "docs").glob("*.md")]
        found = [p.relative_to(ROOT).as_posix() for p in places
                 if re.search(rf"(?<![\d.]){version}(?![\d.])", p.read_text(encoding="utf-8"))]
        self.assertEqual(found, [], "the version belongs in the .toc only")

    def test_the_addon_reads_it_from_the_toc(self):
        from harness import Game
        self.assertEqual(Game().login().ns.core.VERSION, toc_version())

    def test_changelog_has_a_heading_for_it(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, rf"(?m)^## {re.escape(toc_version())}\b")


if __name__ == "__main__":
    unittest.main()
