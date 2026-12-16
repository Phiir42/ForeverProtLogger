"""The addon's version is set in the TOC; the other places that show it must match."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "addon" / "ForeverProtLogger"


def toc_version():
    return re.search(r"^## Version:\s*(\S+)", (ADDON / "ForeverProtLogger.toc").read_text(encoding="utf-8"), re.M)[1]


class Version(unittest.TestCase):
    def test_every_place_matches_the_toc(self):
        version = toc_version()
        lua = (ADDON / "ForeverProtLogger.lua").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        found = {
            "ForeverProtLogger.lua header": re.search(r"ForeverProtLogger v(\S+)", lua)[1],
            "ForeverProtLogger.lua VERSION": re.search(r'^local VERSION\s*=\s*"([^"]+)"', lua, re.M)[1],
            "README status line": re.search(r"^## Status \(([^)]+)\)", readme, re.M)[1],
        }
        self.assertEqual({k: v for k, v in found.items() if v != version}, {}, f"set these to {version}")

    def test_changelog_has_a_heading_for_it(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, rf"(?m)^## {re.escape(toc_version())}\b")


if __name__ == "__main__":
    unittest.main()
