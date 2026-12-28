"""Refresh the addon's gear scores and rotation orders from the latest saved data, and install them.

The game writes SavedVariables only on /reload or logout, and loads the addon's tables only on /reload
or launch, so a refresh shows in game on the next /reload after it finishes.

A rejected score or missing reference tries an older run. Failed optional reports keep their previous files.
With --watch, local builds follow stable saves unless this PC has a paired role.
"""
import argparse
import datetime as dt
import collections
import contextlib
import json
import os
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
from uuid import uuid4

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from model import paladin_mods, run_rejected
from pipeline import (build_revision, child_process, defense_observations, fpl_common, fpl_logs, fpl_sv,
                      game_paths, history_files, locations, recovery, service_health, snapshot_archive, step_cache, table_install)
from pipeline.after_run_job import AfterRunJob
from pipeline.checkout_lock import RefreshBusy, builds_held, checkout_lock
from pipeline.generated import replace, write_atomic
from pipeline.run_windows import local, runs, slug, small
from pipeline.table_install import FileVersion, drop, file_version
from pipeline.refresh_types import (Built, Exports, Failures, Generate, Log, LogSignature, PathLike, Run, Snapshot,
                                     StepFailed)

ROOT = Path(__file__).resolve().parents[1]
WORK = locations.WORK
PY = re.sub(r"pythonw(\.exe)?$", r"python\1", sys.executable)   # the steps print; pythonw has no console
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # run hidden under pythonw
# A step that runs longer than this many seconds is stopped and counts as failed. A slow PC can set its own limit.
STEP_TIMEOUT_S = game_paths.step_limit_s() or 900
STEP_CACHE = True         # reuse step outputs whose inputs are unchanged (step_cache.py); --no-cache turns it off
RETRIES = 2               # refresh attempts after a failure before waiting for the next save
# A run whose median attacker is more than LEVEL_GAP levels below the character is passed over for every table
# and report except its own performance report, while fewer than FAR_RUNS runs have been passed over.
LEVEL_GAP = 5
FAR_RUNS = 6
# Without a dungeon run that near, one whose enemies are up to this far below still comes before an outdoor run. Outdoor
# enemies hit for 0.42 of what dungeon enemies of their level do (105 against 250). At PLAN_HARDER's 1.5 times per 5
# levels, dungeon enemies hit that little about 10 levels lower. Outdoor pulls also have no bosses.
LOWER_GAP = 10
# Tables measured over fewer pulls than this, after pooling, wait until no near run has more: one 15 s pull
# against one enemy gave dodge a twentieth of the value that 17 dungeon pulls did.
MIN_TABLE_PULLS = 15
POOL_RUNS = 8             # other runs at the same level exported for pooling
KEPT_TRIES = 3            # kept exports tried, newest first, before the outdoor runs
PLAN_ITEMS = Path("config") / "candidates" / "levels_48_60.yaml"   # the upgrade plan's candidates, under ROOT
# The plan's second score: enemies 5 levels higher whose hits are 1.5 times as large. Against a run whose enemies
# are 2 to 3 levels below the character, that stands for enemies 2 to 3 levels above.
PLAN_HARDER = ("5", "1.5")


def reference_snapshot(snaps: list[Snapshot], run: Run) -> Snapshot | None:
    """The latest whole snapshot at the run's level taken before the run ended, for the rotation's reference."""
    found = None
    for s in snaps:
        if (s.get("complete") and not s.get("slim") and fpl_sv.level_of(s) == run["level"]
                and s.get("time", 0) <= run["until"]):
            found = s
    return found


def saved_reference(run: Run, export: Path, candidates: list[Path] | None = None) -> Path | None:
    """An earlier export of the same pulls made at the run's level (before the addon slimmed its snapshot)."""
    def ledger(data: dict) -> set[tuple]:
        return {(p["log"], p["index"], p.get("start")) for p in data["per_pull"] if not p.get("skip")}

    invalid = (OSError, ValueError, KeyError, TypeError, AttributeError)
    try:
        pulls = ledger(json.loads(export.read_text(encoding="utf-8")))
    except invalid:
        return None
    if not pulls:
        return None
    if candidates is None:
        candidates = sorted(WORK.parent.glob("*.json")) + sorted(WORK.glob("*_reference.json"))
        # A same-level run used its snapshot export directly. Never consume an abandoned .part.json.
        candidates += sorted(p for p in WORK.glob("*_snap*.json") if re.search(r"_snap\d+$", p.stem) and p != export)
    for path in candidates:
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if (d["snapshot"]["level"] == run["level"] and d["selection"].get("instance") == run["instance"]
                    and ledger(d) == pulls):
                return path
        except invalid:
            continue
    return None


def enemy_gap(export: PathLike) -> float | None:
    """Levels by which the export's median attacker is below the character. None when the export doesn't say."""
    try:
        data = json.loads(Path(export).read_text(encoding="utf-8"))
        mob = data["FIGHT"]["MOB_LVL"]
        mob = mob.get("value") if isinstance(mob, dict) else mob
        return data["snapshot"]["level"] - mob
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def measured_pulls(export: PathLike) -> int | None:
    """Pulls in the export that the tables are measured from. None when the export doesn't say."""
    try:
        data = json.loads(Path(export).read_text(encoding="utf-8"))
        return sum(1 for p in data["per_pull"] if not p.get("skip") and p.get("start_mana") is not None
                   and p.get("length", 0) > 0)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def mark_outdoor(export: PathLike) -> None:
    """Record in an outdoor run's export that it is one, so a later refresh can tell it from a dungeon's."""
    try:
        data = json.loads(Path(export).read_text(encoding="utf-8"))
        data["selection"]["outdoor"] = True
        write_atomic(Path(export), json.dumps(data))
    except (OSError, ValueError, KeyError, TypeError):
        pass


# The laptop's clock was set to Pacific time for the log of 27 December 2026. Until exports recorded the group, a log's
# times were read as this PC's own, so an export of a run since then can hold other fights of the same hour.
MISREAD_CLOCK_SINCE = "2026-12-27"


