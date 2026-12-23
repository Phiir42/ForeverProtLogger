"""Builds config/boss_spells.json (boss_spell_build.py), the spell profiles of every dungeon boss in
config/dungeon_npcs.txt and every boss in the dungeon history (pipeline/boss_spells.py uses it).

Reads the creature spell scan (boss_spell_logs.py), creature levels (inputs/auto/enemy-scan.json), the dungeon
history (inputs/auto/dungeon-history.json), the cmangos classic world database (creature_template,
creature_ai_scripts, creature_spell_list, creature_template_spells) and the 1.12 spell table from mangos-classic.

Spell lists and timers come from cmangos. Forever keeps the classic creatures of these dungeons, and on the 31 bosses
whose Wowhead WoW Forever pages were read the spell lists agree (docs/parser-validation.md, "Boss spells"). The logs
replace the timers and amounts wherever the boss cast the spell on you, and add the spells of Forever's own bosses.
"""
import copy
import hashlib
import json
import math
import random
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast as type_cast

from pipeline import boss_spell_logs
from pipeline import boss_spells as bs
from pipeline import enemy_observations
from pipeline import upcoming_dungeons
from pipeline.generated import replace
from pipeline.pull_bands import band_of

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
    match = re.search(r"CREATE TABLE `%s` \((.*?)\) ENGINE" % table, text, re.S)
    body = type_cast(re.Match[str], match).group(1)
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
        if e["effect"] in (bs.SCHOOL_DAMAGE, bs.HEALTH_LEECH):
            out.append(dict(kind="spell", base=average(e), scaled=cap == 0 and level > 1, **common))
        elif e["effect"] == bs.APPLY_AURA and e["aura"] in (bs.PERIODIC_DAMAGE, bs.PERIODIC_LEECH):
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
            amount = _median_base(s, periodic) or _median_base(s)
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
    sums: dict[str, Counter[str]] = {k: Counter() for k in ("magic", "physical", "periodic")}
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
    out: list[dict] = []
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


def _number(expr):
    """Milliseconds of digits joined by * (5 * IN_MILLISECONDS after substitution), or None."""
    if not re.fullmatch(r"\d+(\*\d+)*", expr):
        return None
    value = 1
    for factor in expr.split("*"):
        value *= int(factor)
    return value


def _millis(expr):
    """(low, high) seconds of a C++ timer expression: milliseconds, urand(a, b), either times IN_MILLISECONDS, or None
    for anything else."""
    expr = re.sub(r"(\d)u\b", r"\1", expr.replace("IN_MILLISECONDS", "1000").replace(" ", ""))
    m = re.fullmatch(r"urand\(([\d*]+),([\d*]+)\)(?:\*(\d+))?", expr)
    if m:
        low, high, k = _number(m.group(1)), _number(m.group(2)), int(m.group(3) or 1)
        return (low * k / 1000, high * k / 1000) if low is not None and high is not None else None
    value = _number(expr)
    return None if value is None else (value / 1000, value / 1000)


# Who a C++ cast lands on: the victim (the tank), the boss itself (its area spells reach the tank), or a random
# attacker. SelectAttackingTarget(ATTACKING_TARGET_RANDOM, 1) skips the top of the threat list, so it never picks the
# tank.
SCRIPT_TANK = {"victim": 1.0, "self": 1.0, "random": 1 / bs.GROUP, "not tank": 0.0}


def script_casts(text, script):
    """[(spell id, first (low, high), repeat (low, high) or None, target)] of the timed casts in the ScriptDevAI C++
    AI registered as `script` in text (one script file). Two layouts are read: m_uiNameTimer members set in Reset()
    and after the cast, and AddCombatAction(ACTION, first) with ResetCombatAction(action, repeat) after the cast.
    Casts outside a timer (on aggro, at a health threshold) are left out."""
    enum = {name: int(value) for name, value in re.findall(r"\b(SPELL_\w+)\s*=\s*(\d+)", text)}
    body = _script_body(text, script)
    if body is None:
        return []
    out: list[tuple] = []
    for cast in re.finditer(r"DoCastSpellIfCan\(\s*([^,]+?),\s*(SPELL_\w+)", body):
        target, name = cast.group(1).strip(), cast.group(2)
        if name not in enum:
            continue
        before = body[:cast.start()]
        first, repeat = _cast_timers(body, before, cast)
        if not first:
            continue
        if all(enum[name] != c[0] for c in out):
            # A spell cast from two places (Dathrohan's Mind Blast in both forms) keeps its first timer.
            out.append((enum[name], first, repeat, _cast_target(target, before[-300:])))
    return out


