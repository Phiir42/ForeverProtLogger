"""Decode native boss combatant records and compare successive character states."""
import re

# COMBATANT_INFO: one line per group member right after ENCOUNTER_START, with its timestamp. The line is
# split at the commas outside brackets; field 0 is the event name. Units, and which positions are verified
# against known values: README ("Boss encounter record") and docs/parser-validation.md.
CI_GUID, CI_FACTION = 1, 2
CI_STATS = ("strength", "agility", "stamina", "intellect", "spirit")                 # fields 3-7, points
CI_RATINGS = ("dodge", "parry", "block", "crit_melee", "crit_ranged", "crit_spell",  # fields 8-23, rating points
              "speed", "leech", "haste_melee", "haste_ranged", "haste_spell", "avoidance", "mastery",
              "versatility_damage_done", "versatility_healing_done", "versatility_damage_taken")
CI_ARMOR, CI_SPEC = 24, 25
CI_TALENTS, CI_PVP, CI_ITEMS, CI_AURAS = 26, 27, 28, 29                              # [..], (..), [..], [..]
CI_TAIL = ("pvp_honor_level", "pvp_season", "pvp_rating", "pvp_tier")                # fields 30-33
CI_N = 34

_TOKENS = re.compile(r"[\[\]\(\),]|[^\[\]\(\),]+")
_INT = re.compile(r"-?(?:0|[1-9]\d*)")   # no leading zeros: the null GUID 0000000000000000 stays a string


def parse_bracketed(text):
    """Splits a line at the commas outside brackets: [..] -> list, (..) -> tuple, integers -> int, anything
    else -> str. 'A,[(1,2),(3)],()' -> ['A', [(1, 2), (3,)], ()]. Raises ValueError on unbalanced brackets."""
    toks = _TOKENS.findall(text)
    pos = 0

    def seq(close):
        """Read tokens up to the closing bracket close and return the values between commas. A comma with no value
        before it gives an empty string. Raises ValueError on a closing bracket that does not match."""
        nonlocal pos
        out: list[object] = []
        due = True        # due: a value comes next (an empty one if a comma or the closer follows)
        while pos < len(toks):
            t = toks[pos]
            pos += 1
            if t == ",":
                if due:
                    out.append("")
                due = True
            elif t in ("]", ")"):
                if t != close:
                    raise ValueError(f"unexpected {t!r} (token {pos})")
                if due and out:
                    out.append("")
                return out
            elif not due:
                raise ValueError(f"missing comma before {t!r} (token {pos})")
            else:
                due = False
                if t == "[":
                    out.append(seq("]"))
                elif t == "(":
                    out.append(tuple(seq(")")))
                else:
                    t = t.strip()
                    out.append(int(t) if _INT.fullmatch(t) else t)
        if close is not None:
            raise ValueError(f"missing {close!r}")
        if due and out:
            out.append("")
        return out

    return seq(None)


def _ints(values):
    return all(isinstance(x, int) for x in values)


def _combatant_gear(items):
    gear = []
    for slot, it in enumerate(items, 1):
        if not (isinstance(it, tuple) and len(it) == 5 and _ints(it[:2])
                and all(isinstance(g, tuple) and _ints(g) for g in it[2:])):
            raise ValueError(f"item {it!r} is not (item, level, (enchants), (bonus IDs), (gems))")
        if it[0]:                  # (0,0,(),(),()) is an empty slot
            gear.append(dict(slot=slot, item_id=it[0], item_level=it[1], enchants=list(it[2]),
                             bonus_ids=list(it[3]), gem_ids=list(it[4])))
    return gear


def _combatant_talents(tal):
    talents = []
    for t in tal:
        if not (isinstance(t, tuple) and len(t) == 3 and _ints(t)):
            raise ValueError(f"talent {t!r} is not (node, entry, rank)")
        talents.append(dict(node_id=t[0], entry_id=t[1], rank=t[2]))
    return talents


def parse_combatant_info(text):
    """One COMBATANT_INFO line (without its timestamp) -> dict; see README, "Boss encounter record".
    Raises ValueError if the layout is not the documented one, so a changed client fails loudly instead of
    shifting fields."""
    v = parse_bracketed(text)
    if len(v) != CI_N or v[0] != "COMBATANT_INFO":
        raise ValueError(f"{len(v)} fields, expected {CI_N}")
    if not isinstance(v[CI_GUID], str) or not _ints(v[CI_FACTION:CI_TALENTS]) or not _ints(v[CI_AURAS + 1:]):
        raise ValueError("a number field holds something else")
    tal, pvp, items, auras = v[CI_TALENTS], v[CI_PVP], v[CI_ITEMS], v[CI_AURAS]
    if not (isinstance(tal, list) and isinstance(pvp, tuple) and _ints(pvp) and isinstance(items, list)
            and isinstance(auras, list)):
        raise ValueError("talents, PvP talents, items or auras are not where expected")
    talents = _combatant_talents(tal)
    gear = _combatant_gear(items)
    if len(auras) % 3 or not all(isinstance(auras[i], str) and _ints(auras[i + 1:i + 3])
                                 for i in range(0, len(auras), 3)):
        raise ValueError("auras are not (caster GUID, spell ID, number) triples")
    rec = dict(guid=v[CI_GUID], faction=v[CI_FACTION],
               stats=dict(zip(CI_STATS, v[3:8])),
               ratings=dict(zip(CI_RATINGS, v[8:24])),
               armor=v[CI_ARMOR], spec_id=v[CI_SPEC],
               talent_points=sum(t["rank"] for t in talents), talents=talents,
               pvp_talents=list(pvp), items=gear,
               auras=[dict(source_guid=auras[i], spell_id=auras[i + 1], value=auras[i + 2])
                      for i in range(0, len(auras), 3)])
    rec.update(zip(CI_TAIL, v[CI_AURAS + 1:]))
    return rec