def usable_group(selection: dict) -> bool:
    """Whether a kept export's pulls may measure the advice: matched to the right fights, and outdoors or in a dungeon
    with a full group."""
    if "group" not in selection:
        return not MISREAD_CLOCK_SINCE <= str(selection.get("until") or "") < "2027"
    return bool(selection.get("outdoor")) or not small(selection["group"])


def saved_near_exports(level: int, work: Path | None = None, outdoor: bool = False,
                       gap: int = LEVEL_GAP) -> list[tuple[Path, dict]]:
    """(path, export) for the snapshot exports kept from earlier refreshes of dungeon runs (or of outdoor runs) whose
    median attacker is within gap levels of a character at this level, newest run first. The addon keeps a
    fixed number of pulls, so later pulls
    remove a run from the save file while its export and its combat log stay on disk."""
    found = []
    for path in (work or WORK).glob("*_snap*.json"):
        if not re.search(r"_snap\d+$", path.stem):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            mob: Any = data["FIGHT"]["MOB_LVL"]
            mob = mob.get("value") if isinstance(mob, dict) else mob
            if data["snapshot"]["level"] > level or level - mob > gap or not data["per_pull"]:
                continue
            if bool(data["selection"].get("outdoor")) != outdoor or not usable_group(data["selection"]):
                continue
            found.append((str(data["selection"].get("until") or ""), data["snapshot"].get("id") or 0, path, data))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return [row[2:] for row in sorted(found, key=lambda row: row[:2], reverse=True)]


def kept_runs(db: dict, snaps: list[Snapshot], level: int, log: Log) -> list[Run]:
    """Skip a kept sheet the gear builder cannot load before searching for a reference."""
    candidates = saved_near_exports(level)[:KEPT_TRIES]
    if not candidates:
        return []
    fpl_sv.restore_slimmed(db, snaps)
    attempts: list[Run] = []
    for path, data in candidates:
        sheet, selection = data["snapshot"], data["selection"]
        sid = sheet.get("id")
        if sid is None:
            log.append(f"Skipping {path.name} without a snapshot id.")
            continue
        try:
            fpl_sv.pick_snapshot(snaps, sid, restored=True)
        except fpl_common.Stop:
            log.append(f"Skipping {path.name}. Snapshot #{sid} lacks the saved data required for gear scores.")
            continue
        attempts.append(dict(saved=path, sheet=sheet["level"], instance=selection.get("instance"),
                             level=(selection.get("pull_levels") or [sheet["level"]])[-1]))
    return attempts


def pool(exports: list[Path], run_level: int | None, level: int, work: Path | None = None,
         outdoor: bool = False, gap: int = LEVEL_GAP) -> tuple[list[Path], str | None]:
    """Add to each of these exports of one run the pulls of every other kept run of its kind (dungeon or outdoor) within
    gap levels and fought at the same character level, so a profile such as "1 attacker" is measured over all of them.
    exports are the run's export
    and, when the run's level is below the character's, its reference; both must list the same pulls. Returns the
    pooled copies' paths and a log line, or the given paths and None when there is nothing to add.

    Pulls at another level stay out: the rotation comparison replays pulls with the character of their level."""
    try:
        loaded = [json.loads(Path(p).read_text(encoding="utf-8")) for p in exports]
        rules = loaded[0]["selection"].get("pull_rules")
        have = {(p.get("log"), p.get("index")) for p in loaded[0]["per_pull"]}
        zones = collections.Counter(p.get("zone") for p in loaded[0]["per_pull"] if p.get("zone"))
        added, names = [], []
        for path, other in saved_near_exports(level, work, outdoor, gap):
            if (path in exports or other["selection"].get("pull_levels") != [run_level]
                    or other["selection"].get("pull_rules") != rules):
                continue
            fresh = [p for p in other["per_pull"] if not p.get("skip") and (p.get("log"), p.get("index")) not in have]
            if fresh:
                have.update((p.get("log"), p.get("index")) for p in fresh)
                added += fresh
                names.append(f"{len(fresh)} from {path.name}")
        if not added or not zones:
            return list(exports), None
        out = []
        for path, data in zip(exports, loaded):
            data["per_pull"] = data["per_pull"] + added
            data["selection"]["pooled_zone"] = zones.most_common(1)[0][0]
            data["selection"]["pooled"] = names
            target = Path(path).with_name(Path(path).stem + "_pooled.json")
            write_atomic(target, json.dumps(data))
            out.append(target)
        return out, f"Pooled {len(added)} more near-level pulls: {', '.join(names)}."
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        return list(exports), f"Could not pool the other near-level runs. {exc}"


class SaveChanged(Exception):
    """The game saved again while the scripts were reading the character."""


def refresh_lock() -> AbstractContextManager[None]:
    """Serialize manual and scheduled builds and the code update."""
    return checkout_lock(WORK)


class StepTimeout(Exception):
    """The watcher retries a timed-out build. A timeout in the optional performance report is logged separately."""

    def __init__(self, script: str, log: Log) -> None:
        super().__init__(f"{script} stopped after {STEP_TIMEOUT_S} s")
        self.log = log


class Background:
    """A report step run in a thread beside the table steps, which don't read its output. run(log) does the work
    and writes its lines to its own log; join() waits for it and adds them to the build log. The steps are
    separate processes, so two of them use two cores."""

    def __init__(self, run: Callable[[Log], object]) -> None:
        self.lines: Log = []
        self.result: object = None
        self.thread = threading.Thread(target=self._run, args=(run,), daemon=True)
        self.thread.start()

    def _run(self, run: Callable[[Log], object]) -> None:
        try:
            self.result = run(self.lines)
        except StepTimeout:
            self.result = False
        except Exception as exc:                 # a report never stops the tables; say what went wrong
            self.result = False
            self.lines.append(f"- report step failed ({type(exc).__name__}): {exc}")

    def join(self, log: Log) -> object:
        self.thread.join()
        log += self.lines
        self.lines = []
        return self.result