def _script_body(text, script):
    """The source of the AI struct registered as `script`, or None when the registration can't be followed."""
    m = re.search(r'Name\s*=\s*"%s";\s*\w+->GetAI\s*=\s*&(\w+);' % re.escape(script), text)
    if not m:
        return None
    m = re.search(r"\b%s\s*\([^)]*\)\s*\{[^}]*?new\s+(\w+)\s*\(" % re.escape(m.group(1)), text)
    if not m:
        return None
    start = re.search(r"struct\s+%s\b" % re.escape(m.group(1)), text)
    if not start:
        return None
    end = text.find("\n};", start.end())
    return text[start.start():end if end > 0 else len(text)]


def _cast_timers(body, before, cast):
    """(first, repeat) in ms ranges of a cast: from the m_ui...Timer within 400 characters before it, or from the
    combat action case it sits in."""
    timer = list(re.finditer(r"if\s*\(\s*(m_ui\w+Timer)\s*<=?\s*u?i?[dD]iff\s*\)", before))
    action = list(re.finditer(r"case\s+(\w+)\s*:", before))
    first = repeat = None
    if timer and (not action or timer[-1].start() > action[-1].start()) and cast.start() - timer[-1].end() < 400:
        var = timer[-1].group(1)
        init = re.search(r"\b%s\s*=\s*([^;]+);" % var, body)
        after = re.search(r"\b%s\s*=\s*([^;]+);" % var, body[cast.end():])
        first = init and _millis(init.group(1))
        repeat = after and _millis(after.group(1))
    elif action and cast.start() - action[-1].end() < 400:
        act = action[-1].group(1)
        add = re.search(r"AddCombatAction\(\s*%s\s*,\s*([^;]+)\);" % act, body)
        if add:
            args = [a.strip() for a in re.split(r",(?![^(]*\))", add.group(1))]
            if len(args) == 2 and _millis(args[0]) and _millis(args[1]):
                first = (_millis(args[0])[0], _millis(args[1])[0])
            elif args and args[0] not in ("true", "false"):
                first = _millis(args[0])
        after = re.search(r"ResetCombatAction\(\s*\w+\s*,\s*([^;]+)\);", body[cast.end():])
        repeat = after and _millis(after.group(1))
    return first, repeat


def _cast_target(target, near):
    """Who a cast hits: "self", "victim", "not tank" or "random", from its target expression and the target
    selection in the 300 characters before it."""
    pick = re.findall(r"SelectAttackingTarget\(\s*ATTACKING_TARGET_(\w+)\s*,\s*(\d+)", near)
    if target in ("m_creature", "nullptr"):
        return "self"
    if "GetVictim" in target or (pick and pick[-1][0] == "TOPAGGRO"):
        return "victim"
    if pick and pick[-1][0] == "RANDOM":
        return "not tank" if pick[-1][1] != "0" else "random"
    return "random"


def script_files(root):
    """{script name: file text} for every ScriptDevAI script under root."""
    out = {}
    for path in Path(root).rglob("*.cpp"):
        text = path.read_text(encoding="utf-8", errors="replace")
        for name in re.findall(r'->Name\s*=\s*"(\w+)"', text):
            out[name] = text
    return out


def scripted_ai(casts, spells):
    """Damaging spells of a C++ AI with their script timers."""
    out = []
    for sid, first, repeat, who in casts:
        spell = entry(spells, sid, first, repeat, SCRIPT_TANK[who])
        if spell:
            spell["source"] = "cmangos ScriptDevAI timers"
            out.append(spell)
    return out


