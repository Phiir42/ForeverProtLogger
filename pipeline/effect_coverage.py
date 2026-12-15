#!/usr/bin/env python3
"""List every item effect line the gear scores meet and what each counts as, so unread lines can be counted.

Reads the worn, bag and bank items of a model export (fpl_export.py JSON) and the items of candidate lists
(config/candidates/*.yaml), and sorts each effect line into: counted (an effect with a value, with where its proc rate
comes from), no fight value (the reason), read by other code (plain stat lines, Krol'dok's set bonuses, the Satchel of
Potions), or unread. An unread line is one model/item_effects.py needs a rule for.

Usage: python pipeline/effect_coverage.py [--inputs EXPORT.json] [--items config/candidates/levels_48_60.yaml]
       [--report out.md]
"""
import argparse
from collections import Counter
from pathlib import Path
import sys

import yaml

import _paths  # noqa: F401  (model/ on the import path)
import fpl_items
import item_effects
import model_modes
import prescore_items

RATE_LABELS = {"tooltip": "tooltip number", "wowhead": "Wowhead Forever", "measured": "wowsims/forever measured",
               "observed": "wowsims/forever fit", "client data": "Forever client data", "log": "your logs",
               "default": "default (assumed)"}


def classify(effects, unscored, consts=None):
    """Rows (line, status, detail) for one item's effect records and unread lines."""
    consts = consts or {}
    rows, seen = [], set()
    for e in effects or []:
        if e["text"] in seen and e["kind"] != "none":
            continue
        seen.add(e["text"])
        if e["kind"] == "none":
            rows.append((e["text"], "no fight value", e.get("reason", "")))
        elif e["kind"] == "summon_weapon":
            rows.append((e["text"], "counted", f"summons {e['product']}: main-hand swap"))
        elif e.get("trigger") in item_effects.PROC_TRIGGERS and not e.get("every"):
            src = e.get("rate_source") or "default"
            rows.append((e["text"], "counted", f"{e['kind']}; rate: {RATE_LABELS.get(src, src)}"))
        else:
            rows.append((e["text"], "counted", e["kind"]))
    for line in unscored or []:
        if line in seen or prescore_items.effect_line(line) in seen or line.startswith("Set bonuses of "):
            continue
        got = item_effects.parse(line)      # an export written before a rule existed
        if got:
            rows += [(r[0], "counted (newer rule)", r[2]) for r in classify(got, [])]
        elif (model_modes.movement_line(line) or model_modes.MITHRIL_SPIKE.match(line)
              or any(rx.search(line) for rx in fpl_items.OTHER_READERS)):
            rows.append((line, "read by other code", ""))
        elif line.startswith("ITEM_MOD_"):
            rows.append((line, "no fight value", "a stat the model doesn't use"))
        else:
            rows.append((line, "unread", ""))
    return rows


def export_rows(data):
    out = []
    for section in ("equipped", "bags", "bank"):
        for item in (data.get("items") or {}).get(section) or []:
            for line, status, detail in classify(model_modes.item_effects_of(item), item.get("unscored")):
                out.append((section, item.get("name", "?"), line, status, detail))
            if item.get("use_effect"):
                out.append((section, item["name"], "Use: (constants.yaml use_effects)", "read by other code",
                            "measured outcomes per use"))
    return out


def candidate_rows(spec):
    out = []
    for rec in prescore_items.records(spec, 1.0):
        for line, status, detail in classify(rec.get("effects"), rec.get("unscored")):
            out.append(("candidates", rec["name"], line, status, detail))
    return out


def report(rows):
    counts = Counter((src, status) for src, _, _, status, _ in rows)
    sources = sorted({src for src, *_ in rows})
    lines = ["# Item effect coverage", "", "| Items | Counted | No fight value | Read by other code | Unread |",
             "|---|---:|---:|---:|---:|"]
    for src in sources:
        counted = counts[(src, "counted")] + counts[(src, "counted (newer rule)")]
        lines.append(f"| {src} | {counted} | {counts[(src, 'no fight value')]} | "
                     f"{counts[(src, 'read by other code')]} | {counts[(src, 'unread')]} |")
    rates = Counter(detail.split("rate: ", 1)[1] for *_, status, detail in rows if "rate: " in detail)
    if rates:
        lines += ["", "Proc rates by source: " + ", ".join(f"{k} {v}" for k, v in sorted(rates.items())) + "."]
    lines += ["", "| Items | Item | Line | Status | Detail |", "|---|---|---|---|---|"]
    for src, name, line, status, detail in rows:
        lines.append(f"| {src} | {name} | {line.replace('|', '/')} | {status} | {detail} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inputs", type=Path, help="a model export (fpl_export.py JSON) for your worn, bag and bank items")
    ap.add_argument("--items", type=Path, action="append", help="a candidate list (config/candidates/*.yaml)")
    ap.add_argument("--report", type=Path, help="write the report here as well as printing it")
    args = ap.parse_args(argv)
    rows = []
    if args.inputs:
        rows += export_rows(model_modes.load_inputs(args.inputs))
    for path in args.items or []:
        rows += candidate_rows(yaml.safe_load(path.read_text(encoding="utf-8")))
    text = report(rows)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
