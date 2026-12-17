"""Redoubt's proc chance by what hit you, from combat logs.

Each Redoubt aura applied or refreshed on you is credited to the hostile attack that reached you within --window
seconds before it. Only isolated attacks count, with no other attack within --window on either side: in a pack two
attacks often land together, and a proc after them can't be told apart. Leaving out every clustered attack, whether
a proc followed or not, keeps the rates unbiased.

Usage: python pipeline/redoubt_rate.py --guid Player-... LOG [LOG ...]
"""
import argparse
import collections
import math
import sys
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.redoubt_observations import measure


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--guid", required=True, help="your player GUID, as the log writes it")
    ap.add_argument("--window", type=float, default=0.06, help="seconds between an attack and the proc it causes")
    ap.add_argument("logs", nargs="+")
    args = ap.parse_args(argv)
    attacks: collections.Counter[str] = collections.Counter()
    procs: collections.Counter[str] = collections.Counter()
    ambiguous = 0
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
