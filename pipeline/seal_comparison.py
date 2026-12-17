"""Seal of Fury against Seal of Light and Seal of Justice on the recorded pulls of each trash band, and Blessing of
Sacrifice measured from the party damage in combat logs.

The seals run through seal_check: every qualifying pull of the band with the group healer, the
band's installed order with Fury's place taken by the other seal (see SEAL_VARIANTS). Blessing of Sacrifice is not
simulated: it moves damage from a party member to you, and the simulator tracks only your health, so the logs give
what it would have moved (sacrifice_rows).

Usage (from the repository root on the PC):
    .venv\\Scripts\\python.exe pipeline\\seal_comparison.py --inputs inputs\\auto\\<export>.json --out inputs\\seals.md
    .venv\\Scripts\\python.exe pipeline\\seal_comparison.py --logs "<Logs>\\WoWCombatLog-12*.txt" --out
    inputs\\sacrifice.md
"""
import argparse
import collections
import glob
import re
from dataclasses import replace
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import live_encounters as le
from model import model_modes
from pipeline import combatlog_lines
from model import pull_sim as ps
from pipeline import rotation_cumulative
from pipeline import rotation_character as rt
from pipeline import rotation_cumulative as history

# Seals compared with Seal of Fury (seal_check): Fury's place taken by Seal of Light ("light") or Seal of Justice
# ("justice"), Seal of Light and its Judgement ahead of Fury on each new target ("light opener"), or Seal of Light
# ahead of everything while your health is under le.LOW_HEALTH and Fury otherwise ("light low").
SEAL_VARIANTS = ("light", "light opener", "light low", "justice")
SEAL_RUNS = 4


def seal_setup(ch):
    """{field: value} for pull_sim.Setup and {name: Spell} for the learned Seal of Light and Seal of Justice, read
    from their tooltips; a seal whose tooltip lacks a number is left out."""
    spells, fields = {}, {}
    known = ch.spells or {}
    light = known.get(ps.LIGHT) or {}
    text = light.get("tooltip") or ""
    seal_heal = re.search(r"chance to heal the Paladin for (\d+)", text)
    judged_heal = re.search(r"chance of healing the attacker for (\d+)", text)
    if light.get("mana_cost") and seal_heal and judged_heal:
        spells[ps.LIGHT] = ps.Spell(cost=light["mana_cost"], gcd=le.replay.GCD)
        fields.update(light_seal_heal=float(seal_heal[1]), light_judged_heal=float(judged_heal[1]))
        seconds = re.search(r"judge an enemy for (\d+(?:\.\d+)?) sec", text)
        if seconds:
            fields["light_seconds"] = float(seconds[1])
    justice = known.get(ps.JUSTICE_SEAL) or {}
    stun = re.search(r"chance to stun for (\d+(?:\.\d+)?) sec", justice.get("tooltip") or "")
    if justice.get("mana_cost") and stun:
        spells[ps.JUSTICE_SEAL] = ps.Spell(cost=justice["mana_cost"], gcd=le.replay.GCD)
        fields["justice_stun_seconds"] = float(stun[1])
    return spells, fields


def with_seal(order, variant):
    """The order for a SEAL_VARIANTS entry. The addon has no such orders."""
    if variant in ("light opener", "light low"):
        return (ps.LIGHT,) + tuple(n for n in order if n != ps.LIGHT)
    seal = ps.LIGHT if variant == "light" else ps.JUSTICE_SEAL
    if ps.FURY in order:
        return tuple(seal if n == ps.FURY else n for n in order)
    return order + (seal,)