def part_outputs(args: tuple[object, ...]) -> tuple[list[str], list[tuple[Path, Path]]]:
    """Use fresh output paths beside their destinations, including the report and Lua table of the same step."""
    texts = [str(a) for a in args]
    outputs = []
    for i, flag in enumerate(texts[:-1], 1):
        if flag in ("--out", "--report", "--addon-data"):
            final = Path(texts[i])
            part = final.with_name(f"{final.stem}.{uuid4().hex}.part{final.suffix}")
            texts[i] = str(part)
            outputs.append((part, final))
    return texts, outputs


def reuse(cache: step_cache.StepCache, key: str, outputs: list[tuple[Path, Path]]) -> step_cache.Entry | None:
    """The stored entry for key, its files written back, or None when the step has to run. A cache that can't be
    read or written runs the step."""
    try:
        entry = cache.lookup(key)
        if entry:
            cache.restore(entry, outputs)
        return entry
    except (OSError, ValueError, KeyError):
        return None


def step(log: Log, *args: object, cache: step_cache.StepCache | None = None) -> bool | None:
    """Return True for success, None for a rejected dungeon and False for an operational failure.
    A timeout raises StepTimeout and preserves the log. With cache (a step_cache.StepCache), a script in
    step_cache.CACHED whose recorded inputs are all unchanged has its stored outputs written back instead of
    running, and a run of one is traced and stored."""
    started = time.monotonic()
    name = Path(str(args[0])).name
    cached = cache if cache is not None and name in step_cache.CACHED else None
    key = cached.key(name, list(args)) if cached is not None else None
    texts, outputs = part_outputs(args)
    entry = reuse(cached, key, outputs) if cached is not None and key else None
    manifest = cached.manifest_path() if cached is not None and key and not entry else None
    try:
        if entry:
            result = subprocess.CompletedProcess(texts, 0, entry["stdout"], "")
        else:
            traced = [str(Path(__file__).with_name("step_trace.py")), str(manifest)] if manifest else []
            # child_process.run, not subprocess.run: on a timeout it ends the script's worker processes too, which
            # otherwise keep the call, and the checkout lock, waiting (child_process's docstring).
            result = child_process.run([PY, *traced, *texts], timeout=STEP_TIMEOUT_S, cwd=ROOT,
                                       env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=NO_WINDOW)
        ok = result.returncode == 0
        if ok:
            for part, final in outputs:
                if not part.is_file() or part.stat().st_size == 0:
                    ok = False
                    result.stderr += f"\nno output written to {final.name}"
        if ok:
            for part, final in outputs:
                replace(part, final)
        if ok and manifest and cached is not None and key:
            stdout = "\n".join((result.stdout + result.stderr).strip().splitlines()[-3:])
            why = cached.store(key, manifest, outputs, stdout)
            if why:
                log.append(f"- `{name}` was not kept for reuse: {why}")
    except subprocess.TimeoutExpired:
        log.append(f"- `{name}` failed: stopped after {STEP_TIMEOUT_S} s")
        raise StepTimeout(name, log)
    finally:
        for part, _ in outputs:
            drop(part)
        if manifest:
            drop(manifest)
    tail = (result.stdout + result.stderr).strip().splitlines()[-3:]
    took = "reused: nothing it reads changed" if entry else f"{time.monotonic() - started:.0f} s"
    log.append(f"- `{name}` {'ok' if ok else 'failed'} ({took}): " + " / ".join(tail))
    if result.returncode == run_rejected.EXIT_STATUS:
        return None
    return ok


def copy_save(sv: str, version: FileVersion | None) -> str:
    """Copy the save to inputs/auto/save-copy/ and return the copy's path. The scripts read the copy, so a save the
    game writes
    during the build (one every few minutes while playing, and a build takes about 10) neither stops the build nor
    changes what it reads; the watcher builds again from the newer save afterwards. The copy stays in place after
    the build because the exports name it as their saved_variables, and a script run on a kept export by hand reads
    the save that export was built from. Raises SaveChanged when the game wrote the save during the copy."""
    if version is None:
        return sv                                   # no save to copy; load_sv reports it
    copy = WORK / "save-copy" / Path(sv).name
    copy.parent.mkdir(parents=True, exist_ok=True)
    partial = copy.with_name(copy.name + ".part")
    shutil.copyfile(sv, partial)
    if file_version(sv) != version or partial.stat().st_size != version[1]:
        drop(partial)
        raise SaveChanged("SavedVariables changed while it was copied. Waiting for a stable save.")
    replace(partial, copy)
    return str(copy)


def refresh(sv: str, deploy: bool = True, refine: bool = True, expected_version: FileVersion | None = None) -> Built:
    """Return (success, log lines). None means there was no usable run to install. The tables are built from a
    copy of the save made at the start, and installed beside the save itself."""
    with refresh_lock(), tempfile.TemporaryDirectory(dir=WORK, prefix=".build-") as folder, ExitStack() as copying:
        version = expected_version or file_version(sv)
        if file_version(sv) != version:
            raise SaveChanged("SavedVariables changed before the refresh. Waiting for a stable save.")
        if deploy:                      # a paired build's own folder holds only copies, so a pause may end it anywhere
            copying.enter_context(table_install.unbroken())
        read = copy_save(sv, version)
        copied = file_version(read)

        def verify() -> None:
            # Only this process writes the copy while it holds the lock, so a change means another tool broke the
            # lock; the tables would then mix two saves.
            if file_version(read) != copied:
                raise SaveChanged("The copy of SavedVariables changed during the refresh.")

        try:
            return build_tables(read, deploy, refine, Path(folder), verify, game_sv=sv, archived=copying.close)
        except SaveChanged:
            raise
        except Exception as exc:
            # A failed rollback replaces the SaveChanged that started it with the OSError that lists the kept
            # backups. It is still a changed input, not a failure of this save, so it costs no retry.
            if file_version(read) != copied:
                raise SaveChanged(f"The copy of SavedVariables changed during the refresh. {exc}") from exc
            raise


