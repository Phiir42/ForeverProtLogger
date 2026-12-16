"""Writes config/boss_spells.json, the spell profiles of every dungeon boss in config/dungeon_npcs.txt and every boss
in the dungeon history (pipeline/boss_spells.py uses it).

Reads the creature spell scan (boss_spell_scan.py), creature levels (inputs/auto/enemy-scan.json), the dungeon
history (inputs/auto/dungeon-history.json), the cmangos classic world database (creature_template,
creature_ai_scripts, creature_spell_list, creature_template_spells) and the 1.12 spell table from mangos-classic.

Spell lists and timers come from cmangos. Forever keeps the classic creatures of these dungeons, and on the 31 bosses
whose Wowhead WoW Forever pages were read the spell lists agree (docs/parser-validation.md, "Boss spells"). The logs
replace the timers and amounts wherever the boss cast the spell on you, and add the spells of Forever's own bosses.
"""
import argparse
import json
import math
import random
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import _paths  # noqa: F401
import boss_spells as bs
import upcoming_dungeons

# EventAI event types (creature_ai_scripts event_type): 0 a timer in combat, 2 a health threshold, 4 on aggro, 9 while
# the victim is within a range, 11 on spawn (proc auras such as Puncture and Thrash).
TIMER, HEALTH, AGGRO, RANGE, SPAWN = 0, 2, 4, 9, 11
CAST = 11  # EventAI action type: cast a spell
# The chance an EventAI cast target is the tank: 1 the victim; 0 the caster itself and 17 an area-spell target
# (their area spells hit the tank); 4 and 16 a random player (GROUP); 2, 3 and 5 other players than the victim.
EVENT_TANK = {1: 1.0, 0: 1.0, 17: 1.0, 4: 1 / bs.GROUP, 16: 1 / bs.GROUP, 2: 0.0, 3: 0.0, 5: 0.0}
# creature_spell_list TargetId (creature_spell_targeting): 1 the current target, 0 none (area spells), 2 self,
# 100 a random player, 101 and 108 non-tank players, 103 and 104 area spells.
LIST_TANK = {1: 1.0, 0: 1.0, 2: 1.0, 7: 1.0, 100: 1 / bs.GROUP, 101: 0.0, 108: 0.0, 103: 1.0, 104: 1.0}
# A per-spell adjustment is kept when a spell's measured damage differs from the scale by more than this factor
# (Thunderclap and Flame Buffet deal about 0.55 of it). A judgement near the spread of the main cluster.
ADJUST_BAND = 1.25
SCHOOL_BITS = {i: 1 << i for i in range(7)}


def sql_rows(text, table):
    """Rows of every INSERT INTO table in a mysqldump, as lists of strings."""
    out = []
    for m in re.finditer(r"INSERT INTO `%s` VALUES (.*?);\n" % table, text, re.S):
        body, i, n = m.group(1), 0, len(m.group(1))
        while i < n:
            if body[i] != "(":
                i += 1
                continue
            j, fields, cur, quoted = i + 1, [], [], False
            while True:
                c = body[j]
                if quoted:
                    if c == "\\":
                        cur.append(body[j + 1])
                        j += 2
                        continue
                    if c == "'":
                        quoted = False
                    else:
                        cur.append(c)
                elif c == "'":
                    quoted = True
                elif c in ",)":
                    fields.append("".join(cur))
                    cur = []
                    if c == ")":
                        break
                else:
                    cur.append(c)
                j += 1
            out.append(fields)
            i = j + 1
    return out


def columns(text, table):
    body = re.search(r"CREATE TABLE `%s` \((.*?)\) ENGINE" % table, text, re.S).group(1)
    return re.findall(r"^\s+`(\w+)`", body, re.M)


def spell_table(path):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    cols = columns(text, "spell_template")
    return {int(r[0]): dict(zip(cols, r)) for r in sql_rows(text, "spell_template")}


def effects(row):
    for k in (1, 2, 3):
        yield dict(effect=int(row[f"Effect{k}"]), base=int(row[f"EffectBasePoints{k}"]),
                   die=int(row[f"EffectDieSides{k}"]), per_level=float(row[f"EffectRealPointsPerLevel{k}"]),
                   aura=int(row[f"EffectApplyAuraName{k}"]), amplitude=int(row[f"EffectAmplitude{k}"]),
                   targets={int(row[f"EffectImplicitTargetA{k}"]), int(row[f"EffectImplicitTargetB{k}"])},
                   trigger=int(row[f"EffectTriggerSpell{k}"]))


