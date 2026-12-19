"""Writes docs/facts.md, the table of current game facts, from config/facts.yaml.

The register's checks evaluate an expression in the module that defines a value (or in a YAML file's parsed
contents, named `c`) and compare it with the value the register states, so a constant changed without its entry
fails tests/test_facts.py.

Usage: python pipeline/facts.py
"""
import argparse
import importlib
import math
import sys
from pathlib import Path

import yaml

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
REGISTER = ROOT / "config" / "facts.yaml"
PAGE = ROOT / "docs" / "facts.md"
FIELDS = ("id", "fact", "value", "source", "confidence", "evidence", "feeds", "refit_if")
OPTIONAL = ("checks", "recipe", "notes")
SOURCES = ("logs", "Forever client", "Wowhead Forever", "wowsims/forever", "Warcraft Logs Forever", "classic data",
           "inferred", "judgement")
CONFIDENCE = {
    "A": "Measured in Chris's logs with a large sample and a narrow interval, at the levels he plays.",
    "B": "Measured in his logs, but on a small sample, a wide interval, or at other levels than now; or counted by "
         "the project's own scripts on public Warcraft Logs Forever reports from 5 or more independent players with a "
         "95% interval within 10% of the estimate either side, after checks for sampling bias, conflicting "
         "observations, patch differences and unexplained variation between players.",
    "C": "From a Forever source (client data, a Wowhead Forever tooltip, a wowsims/forever measurement we have not "
         "recounted, a Warcraft Logs count short of B) and not yet checked in the logs.",
    "D": "A classic formula or classic data, not checked on Forever.",
    "E": "A judgement or an inference, named as one.",
}


def load(path=REGISTER):
    """The register's entries, in file order."""
    return yaml.safe_load(path.read_text(encoding="utf-8"))["facts"]


def problems(entries):
    """Structural faults: missing or unknown fields, repeated ids, unknown sources or confidence, missing paths."""
    out, seen = [], set()
    for e in entries:
        name = e.get("id", "?")
        out += [f"{name}: no {f}" for f in FIELDS if not e.get(f)]
        out += [f"{name}: unknown field {f}" for f in e if f not in FIELDS + OPTIONAL]
        if name in seen:
            out.append(f"{name}: repeated id")
        seen.add(name)
        if e.get("source") not in SOURCES:
            out.append(f"{name}: source {e.get('source')!r} is not one of {', '.join(SOURCES)}")
        if e.get("confidence") not in CONFIDENCE:
            out.append(f"{name}: confidence {e.get('confidence')!r} is not A to E")
        paths = [*e.get("feeds", []), *([e["recipe"]] if e.get("recipe") else []),
                 *(c["at"] for c in e.get("checks", []))]
        out += [f"{name}: {p} does not exist" for p in paths if not (ROOT / p).exists()]
        out += [f"{name}: check at {c['at']} is not in feeds" for c in e.get("checks", [])
                if c["at"] not in e.get("feeds", [])]
    return out


def _namespace(at):
    """The names a check's expression sees: a module's globals, or a YAML file's contents as `c`."""
    if at.endswith((".yaml", ".yml")):
        return {"c": yaml.safe_load((ROOT / at).read_text(encoding="utf-8"))}
    module = importlib.import_module(at.removesuffix(".py").replace("/", "."))
    return vars(module)


def _same(got, want):
    """Equal, with floats compared to 1e-9 relative (a value such as 26 / 36460 * 100 recomputed)."""
    if isinstance(want, list):
        got = list(got) if isinstance(got, (list, tuple)) else got
        return isinstance(got, list) and len(got) == len(want) and all(map(_same, got, want))
    numbers = (int, float)
    if isinstance(want, bool) or isinstance(got, bool):
        return got is want
    if isinstance(want, numbers) and isinstance(got, numbers):
        return math.isclose(got, want, rel_tol=1e-9, abs_tol=1e-12)
    return got == want


def failed_checks(entries):
    """(id, expression, expected, found) for every check whose expression no longer gives the stated value."""
    out = []
    for e in entries:
        for c in e.get("checks", []):
            try:
                got = eval(c["expr"], dict(_namespace(c["at"])))  # expressions from this repository
            except Exception as exc:  # a missing name or a changed signature fails the check
                got = f"error: {exc!r}"
            if not _same(got, c["equals"]):
                out.append((e["id"], f"{c['at']}: {c['expr']}", c["equals"], got))
    return out


def _cell(text):
    return " ".join(str(text).split()).replace("|", "\\|")


def render(entries):
    """docs/facts.md for these entries."""
    lines = ["# Game facts", "",
             "Generated from [config/facts.yaml](../config/facts.yaml) by `python pipeline/facts.py`; edit the "
             "register, not this page. Each fact gives how sure the project is of it and what new evidence would "
             "change it. No fact is final.", "",
             "Confidence:", ""]
    lines += [f"- {k}. {v}" for k, v in CONFIDENCE.items()]
    counts = {k: sum(e["confidence"] == k for e in entries) for k in CONFIDENCE}
    lines += ["", f"{len(entries)} facts: " + ", ".join(f"{n} {k}" for k, n in counts.items() if n) + ".", "",
              "| id | Fact | Value | Source | Conf. | Evidence | Feeds | Refit if |",
              "|---|---|---|---|---|---|---|---|"]
    for e in entries:
        evidence = e["evidence"] + (f" Note: {e['notes']}" if e.get("notes") else "")
        refit = e["refit_if"] + (f" Recipe: `{e['recipe']}`." if e.get("recipe") else "")
        feeds = ", ".join(f"`{p}`" for p in e["feeds"])
        lines.append("| " + " | ".join(_cell(x) for x in (
            f"`{e['id']}`", e["fact"], e["value"], e["source"], e["confidence"], evidence, feeds, refit)) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    entries = load()
    faults = problems(entries) + [f"{i}: {expr} gives {got!r}, the register says {want!r}"
                                  for i, expr, want, got in failed_checks(entries)]
    if faults:
        print("\n".join(faults), file=sys.stderr)
        return 1
    PAGE.write_text(render(entries), encoding="utf-8", newline="\n")
    print(f"Wrote {PAGE.relative_to(ROOT)} ({len(entries)} facts)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
