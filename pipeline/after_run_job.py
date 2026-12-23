"""The watcher's background after-run comparison (after_run.py --auto) as a child process."""
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from pipeline import locations

ROOT = Path(__file__).resolve().parents[1]
PY = re.sub(r"pythonw(\.exe)?$", r"python\1", sys.executable)   # the steps print; pythonw has no console
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # run hidden under pythonw


class AfterRunJob:
    """after_run.py --auto as a child process, started while no save waits to be built and stopped when one
    arrives, so the comparison never delays the tables. A stopped comparison starts over at the next quiet moment."""

    LOOK_S = 300              # seconds between looks for a finished run without a report

    def __init__(self, work: Path) -> None:
        self.work: Path = work
        self.proc: subprocess.Popen[bytes] | None = None
        self.looked: float = -self.LOOK_S
        self.launched: object = None   # disagreement_report.due_key of the job started for that work alone
        self.ended_on: object = None   # due_key of a job that ended by itself: not started again for the same work

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self) -> None:
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        if os.name == "nt":       # the comparison's worker processes are the child's children
            try:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                               creationflags=NO_WINDOW, timeout=60)
            except (OSError, subprocess.SubprocessError):
                pass
        proc.terminate()
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()
        self.proc = None
        self.launched = None     # stopped for a save, not ended: the same work starts again

    def start_if_due(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if self.running() or now - self.looked < self.LOOK_S or not locations.publisher():
            return False
        self.looked = now
        if self.proc is not None:            # the last job ended by itself
            self.ended_on, self.proc = self.launched, None
        from pipeline import disagreement_report, run_predictions
        key = None
        if not run_predictions.pending(self.work):
            key = disagreement_report.due_key(self.work)
            if key is None:
                self.ended_on = None        # the work was done; if it returns, it is new
                return False
            if key == self.ended_on:
                return False
        self.launched = key
        log = self.work / "after-run.log"
        out = log.open("ab")
        self.proc = subprocess.Popen([PY, str(ROOT / "pipeline" / "after_run.py"), "--auto"], cwd=ROOT, stdout=out,
                                     stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        out.close()
        return True
