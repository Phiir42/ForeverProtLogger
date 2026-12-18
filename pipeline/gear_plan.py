#!/usr/bin/env python3
"""Rank items you don't have yet as an upgrade plan, grouped by where they come from.

The candidate list (config/candidates/*.yaml) is scored the way prescore_items.py scores it. Each item's score is
then averaged over the recorded pulls and the items are grouped by the list's `place` key: a dungeon, or a source
such as crafting. The report compares the places, lists each place's items that beat the worn one, and gives the
order of upgrades per slot. --harder adds a second score against stronger enemies.

Usage: python pipeline/gear_plan.py --inputs EXPORT.json --items config/candidates/levels_48_60.yaml
       [--harder LEVELS HIT_SCALE] [--report out.md [--quiet]] [--sv PATH] [--logs LOG ...]
"""
import argparse
import re
import sys
from pathlib import Path

import yaml

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import score_tables as bis
from pipeline import recordings
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes
from pipeline import candidate_items

OTHER = "Other sources"     # the place of an item whose entry names none
LISTED = 0.5                # Stamina equivalents: an item is listed when a score is above this
NEAR = 4                    # a place counts as open now when its level range starts at most this far above you
SLOT_LABEL = {"INVTYPE_HEAD": "Head", "INVTYPE_NECK": "Neck", "INVTYPE_SHOULDER": "Shoulders",
              "INVTYPE_CHEST": "Chest", "INVTYPE_ROBE": "Chest", "INVTYPE_WAIST": "Waist", "INVTYPE_LEGS": "Legs",
              "INVTYPE_FEET": "Feet", "INVTYPE_WRIST": "Wrists", "INVTYPE_HAND": "Hands", "INVTYPE_FINGER": "Ring",
              "INVTYPE_TRINKET": "Trinket", "INVTYPE_CLOAK": "Back", "INVTYPE_WEAPON": "Weapon",
              "INVTYPE_WEAPONMAINHAND": "Weapon", "INVTYPE_2HWEAPON": "Weapon", "INVTYPE_SHIELD": "Shield",
              "INVTYPE_HOLDABLE": "Off hand", "INVTYPE_RELIC": "Relic"}
SLOT_ORDER = ["Shield", "Off hand", "Weapon", "Head", "Shoulders", "Chest", "Legs", "Hands", "Waist", "Feet",
              "Wrists", "Back", "Neck", "Ring", "Trinket", "Relic"]
STAT_SHORT = {"Armor": "armor", "Block value": "block value", "Stamina": "Sta", "Defense": "Def",
              "Spell power": "SP", "Strength": "Str", "Agility": "Agi", "Intellect": "Int", "Spirit": "Spi",
              "Attack power": "AP"}
WORN_SET = "worn set"       # every slot of a worn set counts as one slot when a place's best items are added up
# Armor of a lighter type than plate is loot meant for other classes (Chris, 2026-12-15): the plan lists it with a
# mark and keeps it out of the place totals and the upgrade order, whatever its score. The list's armor_type comes
# from each item's Wowhead Forever tooltip; an armor item without it is plate. Cloaks are cloth for every class.
OFF_TYPE = {"Cloth": "cloth, meant for casters", "Leather": "leather, meant for rogues and druids",
            "Mail": "mail, meant for hunters and shamans"}


def stronger(levels, hit_scale):
    """A build_item_scores.build adjust_fight function: enemies `levels` higher whose hits are `hit_scale` times as
    large."""
    def adjust(fight):
        out = dict(fight)
        if out.get("MOB_LVL") is not None:
            out["MOB_LVL"] += levels
        if out.get("MOB_RAW_HIT") is not None:
            out["MOB_RAW_HIT"] *= hit_scale
        return out
    return adjust


