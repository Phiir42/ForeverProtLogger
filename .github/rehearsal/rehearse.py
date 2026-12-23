"""Goes through installations, updates and failures of the PC service on a throwaway Windows machine that GitHub hosts
(rehearsal.yml). Never run it on a PC of the project: it uses the folders and the task name of the live installations.

    python rehearse.py <scenario>

The machine gets what a PC has: the checkout C:\\CharacterExport with its virtual environment, the game's folder with a save
and a log, and earlier sessions whose logs are gone. All of it comes from the public test fixtures. A repository on this
machine stands in for GitHub's, so that updates can be pushed to it. isolation_check.ps1 runs before this script and uses
nothing of the code under test. The scheduler, the processes, the locks and the files are Windows' own."""
from collections import Counter
from collections.abc import Callable
import contextlib
import gzip
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
UNDER = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve() / "under-test"
TESTED = (HERE / "commit.txt").read_text(encoding="utf-8").split()[0]
ROOT, SERVER, AUTHOR = Path("C:/CharacterExport"), Path("C:/server.git"), Path("C:/author")
GAME = Path("C:/Program Files (x86)/World of Warcraft/_forever_")
SAVE = GAME / "WTF" / "Account" / "1" / "SavedVariables" / "ForeverProtLogger.lua"
ADDON = GAME / "Interface" / "AddOns" / "ForeverProtLogger"
WORK = ROOT / "inputs" / "auto"
SERVICE = Path(os.environ.get("USERPROFILE", "C:/nobody")) / "CharacterExport-files" / "service"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
INSTALLER = ROOT / "tools" / "install-refresh-task.ps1"
TASK = "ForeverProtLogger refresh"
LOG = "WoWCombatLog-121426_214428.txt"
MADE_UP = "Player-0001-00000001"
TABLES = ("ItemScoreData.lua", "RotationData.lua", "AdviceData.lua")
SCRIPTS = ("service_launcher.py", "version_service.py", "fpl_service.py", "fpl_refresh.py")
KEPT_STEPS = {"fpl_export.py", "build_item_scores.py", "rotation_report.py", "gear_plan.py", "performance_report.py"}
CHECKOUT_RUNS = {"checkout's supervisor": 1, "checkout's service": 1, "watcher": 1}
LIVE = ROOT / "rehearsal-live"          # the faulty commits fail only where this file is, so not in their tests
BEGAN = time.monotonic()
failures: list[str] = []


def say(text: str) -> None:
    took = int(time.monotonic() - BEGAN)
    print(f"[{took // 60:3d}:{took % 60:02d}] {text}", flush=True)


def check(title: str, ok: object, detail: object = "") -> bool:
    say(f"{'ok  ' if ok else 'FAIL'} {title}" + ("" if ok or detail == "" else f"\n       {detail}"))
    if not ok:
        failures.append(title)
    return bool(ok)


def wait(title: str, asked: Callable[[], object], limit: float, every: float = 2) -> float:
    """Wait until asked() is true and return the seconds that took. Failed when it takes longer than limit."""
    start = time.monotonic()
    while True:
        with contextlib.suppress(OSError, ValueError, KeyError, RuntimeError):
            if asked():
                took = time.monotonic() - start
                say(f"ok   {title}, after {took:.0f} s")
                return took
        if time.monotonic() - start > limit:
            check(title, False, f"not within {limit:.0f} s; running: {running()}, owner: {owner()}")
            raise RuntimeError(title)
        time.sleep(every)


def run(args: list, cwd: Path | None = None, limit: float = 900, good: bool = True, env: dict | None = None
        ) -> subprocess.CompletedProcess[str]:
    done = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=limit, env=env, stdin=subprocess.DEVNULL)
    if good and done.returncode:
        raise RuntimeError(f"{args} ended with {done.returncode}: {(done.stdout + done.stderr)[-2000:]}")
    return done


def git(where: Path, *args: object) -> str:
    return run(["git", "-C", where, *args]).stdout.strip()


def shell(text: str, good: bool = True) -> str:
    return run(["powershell.exe", "-NoProfile", "-Command", "$ErrorActionPreference = 'Stop'; " + text], good=good).stdout.strip()


def text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


# ---- what the machine is doing ----------------------------------------------------------------------------------------

def processes() -> dict[int, tuple[int, str, str]]:
    """{number: (parent, script, command line from the script on)} of the service's processes. A virtual environment's
    python.exe starts the interpreter as a child with the same command line, which counts as the same process."""
    out = shell("ConvertTo-Json -Compress @(Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                "Select-Object ProcessId, ParentProcessId, CommandLine)")
    found = {}
    for row in json.loads(out or "[]"):
        line = row["CommandLine"] or ""
        script = next((name for name in SCRIPTS if name in line), None)
        ours = any(str(folder).lower() in line.lower().replace("/", "\\") for folder in (ROOT, SERVICE))      # no test's
        if script and ours:
            found[row["ProcessId"]] = (row["ParentProcessId"], script, line)

    def same(a: str, b: str, script: str) -> bool:
        return script in b and a[a.index(script):] == b[b.index(script):]
    return {number: (parent, script, line) for number, (parent, script, line) in found.items()
            if not (parent in found and same(line, found[parent][2], script))}


def running() -> dict[str, int]:
    """{what runs: how many of it}."""
    out: Counter[str] = Counter()
    for _, script, line in processes().values():
        kind = {"service_launcher.py": "launcher", "version_service.py": "version", "fpl_refresh.py": "watcher"}.get(script)
        kind = kind or ("checkout's service" if "--child" in line else "checkout's supervisor")
        version = re.search(r"versions[\\/](\d{4}-\w+)[\\/]", line)
        out[f"{kind} {version[1]}" if version else kind] += 1
    return dict(out)


def versions_run(name: str) -> dict[str, int]:
    return {"launcher": 1, f"version {name}": 1, f"watcher {name}": 1}


def one_service(expected: dict[str, int], limit: float = 240) -> None:
    """Exactly these processes run, three times in a row."""
    seen: list[dict[str, int]] = []
    end = time.monotonic() + limit
    while time.monotonic() < end:
        seen.append(running())
        if seen[-3:] == [expected] * 3:
            say(f"ok   exactly one service runs: {expected}")
            return
        time.sleep(3)
    check("exactly one service runs", False, f"wanted {expected}, found {seen[-3:]}")


def owner() -> str:
    """Whose results count: the name of a version, or `checkout`."""
    name = text(WORK / "publisher")
    return "checkout" if (WORK / "versions-stopped").exists() or not name else name


def owned_by(commit: str) -> bool:
    return owner().partition("-")[2] == commit[:12]


def folder_of(name: str) -> Path:
    return ROOT if name == "checkout" else SERVICE / "versions" / name / "code"


def marks(name: str) -> set[str]:
    return {p.name for p in (SERVICE / "versions" / name / "marks").iterdir() if not p.name.startswith(".")}


def version_of(commit: str) -> str | None:
    """The newest version made from the commit."""
    with contextlib.suppress(OSError):
        return max((p.name for p in (SERVICE / "versions").iterdir() if p.name.partition("-")[2] == commit[:12]), default=None)
    return None


def task() -> dict[str, str] | None:
    """The parts of the task's definition; None when there is no task."""
    out = run(["powershell.exe", "-NoProfile", "-Command", f"Export-ScheduledTask -TaskName '{TASK}' -ErrorAction Stop"], good=False)
    if out.returncode:
        if "0x80070002" in out.stderr or "cannot find" in out.stderr.lower():
            return None
        raise RuntimeError(out.stderr[-500:])
    return {part.tag.partition("}")[2]: ET.canonicalize(ET.tostring(part, encoding="unicode"), strip_text=True)
            for part in ET.fromstring(out.stdout.strip()[out.stdout.strip().index("<Task"):])}


def kept_parts(definition: dict[str, str] | None) -> dict[str, str]:
    return {name: value for name, value in (definition or {}).items() if name != "Actions"}