def quartiles(values):
    # The exclusive method reaches past the values for a few of them (Deadly Poison's gaps 8.2 and 43.9 gave -0.7):
    # held to the smallest and largest.
    q = statistics.quantiles(values, n=4) if len(values) >= 2 else [values[0]] * 3
    return [round(max(min(values), q[0]), 2), round(min(max(values), q[2]), 2)]


def _median_base(s, periodic=None):
    """Median amount before mitigation of the logged hits on you, of one kind when periodic is True or False (scans
    before version 2 do not mark periodic hits, so they count as either)."""
    values = [h[1] for h in s["hit_list"] if periodic is None or len(h) < 3 or bool(h[2]) == periodic]
    return statistics.median(values) if values else None


def measured(spell, rec, level, life, units=1):
    """Apply what the logs recorded of this spell from this boss: its first cast and repeat times, the amount per hit
    before mitigation, the share of casts that reached you and the hits per cast of damage over time. A spell with
    no cast event in the log (a debuff or a proc) takes its timing and its share on you from its uses on the group
    (boss_spell_logs.USE_GAP)."""
    s = rec
    casts = _timing(spell, s)
    _reach(spell, s, casts, life)
    if s["hits"] >= 2:
        spell["measured"] = dict(amount=_median_base(s), level=level, hits=s["hits"], casts=casts)
    for part in spell["parts"]:
        if part.get("logged"):
            amount = _median_base(s, part["kind"] == "dot")
            if amount:
                part["measured"] = dict(amount=amount, level=level)
    expect = bs.expected_casts(spell, life / max(units, 1)) * max(units, 1) * spell.get("chance", 1.0)
    if casts and spell.get("repeat") and expect >= 1:
        spell["rate"] = round(min(RATE_CAP, casts / expect), 3)
    if spell.get("source") != "logs":
        spell["source"] = spell.get("source", "cmangos") + ", logs"
    return spell


def _timing(spell, s):
    """Set the spell's first cast and repeat times from its casts (or its uses on the group when the log has no
    cast); returns the number of casts, or of uses."""
    casts = s["success"] or s["start"]
    first, gaps = s["first"], s["gaps"]
    if not casts and s.get("uses", 0):
        casts, first, gaps = s.get("uses", 0), s.get("use_first") or [], s.get("use_gaps") or []
    if first:
        # The later half of first casts is left out: a boss reset and pulled again (Overseer Wrex's Mortal Strike at
        # 11, 13 and 106 seconds in Alcaz Prison) or engaged late sets the latest, and a range to it would leave the
        # spell out of every shorter pull. A judgement.
        spell["first"] = [round(min(first), 2), round(statistics.median(first) if len(first) >= 3 else max(first), 2)]
    if len(gaps) >= 2:
        spell["repeat"] = quartiles(gaps)
    elif len(gaps) == 1:
        spell["repeat"] = [gaps[0], gaps[0]]
    return casts


def _reach(spell, s, casts, life):
    """Set the share of casts that reached you (tank) and the hits per cast of each part."""
    uses, uses_me = s.get("uses", 0), s.get("uses_me", 0)
    reached = s["hits"] + sum(v for k, v in s["miss"].items())
    periodic = s["periodic"] * 2 > s["hits"]
    ticks = s["periodic"]
    prior = spell.get("tank", 1.0)

    def share(landed, tries):
        # The logged share of casts that reached you, with TANK_PRIOR casts at the database's share added: one or two
        # casts that all went elsewhere (Herod's Whirlwind in one visit) do not set the share to zero.
        return round((landed + prior * TANK_PRIOR) / (tries + TANK_PRIOR), 3)

    if casts and not (s["success"] or s["start"]):
        # Uses: the share that landed on you, and the periodic hits per use on you.
        spell["tank"] = share(uses_me, uses)
        for part in spell["parts"]:
            if part["kind"] == "dot":
                part["hits"] = round(ticks / max(1, uses_me), 2)
    elif casts and s.get("triggered") and not periodic:
        # Several hits per cast (a channel): the hits on you per cast, as a share of casts when under one.
        per = (reached + prior * TANK_PRIOR) / (casts + TANK_PRIOR)
        spell["tank"] = round(min(1.0, per), 3)
        for part in spell["parts"]:
            part["hits"] = max(1, round(per))
    elif casts:
        if periodic:
            spell["tank"] = 1.0
            for part in spell["parts"]:
                if part["kind"] == "dot":
                    part["hits"] = round(s["hits"] / casts, 2)
        else:
            spell["tank"] = min(1.0, share(reached, casts))
    elif s["hits"] and life:
        # Applied by a proc with no cast or use in the log (scans before version 2): a hit every life / hits seconds.
        gap = life / s["hits"]
        spell.update(first=[0.0, round(gap, 2)], repeat=[round(gap, 2), round(gap, 2)], tank=1.0)
        for part in spell["parts"]:
            part["hits"] = 1