def worn_set_slots(equipped):
    """Inventory slots whose worn item is one of two or more worn pieces of one set. The scorer compares a candidate
    for such a slot as the first piece replaced, so its score includes the set bonuses that one swap loses and says
    nothing about a second swap."""
    ids = [r.get("set_id") for r in equipped if r.get("set_id")]
    return {r["slot"] for r in equipped if r.get("set_id") and ids.count(r["set_id"]) >= 2}


def mean_score(scores, profiles, scenario=None):
    """Compare the same profiles at each stack count. Omit an incomplete scenario."""
    total = pulls = 0
    for i, p in enumerate(profiles, start=1):
        s = scores.get(i)
        if s is not None:
            value = s["delta"]
            if scenario is not None:
                change = next((x["value"] for x in s.get("scenarios", ()) if x["label"] == scenario), None)
                if change is None:
                    return None
                value += change
            weight = p["enemy_history"]["weight"] if p.get("enemy_history") else p["samples"]
            total += value * weight
            pulls += weight
    return total / pulls if pulls else None


def mean_margin(scores, profiles):
    """The score margin (encounter_scores.score_margin: stat value errors measured out of sample and proc rate
    uncertainty) averaged with the weights mean_score uses. The profiles share their stat value errors, so the
    margin of the average is taken as the average margin rather than shrunk as if independent."""
    total = weights = 0.0
    for i, p in enumerate(profiles, start=1):
        s = scores.get(i)
        if s is not None and s.get("margin") is not None:
            weight = p["enemy_history"]["weight"] if p.get("enemy_history") else p["samples"]
            total += s["margin"] * weight
            weights += weight
    return total / weights if weights else None


def stats_text(rec, per_block=None):
    """A candidate record's weapon and stats on one line. Include the mean damage of each block."""
    parts = []
    w = rec.get("weapon")
    if w:
        parts.append(f"{w['min']:g}-{w['max']:g} dmg, speed {w['speed']:.2f}")
    stats = dict(rec["stats"])
    for k in STAT_SHORT:
        if k in stats:
            parts.append(f"{stats.pop(k):g} {STAT_SHORT[k]}")
    for k, v in stats.items():
        if k in ("Use healing per s", "Proc healing per s"):
            parts.append(f"{v * 5:g} health/5s")
        elif k.endswith(" (1%)"):
            parts.append(f"{v:g}% {k[:-5].lower()}")
        elif k.endswith(" resistance"):
            parts.append(f"{v:g} {k.split()[0].lower()} res")
        else:
            parts.append(f"{v:g} {k}")
    if per_block:
        parts.append(f"{per_block:g} damage per block")
    return ", ".join(parts)


def plan_rows(cache, spec, cands, harder=None, set_slots=()):
    """One row per candidate the scorer could compare: its place, source, drop chance, mean score, the score per
    profile, the mean score from the `harder` cache, and whether it replaces a piece of a worn set."""
    rows = []
    for it, c in zip(spec["items"], cands):
        key = recordings.item_key(c["link"])
        entry = cache["items"].get(key)
        score = mean_score(entry["scores"], cache["profiles"]) if entry else None
        if score is None:
            continue
        hard = harder["items"].get(key) if harder else None
        rows.append(dict(
            name=c["name"], place=it.get("place") or OTHER, source=it.get("from") or "", chance=it.get("chance"),
            req_level=it.get("req_level") or 0, slot=SLOT_LABEL.get(c["equip_loc"], c["equip_loc"]), score=score,
            by_profile=[(entry["scores"].get(i) or {}).get("delta") for i in range(1, len(cache["profiles"]) + 1)],
            no_stacks=mean_score(entry["scores"], cache["profiles"], "at 0 Stamina stacks"),
            full_stacks=mean_score(entry["scores"], cache["profiles"], "at 20 Stamina stacks"),
            harder=mean_score(hard["scores"], harder["profiles"]) if hard else None,
            margin=mean_margin(entry["scores"], cache["profiles"]),
            off_type=OFF_TYPE.get(it.get("armor_type")) if c["equip_loc"] != "INVTYPE_CLOAK" else None,
            stats=stats_text(c, it.get("stats_per_block_damage")), set_name=c.get("set_name"),
            bonuses=c.get("set_lines") or [], unscored=[
                f"{u} ({model_modes.omission_reason(u, c.get('effects', []))})" for u in c["unscored"]],
            set_slot=any(s["slot"] in set_slots for s in entry["scores"].values())))
    return rows