def seal_check(full, key, mana_value, seed, spells, fields):
    """Seal of Fury against SEAL_VARIANTS on every qualifying pull with the group healer. Under Light or Justice the
    pull opens with that seal up where it would open with Fury, as a paladin who chose it would seal before the
    pull. The pick follows the order's objective (exorcism_choice): another seal replaces Fury only when Fury takes
    more damage than le.TOLERANCE past the least, or the other adds more than le.TOLERANCE of net threat."""
    order, reserve = key
    rows = [le.measure(full, key, mana_value, SEAL_RUNS, seed)]
    used = []
    for variant in SEAL_VARIANTS:
        seal = ps.JUSTICE_SEAL if variant == "justice" else ps.LIGHT
        if seal not in spells:
            continue
        cases = []
        for w, (sheet, enc, start) in full:
            sheet = replace(sheet, spells={**sheet.spells, **spells}, **fields)
            if variant in ("light", "justice") and start.seal == ps.FURY:
                start = replace(start, seal=seal)
            cases.append((w, (sheet, enc, start)))
        below = {ps.LIGHT: le.LOW_HEALTH} if variant == "light low" else None
        rows.append(le.measure(cases, (with_seal(order, variant), reserve), mana_value, SEAL_RUNS, seed, below))
        used.append(variant)
    best = le.exorcism_choice(rows) if len(rows) > 1 else None
    pick = "fury" if best is None else used[rows.index(best) - 1]
    return dict(rows=rows, variants=("fury", *used), pick=pick, pulls=len(full), runs=SEAL_RUNS)


BANDS = ("1 attacker", "2-4 attackers", "5+ attackers")
# Blessing of Sacrifice rank 3 (spell 6940, level 46, snapshot 206 tooltip): 45 damage of each hit on the target
# goes to the caster for 30 s. The tooltip does not say whether your armor or block applies to the moved part; the
# rows count it whole.
SACRIFICE_PER_HIT = 45.0
GAP = 8.0           # s without your combat with a hostile creature that ends a pull
DAMAGE = frozenset({"SWING_DAMAGE", "RANGE_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE"})
MANA_VALUE = 2.27   # threat per mana, as rotation_cumulative prices mana spent


def installed_order(text, band):
    """(order, reserve) of a band in RotationData.lua text, or None."""
    m = re.search(r'\["label"\]="' + re.escape(band) + r'",.*?\["priority"\]=\{(.*?)\},.*?'
                  r'\["reserve_shield"\]=(true|false)', text, re.S)
    return (tuple(re.findall(r'"([^"]+)"', m[1])), m[2] == "true") if m else None


def seal_rows(ch, sessions, rotation_text, bands=BANDS, seed=11_000_000):
    """{band: seal_check result, with per-pull heals and stuns of each variant from two runs a pull}."""
    weighted = history.weigh(sessions, ch.char["LEVEL"])
    spells, fields = seal_setup(ch)
    out = {}
    for band in bands:
        finite = le.finite_setup(ch, weighted, band)
        key = installed_order(rotation_text, band)
        if finite is None or key is None:
            continue
        summary, fight, base = finite
        cases = le.qualifying_cases(weighted, band, summary, fight, base)
        if not cases:
            continue
        order = tuple(n for n in key[0] if n in base.spells)
        res = seal_check(cases, (order, key[1]), MANA_VALUE, seed, spells, fields)
        res["order"] = order
        res["effects"] = [effects(cases, order, key[1], variant, spells, fields) for variant in res["variants"]]
        out[band] = res
    return out


def effects(cases, order, reserve, variant, spells, fields):
    """Mean effective Seal of Light and Judgement of Light healing and Seal of Justice stuns per pull."""
    names = (ps.LIGHT, "Judgement of Light")
    total = dict.fromkeys(names, 0.0)
    stuns = n = 0.0
    if variant == "fury":
        return dict(total, stuns=0.0)
    seal = ps.JUSTICE_SEAL if variant == "justice" else ps.LIGHT
    for w, (sheet, enc, start) in cases:
        sheet = replace(sheet, spells={**sheet.spells, **spells}, **fields)
        if variant in ("light", "justice") and start.seal == ps.FURY:
            start = replace(start, seal=seal)
        policy = le.replay.policy_for(with_seal(order, variant), reserve, sheet.spells)
        policy.below = {ps.LIGHT: le.LOW_HEALTH} if variant == "light low" else {}
        for r in ps.simulate(sheet, enc, start, policy, runs=2, seed=5):
            for name in names:
                total[name] += w * (r.healing.get(name, 0.0) - r.healing.get(name + "_over", 0.0))
            stuns += w * r.counts.get("seal_stuns", 0)
            n += w
    return dict({k: v / n for k, v in total.items()}, stuns=stuns / n)


