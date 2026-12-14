"""Simulated pulls for dungeons the character has not recorded, so the gear scores and ability orders also fit the
dungeons of the next levels (rotation_cumulative.planning_sessions).

Each projected pull is a recorded pull from the highest-level recorded dungeons with every enemy replaced by a
creature of the projected dungeon (config/dungeon_npcs.txt, from Wowhead's WoW Forever zone pages). The pull keeps
its length, its number of enemies, when each enemy arrived and turned to you, which side it stood on and when it
swung. Each enemy takes the creature's level, health, hit size before armor and spell damage. Your recorded hits
stay as they were and the rest of the group's hits grow with the enemy's health, so each enemy dies when it did in
the log if you deal what you dealt there (party_factor). That assumes the group's damage grows with the health of
the enemies it meets at level, a judgement: held out, the projected pull lengths of Uldaman and Zul'Farrak came
within 25% of the recorded ones by attacker band (docs/parser-validation.md, "Projected dungeons").

Hit size, speed and swing rate come from the creature's kind profile when the logs have one with enough landed hits.
Otherwise the replaced enemy's hit grows by the logs' 4.6% per level, and speed and swing rate are the pooled ones.
Health is described in health().
"""
import hashlib
import math
import random
from pathlib import Path
from statistics import median

import _paths  # noqa: F401
import enemy_profiles

CATALOG = Path(__file__).resolve().parents[1] / "config" / "dungeon_npcs.txt"
ZONES = {1176: "Zul'Farrak", 1337: "Uldaman", 1477: "Sunken Temple", 1583: "Blackrock Spire",
         1584: "Blackrock Depths", 2017: "Stratholme", 2057: "Scholomance", 2100: "Maraudon", 2557: "Dire Maul",
         16554: "Blackmaw Hold"}
# Bosses Wowhead's listing does not flag (all of Scholomance's, and the last boss of two others). From the dungeon
# journal of the original game.
BOSS_NAMES = frozenset({
    "Darkmaster Gandling", "Vectus", "Marduk Blackpool", "Lady Illucia Barov", "Jandice Barov", "Lord Alexei Barov",
    "Instructor Malicia", "Kirtonos the Herald", "The Ravenian", "Ras Frostwhisper", "Lorekeeper Polkelt",
    "Doctor Theolen Krastinov", "Rattlegore", "Baron Rivendare", "Atal'alarion", "Gyth"})
# Recorded sessions whose median enemy level is within this many levels of the highest one supply the pulls that
# are projected. A judgement: it keeps the 5 to 13 December runs (Uldaman, Krol'dok Stronghold, Zul'Farrak, median
# enemy 41 to 45), which were played at level, and leaves out the low dungeons replayed for loot.
TEMPLATE_GAP = 4
# A projected dungeon counts when the level the character would run it at (its median trash level plus
# rotation_cumulative.ABOVE) is within this many levels of the character. A judgement: one dungeon band either side.
PROJECT_RANGE = 4
# All projected dungeons in range together count as this share of the recorded pulls they were built from, at the
# same level. A judgement: simulated enemies rest on fallbacks for most creatures, so a recorded at-level run
# weighs more than a simulated one, and a dungeon in range still moves the advice before it is recorded.
PROJECTED_SHARE = 0.5
# Wowhead's health against the logs, used when the catalog and the kind profiles have no creature in common.
# Measured 14 December 2026: median of recorded over Wowhead health on 29 creatures (docs/parser-validation.md).
HP_RATIO = 1.30


def load_catalog(path=CATALOG):
    """{dungeon: [creature]} with id, name, level (middle of Wowhead's range), boss and Wowhead health."""
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or line.startswith("zone|"):
            continue
        zone, npc, name, low, high, cls, boss, hp = line.split("|")
        dungeon = ZONES.get(int(zone))
        if dungeon is None:
            continue
        out.setdefault(dungeon, []).append(dict(
            id=int(npc), name=name, level=round((int(low) + int(high)) / 2), elite=int(cls) >= 1,
            boss=boss == "1" or name in BOSS_NAMES, hp=int(hp) if hp else None))
    return out


