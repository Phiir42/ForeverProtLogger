"""Owner's standing rules (AGENTS.md, docs/addon-rules.md) that a test can check from the addon's source, so a change that breaks one
fails CI instead of waiting for a reviewer to notice it. The behaviour behind them (chat stays quiet outside debug
mode, advice never blank) is tested in test_addon.py and the pipeline tests; these catch the code paths those tests
do not run."""
import re
import unittest
from pathlib import Path

ADDON = Path(__file__).resolve().parents[1] / "addon" / "ForeverProtLogger"
# Blizzard's unit and aura frames. The earlier Cleanse cue wrote to them and tainted them (docs/addon-rules.md).
BLIZZARD_FRAMES = re.compile(r"\b(BuffFrame|DebuffFrame|Compact(?:Raid|Party|Unit)Frame\w*|PartyFrame|PlayerFrame"
                             r"|TargetFrame\w*|FocusFrame\w*)\b")
# Files allowed to print to chat, with how many print calls each has. Commands.lua answers slash commands, which the
# player asked for, so its count is free; the others are the say/debug helpers and two guarded lines.
PRINTS = {"ForeverProtLogger.lua": 2, "Launcher.lua": 1, "Tooltips.lua": 1}


def code(text):
    """Lua source without comments, so a frame named in a comment is not counted. Strings stay."""
    text = re.sub(r"--\[(=*)\[.*?\]\1\]", "", text, flags=re.S)
    return re.sub(r"--[^\n]*", "", text)


def sources():
    return {p.name: code(p.read_text(encoding="utf-8")) for p in sorted(ADDON.glob("*.lua"))}


class OwnerRules(unittest.TestCase):
    def test_no_blizzard_frame_is_hooked_or_named(self):
        found = [f"{name}: {m[0]}" for name, text in sources().items()
                 for m in [*BLIZZARD_FRAMES.finditer(text), *re.finditer(r"\bhooksecurefunc\b", text)]]
        self.assertEqual(found, [], "the addon draws only on its own frames")

    def test_aura_containers_hang_from_the_addons_own_frames(self):
        parents = [(name, parent, text) for name, text in sources().items()
                   for parent in re.findall(r'CreateFrame\(\s*"AuraContainer"\s*,\s*[^,]+,\s*([\w.]+)', text)]
        self.assertTrue(parents)
        for name, parent, text in parents:
            with self.subTest(file=name, parent=parent):
                made = re.search(rf"\blocal\s+{re.escape(parent)}\s*=\s*CreateFrame\(", text)
                self.assertTrue(made, "parent must be a local frame the addon made with CreateFrame in the same file")

    def test_no_dispel_cue(self):
        toc = (ADDON / "ForeverProtLogger.toc").read_text(encoding="utf-8")
        self.assertFalse((ADDON / "Dispel.lua").exists())
        self.assertNotIn("Dispel.lua", toc)

    def test_no_direct_chat_frame_writes(self):
        found = [name for name, text in sources().items() if re.search(r"\bAddMessage\s*\(", text)]
        self.assertEqual(found, [], "chat lines go through print in U.say or U.dbg")

    def test_chat_output_comes_only_from_known_places(self):
        counts = {name: len(re.findall(r"(?<![\w.:])print\s*\(", text)) for name, text in sources().items()}
        extra = {n: c for n, c in counts.items() if c and n != "Commands.lua" and c != PRINTS.get(n)}
        self.assertEqual(extra, {}, "send automatic lines through U.dbg; U.say only answers the player")


if __name__ == "__main__":
    unittest.main()