# Casts at the database's chance to reach the tank added to a boss's logged casts when its share is measured. A
# judgement: enough that a single visit does not decide the share alone.
TANK_PRIOR = 2


# A boss's logged cast rate is kept up to 1.5 times its timers: a judgement that allows for timers a little slow
# without letting a short pull with several casts set a rate far above the database.
RATE_CAP = 1.5


@dataclass
class _BossSample:
    seconds: float = 0.0
    damage: float = 0.0
    levels: list[int] = field(default_factory=list)
    raws: list[float] = field(default_factory=list)
    pulls: int = 0


def _boss_samples(history):
    seen: defaultdict[int, _BossSample] = defaultdict(_BossSample)
    for session in history.get("sessions", {}).values():
        for row in session["rows"]:
            names = set((row.get("profile") or "").split(" + "))
            for e in row["enemies"]:
                if e["name"] not in names or not e.get("level"):
                    continue
                s = seen[e["id"]]
                s.seconds += e.get("life") or row.get("seconds") or 0.0
                s.damage += sum(a for _, a in e.get("magic", ())) + sum(a for _, a in e.get("other", ()))
                s.levels.append(e["level"])
                s.raws += [e["raw"]] if e.get("raw") else []
                s.pulls += 1
    return seen


def cast_rate(bosses, tables, spells, scan, levels, history, data, adjust, scripts=None):
    """The share of their database timer casts that recorded bosses get off, one rate for every spell: the spell
    damage the bosses of level RATE_LEVEL and up dealt to you in the dungeon history over what their timers give
    without their own logs. (rate, bosses compared)."""
    seen = _boss_samples(history)
    logged = predicted = 0.0
    count = 0
    for npc, sample in seen.items():
        seconds, damage, pulls = sample.seconds, sample.damage, sample.pulls
        lv, raws = sample.levels, sample.raws
        level = statistics.median(lv)
        if level < RATE_LEVEL or seconds <= 0 or npc not in bosses:
            continue
        boss = adjusted(build_boss(npc, bosses[npc], tables, spells, dict(scan, npcs={}), levels, scripts), adjust)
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


def measured_only(sid, s, found):
    """A spell the boss cast on you that the classic data does not give it (Forever's own bosses and spells). found is
    the 1.12 spell's damage parts, if any. Without them, each kind of hit logged (direct and periodic) is a part with
    the logged amount."""
    school = int(s["school"], 16)
    found = copy.deepcopy(found)
    if not found:
        kinds = {bool(h[2]) for h in s["hit_list"] if len(h) >= 3} or {s["periodic"] * 2 > s["hits"]}
        for periodic in sorted(kinds):
            kind = "dot" if periodic else "spell" if school != 1 else "weapon"
            # Tick spacing of a Forever damage over time spell is not read here: 3 seconds, the spacing of Rend,
            # Deadly Poison and Grievous Garrote in the Alcaz Prison logs.
            found.append(dict(kind=kind, base=0.0, level=0, cap=0, per_level=0.0, scaled=True, tick=3.0, hits=1,
                              logged=True))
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