def digest(folder: Path) -> dict[str, str]:
    """{file: hash of its contents}."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


def addon_differs(name: str) -> list[str]:
    """What the game's addon lacks to be the one of this version (or checkout): the files that differ, or its build line."""
    source, there = folder_of(name) / "addon" / "ForeverProtLogger", digest(ADDON)
    differ = [file for file, value in digest(source).items() if not file.endswith(".toc") and there.get(file) != value]
    build = re.search(r"^## X-Build: ([0-9a-f]+)\s*$", text(ADDON / "ForeverProtLogger.toc") or "", re.M)
    # A commit that changed nothing in the addon is not copied, so the line can name an earlier one.
    known = SERVER if SERVER.exists() else ROOT
    if not build or run(["git", "-C", known, "diff", "--quiet", build[1], git(folder_of(name), "rev-parse", "HEAD"), "--",
                         "addon"], good=False).returncode:
        differ.append(f"build line {build and build[1]}")
    return differ


def addon_is(name: str) -> None:
    wait(f"the game holds the addon of {name}", lambda: not addon_differs(name), 180)


def installed() -> dict[str, str]:
    """The addon in the game without the two files that a service and its report write at any time."""
    return {name: value for name, value in digest(ADDON).items() if name not in ("ServiceHealthData.lua", "RunReviewData.lua")}


def tables() -> dict[str, str]:
    return {name: hashlib.sha256((ADDON / name).read_bytes()).hexdigest() for name in TABLES if (ADDON / name).exists()}


def tables_are_whole() -> None:
    here = {name: hashlib.sha256((ROOT / "inputs" / name).read_bytes()).hexdigest() for name in TABLES}
    check("the game's three tables are those of the last build", tables() == here, f"{tables()} and {here}")


def revision(name: str) -> str:
    """The code revision that the watcher of this version writes into state.json."""
    code = "import json, sys; sys.path.insert(0, '.'); from pipeline import fpl_refresh; print(json.dumps(fpl_refresh.code_revision()))"
    return run([PYTHON, "-B", "-c", code], cwd=folder_of(name)).stdout.strip().splitlines()[-1]


def tables_built(name: str, limit: float = 3600) -> None:
    """The watcher of this version has built and installed the tables of the present save, or found them up to date."""
    code = json.loads(revision(name))

    def done() -> bool:
        state = json.loads((WORK / "state.json").read_text(encoding="utf-8"))
        return state["mtime"] == SAVE.stat().st_mtime_ns and state["settings"]["code"] == code and not list(WORK.glob(".build-*"))
    wait(f"the tables of this save are built by {name}", done, limit, 5)
    tables_are_whole()


def recorded() -> dict[str, dict]:
    """{entry of the step cache: what its run read, listed and checked}."""
    return {path.name: json.loads(path.read_text(encoding="utf-8")) for path in (WORK / "step-cache" / "entries").glob("*.json")}


def changed_inputs(before: dict[str, dict]) -> dict[str, set[str]]:
    """{step that ran again: what it read, listed or checked that differs from its run before}."""
    found: dict[str, set[str]] = {}
    for name, entry in recorded().items():
        old, step = before.get(name), name.partition("-")[0]
        if old is None:
            say(f"     {name[:44]} is new")
            found.setdefault(step, set()).add("another command, Python or environment")
        elif old["created"] != entry["created"]:
            for part in ("reads", "listed", "checked"):
                for path in sorted({*old[part], *entry[part]}):
                    if old[part].get(path) != entry[part].get(path):        # None too for a temporary file, which is gone
                        say(f"     {step} {part} {path}: {old[part].get(path)} then {entry[part].get(path)}")
                        found.setdefault(step, set()).add(path)
    return found


def built_again(name: str) -> None:
    """The PC starts again and has forgotten that it built the tables of this save. The build takes its steps from the cache and
    makes the same tables."""
    held, before = tables(), recorded()
    kinds = json.loads((WORK / "enemy-kinds.json").read_text(encoding="utf-8"))
    end_all()
    (WORK / "state.json").unlink()
    log_on()
    began = time.monotonic()
    tables_built(name)
    one_service(versions_run(name))
    said = text(WORK / "last-refresh.md") or ""
    reused = re.findall(r"^- `(\w+\.py)` ok \(reused", said, re.M)
    say(f"     built again after {time.monotonic() - began:.0f} s; from the cache: {', '.join(reused)}")
    changed = changed_inputs(before)
    # Master too writes this file in an order that differs between processes, so the steps that read it run again.
    again = {path for paths in changed.values() for path in paths}
    check("only the file with another order made steps of a second build run again",
          {*reused} | {*changed} >= KEPT_STEPS and all(re.split(r"[\\/]", path)[-1] == "enemy-kinds.json" for path in again),
          f"{changed}\n{said}")
    check("and it holds the same", json.loads((WORK / "enemy-kinds.json").read_text(encoding="utf-8")) == kinds)
    check("and makes the same tables", tables() == held)


def sessions() -> dict[str, int]:
    """{recorded session: its number of pulls}."""
    held = json.loads((WORK / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    return {key: len(entry["rows"]) for key, entry in held.items()}


def histories_hold(earlier: dict[str, int]) -> None:
    now = sessions()
    check("every recorded session is still in the history", all(now.get(key) == n for key, n in earlier.items()), f"{earlier}, now {now}")


class Timeline(threading.Thread):
    """Notes, twice a second, who owns the results, which addon and tables the game holds and whether help is asked for."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.rows: list[tuple[float, dict]] = []
        self.start()

    def run(self) -> None:
        while True:
            build = re.search(r"## X-Build: (\S+)", text(ADDON / "ForeverProtLogger.toc") or "")
            try:
                written = (ADDON / "RotationData.lua").stat().st_mtime_ns
            except OSError:
                written = 0
            now = dict(owner=owner(), addon=build[1][:7] if build else None, tables=written, problem=(WORK / "service-problem.md").exists())
            if not self.rows or self.rows[-1][1] != now:
                self.rows.append((time.monotonic(), now))
                say(f"     now {now}")
            time.sleep(0.5)

    def owned(self, name: str) -> float:
        """The longest time without a break that the version was the owner."""
        spans, since = [0.0], None
        for at, row in [*self.rows, (time.monotonic(), dict(owner=None))]:
            if row["owner"] == name:
                since = since if since is not None else at
            elif since is not None:
                spans.append(at - since)
                since = None
        return max(spans)


# ---- the machine as a PC ----------------------------------------------------------------------------------------------

def prepare(start: str) -> tuple[str, str]:
    """Set the machine up as a PC whose checkout is at `master`, or at master with the change under test `merged`. Returns
    both commits."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        sys.exit("This runs only on a machine that GitHub hosts.")
    for path in (ROOT, GAME.parent, SERVICE.parent):
        if path.exists():
            sys.exit(f"{path} exists: this machine is not fresh.")
    run(["tzutil", "/s", "Eastern Standard Time"])
    for args in (["--global", "user.name", "rehearsal"], ["--global", "user.email", "rehearsal@example.com"],
                 ["--system", "--add", "safe.directory", "*"]):
        run(["git", "config", *args])
    run(["git", "init", "-q", "--bare", SERVER])
    master = git(UNDER, "merge-base", "origin/master", TESTED)
    git(UNDER, "push", "-q", SERVER, f"{master}:refs/heads/master", f"{TESTED}:refs/heads/under-test")
    git(SERVER, "symbolic-ref", "HEAD", "refs/heads/master")
    run(["git", "clone", "-q", SERVER, AUTHOR])
    if start == "merged":
        merged = merge()
    run(["git", "clone", "-q", SERVER, ROOT])
    say(f"checkout at {git(ROOT, 'log', '-1', '--format=%h %s')}")
    set_up(ROOT)
    return master, merged if start == "merged" else ""


def merge() -> str:
    git(AUTHOR, "fetch", "-q", "origin", "under-test")
    git(AUTHOR, "merge", "-q", "--no-ff", "-m", "Merge the change under test", "FETCH_HEAD")
    git(AUTHOR, "push", "-q", "origin", "HEAD:master")
    return git(AUTHOR, "rev-parse", "HEAD")


def set_up(root: Path) -> None:
    """The virtual environment, the game's folder and the PC's own settings and histories."""
    run([sys.executable, "-m", "venv", root / ".venv"])
    run([PYTHON, "-m", "pip", "install", "-q", "--require-hashes", "-r", root / "requirements.lock"], limit=1800)
    fixtures = UNDER / "tests" / "fixtures"
    for folder in (SAVE.parent, GAME / "Logs", ADDON.parent):
        folder.mkdir(parents=True)
    run(["icacls", GAME.parent, "/grant", "*S-1-5-32-545:(OI)(CI)F", "/T", "/Q"])        # users may write, as the game leaves it
    # The recordings are of a made-up character. They become the one in constants.yaml, because master's code reads no other.
    known = (root / "config" / "constants.yaml").read_text(encoding="utf-8")
    own = re.search(r'^character:\n(?:  .*\n)*?  guid: "([^"]+)"', known, re.M)[1]
    log, save = (gzip.decompress((fixtures / "replay" / f"{name}.gz").read_bytes()).replace(MADE_UP.encode(), own.encode())
                 for name in (LOG, SAVE.name))
    save, changed = re.subn(rb'(\["level"\]\s*=\s*)51(,\s*\["mana_m)', rb"\g<1>50\2", save)      # the snapshot's level is the pulls'
    if not changed:
        raise RuntimeError("the save's level was not found")
    (GAME / "Logs" / LOG).write_bytes(log)
    SAVE.write_bytes(save)
    (root / "config" / "local.yaml").write_text("compute:\n  workers: 4\n", encoding="utf-8")
    with lzma.open(fixtures / "benchmark" / "dungeon-history.json.xz", "rt", encoding="utf-8") as source:
        history = json.load(source)
    history = {**history, "guid": own,
               "sessions": {key: {"fingerprint": [], **entry} for key, entry in list(history["sessions"].items())[:4]}}
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "dungeon-history.json").write_text(json.dumps(history), encoding="utf-8")
    for name in TABLES:                 # as on a PC that has built tables before: the copy script lists them in the addon's .toc
        (root / "inputs" / name).write_text("-- Nothing built yet.\n", encoding="utf-8")
    script(root / "tools" / "deploy.ps1")
    say(f"set up; the history holds {sessions()}")


def script(path: Path, *args: str, limit: float = 3000) -> tuple[int, str]:
    """Run a PowerShell script as a person does, and show what it says."""
    began = time.monotonic()
    done = run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path, *args], limit=limit, good=False)
    said = " ".join((done.stdout + done.stderr).split())
    say(f"     {path.name} {' '.join(args)} ended with {done.returncode} after {time.monotonic() - began:.0f} s: {said[-900:]}")
    return done.returncode, said


