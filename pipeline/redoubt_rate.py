"""Redoubt's proc chance by what hit you, from combat logs.

Each Redoubt aura applied or refreshed on you is credited to the hostile attack that reached you within --window
seconds before it. Only isolated attacks count, with no other attack within --window on either side: in a pack two
attacks often land together, and a proc after them can't be told apart. Leaving out every clustered attack, whether
a proc followed or not, keeps the rates unbiased.

Usage: python pipeline/redoubt_rate.py --guid Player-... LOG [LOG ...]
"""
import argparse
import bisect
import collections
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse_combatlog as pc  # noqa: E402

PROC_EVENTS = ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH")


def kind_of(e):
    """'swing crit', 'swing parry', 'special blocked', 'spell hit' and so on, or None for other events."""
    if e.ev == "SWING_DAMAGE":
        d = pc.damage_fields(e.sfx)
        return "swing " + ("crit" if d["crit"] else "blocked" if d["blocked"] else "hit")
    if e.ev == "SWING_MISSED":
        return "swing " + pc.miss_fields(e.sfx)["miss_type"].lower()
    what = "special " if (e.school or 0) == 1 else "spell "
    if e.ev == "SPELL_DAMAGE":
        return what + ("blocked" if pc.damage_fields(e.sfx)["blocked"] else "hit")
    if e.ev == "SPELL_MISSED":
        return what + pc.miss_fields(e.sfx)["miss_type"].lower()
    return None


def measure(path, me, window=0.06):
    """(attacks by kind, procs by kind, procs left out) for one log. Only isolated attacks count: no other attack
    reached you within `window` before or after. A proc counts when one of them is the only attack in the window
    before it; procs after clustered attacks are left out, and so are the clustered attacks, procs or not."""
    stats = {"events": collections.Counter(), "bad_lines": 0, "unexpected_layout": collections.Counter()}
    hits, proc_times = [], []                        # (time, kind) of every attack; times of every proc
    for e in pc.iter_events(path, stats):
        if e.dst != me:
            continue
        if e.spell_name == "Redoubt" and e.ev in PROC_EVENTS:
            proc_times.append(e.t)
        elif pc.is_hostile_npc(e.src, e.src_flags):
            kind = kind_of(e)
            if kind is not None:
                hits.append((e.t, kind))
    hits.sort()
    times = [t for t, _ in hits]
    isolated = [(i == 0 or t - times[i - 1] > window) and (i + 1 == len(times) or times[i + 1] - t > window)
                for i, t in enumerate(times)]
    attacks, procs = collections.Counter(), collections.Counter()
    for (t, kind), alone in zip(hits, isolated):
        if alone:
            attacks[kind] += 1
    left_out, credited = 0, set()
    for pt in proc_times:
        lo = bisect.bisect_left(times, pt - window)
        hi = bisect.bisect_right(times, pt)
        cands = [i for i in range(lo, hi) if i not in credited]
        if len(cands) == 1 and isolated[cands[0]]:
            credited.add(cands[0])
            procs[hits[cands[0]][1]] += 1
        elif cands:
            left_out += 1
    return attacks, procs, left_out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--guid", required=True, help="your player GUID, as the log writes it")
    ap.add_argument("--window", type=float, default=0.06, help="seconds between an attack and the proc it causes")
    ap.add_argument("logs", nargs="+")
    args = ap.parse_args(argv)
    attacks, procs, ambiguous = collections.Counter(), collections.Counter(), 0
    for path in args.logs:
        a, p, amb = measure(path, args.guid, args.window)
        attacks.update(a)
        procs.update(p)
        ambiguous += amb
    for kind in sorted(attacks, key=lambda k: -attacks[k]):
        n, k = attacks[kind], procs[kind]
        if n < 20:
            continue
        r = k / n
        print(f"{kind:22s} n={n:5d} procs={k:4d} rate={100 * r:5.1f}% +/- {100 * math.sqrt(r * (1 - r) / n):.1f}")
    print(f"Procs after clustered attacks (another attack within {args.window} s), left out: {ambiguous}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
