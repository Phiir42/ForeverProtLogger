"""How far the simulations behind a build could move with other random rolls or other pulls. Diagnostics only.

`recording()` collects the per-run outcomes of the simulations a build makes anyway. Nothing here changes a
measurement, a score or a choice: live_encounters and gear_trials hand their finished rows to the active recorder, and
without one they do no extra work.

Stat values (gear_trials.stat_weights). Every trial of a band plays the same fight shapes on the same seeds, and every
value is divided by one Stamina measurement, so the values' errors are not independent. The whole calculation is
therefore repeated with one block of runs left out of every trial at once (a delete-one-block jackknife), and again
with one fight shape left out. Each repeat is a complete set of values that shares its own Stamina measurement, so a
score computed from it keeps the dependence between the stats. The repeats play no simulation.

Choices between alternatives (the aura, utility and order checks). The alternatives play the same pulls on the same
seeds. `comparisons` holds each alternative's difference from the reference with three standard errors:
  se_separate  the two rows' errors added as if their rolls were independent, which live_encounters.safe_rows uses
  se_paired    from the difference run by run, pull by pull: the rolls that both alternatives share cancel
  se_pulls     from the differences between pulls: what another sample of similar pulls could change, rolls included
se_paired says nothing about the model's own error, so a difference beyond it need not be real in play.
"""
from __future__ import annotations

import argparse
import json
import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.generated import write_atomic

VERSION = 1
# Blocks the runs of one fight shape are split into. A judgement: with 40 runs a block holds 2, and the estimated
# standard error is itself uncertain by about 1/sqrt(2 x 19) = 16%; 10 blocks would leave 24%.
BLOCKS = 20
# Significant digits kept in the file.
DIGITS = 6
# What a trial's rows are rebuilt from, per run: the sums of live_encounters.measure.
FIELDS = ("taken", "seconds", "threat", "spend", "dealt", "cost")

Row = dict[str, Any]


class Sample:
    """One live_encounters.measure call: each case's weight and per-run outcomes, FIELDS in order."""

    def __init__(self, mana_value: float):
        self.mana_value = mana_value
        self.scored = True            # every run has a survival cost
        self.cases: list[tuple[float, list[tuple[float, ...]]]] = []

    def add(self, weight: float, runs: list[tuple]) -> None:
        if any(r[5] is None for r in runs):
            self.scored = False
            runs = [(*r[:5], 0.0) for r in runs]
        self.cases.append((weight, runs))

    def sums(self, drop: tuple[int, int] | None = None) -> list[tuple[float, int, list[float]]]:
        """(weight, runs, FIELDS sums) of each case without the runs [drop[0], drop[1])."""
        out = []
        for weight, runs in self.cases:
            kept = runs if drop is None else runs[:drop[0]] + runs[drop[1]:]
            out.append((weight, len(kept), [math.fsum(column) for column in zip(*kept)]))
        return out

    def row(self, drop: tuple[int, int] | None = None, without: int | None = None) -> Row:
        """The row measure() returns, without some runs of every case or without one case."""
        cases = [c for i, c in enumerate(self.sums(drop)) if i != without]
        n = math.fsum(w * k for w, k, _ in cases)
        taken, seconds, threat, spend, dealt = (math.fsum(w * s[j] for w, _, s in cases) for j in range(5))
        weights = math.fsum(w for w, _, _ in cases)
        cost = math.fsum(w * s[5] / k for w, k, s in cases) / weights if self.scored else None
        return dict(taken=taken / n, seconds=seconds / n, threat=threat / seconds, spend=spend / n,
                    value=(threat - self.mana_value * spend) / seconds, dps=dealt / seconds, survival=cost)

    def influence(self, field: str) -> list[list[float]]:
        """Each run's share of the row's survival cost or net threat, case by case: a ratio's linear approximation, so
        that differences between two rows can be taken run by run. The shares sum to the field's value for the cost
        and to zero for net threat."""
        if field == "survival":
            total = math.fsum(w for w, _ in self.cases)
            return [[w * r[5] / len(runs) / total for r in runs] for w, runs in self.cases]
        rate = self.row()["value"]
        seconds = math.fsum(w * r[1] for w, runs in self.cases for r in runs)
        return [[w * (r[2] - self.mana_value * r[3] - rate * r[1]) / seconds for r in runs] for w, runs in self.cases]