def refresh_calibrations(consts: dict, db: dict, snaps: list[Snapshot], sv: str, verify: Callable[[], None], log: Log,
                         game_sv: str | None = None) -> None:
    """Update the proc, defense, encounter history and enemy kind files in inputs/auto from the save and the logs,
    and the in-game self-check report (self_checks.py) against the addon installed beside game_sv. A failure is
    logged and keeps the previous files."""
    from pipeline import client_checks
    try:
        results = client_checks.refresh(sv, table_install.addon_dir(game_sv or sv), WORK / "in-game-checks.md", db)
        failed, waiting = ([n for n, r, _ in results if r == k] for k in ("fail", "waiting"))
        note = (f"{len(failed)} failed ({', '.join(failed)})." if failed else "no failure.") + " See in-game-checks.md."
        log.append(f"In-game self-checks: {note}" + f" {len(waiting)} wait for the next /reload." * bool(waiting))
    except (OSError, ValueError, IndexError, fpl_common.Stop) as exc:
        log.append(f"Could not check the in-game self-checks. {exc}")
    if consts.get("character", {}).get("guid"):
        from pipeline import wisdom_observations
        try:
            state = wisdom_observations.refresh(consts, snaps, WORK)
            log.append(f"Wisdom calibration checked {len(state['sessions'])} sessions. See wisdom-validation.md.")
            if consts.get("paths"):
                state = defense_observations.refresh(consts, WORK)
                log.append(f"Defensive and item effects checked {len(state['sessions'])} sessions. "
                           f"See defense-validation.md.")
        except (OSError, ValueError, fpl_common.Stop) as exc:
            log.append(f"Proc calibration incomplete. Keeping previous estimates or theory. {exc}")
    if consts.get("paths") and consts.get("character", {}).get("guid"):
        from pipeline import history_store
        verify()
        try:
            rows = history_store.refresh(consts, db, sv, WORK)
            log.append(f"Updated accuracy.md and enemy-profiles.md from {len(rows)} pulls.")
        except (OSError, ValueError, fpl_common.Stop) as exc:
            log.append(f"Could not update encounter history. {exc}")
        log.append(recovery.refresh_line(consts, db, WORK, snaps, sv))
        from pipeline import enemy_observations
        try:
            kinds = enemy_observations.refresh(consts, WORK)
            if kinds:
                log.append(f"Updated enemy-kinds.md: {len(kinds['kinds'])} enemy kinds from {kinds['sessions']} logs.")
        except (OSError, ValueError, fpl_common.Stop) as exc:
            log.append(f"Could not update enemy kinds. {exc}")
        log.append(refresh_boss_spells(consts))
        from pipeline import condition_shares
        log.extend(condition_shares.refresh_log(consts, WORK))


def refresh_boss_spells(consts: dict) -> str:
    """Apply the logs to the boss spell catalog (boss_spell_model.refresh_from_logs()); a failure keeps the old copy."""
    from pipeline import boss_spell_model
    from pipeline import fpl_logs
    try:
        logs = fpl_logs.find_logs(consts, None, 0, 4102444800)
        return boss_spell_model.refresh_from_logs(logs, consts["character"]["guid"], WORK)
    except (OSError, ValueError, KeyError, IndexError, fpl_common.Stop) as exc:
        return f"Could not update boss spells. {exc}"


MODIFIERS = Path(fpl_common.ABILITY_MODS)
MODIFIERS_MAX_AGE_S = 24 * 3600


def value_modifiers(export: Path, sv: str, build: Path, rotation: Path, generate: Generate, log: Log) -> None:
    """Play the item lines that change a paladin ability on the event simulator (modifier_events.py, about 2 min)
    when the table is missing, older than a day, from another level or made by an older method (paladin_mods.METHOD).
    Item scores read it on the next build; a failure keeps the old table."""
    try:
        level = json.loads(Path(export).read_text(encoding="utf-8"))["CHAR"]["buff_independent"]["LEVEL"]
        level = level.get("value") if isinstance(level, dict) else level   # an export keeps {"value": 54, "source": ...}
        old = json.loads(MODIFIERS.read_text(encoding="utf-8")) if MODIFIERS.is_file() else {}
    except (OSError, ValueError, KeyError) as exc:
        log.append(f"Item lines that change your abilities were not simulated. {type(exc).__name__}: {exc}")
        return
    if old.get("level") == level and old.get("method") == paladin_mods.METHOD and time.time() - MODIFIERS.stat().st_mtime < MODIFIERS_MAX_AGE_S:
        return
    if not (build / "dungeon-history.json").is_file():
        return
    try:
        ok = generate("modifier_events.py", "--inputs", export, "--sv", sv, "--history",
                      build / "dungeon-history.json", "--rotation", rotation, "--out", MODIFIERS)
    except StepTimeout:
        ok = False
    if not ok:
        log.append("Item lines that change your abilities keep their previous simulator values.")


@dataclass(frozen=True)
class BuildTarget:
    """What one refresh builds with and installs to: the save copy it reads (sv), the game's save beside which the
    addon is installed (game_sv), whether to install (deploy) and refine the rotation, the build folder, the check
    that the save has not changed (verify, raises SaveChanged), the step runner (generate) and the log lines."""
    sv: str
    game_sv: str
    deploy: bool
    refine: bool
    build: Path
    verify: Callable[[], None]
    generate: Generate
    log: Log