def installer(*args: str) -> tuple[int, str]:
    return script(INSTALLER, *args)


def old_service(master: str, *args: str, settled: bool = True) -> None:
    """Start the service in the checkout with master's own installer, as both PCs have it. It isn't settled when an update waits
    for it, which it takes before it starts its watcher."""
    path = ROOT / "tools" / "rehearsal-master-installer.ps1"
    path.write_text(run(["git", "-C", ROOT, "show", f"{master}:tools/install-refresh-task.ps1"]).stdout, encoding="utf-8")
    code, _ = script(path, *args)
    path.unlink()
    check("master's installer starts the service in the checkout", code == 0)
    if settled:
        one_service(CHECKOUT_RUNS)


def push(message: str, change: Callable[[], None], undo: str | None = None) -> str:
    """Commit a change on the branch that the PC follows, after undoing an earlier one. Returns the commit."""
    git(AUTHOR, "fetch", "-q", "origin", "master")
    git(AUTHOR, "reset", "-q", "--hard", "origin/master")
    if undo:
        git(AUTHOR, "revert", "--no-edit", undo)
    change()
    git(AUTHOR, "add", "-A")
    git(AUTHOR, "commit", "-q", "-m", message)
    git(AUTHOR, "push", "-q", "origin", "HEAD:master")
    commit = git(AUTHOR, "rev-parse", "HEAD")
    say(f"pushed {commit[:7]}: {message}")
    return commit


def add_text(name: str, new: str, before: str | None = None) -> Callable[[], None]:
    """A change that adds text to a file: at its end, or before the only place where `before` stands."""
    def change() -> None:
        path = AUTHOR / name
        old = path.read_bytes().decode("utf-8")
        end = "\r\n" if "\r\n" in old else "\n"
        wanted, inserted = (before or "").replace("\n", end), new.replace("\n", end)
        if before is None:
            path.write_bytes((old + inserted).encode("utf-8"))
        elif old.count(wanted) == 1:
            path.write_bytes(old.replace(wanted, inserted + wanted).encode("utf-8"))
        else:
            raise RuntimeError(f"{before!r} stands {old.count(wanted)} times in {name}")
    return change


def both(*changes: Callable[[], None]) -> Callable[[], None]:
    def change() -> None:
        for each in changes:
            each()
    return change


def harmless(n: int) -> Callable[[], None]:
    """A change of the addon that does nothing."""
    return add_text("addon/ForeverProtLogger/Events.lua", f"\n-- rehearsal {n}\n")


DIES_AT_START = add_text("pipeline/version_service.py", '''    if (HOME / "rehearsal-live").exists() and "--check" not in sys.argv:
        sys.exit(5)
''', "    ap = argparse.ArgumentParser(")


def once_it_publishes(seconds: int, then: str) -> Callable[[], None]:
    """The watcher does this at the first pass that begins so many seconds after its version began to publish."""
    return add_text("pipeline/fpl_refresh.py", f'''        if (locations.HOME / "rehearsal-live").exists() and locations.publisher():
            began = globals().setdefault("_rehearsal", time.monotonic())
            if time.monotonic() - began >= {seconds}:
                {then}
''', "        if deploy and paired.exists():\n")


def end_all() -> None:
    """What a power cut leaves: no process of the service, and files as they are."""
    with contextlib.suppress(RuntimeError):
        shell(f"Stop-ScheduledTask -TaskName '{TASK}'")
    for _ in range(5):
        left = processes()
        if not left:
            return
        for number in left:
            run(["taskkill", "/PID", number, "/T", "/F"], good=False)
        time.sleep(1)
    raise RuntimeError(f"still there: {processes()}")


def log_on() -> None:
    """The task's trigger is the logon."""
    say("     the PC starts again and the task runs")
    shell(f"Start-ScheduledTask -TaskName '{TASK}'")


def show() -> None:
    for path in (WORK / "service.log", SERVICE / "launcher.log", SERVICE / "start.log", WORK / "last-update.md", WORK / "last-refresh.md",
                 WORK / "watcher.log", WORK / "service-problem.md"):
        lines = (text(path) or "(none)").splitlines()
        print(f"---- {path} (the last {min(len(lines), 45)} of {len(lines)} lines)\n" + "\n".join(line[:400] for line in lines[-45:]), flush=True)


# ---- the groups -------------------------------------------------------------------------------------------------------

def moved(commit: str, earlier: dict[str, int]) -> str:
    """The checks after a version began to publish. Returns the version's name."""
    wait(f"a version made from {commit[:7]} publishes", lambda: owned_by(commit), 180)
    name = owner()
    one_service(versions_run(name))
    addon_is(name)
    tables_are_whole()
    histories_hold(earlier)
    check("the checkout has no local change", git(ROOT, "status", "--porcelain", "--untracked-files=no") == "")
    return name


def move(commit: str, earlier: dict[str, int], title: str = "the move succeeds") -> str:
    code, said = installer()
    check(title, code == 0, said[-900:])
    return moved(commit, earlier)


def go_back(earlier: dict[str, int]) -> None:
    code, said = installer("-Rollback")
    check("the return succeeds", code == 0, said[-900:])
    one_service(CHECKOUT_RUNS)
    check("the checkout owns the results", owner() == "checkout")
    addon_is("checkout")
    histories_hold(earlier)


def proven(name: str) -> None:
    wait(f"{name} counts as installed", lambda: "proven" in marks(name), 1200, 5)
    note = json.loads((WORK / "health-update.json").read_text(encoding="utf-8"))
    check("the game hears that the update is installed", note["ok"] and note["note"].startswith("Installed"), note)