def hp_fit(catalog, kinds):
    """How to price a creature's health: the median ratio of recorded to Wowhead health, and the growth of recorded
    health per level (log health = a + b x level over the non-boss kinds of level 30 and up)."""
    known = {c["id"]: c for creatures in catalog.values() for c in creatures}
    pairs = [(kind["hp"], known[int(npc)]["hp"]) for npc, kind in (kinds or {}).get("kinds", {}).items()
             if kind.get("hp") and int(npc) in known and known[int(npc)]["hp"]]
    ratio = median(a / b for a, b in pairs) if len(pairs) >= 5 else HP_RATIO
    points = [(sum(k["levels"]) / 2, math.log(k["hp"])) for npc, k in (kinds or {}).get("kinds", {}).items()
              if k.get("hp") and k.get("levels") and k["levels"][0] >= 30
              and not (int(npc) in known and known[int(npc)]["boss"])]
    curve = None
    if len(points) >= 10:
        mx = sum(x for x, _ in points) / len(points)
        my = sum(y for _, y in points) / len(points)
        sxx = sum((x - mx) ** 2 for x, _ in points)
        b = sum((x - mx) * (y - my) for x, y in points) / sxx if sxx else 0.0
        curve = (my - b * mx, b)
    return dict(ratio=ratio, pairs=len(pairs), curve=curve)


def health(creature, kinds, fit, enemy=None):
    """Health of a creature at its catalog level, by the first source that has it: its recorded health, Wowhead's
    times the measured ratio, or the recorded enemy it replaces grown by the level curve's slope. The curve itself is
    fit on outdoor enemies too and gives dungeon elites about two thirds of their health, so only its slope is used."""
    kind = (kinds or {}).get("kinds", {}).get(str(creature["id"]))
    if kind and kind.get("hp"):
        return kind["hp"]
    if creature["hp"]:
        return creature["hp"] * fit["ratio"]
    if enemy and enemy.get("hp") and fit["curve"]:
        return enemy["hp"] * math.exp(fit["curve"][1] * (creature["level"] - (enemy.get("level") or creature["level"])))
    return None


def templates(sessions):
    """The recorded rows that are projected: every row with a level and an attacker band from the sessions within
    TEMPLATE_GAP of the highest median enemy level."""
    import rotation_cumulative as history
    typical = {}
    for key, session in sessions.items():
        levels = [r["level"] for r in session["rows"] if r.get("level")]
        if levels and not session.get("projected"):
            typical[key] = median(levels)
    if not typical:
        return []
    top = max(typical.values())
    return [(key, row) for key in sorted(typical) if typical[key] >= top - TEMPLATE_GAP
            for row in sessions[key]["rows"] if row.get("level") and (row.get("seconds") or 0) > 0
            and row.get("profile") and history.band_of(row)]


def _scaled(pairs, factor):
    return [(t, amount * factor) for t, amount in pairs]


