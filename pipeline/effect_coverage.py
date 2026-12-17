#!/usr/bin/env python3
"""List every item effect line the gear scores meet and what each counts as, so unread lines can be counted.

Reads the worn, bag and bank items of a model export (fpl_export.py JSON), the items of candidate lists
(config/candidates/*.yaml) and, with --catalog, every wearable item in Forever's game files with its set bonuses
(config/items/forever_items.json.gz, one row per distinct line), and sorts each effect line into: counted (an effect
with a value, with where its proc rate
comes from), no fight value (the reason), read by other code (plain stat lines, Krol'dok's set bonuses, the Satchel of
Potions), or unread. An unread line is one model/item_effects.py needs a rule for.

Usage: python pipeline/effect_coverage.py [--inputs EXPORT.json] [--items config/candidates/levels_48_60.yaml]
       [--catalog] [--report out.md]
"""
import argparse
from collections import Counter
from pathlib import Path
import sys

import yaml

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_items
from model import item_catalog
from model import item_effects
from model import model_modes
from model import item_lines
from pipeline import candidate_items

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
        if line in seen or candidate_items.effect_line(line) in seen or line.startswith("Set bonuses of "):
            continue
        got = item_effects.parse(line)      # an export written before a rule existed
        if got:
            rows += [(r[0], "counted (newer rule)", r[2]) for r in classify(got, [])]
        elif (item_lines.movement_line(line) or model_modes.MITHRIL_SPIKE.match(line)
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
    for rec in candidate_items.records(spec):
        for line, status, detail in classify(rec.get("effects"), rec.get("unscored")):
            out.append(("candidates", rec["name"], line, status, detail))
    return out


def catalog_rows(catalog):
    """One row per distinct effect line or set bonus of the catalog, naming the first item that has it and how many
    more do. Lines on unlisted items (in the game files but not obtainable) count under their own source."""
    seen: dict[tuple[str, str], list[tuple[str, int | None]]] = {}
    for src, items in (("Forever database", catalog["items"]), ("Forever unlisted", catalog["unlisted"])):
        for it in items:
            for line in it.get("lines") or []:
                seen.setdefault((src, line), []).append((it["name"], it["id"]))
    for s in catalog["sets"].values():
        for n, text in s["bonuses"]:
            seen.setdefault(("Forever sets", f"({n}) Set: {text}"), []).append((s["name"], None))
    out: list[tuple[str, ...]] = []
    for (src, line), names in seen.items():
        effects = item_effects.with_known_rate(item_effects.parse(line), names[0][1], name=names[0][0])
        who = names[0][0] + (f" (+{len(names) - 1} more)" if len(names) > 1 else "")
        if not effects and any(rx.search(line) for rx, _ in fpl_items.EQUIP_LINES):
            out.append((src, who, line, "read by other code", "a plain stat line"))
            continue
        out += [(src, who, *row) for row in classify(effects, [] if effects else [line])]
    return out


def reasons(rows):
    """Lines with no fight value, counted by reason."""
    counts = Counter(detail for *_, status, detail in rows if status == "no fight value")
    lines = ["", "| No fight value because | Lines |", "|---|---:|"]
    return lines + [f"| {why} | {n} |" for why, n in counts.most_common()]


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
    lines += reasons(rows)
    lines += ["", "| Items | Item | Line | Status | Detail |", "|---|---|---|---|---|"]
    for src, name, line, status, detail in rows:
        lines.append(f"| {src} | {name} | {line.replace('|', '/')} | {status} | {detail} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inputs", type=Path, help="a model export (fpl_export.py JSON) for your worn, bag and bank items")
    ap.add_argument("--items", type=Path, action="append", help="a candidate list (config/candidates/*.yaml)")
    ap.add_argument("--catalog", action="store_true", help="also every wearable Forever item and set bonus "
                    "(config/items/forever_items.json.gz)")
    ap.add_argument("--report", type=Path, help="write the report here as well as printing it")
    args = ap.parse_args(argv)
    rows = []
    if args.inputs:
        rows += export_rows(model_modes.load_inputs(args.inputs))
    for path in args.items or []:
        rows += candidate_rows(yaml.safe_load(path.read_text(encoding="utf-8")))
    if args.catalog:
        rows += catalog_rows(item_catalog.read())
    text = report(rows)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