def taken_by_checkout(commit: str, limit: float = 3600) -> None:
    """The checkout's own service has installed the commit."""
    wait("the checkout's service installs it", lambda: f"Updated to {commit[:7]}" in (text(WORK / "service.log") or ""), limit, 5)
    tables_built("checkout")


def followed(commit: str) -> None:
    wait("the checkout follows", lambda: git(ROOT, "rev-parse", "HEAD") == commit, 300, 5)


def settings() -> dict[str, str | None]:
    return {path.name: text(path) for path in (WORK / "installation.json", SERVICE / "settings.json")}


def old_pc() -> tuple[str, dict[str, int], dict[str, str] | None]:
    """A PC at the change under test whose task runs the service in the checkout, with tables. Returns the commit, the recorded
    sessions and the task."""
    master, merged = prepare("merged")
    old_service(master)
    tables_built("checkout")
    return merged, sessions(), task()


def new_pc() -> tuple[str, str, dict[str, int]]:
    """A PC without a task gets its first version, which builds the tables and is proven. Returns the version, its commit and
    the recorded sessions."""
    _, merged = prepare("merged")
    code, said = installer()
    check("the first installation succeeds", code == 0, said[-900:])
    one = owner()
    one_service(versions_run(one))
    tables_built(one)
    earlier = sessions()
    moved(merged, earlier)
    proven(one)
    return one, merged, earlier


def migration() -> None:
    """The way that both PCs go: the old service takes the merged code by itself, then the documented move and an automatic
    update."""
    master, _ = prepare("master")
    merged = merge()
    say(f"merged as {merged[:7]}")
    old_service(master, settled=False)
    taken_by_checkout(merged)
    one_service(CHECKOUT_RUNS)
    earlier, before, held, line = sessions(), task(), tables(), Timeline()

    one = move(merged, earlier)
    now = task()
    check("the task keeps its trigger, settings and account", kept_parts(now) == kept_parts(before), f"{kept_parts(before)}\n{kept_parts(now)}")
    check("the task runs the launcher", "service_launcher.py" in (now or {}).get("Actions", ""))
    tables_built(one)
    check("the move leaves the tables as they were", tables() == held)
    os.utime(SAVE)                              # nothing is reused, because the version has an interpreter of its own
    tables_built(one)
    check("the version's first build makes the tables that the checkout made", tables() == held)
    built_again(one)
    proven(one)

    pushed = time.monotonic()
    second = push("A change of the addon", harmless(1))
    wait("the service installs the update by itself", lambda: owned_by(second), 2400, 1)
    say(f"     it published {time.monotonic() - pushed:.0f} s after the push")
    two = moved(second, earlier)
    check("only the two versions ever published", {r["owner"] for _, r in line.rows} <= {"checkout", one, two}, line.rows)
    proven(two)
    followed(second)


def held_up() -> None:
    """The installer while Windows gives no answer about the task, and during a table build, which it must not cut short."""
    merged, earlier, before = old_pc()
    answers(False)
    code, said = installer()
    answers(True)
    check("without an answer about the task the installer changes nothing", code != 0 and "does not say" in said, said[-600:])
    as_before("no answer", before, earlier)

    run([PYTHON, ROOT / "pipeline" / "version_setup.py", "--home", ROOT, "--base", SERVICE], limit=3600)
    say("     a version is ready, so that the installer comes to the table build at once")
    shutil.rmtree(WORK / "step-cache")          # so that the build is a long one
    os.utime(SAVE)
    wait("a table build runs", lambda: list(WORK.glob(".build-*")), 300)
    code, said = installer()
    check("the installer does not cut a table build short", code != 0 and "not changed" in said, said[-300:])
    as_before("a table build", before, earlier)
    move(merged, earlier)


def back() -> None:
    """The return to the checkout's service, its next update, the move again and the removal."""
    merged, earlier, before = old_pc()
    move(merged, earlier)
    go_back(earlier)
    check("the task is the one from before the move", task() == before, f"{before}\n{task()}")
    third = push("A change of the documentation", add_text("docs/pc-tools.md", "\n<!-- rehearsal -->\n"))
    taken_by_checkout(third)
    one_service(CHECKOUT_RUNS)

    code, said = installer()
    check("the second move succeeds", code == 0, said[-900:])
    wait("the versions reach the newest commit", lambda: owned_by(third), 2400, 5)
    moved(third, earlier)

    kept = tables()
    code, said = installer("-Remove")
    check("the removal succeeds", code == 0 and task() is None, said[-900:])
    one_service({})
    check("the tables stay and no version owns them", tables() == kept and owner() == "checkout")


def installed_cache() -> None:
    """Compare the second build with the first made by the same installed Python."""
    master, _ = prepare("master")
    old_service(master, "-NoUpdate")            # or it takes the merged code by itself
    tables_built("checkout")
    earlier, before = sessions(), set(processes())
    merged = merge()
    git(ROOT, "pull", "-q", "--ff-only")
    check("the service still runs master's code", set(processes()) == before)
    one = move(merged, earlier)
    check("nothing of the old service is left", not before & set(processes()))
    tables_built(one)
    held = tables()
    os.utime(SAVE)
    tables_built(one)
    check("checkout and installed builds agree", tables() == held)
    built_again(one)


def direct() -> None:
    """The checkout is brought to the merged code by hand, and the move ends a service that still runs master's code. Then the
    installer starts a service that did not run, and runs beside one that does."""
    master, _ = prepare("master")
    old_service(master, "-NoUpdate")            # or it takes the merged code by itself
    tables_built("checkout")
    earlier, before = sessions(), set(processes())
    merged = merge()
    git(ROOT, "pull", "-q", "--ff-only")
    check("the service still runs master's code", set(processes()) == before)
    one = move(merged, earlier)
    check("nothing of the old service is left", not before & set(processes()))
    tables_built(one)
    built_again(one)
    end_all()
    two = move(merged, earlier, "the installer starts a service that did not run")
    check("the installer tested a new version", one != two)
    three = move(merged, earlier, "the installer can run again beside a running service")
    check("the running version was replaced", three != two)
    proven(three)


def launcher() -> None:
    """An update that changes the launcher, which only the installer replaces."""
    _, _, earlier = new_pc()
    held = (task() or {})["Actions"]
    changed = push("A change of the launcher", add_text("pipeline/service_launcher.py", "\n# rehearsal\n"))
    wait("the change is installed", lambda: owned_by(changed), 2400, 5)
    proven(owner())
    followed(changed)
    check("the task still runs the launcher from before", (task() or {})["Actions"] == held)
    move(changed, earlier, "the installer replaces the launcher")
    check("the task runs the new launcher", (task() or {})["Actions"] != held)
    tables_built(owner())


def beside() -> None:
    """The whole test suite beside the running installation, which it must leave alone."""
    new_pc()

    def state() -> tuple:
        name = owner()
        return (name, settings(), installed(), sessions(), task(), {p.name: marks(p.name) for p in (SERVICE / "versions").iterdir()})
    before = state()
    done = run([PYTHON, ".github/windows_tests.py"], cwd=UNDER, limit=9000, good=False)
    said = (done.stdout + done.stderr).strip().splitlines()
    check("the whole test suite passes beside the installation", done.returncode == 0, "\n".join(said[-60:]))
    say("     " + " / ".join(line for line in said if re.match(r"Ran \d+ tests|OK|FAILED", line)))
    check("the tests left the installation alone", state() == before)
    one_service(versions_run(owner()))


def rejected() -> None:
    """An update whose tests fail, then a good one."""
    one, _, earlier, line = to_break()
    bad = push("A commit that fails its tests", both(harmless(2), failing_test))
    wait("the commit is rejected", lambda: "rejected" in marks(version_of(bad) or "none"), 2400, 5)
    unchanged(one, bad, line, earlier)
    recovers(bad, earlier)


def dies() -> None:
    """An update whose service ends at its start, then a good one."""
    one, _, earlier, line = to_break()
    bad = push("A commit whose service ends at its start", both(harmless(3), DIES_AT_START))
    wait("it is started three times", lambda: "start-3" in marks(version_of(bad) or "none"), 2400, 2)
    unchanged(one, bad, line, earlier)
    recovers(bad, earlier)


