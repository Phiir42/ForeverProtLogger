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

from pipeline import boss_spells
from pipeline import enemy_observations
from pipeline.pull_bands import ABOVE, LEVEL_SCALE, band_of

CATALOG = Path(__file__).resolve().parents[1] / "config" / "dungeon_npcs.txt"
ZONES = {1176: "Zul'Farrak", 1337: "Uldaman", 1477: "Sunken Temple", 1583: "Blackrock Spire",
         1584: "Blackrock Depths", 2017: "Stratholme", 2057: "Scholomance", 2100: "Maraudon", 2557: "Dire Maul",
         16554: "Blackmaw Hold", 16620: "Alcaz Prison"}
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
# pull_bands.ABOVE) is within this many levels of the character. A judgement: one dungeon band either side.
PROJECT_RANGE = 4
# All projected dungeons in range together count as this share of the recorded pulls they were built from, at the
# same level. A judgement: simulated enemies rest on fallbacks for most creatures, so a recorded at-level run
# weighs more than a simulated one, and a dungeon in range still moves the advice before it is recorded.
PROJECTED_SHARE = 0.5
# Wowhead's health against the logs, used when the catalog and the kind profiles have no creature in common.
# Measured 14 December 2026: median of recorded over Wowhead health on 29 creatures (docs/parser-validation.md).
HP_RATIO = 1.30
# A recorded enemy with less than this share of an elite's health at its level is ordinary. Measured 14 December
# 2026 on the creatures the catalog classes: ordinary ones (Earthen Rocksmasher, Stonebreaker, Sculptor, Deadly Cleft
# Scorpid) have 0.23 to 0.41 of the elites' 6,951 at level 44, elites 0.89 or more.
NORMAL_SHARE = 0.6
# An ordinary creature's hit and health against an elite's at the same level, from the kind profiles of 14 December
# 2026: hit ratio 0.88 (median of the 3 ordinary kinds with 10 or more landed hits) against 1.37 (13 elite kinds),
# health 2,676 to 2,882 against 6,951 at level 42 to 45.
ORDINARY_HIT = 0.64
ORDINARY_HP = 0.40
# The share of a dungeon's pulled enemies that are ordinary, against the share of its listed non-boss creature kinds
# that are: Zul'Farrak 0.32 against 0.25, Uldaman 0.50 against 0.375 (14 December 2026). Two dungeons, so a
# judgement as much as a measurement.
KIND_TO_PULL = 1.3


def measurements(path, before):
    """Observed (NPC, level, maximum health) counts available before a held-out session, or all counts for live use."""
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        session, zone, npc, level, hp, count, *alternate = line.split("|")
        if before and session >= before:
            continue
        pairs = out.setdefault((int(zone), int(npc)), {})
        pair = int(alternate[0] if alternate else npc), int(level), int(hp)
        pairs[pair] = pairs.get(pair, 0) + int(count)
    return out


def load_catalog(path=CATALOG, *, before=None):
    """Use the most frequent measured level and health pair, else the midpoint of the Forever catalog range."""
    observed = measurements(Path(path).with_name("dungeon_observations.txt"), before)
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
        pairs = observed.get((int(zone), int(npc)))
        if pairs:
            creature = out[dungeon][-1]
            _, creature["level"], creature["measured_hp"] = max(pairs, key=pairs.get)
            creature["samples"] = [(*key, count) for key, count in pairs.items()]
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
    elites = [(sum(k["levels"]) / 2, k["hp"]) for npc, k in (kinds or {}).get("kinds", {}).items()
              if k.get("hp") and k.get("levels") and int(npc) in known and known[int(npc)]["elite"]
              and not known[int(npc)]["boss"]]
    elite = (median(x for x, _ in elites), median(y for _, y in elites)) if len(elites) >= 5 else None
    return dict(ratio=ratio, pairs=len(pairs), curve=curve, elite=elite)


def non_elite(enemy, fit):
    """Whether a recorded enemy is an ordinary (non-elite) creature: by the catalog when it lists the creature,
    otherwise by health under NORMAL_SHARE of an elite's at its level (fit["elite"] grown by the curve's slope)."""
    known = fit.get("classes", {}).get(enemy.get("id"))
    if known is not None:
        return not known
    if not enemy.get("hp") or not fit.get("elite") or not fit.get("curve"):
        return False
    level, hp = fit["elite"]
    return enemy["hp"] < NORMAL_SHARE * hp * math.exp(fit["curve"][1] * ((enemy.get("level") or level) - level))


