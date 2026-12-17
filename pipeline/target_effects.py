#!/usr/bin/env python3
"""How auras on a mob change the damage your hits deal to it, measured from combat logs.

    python pipeline/target_effects.py                                  # every log in the Logs folder and its archive
    python pipeline/target_effects.py --since 2026-12-06T20:00 --until 2026-12-07T01:00
    python pipeline/target_effects.py --logs <log file> --min-hits 10 --by-name

The combat log gives each hit's damage and a base figure from before the target's own modifiers: on a Twilight
Lieutenant under Shield Wall a Consecration tick reads base 20, damage 5. For every aura that was on a mob while your
non-crit hits landed on it (from any caster, by spell ID, or by name with --by-name), each hit under the aura is set
against the mean of the same ability's hits at the same base figure without it, and the log ratios are averaged over
those hits. Partial resists, blocks and absorbs are added back first. Hits on a mob under another aura listed in
constants.yaml (target_effects) are left out of both sides, so a listed effect doesn't show up as another aura's.
White swings are left out: their base comes before armor. Auras are followed as the export follows them
(fpl_logs.TargetAuras), so a killing blow counts under the auras the log removed just before it.

A listed aura is marked "listed" and printed whatever its sample, so its value can be checked. An unlisted aura with
a ratio well away from 1 is a candidate for the list. The standard error treats hits as independent, but hits in one
fight aren't, so z (the ratio's distance from 1 in standard errors) ranks candidates rather than proving them: on the
20 logs of 7 Nov - 9 Dec the unlisted auras with 200 hits or more lie between 0.98 and 1.02, with z up to 25
(Consecration's own debuff, 1.007 over 33,415 hits). Auras also travel together (a mob's own buffs, a group's
debuffs): before Defensive Stance was listed, Improved Blocking and Disarm on the same warrior mobs read 0.95 and
0.92. So list the aura that causes an effect, then run the survey again. An aura on every mob that takes one kind of
hit can't be measured on that kind: Consecration's own debuff is on each mob taking its main tick and on none taking
only the part past the first four targets. Small hits round to whole numbers, so their ratios are coarse.
"""
import argparse
import collections
import math
import sys

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common

from pipeline import fpl_logs

from pipeline import fpl_sv
from pipeline import combatlog_lines
HIT_EVENTS = ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD", "RANGE_DAMAGE")
PHYSICAL = 1
MIN_LOG_SD = 0.01       # the least spread of log(damage / base) a set of hits is taken to have (whole-number damage)


def collect(paths, me, t_from, t_to, by_name=False):
    """Your non-crit hits on hostile mobs: [(ability, base, damage with partials added back, aura keys on the mob)].
    An aura key is (spell id, name), or (name, name) with by_name."""
    hits = []
    for path in paths:
        tgt = fpl_logs.TargetAuras()
        stats = dict(bad_lines=0, events=collections.Counter(), unexpected_layout=collections.Counter())
        for e in combatlog_lines.iter_events(path, stats):
            if tgt.update(e):
                continue
            if e.src != me or e.ev not in HIT_EVENTS or not e.dst or not combatlog_lines.is_hostile_npc(e.dst,
                e.dst_flags):
                continue
            t = e.ts.timestamp()
            if t < t_from or t > t_to:
                continue
            d = combatlog_lines.damage_fields(e.sfx)
            if d["crit"] or not d["base"] or (d["school"] == PHYSICAL and e.ev != "DAMAGE_SHIELD"):
                continue
            full = (d["amount"] or 0) + (d["resisted"] or 0) + (d["blocked"] or 0) + (d["absorbed"] or 0)
            keys = frozenset(((name, name) if by_name else (sid, name))
                             for (sid, _src), name in tgt.held(e.dst).items())
            hits.append((e.spell_name, int(d["base"]), full, keys))
    return hits


def measure(hits, key, listed):
    """One aura's effect on the hits that landed while it was up. Each such hit is set against the mean of the same
    ability's hits at the same base figure without the aura, and the log ratios are averaged over the hits, so every
    hit with the aura counts once. Hits on a mob under another listed aura (listed(k) is not None) are left out of
    both sides. Returns dict(ratio, se, n_with, n_without, groups, abilities={ability: (ratio, hits)}), or None when
    no hit with the aura has at least two hits to compare against."""
    cells: collections.defaultdict[tuple[str, int], tuple[list[float], list[float]]]
    cells = collections.defaultdict(lambda: ([], []))
    for ability, base, full, keys in hits:
        if any(k != key and listed(k) is not None for k in keys):
            continue
        cells[(ability, base)][key in keys].append(full)
    logs = []
    by_ability: collections.defaultdict[str, list[float]] = collections.defaultdict(list)
    n_wo = groups = 0
    for (ability, base), (without, with_) in cells.items():
        if not with_ or len(without) < 2:
            continue
        m_wo = sum(without) / len(without)
        if m_wo <= 0:
            continue
        xs = [math.log(v / m_wo) for v in with_ if v > 0]
        if not xs:
            continue
        logs += xs
        by_ability[ability] += xs
        n_wo += len(without)
        groups += 1
    if not logs:
        return None
    m = sum(logs) / len(logs)
    sd = math.sqrt(sum((x - m) ** 2 for x in logs) / (len(logs) - 1)) if len(logs) > 1 else 0.0
    se_log = max(sd, MIN_LOG_SD) / math.sqrt(len(logs))
    abilities = {ab: (math.exp(sum(xs) / len(xs)), len(xs))
                 for ab, xs in sorted(by_ability.items(), key=lambda kv: -len(kv[1]))}
    return dict(ratio=math.exp(m), se=math.exp(m) * se_log, z=abs(m) / se_log, n_with=len(logs), n_without=n_wo,
                groups=groups, abilities=abilities)


