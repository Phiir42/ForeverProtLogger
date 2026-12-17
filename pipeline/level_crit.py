"""Crit chance by enemy level gap, against the character sheet, from combat logs.

For each of your attacks of one kind (white swings by default) on a creature, the enemy's level comes from the
advanced log block and yours from the snapshots taken within 6 hours on either side (both must agree), else from
your COMBATANT_INFO talent points + 9. Where a snapshot taken up to 6 hours before shows the sheet, the expected
crit chance is that sheet's GetCritChance (or Holy GetSpellCritChance with --basis holy) with the snapshot's crit
buffs taken off and the buffs on you at the attack's time put back. Buffs are followed through the log's aura
events on you; one the log never mentions keeps its snapshot state until the snapshot's remaining time ends.

pull_rules.formula_table adds LEVEL_CRIT_PER_POINT per point of skill difference (5 a level). This script prints
the fit of that slope, against the sheet and within each log, and a table by gap.

    .venv\\Scripts\\python.exe pipeline\\level_crit.py <log> [<log> ...] [--kind "Holy Strike"] [--basis holy]
"""
import argparse
import bisect
import collections
import math
import statistics
import time
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from model import pull_rules
from pipeline import fpl_sv as sv
from pipeline import combatant_info
from pipeline import combatlog_lines
from pipeline.fpl_buffs import UnknownBuffs, buff_sum, classify_auras

SAME_SESSION = 6 * 3600
KINDS = ("white", "Holy Strike", "Seal of Fury", "Judgement of Fury", "Consecration", "Exorcism", "Hammer of Wrath")
ATTACKS = ("SWING_DAMAGE", "SWING_MISSED", "SPELL_DAMAGE", "SPELL_MISSED", "SPELL_PERIODIC_DAMAGE",
           "SPELL_PERIODIC_MISSED")
AURAS = ("SPELL_AURA_APPLIED", "SPELL_AURA_REMOVED", "SPELL_AURA_REFRESH")


def epoch(ts):
    return time.mktime(ts.timetuple()) + ts.microsecond / 1e6


def _mob_level(e, level):
    if e.adv and e.adv[combatlog_lines.A_GUID].startswith("Creature-"):
        try:
            level[e.adv[combatlog_lines.A_GUID]] = int(e.adv[combatlog_lines.A_LEVEL])
        except ValueError:
            pass


def read_log(path, me, kind):
    """(attacks, aura events on you, your COMBATANT_INFO rows) of one log. An attack is [epoch, enemy level or
    None, crit 0/1]; an aura event (epoch, spell ID, 1 on or 0 off); a COMBATANT_INFO row (epoch, talent points)."""
    stats: dict = collections.defaultdict(collections.Counter)
    level: dict[str, int] = {}
    attacks: list[list] = []
    auras, info = [], []
    for e in combatlog_lines.iter_events(str(path), stats):
        _mob_level(e, level)
        if e.ev == "COMBATANT_INFO":
            if me in e.raw:
                try:
                    r = combatant_info.parse_combatant_info(e.raw)
                except ValueError:
                    continue
                if r["guid"] == me:
                    info.append((epoch(e.ts), r["talent_points"]))
        elif e.src == me and e.dst.startswith("Creature-") and e.ev in ATTACKS:
            if ("white" if e.ev.startswith("SWING") else e.spell_name) != kind:
                continue
            if e.ev.endswith("DAMAGE"):
                crit = combatlog_lines.damage_fields(e.sfx)["crit"]
            else:
                # a crit that a block or an absorb took whole is logged as a miss with the critical flag
                crit = combatlog_lines.miss_fields(e.sfx)["miss_type"] in ("BLOCK",
                    "ABSORB") and len(e.sfx) > 4 and e.sfx[4] == "1"
            attacks.append([epoch(e.ts), e.dst, int(crit)])
        elif e.dst == me and e.ev in AURAS and e.spell_id:
            auras.append((epoch(e.ts), e.spell_id, int(e.ev != "SPELL_AURA_REMOVED")))
    for a in attacks:
        a[1] = level.get(a[1])
    return attacks, sorted(auras), info