def health(creature, kinds, fit, enemy=None, hp_scale=1.0):
    """Health of a creature at its catalog level, by the first source that has it: its recorded health (moved to the
    level by the curve's slope), Wowhead's
    times the measured ratio, or the recorded enemy it replaces grown by the level curve's slope. The curve itself is
    fit on outdoor enemies too and gives dungeon elites about two thirds of their health, so only its slope is used."""
    if creature.get("measured_hp"):
        return creature["measured_hp"]
    kind = (kinds or {}).get("kinds", {}).get(str(creature["id"]))
    if kind and kind.get("hp"):
        seen = sum(kind["levels"]) / 2 if kind.get("levels") else creature["level"]
        slope = fit["curve"][1] if fit["curve"] else 0.0
        return kind["hp"] * math.exp(slope * (creature["level"] - seen))
    if creature["hp"]:
        return creature["hp"] * fit["ratio"]
    if enemy and enemy.get("hp") and fit["curve"]:
        return hp_scale * enemy["hp"] * math.exp(fit["curve"][1] * (creature["level"]
            - (enemy.get("level") or creature["level"])))
    return None


def templates(sessions):
    """The recorded rows that are projected: every row with a level and an attacker band from the sessions within
    TEMPLATE_GAP of the highest median enemy level."""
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
            and row.get("profile") and band_of(row)]


def _scaled(pairs, factor):
    return [(t, amount * factor) for t, amount in pairs]


def measured_kind(kinds, npc):
    """Whether the enemy profiles hold enough landed swings of this creature to give its own hit."""
    profile = (kinds or {}).get("kinds", {}).get(str(npc))
    return bool(profile and profile["landed"] >= enemy_observations.MIN_LANDED)


def project_enemy(enemy, creature, kinds, fit, change=(1.0, 1.0), boss=False, hit=None):
    """The recorded enemy with the creature's level, health, hit size and spell damage. Your recorded hits stay and
    the rest of the group's grow by party_factor, so the enemy dies at its logged time if you deal what you dealt.
    `change` multiplies the recorded hit and the health taken from the recorded enemy when the creature is of the
    other class (ordinary for elite or the reverse). A boss with a profile in config/boss_spells.json casts its own
    spells over the recorded enemy's life (boss_spells.timeline) in place of the template's. `hit`, when given, is
    the creature's melee hit before armor in place of the one from its profile or the template."""
    level = creature["level"]
    hp = health(creature, kinds, fit, enemy, change[1])
    old_level = enemy.get("level") or level
    a, b = (kinds or {}).get("curve") or (0.0, 0.0)
    grow = math.exp(b * (level - old_level))          # pooled hit growth per level of the logs
    profile = (kinds or {}).get("kinds", {}).get(str(creature["id"]))
    if not measured_kind(kinds, creature["id"]):
        profile = None
    # An unseen creature keeps the recorded enemy's hit grown by level. The pooled curve would not do: it is fit on
    # outdoor enemies too, and the dungeon enemies of 5 to 13 December hit 1.3 times as hard as it gives.
    template_hit = enemy.get("raw") or (enemy.get("kind") or {}).get("hit")
    if hit is not None:
        pass  # given by the caller (a boss's classic melee ratio)
    elif profile:
        hit = enemy_observations.hit_at(kinds, creature["id"], level)
    elif template_hit:
        hit = template_hit * grow * change[0]
    else:
        hit = enemy_observations.hit_at(kinds, creature["id"], level)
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
               magic=_scaled(enemy.get("magic", ()), grow),
               other=_scaled(enemy.get("other", ()), grow), damage=enemy.get("damage", 0) * swing,
               peak=enemy.get("peak", 0) * swing, dual_wield=bool(profile and profile.get("dual_wield")),
               projected=True)
    if creature["id"] != enemy.get("id"):
        # A projected hit retains the template timing and scaled amount, not the original creature's ability.
        out["spells"] = {}
        if boss:
            own = boss_timeline(enemy, creature["id"], level, hit)
            if own:
                out["magic"], out["other"] = own
    if kinds:
        out["kind"] = dict(hit=hit, speed=profile["speed"] if profile else kinds["speed"],
                           swing_school=profile.get("swing_school", 1) if profile else 1,
                           uptime=profile["uptime"] if profile else kinds["uptime"])
    return out


def boss_timeline(enemy, npc, level, hit, resist=None):
    """(magic, other) for a boss's own spells over the recorded enemy's life, at times from the pull's start, or None
    when the boss has no profile or the enemy no recorded life. `resist` is boss_spells.timeline's."""
    life, first = enemy.get("life"), enemy.get("first") or 0.0
    if not life or not hit:
        return None
    own = boss_spells.timeline(npc, level, life, hit, _rng("boss spells", npc, first, life), resist=resist)
    if own is None:
        return None
    return tuple([(round(first + t, 3), amount) for t, amount in part] for part in own)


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


