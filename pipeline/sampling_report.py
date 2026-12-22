"""Print a sampling-errors.json (sampling_errors.py) as Markdown."""

import argparse
import json
from pathlib import Path
from typing import Any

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