def listed(row):
    return row["score"] > LISTED or (row["harder"] or 0) > LISTED


def best_per_slot(rows):
    """{slot: the highest-scoring row that beats the worn item}, with the slots of a worn set counted as one slot."""
    best: dict[str, dict] = {}
    for r in rows:
        if r.get("off_type"):
            continue
        key = WORN_SET if r["set_slot"] else r["slot"]
        if r["score"] > 0 and (key not in best or r["score"] > best[key]["score"]):
            best[key] = r
    return best


def first_level(levels):
    """The first number of a level range such as "48-53" (0 when there is none)."""
    m = re.match(r"\s*(\d+)", str(levels or ""))
    return int(m.group(1)) if m else 0


def _place_summary(here, name, ranges, level):
    good = [r for r in here if listed(r)]
    best = best_per_slot(good)
    is_open = first_level(ranges.get(name)) <= level + NEAR
    now = best_per_slot([r for r in good if r["req_level"] <= level]) if is_open else {}
    return dict(
        name=name, levels=ranges.get(name) or "", scored=len(here), listed=len(good),
        total=sum(r["score"] for r in best.values()), now=sum(r["score"] for r in now.values()),
        harder=(sum(r["harder"] for r in best.values()) if all(r["harder"] is not None for r in best.values())
                else None),
        expected=sum(r["score"] * r["chance"] for r in best.values() if r["chance"]),
        top=sorted(best.values(), key=lambda r: -r["score"])[:3], rows=sorted(good, key=lambda r: -r["score"]))


def place_summaries(rows, places, level):
    """Per place, in the list's order and then any other place: how many items were scored and listed, the summed
    score of the best item per slot (also among items usable at `level`, and the same items' harder scores), and
    the expected gain per clear: each best item's score times its drop chance, quest rewards left out."""
    names = [p["name"] for p in places]
    names += sorted({r["place"] for r in rows} - set(names), key=lambda n: (n == OTHER, n))
    ranges = {p["name"]: p.get("levels") for p in places}
    out = []
    for name in names:
        here = [r for r in rows if r["place"] == name]
        if not here:
            continue
        out.append(_place_summary(here, name, ranges, level))
    return out


def progression(rows):
    """Per slot, the rows that each beat every item of that slot with a lower required level: the order of upgrades."""
    steps = []
    for slot in SLOT_ORDER + sorted({r["slot"] for r in rows} - set(SLOT_ORDER)):
        best = LISTED
        for r in sorted((r for r in rows if r["slot"] == slot and not r.get("off_type")),
                        key=lambda r: (r["req_level"], -r["score"])):
            if r["score"] > best:
                best = r["score"]
                steps.append(r)
    return steps


def fmt(x):
    if x is None:
        return "—"
    if abs(x) < 0.05:
        return "0.0"        # no sign on a score that rounds to zero
    return f"{x:+.0f}" if abs(x) >= 9.95 else f"{x:+.1f}"


def scored(row):
    """A row's score with its margin, for the plan's tables."""
    m = row.get("margin")
    return fmt(row["score"]) + (f" ±{m:.0f}" if m is not None and m >= 0.5 else "")


def slot_text(row):
    return row["slot"] + (" †" if row["set_slot"] else "") + (" ‡" if row.get("off_type") else "")


def total(x):
    """A summed score for the places table: a plain 0 when nothing adds up."""
    return fmt(x) if x else "0"


def source_text(row):
    return row["source"] + (f" ({row['chance']:.0%})" if row["chance"] else "")


