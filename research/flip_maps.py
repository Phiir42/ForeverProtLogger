"""Show how far each assumption behind the installed advice can move before the advice changes.

    python -m research.flip_maps --inputs C:\\CharacterExport\\inputs\\auto --workers 8 --html maps.html --out maps.md
        --json maps.json

The choices are the aura and the ability order of each pull size, the seal before a pull and the best scored items
against the worn ones. Each is played again on the recorded pulls with one assumption changed and everything else fixed.
The reports give the option that wins today and its lead beside the measured error, the value at which another option
wins with an interval from the trials' random rolls, and the range the recorded pulls cover. The inputs folder is only
read.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field, replace
import json
import math
import multiprocessing
import os
from pathlib import Path
import sys
import time

from pipeline import sim_pool
from pipeline import live_encounters as le
from pipeline import rotation_cumulative as history
from pipeline.generated import write_atomic
from research import flip_page, flip_points, flip_report, flip_trials
from research.flip_trials import Job

VERSION = 1
# Times a setting is added where a choice seems to change, after the first settings. A judgement: each round leaves at
# most nine tenths of the distance between the two settings around a flip, usually far less (flip_points.next_steps).
ROUNDS = 2
# Significant digits kept in the JSON report.
DIGITS = 6

_world: flip_trials.World | None = None


def _open(source, args):
    global _world
    os.environ["FPL_SIM_WORKERS"] = "1"     # the jobs run side by side, one process each
    _world = source(*args)


def _play(job):
    return flip_trials.play(_world, job)


class Pool:
    """Worker processes that play jobs. Each makes its own World by calling source(*args)."""

    def __init__(self, workers: int, source: Callable, *args):
        self.setup = dict(max_workers=workers, mp_context=multiprocessing.get_context("spawn"), initializer=_open,
                          initargs=(source, args))
        self.executor: ProcessPoolExecutor | None = None

    def play(self, jobs, done):
        self.executor = self.executor or ProcessPoolExecutor(**self.setup)
        futures = {self.executor.submit(_play, job): job for job in jobs}
        out = {}
        for future in as_completed(futures):
            out[futures[future]] = future.result()
            done(futures[future])
        return out

    def close(self):
        if self.executor:
            self.executor.shutdown(cancel_futures=True)


def _recorded(band):
    return band.cases if band.recorded is None else band.recorded


@dataclass
class Sweep:
    """The trials of every setting. steps holds each choice's inputs of each assumption, today's among them."""
    world: flip_trials.World
    choices: list
    assumptions: list
    results: dict = field(default_factory=dict)
    steps: dict = field(default_factory=dict)
    values: dict = field(default_factory=dict)

    def today(self, choice):
        return self._result(choice, [Job(choice.kind, band) for band in choice.bands])

    def _result(self, choice, jobs):
        today = [self.results[Job(choice.kind, band)] for band in choice.bands]
        return flip_trials.joined(choice, [self.results[job] for job in jobs], today)

    def jobs(self, choice, a, x):
        """The job of each band, today's where the setting leaves the band's pulls as they are."""
        return [Job(choice.kind, band, a.key, x) if x != a.today
                and flip_trials.changed(self.world, choice.kind, band, a.key, x) is not None else Job(choice.kind, band)
                for band in choice.bands]

    def value(self, choice, a, x):
        """What the reader sees for a setting, over all the pulls of the choice."""
        if a.value is None:
            return None
        kind = "order" if choice.kind == "order" else ""        # the others play the same pulls
        key = kind, choice.bands, a.key, x
        if key not in self.values:
            self.values[key] = a.value([c for band in choice.bands
                                        for c in flip_trials.applied(self.world, kind, band, a.key, x)])
        return self.values[key]

    def covered(self, choice, a):
        """The recorded range of an assumption, over the pulls of the choice that come from the log."""
        return a.covered([c for name in choice.bands
                          for c in _recorded(self.world.bands[name]) or self.world.bands[name].cases])

    def _ends(self, choice, a, steps):
        """Inputs for the ends of the recorded range that these steps stop short of, on the line through today's value
        and the outermost one."""
        today = self.value(choice, a, a.today)
        known = sorted((self.value(choice, a, x), x) for x in steps)
        low, high = self.covered(choice, a)
        return [a.today + (target - today) * (x - a.today) / (value - today)
                for target, (value, x), sign in ((low, known[0], -1), (high, known[-1], 1))
                if sign * (target - value) > 0 and x != a.today]

    def plan(self, choice, a):
        """The first inputs of an assumption: its steps that change these pulls, each to a value of its own, and the
        ends of the recorded range. Pulls of several sizes together span more than one change of all of them can
        reach."""
        kept = [a.today]
        for x in sorted(a.steps, key=lambda x: abs(x - a.today)) if a.value else a.steps:
            if not flip_trials.can_play(choice.kind, x):
                continue
            if a.value is None:
                new = any(job.assumption for job in self.jobs(choice, a, x))
            else:
                new = all(abs(self.value(choice, a, x) - self.value(choice, a, k)) > 1e-9 for k in kept)
            if new:
                kept.append(x)
        if a.value and len(choice.bands) == 1:
            kept += self._ends(choice, a, kept)
        self.steps[choice.key, a.key] = kept

    def settings(self, choice, a):
        """(the settings in the order of their values, the place of today's)."""
        steps = self.steps[choice.key, a.key]
        if a.value:
            steps = sorted(steps, key=lambda x: self.value(choice, a, x))
        made = [flip_points.Setting(x, self.value(choice, a, x), self._result(choice, self.jobs(choice, a, x)))
                for x in steps]
        return made, steps.index(a.today)

    def missing(self):
        """The jobs of the present settings that have not been played."""
        wanted = [Job(c.kind, band) for c in self.choices for band in c.bands]
        wanted += [job for c in self.choices for a in self.assumptions for x in self.steps[c.key, a.key]
                   for job in self.jobs(c, a, x)]
        return [job for job in dict.fromkeys(wanted) if job not in self.results]

    def refine(self):
        """Add a setting where a choice seems to change."""
        for c in self.choices:
            for a in self.assumptions:
                if a.value:
                    known = self.steps[c.key, a.key]
                    known += [x for x in flip_points.next_steps(self.settings(c, a)[0]) if x not in known]


def sweep(world, kinds: Sequence[str] | None = None, assumptions: Sequence[str] | None = None, pool: Pool | None = None,
          say: Callable[[str], None] = lambda text: None) -> Sweep:
    """Play every setting of the chosen choices and assumptions, then ROUNDS times one more near each flip."""
    out = Sweep(world, [c for c in flip_trials.choices(world) if not kinds or c.kind in kinds],
                [a for a in world.assumptions if not assumptions or a.key in assumptions])
    for c in out.choices:
        for a in out.assumptions:
            out.plan(c, a)
    for number in range(ROUNDS + 1):
        if number:
            out.refine()
        jobs = sorted(out.missing(), key=lambda job: -flip_trials.work(world, job))
        if not jobs:
            break
        say(f"{len(jobs)} trials" if not number else f"{len(jobs)} trials near the flips")
        if pool is None:
            out.results.update({job: flip_trials.play(world, job) for job in jobs})
        else:
            out.results.update(pool.play(jobs, _progress(world, jobs, say)))
    return out


def _progress(world, jobs, say):
    """Tell about every tenth of the work, with the time the rest should take at the same speed."""
    work = {job: flip_trials.work(world, job) for job in jobs}
    state = dict(done=0., told=0, start=time.monotonic())
    total = sum(work.values())

    def done(job):
        state["done"] += work[job]
        share = state["done"] / total
        if int(share * 10) > state["told"]:
            state["told"] = int(share * 10)
            spent = time.monotonic() - state["start"]
            say(f"{share:.0%} after {spent / 60:.1f} min, about {spent / share * (1 - share) / 60:z.1f} min left")
    return done


# Report


def _rounded(value):
    if isinstance(value, dict):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_rounded(v) for v in value]
    return float(f"{value:.{DIGITS}g}") if isinstance(value, float) else value


