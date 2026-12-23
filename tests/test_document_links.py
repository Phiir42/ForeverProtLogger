"""Check relative links between repository documents, including archived validation results."""
from pathlib import Path
import re
import unittest
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\(([^)\s]+)\)")


def anchors(text):
    """GitHub-style fragments for plain headings and headings containing inline links."""
    names = set(re.findall(r'<a (?:name|id)="([^"]+)"', text))
    for heading in re.findall(r"^#{1,6} (.+)", text, re.MULTILINE):
        title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", heading)
        fragment = re.sub(r"[^\w -]", "", title.strip().lower()).replace(" ", "-")
        name, index = fragment, 0
        while name in names:
            index += 1
            name = f"{fragment}-{index}"
        names.add(name)
    return names


class DocumentLinks(unittest.TestCase):
    def test_internal_markdown_targets(self):
        sources = [ROOT / name for name in ("AGENTS.md", "CLAUDE.md", "CHANGELOG.md", "README.md", "REVIEW.md",
                                            "ROADMAP.md", "tests/README.md")]
        sources.extend((ROOT / "docs").rglob("*.md"))
        sources.extend((ROOT / "research").rglob("*.md"))
        sources.extend((ROOT / "workflow").rglob("*.md"))
        documents = {p: p.read_text(encoding="utf-8") for p in sources}
        headings = {p: anchors(text) for p, text in documents.items()}
        errors = []
        for path, body in documents.items():
            for match in LINK.finditer(body):
                link = match[1]
                page, _, fragment = unquote(link).partition("#")
                if ":" in page or (page and not page.endswith(".md")):
                    continue
                target = (path.parent / page).resolve() if page else path
                # The user guide links to reports produced on the player's PC.
                if target.is_relative_to(ROOT / "inputs"):
                    continue
                if target not in documents or (fragment and fragment not in headings[target]):
                    line = body.count("\n", 0, match.start()) + 1
                    errors.append(f"{path.relative_to(ROOT)}:{line} {link}")
        self.assertFalse(errors, "\n".join(errors))