def average(e):
    # A 1.12 effect rolls base + 1 to base + die sides.
    return e["base"] + (e["die"] + 1) / 2 if e["die"] else e["base"] + 1


def parts(spells, sid, depth=0):
    """(damage parts, hits an area around the caster or in front of it) of a spell, following triggered spells."""
    row = spells.get(sid)
    if not row or depth > 2:
        return [], False
    level, cap = int(row["SpellLevel"]), int(row["MaxLevel"])
    out, area = [], False
    for e in effects(row):
        common = dict(level=level, cap=cap, per_level=e["per_level"])
        area |= bool(e["targets"] & bs.AREA_TARGETS)
        if e["effect"] == bs.SCHOOL_DAMAGE:
            out.append(dict(kind="spell", base=average(e), scaled=cap == 0 and level > 1, **common))
        elif e["effect"] == bs.APPLY_AURA and e["aura"] == bs.PERIODIC_DAMAGE:
            out.append(dict(kind="dot", base=average(e), scaled=cap == 0 and level > 1, tick=e["amplitude"] / 1000,
                            hits=bs.DEFAULT_TICKS, **common))
        elif e["effect"] in bs.WEAPON_FLAT:
            out.append(dict(kind="weapon", base=average(e), **common))
        elif e["effect"] == bs.WEAPON_PERCENT:
            out.append(dict(kind="percent", base=average(e)))
        elif e["trigger"] and (e["effect"] == bs.TRIGGER_SPELL
                               or (e["effect"] == bs.APPLY_AURA and e["aura"] == bs.PERIODIC_TRIGGER)):
            inner, inner_area = parts(spells, e["trigger"], depth + 1)
            for p in inner:
                if e["aura"] == bs.PERIODIC_TRIGGER:
                    p.update(hits=bs.DEFAULT_TICKS, tick=e["amplitude"] / 1000)
            out += inner
            area |= inner_area
    return out, area


def caster_levels(path):
    """{npc: median level} from the enemy_profiles scan."""
    levels = defaultdict(list)
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for log in data["logs"].values():
        for guid, unit in log["scan"]["units"].items():
            parts_ = guid.split("-")
            if len(parts_) > 6 and unit[4]:
                levels[parts_[5]].append(unit[4])
    return {npc: statistics.median(v) for npc, v in levels.items()}


def observations(scan, levels, spells, bosses):
    """(npc, spell id, caster level, classic part, median amount before mitigation, hits) for every creature spell
    hit on you that matches one damage part of the 1.12 spell: a direct hit or a tick of damage over time."""
    out = []
    for npc, rec in scan["npcs"].items():
        level = levels.get(npc)
        for sid, s in rec["spells"].items():
            if not s["hits"] or not level or int(sid) not in spells:
                continue
            found, _ = parts(spells, int(sid))
            periodic = s["periodic"] * 2 > s["hits"]
            match = [p for p in found if p["kind"] == ("dot" if periodic else "spell")]
            if len(match) != 1:
                continue
            amount = statistics.median(b for _, b in s["hit_list"])
            out.append(dict(npc=npc, sid=int(sid), level=level, part=match[0], amount=amount, hits=s["hits"],
                            boss=npc in bosses))
    return out


def classic(part, level):
    top = min(level, part["cap"]) if part.get("cap") else level
    return part["base"] + part["per_level"] * max(0.0, top - part["level"])