def burden_rates(ch, sessions, rotation_text, runs=10, seed=8_000_000):
    """The healer's mana per maximum health of damage you take and per maximum health at your lowest point, per
    band and pooled over the pack bands (live_encounters.LOWEST_RATE, TAKEN_RATE): each band's installed order on its
    qualifying pulls, with the healer as measured and starting each heal at LOWEST_SHIFT of its threshold."""
    weighted = history.weigh(sessions, ch.char["LEVEL"])
    lines, pool = [], [0.0] * 5
    for band in BANDS:
        finite = le.finite_setup(ch, weighted, band)
        key = installed_order(rotation_text, band)
        if finite is None or key is None:
            continue
        summary, fight, base = finite
        cases = le.qualifying_cases(weighted, band, summary, fight, base)
        if not cases:
            continue
        policy = le.replay.policy_for(tuple(n for n in key[0] if n in base.spells), key[1], base.spells)
        hp = base.char["HP"]
        mana, low, taken = le.healer_runs(cases, policy, seed, runs)
        mana2, low2, _ = le.healer_runs(cases, policy, seed, runs, le.LOWEST_SHIFT)
        lines.append(f"| {band} | {len(cases)} | {mana / (taken / hp):.3f} | "
                     f"{(mana2 - mana) / ((low2 - low) / hp):.3f} |")
        if band != BANDS[0]:
            for k, v in enumerate((mana, mana2, low / hp, low2 / hp, taken / hp)):
                pool[k] += len(cases) * v
    mana, mana2, low, low2, taken = pool
    head = ["# Healer mana rates", "", "| Band | Pulls | Pool per maximum health taken | Pool per maximum health "
            "at your lowest |", "| --- | ---: | ---: | ---: |"]
    tail = [f"| Packs pooled | | {mana / taken:.3f} | {(mana2 - mana) / (low2 - low):.3f} |"] if taken else []
    return "\n".join(head + lines + tail) + "\n"