def _variance(values: Sequence[float]) -> float:
    mean = math.fsum(values) / len(values)
    return math.fsum((v - mean) ** 2 for v in values) / (len(values) - 1)


def _se_runs(cases: Iterable[Sequence[float]]) -> float | None:
    """The standard error of the sum of every case's shares from the spread of its runs."""
    total = 0.0
    for values in cases:
        if len(values) < 2:
            return None
        total += len(values) * _variance(values)
    return math.sqrt(total)


def _se_cases(cases: Sequence[Sequence[float]], weights: Sequence[float], centre: float) -> float | None:
    """The standard error of the same sum from the spread between cases, taking them as a sample of pulls. centre is
    the sum of the shares, so each case is compared with its own weight's part of it."""
    if len(cases) < 2:
        return None
    total = math.fsum(weights)
    n = len(cases)
    return math.sqrt(n / (n - 1) * math.fsum((math.fsum(values) - centre * w / total) ** 2
                                             for values, w in zip(cases, weights, strict=True)))


def difference(reference: Sample, other: Sample, field: str) -> dict[str, float | None]:
    """other minus reference in survival cost or net threat, with its three standard errors (module docstring)."""
    a, b = reference.influence(field), other.influence(field)
    delta = [[y - x for x, y in zip(xs, ys, strict=True)] for xs, ys in zip(a, b, strict=True)]
    first, second = _se_runs(a), _se_runs(b)
    return dict(difference=other.row()[field] - reference.row()[field],
                se_separate=None if first is None or second is None else math.hypot(first, second),
                se_paired=_se_runs(delta),
                se_pulls=_se_cases(delta, [w for w, _ in reference.cases], math.fsum(map(math.fsum, delta))))


def pooled_sample(samples: Sequence[Sample]) -> Sample:
    """One sample holding the runs of several made on the same cases with different seeds."""
    out = Sample(samples[0].mana_value)
    for rows in zip(*(s.cases for s in samples), strict=True):
        out.add(rows[0][0], [run for _, runs in rows for run in runs])
    out.scored = all(s.scored for s in samples)
    return out


def jackknife_se(repeats: Sequence[float]) -> float:
    """The delete-one jackknife standard error around the repeats' own mean."""
    n = len(repeats)
    mean = math.fsum(repeats) / n
    return math.sqrt((n - 1) / n * math.fsum((v - mean) ** 2 for v in repeats))


class Trials:
    """The trials of one stat_weights call in the order it made them, with the error of one that did not finish."""

    def __init__(self, recorder: Recorder, play: Callable[..., Row]):
        self.recorder, self.simulate = recorder, play
        self.made: list[Sample | ValueError] = []

    def play(self, *args: Any) -> Row:
        try:
            row = self.simulate(*args)
        except ValueError as error:
            self.made.append(error)
            raise
        self.made.append(self.recorder.sample_of(row))
        return row

    def replay(self, drop: tuple[int, int] | None = None, without: int | None = None) -> Callable[..., Row]:
        """A play function that answers each call with the trial made at that point, less some runs or one case. The
        calculation makes the same calls in the same order; one that stops early on a repeat gives no repeat."""
        made = iter(self.made)

        def play(*_args: Any) -> Row:
            trial = next(made)
            if isinstance(trial, ValueError):
                raise trial
            return trial.row(drop, without)
        return play


def flat(weights: dict[str, Any]) -> dict[str, float]:
    """Every stat's value in Stamina equivalents and what the scores add beside them, by name. Threat is in Stamina
    equivalents before the score's threat weight, as stat_weights gives it."""
    out = {"Stamina cost": weights["stamina_log_cost"]}
    for part in ("survival", "threat"):
        out.update({f"{part}: {name}": value for name, value in weights[part].items()})
    for part in ("auras", "bonuses"):
        for name, (survival, threat) in weights.get(part, {}).items():
            out.update({f"survival: {name}": survival, f"threat: {name}": threat})
    return out


