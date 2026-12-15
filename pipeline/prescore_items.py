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
import re
import sys
from pathlib import Path

import yaml

import _paths  # noqa: F401  (model/ on the import path)
import build_item_scores as bis
import fpl_export as fe
import item_score_report
import model_modes

PLACEHOLDER_ID = 990000     # candidate ids: 990001, 990002, ... (real ids aren't needed to score)


def effect_line(text):
    """A candidate list's effect line as the game prints it: Wowhead's text drops "Equip: " from equip effects
    (item_effects.parse reads the "(Proc chance: ..., ... cooldown)" Wowhead appends)."""
    if re.match(r"^(?:Equip|Use|Chance on hit|Set|\(\d\) Set):", text):
        return text
    return "Equip: " + text


def records(spec, spike_per_block):
    """Item records in the export's shape, from the candidate list."""
    out = []
    for i, it in enumerate(spec.get("items") or [], start=1):
        stats = dict(it.get("stats") or {})
        unscored = list(it.get("unscored") or [])
        per_block = it.get("stats_per_block_damage")
        if per_block:
            stats["Shield spike damage"] = per_block / spike_per_block
        item_id = PLACEHOLDER_ID + i
        rec = dict(name=it["name"], item_id=item_id, link=f"|Hitem:{item_id}::::::::|h[{it['name']}]|h",
                   slot=None, equip_loc=it["equip_loc"], req_level=it.get("req_level"), usable=True,
                   stats=stats, enchant={}, unscored=unscored, set_id=None, set_name=None, set_lines=[],
                   weapon=it.get("weapon"), temp_enchants=None, equip_limit=it.get("equip_limit", 0),
                   source=it.get("from"))
        if "mithril_spike" in it:
            rec["mithril_spike"] = it["mithril_spike"]
        effects, unread = fe.read_effects([effect_line(u) for u in unscored if not u.startswith("Set bonuses of ")],
                                          name=it["name"])
        rec["unscored"] = [u for u in unscored if u.startswith("Set bonuses of ")] + [
            u for u in unscored if effect_line(u) in unread]
        if effects:
            rec["effects"] = effects
            procs = [e["text"] for e in effects if fe.assumed_rate(e)]
            if procs:
                rec["procs"] = procs
        out.append(rec)
    return out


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
            cells.append(f"{s['delta']:+.1f} ({old['name'] if old else 'empty'})" + item_score_report.scenario_totals(s, s["delta"]))
            notes.extend(s["caveats"])
        req = c.get("req_level")
        lvl = f"{req}" + (" (not yet)" if req and req > level else "")
        rows.append("| " + " | ".join([c["name"], c.get("source") or "", lvl, *cells,
                                        ". ".join(dict.fromkeys(notes)) or "—"]) + " |")
    missing = [c["name"] for c in cands if c["name"] not in scored]
    if missing:
        rows += ["", "Not scored (no slot comparison the model can make): " + ", ".join(missing) + "."]
    return "\n".join(rows) + "\n"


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
        n = len(filled) if slots else e.get("count", 1)
        net = {k: n * v for k, v in e["stats"].items()}
        lost = []
        for slot in filled or []:
            for k, v in (worn[slot].get("enchant") or {}).items():
                net[k] = net.get(k, 0) - v
            unread = [t for t in worn[slot].get("unscored") or [] if t.startswith("Enchanted:")]
            lost += [f"replaces {t!r} on {worn[slot].get('name')} (not counted)" for t in unread]
            if not unread and not worn[slot].get("enchant") and enchant_id(worn[slot].get("link")):
                lost.append(f"replaces an enchant on {worn[slot].get('name')} the export couldn't read (not counted)")
        cells = []
        for p in cache["profiles"]:
            w = p["weights"]
            missing = [k for k, v in net.items() if v and k not in w]
            cells.append(None if missing else sum(v * w.get(k, 0) for k, v in net.items()))
        note = ". ".join(x for x in [e.get("note", ""), *lost] if x)
        rows.append(dict(name=e["name"] + (f" x{n}" if n > 1 else ""), cells=cells, note=note))
    return rows


def enchant_id(link):
    """The enchant field of an item link (0 when none)."""
    m = re.search(r"item:\d+:(\d*)", link or "")
    return int(m.group(1) or 0) if m else 0


def enhancement_table(cache, rows):
    """Markdown section valuing consumables and enchants per profile; empty text when there are none."""
    if not rows:
        return ""
    profiles = cache["profiles"]
    out = ["", "## Consumables and enchants", "", "Added to your character, valued with each profile's stat weights. An armor kit's value is net of the "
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
    consts = fe.load_constants()
    db = fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    spike = model_modes.merged(fe.load_model(), data, "buff_independent")[0]["ASSUMPTIONS"]["SPIKE_PER_BLOCK"]
    cands = records(spec, spike) if spec.get("items") else []
    cache = bis.build(data, db, consts, extra_bags=cands, **bis.gear_inputs(data, db, consts, args.history))
    text = report(cache, cands, cache["level"], spec.get("source", args.items.stem))
    text += enhancement_table(cache, enhancements(cache, spec, (data.get("items") or {}).get("equipped") or []))
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