def sheet_bases(snaps, consts, buff_info, basis):
    """{snapshot id: (crit with its crit buffs off, {spell ID: expiry epoch})} and {spell ID: (name, crit points)}
    for the buffs that change crit: crit_pct, Agility and Blessing of Kings' share of Agility (melee only)."""
    per_agi = consts["conversions"].get("AGI_PER_CRIT", 20)
    effect, bases = {}, {}
    for s in snaps:
        st = s["stats"]
        crit = sv.saved_num(st.get("GetCritChance")) if basis == "melee" else \
            sv.saved_num(sv.lua_array_value(st.get("GetSpellCritChance"), 2))
        agi = sv.unit_stat(st, 1)
        try:
            auras = classify_auras(s, consts, buff_info)
        except UnknownBuffs:
            continue
        if crit is None or agi is None:
            continue
        mult = 1.0
        for b in auras:
            mult *= b["effects"].get("stat_mult", 1.0)
        own_agi = agi / mult - buff_sum(auras, "agi")
        for b in auras:
            e = b["effects"]
            points = e.get("crit_pct", 0)
            if basis == "melee":
                points += (e.get("agi", 0) + (e.get("stat_mult", 1.0) - 1) * own_agi) / per_agi
            if b.get("spell_id") and points:
                effect[b["spell_id"]] = (b["name"], points)
        until = {}
        for a in sv.as_list(s.get("auras")):
            if isinstance(a, dict) and a.get("spell_id"):
                left = a.get("v_remaining")
                until[a["spell_id"]] = (math.inf if not a.get("duration") else
                                        s["time"] + (left if isinstance(left, (int, float)) else a["duration"]))
        bases[s["id"]] = (crit - sum(effect.get(b.get("spell_id"), ("", 0))[1] for b in auras), until)
    return bases, effect


def _expected_crit(base, until, effect, by_spell, t):
    expected = base
    for sid, (_, points) in effect.items():
        ev = by_spell.get(sid)
        k = bisect.bisect_right(ev, (t, 9)) - 1 if ev else -1
        on = ev[k][1] if ev and k >= 0 else int(until.get(sid, 0) >= t)
        expected += points * on
    return expected


def collect(paths, me, kind, snaps, bases, effect):
    """Rows (log, epoch, enemy level, your level, crit, expected % or None)."""
    times = [s["time"] for s in snaps]
    rows = []
    for path in paths:
        attacks, auras, info = read_log(path, me, kind)
        by_spell = collections.defaultdict(list)
        for t, sid, on in auras:
            by_spell[sid].append((t, on))
        for t, mob, crit in attacks:
            if not mob or mob <= 0:
                continue
            i = bisect.bisect_right(times, t) - 1
            near = [sv.level_of(snaps[j]) for j in (i, i + 1)
                    if 0 <= j < len(snaps) and abs(times[j] - t) < SAME_SESSION]
            mine = near[0] if near and len(set(near)) == 1 else None
            if mine is None and info:
                c = min(info, key=lambda r: abs(r[0] - t))
                mine = c[1] + 9 if abs(c[0] - t) < 3 * 3600 else None
            expected = None
            if i >= 0 and t - times[i] < SAME_SESSION and snaps[i]["id"] in bases and sv.level_of(snaps[i]) == mine:
                base, until = bases[snaps[i]["id"]]
                expected = _expected_crit(base, until, effect, by_spell, t)
            rows.append((Path(path).stem, t, mob, mine, crit, expected))
    return rows


def within_logs(rows):
    """Slope of crit on skill points within each (log, your level), pooled: crit per point and its error."""
    groups = collections.defaultdict(list)
    for r in rows:
        groups[(r[0], r[3])].append(r)
    sxx = sxy = var = 0.0
    for q in groups.values():
        xs = [5 * (r[3] - r[2]) for r in q]
        ys = [r[4] for r in q]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        for x, y in zip(xs, ys):
            sxx += (x - mx) ** 2
            sxy += (x - mx) * (y - my)
            var += (x - mx) ** 2 * my * (1 - my)
    return (100 * sxy / sxx, 100 * math.sqrt(var) / sxx) if sxx else (None, None)


def _pct(c, n):
    """c of n as a percent ± one binomial standard error."""
    p = c / n
    return f"{100 * p:.1f} ± {100 * math.sqrt(p * (1 - p) / n):.1f}"


