"""The aura and Hammer of Justice place for each boss of the dungeons near your level, on the event simulator.

The single-boss band picks Retribution Aura or Devotion Aura for every boss (live_encounters.aura_check). A boss
whose own spells (config/boss_spells.json) are mostly of one magic school can be worth a resistance aura instead.
Each boss is played in place of the boss of every recorded single-boss pull near your level (the band's qualifying
pulls), the way upcoming_dungeons projects a boss pull: the pull keeps its length, its adds and when everything
happened, and the boss takes its own level, health, melee hit and spells. Every candidate aura plays the same pulls
with the same random draws and the band's order. The objective is aura_check's: survival cost first, then threat
net of mana, then damage. The band's pick is listed first and wins ties, so a boss gets its own aura only when that
aura is better by more than the band's tolerance.

A resistance aura cuts the boss's spells of its school by the classic average resistance (resist_mean): 0.75 x R /
(5 x the boss's level), with R your own resistance plus the aura's. The spells' measured mitigation in the logs
(boss_spells.mitigation) was taken without a resistance aura, so the aura's factor is the ratio of the two averages.
Forever's resistance formula is not yet checked against the logs (forever_prot_weights_model.resist_mean). The
aura's resistance on the rest of the party is left out, as aura_check leaves out Devotion's armor on them.

Hammer of Justice is placed per boss by live_encounters.justice_check on the same pulls. Boss stun immunity is not
modeled. On 16 December 2026 (level 52, 61 bosses) neither check moved any boss off the band's advice beyond
the tolerance in a way that held up (archive validation/2026-12-16.md, "Boss-specific auras and stuns"), so the PC
refresh does not run this and the addon has no per-boss table. Run it again at a new level:

    python pipeline/boss_auras.py --inputs <export> --sv <ForeverProtLogger.lua> --history <dungeon-history.json>
        --rotation <RotationData.lua> [--out report.md]
"""
import argparse
import re
from dataclasses import replace
from pathlib import Path
from statistics import median

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import boss_spells
from pipeline import enemy_lifetimes
from pipeline import live_encounters as le
from pipeline import rotation_cumulative as history
from pipeline import upcoming_dungeons as up

ps = le.ps
# 1.12 school masks of the resistance auras.
SCHOOLS = {"Fire": 4, "Nature": 8, "Frost": 16, "Shadow": 32, "Arcane": 64}
AURA = "{} Resistance Aura"
# Paired trials per template pull, a build time judgement equal to live_encounters.AURA_RUNS.
RUNS = le.AURA_RUNS
# A resistance aura is only tried on a boss when its school is at least this share of the boss's expected spell
# damage on you over the band's median pull. A judgement that skips simulations no aura could win: at level 52 the
# best Devotion gain on the boss band is a few percent of damage taken.
MIN_SHARE = 0.25


def resist_mean(r, attacker_level):
    """Average share of a spell resisted, classic's formula as in forever_prot_weights_model.resist_mean (a script,
    so not imported here): 0.75 x R / (5 x attacker level), at most 75%."""
    return min(0.75, 0.75 * max(0.0, r) / (5 * max(1, attacker_level)))


def resistance_auras(ch):
    """{school mask: (aura name, resistance)} of the resistance auras in your spellbook, read from their tooltips."""
    out = {}
    for name, school in SCHOOLS.items():
        spell = (ch.spells or {}).get(AURA.format(name)) or {}
        match = re.search(r"Gives (\d+) additional " + name + " resistance", spell.get("tooltip") or "", re.I)
        if match:
            out[school] = (AURA.format(name), int(match[1]))
    return out


def resist_factor(own, aura, level):
    """Damage share left by your resistance plus the aura's, over the share left by your resistance alone."""
    return (1 - resist_mean(own + aura, level)) / (1 - resist_mean(own, level))


