"""Write config/dungeon_spawns.txt: how many times each creature of config/dungeon_npcs.txt is placed in its dungeon,
and each dungeon's share of ordinary (non-elite) creatures, from the cmangos classic world database.

upcoming_dungeons draws a projected pull's trash in proportion to these counts instead of picking every listed
creature equally, and sets the projected share of ordinary enemies from the dungeon's own placements. Forever keeps
the classic creatures and layout of these dungeons; on the recorded runs the placements give the pulled mix
(docs/parser-validation.md, "Spawn counts in projected dungeons").

A placement with no fixed creature (creature.id 0) counts once, split over its random entries (creature_spawn_entry,
or the spawn group's entries by their chance). A creature the catalog lists under a Forever ID of its own, with no
classic placement, takes the count of the classic creature of the same name in that dungeon, split over every
catalog ID with that name (so a classic creature and its Forever copy share one count).

Run: python pipeline/dungeon_spawn_build.py --classic-db ClassicDB_1_12_1_z2815.sql
"""
import argparse
from collections import Counter, defaultdict
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import upcoming_dungeons as up
from pipeline.boss_spell_model import columns, sql_rows

# Map IDs of the classic dungeons in the catalog (Map.dbc). Alcaz Prison and Blackmaw Hold are Forever's own and have
# no classic placements; their projections keep the equal pick.
MAPS = {"Zul'Farrak": 209, "Uldaman": 70, "Sunken Temple": 109, "Blackrock Spire": 229, "Blackrock Depths": 230,
        "Stratholme": 329, "Scholomance": 289, "Maraudon": 349, "Dire Maul": 429}
# creature_template.CreatureType of critters (rats, roaches), which no pull counts. Untyped creatures (10) stay: in
# Maraudon they include 134 elite placements (vines, lashers).
SKIPPED_TYPES = {"8"}
# The ordinary share counts creatures whose highest level reaches this far below the first quartile of the elites'
# lowest levels. A judgement that leaves out the low entrance and city creatures: with it the elite shares of the
# 9 dungeons Chris ran near level came within 0.10 of the pulled ones, 6 of them within 0.06
# (docs/parser-validation.md, "Spawn counts in projected dungeons").
LEVEL_FLOOR = 3


def placements(text):
    """{map id: {creature entry: placements}} for every creature placement in the dump."""
    spawn_entry = defaultdict(list)
    for guid, entry in sql_rows(text, "creature_spawn_entry"):
        spawn_entry[int(guid)].append(int(entry))
    group_of = {int(r[1]): int(r[0]) for r in sql_rows(text, "spawn_group_spawn")}
    group_entries = defaultdict(list)
    for r in sql_rows(text, "spawn_group_entry"):
        group_entries[int(r[0])].append((int(r[1]), int(r[4])))
    out: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for r in sql_rows(text, "creature"):
        guid, entry, map_id = int(r[0]), int(r[1]), int(r[2])
        if entry:
            out[map_id][entry] += 1
        elif spawn_entry.get(guid):
            for e in spawn_entry[guid]:
                out[map_id][e] += 1 / len(spawn_entry[guid])
        elif guid in group_of and group_entries.get(group_of[guid]):
            entries = group_entries[group_of[guid]]
            total = sum(chance for _, chance in entries)
            for e, chance in entries:
                out[map_id][e] += chance / total if total else 1 / len(entries)
    return out


def creature_templates(text):
    cols = columns(text, "creature_template")
    keep = ("Entry", "Name", "MinLevel", "MaxLevel", "Rank", "CreatureType")
    idx = [cols.index(c) for c in keep]
    return {int(r[idx[0]]): dict(zip(keep, (r[i] for i in idx))) for r in sql_rows(text, "creature_template")}


def ordinary_share(counts, templates):
    """Share of ordinary creatures among a dungeon's placements at level (LEVEL_FLOOR), critters left out."""
    elite_lows = sorted(int(templates[e]["MinLevel"]) for e in counts if e in templates and templates[e]["Rank"] != "0")
    if not elite_lows:
        return None
    floor = elite_lows[len(elite_lows) // 4] - LEVEL_FLOOR
    kept = {e: n for e, n in counts.items() if e in templates and templates[e]["CreatureType"] not in SKIPPED_TYPES
            and int(templates[e]["MaxLevel"]) >= floor}
    total = sum(kept.values())
    return sum(n for e, n in kept.items() if templates[e]["Rank"] == "0") / total if total else None


def catalog_counts(creatures, counts, templates):
    """{catalog id: placements} for one dungeon, with Forever IDs given their classic namesake's count."""
    by_name: dict[str, float] = defaultdict(float)
    for e, n in counts.items():
        if e in templates:
            by_name[templates[e]["Name"]] += n
    namesakes = Counter(c["name"] for c in creatures)
    return {c["id"]: by_name.get(c["name"], 0) / namesakes[c["name"]] for c in creatures}


def lines(text, catalog):
    templates = creature_templates(text)
    where = placements(text)
    out = [
        "# Placements of the catalog's creatures (config/dungeon_npcs.txt) in the cmangos classic world database",
        "# (classic-db Full_DB z2815), written by pipeline/dungeon_spawn_build.py. Two kinds of line:",
        "# share|dungeon|ordinary share of the dungeon's placements at level",
        "# spawn|dungeon|creature id|name|placements (fractions where a placement picks one of several creatures)",
    ]
    for dungeon, map_id in sorted(MAPS.items()):
        counts = where.get(map_id)
        if not counts or dungeon not in catalog:
            continue
        share = ordinary_share(counts, templates)
        if share is not None:
            out.append(f"share|{dungeon}|{share:.3f}")
        for npc, n in sorted(catalog_counts(catalog[dungeon], counts, templates).items()):
            name = next(c["name"] for c in catalog[dungeon] if c["id"] == npc)
            out.append(f"spawn|{dungeon}|{npc}|{name}|{round(n, 2):g}")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description="Write config/dungeon_spawns.txt from the cmangos classic world database.")
    p.add_argument("--classic-db", required=True, help="cmangos classic-db Full_DB SQL dump, uncompressed")
    p.add_argument("--out", default=str(up.SPAWNS), help="file to write (default config/dungeon_spawns.txt)")
    args = p.parse_args(argv)
    text = Path(args.classic_db).read_text(encoding="utf-8", errors="replace")
    Path(args.out).write_text("\n".join(lines(text, up.load_catalog())) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