def fails_later(n: int, title: str, fault: Callable[[], None]) -> None:
    one, _, earlier, line = to_break()
    bad = push(title, both(harmless(n), fault))
    wait("it publishes", lambda: owned_by(bad), 2400, 1)
    returns(one, owner(), line, earlier)
    recovers(bad, earlier)


def ends_early() -> None:
    """An update whose watcher ends soon after it began to publish, then a good one."""
    fails_later(4, "A commit whose watcher ends 10 s after it publishes", once_it_publishes(10, "os._exit(7)"))


def hangs() -> None:
    """An update whose watcher hangs soon after it began to publish, then a good one."""
    fails_later(5, "A commit whose watcher hangs 10 s after it publishes", once_it_publishes(10, "time.sleep(1e6)"))


def ends_late() -> None:
    """An update whose watcher ends just before the version would count as installed, then a good one."""
    fails_later(6, "A commit whose watcher ends 9 min after it publishes", once_it_publishes(540, "os._exit(7)"))


def tables_change() -> None:
    """An update that changes the code of the tables."""
    _, _, earlier = new_pc()
    good = push("A commit that changes the table code", both(harmless(7), add_text("pipeline/rotation_report.py", "\n# rehearsal\n")))
    pushed = time.monotonic()
    wait("the commit is installed", lambda: owned_by(good), 3600, 1)
    last = moved(good, earlier)
    tables_built(last)
    say(f"     its tables were there {time.monotonic() - pushed:.0f} s after the push")
    proven(last)
    followed(good)


def to_break() -> tuple[str, str, dict[str, int], Timeline]:
    """A PC with a proven version, on which the faulty commits fail."""
    one, merged, earlier = new_pc()
    LIVE.write_text("")
    return one, merged, earlier, Timeline()


def recovers(bad: str, earlier: dict[str, int]) -> None:
    good = push("The good commit after it", harmless(9), bad)
    wait("the next good commit is installed", lambda: owned_by(good), 3600, 2)
    moved(good, earlier)


def failing_test() -> None:
    path = AUTHOR / "tests" / "test_table_format.py"
    said = path.read_text(encoding="utf-8")
    test = "\n\nclass Rehearsal(unittest.TestCase):\n    def test_rehearsal(self):\n        self.fail('rehearsal')\n"
    path.write_text(said.replace("import unittest\n", "import unittest\n" + test, 1), encoding="utf-8")


def unchanged(one: str, bad: str, line: Timeline, earlier: dict[str, int]) -> None:
    """A commit that never got to publish changed nothing."""
    name = version_of(bad) or "none"
    wait("the version before goes on", lambda: running() == versions_run(one), 600)
    one_service(versions_run(one))
    check(f"{name} never published", line.owned(name) == 0 and owner() == one, line.rows)
    addon_is(one)
    tables_are_whole()
    histories_hold(earlier)


def returns(one: str, name: str, line: Timeline, earlier: dict[str, int]) -> None:
    """The version before runs again after a version that had published."""
    wait("the version before returns", lambda: owner() == one, 1800, 1)
    say(f"     {name} published for {line.owned(name):.0f} s")
    one_service(versions_run(one))
    addon_is(one)
    tables_built(one)
    histories_hold(earlier)
    check(f"{name} rests", "resting" in marks(name), marks(name))


def answers(on: bool) -> None:
    """Windows' management service answers the scheduler's commands."""
    shell("Set-Service winmgmt -StartupType Automatic; Start-Service winmgmt" if on else
          "Set-Service winmgmt -StartupType Disabled; Stop-Service winmgmt -Force")


def changed_installer(name: str, *changes: tuple[str, str]) -> Path:
    """A copy of the installer that does something more at a certain place."""
    said = INSTALLER.read_text(encoding="utf-8")
    for old, new in changes:
        if said.count(old) != 1:
            raise RuntimeError(f"{old!r} stands {said.count(old)} times in the installer")
        said = said.replace(old, new)
    path = INSTALLER.with_name(f"rehearsal-{name}.ps1")
    path.write_text(said, encoding="utf-8")
    return path


RULE = "$PSDefaultParameterValues = @{ '*-ScheduledTask*:ErrorAction' = 'Stop' }\n"
# The module's commands are functions too. It is loaded first, because loading it later would replace these.
REFUSED = RULE + "Import-Module ScheduledTasks\n" + "".join(
    f"function {verb}-ScheduledTask {{ [CmdletBinding()] param($TaskName, $Action, $Xml, $Trigger, $Settings, $Description, "
    "[switch]$Force, [switch]$Confirm) Write-Error 'Access is denied.' -Category PermissionDenied }\n"
    for verb in ("Set", "Register", "Unregister"))


def refused(*args: str) -> tuple[int, str]:
    """The installer on a PC where every change of a task's definition is refused, as Windows refuses it. A task can be
    asked about, started and stopped. The user of this machine is an administrator, whom Windows refuses nothing."""
    path = changed_installer("refused", (RULE, REFUSED))
    try:
        return script(path, *args)
    finally:
        path.unlink()


def as_before(title: str, before: dict[str, str] | None, earlier: dict[str, int]) -> None:
    """The checkout's service goes on as it did before a move that failed."""
    one_service(CHECKOUT_RUNS)
    check(f"{title}: the task and the owner are as they were", task() == before and owner() == "checkout", f"{before}\n{task()}")
    histories_hold(earlier)
    tables_built("checkout")


def unwilling() -> None:
    """A move to a version that does not start, then one to a good version."""
    _, earlier, before = old_pc()
    bad = push("A commit whose service ends at its start", both(harmless(1), DIES_AT_START))
    LIVE.write_text("")
    taken_by_checkout(bad)
    files = settings()
    code, said = installer("-WaitSeconds", "200")
    check("a version that does not start is noticed", code != 0 and "is running again" in said, said[-900:])
    as_before("a version that does not start", before, earlier)
    check("the settings and the record are as they were", settings() == files, f"{files}\n{settings()}")
    check("nobody asks for help while the checkout's service runs", not (WORK / "service-problem.md").exists())
    good = push("The good commit after it", harmless(2), bad)
    taken_by_checkout(good)
    move(good, earlier, "the move with the good commit succeeds")


def denied() -> None:
    """Windows refuses the change of the task, or stops answering during it. The checkout's service runs afterwards."""
    merged, earlier, before = old_pc()
    files = settings()
    code, said = refused()
    check("a refused change of the task is noticed", code != 0 and "denied" in said and "is running" in said, said[-900:])
    as_before("refused change", before, earlier)
    check("the settings and the record are as they were", settings() == files, f"{files}\n{settings()}")

    path = changed_installer("no-answer", ("try {\n    & $change | Out-Null\n", "Set-Service winmgmt -StartupType Disabled; "
                                           "Stop-Service winmgmt -Force\ntry {\n    & $change | Out-Null\n"))
    code, said = script(path)
    answers(True)
    path.unlink()
    check("an answer that stops during the change is noticed", code != 0 and "NO SERVICE RUNS NOW" in said, said[-900:])
    log_on()
    as_before("no answer during the change", before, earlier)
    move(merged, earlier, "the move then succeeds")


def denied_return() -> None:
    """Windows refuses the return or the removal, or doesn't answer. The installed version goes on."""
    merged, earlier, _ = old_pc()
    one = move(merged, earlier)
    tables_built(one)
    here = task()
    code, said = refused("-Rollback")
    check("a refused return is noticed", code != 0 and "denied" in said and "is running" in said, said[-900:])
    one_service(versions_run(one))
    check("the version goes on publishing", owner() == one and task() == here, f"{owner()}\n{here}\n{task()}")
    answers(False)
    code, said = installer("-Rollback")
    answers(True)
    check("a return without an answer changes nothing", code != 0 and "does not say" in said, said[-600:])
    moved(merged, earlier)
    code, said = refused("-Remove")
    check("a refused removal is noticed", code != 0 and "denied" in said and "is running" in said, said[-900:])
    one_service(versions_run(one))
    moved(merged, earlier)
    go_back(earlier)