def encounter_upgrades(rows, profiles):
    """Show individual gains omitted by both mean scores without adding them to place totals."""
    lines = []
    for row in sorted(rows, key=lambda r: (r["req_level"], r["slot"], r["name"])):
        if listed(row):
            continue
        scores = list(zip(profiles, row["by_profile"], strict=True))
        gains = [f"{p['label']} {value:+.2f}" for p, value in scores if value is not None and value > LISTED]
        if not gains:
            continue
        gaps = [p["label"] for p, value in scores if value is None]
        slot = slot_text(row)
        source = ", ".join(filter(None, (row["place"], source_text(row))))
        cells = [row["name"], slot, str(row["req_level"]), fmt(row["score"]), ", ".join(gains),
                 source, ", ".join(gaps) or "—", " ".join(row["unscored"]) or "—"]
        lines.append("| " + " | ".join(cell.replace("|", "&#124;") for cell in cells) + " |")
    if not lines:
        return []
    return ["", "## Upgrades for specific encounters", "",
            f"These items gain more than {LISTED} Stamina equivalents in the fights shown but miss the average "
            "score cutoff. Check the level and unscored effects before keeping an item. The place totals exclude "
            "these gains.", "",
            "| Item | Slot | Level | Average | Encounter and gain | Source | Missing comparisons | Not counted |",
            "|---|---|---:|---:|---|---|---|---|", *lines]


def set_table(rows):
    """Thresholds in the Forever item catalog for the sets in this comparison."""
    bonuses = {(r["set_name"], line["pieces"], line["text"]): line
               for r in rows for line in r.get("bonuses", ())}
    if not bonuses:
        return []
    out = ["", "## Set bonuses", "",
           "The comparison activates a bonus only when the swap reaches its threshold. "
           "Each row describes one bonus before applying the encounter conditions.", "",
           "| Set | Pieces | Effect | How it counts |", "|---|---:|---|---|"]
    for (name, count, text), line in sorted(bonuses.items()):
        effects = line.get("effects") or []
        if line.get("stats"):
            status = "Passive stats"
        elif any(e["kind"] != "none" for e in effects):
            status = ("Assumed proc rate" if any(e.get("rate_source") == "default" for e in effects)
                      else "Encounter model")
        else:
            status = next((e["reason"] for e in effects if e.get("reason")), "Unrecognized effect")
        out.append(f"| {name} | {count} | {text.partition('Set: ')[2]} | {status} |")
    return out


def _conditional_lines(rows):
    out = []
    conditional = [r for r in rows if r.get("no_stacks") is not None and r.get("full_stacks") is not None
                   and min(r["no_stacks"], r["full_stacks"]) < 0 < max(r["no_stacks"], r["full_stacks"])]
    if conditional:
        out += ["", "## Swaps that depend on Stamina stacks", "",
                "Each total compares the full swap while the five-piece bonus stays at the stated count. "
                "Positive favors the candidate. The main score uses the usual buildup during each pull.", "",
                "| Item | Slot | Level | Score | 0 stacks | 20 stacks | Source |",
                "|---|---|---:|---:|---:|---:|---|"]
        for r in sorted(conditional, key=lambda r: (r["req_level"], -r["score"])):
            out.append(f"| {r['name']} | {r['slot']} | {r['req_level']} | {fmt(r['score'])} | "
                       f"{fmt(r['no_stacks'])} | {fmt(r['full_stacks'])} | {r['place']} |")
    return out


