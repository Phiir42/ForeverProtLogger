"""Check shield amounts, ordering and mana payments against all local native sessions."""
from collections import Counter, defaultdict
import json

import fpl_common

import fpl_logs
import combatlog_lines
import rotation_observations as ro

LF, BULWARK = "Light's Fury", "Templar's Bulwark"


def measure(events, me):  # noqa: C901
    """(counts, payments, grants by zone and level) from one combat log for Light's Fury and Templar's Bulwark:
    grants, their pairing with Seal of Fury hits, absorbed amounts and the mana each cast paid."""
    counts = Counter()
    last_hit = last_cast = last_refund = last_payment = None
    payments = defaultdict(Counter)
    pools = {}
    zone = "unknown"
    grants = defaultdict(Counter)
    split = defaultdict(list)
    for e in events:
        if e.ev == "COMBAT_LOG_VERSION":
            pools.clear()
            last_hit = last_cast = last_refund = last_payment = None
        if e.ev == "ZONE_CHANGE" and len(e.row) > 2:
            zone = e.row[2]
        if e.src != me and e.dst != me:
            continue
        name = e.spell_name
        if e.src == me and name == "Seal of Fury" and e.ev == "SPELL_DAMAGE":
            last_hit = (e.t, combatlog_lines.damage_fields(e.sfx)["amount"],
                        e.adv[combatlog_lines.A_LEVEL] if e.adv and e.adv[combatlog_lines.A_GUID] == e.dst else "?")
        if e.src == me and e.dst == me and name in (LF, BULWARK) and len(e.sfx) >= 2:
            amount = combatlog_lines.log_num(e.sfx[1])
            if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
                counts[name + " grants"] += 1
                pools[name] = (e.t, amount)
                # A short pairing window excludes stale hits. One hit can explain only one grant.
                if name == LF and last_hit and 0 <= e.t - last_hit[0] <= .1 and last_hit[1]:
                    kind = "refresh" if e.ev.endswith("REFRESH") else "apply"
                    counts[kind + " paired"] += 1
                    group = grants[zone, last_hit[2]]
                    group["hits"] += 1
                    group["damage"] += last_hit[1]
                    group["shield"] += amount
                    group["exact"] += amount == last_hit[1]
                    if amount == last_hit[1]:
                        counts[kind + " exact"] += 1
                    if abs(amount - last_hit[1] / 2) <= .5:
                        counts[kind + " half"] += 1
                    last_hit = None
            elif e.ev == "SPELL_AURA_REMOVED" and name in pools:
                at, remaining = pools.pop(name)
                counts[name + " removals"] += 1
                counts[name + " conserved"] += remaining == amount
                if amount > 0:
                    counts[name + " nonempty"] += 1
                    counts[name + " timed"] += abs(e.t - at - (8 if name == BULWARK else 10)) < .2
        if name == BULWARK and e.src == me and e.ev == "SPELL_CAST_SUCCESS" and e.adv:
            counts["bulwark casts"] += 1
            if BULWARK in pools and abs(e.t - pools[BULWARK][0]) <= .1:
                counts["bulwark paired"] += 1
                counts["bulwark max HP"] += pools[BULWARK][1] == combatlog_lines.log_num(e.adv[combatlog_lines.A_HPMAX])
            if last_cast is not None:
                counts["shortest gap ms"] = min(counts.get("shortest gap ms", float("inf")),
                                                round(1000*(e.t-last_cast)))
            last_cast = e.t
        absorb = ro.shield_absorb(e, me)
        if absorb:
            shield, value, melee = absorb
            counts[shield + (" melee" if melee else " other")] += value
            split[e.t, e.src, melee].append(shield)
            if shield in pools:
                at, remaining = pools[shield]
                pools[shield] = at, remaining - value
        mana, cap = ro._mana(e, me)
        if e.ev in ro.ENERGIZE_EVENTS and e.dst == me:
            last_payment = None
            if name == "Shield Specialization" and cap:
                if last_refund is not None:
                    counts["refund gaps"] += 1
                    counts["refund under 2.95s"] += e.t - last_refund < 2.95
                last_refund = e.t
                total = sum(combatlog_lines.log_num(x) for x in e.sfx[:2])
                counts["refunds"] += 1
                counts["four percent"] += abs(total - .04 * cap) <= 1
        if mana is not None:
            if last_payment:
                at, before, maximum, cost, spell = last_payment
                # A quarter-second interval reduces the chance of an intervening regeneration tick
                # but cannot rule it out. This judgement affects only the audit.
                if cap == maximum and 0 < e.t - at <= .25 and mana < before:
                    payments[spell][round((before - mana) / cost, 2)] += 1
            last_payment = None
            if (e.ev == "SPELL_CAST_SUCCESS" and e.src == me
                and combatlog_lines.log_num(e.adv[combatlog_lines.A_COST]) > 0):
                last_payment = e.t, mana, cap, combatlog_lines.log_num(e.adv[combatlog_lines.A_COST]), name
    for order in split.values():
        if len(order) == 2 and set(order) == {LF, BULWARK}:
            counts["split hits"] += 1
            counts["Light first"] += order[0] == LF
    return counts, payments, [dict(zone=z, level=l, **v) for (z,l),v in grants.items()]


def main():
    cfg = fpl_common.load_constants()
    files = fpl_logs.find_logs(cfg, None, 0, float("inf"))
    rows = []
    for path in files:
        stats = dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)
        counts, payments, grants = measure(combatlog_lines.iter_events(path, stats), cfg["character"]["guid"])
        rows.append(dict(log=path.split("WoWCombatLog-")[-1], counts=counts, payments=payments,
                         grants=grants, bad_lines=stats["bad_lines"]))
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