def survey(hits, listed, min_hits):
    """Every aura seen on the mobs you hit, measured; listed ones always, others with at least min_hits hits under it.
    listed(key): None for an unlisted aura, else its multiplier in constants.yaml (0 when it has none). Sorted by how
    many standard errors the ratio is from 1, listed auras first."""
    seen = collections.Counter(k for *_, keys in hits for k in keys)
    rows = []
    for key, n in seen.items():
        mult = listed(key)
        if n < min_hits and mult is None:
            continue
        r = measure(hits, key, listed)
        if r is None:
            continue
        rows.append(dict(key=key, name=key[1], listed=mult is not None, listed_multiplier=mult or None, **r))
    rows.sort(key=lambda r: (not r["listed"], -r["z"]))
    return rows


def listed_lookup(consts, by_name):
    """listed(key) for survey(): the listed auras of constants.yaml's target_effects, by spell ID and by name."""
    cfg = fpl_logs.target_effects_config(consts)
    te = consts.get("target_effects") or {}
    mult_by_id = {int(k): v.get("multiplier") or 0 for k, v in (te.get("auras") or {}).items()}
    mult_by_name = {cfg["ids"][k]: m for k, m in mult_by_id.items() if cfg["ids"].get(k)}

    def listed(key):
        sid, name = key
        if not by_name and sid in mult_by_id:
            return mult_by_id[sid]
        if by_name and name in mult_by_name:
            return mult_by_name[name]
        return 0 if name in cfg["names"] else None
    return listed


def print_rows(rows, out, limit):
    """Print the aura table: damage ratio under each aura, its uncertainty, hits and the abilities behind it."""
    print(f"  {'aura':38s} {'ratio':>7} {'se':>6} {'z':>5} {'hits with':>9} {'groups':>6}  abilities", file=out)
    for r in rows[:limit] if limit else rows:
        label = f"{r['name']} ({r['key'][0]})" if r["key"][0] != r["name"] else r["name"]
        mark = (f"  listed x{r['listed_multiplier']:g}" if r["listed_multiplier"] is not None else "  listed") \
            if r["listed"] else ""
        abil = ", ".join(f"{k} {ratio:.2f} ({n})" for k, (ratio, n) in list(r["abilities"].items())[:3])
        print(f"  {label[:38]:38s} {r['ratio']:7.3f} {r['se']:6.3f} {r['z']:5.1f} {r['n_with']:9d} {r['groups']:6d}  "
              f"{abil}{mark}", file=out)


def main(argv=None):
    """Command line entry point."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--logs", nargs="+", help="combat log files (default: every log in the Logs folder and its archive "
                                              "that covers the window)")
    ap.add_argument("--since", help="hits at or after this local time, e.g. 2026-12-06T20:00")
    ap.add_argument("--until", help="hits at or before this local time")
    ap.add_argument("--min-hits", type=int, default=20, help="hits under an unlisted aura needed to print it (20)")
    ap.add_argument("--by-name", action="store_true",
                    help="group auras by name instead of spell ID (all ranks together)")
    ap.add_argument("--limit", type=int, default=40, help="rows to print (0 = all; 40)")
    ap.add_argument("--constants", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    consts = fpl_common.load_constants(args.constants)
    t_from = fpl_sv.epoch_of(args.since) if args.since else 0.0
    t_to = fpl_sv.epoch_of(args.until) if args.until else 4.0e9
    try:
        if t_from is None or t_to is None:
            raise fpl_common.Stop("--since and --until take a local time such as 2026-12-06T20:00")
        paths = fpl_logs.find_logs(consts, args.logs, t_from, t_to)
        if not paths:
            raise fpl_common.Stop("no combat log covers that window")
    except fpl_common.Stop as e:
        print(f"target_effects: {e}", file=sys.stderr)
        return 2
    hits = collect(paths, consts["character"]["guid"], t_from, t_to, args.by_name)
    print(f"{len(hits)} non-crit hits on hostile mobs from {len(paths)} log(s), white swings left out")
    rows = survey(hits, listed_lookup(consts, args.by_name), args.min_hits)
    print("Damage on hits with the aura / without it (same ability and base figure; listed auras first):")
    print_rows(rows, sys.stdout, args.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