def school_shares(npc, level, seconds, data=None):
    """{school mask: share of the boss's expected spell damage on you} over a pull of `seconds`, from its catalog
    spells. A raw melee hit of 1 is used: weapon specials are physical, so their size does not change the shares of
    the magic schools against each other, only against the physical school, which no aura resists."""
    data = boss_spells.load() if data is None else data
    boss = boss_spells.profile(npc, data)
    if not boss:
        return {}
    totals: dict[int, float] = {}
    for spell in boss["spells"]:
        if spell.get("event") == "proc" or spell["school"] == 1:
            continue
        n = (boss_spells.expected_casts(spell, seconds) * spell.get("chance", 1.0) * spell.get("tank", 1.0)
             * boss_spells.cast_rate(spell, data))
        for part in spell["parts"]:
            factor, avoid = boss_spells.mitigation(part, spell["school"], data)
            hits = max(1, round(part.get("hits", 1)))
            totals[spell["school"]] = (totals.get(spell["school"], 0.0)
                                       + n * hits * boss_spells.hit_amount(spell, part, level, 1.0, data)
                                       * factor * (1 - avoid))
    whole = sum(totals.values())
    return {k: v / whole for k, v in totals.items()} if whole > 0 else {}


def candidate_bosses(sessions, level, catalog):
    """[(dungeon, creature)] for the bosses with a spell profile in the dungeons whose level (median trash level plus
    pull_bands.ABOVE) is within upcoming_dungeons.PROJECT_RANGE of yours, recorded or not."""
    out = []
    for dungeon, creatures in sorted(catalog.items()):
        trash = [c["level"] for c in creatures if c["elite"] and not c["boss"]]
        if not trash or abs(median(trash) + up.ABOVE - level) > up.PROJECT_RANGE:
            continue
        for creature in up.bosses(creatures):
            if boss_spells.profile(creature["id"]):
                out.append((dungeon, creature))
    return out


def trash_hits(sessions, fit):
    """{dungeon: median melee hit before armor of its elite non-boss enemies}, recorded or projected."""
    hits: dict[str | None, list[float]] = {}
    for session in sessions.values():
        for row in session["rows"]:
            named = set((row.get("profile") or "").split(" + "))
            for e in row["enemies"]:
                hit = (e.get("kind") or {}).get("hit")
                if hit and e["name"] not in named and fit["classes"].get(e.get("id")):
                    hits.setdefault(row.get("zone"), []).append(hit)
    return {zone: median(v) for zone, v in hits.items()}


def boss_rows(templates, dungeon, creature, kinds, fit, hits, resist=None):
    """The template pulls with the boss in place of each one's recorded boss (upcoming_dungeons.project_enemy), its
    spells cut by `resist` (boss_spells.timeline)."""
    ratio = boss_spells.melee_ratio(creature["id"])
    hit = None
    if not up.measured_kind(kinds, creature["id"]) and ratio and hits.get(dungeon):
        hit = hits[dungeon] * ratio
    out = []
    for weight, row in templates:
        named = set(row["profile"].split(" + "))
        enemies, replaced = [], False
        for e in row["enemies"]:
            if replaced or e["name"] not in named:
                enemies.append(e)
                continue
            boss = up.project_enemy(e, creature, kinds, fit, boss=True, hit=hit)
            # A boss met in the logs keeps its recorded spells when it replaces itself; play its catalog spells so
            # the resistance factor applies to the same hits.
            raw = hit or (boss.get("kind") or {}).get("hit")
            own = up.boss_timeline(e, creature["id"], creature["level"], raw, resist)
            if own:
                boss["magic"], boss["other"] = own
            enemies.append(boss)
            replaced = True
        if replaced:
            out.append((weight, dict(row, enemies=enemies, profile=creature["name"])))
    return out


def cases(rows, summary, fight, base):
    return [(w, le.healed(enemy_lifetimes.dynamic_case(base, fight, history.pull_shape(dict(r, roster=r["enemies"]),
                                                                                    summary["start"]))))
            for w, r in rows]