def combatant_changes(prev, cur):
    """Compare talent choices and ranks by node, and equipment by slot."""
    out = []
    pt = {t["node_id"]: t for t in prev["talents"]}
    ct = {t["node_id"]: t for t in cur["talents"]}
    for n in sorted(set(pt) | set(ct)):
        a, b = pt.get(n, {}), ct.get(n, {})
        old_rank, new_rank = a.get("rank", 0), b.get("rank", 0)
        if old_rank != new_rank:
            out.append(f"talent node {n} rank {old_rank} -> {new_rank}")
        if a and b and a["entry_id"] != b["entry_id"]:
            out.append(f"talent node {n} entry {a['entry_id']} -> {b['entry_id']}")
    pi = {it["slot"]: it for it in prev["items"]}
    ci = {it["slot"]: it for it in cur["items"]}
    for s in sorted(set(pi) | set(ci)):
        a, b = pi.get(s), ci.get(s)
        ida, idb = a["item_id"] if a else 0, b["item_id"] if b else 0
        if ida != idb:
            out.append(f"slot {s} item {ida} -> {idb}")
        else:
            # Parsed item rows omit empty slots. Equal IDs in the union are both present.
            assert a is not None and b is not None
            for key in ("item_level", "enchants", "bonus_ids", "gem_ids"):
                if a[key] != b[key]:
                    out.append(f"slot {s} {key.replace('_', ' ')} {a[key]} -> {b[key]}")
    return out


def attach_combatants(pulls, encounters):
    """--combatant: a pull overlapping a boss encounter gets that encounter's COMBATANT_INFO record."""
    by_index = {p["index"]: p for p in pulls}
    for enc in encounters:
        if enc["combatant"] is not None:
            for i in enc["pulls"]:
                by_index[i].setdefault("combatant", enc["combatant"])


def _ratings_text(c):
    ratings = ", ".join(f"{k} {v}" for k, v in c["ratings"].items() if v) if c else ""
    return ratings


def format_encounters(encounters, guid):
    """--combatant: one line per boss encounter, and what changed in talents and gear since the previous one."""
    def n(x, w):
        return f"{x if x is not None else '-':>{w}}"

    lines = [f"COMBATANT_INFO of {guid} at boss encounters: Str to Spi, armor, spec, talent points and the "
             f"ratings that aren't 0 as logged; HP (max), SP, AP and mana (max) from your last advanced block "
             f"before the encounter.",
             f"{'start':19}  {'boss':26} {'result':6} {'pulls':7} {'Str':>4} {'Agi':>4} {'Sta':>4} {'Int':>4} "
             f"{'Spi':>4} {'armor':>6} {'spec':>5} {'talents':>7} {'HP':>6} {'SP':>4} {'AP':>5} {'mana':>5}  ratings"]
    prev, log = None, object()
    for enc in encounters:
        if enc.get("log") != log:
            log = enc.get("log")
            lines.append(f"{log}:")
        c, me = enc["combatant"], enc["me_at_start"] or {}
        s = c["stats"] if c else {}
        result = {True: "kill", False: "wipe"}.get(enc["kill"], "-")
        pulls = ",".join(str(i) for i in enc["pulls"]) or "-"
        ratings = _ratings_text(c)
        lines.append(
            f"{enc['start'][:19].replace('T', ' ')}  {(enc['name'] or '-')[:26]:26} {result:6} {pulls:7} "
            + " ".join(n(s.get(k), 4) for k in CI_STATS)
            + f" {n(c and c['armor'], 6)} {n(c and c['spec_id'], 5)} {n(c and c['talent_points'], 7)}"
            + f" {n(me.get('hp_max'), 6)} {n(me.get('sp'), 4)} {n(me.get('ap'), 5)} {n(me.get('mana_max'), 5)}"
            + ("  " + (ratings or "-") if c else "  no COMBATANT_INFO line for you"))
        if c and prev:
            ch = combatant_changes(prev, c)
            if ch:
                lines.append("    changed: " + "; ".join(ch))
        prev = c or prev
    return lines
