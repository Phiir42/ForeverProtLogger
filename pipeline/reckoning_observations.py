"""Measure Reckoning's proc chances from combat logs: procs per block and per critical hit taken, by talent rank."""
import collections
import math
import os

import combatant_info

import combatlog_lines
LOCKOUT_S = 1.5
RECKONING_NODE = 105627
HIT_EVENTS = ("SWING_DAMAGE", "SPELL_DAMAGE", "RANGE_DAMAGE")
MISS_EVENTS = ("SWING_MISSED", "SPELL_MISSED", "RANGE_MISSED")


def name_of(full):
    """A combat log unit name without its realm suffix."""
    return full.split("-", 1)[0]


def taken(e):
    """'crit', 'block', 'absorb' or None for a hostile attack that reached you."""
    if e.ev in HIT_EVENTS:
        d = combatlog_lines.damage_fields(e.sfx)
        return "crit" if d["crit"] else "block" if d["blocked"] else None
    if e.ev in MISS_EVENTS:
        miss = e.sfx[0] if e.sfx else None
        if miss == "BLOCK":
            return "block"
        if miss == "ABSORB":
            return "crit" if combatlog_lines.miss_fields(e.sfx).get("crit") else "absorb"
    return None


def measure(path, player, window=0.06):  # noqa: C901
    """Counts for one log, by Reckoning rank: eligible blocks, crits taken, procs credited to each, unattributed
    procs."""
    stats = {"events": collections.Counter(), "bad_lines": 0, "unexpected_layout": collections.Counter()}
    me = None
    segments = [collections.Counter()]          # counts between COMBATANT_INFO lines
    ranks = []                                  # Reckoning rank at each COMBATANT_INFO, in order
    pending = []                                # [time, kind, credited] of recent qualifying hits
    last_block_proc = -1e9
    first = None
    for e in combatlog_lines.iter_events(path, stats):
        if first is None:
            first = e.ts
        if e.ev == "COMBATANT_INFO":
            try:
                info = combatant_info.parse_combatant_info(e.raw)
            except ValueError:
                continue
            if me is not None and info["guid"] != me:
                continue
            if me is None:
                continue                           # can't tell yet whose it is; the player shows up first
            rank = next((t["rank"] for t in info["talents"] if t["node_id"] == RECKONING_NODE), 0)
            ranks.append(rank)
            segments.append(collections.Counter())
            continue
        if me is None:
            for guid, name in ((e.src, e.src_name), (e.dst, e.dst_name)):
                if guid.startswith("Player-") and name_of(name) == player:
                    me = guid
            if me is None:
                continue
        if e.dst != me:
            continue
        out = segments[-1]
        if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_APPLIED_DOSE") and e.spell_name == "Reckoning":
            live = [p for p in pending if not p[2] and 0 <= e.t - p[0] <= window]
            pick = next((p for p in reversed(live) if p[1] == "crit"), live[-1] if live else None)
            if pick is None:
                out["unattributed_procs"] += 1
                continue
            pick[2] = True
            out[pick[1] + "_procs"] += 1
            if pick[1] in ("block", "absorb"):       # a proc after a full absorb was most likely a block
                last_block_proc = pick[0]
            continue
        if not combatlog_lines.is_hostile_npc(e.src, e.src_flags):
            continue
        kind = taken(e)
        if kind is None:
            continue
        if kind == "absorb":
            out["full_absorbs"] += 1
        elif kind == "block":
            if e.t - last_block_proc < LOCKOUT_S:
                out["blocks_in_lockout"] += 1
                continue
            out["blocks"] += 1
        else:
            out["crits"] += 1
        pending = [p for p in pending if e.t - p[0] <= window] + [[e.t, kind, False]]
    by_rank = collections.defaultdict(collections.Counter)
    for i, seg in enumerate(segments):
        before = ranks[i - 1] if i > 0 else None
        after = ranks[i] if i < len(ranks) else None
        rank = before if before is not None and (after is None or after == before) else "?"
        by_rank[rank].update(seg)
    return dict(log=os.path.basename(path), date=first.date().isoformat() if first else None,
                found_player=me is not None, by_rank=dict(by_rank))


def rate(k, n):
    """(k/n, its standard error) as fractions, or None when n is 0."""
    if not n:
        return None
    p = k / n
    return p, math.sqrt(p * (1 - p) / n) if 0 < p < 1 else 0.0


def fmt(r):
    return "n/a" if r is None else f"{100 * r[0]:.1f}% +/- {100 * r[1]:.1f}"


def row(label, c):
    """One printed table row for label: blocks, crits and absorbs, with their proc counts and rates."""
    return (f"{label:40s} {c['blocks']:6d} {c['block_procs']:5d} {fmt(rate(c['block_procs'], c['blocks'])):>16s} "
            f"{c['crits']:5d} {c['crit_procs']:5d} {fmt(rate(c['crit_procs'], c['crits'])):>16s} "
            f"{c['absorb_procs']:8d} {c['unattributed_procs']:5d}")