ROW = ("worth", "survival", "healer_mana", "lowest", "taken", "group_taken", "saved", "value", "threat", "dps",
       "seconds", "died")
SWAP = ("place", "score", "margin", "left_out")


def reach(flip, low, high):
    """Whether the recorded range from low to high holds a flip ("inside"), only its interval reaches it ("interval")
    or neither ("outside")."""
    if flip.value is not None and low <= flip.value <= high:
        return "inside"
    return "interval" if flip.low <= high and flip.high >= low else "outside"


def _flip(flip, covered):
    """A flip as plain data. An end of its interval past the tested values is "under" or "over" them."""
    ends = {k: v if math.isfinite(v) else "over" if v > 0 else "under"
            for k, v in (("low", flip.low), ("high", flip.high))}
    return dict(asdict(flip), **ends, reach=reach(flip, *covered))


def _map(found, choice, a, picked):
    """One assumption's settings with the lead of today's pick at each, and its flips where it has a scale."""
    settings, start = found.settings(choice, a)
    out = dict(assumption=a.key, settings=[
        dict(x=s.x, value=s.value, picked=s.result.pick(), runs=s.result.runs, sure=s.result.sure(),
             leads=s.result.leads(picked), reasons=s.result.reasons(), **({"name": s.x} if a.names else {}))
        for s in settings])
    covered = found.covered(choice, a)
    if a.names:
        return dict(out, share=covered)
    return dict(out, today=settings[start].value, covered=covered,
                flips=[_flip(flip, covered) for flip in flip_points.flips(settings, start)])


