"""Run cooldown_planner's command on the replay fixture and write what it said as JSON to the file named on the command
line. research/tests/test_cooldown_planner.py runs this in a child process with TZ set, as test_replay_fixture runs
replay_fixture.py, because the log and the SavedVariables give local clock times recorded at UTC-5."""
import contextlib
import io
import json
import lzma
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

import checkout_paths  # noqa: F401
import replay_fixture as rf
from pipeline import fpl_build, fpl_common
from research import cooldown_planner, cooldown_spends as cs, cooldown_visits as cv

BENCH = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "benchmark"


def work_folder(folder, consts):
    """The files the command reads in the PC's work folder, made from the fixtures. Returns the logs' folder."""
    log, sv = rf.unpack(folder)
    args = fpl_build.options(sv=sv, logs=[log], no_write=True, no_diff=True, **rf.SELECTION)
    with contextlib.redirect_stdout(sys.stderr):
        export, _ = fpl_build.build(args, consts)
    work = Path(folder) / "work"
    (work / "save-copy").mkdir(parents=True)
    shutil.move(sv, work / "save-copy")
    (work / "Maraudon_snap216.json").write_text(json.dumps(fpl_build.json_safe(export), default=str), encoding="utf-8")
    shutil.copy(BENCH / "RotationData.lua", work)
    (work / "dungeon-history.json").write_bytes(lzma.decompress((BENCH / "dungeon-history.json.xz").read_bytes()))
    logs = Path(folder) / "logs"
    logs.mkdir()
    # The window ends before the session's first COMBATANT_INFO record of the character (accuracy_benchmark.py).
    with open(log, "a", encoding="utf-8") as fh:
        fh.write((BENCH / "combatant-info.txt").read_text(encoding="utf-8"))
    shutil.move(log, logs)
    return work, logs


def command(*args):
    """(exit status, what the command wrote to stderr)."""
    heard = io.StringIO()
    with contextlib.redirect_stderr(heard):
        try:
            cooldown_planner.main([str(a) for a in args])
        except SystemExit as stopped:
            return stopped.code, heard.getvalue()
    return 0, heard.getvalue()


def main(out):
    consts = fpl_common.load_constants()
    consts["character"] = {**consts["character"], **rf.CHARACTER}
    with tempfile.TemporaryDirectory() as folder:
        work, logs = work_folder(folder, consts)
        consts["paths"] = {**consts["paths"], "combat_logs_dir": str(logs), "combat_log_archive": None}
        report, numbers = Path(folder) / "report.md", Path(folder) / "report.json"
        few = ("--trials", 2, "--workers", 1, "--only", cs.ps.BULWARK, "--only", cs.HEALING_POTION)
        with mock.patch.object(fpl_common, "load_constants", lambda *_: consts):
            full = command("--work", work, *few, "--out", report, "--json", numbers)
            with mock.patch.object(cv, "LEAST_PULLS", 9):
                short = command("--work", work, *few)
            empty = Path(folder) / "empty"
            (empty / "save-copy").mkdir(parents=True)
            shutil.copy(work / "save-copy" / "ForeverProtLogger.lua", empty / "save-copy")
            missing = command("--work", empty, *few)
        result = dict(short=short, full=full, missing=missing,
                      report=report.read_text(encoding="utf-8") if report.is_file() else None,
                      numbers=json.loads(numbers.read_text(encoding="utf-8")) if numbers.is_file() else None)
    Path(out).write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