def bosses(creatures):
    """A dungeon's bosses: the flagged ones, and any named elite with over twice the median trash health, which is an
    event or wing boss in all but name. A judgement against Wowhead's flags, which miss Sunken Temple's troll
    minibosses and Baron Rivendare."""
    trash = [c for c in creatures if c["elite"] and not c["boss"]]
    typical_hp = median([c["hp"] for c in trash if c["hp"]] or [0])
    big = [c for c in trash if typical_hp and c["hp"] and c["hp"] > 2 * typical_hp]
    out = [c for c in creatures if c["boss"]] + big
    # Both Alcaz kills recorded Reveal Form on Blazeroar (255702), with no separate Zarla Ober (255707).
    if any(c["id"] == 255702 and c.get("samples") for c in out):
        out = [c for c in out if c["id"] != 255707]
    return out


def project(dungeon, creatures, rows, kinds, fit):
    """One projected session for a dungeon from the template rows. Elite trash becomes the dungeon's elite trash and
    ordinary enemies (adds, totems, critters) its ordinary creatures, each drawn at random with a seed fixed by
    dungeon, session and pull; each boss pull gets the dungeon's bosses in turn. Where the catalog lists no ordinary
    creature for the dungeon, an ordinary enemy keeps its own name, hit and health, moved to the dungeon's level."""
    boss_list = bosses(creatures)
    trash = [c for c in creatures if c["elite"] and not c["boss"] and c not in boss_list]
    if not trash:
        return None
    typical = median(c["level"] for c in trash)
    ordinary = [c for c in creatures if not c["elite"]]
    convert = mix(rows, ordinary, trash, fit)
    stay = {False: 0.0, True: 0.0}
    out, boss_turn, bosses_seen, trash_hits = [], 0, [], []
    for key, row in rows:
        rng = _rng(dungeon, key, row.get("index"), row.get("t0"))
        named = set(row["profile"].split(" + ")) if band_of(row) == "Single boss" else set()
        chance = convert.get(band_of(row), stay)
        boss = None
        if named and boss_list:
            boss = boss_list[boss_turn % len(boss_list)]
            boss_turn += 1
        def pick(e):
            if boss and e["name"] in named:
                return boss, (1.0, 1.0)
            low = non_elite(e, fit)
            if rng.random() < chance[low]:
                return (rng.choice(trash), (1 / ORDINARY_HIT, 1 / ORDINARY_HP)) if low else \
                    (rng.choice(ordinary), (ORDINARY_HIT, ORDINARY_HP))
            if not low:
                return rng.choice(trash), (1.0, 1.0)
            if ordinary:
                return rng.choice(ordinary), (1.0, 1.0)
            return dict(id=e["id"], name=e["name"], level=typical, elite=False, boss=False, hp=None), (1.0, 1.0)

        enemies = []
        for e in row["enemies"]:
            creature, change = pick(e)
            from_trash = creature in trash and change == (1.0, 1.0)
            samples = creature.get("samples")
            if samples:
                # Draw the level and health together. A level 48 Jailer never had the level 49 health.
                npc, level, hp, _ = rng.choices(samples, weights=[s[3] for s in samples])[0]
                creature = dict(creature, id=npc, level=level, measured_hp=hp)
            is_boss = bool(boss) and e["name"] in named
            enemies.append(project_enemy(e, creature, kinds, fit, change, boss=is_boss))
            if is_boss:
                bosses_seen.append((len(out), len(enemies) - 1, e, creature, change))
            elif from_trash and enemies[-1].get("kind"):
                trash_hits.append(enemies[-1]["kind"]["hit"])
        out.append(dict(row, zone=dungeon, profile=boss["name"] if boss else row["profile"], enemies=enemies,
                        template=key, projected=True))
    # A boss not met in the logs hits as hard as the dungeon's projected elite trash times its classic melee over the
    # trash's (boss_spells.melee_ratio): on the 65 recorded bosses that left a mean log error of 0.16 in the boss's
    # hit, against 0.34 for the recorded boss it replaces grown by level (docs/validation/2026-12-16.md, "Boss melee").
    trash_hit = median(trash_hits) if trash_hits else None
    for k, j, e, creature, change in bosses_seen:
        ratio = boss_spells.melee_ratio(creature["id"])
        if trash_hit and ratio and not measured_kind(kinds, creature["id"]):
            out[k]["enemies"][j] = project_enemy(e, creature, kinds, fit, change, boss=True, hit=trash_hit * ratio)
    for k, (key, row) in enumerate(rows):
        enemies = out[k]["enemies"]
        levels = [e["level"] for e in enemies] or [row["level"]]
        raws = [e["raw"] for e in enemies if e.get("raw")]
        grow = (median(raws) / row["raw"]) if raws and row.get("raw") else 1.0
        out[k].update(level=median(levels), raw=row["raw"] * grow if row.get("raw") else None,
                      other_hits=_scaled(row.get("other_hits", ()), grow), lf=None, threat=None)
    # Touch of the Grave's heal in a dungeon is set by its lowest enemy level (pull_rules.GRAVE_HEAL_EXPONENT). The
    # catalog leaves out creatures under level 40 and under 1,000 health, such as wards and totems.
    base = min(c["level"] for c in creatures)
    return dict(rows=out, projected=True, dungeon=dungeon, typical=typical, base=base, templates=len(rows))