def classic_spells(npc, tables, spells, scripts=None):
    """(spells, source, in the classic data) of a boss from the cmangos tables alone."""
    template, eai, lists, spells_of = tables
    scripts = scripts or {}
    row = template.get(npc)
    out, source = [], "logs"
    if row:
        # A creature with both lists the same spells twice (Bloodmage Thalnos); counting both doubled its casts.
        if int(row["SpellList"]) and lists.get(int(row["SpellList"])):
            out, source = spell_list(lists[int(row["SpellList"])], spells), "cmangos spell list"
        elif eai.get(npc):
            out, source = eventai(eai[npc], spells), "cmangos EventAI"
        if not out and row["ScriptName"] and scripts.get(row["ScriptName"]):
            out = scripted_ai(script_casts(scripts[row["ScriptName"]], row["ScriptName"]), spells)
            source = "cmangos ScriptDevAI"
        if not out and row["ScriptName"]:
            out, source = scripted(spells_of.get(npc, []), spells), "cmangos C++ AI, default timing"
        if not out:
            # A classic boss whose database AI casts nothing that deals damage: Archaedas, Obsidian Sentinel and
            # Ancient Stone Keeper dealt no spell damage to you in Uldaman.
            source = "cmangos, no damaging spells"
    return out, source, row is not None


def triggered(logged):
    """The logged spells with the hits of a spell that has no cast event folded into a cast spell of the same name: a
    channel or a triggered spell logs its cast under one id and its damage under another (Herod's Whirlwind casts
    8989 and hits with 15578 every 2 seconds)."""
    out = dict(logged)
    by_name = defaultdict(list)
    for sid, s in logged.items():
        by_name[s["name"]].append(sid)
    for ids in by_name.values():
        cast = [k for k in ids if logged[k]["success"] or logged[k]["start"]]
        hits = [k for k in ids if not (logged[k]["success"] or logged[k]["start"]) and logged[k]["hits"]]
        if len(cast) != 1 or not hits:
            continue
        merged = copy.deepcopy(logged[cast[0]])
        for k in hits:
            other = logged[k]
            for key in ("hits", "amount", "base", "absorbed", "periodic", "resisted", "blocked"):
                merged[key] = merged.get(key, 0) + other.get(key, 0)
            merged["hit_list"] = merged["hit_list"] + other["hit_list"]
            for kind, count in other["miss"].items():
                merged["miss"][kind] = merged["miss"].get(kind, 0) + count
            del out[k]
        merged["triggered"] = True
        out[cast[0]] = merged
    return out


# Expected casts in the recorded pulls above which a database spell the logs never show is dropped (rate 0): the
# chance of no cast in that many expected is under 14% (Poisson). A judgement.
UNSEEN_CASTS = 2.0


def _unseen_spells(out, seen, rec):
    units = max(rec["units"], 1)
    for spell in out:
        if id(spell) in seen or spell.get("event") == "hp" or not spell.get("repeat"):
            continue
        expect = bs.expected_casts(spell, rec["life"] / units) * units * spell.get("chance", 1.0)
        if expect >= UNSEEN_CASTS:
            # Timers that should have fired this often in the recorded pulls and never did: the boss does not cast
            # the spell on Forever, or not in a way the log shows.
            spell["rate"] = 0.0
            spell["source"] = spell.get("source", "cmangos") + ", not in logs"


def with_logs(classic, rec, level, lookup):
    """The boss's spells with what the logs recorded of each (measured()); spells the classic data does not give the
    boss are added from the logs, with the 1.12 damage parts lookup(spell id) gives."""
    out = copy.deepcopy(classic)
    if not rec:
        return out
    by_id = {s["id"]: s for s in out}
    # A logged hit can carry the id of a triggered spell (Herod's Whirlwind, Noxxion's Uppercut): matched by name to
    # the database spell so that the two are not counted twice.
    by_name = {s["name"]: s for s in out}
    seen = set()
    for sid, s in triggered(rec["spells"]).items():
        spell = by_id.get(int(sid)) or by_name.get(s["name"])
        if spell is None and not (s["hits"] or s["miss"]):
            continue
        if spell is None:
            spell = measured_only(int(sid), s, lookup(int(sid)))
            out.append(spell)
        if s["hits"] or s["miss"] or s["success"] or s["start"] or s.get("uses"):
            measured(spell, s, level, rec["life"], rec["units"])
            seen.add(id(spell))
    _unseen_spells(out, seen, rec)
    for spell in out:
        spell["parts"] = [p for p in spell["parts"] if p["base"] or spell.get("measured") or p.get("measured")]
    return [s for s in out if s["parts"]]