class Recorder:
    """What one build's simulations say about their own error."""

    def __init__(self, weights: bool = False):
        self.keep_weights = weights
        self.samples: list[tuple[Row, Sample]] = []
        self.by_id: dict[int, Sample] = {}
        self.band: str | None = None
        self.keep_rows = False
        self.stats: dict[str, dict] = {}
        self.comparisons: list[dict] = []
        self.problems: list[str] = []

    # Rows

    def collecting(self) -> bool:
        """Whether a row made now can still be asked for: in a band's checks or a stat value's trials. The search over
        every order makes hundreds of rows that nothing asks for."""
        return self.keep_rows or self.band is not None

    def add_row(self, row: Row, sample: Sample) -> None:
        """Remember the runs behind row. The row itself is kept too, so that its id stays its own."""
        self.samples.append((row, sample))
        self.by_id[id(row)] = sample

    def sample_of(self, row: Row) -> Sample:
        return self.by_id[id(row)]

    def forget_rows(self) -> None:
        self.samples.clear()
        self.by_id.clear()

    # Stat values

    def stat_weights(self, band: str | None, runs: int, cases: int, play: Callable[..., Row],
                     calculate: Callable[[Callable[..., Row]], dict | None]) -> dict | None:
        """calculate(play), with its sampling error recorded under band."""
        trials = Trials(self, play)
        self.keep_rows = True
        try:
            weights = calculate(trials.play)
        finally:
            self.keep_rows = False
            self.forget_rows()
        if weights is not None and band is not None:
            with self._kept_apart(f"{band}: stat values"):
                blocks = min(BLOCKS, runs)
                edges = [round(i * runs / blocks) for i in range(blocks + 1)]
                by_run = [calculate(trials.replay(drop=span)) for span in zip(edges, edges[1:])] if blocks > 1 else []
                by_shape = [calculate(trials.replay(without=i)) for i in range(cases)] if cases > 1 else []
                self.stats[band] = self._stat_record(weights, by_run, by_shape, len(trials.made), runs, cases)
        return weights

    @contextmanager
    def _kept_apart(self, what: str) -> Iterator[None]:
        """A fault in the diagnostics is noted in the file and never stops the build that is being measured."""
        try:
            yield
        except Exception as error:
            self.problems.append(f"{what}: {type(error).__name__}: {error}")

    def _stat_record(self, weights, by_run, by_shape, trials, runs, cases):
        point = flat(weights)
        out: dict[str, Any] = dict(trials=trials, runs=runs, shapes=cases, values=point)
        for name, repeats in (("rolls", by_run), ("shapes", by_shape)):
            made = [flat(r) for r in repeats if r is not None]
            # A repeat with no time to death has no values. Leaving it out would hide the instability.
            whole = bool(made) and len(made) == len(repeats)
            out[f"se_{name}"] = {k: jackknife_se([m[k] for m in made]) for k in point
                                 if all(k in m for m in made)} if whole else None
            # In the order of values' names; None where a repeat lost that value.
            out[f"repeats_{name}"] = [[m.get(k) for k in point] for m in made] if whole else None
        if self.keep_weights:
            out["weights_rolls"], out["weights_shapes"] = by_run, by_shape
        return out

    # Choices

    def compare(self, check: str, names: Sequence[Any], rows: Sequence[Row], picked: Any,
                blocks: Sequence[Sequence[Row]] | None = None, reference: int = 0) -> None:
        """Record how each of rows differs from rows[reference]. blocks: the rows of each seed block, when rows are
        their means."""
        with self._kept_apart(f"{self.band}: {check}"):
            if blocks:
                samples = [pooled_sample([self.sample_of(block[i]) for block in blocks]) for i in range(len(names))]
            else:
                samples = [self.sample_of(row) for row in rows]
            base = samples[reference]
            out = []
            for i, (name, sample) in enumerate(zip(names, samples, strict=True)):
                if i == reference:
                    continue
                fields = ("survival", "value") if base.scored and sample.scored else ("value",)
                out.append(dict(name=label(name), **{f: difference(base, sample, f) for f in fields}))
            row = base.row()
            self.comparisons.append(dict(band=self.band, check=check, reference=label(names[reference]),
                                         picked=label(picked), pulls=len(base.cases), runs=len(base.cases[0][1]),
                                         survival=row["survival"], value=row["value"], alternatives=out))

    # Output

    def result(self) -> dict[str, Any]:
        return dict(version=VERSION, blocks=BLOCKS, stats=self.stats, comparisons=self.comparisons,
                    problems=self.problems)

    def write(self, path: Path) -> None:
        """Raises OSError or ValueError when the file can't be written; the caller goes on without it."""
        write_atomic(path, json.dumps(_rounded(self.result()), allow_nan=False, separators=(",", ":")) + "\n")


def _rounded(value: Any) -> Any:
    if isinstance(value, float):
        return float(f"{value:.{DIGITS}g}")
    if isinstance(value, dict):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_rounded(v) for v in value]
    return value