def build_and_install(export: Path, reference: Path, single: Exports, stage: str, target: BuildTarget) -> Built | None:
    """Score the items, build the rotation, advice and gear plan from export (reference: the same pulls with that
    day's sheet), then publish and install the tables. Returns the Built result, or None when a kept export fails
    and the next run should be tried. single is (export, reference) before pooling, used when the pooled pulls don't
    score."""
    sv, game_sv, deploy, refine, build = target.sv, target.game_sv, target.deploy, target.refine, target.build
    verify, generate, log = target.verify, target.generate, target.log
    scores, report = build / "ItemScoreData.lua", build / "encounter-gear-scores.md"
    measurements, sampling = build / "gear-measurements.json", build / "sampling-errors.json"

    def score_items(source: Path) -> bool | None:
        return generate("build_item_scores.py", "--inputs", source, "--sv", sv, "--out", scores, "--report", report,
                        "--write-measurements", measurements, "--candidates", ROOT / PLAN_ITEMS,
                        "--sampling-errors", sampling)

    try:  # whole-run picks the rotation build holds; a failure or timeout keeps the earlier picks
        generate("run_orders.py", "--auto", "--sv", sv)
    except StepTimeout:
        log.append("The whole-run order comparison timed out. Keeping its earlier picks.")
    scored = score_items(export)
    if not scored and export != single[0]:
        log.append("The pooled pulls did not score. Using this run alone.")
        export, reference = single
        scored = score_items(export)
    if not scored and stage == "saved":
        # A kept export can be from an older exporter. It is one of several fallbacks, not the run of the
        # save that started this refresh, so its failure moves on to the next one.
        log.append("The kept export did not score. Skipping it.")
        return None
    if not scored:
        return None if scored is None else Built(False, log)
    # The upgrade plan is a report for reading, so a failure or a timeout leaves the last plan and holds back
    # nothing else. It scores every candidate twice: about two minutes for 393 items. It reads only the export and
    # the gear measurements, so it runs beside the rotation.
    plan = build / "gear-plan.md"
    planning = Background(lambda lines: (ROOT / PLAN_ITEMS).exists() and generate(
        "gear_plan.py", "--inputs", export, "--sv", sv, "--items", ROOT / PLAN_ITEMS,
        "--harder", *PLAN_HARDER, "--report", plan, "--quiet", "--read-measurements", measurements, into=lines))
    try:
        rotation, comparison = build / "RotationData.lua", build / "rotation-comparison.md"
        # rotation_report reads the calibration files beside --addon-data.
        for cache in ("dungeon-history.json", "enemy-kinds.json", "forecast-validation.json"):
            if (WORK / cache).is_file():
                shutil.copyfile(WORK / cache, build / cache)
        if not generate("rotation_report.py", "--inputs", export, "--reference-inputs", reference, "--sv", sv,
                        "--report", comparison, "--addon-data", rotation, "--read-measurements", measurements,
                        "--installed", WORK, *(["--refine"] if refine else [])):
            if stage == "saved":
                log.append("Rotation failed for the kept export. Skipping it.")
                return None
            log.append("Rotation failed. Keeping the previous tables.")
            return Built(False, log)
        # The talent order and the consumables: the order is searched (minutes) only when the plan file no longer
        # fits the saved build. A failure or a timeout here leaves the gear scores and rotation to install as
        # before, so this step's timeout is not the whole refresh's.
        advice, prices = build / "AdviceData.lua", Path(game_sv).with_name("Auctionator.lua")  # not beside sv
        try:
            advised = generate("advice_data.py", "--inputs", export, "--sv", sv, "--out", advice, "--prices", prices,
                               "--plan", WORK / "talent-plan.json", "--kept", WORK / "consumables-kept.json",
                               *(["--history", build / "dungeon-history.json", "--rotation", rotation]
                                 if (build / "dungeon-history.json").is_file() else []))
        except StepTimeout:
            advised = False
    finally:
        planned = planning.join(log)
    value_modifiers(export, sv, build, rotation, generate, log)
    built = [scores, report, rotation, comparison] + [advice] * bool(advised) + [plan] * bool(planned)
    # Nested rollback callbacks can replace earlier exceptions. Keep every failure from this build.
    restore_errors: list[str] = []
    with table_install.publish(built, WORK, verify, restore_errors):
        table_install.keep_report(sampling, WORK, log)
        if not deploy:
            log.append("Built in inputs/auto. Skipped installation (--no-deploy).")
            return Built(True, log)
        # deploy.ps1 needs the new inputs even if the installed manifest is missing.
        with table_install.publish(built, WORK.parent, verify, restore_errors):
            tables = [scores, rotation]
            if advised:
                # An addon installed before this table existed doesn't load it: the other tables still go in,
                # and deploy.ps1 adds this one from inputs/.
                if advice.name in (table_install.toc_entries(game_sv) or set()):
                    tables.append(advice)
                else:
                    log.append("AdviceData.lua is built; the installed addon loads it after tools/deploy.ps1 "
                               "and a /reload.")
            if table_install.installed(game_sv, tables):
                verify()
                log.append("The generated tables are unchanged: nothing to install.")
                return Built(True, log)
            try:
                ok, note = table_install.install_tables(game_sv, tables, verify, restore_errors)
            except OSError as exc:
                ok, note = False, f"Installation failed: {exc}"
            if not ok:
                try:
                    verify()
                except SaveChanged as exc:
                    raise SaveChanged(f"{exc} {note}") from exc
            log.append(note)
            return Built(ok, log)


def performance_report(generate: Generate, name: str, export: Path, reference: Path | None, sv: str) -> Background:
    """Start the performance report of the first exported run as a Background step: it reads only this export, so
    it runs beside the table steps."""
    performance = WORK / f"{name}_performance.md"
    ref_args = ["--reference-inputs", reference] if reference and reference != export else []

    def run(lines: Log) -> None:
        try:
            if generate("performance_report.py", "--inputs", export, "--sv", sv, *ref_args, publish_as=performance,
                        into=lines):
                lines.append(f"Performance report: {performance.name}")
        except StepTimeout:
            lines.append("The performance report timed out; the addon tables are not affected.")
        except OSError as exc:
            lines.append(f"Could not write {performance.name}. The addon tables are not affected. {exc}")
    return Background(run)


def export_window(run: Run, sv: str) -> list[object]:
    return ["--since", local(run["since"], -1), "--until", local(run["until"], 1), "--instance", run["instance"],
            "--no-diff", "--sv", sv]


