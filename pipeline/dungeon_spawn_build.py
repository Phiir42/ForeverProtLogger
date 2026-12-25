"""Write config/dungeon_spawns.txt: how many times each creature of config/dungeon_npcs.txt is placed in its dungeon,
each dungeon's share of ordinary (non-elite) creatures, and each creature's classic melee hit, from the cmangos classic
world database, with the class (elite or ordinary) of every creature placed in a classic five-player dungeon.

upcoming_dungeons draws a projected pull's trash in proportion to these counts instead of picking every listed
creature equally, and sets the projected share of ordinary enemies from the dungeon's own placements. Forever keeps
the classic creatures and layout of these dungeons; on the recorded runs the placements give the pulled mix
(docs/parser-validation.md, "Spawn counts in projected dungeons"). It also gives an unmeasured creature a melee hit
from its classic damage (upcoming_dungeons.CLASSIC_HIT).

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
from pipeline.boss_spell_model import classic_melee, columns, sql_rows

# Map IDs of the classic dungeons in the catalog (Map.dbc). Alcaz Prison and Blackmaw Hold are Forever's own and have
# no classic placements; their projections keep the equal pick.
MAPS = {"Zul'Farrak": 209, "Uldaman": 70, "Sunken Temple": 109, "Blackrock Spire": 229, "Blackrock Depths": 230,
        "Stratholme": 329, "Scholomance": 289, "Maraudon": 349, "Dire Maul": 429}
# Every classic five-player dungeon (Map.dbc). The classes of their placed creatures tell upcoming_dungeons.non_elite
# which recorded enemies are ordinary in dungeons the catalog does not list (Scarlet Monastery, Razorfen Downs).
INSTANCE_MAPS = (33, 34, 36, 43, 47, 48, 70, 90, 109, 129, 189, 209, 229, 230, 289, 329, 349, 389, 429)
# creature_template.CreatureType of critters (rats, roaches), which no pull counts. Untyped creatures (10) stay: in
# Maraudon they include 134 elite placements (vines, lashers).
SKIPPED_TYPES = {"8"}
# The ordinary share counts creatures whose highest level reaches this far below the first quartile of the elites'
# lowest levels. A judgement that leaves out the low entrance and city creatures: with it the ordinary shares of 8
# of the 9 dungeons Chris ran came within 0.10 of the pulled ones (Razorfen Downs 0.11), 5 of them within 0.06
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
    keep = ("Entry", "Name", "MinLevel", "MaxLevel", "Rank", "CreatureType", "MinMeleeDmg", "MaxMeleeDmg",
            "DamageMultiplier", "MeleeBaseAttackTime", "HealthMultiplier")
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
    """{catalog id: placements} for one dungeon, by the creature's classic name (Forever renamed a few), with Forever
    IDs given their classic namesake's count."""
    by_name: dict[str, float] = defaultdict(float)
    for e, n in counts.items():
        if e in templates:
            by_name[templates[e]["Name"]] += n
    names = {c["id"]: templates[c["id"]]["Name"] if c["id"] in templates else c["name"] for c in creatures}
    namesakes = Counter(names.values())
    return {e: by_name.get(name, 0) / namesakes[name] for e, name in names.items()}


def measured_speed(template):
    """Whether a creature's classic swing time is a whole number of tenths of a second. The others (1,183 to 1,710 ms,
    40 of Sunken Temple's 51 catalog creatures among them) are generated entries: the 5 such creatures with 3 or more
    pulls in Chris's logs swung every 2.0 s and hit 0.16 to 0.89 times their classic damage, against 1.18 with a mean
    absolute log deviation of 0.06 for the 164 creatures with a damage multiplier (docs/parser-validation.md, "Classic
    melee damage")."""
    return int(float(template["MeleeBaseAttackTime"] or 0)) % 100 == 0


def classic_hits(creatures, counts, templates):
    """{catalog id: classic melee per 2.0 second swing} for one dungeon's creatures whose classic swing time is
    measured (measured_speed): by ID, else (a Forever ID of a classic creature) the median of the placed classic
    creatures of the same name."""
    by_name: dict[str, list[float]] = defaultdict(list)
    for e in counts:
        if e in templates and measured_speed(templates[e]):
            by_name[templates[e]["Name"]].append(classic_melee(templates[e]))
    out = {}
    for c in creatures:
        if c["id"] in templates:
            hits = [classic_melee(templates[c["id"]])] if measured_speed(templates[c["id"]]) else []
        else:
            hits = by_name.get(c["name"], [])
        hits = sorted(h for h in hits if h > 0)
        if hits:
            out[c["id"]] = hits[len(hits) // 2]
    return out


def health_multipliers(creatures, templates):
    """{catalog id: classic HealthMultiplier} for one dungeon's creatures that the classic data hold by ID
    (upcoming_dungeons.standard_health)."""
    found = {c["id"]: float(templates[c["id"]]["HealthMultiplier"]) for c in creatures if c["id"] in templates}
    return {npc: value for npc, value in found.items() if value > 0}


def lines(text, catalog):
    templates = creature_templates(text)
    where = placements(text)
    out = [
        "# Placements of the catalog's creatures (config/dungeon_npcs.txt) in the cmangos classic world database",
        "# (classic-db Full_DB z2815), written by pipeline/dungeon_spawn_build.py. Five kinds of line:",
        "# share|dungeon|ordinary share of the dungeon's placements at level",
        "# spawn|dungeon|creature id|name|placements (fractions where a placement picks one of several creatures)",
        "# melee|dungeon|creature id|classic melee damage per 2.0 second swing (creature_template)",
        "# health|dungeon|creature id|classic HealthMultiplier (creature_template), 3 for the standard elite",
        "# rank|creature id|1 for an elite, 0 for an ordinary creature placed in a classic five-player dungeon",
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
        for npc, hit in sorted(classic_hits(catalog[dungeon], counts, templates).items()):
            out.append(f"melee|{dungeon}|{npc}|{hit:.1f}")
        for npc, value in sorted(health_multipliers(catalog[dungeon], templates).items()):
            out.append(f"health|{dungeon}|{npc}|{value:g}")
    placed = {e for m in INSTANCE_MAPS for e in where.get(m, {}) if e in templates}
    out += [f"rank|{e}|{int(templates[e]['Rank'] != '0')}" for e in sorted(placed)]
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