_active: Recorder | None = None


def active() -> Recorder | None:
    return _active


def new_sample(mana_value: float) -> Sample | None:
    """A sample for the row being measured, or None when nothing will ask for it."""
    return Sample(mana_value) if _active is not None and _active.collecting() else None


def label(name: Any) -> str | None:
    """A name as it is, or an (order, reserve) as text."""
    if name is None or isinstance(name, str):
        return name
    order, reserve = name
    return " > ".join(order) + (" (keeps Holy Shield mana)" if reserve else "")


@contextmanager
def recording(weights: bool = False) -> Iterator[Recorder]:
    """Collect the sampling errors of every measurement made inside the block, in this process. weights: also keep each
    repeat's whole stat_weights result, from which a score table can be built."""
    global _active
    before, _active = _active, Recorder(weights)
    try:
        yield _active
    finally:
        _active = before


def keep(row: Row, sample: Sample) -> None:
    if _active is not None:
        _active.add_row(row, sample)


def start_band(band: str | None) -> None:
    """The comparisons made from here on belong to band; None after the last one. Rows of the band before are let
    go."""
    if _active is not None:
        _active.band = band
        _active.forget_rows()


def compare(check: str, names: Sequence[Any], rows: Sequence[Row], picked: Any,
            blocks: Sequence[Sequence[Row]] | None = None, reference: int = 0) -> None:
    """Recorder.compare on the active recorder, or nothing without one."""
    if _active is not None:
        _active.compare(check, names, rows, picked, blocks, reference)


# Stats shown by describe(), the ones encounter_scores.WEIGHT_ERROR has a stored error for.
SHOWN = ("Armor", "Defense", "Dodge (1%)", "Block value", "Attack power", "Strength", "Hit (1%)", "Intellect")


def _share(part: float | None, whole: float) -> str:
    return "-" if part is None or not whole else f"{part / abs(whole):.0%}"


def _signed(value: float | None, digits: int) -> str:
    return "-" if value is None else f"{value:+.{digits}f}"


def _plain(value: float | None, digits: int) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def describe(result: dict[str, Any]) -> str:
    """The file as Markdown."""
    lines = ["# Sampling errors of one build", "",
             "Standard errors as shares of each value. Rolls: other random rolls on the same fight shapes. Shapes: "
             "another sample of fight shapes with the same rolls. Every stat shares the Stamina row's error.", ""]
    for band, row in result["stats"].items():
        lines += [f"## {band}: stat values", "", "| Value | Rolls | Shapes |", "|---|---:|---:|"]
        for name in ("Stamina cost", *(f"survival: {stat}" for stat in SHOWN)):
            if name in row["values"]:
                lines.append(f"| {name.removeprefix('survival: ')} | " + " | ".join(
                    _share((row[f"se_{kind}"] or {}).get(name), row["values"][name])
                    for kind in ("rolls", "shapes")) + " |")
        lines.append("")
    if result["comparisons"]:
        lines += ["## Choices", "",
                  "Each alternative's survival cost against the reference's (healer pools a pull, lower is better) and "
                  "its net threat a second. Errors: separate, as the tie rule adds them now; paired, with shared rolls "
                  "removed; pulls, over other pulls as well.", "",
                  "| Fight | Check | Alternative | Reference | Picked | Pulls | Runs | Survival cost | Separate "
                  "| Paired | Pulls error | Net threat | Paired |",
                  "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    if result.get("problems"):
        lines[2:2] = ["Not measured: " + "; ".join(result["problems"]) + ".", ""]
    for check in result["comparisons"]:
        for other in check["alternatives"]:
            cost, value = other.get("survival") or {}, other["value"]
            lines.append(f"| {check['band']} | {check['check']} | {other['name']} | {check['reference']} "
                         f"| {check['picked'] or '-'} | {check['pulls']} | {check['runs']} "
                         f"| {_signed(cost.get('difference'), 4)} | {_plain(cost.get('se_separate'), 4)} "
                         f"| {_plain(cost.get('se_paired'), 4)} | {_plain(cost.get('se_pulls'), 4)} "
                         f"| {_signed(value['difference'], 2)} | {_plain(value['se_paired'], 2)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Print a sampling-errors.json as Markdown.")
    parser.add_argument("file", type=Path)
    print(describe(json.loads(parser.parse_args().file.read_text(encoding="utf-8"))), end="")


if __name__ == "__main__":
    main()