def report(rows, per_point):
    """Lines on how the enemies' crit chance on you changes with the level gap: the slope within each log for all gaps
    and for enemies at or below your level, and the fit against the sheet's crit chance."""
    known = [r for r in rows if r[3]]
    lines = [f"{len(rows)} attacks, {len(known)} with your level known."]
    for label, sel in (("all gaps", known), ("enemy at or below your level", [r for r in known if r[3] >= r[2]])):
        k, se = within_logs(sel)
        if k is not None:
            lines.append(f"Within each log, {label}: {k:+.4f} ± {se:.4f} crit points per skill point")
    lines += _sheet_fit(known, per_point)
    lines += _gap_table(known, per_point)
    lines += _log_table(known)
    return "\n".join(lines)


def _sheet_fit(known, per_point):
    """The fit of crits against the sheet crit chance plus a per-point rule."""
    lines = []
    sheet = [r for r in known if r[5] is not None]
    if sheet:
        den = sum((5 * (r[3] - r[2])) ** 2 for r in sheet)
        k = sum((r[4] - r[5] / 100) * 5 * (r[3] - r[2]) for r in sheet) / den
        se = math.sqrt(sum((5 * (r[3] - r[2])) ** 2 * (r[5] / 100) * (1 - r[5] / 100) for r in sheet)) / den
        lines.append(f"Against the sheet ({len(sheet)} attacks): {100 * k:+.4f} ± {100 * se:.4f} per skill point; "
                     f"{sum(r[4] for r in sheet)} crits, the sheet gives {sum(r[5] for r in sheet) / 100:.1f}, "
                     f"the sheet "
                     f"+ {per_point} per point "
                     f"{sum(r[5] / 100 + per_point / 100 * 5 * (r[3] - r[2]) for r in sheet):.1f}")
    return lines


def _gap_table(known, per_point):
    """Crit rate by level gap against the sheet."""
    lines = []
    lines += ["", "| Gap (your level − enemy's) | Attacks | Crit % | With a sheet | Crits | Sheet | Sheet + rule |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for lo, hi, label in ((-99, -1, "enemy higher"), (0, 0, "0"), (1, 2, "1–2"), (3, 5, "3–5"), (6, 10, "6–10"),
                          (11, 20, "11–20"), (21, 99, "21+")):
        q = [r for r in known if lo <= r[3] - r[2] <= hi]
        if not q:
            continue
        s = [r for r in q if r[5] is not None]
        tail = (f"{len(s)} | {sum(r[4] for r in s)} | {sum(r[5] for r in s) / 100:.1f} | "
                f"{sum(r[5] / 100 + per_point / 100 * 5 * (r[3] - r[2]) for r in s):.1f}") if s else " | | | "
        lines.append(f"| {label} | {len(q)} | {_pct(sum(r[4] for r in q), len(q))} | {tail} |")
    return lines


def _log_table(known):
    """Crit rate per log and your level, for groups of at least 100 attacks."""
    lines = []
    lines += ["", "| Log | Your level | Attacks | Enemy level (median) | Crit % |", "|---|---:|---:|---:|---:|"]
    groups = collections.defaultdict(list)
    for r in known:
        groups[(r[0], r[3])].append(r)
    for (log, mine), q in sorted(groups.items()):
        if len(q) >= 100:
            lines.append(f"| {log} | {mine} | {len(q)} | {statistics.median(r[2] for r in q):.0f} | "
                         f"{_pct(sum(r[4] for r in q), len(q))} |")
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", type=Path, nargs="+")
    parser.add_argument("--kind", default="white", choices=KINDS)
    parser.add_argument("--basis", default="melee", choices=("melee", "holy"),
                        help="sheet crit to compare with: melee (GetCritChance) or Holy spell crit")
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--guid")
    args = parser.parse_args()
    consts = fpl_common.load_constants()
    db = sv.load_sv(args.sv or consts["paths"]["saved_variables"])
    me = args.guid or consts.get("character", {}).get("guid")
    snaps = [s for s in sv.snapshots(db) if s.get("complete") and s.get("stats") and s.get("time")]
    bases, effect = sheet_bases(snaps, consts, db.get("buff_info") or {}, args.basis)
    rows = collect(args.logs, me, args.kind, snaps, bases, effect)
    print(f"{args.kind} against the {args.basis} sheet. Crit buffs followed: "
          + (", ".join(f"{n} {p:+.2f}" for n, p in effect.values()) or "none"))
    print(report(rows, pull_rules.LEVEL_CRIT_PER_POINT))


if __name__ == "__main__":
    main()
