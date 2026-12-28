"""Exchange a stable save and its logs for tables built by the other PC's service."""
from __future__ import annotations

import gzip
from contextlib import ExitStack
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from pipeline import build_revision, fpl_logs, game_paths, history_files, locations, table_install
from pipeline.generated import replace, write_atomic


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def matches(request, reply):
    return all(request.get(k) and request[k] == reply.get(k) for k in ("job", "code", "player", "builder"))


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


class Exchange:
    """The pairing secret stays outside the sync folder. Data files can arrive after a manifest."""

    def __init__(self, root, key):
        self.root = root / hmac.digest(key, b"paired builds", "sha256").hex()[:20]
        self.key = key
        self.cache = {}
        self.root.mkdir(parents=True, exist_ok=True)

    def sign(self, name, data):
        return hmac.digest(self.key, canonical([name, data]), "sha256").hex()

    def write(self, name, data):
        try:
            old = self.read(name).get("files", {})
        except FileNotFoundError:
            old = {}
        keep = {self.path(item) for item in data.get("files", {}).values()}
        write_atomic(self.root / (name + ".json"), json.dumps([self.sign(name, data), data]))
        for item in old.values():
            path = self.path(item)
            if path not in keep:
                path.unlink(missing_ok=True)

    def read(self, name):
        signature, data = json.loads((self.root / (name + ".json")).read_text(encoding="utf-8"))
        if not hmac.compare_digest(signature, self.sign(name, data)):
            raise ValueError("Invalid paired PC signature")
        return data

    def path(self, item):
        key = item["sha"]
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("Invalid file identifier")
        group = item.get("group", "request")
        if group not in ("request", "tables", "reports"):
            raise ValueError("Invalid file group")
        return self.root / (group + "-" + key + ".gz")

    def send(self, source, group="request", growing=False):
        version = table_install.file_version(source)
        if not version:
            raise FileNotFoundError(source)
        if (source, group) in self.cache:
            old, item = self.cache[source, group]
            if old == version and self.path(item).is_file():
                return item
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            part = Path(folder) / "partial"
            checksum = hashlib.sha256()
            # The client appends combat events while a saved character waits for a build.
            remaining = version[1]
            with source.open("rb") as src, gzip.open(part, "wb", compresslevel=1) as dst:
                while remaining:
                    block = src.read(min(remaining, 1024 * 1024))
                    if not block:
                        raise OSError("Input shortened during transfer")
                    checksum.update(block)
                    dst.write(block)
                    remaining -= len(block)
            now = table_install.file_version(source)
            if now != version and not (growing and now and now[2] == version[2] and now[1] > version[1]):
                raise OSError("Input changed during transfer")
            item = dict(sha=checksum.hexdigest(), size=version[1], time=version[0], group=group)
            target = self.path(item)
            if not target.exists():
                os.replace(part, target)
        self.cache[source, group] = (version, item)
        return item

    def receive(self, item, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_file() and digest(dest) == item["sha"]:
            os.utime(dest, ns=(item["time"], item["time"]))
            return
        with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
            part = Path(folder) / "received"
            with gzip.open(self.path(item), "rb") as src, part.open("wb") as dst:
                while block := src.read(1024 * 1024):
                    if dst.tell() + len(block) > item["size"]:
                        raise ValueError("Oversized transfer")
                    dst.write(block)
            if part.stat().st_size != item["size"] or digest(part) != item["sha"]:
                raise ValueError("Incomplete transfer")
            os.utime(part, ns=(item["time"], item["time"]))
            replace(part, dest)


SAVE = "ForeverProtLogger.lua"
PRIOR = "previous-rotation.lua"
PRICES = "Auctionator.lua"
# Kept beside the player's save copy and sent with each request; the builder reads them and keeps the recovery records.
ARCHIVES = ("snapshot-archive.json.xz", "text-archive.json.xz", "recovery-archive.json.xz")
RECOVERY = ARCHIVES[2]
SEEDS = ("talent-plan.json", "consumables-kept.json", "run-orders.json", "dungeon-history.json",
         "wisdom.json", "defense.json", "enemy-profiles.json", "enemy-kinds.json", "boss-spells.json",
         "conditions-on-you.json", "ability-modifiers.json", "weight-errors.json", "forecast-validation.json")
TABLES = ("ItemScoreData.lua", "RotationData.lua", "AdviceData.lua")
REQUIRED = TABLES[:2]
EXPORT = re.compile(r"[\w-]+_(?:snap\d+|reference)\.json")
RUN = r"\d{4}-\d\d-\d\dT\d{6}_[\w-]+"
RECORD = re.compile(rf"(?:after-run/rows/{RUN}\.json|after-run/{RUN}\.md|disagreements/{RUN}\.json"
                    r"|(?:after-run|disagreements)/state\.json)")


def retained(work):
    for sub in ("", "after-run", "after-run/rows", "disagreements"):
        for path in (work / sub).glob("*"):
            name = path.relative_to(work).as_posix()
            if (EXPORT.fullmatch(name) or RECORD.fullmatch(name)) and path.is_file():
                yield name, path


def references(folder):
    for path in folder.glob("*.json"):
        if not re.fullmatch(r"[\w.-]+\.json", path.name):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(data, dict) and {"selection", "snapshot", "per_pull"} <= data.keys():
            yield path


def input_path(root, name):
    group, _, leaf = name.partition("/")
    if group in ("logs", "archive") and fpl_logs.LOG_NAME.fullmatch(leaf):
        return root / "game" / group / leaf
    if group == "save" and leaf in (SAVE, PRICES):
        return root / "game" / "WTF" / "Account" / "player" / "SavedVariables" / leaf
    if group == "reference" and re.fullmatch(r"[\w.-]+\.json", leaf):
        return root / "inputs" / leaf
    if group == "auto" and (leaf == PRIOR or leaf in SEEDS or EXPORT.fullmatch(leaf) or RECORD.fullmatch(leaf)):
        return root / "inputs" / "auto" / leaf
    if group == "history" and leaf in ARCHIVES:
        return root / "inputs" / "auto" / "save-copy" / leaf
    raise ValueError("Unexpected paired input")

def inventory(paths):
    save = Path(paths["saved_variables"])
    sources = {"save/" + SAVE: save}
    if save.with_name(PRICES).is_file():
        sources["save/" + PRICES] = save.with_name(PRICES)
    for group, key in (("logs", "combat_logs_dir"), ("archive", "combat_log_archive")):
        folder = Path(paths[key])
        if not folder.is_dir():
            if group == "logs":
                raise FileNotFoundError(folder)
            continue
        for file in folder.iterdir():
            if fpl_logs.LOG_NAME.fullmatch(file.name) and file.is_file():
                sources[group + "/" + file.name] = file
    if not any(k.startswith(("logs/", "archive/")) for k in sources):
        raise ValueError("No combat logs available")
    version = table_install.file_version(save)
    if version is None:
        raise OSError("Waiting for stable inputs")
    return sources, version


REPORTS = ("gear-plan.md", "rotation-comparison.md", "encounter-gear-scores.md", "last-refresh.md", "recovery.md",
           "recovery.json")
# Recovery reports and history feed no table or advice: they travel beside the build, and a file that can't be read
# or replaced is left as it was without stopping the tables.
OPTIONAL = ("recovery.md", "recovery.json", RECOVERY)


def quietly(action, *args):
    """Run an action no build may fail over, such as one on a recovery file; True when it worked. Any failure (locked,
    missing, damaged) leaves a recovery file as it was."""
    try:
        action(*args)
        return True
    except Exception:
        return False
REVIEW = "RunReviewData.lua"


def returned_histories(work, folder, paths):
    """Keep unreadable or unsupported data out of an otherwise usable reply. Retry local I/O failures."""
    skipped = []
    for path in paths[:]:
        store = history_files.STORES.get(path.name)
        if not store:
            continue
        target = work / path.name
        if table_install.same(path, target):
            paths.remove(path)
            continue
        try:
            data = history_files.load(path)
            if history_files.format_of(data, store) != store.format:
                raise ValueError("unexpected format")
            history_files.guard(target, data)
        except (ValueError, history_files.HistoryError) as exc:
            paths.remove(path)
            skipped.append(f"Left {path.name} unchanged. {exc}")
    if history_files.report_kept(work, folder, tuple(skipped)) and folder / "last-refresh.md" not in paths:
        paths.append(folder / "last-refresh.md")


def accept(box, request, reply, work, sv, verify):
    if not matches(request, reply) or reply.get("phase") not in ("tables", "reports"):
        raise ValueError("Reply belongs to another build")
    files = reply["files"]
    reports = reply["phase"] == "reports"
    allowed = ({REVIEW, "after-run.md", "disagreements.md", "weight-errors.json"} if reports
               else set(TABLES + REPORTS + SEEDS))
    pattern = RECORD if reports else EXPORT
    if (any(not pattern.fullmatch(n) for n in files.keys() - allowed)
            or (not reports and not set(REQUIRED) <= files.keys())):
        raise ValueError("Unexpected or incomplete build")
    with tempfile.TemporaryDirectory(dir=work) as folder:
        groups: dict[Path, list[Path]] = {}
        optional: list[Path] = []
        for name, item in files.items():
            path = Path(folder) / name
            if name in OPTIONAL:
                # A damaged or missing report is left as it was; the next build sends it again.
                if quietly(box.receive, item, path):
                    optional.append(path)
                continue
            box.receive(item, path)
            groups.setdefault((work / name).parent, []).append(path)
        tables = [p for p in groups.get(work, []) if p.suffix == ".lua"]
        errors: list[str] = []
        verify()
        if not reports:
            returned_histories(work, Path(folder), groups[work])
        with ExitStack() as stack:
            for dest, paths in groups.items():
                dest.mkdir(parents=True, exist_ok=True)
                stack.enter_context(table_install.publish(paths, dest, verify, errors))
            stack.enter_context(table_install.publish(tables, work.parent, verify, errors))
            if tables:
                ok, note = table_install.install_tables(sv, tables, verify, errors)
                if not ok:
                    raise OSError(note)
        if optional:
            def publish():
                with table_install.publish(optional, work, verify):
                    pass
            quietly(publish)


def submit(box, request, sources, work, verify):
    from pipeline import client_checks, snapshot_archive

    copy = work / "save-copy"
    copy.mkdir(exist_ok=True)
    sv = sources["save/" + SAVE]
    with table_install.unbroken(), table_install.publish([sv], copy, verify):
        saved = str(copy / SAVE)
        db = snapshot_archive.load(saved)
        client_checks.refresh(saved, table_install.addon_dir(sv), work / "in-game-checks.md", db)
        keep_recovery(saved, db)
    inputs = dict(sources)
    rotation = work / "RotationData.lua"
    if rotation.is_file():
        inputs["auto/" + PRIOR] = rotation
    inputs.update({"auto/" + name: path for name, path in retained(work)})
    inputs.update({"reference/" + path.name: path for path in references(work.parent)})
    for group, folder, names in (("auto", work, SEEDS), ("history", copy, ARCHIVES)):
        for name in names:
            # Asking whether a recovery file is there can itself fail (access denied); it then stays out.
            if quietly(_require_file, folder / name) if name in OPTIONAL else (folder / name).is_file():
                inputs[group + "/" + name] = folder / name
    files = {name: box.send(path, growing=name.startswith("logs/")) for name, path in inputs.items()
             if Path(name).name not in OPTIONAL}
    files.update(send_optional(box, {name: path for name, path in inputs.items() if Path(name).name in OPTIONAL}))
    verify()
    box.write("request", dict(request, files=files))


def _require_file(path):
    if not path.is_file():
        raise FileNotFoundError(path)


def send_optional(box, paths, group="request"):
    """Send the files that only feed the recovery report; one that can't be read is left out."""
    files = {}
    for name, path in paths.items():
        try:
            files[name] = box.send(path, group)
        except Exception:
            pass
    return files


def keep_recovery(saved, db):
    """Add the save's between-pull records to the archive beside the save copy before it is sent. The archive only
    feeds a report, so a failure here never stops the request."""
    from pipeline import recovery_archive
    try:
        recovery_archive.update(saved, db)
    except Exception:
        pass


def absorb_recovery(root, work):
    """Merge the player's recovery archive received in the sandbox into this PC's own, so the records follow the
    character if this PC becomes the one played on. A failure changes nothing here."""
    from pipeline import recovery_archive
    try:
        builder = root / "inputs" / "auto"
        recovery_archive.absorb(builder / "save-copy" / SAVE, work / "save-copy" / RECOVERY)
        history_files.report_kept(builder)
    except Exception:
        pass


def stage(box, files, root):
    if "save/" + SAVE not in files or not any(k.startswith(("logs/", "archive/")) for k in files):
        raise ValueError("Missing save or logs")
    for name, item in files.items():
        dest = input_path(root, name)
        if dest.name in OPTIONAL:
            # An archive this request lost in transfer: don't build from an earlier request's copy.
            if not quietly(box.receive, item, dest):
                quietly(dest.unlink, True)
        else:
            box.receive(item, dest)
    game = root / "game"
    if "save/" + PRICES not in files:
        input_path(root, "save/" + PRICES).unlink(missing_ok=True)
    for group in ("logs", "archive"):
        for path in (game / group).glob("*WoWCombatLog-*.txt"):
            if fpl_logs.LOG_NAME.fullmatch(path.name) and group + "/" + path.name not in files:
                path.unlink()
    work = root / "inputs" / "auto"
    if "auto/" + PRIOR not in files:
        (work / PRIOR).unlink(missing_ok=True)
    for name, path in retained(work):
        if "auto/" + name not in files:
            path.unlink()
    for path in references(work.parent):
        if "reference/" + path.name not in files:
            path.unlink()
    for group, folder, names in (("auto", work, SEEDS), ("history", work / "save-copy", ARCHIVES)):
        for name in names:
            if group + "/" + name not in files:
                if name in OPTIONAL:
                    quietly((folder / name).unlink, True)
                else:
                    (folder / name).unlink(missing_ok=True)
    paths = dict(forever_root=str(game), saved_variables=str(input_path(root, "save/" + SAVE)),
                 combat_logs_dir=str(game / "logs"), combat_log_archive=str(game / "archive"))
    # The code archive names no player: this PC's own settings name the character that both PCs play, and the healers.
    local = game_paths.local_settings(game_paths.LOCAL)
    players = {name: local[name] for name in ("character", "healers") if name in local}
    write_atomic(root / "config" / "local.yaml", json.dumps(dict(paths=paths, **players)))
    return work


def checkout(code, sandbox):
    """Copy only the installed revision's build code, never executable files from the shared folder."""
    import zipfile

    sandbox.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=sandbox) as temp:
        archive = Path(temp) / "source.zip"
        subprocess.run(["git", "archive", "--format=zip", "-o", str(archive), "HEAD", "pipeline", "model",
                        "config", "addon"], cwd=code, check=True, capture_output=True, stdin=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with zipfile.ZipFile(archive) as files:
            # Report deletions share a cache directory with the preceding revision.
            for name in build_revision.REPORT_ONLY - set(files.namelist()):
                (sandbox / name).unlink(missing_ok=True)
            files.extractall(sandbox)


def configure_paths(root, work):
    # A reader given an explicit constants file skips config/local.yaml.
    import yaml

    constants = root / "config" / "constants.yaml"
    data = yaml.safe_load(constants.read_text(encoding="utf-8"))
    for section, values in json.loads((root / "config" / "local.yaml").read_text(encoding="utf-8")).items():
        data[section] = {**data.get(section, {}), **values}
    write_atomic(constants, yaml.safe_dump(data, sort_keys=False))
    work.mkdir(parents=True, exist_ok=True)
    for name in (*TABLES, *REPORTS, "after-run.md", "disagreements.md"):
        if name in OPTIONAL:
            quietly((work / name).unlink, True)
        else:
            (work / name).unlink(missing_ok=True)
    (work.parent / REVIEW).unlink(missing_ok=True)


def run_step(root, script, option, workers):
    from pipeline import child_process

    env = dict(os.environ, FPL_SIM_WORKERS=str(workers), PYTHONHASHSEED="0", PYTHONIOENCODING="utf-8")
    # Two hours per job allows several steps to reach the existing 15 minute limit.
    python = re.sub(r"pythonw(\.exe)?$", r"python\1", sys.executable)
    result = child_process.run([python, str(root / "pipeline" / script), option],
                               7200, cwd=root, env=env, creationflags=child_process.NO_WINDOW)
    write_atomic(root / (script + ".log"), result.stdout + result.stderr)
    result.check_returncode()


def build_dir(root, request):
    tables = request["code"].partition(":")[0]
    return root / "inputs" / "paired" / "build" / hashlib.sha256(tables.encode()).hexdigest()[:20]


def scanned_bytes(entry):
    """How much of its log a history entry covers, 0 for an entry that doesn't say."""
    if not isinstance(entry, dict):
        return 0
    size = entry.get("size", (entry.get("fingerprint") or [0])[0])
    return size if isinstance(size, int) else 0


def only_copy(old, current):
    """What the older build folder holds that the current one lacks, or "". The game deletes old combat logs, and the
    histories keep the measurements of a deleted log. A new folder starts from the logs that are left, so the one before it
    can hold the last copy of such a log or its measurements. A file that can't be read counts as missing."""
    def logs(folder):
        sizes: dict[str, int] = {}
        for group in ("logs", "archive"):
            for path in (folder / "game" / group).glob("*.txt"):
                name = path.name.removeprefix("Archive-")       # the archived copy of the same log
                sizes[name] = max(sizes.get(name, 0), path.stat().st_size)
        return sizes

    now = logs(current)
    for name, size in logs(old).items():
        if now.get(name, -1) < size:
            return name
    before, work = old / "inputs" / "auto", current / "inputs" / "auto"
    if any((before / history_files.KEPT).rglob("*")):
        return history_files.KEPT
    for name, store in history_files.STORES.items():
        try:
            data = history_files.load(before / name)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return name
        held = history_files.items(data, store)
        if not held:
            continue
        try:
            new = history_files.load(work / name)
        except (OSError, ValueError):
            return name
        found = history_files.items(new, store)
        if held.keys() - found.keys() or any(data.get(k) != new.get(k) for k in store.same):
            return name
        # After a rollback the current folder can hold an entry from when its log was shorter.
        if any(scanned_bytes(entry) > scanned_bytes(found[key][1]) for key, (_, entry) in held.items()):
            return name
    return ""


KEPT_FOLDERS: set[Path] = set()      # those watcher.log already names, so that a check every five minutes doesn't repeat it


def drop_old_builds(root, request):
    """Remove the build folders of other table revisions; each holds about 1 GB, mostly a copy of the player's logs. The
    next build stages every input again, so no build reads them. A folder with something the current one lacks stays. One
    that can't be removed now is tried again at the next call. Nothing is removed through a link or junction."""
    current = build_dir(root, request)
    parent = current.parent
    if not current.is_dir() or parent.resolve() != root.resolve() / "inputs" / "paired" / "build":
        return
    removed = 0
    for folder in list(parent.iterdir()):
        # resolve() also follows a junction, which is_symlink() doesn't report.
        if (folder.name == current.name or not re.fullmatch("[0-9a-f]{20}", folder.name) or not folder.is_dir()
                or folder.resolve() != parent.resolve() / folder.name):
            continue
        if missing := only_copy(folder, current):
            if folder not in KEPT_FOLDERS:
                KEPT_FOLDERS.add(folder)
                print(f"Kept build folder {folder.name}: the current one lacks its {missing} or part of it.", flush=True)
            continue
        shutil.rmtree(folder, ignore_errors=True)
        removed += not folder.exists()
    if removed:
        print(f"Removed {removed} old build folder(s) of other table code.", flush=True)


def build(box, request, root, workers, verify, pairing):
    """verify also stops for a newer request, and pairing only for changed settings or code: finished tables go out even
    when the player has saved again, because during play a save can come sooner than any build ends."""
    sandbox = build_dir(root, request)
    (sandbox / "job.txt").unlink(missing_ok=True)
    checkout(locations.CODE, sandbox)
    work = stage(box, request["files"], sandbox)
    absorb_recovery(root, work)
    configure_paths(sandbox, work)
    # A recovery report an earlier build left and the builder could not remove is not this build's: send only those
    # this refresh wrote.
    earlier = {name: table_install.file_version(work / name) for name in REPORTS if name in OPTIONAL}
    identity = {key: request[key] for key in ("player", "builder", "job", "code")}
    verify()
    if request.get("reports_only"):
        # Only the report readers see this input. A full build must produce its own RotationData.lua.
        replace(work / PRIOR, work / "RotationData.lua")
        report(box, request, sandbox, workers, verify)
        write_atomic(sandbox / "job.txt", identity["job"])
        return
    run_step(sandbox, "fpl_refresh.py", "--no-deploy", workers)
    pairing()
    if not all((work / name).is_file() for name in REQUIRED):
        raise subprocess.CalledProcessError(1, "Incomplete paired tables")
    files = {name: box.send(work / name, "tables") for name in TABLES + REPORTS + SEEDS
             if name not in OPTIONAL and (work / name).is_file()}
    files.update(send_optional(box, {name: work / name for name, version in earlier.items()
                                     if table_install.file_version(work / name) not in (None, version)}, "tables"))
    files.update(changed_files(box, request, work, "tables", EXPORT))
    pairing()
    box.write("tables", dict(identity, phase="tables", files=files))
    write_atomic(sandbox / "job.txt", identity["job"])
    verify()            # a newer save's tables come before this one's reports
    report(box, request, sandbox, workers, verify)


def report(box, request, sandbox, workers, verify):
    identity = {key: request[key] for key in ("player", "builder", "job", "code")}
    work = sandbox / "inputs" / "auto"
    weights = work / "weight-errors.json"
    previous = weights.read_text(encoding="utf-8") if weights.exists() else None
    run_step(sandbox, "after_run.py", "--auto", workers)
    # Later reports reuse this sandbox when another run settles without a new save.
    reduced = previous is not None and (
        not weights.exists() or json.loads(weights.read_text(encoding="utf-8"))["runs"] < json.loads(previous)["runs"])
    if reduced and previous is not None:
        write_atomic(weights, previous)
    verify()
    reports = [work.parent / REVIEW, work / "after-run.md", work / "disagreements.md"]
    files = {p.name: box.send(p, "reports") for p in reports if p.is_file()}
    files.update(changed_files(box, request, work, "reports", RECORD))
    # A player migrated from another PC can have the aggregate but only some of its measured runs.
    if weights.is_file() and not reduced:
        files[weights.name] = box.send(weights, "reports")
    verify()
    box.write("reports", dict(identity, phase="reports", files=files))


def changed_files(box, request, work, phase, pattern):
    files = {}
    for name, path in retained(work):
        if pattern.fullmatch(name) and request["files"].get("auto/" + name, {}).get("sha") != digest(path):
            files[name] = box.send(path, phase)
    return files


def paths_for_player():
    from pipeline import combatlog_lines

    return combatlog_lines.read_constants()["paths"]


def recovery_key(work: Path) -> list[str]:
    """An earlier reply and its table receipt cease to apply after an explicit recovery."""
    try:
        return [digest(work / history_files.RECOVERED)]
    except FileNotFoundError:
        return []


def table_key(box, identity, version, sv, work, names):
    # Same trigger as the watcher. Growing combat logs are picked up with the next save.
    files = {name: digest(work / name) for name in names}
    return box.sign("installed", [identity["player"], identity["builder"], identity["code"].partition(":")[0],
                                  version, digest(Path(sv)), files, *recovery_key(work)])


def reusable(box, identity, version, sv, work):
    try:
        state = json.loads((work / "state.json").read_text(encoding="utf-8"))
        names = state["tables"]
        return (names in (list(TABLES), list(REQUIRED))
                and state["table_key"] == table_key(box, identity, version, sv, work, names)
                and table_install.installed(sv, [work / name for name in names]))
    except (OSError, KeyError, ValueError, TypeError):
        return False


def unanswered(box, identity, sent, recovery):
    """The jobs of earlier saves whose tables may still arrive: those since the last reply, under the same code and with no
    recovery in between."""
    if any(sent.get(k) != value for k, value in dict(identity, recovery=recovery).items()):
        return []
    jobs = [*sent.get("earlier", []), sent["job"]]
    try:
        last = box.read("tables").get("job")
    except (OSError, ValueError):
        last = None
    return jobs[jobs.index(last):] if last in jobs else jobs


def player_tick(box, identity, paths, work, previous, verify):
    from pipeline import service_health

    sources, version = inventory(paths)
    # The live combat log grows every pull. Like the local watcher, request one build per saved character.
    save_version = version
    recovery = recovery_key(work)
    job = hashlib.sha256(canonical([identity, save_version, *recovery])).hexdigest()
    request = dict(identity, job=job)
    sv = paths["saved_variables"]

    def current():
        verify()
        if table_install.file_version(sv) != version:
            raise OSError("Player inputs changed")

    try:
        sent = box.read("request")
    except FileNotFoundError:
        sent = {}
    if not matches(request, sent):
        if previous != version:
            return version, "Waiting for stable inputs"
        request["reports_only"] = reusable(box, identity, version, sv, work)
        request.update(recovery=recovery, earlier=unanswered(box, identity, sent, recovery))
        submit(box, request, sources, work, current)
        return version, "Waiting for the builder"
    for phase in (("reports",) if sent.get("reports_only") else ("tables", "reports")):
        marker = work / ("paired-" + phase + ".txt")
        try:
            reply = box.read(phase)
        except FileNotFoundError:
            reply = {}
        # The tables of an earlier save replace older ones. The reports wait for the latest save.
        earlier = phase == "tables" and reply.get("job") != job and reply.get("job") in sent.get("earlier", [])
        built = dict(request, job=reply["job"]) if earlier else request
        if not matches(built, reply) or reply.get("phase") != phase:
            return version, "Waiting for " + phase
        receipt = box.sign(phase, reply)
        if marker.exists() and marker.read_text(encoding="utf-8") == receipt:
            if earlier:
                return version, "Waiting for " + phase
            continue

        def still_saved():
            verify()
            if table_install.file_version(sv) != save_version:
                raise OSError("A newer save is waiting")

        accept(box, built, reply, work, sv, still_saved)
        if earlier:
            # state.json keeps naming the save it did, so the game still learns when the latest save waits too long.
            service_health.record(work, sv, "build", True, "Tables built from an earlier save. The latest one is next.")
            write_atomic(marker, receipt)
            return version, "Tables from an earlier save received"
        if phase == "tables":
            names = [name for name in TABLES if name in reply["files"]]
            key = table_key(box, identity, version, sv, work, names)
            still_saved()
            write_atomic(work / "state.json", json.dumps(dict(mtime=save_version[0], paired=job,
                                                              tables=names, table_key=key)))
            service_health.build_outcome(work, sv, True, [], True)
        write_atomic(marker, receipt)
    return version, "Tables and reports received"


def builder_tick(box, identity, root, workers, verify):
    request = box.read("request")
    if any(request.get(k) != value for k, value in identity.items()):
        return "Waiting for matching roles and code"

    def current():
        verify()
        if not matches(request, box.read("request")):
            raise OSError("A newer request is waiting")

    try:
        done = matches(request, box.read("reports")) and (request.get("reports_only")
                                                         or matches(request, box.read("tables")))
    except FileNotFoundError:
        done = False
    if not done:
        build(box, request, root, workers, current, verify)
    else:
        import time
        from pipeline import run_predictions
        from pipeline.after_run_job import AfterRunJob

        sandbox = build_dir(root, request)
        marker = sandbox / "job.txt"
        # A dungeon can reach its settlement time after the first report, without another save.
        if (marker.is_file() and time.time() - marker.stat().st_mtime >= AfterRunJob.LOOK_S
                and marker.read_text(encoding="utf-8") == request["job"]):
            marker.touch()
            # Only once this revision's tables and reports are sent, so the folder before it stays while a new one fails.
            quietly(drop_old_builds, root, request)
            if run_predictions.pending(sandbox / "inputs" / "auto"):
                current()
                report(box, request, sandbox, workers, current)
    return "Build complete"


def pairing(raw):
    """The settings and key in settings.json's bytes. ValueError or KeyError when this PC can't use them."""
    settings = json.loads(raw)
    key = bytes.fromhex(settings["key"])
    if len(key) != 32:
        raise ValueError("Pairing requires a 32-byte key")
    role = settings["role"]
    if role not in ("player", "builder") or settings["player"] == settings["builder"]:
        raise ValueError("Invalid paired roles")
    if settings[role].casefold() != os.environ["COMPUTERNAME"].casefold():
        raise ValueError("Wrong PC for this role")
    return settings, key


def watch(config, interval, code_revision):
    import time

    from pipeline.checkout_lock import RefreshBusy, builds_held, checkout_lock

    raw = config.read_bytes()
    settings, key = pairing(raw)
    box = Exchange(Path(settings["folder"]), key)
    role = settings["role"]
    root = config.parents[2]
    work = root / "inputs" / "auto"
    status = work / "paired-status.txt"
    previous = None
    failed = None
    while config.exists() and config.read_bytes() == raw:
        try:
            with checkout_lock(work):
                code = code_revision()
                if not code or builds_held(work):
                    raise RefreshBusy("Waiting for code update")
                identity = dict(player=settings["player"], builder=settings["builder"], code=code)

                def verify():
                    if config.read_bytes() != raw or code_revision() != code or builds_held(work):
                        raise OSError("Pairing or build revision changed")

                if role == "player":
                    previous, message = player_tick(box, identity, paths_for_player(), work, previous, verify)
                else:
                    job = box.read("request")["job"]
                    if failed == job:
                        message = "Build failed. Check the paired build logs before restarting the watcher."
                    else:
                        try:
                            message = builder_tick(box, identity, root, settings["workers"], verify)
                        except subprocess.SubprocessError:
                            failed = job
                            raise
        except (OSError, ValueError, EOFError, RefreshBusy, subprocess.SubprocessError) as exc:
            message = str(exc)
        if not status.exists() or status.read_text(encoding="utf-8") != message:
            write_atomic(status, message)
        time.sleep(interval)
