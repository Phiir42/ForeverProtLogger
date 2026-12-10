#!/usr/bin/env python3
"""Measure Reckoning's proc chances from combat logs: procs per block and per critical hit taken.

Reckoning's tooltip (rank 5, 9 Dec): "a 40% chance after Blocking and a 100% chance after receiving a non-periodic
critical strike" to gain an extra attack; the 1.5 s lockout applies to blocks only. The gear and rotation models take
both chances from the tooltip (RECK_BLOCK, RECK_CRIT). This script checks them against the logs.

A proc is a Reckoning aura applied to you (SPELL_AURA_APPLIED or _APPLIED_DOSE). It is credited to the qualifying hit
you took at the same moment (within --window seconds before it): a block (a full block, or a hit with a blocked
amount) or a non-periodic critical strike, melee or spell. A blocked crit qualifies both ways and is counted as a
crit. A block within 1.5 s after a block proc can't proc and is left out of the blocks counted. A hit absorbed
in full (Holy Shield's absorb, Templar's Bulwark) doesn't say whether it was blocked or a crit: a proc after one is
counted apart ("absorbed"), starts the block lockout, and such hits are in neither count.

Usage: python scripts/reckoning_rate.py [--player Phiir] [--since 2026-12-09] [LOG ...]
Without LOG, every WoWCombatLog-*.txt in constants.yaml's combat_logs_dir.
"""
import argparse
import collections
import datetime as dt
import glob
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse_combatlog as pc  # noqa: E402

LOCKOUT_S = 1.5
HIT_EVENTS = ("SWING_DAMAGE", "SPELL_DAMAGE", "RANGE_DAMAGE")
MISS_EVENTS = ("SWING_MISSED", "SPELL_MISSED", "RANGE_MISSED")


def measure(path, player, window=0.06):
    """Counts for one log: eligible blocks, crits taken, procs credited to each, procs with no hit beside them."""
    stats = {"events": collections.Counter(), "bad_lines": 0, "unexpected_layout": collections.Counter()}
    me = None
    out = collections.Counter()
    last = None                      # (time, kind) of the latest qualifying hit taken
    last_block_proc = -1e9
    first = None
    for e in pc.iter_events(path, stats):
        if first is None:
            first = e.ts
        if me is None:
            if e.src.startswith("Player-") and e.src_name.split("-", 1)[0] == player:
                me = e.src
            else:
                continue
        if e.dst != me:
            continue
        if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_APPLIED_DOSE") and e.spell_name == "Reckoning":
            if last is not None and 0 <= e.t - last[0] <= window:
                out[last[1] + "_procs"] += 1
                if last[1] in ("block", "absorb"):   # a proc after a full absorb was most likely a block
                    last_block_proc = last[0]
                last = None          # one proc per hit
            else:
                out["unattributed_procs"] += 1
            continue
        if not pc.is_hostile_npc(e.src, e.src_flags):
            continue
        kind = None
        if e.ev in HIT_EVENTS:
            d = pc.damage_fields(e.sfx)
            if d["crit"]:
                kind = "crit"
            elif d["blocked"]:
                kind = "block"
        elif e.ev in MISS_EVENTS:
            miss = pc.miss_fields(e.sfx)["miss_type"]
            if miss == "BLOCK":
                kind = "block"
            elif miss == "ABSORB":
                kind = "absorb"      # fully absorbed: whether it was blocked or a crit isn't logged
        if kind is None:
            continue
        if kind == "absorb":
            out["full_absorbs"] += 1
            last = (e.t, kind)
            continue
        if kind == "block":
            if e.t - last_block_proc < LOCKOUT_S:
                out["blocks_in_lockout"] += 1
                continue
            out["blocks"] += 1
        else:
            out["crits"] += 1
        last = (e.t, kind)
    return dict(log=os.path.basename(path), date=first.date().isoformat() if first else None,
                found_player=me is not None, **out)


def rate(k, n):
    if not n:
        return None
    p = k / n
    return p, math.sqrt(p * (1 - p) / n) if 0 < p < 1 else 0.0


def fmt(r):
    return "n/a" if r is None else f"{100 * r[0]:.1f}% +/- {100 * r[1]:.1f}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("logs", nargs="*")
    ap.add_argument("--player", default="Phiir")
    ap.add_argument("--since", help="only logs from this date on (YYYY-MM-DD, the log's first line)")
    ap.add_argument("--window", type=float, default=0.06, help="seconds between a hit and the proc it causes")
    args = ap.parse_args(argv)
    paths = args.logs
    if not paths:
        folder = pc.load_constants()["paths"]["combat_logs_dir"]
        paths = sorted(glob.glob(os.path.join(folder, "WoWCombatLog-*.txt")))
    since = dt.date.fromisoformat(args.since) if args.since else None
    total = collections.Counter()
    print(f"{'log':34s} {'date':10s} {'blocks':>6s} {'procs':>5s} {'per block':>16s} {'crits':>5s} {'procs':>5s} "
          f"{'per crit':>16s} {'absorbed':>8s} {'other':>5s}")
    for path in paths:
        m = measure(path, args.player, args.window)
        if not m["found_player"] or (since and m["date"] and dt.date.fromisoformat(m["date"]) < since):
            continue
        if not (m.get("blocks") or m.get("crits")):
            continue
        for k, v in m.items():
            if isinstance(v, int) and not isinstance(v, bool):
                total[k] += v
        print(f"{m['log']:34s} {m['date']:10s} {m.get('blocks', 0):6d} {m.get('block_procs', 0):5d} "
              f"{fmt(rate(m.get('block_procs', 0), m.get('blocks', 0))):>16s} {m.get('crits', 0):5d} "
              f"{m.get('crit_procs', 0):5d} {fmt(rate(m.get('crit_procs', 0), m.get('crits', 0))):>16s} "
              f"{m.get('absorb_procs', 0):8d} {m.get('unattributed_procs', 0):5d}")
    print(f"{'all':45s} {total['blocks']:6d} {total['block_procs']:5d} {fmt(rate(total['block_procs'], total['blocks'])):>16s} "
          f"{total['crits']:5d} {total['crit_procs']:5d} {fmt(rate(total['crit_procs'], total['crits'])):>16s} "
          f"{total['absorb_procs']:8d} {total['unattributed_procs']:5d}")
    print(f"Blocks left out for the {LOCKOUT_S} s lockout: {total['blocks_in_lockout']}. 'other': procs with no block "
          f"or crit taken within {args.window} s before them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