def project_enemy(enemy, creature, kinds, fit):
    """The recorded enemy with the creature's level, health, hit size and spell damage. Your recorded hits stay and
    the rest of the group's grow by party_factor, so the enemy dies at its logged time if you deal what you dealt."""
    level = creature["level"]
    hp = health(creature, kinds, fit, enemy)
    old_level = enemy.get("level") or level
    a, b = (kinds or {}).get("curve") or (0.0, 0.0)
    grow = math.exp(b * (level - old_level))          # pooled hit growth per level of the logs
    profile = (kinds or {}).get("kinds", {}).get(str(creature["id"]))
    if not (profile and profile["landed"] >= enemy_profiles.MIN_LANDED):
        profile = None
    # An unseen creature keeps the recorded enemy's hit grown by level. The pooled curve would not do: it is fit on
    # outdoor enemies too, and the dungeon enemies of 5 to 13 December hit 1.3 times as hard as it gives.
    template_hit = enemy.get("raw") or (enemy.get("kind") or {}).get("hit")
    if profile:
        hit = enemy_profiles.hit_at(kinds, creature["id"], level)
    elif template_hit:
        hit = template_hit * grow
    else:
        hit = enemy_profiles.hit_at(kinds, creature["id"], level)
    swing = hit / enemy["raw"] if hit and enemy.get("raw") else grow
    if enemy.get("hp") and hp:
        factor = hp / enemy["hp"]
    elif fit["curve"]:
        factor = math.exp(fit["curve"][1] * (level - old_level))
    else:
        factor = 1.0
    events = list(enemy.get("health_events", ()))
    party = party_factor(events, enemy, factor, enemy.get("heals", ()))
    if party is None:
        # The log has only your hits on it, so nothing says how the group would share a larger health pool. It keeps
        # its recorded health, a judgement that holds its kill time to the log's instead of leaving you to finish it.
        factor = 1.0
    heals = [(t, amount * factor, src) for t, amount, src in enemy.get("heals", ())]
    out = dict(enemy, id=creature["id"], name=creature["name"], level=level, armor=None,
               hp=enemy["hp"] * factor if enemy.get("hp") else None,
               health_events=[(t, mine, amount * (1.0 if mine and party else party or factor),
                               over if over < 0 or (mine and party) else over * (party or factor))
                              for t, mine, amount, over in events],
               heals=heals, corrections=[(i, gap * factor) for i, gap in enemy.get("corrections", ())],
               raw=enemy["raw"] * swing if enemy.get("raw") else None,
               swing_bases=[base * swing if base else base for base in enemy.get("swing_bases", ())],
               other=_scaled(enemy.get("other", ()), grow), damage=enemy.get("damage", 0) * swing,
               peak=enemy.get("peak", 0) * swing, dual_wield=bool(profile and profile.get("dual_wield")),
               projected=True)
    if kinds:
        out["kind"] = dict(hit=hit, speed=profile["speed"] if profile else kinds["speed"],
                           uptime=profile["uptime"] if profile else kinds["uptime"])
    return out


def party_factor(events, enemy, factor, heals):
    """What the rest of the group's hits on an enemy are multiplied by so that its health, scaled by `factor`, still
    runs out when it did in the log while your hits stay as recorded: the simulator deals your damage itself, and
    the party's damage is the part that grows with the dungeon. None when the party dealt none of the damage; the
    enemy then keeps its recorded health (project_enemy)."""
    if not events or not enemy.get("hp"):
        return None
    kill = events[-1]
    others = sum(a for _, mine, a, _ in events if not mine) - (max(0, kill[3]) if not kill[1] else 0)
    if others <= 0:
        return None
    added = (enemy["hp"] + sum(h[1] for h in heals)) * (factor - 1)
    return max(0.0, (others + added) / others)


def _rng(*parts):
    return random.Random(int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16], 16))


