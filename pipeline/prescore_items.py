#!/usr/bin/env python3
"""Score items you don't have yet against your gear, from a list of their stats.

The list (config/candidates/*.yaml) gives each item's name, equip_loc and stats in the model's stat names. The items
are scored as if they were in your bags, against the encounter profiles of a model export, the same way
build_item_scores.py scores bag items. Use an export of the dungeon the items come from when you have one; otherwise
the nearest recorded dungeon stands in for it.

Usage: python pipeline/prescore_items.py --inputs EXPORT.json --items config/candidates/alcaz_prison.yaml
       [--report out.md]
"""
import argparse
import sys
from pathlib import Path

import yaml

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import score_tables as bis
from pipeline.candidate_items import records
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import item_score_report
from model import model_modes


def report(cache, cands, level, source):
    """Markdown table of each candidate's score per encounter profile, in Stamina equivalents against the worn item it
    would replace, with what the score leaves out."""
    profiles = cache["profiles"]
    rows = [f"# Pre-scored items: {source}", "",
            f"Scored against your gear at level {cache['level']} (snapshot #{cache['snapshot_id']}), with the "
            f"{cache['zone']} encounter profiles. Positive values favor the item, in Stamina equivalents, against "
            "the worn item it would replace (in parentheses).", "",
            "| Item | Source | Level | " + " | ".join(p["label"] for p in profiles) + " | Not counted |",
            "|---|---|---:|" + "---:|" * len(profiles) + "---|"]
    scored = {e["name"]: e for e in cache["items"].values()}
    for c in cands:
        e = scored.get(c["name"])
        cells, notes = [], list(c["unscored"])
        for i in range(1, len(profiles) + 1):
            s = (e or {}).get("scores", {}).get(i)
            if s is None:
                cells.append("—")
                continue
            old = cache["equipped"].get(s["slot"])
            cells.append(f"{s['delta']:+.1f} ({old['name'] if old else 'empty'})" + item_score_report.scenario_totals(s,
                s["delta"]))
            notes.extend(s["caveats"])
        req = c.get("req_level")
        lvl = f"{req}" + (" (not yet)" if req and req > level else "")
        rows.append("| " + " | ".join([c["name"], c.get("source") or "", lvl, *cells,
                                        ". ".join(dict.fromkeys(notes)) or "—"]) + " |")
    missing = [c["name"] for c in cands if c["name"] not in scored]
    if missing:
        rows += ["", "Not scored (no slot comparison the model can make): " + ", ".join(missing) + "."]
    return "\n".join(rows) + "\n"


def _enhancement_cells(cache, net):
    cells = []
    for p in cache["profiles"]:
        w = p["weights"]
        missing = [k for k, v in net.items() if v and k not in w]
        cells.append(None if missing else sum(v * w.get(k, 0) for k, v in net.items()))
    return cells


def enhancements(cache, spec, equipped=()):
    """Consumables and enchants valued with each profile's stat weights: {name, cells, note} rows. They add to the
    character rather than replace an item, so the weights (a small change) are enough. An enchant listed with
    slots replaces the enchant on each of those worn items, so that enchant's stats are taken off; an empty slot
    gets nothing, nor does an item below the enchant's min_item_level. An enchant whose text the export couldn't
    read, or an enchanted item with no tooltip, is named in the notes."""
    worn = {r.get("slot"): r for r in equipped}
    rows = []
    for e in spec.get("enhancements") or []:
        slots = e.get("slots")
        low = e.get("min_item_level") or 0
        filled = [s for s in slots if s in worn and (worn[s].get("item_level") or 0) >= low] if slots else None
        n = len(filled) if filled is not None else e.get("count", 1)
        net = {k: n * v for k, v in e["stats"].items()}
        lost = _replaced_enchants(worn, filled or [], net)
        cells = _enhancement_cells(cache, net)
        note = ". ".join(x for x in [e.get("note", ""), *lost] if x)
        rows.append(dict(name=e["name"] + (f" x{n}" if n > 1 else ""), cells=cells, note=note))
    return rows


def _replaced_enchants(worn, slots, net):
    """Take the stats of the enchants an enchant replaces on the worn items in slots off net; return notes on
    replaced enchants the export couldn't read."""
    lost = []
    for slot in slots:
        for k, v in (worn[slot].get("enchant") or {}).items():
            net[k] = net.get(k, 0) - v
        unread = [t for t in worn[slot].get("unscored") or [] if t.startswith("Enchanted:")]
        lost += [f"replaces {t!r} on {worn[slot].get('name')} (not counted)" for t in unread]
        if not unread and not worn[slot].get("enchant") and bis.enchant_id(worn[slot].get("link")):
            lost.append(f"replaces an enchant on {worn[slot].get('name')} the export couldn't read (not counted)")
    return lost


def enhancement_table(cache, rows):
    """Markdown section valuing consumables and enchants per profile; empty text when there are none."""
    if not rows:
        return ""
    profiles = cache["profiles"]
    out = ["", "## Consumables and enchants", "",
           "Added to your character, valued with each profile's stat weights. An armor kit's value is net of the "
           "enchant it replaces.", "",
           "| Item | " + " | ".join(p["label"] for p in profiles) + " | Notes |",
           "|---|" + "---:|" * len(profiles) + "---|"]
    for r in rows:
        cells = ["—" if c is None else f"+{c:.1f}" if c >= 0 else f"{c:.1f}" for c in r["cells"]]
        out.append("| " + " | ".join([r["name"], *cells, r["note"] or "—"]) + " |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inputs", type=Path, required=True, help="a single-dungeon fpl_export.py model JSON")
    ap.add_argument("--items", type=Path, required=True, help="candidate list (config/candidates/*.yaml)")
    ap.add_argument("--sv", type=Path, help="override the export's SavedVariables path")
    bis.history_argument(ap)
    ap.add_argument("--report", type=Path, help="write the table here as well as printing it")
    args = ap.parse_args(argv)
    spec = yaml.safe_load(args.items.read_text(encoding="utf-8"))
    data = model_modes.load_inputs(args.inputs)
    consts = fpl_common.load_constants()
    db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    cands = records(spec) if spec.get("items") else []
    cache = bis.build(data, db, consts, extra_bags=cands, **bis.gear_inputs(data, db, consts, args.history))
    text = report(cache, cands, cache["level"], spec.get("source", args.items.stem))
    text += enhancement_table(cache, enhancements(cache, spec, (data.get("items") or {}).get("equipped") or []))
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