def mix(rows, ordinary, trash, fit):
    """{band: {False: chance an elite becomes ordinary, True: chance an ordinary enemy becomes elite}}, so that the
    projected pulls have the dungeon's expected ordinary share: its listed share of ordinary kinds times KIND_TO_PULL,
    or the templates' own share when that is larger.
    Each band's odds of an ordinary enemy are multiplied by one common factor, so big packs keep more of the ordinary
    adds than small pulls, as in the logs (Uldaman 0.61 of enemies in 5+ pulls against 0.16 in 2-4, Zul'Farrak 0.36
    against 0.21). Without ordinary creatures in the catalog the recorded mix stays, since the list then says nothing
    about the dungeon's."""
    if not ordinary:
        return {}
    counts = {}
    for _, r in rows:
        band = rc_band(r)
        for e in r["enemies"]:
            if band == "Single boss" and e["name"] in r["profile"].split(" + "):
                continue
            n = counts.setdefault(band, [0, 0])
            n[0] += non_elite(e, fit)
            n[1] += 1
    total = sum(n for _, n in counts.values())
    if not total:
        return {}
    want = min(1.0, KIND_TO_PULL * len(ordinary) / (len(ordinary) + len(trash)))
    # The catalog lists only ordinary creatures with 1,000 health or more, so the listed share is a floor: a
    # dungeon whose listing falls short of the templates' own share keeps the templates' mix. Maraudon lists 2
    # ordinary kinds against 18 elite (target 0.13) and pulled 0.41 ordinary (docs/parser-validation.md,
    # "Maraudon against its projection").
    if want <= sum(low for low, _ in counts.values()) / total:
        return {}

    def shifted(p, k):
        return 1.0 if p >= 1 else k * p / (1 - p + k * p)

    def share(k):
        return sum(shifted(low / n, k) * n for low, n in counts.values()) / total

    # Bisection on log k; a band with no ordinary enemy cannot gain any by an odds factor, so the mix falls short
    # of `want` when every ordinary enemy is in such bands (it then converts nothing there).
    lo, hi = -12.0, 12.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if share(math.exp(mid)) < want else (lo, mid)
    k = math.exp((lo + hi) / 2)
    out = {}
    for band, (low, n) in counts.items():
        have, goal = low / n, shifted(low / n, k)
        if goal >= have:
            out[band] = {False: (goal - have) / (1 - have) if have < 1 else 0.0, True: 0.0}
        else:
            out[band] = {False: 0.0, True: (have - goal) / have}
    return out


def rc_band(row):
    return band_of(row)


def recorded_zones(sessions):
    return {r["zone"] for s in sessions.values() if not s.get("projected") for r in s["rows"] if r.get("zone")}


def projected_sessions(sessions, kinds, catalog=None):
    """{"projected <dungeon>": session} for every catalog dungeon without recorded pulls, each built from the
    template rows. Weights are set by projected_weights, through rotation_cumulative.weigh, by the character's level."""
    catalog = load_catalog() if catalog is None else catalog
    rows = templates(sessions)
    if not rows:
        return {}
    fit = dict(hp_fit(catalog, kinds), classes={c["id"]: c["elite"] for cs in catalog.values() for c in cs})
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
    weights = projected_weights(sessions, level)
    return [dict(dungeon=s["dungeon"], typical=s["typical"], pulls=len(s["rows"]),
                 weight=round(weights.get(key, 0.0), 4),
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


def projected_weights(sessions, level):
    """{session key: weight per pull} for the projected dungeons (upcoming_dungeons) that count at this level. A
    dungeon counts when the level it is run at, its median trash level plus ABOVE, is within PROJECT_RANGE of the
    character; its weight falls with that distance as a recorded session's does, and the dungeons in range share
    PROJECTED_SHARE between them."""
    near = {key: abs(s["typical"] + ABOVE - level) for key, s in sessions.items()
            if s.get("projected") and abs(s["typical"] + ABOVE - level) <= PROJECT_RANGE}
    return {key: PROJECTED_SHARE * math.exp(-gap / LEVEL_SCALE) / len(near) for key, gap in near.items()}