def project(dungeon, creatures, rows, kinds, fit):
    """One projected session for a dungeon from the template rows. Trash enemies become the dungeon's elite trash,
    drawn at random with a seed fixed by dungeon, session and pull; each boss pull gets the dungeon's bosses in
    turn, and its other enemies become trash."""
    import rotation_cumulative as history
    trash = [c for c in creatures if c["elite"] and not c["boss"]]
    # A named creature with over twice the median trash health is an event or wing boss in all but name; it joins
    # the bosses. A judgement against Wowhead's flags, which miss Sunken Temple's troll minibosses and Baron Rivendare.
    typical_hp = median([c["hp"] for c in trash if c["hp"]] or [0])
    big = [c for c in trash if typical_hp and c["hp"] and c["hp"] > 2 * typical_hp]
    trash = [c for c in trash if c not in big]
    bosses = [c for c in creatures if c["boss"]] + big
    if not trash:
        return None
    out, boss_turn = [], 0
    for key, row in rows:
        rng = _rng(dungeon, key, row.get("index"), row.get("t0"))
        named = set(row["profile"].split(" + ")) if history.band_of(row) == "Single boss" else set()
        boss = None
        if named and bosses:
            boss = bosses[boss_turn % len(bosses)]
            boss_turn += 1
        enemies = [project_enemy(e, boss if boss and e["name"] in named else rng.choice(trash), kinds, fit)
                   for e in row["enemies"]]
        levels = [e["level"] for e in enemies] or [row["level"]]
        raws = [e["raw"] for e in enemies if e.get("raw")]
        grow = (median(raws) / row["raw"]) if raws and row.get("raw") else 1.0
        out.append(dict(row, zone=dungeon, level=median(levels), raw=row["raw"] * grow if row.get("raw") else None,
                        other_hits=_scaled(row.get("other_hits", ()), grow), lf=None, threat=None,
                        profile=boss["name"] if boss else row["profile"], enemies=enemies, template=key,
                        projected=True))
    typical = median(c["level"] for c in trash)
    # Touch of the Grave's heal in a dungeon is set by its lowest enemy level (pull_rules.GRAVE_HEAL_EXPONENT). The
    # catalog holds elites only, so this is the lowest elite.
    base = min(c["level"] for c in creatures if c["elite"])
    return dict(rows=out, projected=True, dungeon=dungeon, typical=typical, base=base, templates=len(rows))


def recorded_zones(sessions):
    return {r["zone"] for s in sessions.values() if not s.get("projected") for r in s["rows"] if r.get("zone")}


def projected_sessions(sessions, kinds, catalog=None):
    """{"projected <dungeon>": session} for every catalog dungeon without recorded pulls, each built from the
    template rows. Weights are set in rotation_cumulative.weigh by the character's level."""
    catalog = load_catalog() if catalog is None else catalog
    rows = templates(sessions)
    if not rows:
        return {}
    fit = hp_fit(catalog, kinds)
    seen = recorded_zones(sessions)
    out = {}
    for dungeon, creatures in sorted(catalog.items()):
        if dungeon in seen:
            continue
        session = project(dungeon, creatures, rows, kinds, fit)
        if session:
            session["health_fit"] = dict(ratio=round(fit["ratio"], 3), pairs=fit["pairs"])
            out[f"projected {dungeon}"] = session
    return out


def summary(sessions, level):
    """The projected dungeons and the weight each pull of theirs has at this level (0 when out of range)."""
    import rotation_cumulative as history
    weights = history.projected_weights(sessions, level)
    return [dict(dungeon=s["dungeon"], typical=s["typical"], pulls=len(s["rows"]), weight=round(weights.get(key, 0.0), 4),
                 health=s.get("health_fit"))
            for key, s in sorted(sessions.items(), key=lambda kv: kv[1].get("typical", 0)) if s.get("projected")]


def lines(projected):
    """Markdown lines for the rotation and gear reports."""
    if not projected:
        return []
    out = ["### Projected dungeons", "",
           "Pulls of dungeons you have not recorded, built from your recorded pulls at level with each enemy replaced "
           "by one of the dungeon's creatures (pipeline/upcoming_dungeons.py). The weight is per pull; a recorded "
           "pull at your level weighs 1.", "",
           "| Dungeon | Median trash level | Pulls | Weight per pull |", "|---|---:|---:|---:|"]
    for p in projected:
        out.append(f"| {p['dungeon']} | {p['typical']:g} | {p['pulls']} | "
                   + (f"{p['weight']:.3f} |" if p["weight"] else "out of range |"))
    fit = projected[0].get("health")
    if fit:
        out += ["", f"Health: a creature's recorded health, else Wowhead's times {fit['ratio']:.2f} (recorded over "
                f"Wowhead on {fit['pairs']} creatures), else the replaced enemy's grown by level."]
    return out + [""]