def check(ch, sessions, key, mana_value, band_pick, kinds=None, catalog=None, seed=9_000_000):
    """{npc: result} for every candidate boss: the rows of each aura played and the pick. `key` is the boss band's
    (order, reserve) and `band_pick` its aura (live_encounters.aura_check). Empty when the band has no qualifying
    pulls or you know no resistance aura."""
    resist = resistance_auras(ch)
    armor = le.devotion_armor(ch)
    if not resist or not armor:
        return {}
    level = ch.char["LEVEL"]
    weighted = history.weigh(sessions, level)
    finite = le.finite_setup(ch, weighted, le.BOSS_BAND)
    if finite is None:
        return {}
    summary, fight, base = finite
    worn = le.worn_devotion(ch, base)
    if worn is None:
        return {}
    templates = _templates(weighted)
    if not templates:
        return {}
    catalog = up.load_catalog() if catalog is None else catalog
    fit = dict(up.hp_fit(catalog, kinds), classes={c["id"]: c["elite"] for cs in catalog.values() for c in cs})
    hits = trash_hits(sessions, fit)
    seconds = median(r["seconds"] for _, r in templates)
    own = {school: ch.char.get("RES_" + name.upper()) or 0 for name, school in SCHOOLS.items()}
    other = le.DEVOTION if band_pick == le.RETRIBUTION else le.RETRIBUTION
    out = {}
    for dungeon, creature in candidate_bosses(sessions, level, catalog):
        shares = school_shares(creature["id"], creature["level"], seconds)
        tried = [(s, resist[s]) for s, share in sorted(shares.items(), key=lambda kv: -kv[1])
                 if s in resist and share >= MIN_SHARE]
        if not tried:
            continue
        plain = cases(boss_rows(templates, dungeon, creature, kinds, fit, hits), summary, fight, base)
        if not plain:
            continue
        variants = {le.RETRIBUTION: _with_aura(plain, worn, 0, True),
                    le.DEVOTION: _with_aura(plain, worn, armor, False)}
        names = [band_pick, other]
        for school, (name, points) in tried:
            factor = resist_factor(own[school], points, creature["level"])
            rows = boss_rows(templates, dungeon, creature, kinds, fit, hits, {school: factor})
            variants[name] = _with_aura(cases(rows, summary, fight, base), worn, 0, False)
            names.append(name)
        rows = [le.measure(variants[n], key, mana_value, RUNS, seed) for n in names]
        out[creature["id"]] = dict(name=creature["name"], dungeon=dungeon, level=creature["level"],
                                   shares={str(k): round(v, 3) for k, v in shares.items()}, auras=names,
                                   rows=rows, pick=names[rows.index(pick(rows))], pulls=len(plain))
    return out


def _with_aura(cases, worn, armor, ret):
    """The cases with your running Devotion Aura's armor (worn) taken off, then `armor` added and Retribution Aura on
    or off: live_encounters.aura_check's sheets."""
    return [(w, (replace(sheet, values=dict(sheet.values, RET=ret),
                         char=dict(sheet.char, ARMOR=sheet.char["ARMOR"] - worn + armor)), enc, start))
            for w, (sheet, enc, start) in cases]


def pick(rows):
    """aura_check's rule: the rows tied on survival (safe_rows), then on net threat within TOLERANCE, then the
    first row within TOLERANCE of the most damage. rows[0] is the band's pick, which wins ties."""
    safe = le.safe_rows(rows)
    top = max(r["value"] for r in safe)
    tied = [r for r in safe if r["value"] >= top - abs(top) * le.TOLERANCE]
    most = max(r["dps"] for r in tied)
    return next(r for r in tied if r["dps"] >= most * (1 - le.TOLERANCE))


