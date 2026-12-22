"""weight-errors.json's stat errors recomputed for the finished runs that have row files, three ways: heals growing
with the Stamina step (before), heals held at worn health (after), and the latter on other seeds (noise). The
candidate orders are left out, since the stat errors don't read them. Reads HX_WORK (a frozen inputs/auto with
after-run/rows, dungeon-history, scans, exports, RotationData.lua). Writes private JSON to --out."""
import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import hx_common as hx  # noqa: F401  (puts HX_REPO on the path)


def one(job):
    path, work, sv, log = job
    from pipeline import fpl_common, holdout_trials as hr, run_predictions as rp
    work, sessions = Path(work), json.loads((Path(work) / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    saved = json.loads(Path(path).read_text(encoding="utf-8"))["rows"][0]
    run = dict(session=saved["session"], zone=saved["zone"])
    consts = fpl_common.load_constants()
    hr.candidates = lambda *a: []
    play, sized, steps = hr.play, hr.sized_for, hr.stat_steps
    out = {}
    try:
        for name in ("after", "before", "reseed"):
            hr.play = play if name != "reseed" else (
                lambda *a, seed=0, **k: play(*a, seed=seed + 50_000_000, **k))
            hr.sized_for = sized if name != "before" else (lambda healer, hp: healer)
            hr.stat_steps = steps if name != "before" else (
                lambda s: {k: v for k, v in steps(s).items() if k == "Stamina"})
            row = rp.analyse(run, consts, sessions, work, jobs=1, sv=sv, log=log)
            if row is None:
                return run, None, "no replayable pull"
            out[name] = dict(session=row["session"], zone=row["zone"], healer=row["healer"], level=row["level"],
                             sources=row["sources"])
    except Exception as error:
        return run, None, f"{type(error).__name__}: {error}"
    # Only the Stamina step differs between before and after.
    for source, shapes in out["after"]["sources"].items():
        merged = []
        for a, b in zip(shapes, out["before"]["sources"][source], strict=True):
            assert a.get("advice") == b.get("advice"), "the unchanged sheet must play the same"
            merged.append(a if "stats" not in a else dict(a, stats={**a["stats"], **b["stats"]}))
        out["before"]["sources"][source] = merged
    out["saved"] = dict(sources=saved["sources"])
    return run, out, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--sv", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()
    files = sorted((args.work / "after-run" / "rows").glob("*.json"))
    os.environ["FPL_SIM_WORKERS"] = "1"
    from pipeline import run_predictions as rp
    kept = {k: [] for k in ("before", "after", "reseed", "saved")}
    with ProcessPoolExecutor(args.jobs) as pool:
        for run, got, why in pool.map(one, [(str(f), str(args.work), str(args.sv), None) for f in files]):
            print(run["session"][:10], "skipped: " + why if why else "done", flush=True)
            for k in kept if got else ():
                kept[k].append(got[k])
    errors = {k: rp.weight_errors(v) for k, v in kept.items()}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "margins.json").write_text(json.dumps(errors, indent=1), encoding="utf-8")
    print("| Stat | samples | " + " | ".join(errors) + " |")
    for stat in sorted(set().union(*errors.values())):
        cells = [f"{e[stat]['error']} ({e[stat]['measure']})" if stat in e else "-" for e in errors.values()]
        print(f"| {stat} | {errors['after'].get(stat, {}).get('samples')} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