def seal_report(rows):
    lines = ["# Seal of Fury against Seal of Light and Seal of Justice", "",
             "Each band's installed order on its qualifying recorded pulls with the group healer. Percentages are "
             "against Seal of Fury. Lowest health is the mean over pulls of your lowest health as a share of "
             "maximum, with its standard error.", ""]
    for band, res in rows.items():
        base = res["rows"][0]
        lines += [f"## {band}", "", f"{res['pulls']} pulls, {res['runs']} runs each. Order: "
                  f"{' > '.join(res['order'])}. Pick under the order's objective: {res['pick']}.", "",
                  "| Seal | Lowest health | Damage taken | Threat per s | Damage per s | Mana per pull | "
                  "Light heals per pull | Justice stuns per pull |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for variant, r, e in zip(res["variants"], res["rows"], res["effects"]):
            lines.append(
                f"| {variant} | {100 * r['lowest']:.1f}% ± {100 * r['lowest_se']:.1f} | "
                f"{r['taken']:.0f} ({100 * (r['taken'] / base['taken'] - 1):+.1f}%) | "
                f"{r['threat']:.1f} ({100 * (r['threat'] / base['threat'] - 1):+.1f}%) | "
                f"{r['dps']:.1f} ({100 * (r['dps'] / base['dps'] - 1):+.1f}%) | {r['spend']:.0f} | "
                f"{e[ps.LIGHT] + e['Judgement of Light']:.0f} | {e['stuns']:.2f} |")
        lines.append("")
    return "\n".join(lines)


def sacrifice_rows(paths, me):
    """Per grouped pull: your damage taken and, for each other party member, enemy hits, their damage and the part
    SACRIFICE_PER_HIT would have moved to you. A pull is your combat with hostile creatures; GAP ends it."""
    pulls = []
    for path in paths:
        stats = dict(events=collections.Counter(), bad_lines=0, unexpected_layout=collections.Counter())
        cur = last = None
        for e in combatlog_lines.iter_events(path, stats):
            if e.ev not in DAMAGE:
                continue
            if (e.src == me and combatlog_lines.is_hostile_npc(e.dst, e.dst_flags)) or \
                    (e.dst == me and combatlog_lines.is_hostile_npc(e.src, e.src_flags)):
                if cur is None or e.t - last >= GAP:
                    cur = dict(taken=0.0, hits=collections.Counter(), damage=collections.Counter(),
                               moved=collections.Counter(), names={})
                    pulls.append(cur)
                last = e.t
            if cur is None or e.t - last >= GAP or not combatlog_lines.is_hostile_npc(e.src, e.src_flags):
                continue
            amount = combatlog_lines.damage_fields(e.sfx)["amount"] or 0.0
            if e.dst == me:
                cur["taken"] += amount
            elif e.dst.startswith("Player-") and combatlog_lines.flag(e.dst_flags) & 0x6:   # party or raid affiliation
                cur["hits"][e.dst] += 1
                cur["damage"][e.dst] += amount
                cur["moved"][e.dst] += min(SACRIFICE_PER_HIT, amount)
                cur["names"][e.dst] = e.dst_name.split("-")[0]
    return [p for p in pulls if p["names"]]


def sacrifice_report(pulls):
    taken = sum(p["taken"] for p in pulls)
    most = sum(max(p["moved"].values()) for p in pulls)
    by = collections.defaultdict(lambda: [0, 0, 0.0, 0.0])
    for p in pulls:
        for g, name in p["names"].items():
            row = by[name]
            row[0] += 1
            row[1] += p["hits"][g]
            row[2] += p["damage"][g]
            row[3] += p["moved"][g]
    lines = ["# Blessing of Sacrifice from the logs", "",
             f"{len(pulls)} pulls in which an enemy hit another party member. You took {taken:,.0f} in them. "
             f"Blessing of Sacrifice on the most-hit member of each pull would have moved {most:,.0f} to you "
             f"({100 * most / taken:.1f}% more damage taken).", "",
             "| Party member | Pulls hit | Hits | Damage | Per hit | Moved to you | Share of theirs | Share of yours |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, (n, hits, damage, moved) in sorted(by.items(), key=lambda kv: -kv[1][2]):
        lines.append(f"| {name} | {n} | {hits} | {damage:,.0f} | {damage / hits:.0f} | {moved:,.0f} | "
                     f"{100 * moved / damage:.1f}% | {100 * moved / taken:.1f}% |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--inputs", help="export JSON whose sheet and spellbook the seal comparison uses")
    ap.add_argument("--rotation-data", default="inputs/auto/RotationData.lua",
                    help="RotationData.lua whose band orders the seals replace Fury in")
    ap.add_argument("--history", default="inputs/auto/dungeon-history.json", help="dungeon history of recorded pulls")
    ap.add_argument("--band", action="append", choices=BANDS, help="band to compare (repeatable; default all three)")
    ap.add_argument("--logs", action="append", help="combat log glob for the Blessing of Sacrifice rows (repeatable)")
    ap.add_argument("--rates", action="store_true",
                    help="with --inputs, also measure the healer mana rates behind the survival cost")
    ap.add_argument("--out", help="write the report here instead of printing it")
    args = ap.parse_args(argv)
    c = fpl_common.load_constants()
    me = c["character"]["guid"]
    parts = []
    if args.inputs:
        ch = rt.Character(model_modes.load_inputs(args.inputs), fpl_sv.load_sv(c["paths"]["saved_variables"]), c)
        sessions = rotation_cumulative.planning_sessions(Path(args.history), me)
        rows = seal_rows(ch, sessions, Path(args.rotation_data).read_text(encoding="utf-8"),
                         tuple(args.band or BANDS))
        parts.append(seal_report(rows))
        if args.rates:
            parts.append(burden_rates(ch, sessions, Path(args.rotation_data).read_text(encoding="utf-8")))
    if args.logs:
        paths = sorted({p for pattern in args.logs for p in glob.glob(pattern)})
        parts.append(sacrifice_report(sacrifice_rows(paths, me)))
    if not parts:
        ap.error("give --inputs, --logs or both")
    text = "\n".join(parts)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