def run_export(run: Run, stage: str, current: Snapshot, snaps: list[Snapshot], generate: Generate, sv: str,
               log: Log) -> Exports | None:
    """The run's two exports, or None for a rejected run. Raises StepFailed when a step fails."""
    reference: Path | None
    if stage == "saved":
        export = reference = run["saved"]
        log.append(f"No run within {LEVEL_GAP} levels of you is left in the saved pulls. "
                   f"Using the kept export {export.name}, with the character of its level {run['sheet']} snapshot.")
        if run["level"] != run["sheet"]:
            # The rotation comparison replays the pulls with a sheet of the level they were fought at.
            reference = saved_reference(run, export)
            if reference is None:
                # Replaying with today's sheet is less exact than with that day's, and better than no table.
                reference = export
                log.append(f"No matching level {run['level']} reference for it. The rotation replays its "
                           "pulls with its own sheet.")
            else:
                log.append(f"Reference: {reference.name}.")
        return export, reference
    name = slug(run)
    window = export_window(run, sv)
    log.append(f"Trying {run['instance']}, {run['pulls']} pulls from {local(run['since'])} at level {run['level']}.")
    export = WORK / f"{name}_snap{current['id']}.json"
    exported = generate("fpl_export.py", *window, publish_as=export)
    if exported is False:
        raise StepFailed("fpl_export.py")
    if exported is None:
        return None
    if run.get("outdoor"):
        mark_outdoor(export)
    reference = WORK / f"{name}_reference.json"
    if run["level"] == fpl_sv.level_of(current):
        reference = export
    elif not reference.is_file() or not saved_reference(run, export, [reference]):
        ref = reference_snapshot(snaps, run)
        regenerated = (generate("fpl_export.py", *window, "--snapshot", ref["id"], publish_as=reference)
                       if ref is not None else None)
        if not regenerated:
            reference = saved_reference(run, export)
            if reference is None:
                if regenerated is False:
                    raise StepFailed("fpl_export.py --snapshot")
                # Replaying with today's sheet is less exact than with that day's, and better than no table.
                reference = export
                log.append(f"No matching level {run['level']} reference. The rotation replays these pulls "
                           "with the current sheet.")
            else:
                log.append(f"Reference: {reference.name}.")
    return export, reference


def export_neighbors(run: Run, candidates: list[Run], current: Snapshot, generate: Generate, sv: str) -> None:
    # Kept exports are what pool() reads, so the other runs of this kind at this level need one.
    others = [r for r in candidates if r is not run and r["level"] == run["level"]
              and bool(r.get("outdoor")) == bool(run.get("outdoor"))
              and (r.get("outdoor") or not small(r.get("group")))][:POOL_RUNS]
    for other in others:
        kept = WORK / f"{slug(other)}_snap{current['id']}.json"
        if not kept.is_file() and generate("fpl_export.py", *export_window(other, sv), publish_as=kept) \
                and other.get("outdoor"):
            mark_outdoor(kept)


def build_tables(sv: str, deploy: bool, refine: bool, build: Path, verify: Callable[[], None],
                 game_sv: str | None = None, archived: Callable[[], None] = lambda: None) -> Built:
    """Build from the save copy sv and install beside game_sv, which defaults to sv. archived() is called once the copy's
    snapshots are in the archive."""
    game_sv = game_sv or sv
    consts = fpl_common.load_constants()
    db = snapshot_archive.load(sv)      # keeps every snapshot read, so the addon can drop its oldest
    archived()
    verify()
    snaps = fpl_sv.snapshots(db)
    current = fpl_sv.pick_snapshot(snaps)
    log = [f"Snapshot #{current['id']}, level {fpl_sv.level_of(current)}."]
    cache = step_cache.StepCache(WORK / "step-cache", build) if STEP_CACHE else None

    def generate(script: str, *args: object, publish_as: Path | None = None, into: Log | None = None) -> bool | None:
        # Keep the successful exports and performance report even if the gear model rejects this run. into: the
        # log list of a Background step.
        if publish_as:
            args += ("--out", build / publish_as.name)
        verify()
        ok = step(log if into is None else into, ROOT / "pipeline" / script, *args, cache=cache)
        verify()
        if ok and publish_as:
            replace(build / publish_as.name, publish_as)
        return ok

    refresh_calibrations(consts, db, snaps, sv, verify, log, game_sv)

    target = BuildTarget(sv, game_sv, deploy, refine, build, verify, generate, log)
    search = _RunSearch(current, snaps, runs(db), target)
    try:
        for stage in STAGES:
            for run in search.stage_runs(stage, db):
                result = search.attempt(run, stage)
                if result is not None:
                    return result
        verify()
        log.append("No usable dungeon run: nothing changed.")
        return Built(None, log)
    finally:
        if search.report is not None:
            search.report.join(log)
        if cache is not None:
            cache.close()


# The tables and the advice are for enemies near the character's level, and dungeon enemies come first: outdoor
# enemies of the same level hit for less than half as much (105 against 250 at level 46, 12 December), which leaves
# block value worth nothing and the survival model without a time to death. The stages, in order: the newest dungeon
# run whose median attacker is within LEVEL_GAP levels (up to FAR_RUNS runs further below are passed over); a near
# dungeon run's export kept on disk; the newest dungeon run passed over that is within LOWER_GAP levels; the newest near
# outdoor run; a run that had fewer than MIN_TABLE_PULLS pulls; the newest run passed over.
STAGES = ("near", "saved", "lower", "outdoor", "thin", "far")


