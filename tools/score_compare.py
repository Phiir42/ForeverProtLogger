"""Build the gear score table for two commits on the same staged inputs and compare them.

The stage is a folder unpacked from the PC's score-inputs archive: its manifest.json gives build_item_scores's
arguments as paths relative to the stage, and its inputs/auto files are copied into each checkout, where the build
reads them. Both builds run at once, each in its own worktree, with PYTHONHASHSEED=0 and TZ=America/New_York. The
result says whether ItemScoreData.lua and the measurements are byte-identical (the light route in AGENTS.md, "Fixing
bugs") and otherwise lists the values that moved.

    python tools/score_compare.py --stage DIR BASE HEAD [--out DIR] [--python PATH]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import lua_data

TABLE = "ItemScoreData.lua"
MEASURED = "gear-measurements.json"


def git(*args, cwd=ROOT):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def flat(value, name=""):
    """Every leaf of a table, keyed by its path."""
    if isinstance(value, dict):
        return {k: v for key in sorted(value, key=str) for k, v in flat(value[key], f"{name}.{key}").items()}
    if isinstance(value, list):
        return {k: v for i, item in enumerate(value) for k, v in flat(item, f"{name}[{i}]").items()}
    return {name: value}


def changes(before, after):
    """[(path, before, after)] of leaves that differ, numbers by size of the change, largest first."""
    a, b = flat(before), flat(after)
    out = [(k, a.get(k), b.get(k)) for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]

    def size(row):
        _, x, y = row
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            return abs(y - x)
        return float("inf")
    return sorted(out, key=size, reverse=True)


def table(path):
    return lua_data.assigned(path.read_text(encoding="utf-8"), "FPLGearScores")


def build(ref, stage, manifest, out, python):
    """Start build_item_scores for ref in a fresh worktree; returns (process, out folder, worktree, start time)."""
    tree = Path(tempfile.mkdtemp(prefix="score-compare-"))
    git("worktree", "add", "-q", "--detach", str(tree), ref)
    if (stage / "inputs").is_dir():
        shutil.copytree(stage / "inputs", tree / "inputs", dirs_exist_ok=True)
    folder = out / git("rev-parse", "--short", ref)
    folder.mkdir(parents=True, exist_ok=True)
    args = [python, str(tree / "pipeline" / "build_item_scores.py"), "--out", str(folder / TABLE),
            "--write-measurements", str(folder / MEASURED)]
    for name, value in manifest["args"].items():
        values = value if isinstance(value, list) else [value]
        args += [f"--{name}", *(str(stage / v) if manifest.get("paths", True) else str(v) for v in values)]
    env = dict(os.environ, PYTHONHASHSEED="0", TZ="America/New_York")
    log = open(folder / "build.log", "w", encoding="utf-8")
    return subprocess.Popen(args, cwd=tree, env=env, stdout=log, stderr=subprocess.STDOUT), folder, tree, time.time()


def report(folders, seconds, limit=40):
    base, head = folders
    lines = ["| Build | Seconds |", "|---|---:|"] + [f"| {f.name} | {s:.0f} |" for f, s in zip(folders, seconds)]
    for name in (TABLE, MEASURED):
        same = (base / name).read_bytes() == (head / name).read_bytes()
        lines.append(f"\n{name}: {'byte-identical' if same else 'differs'}")
    if (base / TABLE).read_bytes() != (head / TABLE).read_bytes():
        moved = changes(table(base / TABLE), table(head / TABLE))
        lines += [f"\n{len(moved)} values of {TABLE} differ; the largest {min(limit, len(moved))}:", "",
                  "| Path | Before | After |", "|---|---:|---:|"]
        lines += [f"| `{k}` | {x} | {y} |" for k, x, y in moved[:limit]]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "score-compare")
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args(argv)
    stage = args.stage.resolve()
    manifest = json.loads((stage / "manifest.json").read_text(encoding="utf-8"))
    runs = [build(ref, stage, manifest, args.out.resolve(), args.python) for ref in (args.base, args.head)]
    seconds, failed = [], False
    for process, folder, tree, start in runs:
        failed |= process.wait() != 0
        seconds.append(time.time() - start)
        git("worktree", "remove", "--force", str(tree))
        if process.returncode:
            print(f"{folder.name} failed; see {folder / 'build.log'}", file=sys.stderr)
    if failed:
        return 1
    text = report([folder for _, folder, _, _ in runs], seconds)
    (args.out / f"{runs[0][1].name}-{runs[1][1].name}.md").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