END = "Stop-Process -Id $PID -Force\n"


def before_line(line: str) -> tuple[str, str]:
    return line, line[:len(line) - len(line.lstrip())] + END + line


def after_line(line: str) -> tuple[str, str]:
    return line, line + line[:len(line) - len(line.lstrip())] + END


START = "    Start-ScheduledTask -TaskName $Name\n    $asked = $from\n"
REGISTER = "    $null = Register-ScheduledTask -TaskName $Name -Xml $xml -Force\n"
REMOVE = "        if (Get-Task) { Unregister-ScheduledTask -TaskName $Name -Confirm:$false }\n"
PLANNED = "    foreach ($path in $planned.Keys) { Set-File $path ([IO.File]::ReadAllBytes($planned[$path])) }\n"
CHANGE = "    & $change | Out-Null\n"
MOVE_ENDS = (("after the old service has ended", before_line(CHANGE)),
             ("between the two new files", (PLANNED, PLANNED.replace(" }\n", f"; {END.strip()} }}\n"))),
             ("after the new files", after_line("        Use-Planned\n")),
             ("after the task's change", after_line(CHANGE)),
             ("just after the new service's start", after_line(START)),
             ("while the new service comes up", (START, START + "    Start-Sleep -Seconds 20\n    " + END)))
RETURN_ENDS = (("before the task's change", before_line(REGISTER)), ("after the task's change", after_line(REGISTER)),
               ("before the old service's start", after_line(CHANGE)))
REMOVE_ENDS = (("before the task goes", before_line(REMOVE)), ("after the task has gone", after_line(REMOVE)))


def cut(merged: str, earlier: dict[str, int], kind: str, title: str, change: tuple[str, str], *args: str) -> None:
    """The installer ends between two of its steps and the PC goes off. After the next logon one service runs."""
    say(f"---- the {kind} ends {title}")
    path = changed_installer("cut", change)
    code, said = script(path, *args)
    path.unlink()
    check("the installer was ended there", code != 0 and not re.search("Started '|Put back|Removed", said), said[-300:])
    end_all()
    if task() is None:
        check("only a removal leaves no task, and nothing runs", kind == "removal" and running() == {}, running())
        return
    log_on()
    if "service_launcher.py" in (task() or {})["Actions"]:
        wait("a version publishes", lambda: owned_by(merged), 600)
        one_service(versions_run(owner()))
    else:
        one_service(CHECKOUT_RUNS)
        check("the checkout owns the results", owner() == "checkout")
    histories_hold(earlier)
    tables_built(owner())


def cut_moves(ends: tuple) -> None:
    merged, earlier, _ = old_pc()
    for title, change in ends:
        cut(merged, earlier, "move", title, change)
        move(merged, earlier, "the same command then finishes the move")
        go_back(earlier)


def cut_move_1() -> None:
    """The first half of the places where a move can be cut short. The same command then finishes it."""
    cut_moves(MOVE_ENDS[:3])


def cut_move_2() -> None:
    """The second half of the places where a move can be cut short. The same command then finishes it."""
    cut_moves(MOVE_ENDS[3:])


def cut_back() -> None:
    """A return and a removal are cut short. The same command then finishes them."""
    merged, earlier, _ = old_pc()
    for title, change in RETURN_ENDS:
        move(merged, earlier)
        cut(merged, earlier, "return", title, change, "-Rollback")
        go_back(earlier)
    for title, change in REMOVE_ENDS:
        move(merged, earlier)
        cut(merged, earlier, "removal", title, change, "-Remove")
        code, said = installer("-Remove")
        check("the same command then finishes the removal", code == 0 and task() is None and running() == {}, said[-900:])
    move(merged, earlier, "an installation after the removal succeeds")
    tables_built(owner())


LOSE = """import json, sys
sys.path.insert(0, ".")
from pipeline import history_files, locations
path = locations.WORK / "dungeon-history.json"
data = history_files.load(path)
for key in list(data["sessions"])[:2]:
    del data["sessions"][key]
history_files.write_json(path, data, json.dumps(data))
"""


def documented(copy: str = "") -> str:
    """The commands in docs/tools/refresh.md that list the kept copies, or add this one."""
    page = (ROOT / "docs" / "tools" / "refresh.md").read_text(encoding="utf-8")
    block = re.search(r"```powershell\n(\$service = .*?)```", page, re.S)
    *setup, listing, adding = block[1].strip().splitlines() if block else []
    return "\n".join([*setup, adding.replace("--add COPY", f"--add {copy}") if copy else listing])


def broken(name: str) -> None:
    """The version's service file is damaged, and its service ends."""
    path = folder_of(name) / "pipeline" / "version_service.py"
    path.chmod(0o666)
    path.write_text("this is not (python", encoding="utf-8")
    for number, (_, kind, _) in processes().items():
        if kind == "version_service.py":
            run(["taskkill", "/PID", number, "/T", "/F"], good=False)


def recovery() -> None:
    """The documented recovery of sessions from a kept copy, and processes that end by themselves."""
    one, _, full = new_pc()
    env = SERVICE / "env" / (text(SERVICE / "versions" / one / "marks" / "ready") or "") / "Scripts" / "python.exe"
    run([env, "-B", "-c", LOSE], cwd=folder_of(one))
    fewer = sessions()
    check("a script replaced the history with one that lacks two sessions", len(fewer) == len(full) - 2, fewer)
    said = shell(documented())
    print(said, flush=True)
    copy = re.search(r"^\s+(\S+dungeon-history\.json): 2 entries to add$", said, re.M)
    check("the list names a copy with the two sessions, and changes nothing", copy and sessions() == fewer)

    def added() -> bool:
        out = run(["powershell.exe", "-NoProfile", "-Command", documented(copy[1] if copy else "none")], good=False)
        say(f"     {out.stdout.strip()} {out.stderr.strip()}")
        return "added 2 entries" in out.stdout
    wait("the copy's sessions are added", added, 120, 5)            # refused for the seconds in which the watcher holds the lock
    check("the history holds every session again", sessions() == full, sessions())
    held = tables()
    os.utime(SAVE)                              # the added sessions stand last in the file, so its steps run again
    tables_built(one)
    check("a build with the history that was put together again makes the same tables", tables() == held)
    histories_hold(full)
    kept = list((WORK / "history-kept" / "dungeon-history.json").iterdir())
    check("both earlier states of the history are kept", len(kept) == 2, kept)

    for kind in ("watcher", "version", "launcher"):
        gone = {number for number, (_, script_name, _) in processes().items()
                if script_name == {"watcher": "fpl_refresh.py", "version": "version_service.py", "launcher": "service_launcher.py"}[kind]}
        for number in gone:
            run(["taskkill", "/PID", number, "/F"])                 # this process alone
        say(f"     ended the {kind} {gone}")
        if kind == "launcher":
            # Windows starts no program again that has ended. What the launcher had started goes on without it, until the
            # version that a new launcher starts ends it.
            one_service({what: n for what, n in versions_run(one).items() if what != "launcher"})
            check("the version left over publishes", owner() == one)
            log_on()
        wait(f"another {kind} runs", lambda: running() == versions_run(one) and not gone & set(processes()), 240, 5)
        one_service(versions_run(one))
        check("the same version publishes", owner() == one)


def help_wanted() -> None:
    """The documented repair when no version runs, and when the settings are damaged."""
    one, merged, full = new_pc()
    kept_tables, kept_addon = tables(), installed()
    broken(one)
    wait("the PC asks for help", lambda: (WORK / "service-problem.md").exists(), 900, 5)
    print(text(WORK / "service-problem.md"), flush=True)
    check("the addon and the tables stay as they were", tables() == kept_tables and installed() == kept_addon)
    check("nothing of the checkout's service was started", not {"checkout's service", "checkout's supervisor", "watcher"} & set(running()), running())
    two = move(merged, full, "the documented repair succeeds")
    check("it made a new version", two != one)
    wait("the message is gone", lambda: not (WORK / "service-problem.md").exists(), 60)
    tables_built(two)

    (SERVICE / "settings.json").write_text("{", encoding="utf-8")
    end_all()
    log_on()
    wait("the launcher can't read its settings", lambda: "The launcher tries again" in (text(SERVICE / "launcher.log") or ""), 120)
    one_service({"launcher": 1})
    check("the installer repairs the settings", move(merged, full) != two)
    record = WORK / "installation.json"
    whole = record.read_bytes()
    record.write_text("", encoding="utf-8")
    end_all()

    def given_up() -> int:
        return (text(SERVICE / "launcher.log") or "").count("No installed version works")
    before = given_up()
    log_on()
    wait("no version runs with a damaged record", lambda: given_up() > before, 900, 5)
    move(merged, full, "the installer repairs the record")
    check("the record is the one of before", record.read_bytes() == whole, text(record))