def _intro(cache, rows, source, harder_note):
    """The plan's title, how scores are made, and the notes and tables that apply before the place lists."""
    profiles = cache["profiles"]
    pulls = sum(p["samples"] for p in profiles)
    mark = any(r["set_slot"] for r in rows)
    history = [p for p in profiles if p.get("enemy_history")]
    sample = ("averaged by the weight of each encounter profile" if history
              else f"averaged over the {pulls} recorded pulls")
    out = [f"# Gear plan: {source}", "",
           f"Scored against your gear at level {cache['level']} (snapshot #{cache['snapshot_id']}) with the "
           f"{cache['zone']} encounter profiles. A score is in Stamina equivalents against the worn item it would "
           f"replace, {sample}. The place lists require an average above {LISTED} in either comparison."]
    if history:
        out += ["", "Pack profiles use dungeon history weighted toward your level. "
                "Other profiles use their recorded pull count.", "",
                "| Profile | Pulls | Weight |", "|---|---:|---:|"]
        for p in profiles:
            h = p.get("enemy_history", {})
            out.append(f"| {p['label']} | {h.get('pulls', p['samples'])} | {h.get('weight', p['samples']):.1f} |")
    if any(r.get("set_name") for r in rows):
        out += ["", "A single swap includes the set bonuses it activates or removes against your worn gear. "
                "Bonuses that need more pieces than that swap provides have no value in this comparison."]
    if harder_note:
        out += ["", harder_note]
    off = sorted({r["off_type"] for r in rows if r.get("off_type") and listed(r)})
    if any(r.get("margin") for r in rows):
        out += ["", "A score's ± is its margin: the error of each stat's value measured on runs held out of the fit, "
            "and the uncertainty of any proc rate. Two items whose scores differ by less than that are a tie."]
    if off:
        out += ["", "‡ is armor meant for other classes (" + "; ".join(off) + "). It is listed with its score but "
                "left out of the place totals and the upgrade order."]
    if mark:
        out += ["", "† replaces a piece of a set you wear. The score is for the first piece replaced: it includes "
                "the set bonuses that one swap loses, and a second swap loses further bonuses that no row shows. "
                "The totals count the set's slots as one slot."]
    out.extend(_conditional_lines(rows))
    return out


def _places_table(cache, summaries, has_harder):
    """The table of places with their listed items and gain totals."""
    out = ["", "## Places compared", "",
           "Each total adds the best item per slot that beats the worn one. \"Usable now\" counts items you can "
           f"equip at level {cache['level']} from places whose level range starts at most {NEAR} levels above you. "
           "The expected gain per clear multiplies each of those best items by its drop chance and leaves out "
           "quest rewards.", "",
           "| Place | Levels | Listed | Usable now | All levels | " + ("Harder enemies | " if has_harder else "")
           + "Expected per clear | Best items |",
           "|---|---|---:|---:|---:|" + ("---:|" if has_harder else "") + "---:|---|"]
    for s in summaries:
        cells = [s["name"], str(s["levels"]), f"{s['listed']} of {s['scored']}", total(s["now"]), total(s["total"])]
        if has_harder:
            cells.append(total(s["harder"]))
        cells += [total(s["expected"]), ", ".join(f"{r['name']} ({fmt(r['score'])})" for r in s["top"]) or "—"]
        out.append("| " + " | ".join(cells) + " |")
    return out


def _place_sections(profiles, summaries, has_harder):
    """One section per place listing each scored item."""
    out = []
    by = " / ".join(p["label"] for p in profiles)
    for s in summaries:
        if not s["rows"]:
            continue
        out += ["", f"## {s['name']}" + (f" (levels {s['levels']})" if s["levels"] else ""), "",
                f"{s['scored']} items scored, {s['listed']} listed.", "",
                f"| Item | Slot | Level | Score | {by} | " + ("Harder enemies | " if has_harder else "")
                + "Stats | Source | Not counted |",
                "|---|---|---:|---:|---|" + ("---:|" if has_harder else "") + "---|---|---|"]
        for r in s["rows"]:
            cells = [r["name"], slot_text(r), str(r["req_level"]), scored(r),
                     " / ".join(fmt(x) for x in r["by_profile"])]
            if has_harder:
                cells.append(fmt(r["harder"]))
            cells += [r["stats"], source_text(r), "; ".join(u.rstrip(". ") for u in r["unscored"])]
            out.append("| " + " | ".join(cells) + " |")
    return out