def build_boss(npc, meta, tables, spells, scan, levels, scripts=None):
    name, level, dungeon = meta
    classic, source, known = classic_spells(npc, tables, spells, scripts)
    rec = scan["npcs"].get(str(npc))
    out = with_logs(classic, rec, levels.get(str(npc), level), lambda sid: parts(spells, sid)[0])
    if not out and not known:
        return None
    boss = dict(name=name, level=level, dungeon=dungeon, source=source, spells=out)
    if rec:
        # Kept so that the background refresh (refresh()) can apply newer logs without the classic sources: the
        # classic spells, and the 1.12 parts of the logged spells the classic data does not give the boss.
        boss["classic"] = classic
        own = {s["id"] for s in classic}
        boss["logged_parts"] = {sid: found for sid in sorted(rec["spells"], key=int)
                                if int(sid) not in own and (found := parts(spells, int(sid))[0])}
    return boss


def classic_melee(row):
    """A creature's mean melee damage per 2 seconds in the classic data (MinMeleeDmg and MaxMeleeDmg times
    DamageMultiplier, scaled to a 2.0 second swing)."""
    speed = float(row["MeleeBaseAttackTime"] or 0) or 2000.0
    return (float(row["MinMeleeDmg"]) + float(row["MaxMeleeDmg"])) / 2 * float(row["DamageMultiplier"]) * 2000 / speed


def trash_melee(template, creatures):
    """Median classic melee of a dungeon's elite trash, or None with fewer than 3 in the classic data."""
    values = [classic_melee(template[c["id"]]) for c in creatures
              if c["elite"] and not c["boss"] and c["id"] in template]
    return statistics.median(values) if len(values) >= 3 else None


def melee_ratios(template, catalog):
    """{npc: boss melee over its dungeon's elite trash melee} in the classic data, for the catalog's bosses."""
    out = {}
    for dungeon, creatures in catalog.items():
        trash = trash_melee(template, creatures)
        if not trash:
            continue
        for c in upcoming_dungeons.bosses(creatures):
            if c["id"] in template:
                ratio = classic_melee(template[c["id"]]) / trash
                out[c["id"]] = round(min(MELEE_RANGE[1], max(MELEE_RANGE[0], ratio)), 3)
    return out


# The classic ratio is held to the range the recorded bosses' classic ratios span (0.63 Galgann Firehammer to 3.76
# Aku'mai): outside it the data are summoned demons and couriers (Lord Hel'nurath about 7, the Stratholme Courier
# 0.15) that the check never saw. A judgement.
MELEE_RANGE = (0.6, 4.0)


# Recorded bosses of level boss_spells.MELEE_LEVEL and up set melee_adjust: below it the classic ratio held without
# one (median log residual 0.05 under level 30, -0.01 from 30 to 39, 0.16 from 40 up; archive validation/2026-12-16.md,
# "Boss melee").


def _melee_samples(history):
    boss: defaultdict[tuple[str | None, int], list[tuple[float, int]]] = defaultdict(list)
    trash: defaultdict[str | None, defaultdict[int, list[tuple[float, int]]]] = defaultdict(lambda: defaultdict(list))
    for session in history.get("sessions", {}).values():
        for row in session["rows"]:
            named = set(row["profile"].split(" + ")) if row.get("profile") and band_of(row) == "Single boss" else set()
            for e in row["enemies"]:
                if e.get("raw") and e.get("level"):
                    (boss[(row.get("zone"), e["id"])] if e["name"] in named else trash[row.get("zone")][e["id"]]
                     ).append((e["raw"], e["level"]))
    return boss, trash


