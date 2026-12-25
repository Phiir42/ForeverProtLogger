"""The best legal talent builds when each rank of each talent has a known value.

    python -m research.talent_search --tree SNAPSHOT.json --values VALUES.json [--points 51] [--keep 20]
        [--need "Shieldsworn" ...] [--without "Pursuit of Justice" ...]

Decision: which talents to take at level 60, and whether a dungeon build, a solo build or one build for both is worth a
respec. A simulator can't play every one of the billions of legal builds. This tool adds up what each talent is worth
alone and finds the builds with the highest sum exactly. Two talents can be worth more or less together than apart, so
the builds it names must still be played against each other. It reads two files, prints builds and changes no advice.

--tree is a JSON list of the tree's talents, each with name, tab, y, rank and max_rank, as an export saves them.
--values is {talent: [value of 1 rank, value of 2 ranks, ...]}. A talent left out is worth nothing. The unit is yours, for
instance seconds of a dungeon run saved.
"""
from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping, Sequence
import heapq
from itertools import product
import json
from pathlib import Path

from pipeline.talent_tree import PREREQUISITES, legal

FIRST_ROW, ROW_STEP, PER_ROW = 2130, 600, 5     # as pipeline/talent_tree.legal reads the saved tree

Build = tuple[float, tuple[tuple[str, int], ...]]


def worth(values: Mapping[str, Sequence[float]], name: str, rank: int) -> float:
    return values.get(name, ())[rank - 1] if rank and name in values else 0.


def _row_choices(row, values, need, without):
    """Every way to fill one row: (points, value, the ranks taken)."""
    ranks = [range(max(need.get(n["name"], 0), 0), 0 if n["name"] in without else n["max_rank"] + 1) or (0,) for n in row]
    out = []
    for chosen in product(*ranks):
        taken = tuple((n["name"], r) for n, r in zip(row, chosen) if r)
        out.append((sum(chosen), sum(worth(values, *t) for t in taken), taken))
    return out


def _allowed(taken, before):
    """Whether each talent of a row has the talent it depends on, which can lie in the same row or in one before."""
    have = dict(before) | dict(taken)
    return all(have.get(PREREQUISITES[name][0], 0) >= PREREQUISITES[name][1] for name, _ in taken if name in PREREQUISITES)


def _best(builds: Iterable[Build], keep: int, values) -> list[Build]:
    """The highest sums, one build for all that differ only in talents without a value."""
    out: dict[tuple, Build] = {}
    for value, taken in builds:
        key = tuple(t for t in taken if t[0] in values)
        if key not in out or taken < out[key][1]:
            out[key] = value, taken
    return heapq.nsmallest(keep, out.values(), key=lambda b: (-b[0], b[1]))


def tab_builds(nodes, values, points, keep, need, without) -> dict[int, list[Build]]:
    """{points in this tab: its best fillings}. Builds that hold different parents of later talents are kept apart until
    those talents have been placed, so a costly parent isn't dropped before it pays."""
    rows: dict[int, list] = {}
    for n in nodes:
        rows.setdefault((n["y"] - FIRST_ROW) // ROW_STEP, []).append(n)
    parents = {PREREQUISITES[n["name"]][0] for n in nodes if n["name"] in PREREQUISITES}
    state: dict[tuple, list[Build]] = {(0, ()): [(0., ())]}
    for index in sorted(rows):
        found: dict[tuple, list[Build]] = {}
        choices = _row_choices(rows[index], values, need, without)
        for (spent, held), builds in state.items():
            for cost, value, taken in choices:
                if spent + cost > points or taken and (spent < PER_ROW * index or not _allowed(taken, held)):
                    continue
                now = tuple(sorted((*held, *(t for t in taken if t[0] in parents))))
                found.setdefault((spent + cost, now), []).extend((v + value, (*b, *taken)) for v, b in builds)
        state = {key: _best(builds, keep, values) for key, builds in found.items()}
    out: dict[int, list[Build]] = {}
    for (spent, _), builds in state.items():
        out.setdefault(spent, []).extend(builds)
    return {spent: _best(builds, keep, values) for spent, builds in out.items()}


def best_builds(nodes, values, points=51, keep=20, need=None, without=()) -> list[tuple[float, dict[str, int]]]:
    """[(sum of values, {talent: rank})] of the legal builds of exactly `points` points with the highest sums. need is
    {talent: least rank}, without names talents left out. Builds that differ only in talents without a value count as one.
    nodes are the saved tree's talents."""
    nodes, need = list(nodes), dict(need or {})
    unknown = {*need, *without, *values} - {n["name"] for n in nodes}
    if unknown:
        raise ValueError(f"The tree has no talent named {', '.join(sorted(unknown))}")
    if short := [n["name"] for n in nodes if len(values.get(n["name"], ())) not in (0, n["max_rank"])]:
        raise ValueError(f"Give a value for every rank of {', '.join(sorted(short))}")
    total: dict[int, list[Build]] = {0: [(0., ())]}
    for tab in sorted({n["tab"] for n in nodes}):
        mine = tab_builds([n for n in nodes if n["tab"] == tab], values, points, keep, need, without)
        joined: dict[int, list[Build]] = {}
        for spent, builds in total.items():
            for more, others in mine.items():
                if spent + more <= points:
                    joined.setdefault(spent + more, []).extend((a + c, (*b, *d)) for a, b in builds for c, d in others)
        total = {spent: _best(builds, keep, values) for spent, builds in joined.items()}
    found = [(value, dict(taken)) for value, taken in total.get(points, ())]
    by_name = {n["name"]: n for n in nodes}
    for _, build in found:
        if not legal(by_name, {name: build.get(name, 0) for name in by_name}):
            raise ValueError("The search built a talent tree that the game refuses")
    return found


def split(nodes, build) -> str:
    """The points in each tab, as 0/31/20."""
    return "/".join(str(sum(build.get(n["name"], 0) for n in nodes if n["tab"] == tab)) for tab in (1, 2, 3))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", type=Path, required=True)
    ap.add_argument("--values", type=Path, required=True)
    ap.add_argument("--points", type=int, default=51)
    ap.add_argument("--keep", type=int, default=20)
    ap.add_argument("--need", nargs="*", default=[], help="talents that every build has")
    ap.add_argument("--without", nargs="*", default=[], help="talents that no build has")
    args = ap.parse_args(argv)
    nodes, values = (json.loads(p.read_text(encoding="utf-8")) for p in (args.tree, args.values))
    try:
        found = best_builds(nodes, values, args.points, args.keep, dict.fromkeys(args.need, 1), args.without)
    except ValueError as exc:
        ap.error(str(exc))
    for value, build in found:
        print(f"{value:.2f}  {split(nodes, build)}  " + ", ".join(f"{name} {rank}" for name, rank in build.items()))


if __name__ == "__main__":
    main()