def fit_scale(obs):
    """Forever's scale on scaled creature spells: the median ratio of the logged amount to the classic one in 3-level
    bins of caster level, one value per creature and spell, on non-boss creatures so that the boss comparison stays
    held out. Ratios under 0.8 are left out: they are spells whose logged hit is a different part than the one
    matched."""
    bins = defaultdict(list)
    for o in obs:
        if o["boss"] or not o["part"]["scaled"] or o["level"] < 15:
            continue
        ratio = o["amount"] / classic(o["part"], o["level"])
        if ratio >= 0.8:
            bins[int(o["level"] // 3 * 3) + 1].append(ratio)
    levels = [b for b in sorted(bins) if len(bins[b]) >= 5]
    return dict(levels=levels, ratio=[round(statistics.median(bins[b]), 3) for b in levels],
                spells=[len(bins[b]) for b in levels])


def adjustments(obs, data):
    """{spell id: factor} for scaled spells whose logged damage differs from the scale by more than ADJUST_BAND, from
    non-boss creatures so that the boss comparison stays held out."""
    ratios = defaultdict(list)
    for o in obs:
        if o["boss"]:
            continue
        expect = classic(o["part"], o["level"]) * (bs.scale(o["level"], data) if o["part"]["scaled"] else 1.0)
        ratios[o["sid"]].extend([o["amount"] / expect] * min(o["hits"], 20))
    out = {}
    for sid, r in ratios.items():
        m = statistics.median(r)
        if len(r) >= 3 and abs(math.log(m)) > math.log(ADJUST_BAND):
            out[sid] = round(m, 3)
    return out


def mitigation(scan, levels, low=40):
    """Measured share landing and chance avoided by category, for creatures of level `low` and up."""
    sums = {k: Counter() for k in ("magic", "physical", "periodic")}
    for npc, rec in scan["npcs"].items():
        if (levels.get(npc) or 0) < low:
            continue
        for s in rec["spells"].values():
            if not s["hits"]:
                continue
            physical = int(s["school"], 16) == 1
            key = "periodic" if s["periodic"] * 2 > s["hits"] else "physical" if physical else "magic"
            landed = s["amount"] + s["absorbed"] + (s["blocked"] if key == "magic" else 0)
            missed = sum(v for k, v in s["miss"].items() if k not in ("ABSORB", "BLOCK"))
            sums[key].update(landed=landed, base=s["base"], hits=s["hits"], missed=missed)
    return {k: dict(factor=round(c["landed"] / c["base"], 3), avoid=round(c["missed"] / (c["hits"] + c["missed"]), 3),
                    hits=c["hits"]) for k, c in sums.items() if c["base"]}


# Spell DmgClass 3 is a ranged weapon attack (Shoot, Throw, Multi-Shot). A boss tanked in melee uses its ranged
# attacks at most once, while it closes in: on the six recorded bosses whose EventAI has them, each of the nine
# spells was cast once or never in a pull (Vyletongue's Multi-Shot at 1.3 s, Gizlock's and Baelog's Shoot in the
# first 2 s), where their timers give one every few seconds. Theradras's Boulder at 43 s was the one late cast.
RANGED = 3

# Seconds between an elite's melee swings, for spells that proc on its swings: 259 of 309 enemy kinds in the logs
# swing every 2.0 seconds (enemy_profiles, 14 December 2026).
SWING = 2.0


def entry(spells, sid, first, repeat, tank, chance=1.0, event="timer", hp=None):
    found, _ = parts(spells, sid)
    if not found:
        return None
    row = spells[sid]
    if int(row.get("DmgClass") or 0) == RANGED:
        first, repeat = (0.0, 0.0), None
    out = dict(id=sid, name=row["SpellName"], school=SCHOOL_BITS.get(int(row["School"]), 1), event=event,
               first=[round(first[0], 2), round(first[1], 2)],
               repeat=[round(repeat[0], 2), round(repeat[1], 2)] if repeat else None,
               chance=round(chance, 3), tank=round(tank, 3), parts=found,
               source="cmangos")
    if row["CastingTimeIndex"] != "1":  # SpellCastTimes index 1 is an instant
        out["cast"] = True
    if hp is not None:
        out["hp"] = hp
    return out


def proc_entries(spells, sid):
    """Damage that an aura cast on spawn adds to the boss's swings (Puncture, poison procs), as a timer at the proc
    chance per SWING."""
    row = spells.get(sid)
    out = []
    if not row:
        return out
    chance = int(row["ProcChance"]) / 100
    for e in effects(row):
        if e["effect"] == bs.APPLY_AURA and e["aura"] == bs.PROC_TRIGGER and e["trigger"] and chance > 0:
            interval = SWING / chance
            spell = entry(spells, e["trigger"], (0.0, interval), (interval, interval), 1.0)
            if spell:
                spell["source"] = f"cmangos proc of {sid} at {chance:.0%} per swing"
                out.append(spell)
    return out


def eventai(rows, spells):
    out = []
    for r in rows:
        event, chance = int(r[2]), int(r[4]) / 100
        p = [int(x) / 1000 for x in r[6:12]]
        for k in range(3):
            kind, spell_id, target = int(r[12 + 4 * k]), int(r[13 + 4 * k]), int(r[14 + 4 * k])
            if kind != CAST:
                continue
            tank = EVENT_TANK.get(target, 1 / bs.GROUP)
            if event == TIMER:
                spell = entry(spells, spell_id, (p[0], p[1]), (p[2], p[3]), tank, chance)
            elif event == RANGE:
                spell = entry(spells, spell_id, (0.0, p[3]), (p[2], p[3]), tank, chance)
            elif event == HEALTH:
                spell = entry(spells, spell_id, (0.0, 0.0), None, tank, chance, "hp", int(r[6]))
            elif event == AGGRO:
                spell = entry(spells, spell_id, (0.0, 0.0), None, tank, chance)
            elif event == SPAWN:
                out += proc_entries(spells, spell_id)
                continue
            else:
                continue
            if spell:
                out.append(spell)
    return out


def spell_list(rows, spells):
    out = []
    for r in rows:
        spell = entry(spells, int(r[2]), (int(r[9]) / 1000, int(r[10]) / 1000),
                      (int(r[11]) / 1000, int(r[12]) / 1000), LIST_TANK.get(int(r[5]), 1 / bs.GROUP))
        if spell:
            out.append(spell)
    return out


def scripted(spell_ids, spells):
    """A boss with C++ AI has no timers in the database: its template spells at the default timing."""
    out = []
    for sid in spell_ids:
        spell = entry(spells, sid, bs.DEFAULT_FIRST, bs.DEFAULT_REPEAT, 1.0)
        if spell:
            spell["source"] = "cmangos template spell, default timing"
            out.append(spell)
    return out


def quartiles(values):
    q = statistics.quantiles(values, n=4) if len(values) >= 2 else [values[0]] * 3
    return [round(q[0], 2), round(q[2], 2)]


def measured(spell, rec, level, life, units=1):
    """Apply what the logs recorded of this spell from this boss: its first cast and repeat times, the amount per hit
    before mitigation, the share of casts that reached you and the hits per cast of damage over time."""
    s = rec
    casts = s["success"] or s["start"]
    if s["first"]:
        spell["first"] = [round(min(s["first"]), 2), round(max(s["first"]), 2)]
    if len(s["gaps"]) >= 2:
        spell["repeat"] = quartiles(s["gaps"])
    reached = s["hits"] + sum(v for k, v in s["miss"].items())
    periodic = s["periodic"] * 2 > s["hits"]
    if casts:
        if periodic:
            spell["tank"] = 1.0
            for part in spell["parts"]:
                if part["kind"] == "dot":
                    part["hits"] = round(s["hits"] / casts, 2)
        else:
            spell["tank"] = round(min(1.0, reached / casts), 3)
    elif s["hits"] and life:
        # Applied by a proc with no cast in the log: a hit every life / hits seconds.
        gap = life / s["hits"]
        spell.update(first=[0.0, round(gap, 2)], repeat=[round(gap, 2), round(gap, 2)], tank=1.0)
        for part in spell["parts"]:
            part["hits"] = 1
    if s["hits"] >= 2:
        spell["measured"] = dict(amount=statistics.median(b for _, b in s["hit_list"]), level=level, hits=s["hits"],
                                 casts=casts)
    expect = bs.expected_casts(spell, life / max(units, 1)) * max(units, 1) * spell.get("chance", 1.0)
    if spell.get("repeat") and expect >= 1:
        spell["rate"] = round(min(RATE_CAP, casts / expect), 3)
    spell["source"] = spell.get("source", "logs") + ", logs"
    return spell


# A boss's logged cast rate is kept up to 1.5 times its timers: a judgement that allows for timers a little slow
# without letting a short pull with several casts set a rate far above the database.
RATE_CAP = 1.5


def cast_rate(bosses, tables, spells, scan, levels, history, data, adjust):
    """The share of their database timer casts that recorded bosses get off, one rate for every spell: the spell
    damage the bosses of level RATE_LEVEL and up dealt to you in the dungeon history over what their timers give
    without their own logs. (rate, bosses compared)."""
    seen = defaultdict(lambda: [0.0, 0.0, [], [], 0])  # seconds, damage, levels, raw hits, pulls
    for session in history.get("sessions", {}).values():
        for row in session["rows"]:
            names = set((row.get("profile") or "").split(" + "))
            for e in row["enemies"]:
                if e["name"] not in names or not e.get("level"):
                    continue
                s = seen[e["id"]]
                s[0] += e.get("life") or row.get("seconds") or 0.0
                s[1] += sum(a for _, a in e.get("magic", ())) + sum(a for _, a in e.get("other", ()))
                s[2].append(e["level"])
                s[3] += [e["raw"]] if e.get("raw") else []
                s[4] += 1
    logged = predicted = 0.0
    count = 0
    for npc, (seconds, damage, lv, raws, pulls) in seen.items():
        level = statistics.median(lv)
        if level < RATE_LEVEL or seconds <= 0 or npc not in bosses:
            continue
        boss = adjusted(build_boss(npc, bosses[npc], tables, spells, dict(scan, npcs={}), levels), adjust)
        # A boss with no damaging spells in the database says nothing about how often timers fire.
        if not boss or not boss["spells"]:
            continue
        raw = statistics.mean(raws) if raws else 0.0
        one = dict(data, rate=1.0, bosses={str(npc): boss})
        # Played out (boss_spells.timeline), so that cast-time spells do not overlap, over RATE_TRIALS seeds.
        dealt = sum(a for k in range(RATE_TRIALS)
                    for part in bs.timeline(npc, level, seconds / pulls, raw, random.Random(k), one) for _, a in part)
        logged += damage
        predicted += dealt / RATE_TRIALS * pulls
        count += 1
    return (round(logged / predicted, 3) if predicted else 1.0), count


# Bosses of this level and up set the cast rate: the dungeons the projections serve are at level 46 to 60, and the
# low dungeons' bosses (Wailing Caverns, Deadmines) got off a smaller share of their timers (0.57 over all levels).
RATE_LEVEL = 30
RATE_TRIALS = 100  # seeds per boss, a judgement


def measured_only(sid, s, spells):
    """A spell the boss cast on you that the classic data does not give it (Forever's own bosses and spells)."""
    periodic = s["periodic"] * 2 > s["hits"]
    school = int(s["school"], 16)
    found = parts(spells, sid)[0] if sid in spells else []
    if not found:
        kind = "dot" if periodic else "spell" if school != 1 else "weapon"
        found = [dict(kind=kind, base=0.0, level=0, cap=0, per_level=0.0, scaled=True, tick=3.0, hits=1)]
    return dict(id=sid, name=s["name"], school=school, event="timer", first=[0.0, 0.0], repeat=None, chance=1.0,
                tank=1.0, parts=found, source="logs")


def boss_list(catalog, history):
    """{npc: (name, level, dungeon)} for the catalog's bosses (upcoming_dungeons.bosses) and the bosses recorded in the
    dungeon history."""
    out = {}
    for dungeon, creatures in catalog.items():
        for c in upcoming_dungeons.bosses(creatures):
            out[c["id"]] = (c["name"], c["level"], dungeon)
    for session in history.get("sessions", {}).values():
        for row in session["rows"]:
            names = set((row.get("profile") or "").split(" + "))
            for e in row["enemies"]:
                if e["name"] in names and e["id"] not in out:
                    out[e["id"]] = (e["name"], e.get("level") or row.get("level"), row.get("zone"))
    return out


def ai_tables(path):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    names = columns(text, "creature_template")
    template = {int(r[0]): dict(zip(names, r)) for r in sql_rows(text, "creature_template")}
    eai = defaultdict(list)
    for r in sql_rows(text, "creature_ai_scripts"):
        eai[int(r[1])].append(r)
    lists = defaultdict(list)
    for r in sql_rows(text, "creature_spell_list"):
        lists[int(r[0])].append(r)
    spells_of = {int(r[0]): [int(x) for x in r[2:] if x != "0"] for r in sql_rows(text, "creature_template_spells")}
    return template, eai, lists, spells_of


def build_boss(npc, meta, tables, spells, scan, levels):
    template, eai, lists, spells_of = tables
    name, level, dungeon = meta
    row = template.get(npc)
    out, source = [], "logs"
    if row:
        # A creature with both lists the same spells twice (Bloodmage Thalnos); counting both doubled its casts.
        if int(row["SpellList"]) and lists.get(int(row["SpellList"])):
            out, source = spell_list(lists[int(row["SpellList"])], spells), "cmangos spell list"
        elif eai.get(npc):
            out, source = eventai(eai[npc], spells), "cmangos EventAI"
        if not out and row["ScriptName"]:
            out, source = scripted(spells_of.get(npc, []), spells), "cmangos C++ AI, default timing"
    rec = scan["npcs"].get(str(npc))
    if rec:
        by_id = {s["id"]: s for s in out}
        for sid, s in rec["spells"].items():
            if not (s["hits"] or s["miss"]):
                continue
            spell = by_id.get(int(sid))
            if spell is None:
                spell = measured_only(int(sid), s, spells)
                out.append(spell)
            measured(spell, s, levels.get(str(npc), level), rec["life"], rec["units"])
        for spell in out:
            spell["parts"] = [p for p in spell["parts"] if p["base"] or spell.get("measured")]
        out = [s for s in out if s["parts"] and (s.get("measured") or s["source"] != "logs")]
    if not out and not row:
        return None
    if not out:
        # A classic boss whose database AI casts nothing that deals damage: Archaedas, Obsidian Sentinel and Ancient
        # Stone Keeper dealt no spell damage to you in Uldaman.
        source = "cmangos, no damaging spells"
    return dict(name=name, level=level, dungeon=dungeon, source=source, spells=out)


def adjusted(boss, adjust):
    """The boss with each scaled part of an adjusted spell carrying its factor."""
    for spell in (boss or {}).get("spells", ()):
        for part in spell["parts"]:
            if spell["id"] in adjust and part.get("scaled"):
                part["adjust"] = adjust[spell["id"]]
    return boss


def write(args):
    spells = spell_table(args.spell_sql)
    scan = json.loads(Path(args.scan_file).read_text(encoding="utf-8"))
    levels = caster_levels(args.levels)
    history = json.loads(Path(args.history).read_text(encoding="utf-8"))
    catalog = upcoming_dungeons.load_catalog()
    bosses = boss_list(catalog, history)
    obs = observations(scan, levels, spells, {str(n) for n in bosses})
    data = dict(scale=fit_scale(obs))
    adjust = adjustments(obs, data)
    data["mitigation"] = mitigation(scan, levels)
    tables = ai_tables(args.classic_db)
    data["rate"], data["rate_bosses"] = cast_rate(bosses, tables, spells, scan, levels, history, data, adjust)
    out = {}
    for npc, meta in sorted(bosses.items()):
        boss = adjusted(build_boss(npc, meta, tables, spells, scan, levels), adjust)
        if boss:
            out[str(npc)] = boss
    data.update(source=SOURCE, logs=len(scan["logs"]), adjust={str(k): v for k, v in sorted(adjust.items())},
                bosses=out)
    Path(args.out).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return data


SOURCE = ("Spell lists and timers: cmangos classic-db creature_ai_scripts, creature_spell_list and "
          "creature_template_spells. Spell values: mangos-classic Spell.sql (1.12 Spell.dbc). Scale, mitigation, "
          "adjustments and measured spells: the player's combat logs (pipeline/boss_spell_scan.py).")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--scan-file", default=str(bs.SCAN), help="creature spell scan from boss_spell_scan.py")
    p.add_argument("--levels", default=str(bs.ROOT / "inputs" / "auto" / "enemy-scan.json"),
                   help="enemy_profiles scan with each creature's level")
    p.add_argument("--history", default=str(bs.ROOT / "inputs" / "auto" / "dungeon-history.json"),
                   help="dungeon history with the recorded bosses")
    p.add_argument("--classic-db", required=True, help="cmangos classic-db Full_DB SQL dump, uncompressed")
    p.add_argument("--spell-sql", required=True, help="mangos-classic sql/base/dbc/original_data/Spell.sql")
    p.add_argument("--out", default=str(bs.CONFIG), help="catalog to write")
    write(p.parse_args(argv))


if __name__ == "__main__":
    main()