def melee_check(template, history):
    """Each recorded boss's logged melee hit over the median hit of the elite trash recorded in the same dungeon
    within 3 levels (3 kinds or more, 3 pulls each), against the classic ratio. (rows, adjust): rows are (name,
    level, logged ratio, classic ratio); adjust is the median logged over classic ratio of bosses of MELEE_LEVEL and
    up."""
    boss, trash = _melee_samples(history)
    rows = []
    for (zone, npc), seen in sorted(boss.items(), key=str):
        if npc not in template:
            continue
        hit, level = statistics.median(r for r, _ in seen), statistics.median(lv for _, lv in seen)
        kinds = [(statistics.median(r for r, _ in v), classic_melee(template[k])) for k, v in trash[zone].items()
                 if k != npc and k in template and len(v) >= 3
                 and abs(statistics.median(lv for _, lv in v) - level) <= 3]
        if len(kinds) < 3:
            continue
        rows.append((template[npc]["Name"], level, hit / statistics.median(h for h, _ in kinds),
                     classic_melee(template[npc]) / statistics.median(c for _, c in kinds)))
    high = [math.log(a / b) for _, level, a, b in rows if level >= bs.MELEE_LEVEL]
    return rows, round(math.exp(statistics.median(high)), 3) if high else 1.0


def adjusted(boss, adjust):
    """The boss with each scaled part of an adjusted spell carrying its factor."""
    for spell in (boss or {}).get("spells", ()):
        for part in spell["parts"]:
            if spell["id"] in adjust and part.get("scaled"):
                part["adjust"] = adjust[spell["id"]]
    return boss


def write(args):
    spells = spell_table(args.spell_sql)
    scan = boss_spell_logs.merged(json.loads(Path(args.scan_file).read_text(encoding="utf-8")))
    levels = caster_levels(args.levels)
    history = json.loads(Path(args.history).read_text(encoding="utf-8"))
    catalog = upcoming_dungeons.load_catalog()
    bosses = boss_list(catalog, history)
    obs = observations(scan, levels, spells, {str(n) for n in bosses})
    data = dict(scale=fit_scale(obs))
    adjust = adjustments(obs, data)
    data["mitigation"] = mitigation(scan, levels)
    tables = ai_tables(args.classic_db)
    scripts = script_files(args.scripts) if args.scripts else {}
    data["rate"], data["rate_bosses"] = cast_rate(bosses, tables, spells, scan, levels, history, data, adjust,
                                                  scripts)
    ratios = melee_ratios(tables[0], catalog)
    rows, data["melee_adjust"] = melee_check(tables[0], history)
    data["melee_bosses"] = len(rows)
    out = {}
    for npc, meta in sorted(bosses.items()):
        boss = adjusted(build_boss(npc, meta, tables, spells, scan, levels, scripts), adjust)
        if boss and npc in ratios:
            boss["melee_ratio"] = ratios[npc]
        if boss:
            out[str(npc)] = boss
    data.update(source=SOURCE, logs=len(scan["logs"]), adjust={str(k): v for k, v in sorted(adjust.items())},
                bosses=out)
    data["version"] = fingerprint(data)
    Path(args.out).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return data