def justice(ch, sessions, key, mana_value, kinds=None, catalog=None, seed=7_000_000):
    """{npc: live_encounters.justice_check result} for every candidate boss, played as in check()."""
    spell = le.justice_spell(ch)
    if spell is None:
        return {}
    level = ch.char["LEVEL"]
    weighted = history.weigh(sessions, level)
    finite = le.finite_setup(ch, weighted, le.BOSS_BAND)
    templates = finite and _templates(weighted)
    if not templates:
        return {}
    summary, fight, base = finite
    catalog = up.load_catalog() if catalog is None else catalog
    fit = dict(up.hp_fit(catalog, kinds), classes={c["id"]: c["elite"] for cs in catalog.values() for c in cs})
    hits = trash_hits(sessions, fit)
    out = {}
    for dungeon, creature in candidate_bosses(sessions, level, catalog):
        played = cases(boss_rows(templates, dungeon, creature, kinds, fit, hits), summary, fight, base)
        if played:
            out[creature["id"]] = dict(le.justice_check(played, key, mana_value, seed, spell), name=creature["name"],
                                       dungeon=dungeon, level=creature["level"])
    return out


def _templates(weighted):
    return history.near_levels([
        (w, p) for w, p in weighted if history.band_of(p) == le.BOSS_BAND and not p.get("projected")
        and enemy_lifetimes.complete(p) and enemy_lifetimes.reproducible(p)])


def report(auras, stuns, band_pick):
    lines = ["# Boss-specific auras and stuns", "",
             f"Band aura: {band_pick}. Survival cost (healer pools per pull), share of runs where you died, and threat "
             "per second, for each aura; the pick follows live_encounters.aura_check.", "",
             "| Boss | Dungeon | Level | Spell schools | Aura: cost / died / threat | Pick | Stun place |",
             "|---|---|---:|---|---|---|---|"]
    for npc in sorted(set(auras) | set(stuns), key=lambda n: ((auras.get(n) or stuns[n])["dungeon"],
                                                              (auras.get(n) or stuns[n])["level"])):
        a, s = auras.get(npc), stuns.get(npc)
        head = a or s
        cells = "; ".join(f"{name.split()[0]} {r['survival']:.3f} / {r['died']:.2f} / {r['threat']:.0f}"
                          for name, r in zip(a["auras"], a["rows"])) if a else ""
        shares = ", ".join(f"{SCHOOL_NAMES.get(int(k), k)} {v:.0%}" for k, v in (a or {}).get("shares", {}).items())
        lines.append(f"| {head['name']} | {head['dungeon']} | {head['level']} | {shares} | {cells} | "
                     f"{a['pick'] if a else ''} | {(s or {}).get('place') or 'none'} |")
    return "\n".join(lines) + "\n"


SCHOOL_NAMES = {2: "Holy", **{v: k for k, v in SCHOOLS.items()}}


def main():
    from pipeline import enemy_observations
    from pipeline import fpl_common
    from pipeline import fpl_sv
    from model import model_modes
    from pipeline import lua_data
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--sv", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--rotation", type=Path, required=True, help="The installed RotationData.lua")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    consts = fpl_common.load_constants()
    guid = consts["character"]["guid"]
    ch = le.rt.Character(model_modes.load_inputs(args.inputs), fpl_sv.load_sv(args.sv), consts)
    sessions = history.planning_sessions(args.history, guid)
    kinds = enemy_observations.load_kinds(args.history.with_name("enemy-kinds.json"), guid)
    key = le.installed_orders(args.rotation).get(le.BOSS_BAND)
    if not key:
        parser.exit(2, "The rotation table has no single-boss order.\n")
    profiles = lua_data.read_table(args.rotation, "FPLRotationData").get("profiles") or []
    band_pick = next((p.get("aura") for p in profiles if p.get("label") == le.BOSS_BAND), None) or le.RETRIBUTION
    text = report(check(ch, sessions, key, 0.0, band_pick, kinds), justice(ch, sessions, key, 0.0, kinds), band_pick)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
