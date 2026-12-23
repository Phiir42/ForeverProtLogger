"""The PC service's health for the addon: ServiceHealthData.lua (the global FPLServiceHealth), which the game reads
at each /reload, says whether the last code update and the last table build worked, whether the tables lag the
save, and when the service last ran. The addon shows a problem in the minimap button's tooltip and in /fpl status
(Launcher.lua, ForeverProtLogger.lua U.serviceHealth), so a failure on the PC can't leave the game on old advice
without saying so.

Two processes report here: fpl_service.py (code updates, deploy.ps1, and a heartbeat with the lag check) and the
watcher, fpl_refresh.py (table builds). Each writes its own JSON file in inputs/auto, and either one writes the
Lua table from both. The table goes to inputs/ (tools/deploy.ps1's source) and, when the installed .toc lists it,
into the installed addon. A failure to write is printed, never raised: health reporting must not stop the work
it reports on.
"""
import json
from pathlib import Path
import sys
import time

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import destinations, generated, locations, table_install

FILE = "ServiceHealthData.lua"
NAME = "FPLServiceHealth"
PARTS = ("update", "build", "service")
NOTE_CHARS = 160            # one tooltip line in game
# A save the tables haven't been built from, older than this, counts as stale tables. A cold build took 15.5 min on
# Chris's 12-16 save (4 cores) and a waiting code update can add one more build, so an hour is a judgement with
# room for both.
STALE_S = 3600
# The service rewrites the table at least this often while it runs, so the addon can tell a stopped service
# (ForeverProtLogger.lua SERVICE_SILENT_S is three times this).
HEARTBEAT_S = 600


def part_path(work: Path, part: str) -> Path:
    return work / f"health-{part}.json"


def read_part(work: Path, part: str) -> dict:
    try:
        value = json.loads(part_path(work, part).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def short(text: str) -> str:
    """The first non-blank line of text, cut to NOTE_CHARS."""
    line = next((line.strip() for line in str(text).splitlines() if line.strip()), "")
    return line if len(line) <= NOTE_CHARS else line[:NOTE_CHARS - 3] + "..."


def table(work: Path, now: float) -> dict:
    """The FPLServiceHealth table from the parts' files: written is now (epoch seconds); update and build are
    {ok, at, note[, commit]} when known; service is {at[, stale_save]} from the last heartbeat."""
    out: dict = {"written": int(now)}
    for part in PARTS:
        value = read_part(work, part)
        if value:
            out[part] = value
    return out


def write_part(work: Path, part: str, value: dict) -> bool:
    try:
        generated.write_atomic(part_path(work, part), json.dumps(value))
        return True
    except OSError as exc:
        print(f"Cannot write {part_path(work, part).name}: {exc}", file=sys.stderr)
        return False


def render(work: Path, sv: str | Path | None, now: float | None = None) -> None:
    """Write ServiceHealthData.lua into inputs/ and, when the installed .toc loads it, into the installed addon."""
    now = time.time() if now is None else now
    text = generated.table_file(NAME, "pipeline/service_health.py", table(work, now))
    try:
        if not locations.publisher():
            return
        generated.write_atomic(work.parent / FILE, text)
        if sv and FILE in (table_install.toc_entries(sv) or set()):
            destinations.require(table_install.addon_dir(sv))
            generated.write_atomic(table_install.addon_dir(sv) / FILE, text)
    except OSError as exc:
        print(f"Cannot write {FILE}: {exc}", file=sys.stderr)


def record(work: Path, sv: str | Path | None, part: str, ok: bool, note: str, now: float | None = None,
           commit: str | None = None) -> bool:
    """Keep part's latest outcome (ok, a one-line note and the commit it concerns, if any) and rewrite the
    table."""
    now = time.time() if now is None else now
    saved = write_part(work, part, {"ok": bool(ok), "at": int(now), "note": short(note),
                            **({"commit": short(commit)} if commit else {})})
    render(work, sv, now)
    return saved


def build_outcome(work: Path, sv: str | Path, ok: bool | None, log: list[str], installs: bool) -> None:
    """The watcher's report of a finished build: tables built (ok), or the save given up on after its retries
    (False), named by the log's last line that mentions a failure. A build without installation (--no-deploy) or
    without a usable run (None) is not reported."""
    if not installs or ok is None:
        return
    if ok:
        record(work, sv, "build", True, "Tables built from the latest save.")
    else:
        failure = next((line for line in reversed(log) if "fail" in line.lower()), log[0] if log else "")
        record(work, sv, "build", False, f"{failure} See last-refresh.md.")


def stale_save(sv: str | Path, work: Path, now: float) -> int | None:
    """The save's modification time (epoch seconds) when the watcher has not built from it and it is older than
    STALE_S, else None. The watcher's state.json names the save time it last handled (built, given up on after its
    retries, or found without a usable run) in nanoseconds."""
    try:
        saved = Path(sv).stat().st_mtime_ns
    except OSError:
        return None
    try:
        handled = json.loads((work / "state.json").read_text(encoding="utf-8")).get("mtime")
    except (OSError, ValueError, AttributeError):
        handled = None
    if handled == saved or now - saved / 1e9 < STALE_S:
        return None
    return int(saved // 1_000_000_000)


class Heartbeat:
    """The service's periodic rewrite: at most every HEARTBEAT_S, or sooner when the stale check's answer changes."""

    def __init__(self) -> None:
        self.last = float("-inf")
        self.stale: int | None = None

    def beat(self, work: Path, sv: str | Path, now: float | None = None) -> None:
        now = time.time() if now is None else now
        stale = stale_save(sv, work, now)
        if stale == self.stale and now - self.last < HEARTBEAT_S:
            return
        self.last, self.stale = now, stale
        write_part(work, "service", {"at": int(now), **({} if stale is None else {"stale_save": stale})})
        render(work, sv, now)