class _RunSearch:
    """build_tables' search for the run to build from: the runs passed over so far (far, thin) and the performance
    report's Background step, started with the first export."""

    def __init__(self, current: Snapshot, snaps: list[Snapshot], candidates: list[Run], target: BuildTarget) -> None:
        self.current, self.snaps, self.candidates, self.target = current, snaps, candidates, target
        self.sv, self.generate, self.log = target.sv, target.generate, target.log
        self.far: list[Run] = []
        self.lower: list[Run] = []               # those in far that are dungeon runs within LOWER_GAP
        self.thin: list[Run] = []
        self.report: Background | None = None

    def stage_runs(self, stage: str, db: dict) -> list[Run]:
        """The runs a stage tries, in order. The far and thin stages retry the runs passed over before them."""
        if stage == "saved":
            # The save file holds no near dungeon run. An export kept from an earlier refresh still pairs with its
            # combat log; its worn gear is the gear of its own snapshot.
            return kept_runs(db, self.snaps, fpl_sv.level_of(self.current), self.log)
        if stage in ("near", "outdoor"):
            return [r for r in self.candidates if bool(r.get("outdoor")) == (stage == "outdoor")]
        if stage == "lower":
            return list(self.lower)
        return self.far if stage == "far" else self.thin

    def attempt(self, run: Run, stage: str) -> Built | None:
        """Export run and build from it. None: try the next run; otherwise build_tables' result."""
        log = self.log
        try:
            pair = run_export(run, stage, self.current, self.snaps, self.generate, self.sv, log)
        except StepFailed:
            return Built(False, log)
        if pair is None:
            return None
        export, reference = pair
        if self._passed_over_far(run, stage, export, reference) or reference is None:
            return None
        if not run.get("outdoor") and small(run.get("group")):
            log.append(f"Passed over {run['instance']} from {local(run['since'])}: {run['group']} players, not a full "
                       "group.")
            return None
        single = export, reference
        if stage in ("near", "lower", "outdoor", "thin"):
            export_neighbors(run, self.candidates, self.current, self.generate, self.sv)
        if stage != "far":
            pooled, note = pool([export] if reference == export else [export, reference], run["level"],
                                fpl_sv.level_of(self.current), outdoor=bool(run.get("outdoor")),
                                gap=LOWER_GAP if run in self.lower else LEVEL_GAP)
            export, reference = pooled[0], pooled[-1]
            if note:
                log.append(note)
        if stage in ("near", "lower", "outdoor") and self._too_few_pulls(run, export):
            return None
        return build_and_install(export, reference, single, stage, self.target)

    def _passed_over_far(self, run: Run, stage: str, export: Path, reference: Path | None) -> bool:
        """Start the performance report with the first export, and pass over a near run whose enemies are more
        than LEVEL_GAP levels below you (keeping it for the far stage). True when passed over."""
        gap = enemy_gap(export) if stage in ("near", "outdoor") else None
        far = gap is not None and gap > LEVEL_GAP and len(self.far) < FAR_RUNS
        if far and gap is not None:
            self.far.append(run)
            if stage == "near" and gap <= LOWER_GAP:
                self.lower.append(run)
        if self.report is None and stage != "saved":
            self.report = performance_report(self.generate, slug(run), export, reference, self.sv)
        if far:
            self.log.append(f"Passed over {run['instance']} from {local(run['since'])}: its "
                            f"enemies are {gap:g} levels below you.")
        elif stage in ("lower", "far"):
            self.log.append(f"No recent dungeon run has enemies within {LEVEL_GAP} levels of you. "
                            f"Using {run['instance']}.")
        return far

    def _too_few_pulls(self, run: Run, export: Path) -> bool:
        """Keep a run with fewer than MIN_TABLE_PULLS pooled pulls for the thin stage. True when passed over."""
        count = measured_pulls(export)
        if count is None or count >= MIN_TABLE_PULLS:
            return False
        self.thin.append(run)
        self.log.append(f"Passed over {run['instance']} from {local(run['since'])} for "
                        f"now: {count} pulls with "
                        f"the pooled ones, fewer than {MIN_TABLE_PULLS}.")
        return True


def write_status(log: Log) -> None:
    """Record the refresh and kept histories. A status write failure leaves the watcher running."""
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        write_atomic(WORK / "last-refresh.md", f"# Refresh, {stamp}\n\n" + "\n".join(log + history_files.notices(WORK)) + "\n")
    except OSError as exc:
        print(f"Cannot write the refresh status: {exc}", file=sys.stderr)


def mtime_of(path: str) -> int | None:
    version = file_version(path)
    return version[0] if version else None


def load_seen(state: Path, settings: dict | None = None) -> int | None:
    """A build without deployment or for another file cannot satisfy this watcher's request."""
    try:
        saved = json.loads(state.read_text(encoding="utf-8"))
        return saved.get("mtime") if saved.get("settings") == settings else None
    except (OSError, ValueError, AttributeError):
        return None


def save_seen(state: Path, mtime: int | None, settings: dict | None = None) -> None:
    try:
        write_atomic(state, json.dumps({"mtime": mtime, "settings": settings}))
    except OSError as exc:
        print(f"Cannot write {state}: {exc}", file=sys.stderr)


NO_FAILURES: Failures = (None, 0)