def github() -> None:
    """The real repository and its real checks: a commit whose checks failed is refused, and the one under test is taken."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or ROOT.exists():
        sys.exit("This runs only on a fresh machine that GitHub hosts.")
    branch, failed = (HERE / "commit.txt").read_text(encoding="utf-8").split()[1:3]
    run(["tzutil", "/s", "Eastern Standard Time"])
    run(["git", "config", "--system", "--add", "safe.directory", "*"])
    run(["git", "clone", "-q", "-b", branch, f"https://github.com/{os.environ['GITHUB_REPOSITORY']}", ROOT])
    git(ROOT, "reset", "-q", "--hard", TESTED)
    set_up(ROOT)
    git(ROOT, "reset", "-q", "--hard", failed)
    setup = [PYTHON, UNDER / "pipeline" / "version_setup.py", "--home", ROOT, "--base", SERVICE]
    for title, args in (("a commit whose checks failed is not taken", []), ("nor may the checkout's service run on it", ["--may-return"])):
        out = run([*setup, *args], good=False)
        check(title, out.returncode != 0 and "can't be used" in out.stderr, out.stderr[-500:])
        say(f"     {out.stderr.strip()[:300]}")
    git(ROOT, "reset", "-q", "--hard", TESTED)
    out = run([*setup, "--may-return"], good=False)
    check("the commit under test passed its checks", out.returncode == 0, out.stderr[-500:])
    if os.environ.get("CHECK_FAILED_GATE_ONLY") == "1":
        return
    code, said = installer()
    check("its installation succeeds", code == 0, said[-900:])
    one_service(versions_run(owner()))
    check("the version is of that commit", owned_by(TESTED))


def registered_owner() -> None:
    """The exact installer action and the Windows scheduler decide a return, independent of dates."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or ROOT.exists():
        raise RuntimeError("Only on a new disposable Windows host")
    sys.path.insert(0, str(UNDER))
    from pipeline import service_launcher as launcher
    from unittest import mock
    base = (UNDER / "installer test").resolve()
    work = base / "inputs" / "auto"
    work.mkdir(parents=True)
    (base / "versions").mkdir()
    (base / "settings.json").write_text(json.dumps({"home": str(base)}))
    name = "FPL test ownership"
    installer_file = UNDER / "tools/install-refresh-task.ps1"
    lines = installer_file.read_text().splitlines()
    i = next(i for i, line in enumerate(lines) if "$action = New-ScheduledTaskAction" in line)
    action = "\n".join(lines[i:i+2])
    def change(mode):
        make = action if mode == "match" else "$action = New-ScheduledTaskAction -Execute $ready.python -Argument '-V'"
        command = f"""
$ErrorActionPreference='Stop'
$Name='{name}'
$ready=@{{base='{base}';python='{sys.executable}';launcher='{Path(launcher.__file__).resolve()}'}}
$ServiceDir='{base.as_posix()}/.'
{make}
Register-ScheduledTask -TaskName $Name -Action $action -Force | Out-Null
"""
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", command], check=True)
    def trial(mode, offset):
        stopped = work / "versions-stopped"
        owner = work / "publisher"
        stopped.write_text("test")
        owner.write_text("old")
        os.utime(stopped, (time.time() + offset,) * 2)
        with mock.patch.object(sys, "argv", ["x", str(base), name]), mock.patch.object(launcher.Launcher, "once", side_effect=SystemExit) as once, mock.patch.object(time, "sleep", side_effect=RuntimeError("unexpected retry")):
            with contextlib.suppress(SystemExit):
                launcher.main()
        active = mode == "match"
        check(f"{mode}, offset {offset}", (once.called, stopped.exists(), owner.exists()) == (active, not active, not active))
    trial("absent", -25)
    for mode in ("match", "rollback"):
        change(mode)
        for offset in (-18000, -25, 0, 18000):
            trial(mode, offset)