def _upgrade_order(rows, has_harder):
    """The upgrade order by slot."""
    out = ["", "## Upgrade order by slot", "",
           "Each row beats every item of its slot with a lower required level. The difference between two scores "
           "of one slot is the gain of one item over the other.", "",
           "| Slot | From level | Item | Score | " + ("Harder enemies | " if has_harder else "") + "Where |",
           "|---|---:|---|---:|" + ("---:|" if has_harder else "") + "---|"]
    for r in progression(rows):
        cells = [slot_text(r), str(r["req_level"]), r["name"], scored(r)]
        if has_harder:
            cells.append(fmt(r["harder"]))
        out.append("| " + " | ".join(cells + [f"{r['place']}: {source_text(r)}"]) + " |")
    return out


def render(cache, rows, places, source, harder_note=""):
    """The plan as Markdown."""
    has_harder = any(r["harder"] is not None for r in rows)
    summaries = place_summaries(rows, places, cache["level"])
    out = _intro(cache, rows, source, harder_note)
    out += encounter_upgrades(rows, cache["profiles"])
    out += _places_table(cache, summaries, has_harder)
    out += _place_sections(cache["profiles"], summaries, has_harder)
    out += _upgrade_order(rows, has_harder)
    return "\n".join(out + set_table(rows)) + "\n"


def summary(rows, report):
    """One line in place of the printed plan, for a caller that keeps only a step's last output lines."""
    return f"{len(rows)} items scored, {sum(map(listed, rows))} listed; plan written to {report}."


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inputs", type=Path, required=True, help="a single-dungeon fpl_export.py model JSON")
    ap.add_argument("--items", type=Path, required=True,
                    help="candidate list with a place per item (config/candidates/*.yaml)")
    ap.add_argument("--harder", type=float, nargs=2, metavar=("LEVELS", "HIT_SCALE"),
                    help="also score against enemies LEVELS higher whose hits are HIT_SCALE times as large, with "
                         "ability values from game formulas")
    ap.add_argument("--report", type=Path, help="write the plan here as well as printing it")
    ap.add_argument("--quiet", action="store_true", help="with --report, print one summary line instead of the plan")
    ap.add_argument("--sv", type=Path, help="override the export's SavedVariables path")
    ap.add_argument("--logs", nargs="+", help="override native log discovery")
    bis.history_argument(ap)
    ap.add_argument("--read-measurements", type=Path, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.quiet and not args.report:
        ap.error("--quiet needs --report")
    try:
        spec = yaml.safe_load(args.items.read_text(encoding="utf-8"))
        data = model_modes.load_inputs(args.inputs)
        consts = fpl_common.load_constants()
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        cands = candidate_items.records(spec)
        inputs = bis.gear_inputs(data, db, consts, args.history, read=args.read_measurements)
        cache = bis.build(data, db, consts, args.logs, extra_bags=cands, **inputs)
        harder, note = None, ""
        if args.harder:
            levels, scale = args.harder
            harder = bis.build(data, db, consts, args.logs, formulas=True, extra_bags=cands,
                               sessions=inputs["sessions"],
                               adjust_fight=stronger(levels, scale))
            note = (f"\"Harder enemies\" repeats the scoring with enemies {levels:g} levels higher whose hits are "
                    f"{scale:g} times as large, and with ability values from game formulas instead of the logs. "
                    "It omits block samples and stat corrections measured against the original enemies.")
        rows = plan_rows(cache, spec, cands, harder, worn_set_slots(data["items"]["equipped"]))
    except (ValueError, fpl_common.Stop, OSError) as exc:
        ap.exit(2, f"Cannot build the gear plan: {exc}\n")
    text = render(cache, rows, spec.get("places") or [], spec.get("source", args.items.stem), note)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    print(summary(rows, args.report) if args.quiet else text)
    for name, reason in cache["omitted"].items():
        print(f"No comparison available for {name}. {reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