def check(sv: str, seen: int | None, failures: Failures, interval: float, refine: bool, deploy: bool,
          sleep: Callable[[float], None] = time.sleep) -> tuple[int | None, Failures]:
    """One watch step. Returns the new (seen, failures); failures is (save time, count) for the save whose
    refreshes have failed.

    The file identity, size and modification time must stay unchanged for one interval. A failed build or
    installation gets RETRIES more attempts. An overlapping refresh or a changed save costs no attempt.
    Exhausted failures stay in memory until restart. A save with no usable run is handled."""
    version = file_version(sv)
    if version is None or version[0] == seen:
        return seen, failures
    mtime = version[0]
    sleep(interval)
    if file_version(sv) != version or builds_held(WORK):
        # A code update waiting for the lock goes first; the watcher it restarts builds this save.
        return seen, failures
    count = failures[1] if failures[0] == mtime else 0
    try:
        ok, log = refresh(sv, deploy=deploy, refine=refine, expected_version=version)
    except RefreshBusy:
        return seen, failures
    except SaveChanged as exc:
        write_status([str(exc)])
        return seen, NO_FAILURES
    except Exception as exc:                                   # keep watching after any failure
        ok = False
        log = getattr(exc, "log", []) + [f"Refresh failed ({type(exc).__name__}): {exc}"]
    if file_version(sv) != version:
        # The game saved during the build. The tables are from the save the build copied; the next check builds
        # from the newer one, so neither this save's success nor its failure is remembered.
        if ok is not None:
            log.append("The game saved again during the build: building from the newer save next.")
        write_status(log)
        return seen, NO_FAILURES
    if ok is False:
        count += 1
        if count <= RETRIES:
            log.append(f"Trying again in {interval:g} s (attempt {count + 1} of {RETRIES + 1}).")
            write_status(log)
            return seen, (mtime, count)
        log.append("Automatic retries stopped for this save. Restart the watcher after fixing the "
                   "error or wait for the next save.")
        write_status(log)
        service_health.build_outcome(WORK, sv, False, log, deploy)
        return mtime, (mtime, count)
    write_status(log)
    service_health.build_outcome(WORK, sv, ok, log, deploy)
    return mtime, NO_FAILURES


def check_wisdom(cfg: dict, pending: LogSignature | None, handled: LogSignature | None
                 ) -> tuple[LogSignature, LogSignature | None]:
    """A quiet interval can close a log even when the game hasn't saved the character."""
    from pipeline import wisdom_observations
    signature = []
    for filename in fpl_logs.find_logs(cfg, None, 0, 4102444800):
        stat = Path(filename).stat()
        signature.append((filename, stat.st_size, stat.st_mtime_ns))
    if signature == pending and signature != handled:
        wisdom_observations.refresh(cfg, [], WORK)
        if cfg.get("paths"):
            defense_observations.refresh(cfg, WORK)
            if cfg["paths"].get("saved_variables"):
                from pipeline import history_store
                saved = cfg["paths"]["saved_variables"]
                history_store.refresh(cfg, fpl_sv.load_sv(saved), saved, WORK)
        history_files.report_kept(WORK)
        handled = signature
    return signature, handled


def code_revision() -> str | None:
    """The installed table and report revisions, or None outside a git checkout."""
    try:
        result = subprocess.run(["git", "ls-tree", "-rz", "HEAD", "--", "pipeline", "model", "config", *build_revision.PACKAGES],
                                cwd=ROOT, capture_output=True, creationflags=NO_WINDOW, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return build_revision.revisions(result.stdout) if result.returncode == 0 and result.stdout else None


def drop_old_builds() -> None:
    """Remove the build folders of builds whose process was ended before it could clean up."""
    with contextlib.suppress(RefreshBusy), refresh_lock():
        for folder in WORK.glob(".build-*"):
            shutil.rmtree(folder, ignore_errors=True)


def watch(sv: str, interval: float, refine: bool, deploy: bool = True) -> None:
    """Refresh after each save: the file's modification time changed and then held still for one interval.
    The saved state names the code that built the tables, so a watcher started on changed code refreshes the
    current save again. While nothing waits to be built, finished dungeon runs get their after-run report
    (AfterRunJob)."""
    state = WORK / "state.json"
    drop_old_builds()
    settings = dict(sv=str(Path(sv).resolve()), refine=refine, deploy=deploy, code=code_revision())
    seen, failures, identity = None, NO_FAILURES, None
    cfg = fpl_common.load_constants()
    cfg["paths"]["saved_variables"] = sv
    pending = handled = None
    after = AfterRunJob(WORK)
    paired = WORK.parent / "paired" / "settings.json"
    while True:
        if deploy and paired.exists():
            from pipeline import paired_build
            after.stop()
            paired_build.watch(paired, interval, code_revision)
            return
        version = file_version(sv)
        if version and version[0] != seen:
            after.stop()
        if version and version[1:] != identity:
            identity = version[1:]
            settings.update(size=version[1], file_id=version[2])
            seen, failures = load_seen(state, settings), NO_FAILURES
        new, failures = check(sv, seen, failures, interval, refine, deploy)
        if new != seen:
            seen = new
            if failures == NO_FAILURES:
                save_seen(state, seen, settings)
        elif mtime_of(sv) == seen:
            try:
                with refresh_lock():
                    pending, handled = check_wisdom(cfg, pending, handled)
            except RefreshBusy:
                pass
            except Exception as exc:
                write_status([f"Cannot update procs from the native logs. {exc}"])
            try:
                after.start_if_due()
            except Exception as exc:                           # the report is optional; the watcher keeps going
                print(f"Cannot start the after-run report. {exc}", file=sys.stderr, flush=True)
        time.sleep(interval)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sv", help="SavedVariables file (default: paths.saved_variables in constants.yaml)")
    ap.add_argument("--watch", action="store_true", help="watch saves or run the paired PC role")
    ap.add_argument("--interval", type=float, default=15, help="seconds between checks in --watch (default 15)")
    ap.add_argument("--no-deploy", action="store_true", help="build the tables but don't install them")
    ap.add_argument("--fast", action="store_true", help="skip the rotation search's finer second pass")
    ap.add_argument("--no-cache", action="store_true", help="run every step, without reusing stored outputs")
    args = ap.parse_args()
    global STEP_CACHE
    STEP_CACHE = not args.no_cache
    sv = str(Path(args.sv or fpl_common.load_constants()["paths"]["saved_variables"]).resolve())
    if args.watch:
        return child_process.only_watcher(WORK, lambda: watch(sv, args.interval, not args.fast, not args.no_deploy))
    try:
        ok, log = refresh(sv, deploy=not args.no_deploy, refine=not args.fast)
    except StepTimeout as exc:
        ok, log = False, exc.log
    except RefreshBusy as exc:
        ap.exit(1, f"{exc}\n")
    except (OSError, SaveChanged, fpl_common.Stop) as exc:
        ok, log = False, [f"Refresh failed: {exc}"]
    write_status(log)
    print("\n".join(log))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