def checkout_cases() -> None:
    """The checkout regression cases against the repaired service, only on a disposable host."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or ROOT.exists():
        raise RuntimeError("Only on a new disposable Windows host")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--require-hashes", "-r", "requirements.lock"], cwd=UNDER, check=True)
    for test in ("test_fpl_service.Update.test_an_update_that_cannot_move_back_holds_builds_until_it_can",
                 "test_fpl_service.Update.test_an_update_outside_the_table_code_goes_in_beside_the_build",
                 "test_fpl_service.ServiceLoop.test_updates_off_starts_the_watcher_without_checking_git",
                 "test_service_processes.Processes.test_a_leftover_checkout_child_and_an_unrelated_python"):
        case = subprocess.run([sys.executable, "-m", "unittest", "tests." + test], cwd=UNDER, capture_output=True, text=True)
        print(case.stderr[-480:], flush=True)
        check(test, case.returncode == 0 and "skipped" not in case.stderr)


def first_task():
    """Move a live checkout, refuse a repeat, restore the task and refuse to overwrite the retained version."""
    merged, earlier, before = old_pc()
    held = tables()
    one = move(merged, earlier)
    current = task()
    check("task settings preserved", kept_parts(current) == kept_parts(before))
    check("tables preserved", tables() == held)
    code, said = installer()
    check("launcher refuses second install", code != 0 and "first installation" in said, said[-600:])
    check("task unchanged", current == task())
    one_service(versions_run(one))
    go_back(earlier)
    check("old task restored", task() == before)
    code, said = installer()
    check("old folder refuses second install", code != 0 and "first installation" in said, said[-600:])
    check("rollback unchanged", task() == before)
    one_service(CHECKOUT_RUNS)


def task_refusal():
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or ROOT.exists():
        raise RuntimeError("Requires a fresh hosted runner")
    run([sys.executable, "-m", "pip", "install", "-q", "--require-hashes", "-r", "requirements.lock"], cwd=UNDER)
    suite = "tests.test_refresh_task.InstallRefreshTask."
    run_tests = [suite + name for name in ("test_the_move_changes_only_the_action_and_rolls_back",
                 "test_an_existing_launcher_is_left_alone_even_if_its_settings_are_missing",
                 "test_an_existing_launcher_with_damaged_settings_is_not_replaced")]
    subprocess.run([sys.executable, "-m", "unittest", "-v", *run_tests], cwd=UNDER, check=True)


def setup_repair():
    """Check setup and repeated repair without registering a task."""
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or ROOT.exists() or SERVICE.exists():
        raise RuntimeError("Requires a fresh hosted runner")
    run([sys.executable, "-m", "pip", "install", "-q", "--require-hashes", "-r", "requirements.lock"], cwd=UNDER)
    trial = Path("C:/setup-trial")
    trial.mkdir()
    base, home, remote = trial / "service", trial / "home", trial / "server.git"
    run(["git", "init", "--bare", "-b", "main", remote])
    git(UNDER, "push", remote, f"{TESTED}:refs/heads/main")
    run(["git", "clone", "-q", remote, home])
    local = home / "config/local.yaml"
    local.write_text(json.dumps({"paths": {"forever_root": str(trial / "game")}}), encoding="utf-8")
    record = home / "inputs/auto/installation.json"
    settings = base / "settings.json"

    def setup():
        result = run([sys.executable, home / "pipeline/version_setup.py", "--home", home, "--base", base,
                      "--within", trial, "--no-update"], cwd=home, limit=2400)
        say(result.stdout[-550:])
        info = json.loads(result.stdout.splitlines()[-1])
        assert all(info[k] for k in ("python", "launcher", "version"))
        launcher = Path(info["launcher"])
        for name in names:
            staged = launcher.with_name(name).read_bytes()
            tested = (base / "versions" / info["version"] / "code" / "pipeline" / name).read_bytes()
            check(name + " matches tested clone only", staged == tested and staged != (home / "pipeline" / name).read_bytes())
        run([sys.executable, "-E", "-s", launcher, "--help"], cwd=base, limit=30)
        return info["version"]

    names = ("service_launcher.py", "version_marks.py", "_paths.py")
    for name in names:
        with (home / "pipeline" / name).open("a", encoding="utf-8") as out:
            out.write("\n# checkout-only change\n")
            if name == "service_launcher.py":
                out.write("unfinished edit (\n")
    first = setup()
    before = sorted(base.rglob("*"))
    refused = run([sys.executable, home / "pipeline/version_setup.py", "--home", home, "--base", base,
                   "--within", trial], cwd=home, good=False)
    check("repeat refused", refused.returncode != 0 and "first installation" in refused.stderr)
    check("no repeated version", before == sorted(base.rglob("*")) and (base / "versions" / first).is_dir())
    check("no live installation", not ROOT.exists() and not SERVICE.exists() and not shell(
        "Get-ScheduledTask -TaskName 'ForeverProtLogger refresh' -ErrorAction SilentlyContinue", good=False).strip())


def installation_modes():
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or ROOT.exists():
        raise RuntimeError("Requires a fresh hosted runner")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--require-hashes", "-r", "requirements.lock"], cwd=UNDER, check=True)
    subprocess.run([sys.executable, "-m", "unittest", "-v", "tests.test_version_service.InitialSetup",
                    "tests.test_version_service.Checkout.test_setup_refuses_a_checkout_behind_the_fetched_branch"],
                   cwd=UNDER, check=True)
    result = subprocess.run([sys.executable, "-m", "unittest", "-v", "tests.test_versions.InstallationTests"],
                            cwd=UNDER, capture_output=True, text=True, timeout=1300)
    print(result.stderr[-1500:])
    check("both checkout and installed modes", result.returncode == 0 and "skipped" not in result.stderr and "Ran 1 test" in result.stderr)


def checkout_negative():
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or ROOT.exists():
        raise RuntimeError("Requires a new hosted runner")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--require-hashes", "-r", "requirements.lock"], cwd=UNDER, check=True)
    service = UNDER / "pipeline/pc_service.py"
    line = '        child_process.end_previous_service(WORK, ROOT / "pipeline" / "fpl_service.py")'
    assert line in service.read_text(encoding="utf8")
    service.write_text(service.read_text(encoding="utf8").replace(line, ""), encoding="utf8")
    def failed(case, expected):
        result = subprocess.run([sys.executable, "-B", "-m", "unittest", "tests." + case], cwd=UNDER, capture_output=True, text=True)
        print(result.stderr[-1100:], flush=True)
        check(case, result.returncode == 1 and expected in result.stderr and
              (("subprocess.TimeoutExpired:" in result.stderr and "--child" in result.stderr) if expected == "child"
               else "AssertionError: True is not false" in result.stderr))
    failed("test_service_processes.Processes.test_a_leftover_checkout_child_and_an_unrelated_python", "child")
    for name in ["pipeline/pc_service.py", "pipeline/checkout_lock.py"]:
        (UNDER / name).write_bytes(subprocess.check_output(["git", "show", "72c71b6c:" + name], cwd=UNDER))
    failed("test_fpl_service.Update.test_an_update_outside_the_table_code_goes_in_beside_the_build", "builds_held")


def installer_recovery() -> None:
    """Check the old and current migration guards with the paired Windows tests."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or ROOT.exists():
        raise RuntimeError("Only on a new disposable Windows host")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--require-hashes", "-r", "requirements.lock"], cwd=UNDER, check=True)
    path = UNDER / "tools/install-refresh-task.ps1"
    original = path.read_bytes()
    guard = "tests.test_refresh_task.InstallRefreshTask.test_nothing_changes_when_the_move_cannot_begin"
    move = "tests.test_refresh_task.InstallRefreshTask.test_the_move_changes_only_the_action_and_rolls_back"
    subprocess.run([sys.executable, "-m", "unittest", guard, move, "tests.test_version_service.Repair",
                    "tests.test_version_service.Checkout.test_the_repair_of_damaged_settings_can_test_its_version",
                    "tests.test_version_service.Checkout.test_a_setup_that_fails_leaves_the_settings_and_the_record_alone"],
                   cwd=UNDER, check=True)


def checkout_switch(*args):
    master, _ = prepare("master")
    old_service(master, *args)
    previous = set(processes())
    git(ROOT, "fetch", "-q", "origin", "under-test")
    git(ROOT, "merge", "--ff-only", "FETCH_HEAD")
    shell(f"Stop-ScheduledTask -TaskName '{TASK}'")
    time.sleep(3)
    log_on()
    wait("old checkout processes gone", lambda: not previous.intersection(processes()), 150)
    one_service(CHECKOUT_RUNS)


def checkout_off():
    checkout_switch("-NoUpdate")


def checkout_build():
    master, _ = prepare("merged")
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    (WORK / "service.pid").write_text(str(unrelated.pid))
    old_service(master, "-NoUpdate")
    check("unrelated Python survived", unrelated.poll() is None)
    unrelated.terminate()
    unrelated.wait(timeout=10)

    def build_ids():
        out = shell("ConvertTo-Json -Compress @(Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Select-Object ProcessId,CommandLine)")
        return {r["ProcessId"] for r in json.loads(out) if any(name in (r["CommandLine"] or "") for name in KEPT_STEPS)}

    for crash in (False, True):
        wait("a build is running", build_ids, 180)
        active = build_ids()
        previous = set(processes())
        pid = int((WORK / "service.pid").read_text())
        if crash:
            check("service PID is the scheduled service", pid > 1 and "--child" in shell(
                f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"))
            if failures:
                return
            run(["taskkill", "/PID", pid, "/F"])
        else:
            shell(f"Stop-ScheduledTask -TaskName '{TASK}'")
            time.sleep(2)
            log_on()
        wait("build processes ended", lambda: active.isdisjoint(build_ids()), 60)
        wait("the service restarted", lambda: int((WORK / "service.pid").read_text()) != pid, 170)
        one_service(CHECKOUT_RUNS)
        check("only supervisor can remain", len(previous.intersection(processes())) <= int(crash))


def checkout_cycle():
    master, _ = prepare("master")
    git(UNDER, "push", "-q", SERVER, f"{TESTED}:refs/heads/master")
    old_service(master, settled=False)
    def installed(commit):
        wait("service accepted " + commit[:8], lambda: f"Updated to {commit[:7]}" in (text(WORK / "service.log") or ""), 1400, 6)
    installed(TESTED)
    one_service(CHECKOUT_RUNS)
    check("one restart", (text(WORK / "service.log") or "").count("Restarting:") == 1)
    installed(push("Ordinary documentation update", add_text("README.md", "\n")))
    one_service(CHECKOUT_RUNS)


SCENARIOS = (first_task, task_refusal, installed_cache, setup_repair, installation_modes, checkout_negative, checkout_switch, checkout_off, checkout_build, checkout_cycle, installer_recovery, checkout_cases, registered_owner, migration, held_up, back, direct, launcher, beside, rejected, dies, ends_early, hangs, ends_late, tables_change, unwilling,
             denied, denied_return, cut_move_1, cut_move_2, cut_back, recovery, help_wanted, github)


def main() -> None:
    group = {f.__name__: f for f in SCENARIOS}[sys.argv[1]]
    say(f"{group.__name__}: {' '.join((group.__doc__ or '').split())} Under test: {TESTED[:12]}")
    try:
        group()
    except Exception:
        failures.append("the group did not reach its end")
        traceback.print_exc()
    show()
    say(f"{group.__name__}: {'FAILED: ' + '; '.join(failures) if failures else 'every check passed'}")
    sys.stdout.flush()
    os._exit(bool(failures))


if __name__ == "__main__":
    main()
