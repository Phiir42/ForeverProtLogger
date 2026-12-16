"""Every command-line flag of a script in pipeline/ or model/ is described in a page under docs/tools/ (indexed by
docs/pc-tools.md), in a section whose heading names the script. Flags hidden from --help (argparse.SUPPRESS) are exempt."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLAG = re.compile(r"add_argument\(\s*[\"'](--[\w-]+)[\"']([^\n]*)")


def sections(text):
    """{heading line: body} for each ## section."""
    parts = re.split(r"^(## .*)$", text, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


class PcToolsFlags(unittest.TestCase):
    def test_every_flag_is_in_its_section(self):
        docs = {}
        for page in sorted((ROOT / "docs" / "tools").glob("*.md")):
            docs.update(sections(page.read_text(encoding="utf-8")))
        missing = []
        for script in sorted([*(ROOT / "pipeline").glob("*.py"), *(ROOT / "model").glob("*.py")]):
            flags = [f for f, rest in FLAG.findall(script.read_text(encoding="utf-8")) if "SUPPRESS" not in rest]
            if not flags:
                continue
            # The gear commands share --history. Its definition lives with the score table inputs.
            command = "build_item_scores.py" if script.name == "score_tables.py" else script.name
            body = "".join(b for h, b in docs.items() if command in h)
            if not body:
                missing.append(f"{script.name}: no section names it")
                continue
            missing += [f"{script.name}: {f}" for f in flags if not re.search(re.escape(f) + r"(?![\w-])", body)]
        self.assertEqual(missing, [], "describe these in docs/tools/")


if __name__ == "__main__":
    unittest.main()