def fingerprint(data):
    """A hash of the catalog's content, which a refreshed copy records as its base (refresh())."""
    body = json.dumps({k: v for k, v in data.items() if k not in ("version", "base")}, sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def refresh(scan, history, levels, base=None):
    """The catalog with the logs in scan applied to every boss, without the classic sources: each boss starts from
    its classic spells (kept in the catalog as "classic", or its spells when no log had touched it), and bosses
    recorded in the dungeon history but missing from the catalog get the spells they cast in the logs. The scale,
    mitigation, adjustments, cast rate and melee ratios stay as the full build set them. base is the committed
    catalog (boss_spells.CONFIG); the result records its fingerprint so that boss_spells.load() drops the copy once
    the catalog changes."""
    base = base or json.loads(bs.CONFIG.read_text(encoding="utf-8"))
    adjust = {int(k): v for k, v in base.get("adjust", {}).items()}
    out = {}
    bosses = {str(npc): meta for npc, meta in boss_list({}, history).items()}
    for npc in sorted(set(base["bosses"]) | set(bosses)):
        old = base["bosses"].get(npc)
        rec = scan["npcs"].get(npc)
        if old:
            classic = old.get("classic", old["spells"])
            name, level, dungeon = old["name"], old["level"], old["dungeon"]
        else:
            classic = []
            name, level, dungeon = bosses[npc]
        known = (old or {}).get("logged_parts", {})
        spells = with_logs(classic, rec, levels.get(npc, level), lambda sid: known.get(str(sid), []))
        if not spells and (not old or old.get("source") == "logs"):
            # A boss known only from the logs, with none of them in this scan (a catalog cut before its first
            # visit): nothing says what it casts, so it keeps the template enemy's spells (no profile).
            continue
        boss = dict(old or {}, name=name, level=level, dungeon=dungeon, spells=spells,
                    source=(old or {}).get("source", "logs"))
        boss.pop("classic", None)
        if rec:
            boss["classic"] = classic
        else:
            boss.pop("logged_parts", None)
        out[npc] = adjusted(boss, adjust)
    return dict(base, bosses=out, logs=len(scan["logs"]), base=base.get("version"), version=None)


def before(scan_file, key, history, levels, base=None):
    """refresh() with only the evidence recorded before session `key`: the logs of the scan file whose session starts
    before it, and the dungeon history's earlier sessions. holdout_trials plays a held-out run with it, so that a
    boss's logged casts on the run itself do not reach its prediction. The scale, mitigation, adjustments, cast rate
    and melee adjustment stay as the full build fit them on every log."""
    data = json.loads(Path(scan_file).read_text(encoding="utf-8"))
    if "npcs" in data:
        raise ValueError("a scan of the version 1 layout does not keep its logs apart")
    data = dict(data, logs={name: log for name, log in data["logs"].items() if (session_key(name) or key) < key})
    prior = dict(history, sessions={k: s for k, s in history.get("sessions", {}).items() if k < key})
    return refresh(boss_spell_logs.merged(data), prior, levels, base)


def session_key(name):
    """The dungeon history's session key of a combat log's file name, or None for a name that is not a combat log's
    (left out of a held-out catalog)."""
    return enemy_observations.session_key(name)


SOURCE = ("Spell lists and timers: cmangos classic-db creature_ai_scripts, creature_spell_list and "
          "creature_template_spells, and the mangos-classic ScriptDevAI scripts. Melee ratios: creature_template. "
          "Spell values: mangos-classic Spell.sql (1.12 Spell.dbc). Scale, mitigation, adjustments and measured "
          "spells: the player's combat logs (pipeline/boss_spell_logs.py).")


def refresh_files(scan_file, levels_file, history_file, out=None):
    """refresh() from the files in inputs/auto, written to out (boss_spells.AUTO by default)."""
    scan = boss_spell_logs.merged(json.loads(Path(scan_file).read_text(encoding="utf-8")))
    data = refresh(scan, json.loads(Path(history_file).read_text(encoding="utf-8")), caster_levels(levels_file))
    out = Path(out or bs.AUTO)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")
    replace(tmp, out)
    bs.clear_cache()
    return data


def refresh_from_logs(logs, guid, work):
    """Scan logs for creature spells (only new or grown logs, into work/boss-spell-scan.json) and apply them to the
    committed catalog (refresh_files(), inputs/auto/boss-spells.json). Returns the line for the refresh log."""
    scan_file = Path(work) / "boss-spell-scan.json"
    boss_spell_logs.scan(logs, guid, scan_file)
    data = refresh_files(scan_file, Path(work) / "enemy-scan.json", Path(work) / "dungeon-history.json")
    logged = sum(1 for boss in data["bosses"].values() if "classic" in boss)
    return f"Updated boss spells from {data['logs']} logs: {logged} of {len(data['bosses'])} bosses have logged casts."