def _choice(found, choice):
    result = found.today(choice)
    picked = result.pick()
    bands = [found.world.bands[name] for name in choice.bands]
    out = dict(key=choice.key, kind=choice.kind, title=choice.title, bands=choice.bands, options=choice.options,
               installed=choice.installed, picked=picked, sure=result.sure(), runs=result.runs,
               pulls=sum(len(b.cases) for b in bands), recorded=sum(len(_recorded(b)) for b in bands),
               held=False, rows=[{k: r.get(k) for k in ROW} for r in result.rows], leads=result.leads(picked),
               reasons=result.reasons(), maps=[_map(found, choice, a, picked) for a in found.assumptions])
    if choice.swap:
        out["swap"] = {k: getattr(choice.swap, k) for k in SWAP}
    if choice.kind == "order":
        band = bands[0]
        out["order"] = dict(cast=band.key[0], reserve=band.key[1], left_out=band.left_out)
        if band.whole_runs:
            out.update(whole_runs=band.whole_runs, held=band.whole_runs["pick"] == choice.options[choice.installed])
    if choice.kind == "seal" and len(choice.bands) > 1:
        out["by_band"] = {name: flip_points.Checks((check,)).pick()
                          for name, check in zip(choice.bands, result.checks, strict=True)}
    return out


def report(found: Sweep) -> dict:
    """What the sweep found, as plain data for the JSON file and the two readable reports."""
    world = found.world
    return _rounded(dict(
        version=VERSION, level=world.level, mana_value=world.mana_value, sample=world.sample, aura=world.aura,
        pulls={name: (len(b.cases), len(_recorded(b))) for name, b in world.bands.items()},
        gaps=list((world.gaps or {}).values()), draws=flip_points.DRAWS,
        ties=dict(survival=history.TAKEN_TOLERANCE, threat=le.TOLERANCE, damage=le.TOLERANCE),
        assumptions={a.key: dict(title=a.title, unit=a.unit, digits=a.digits, suffix=a.suffix, names=a.names)
                     for a in found.assumptions},
        choices=[_choice(found, c) for c in found.choices]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True,
                        help="folder with the newest export, dungeon-history.json, RotationData.lua, ItemScoreData.lua "
                             "and save-copy")
    parser.add_argument("--export", type=Path, help="a character export to use in place of the newest")
    parser.add_argument("--mana-value", type=float, help="threat a point of mana is worth (default: the build's own)")
    parser.add_argument("--choices", nargs="+", choices=tuple(flip_trials.KINDS), help="only these choices")
    parser.add_argument("--assumptions", nargs="+", help="only these assumptions, by the key in the JSON report")
    parser.add_argument("--sample", type=int, help="play only this many pulls of each size, for a quick look")
    parser.add_argument("--workers", type=int, default=sim_pool.workers(), help="trials to run side by side")
    parser.add_argument("--out", type=Path, help="Markdown report")
    parser.add_argument("--json", type=Path, help="JSON report")
    parser.add_argument("--html", type=Path, help="HTML report with charts")
    args = parser.parse_args(argv)
    outputs = [p for p in (args.out, args.json, args.html) if p]
    if not outputs:
        parser.error("Name at least one report with --out, --json or --html")
    if any(p.resolve().is_relative_to(args.inputs.resolve()) for p in outputs):
        parser.error("Write the reports outside the inputs folder, which the installed build uses")
    if args.workers < 1 or (args.sample is not None and args.sample < 1):
        parser.error("--workers and --sample must be positive")

    def say(text):
        print(text, file=sys.stderr, flush=True)
    try:
        files = flip_trials.find(args.inputs)
        if args.export:
            files = replace(files, export=args.export)
        source = files, args.mana_value, args.sample, not args.choices or "gear" in args.choices
        world = flip_trials.load(*source)
    except flip_trials.InputError as error:
        parser.error(str(error))
    unknown = set(args.assumptions or ()) - set(world.by_key)
    if unknown:
        parser.error(f"No assumption named {', '.join(sorted(unknown))}. Known: {', '.join(world.by_key)}")
    pool = Pool(args.workers, flip_trials.load, *source) if args.workers > 1 else None
    try:
        made = report(sweep(world, args.choices, args.assumptions, pool, say))
    finally:
        if pool:
            pool.close()
    if args.json:
        write_atomic(args.json, json.dumps(made, allow_nan=False) + "\n")
    if args.out:
        write_atomic(args.out, flip_report.markdown(made))
    if args.html:
        write_atomic(args.html, flip_page.page(made))


if __name__ == "__main__":
    main()
