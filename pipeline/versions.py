"""Install a commit as a separate version beside the running one.

A version is a clone in its own folder with a Python environment that no later version changes. Nothing here writes to
the data, the game or another version: the installation tests run on copies of the few recordings they read, and the
version gets the location of the real data only after they pass. version_marks.py describes the folders and marks.

An installation that is interrupted leaves a folder without a ready mark. It is never used or repaired; the next attempt
takes a new number, and clean() deletes it."""
from collections.abc import Callable, Iterator
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple

from pipeline import child_process, destinations, game_paths, locations
from pipeline.generated import replace, write_atomic
from pipeline.version_marks import AHEAD_S, marked, number, only_one, put_mark, versions

Run = subprocess.CompletedProcess[str]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SETTINGS = "settings.json"
LOCK = "requirements.lock"
COMPLETE = "complete.json"
GIT_LIMIT_S = 300
PIP_LIMIT_S = 900
TEST_LIMIT_S = 900
TIMED_OUT = 124
NOT_STARTED = 127           # call()'s exit code for a command that the system could not start
RETRY_S = 300               # after a failure outside the commit; every third one waits RETRY_LATER_S. Both a judgement
RETRY_LATER_S = 4 * 3600
# The recordings that tests read when they are there (tests/local_data.py, test_rotation_report.py, test_pull_sim.py).
TEST_DATA = ("sv-pinned/ForeverProtLogger.lua", "sv-backup/ForeverProtLogger*.lua",
             "fpl_rotation_level48_zulfarrak.json", "fpl_inputs_zulfarrak_2026-12-09.json")
TEST_LOG = "WoWCombatLog-120826_223605.txt"     # the fights of the pinned save, for tests/test_score_pipeline.py


class Settings(NamedTuple):
    """settings.json in the service folder, written by the installer."""
    home: Path              # the checkout that holds inputs/ and config/local.yaml
    url: str                # the repository to follow
    branch: str
    update: bool = True


class Failed(Exception):
    """The attempt failed for a reason that may lie outside the commit."""


class Rejected(Exception):
    """The commit's own tests failed."""


def load_settings(base: Path) -> Settings:
    raw = destinations.read(base / SETTINGS) or {}
    if not destinations.absolute(raw.get("home")) or not all(isinstance(raw.get(k), str) for k in ("url", "branch")):
        raise Failed(f"{base / SETTINGS} is missing or damaged. Preserve the installation and check docs/tools/refresh.md")
    return Settings(Path(raw["home"]), raw["url"], raw["branch"], raw.get("update", True))


def call(command: list[str], limit: float, cwd: Path, env: dict[str, str] | None = None) -> Run:
    try:
        return child_process.run(command, timeout=limit, cwd=cwd, creationflags=NO_WINDOW,
                                 env={**os.environ, "PYTHONIOENCODING": "utf-8", "GIT_TERMINAL_PROMPT": "0",
                                      "GCM_INTERACTIVE": "never", **(env or {})})
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, TIMED_OUT, "", f"stopped after {limit} s")
    except OSError as exc:
        return subprocess.CompletedProcess(command, NOT_STARTED, "", str(exc))


def git(cwd: Path, *args: str) -> Run:
    """Run git in the repository in cwd. Without the limit it would take one from the folders above when this one is damaged."""
    return call(["git", *args], GIT_LIMIT_S, cwd, {"GIT_CEILING_DIRECTORIES": str(cwd.parent)})


def must(done: Run, what: str) -> str:
    if done.returncode != 0:
        lines = (done.stdout + done.stderr).strip().splitlines()
        raise Failed(f"{what}: {lines[-1] if lines else f'exit code {done.returncode}'}")
    return done.stdout.strip()


def contains(repo: Path, commit: str, older: str) -> bool:
    """Whether the commit's history contains the older one. Failed when git can't say."""
    done = git(repo, "merge-base", "--is-ancestor", older, commit)
    if done.returncode != 1:
        must(done, "Cannot compare the commits")
    return done.returncode == 0


def delete(folder: Path) -> None:
    """Delete a folder, including git's read-only files. What is in use now stays for the next time."""
    def writable(function: Callable[[str], object], path: str, _error: object) -> None:
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            function(path)
        except OSError:
            pass
    shutil.rmtree(folder, onerror=writable)


# The service's own repository

def repository(base: Path) -> Path:
    return base / "repo.git"


def renew(base: Path) -> bool:
    """Delete the service's repository when a file of it is damaged, or when a git command that was ended left a lock file,
    which stops every later one. It holds nothing that is not on the server, and the next fetch() makes it again."""
    repo = repository(base)
    ages = [time.time() - lock.stat().st_mtime for lock in repo.rglob("*.lock")]
    if any(-AHEAD_S <= age <= GIT_LIMIT_S for age in ages):
        return False                            # a git command may be running: git() lets none run longer
    if not ages and git(repo, "fsck").returncode in (0, TIMED_OUT, NOT_STARTED):
        return False
    delete(repo)
    return True


def fetch(base: Path, settings: Settings) -> str:
    """Fetch the branch into the service's own repository and return its commit."""
    repo = repository(base)
    ref = f"refs/heads/{settings.branch}"

    def get() -> Run:
        if not (repo / "HEAD").is_file():
            created = call(["git", "init", "--quiet", "--bare", str(repo)], GIT_LIMIT_S, base)
            if created.returncode:
                return created
        return git(repo, "fetch", "--quiet", "--no-tags", settings.url, f"+{ref}:{ref}")

    done = get()
    if done.returncode not in (0, TIMED_OUT, NOT_STARTED) and "unable to access" not in done.stderr and renew(base):
        done = get()
    must(done, "fetch failed")
    return must(git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}"), "Cannot read the branch")


@contextlib.contextmanager
def reading(base: Path) -> Iterator[Path]:
    """The service's repository, to read what fetch() brought into it. A fetch doesn't notice a damaged file, so the
    repository is checked when a read fails."""
    try:
        yield repository(base)
    except (Failed, OSError):
        renew(base)
        raise


# Python environments

def interpreter() -> Path:
    """The Python that virtual environments are made from, never the one of an environment."""
    return Path(getattr(sys, "_base_executable", None) or sys.executable)


IDENTITY = ("import sys, sysconfig, platform; print(sys.implementation.name, platform.python_version(), "
            "sysconfig.get_platform(), sysconfig.get_config_var('SOABI') or sys.implementation.cache_tag)")
PACKAGES = ("import importlib.metadata as m; "
            "print('\\n'.join(sorted({f\"{d.metadata['Name']}=={d.version}\" for d in m.distributions()})))")
# Fails unless every file of every package is as pip installed it, by the hashes in the package's RECORD.
WHOLE = """
import base64, csv, hashlib, importlib.metadata
for package in importlib.metadata.distributions():
    for name, digest, _ in csv.reader(package.read_text("RECORD").splitlines()):
        kind, _, wanted = digest.partition("=")
        if wanted:
            found = hashlib.new(kind, package.locate_file(name).read_bytes()).digest()
            assert base64.urlsafe_b64encode(found).decode().rstrip("=") == wanted, name
"""


def env_python(env: Path) -> Path:
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def identity(python: Path, cwd: Path) -> str:
    return must(call([str(python), "-I", "-c", IDENTITY], 60, cwd), f"{python} does not run")


def usable(env: Path, wanted: str) -> bool:
    """Whether the environment was finished and still is what it was: the same Python, the same packages, none broken."""
    try:
        record = json.loads((env / COMPLETE).read_text(encoding="utf-8"))
        if record["identity"] != wanted or identity(env_python(env), env) != wanted:
            return False
    except (OSError, ValueError, KeyError, TypeError, Failed):
        return False
    listed = call([str(env_python(env)), "-I", "-c", PACKAGES], 60, env)
    return listed.returncode == 0 and listed.stdout.split() == record.get("packages") and all(
        call([str(env_python(env)), "-I", *check], 120, env).returncode == 0 for check in (["-c", WHOLE], ["-m", "pip", "check"]))


def environment(base: Path, lock: Path) -> Path:
    """An environment with exactly the packages in lock, for the Python on this PC. One that exists is used again. It is
    never changed: a damaged, unfinished or foreign one is left and another folder is filled, so an environment that a
    version uses stays as that version was tested with."""
    wanted = identity(interpreter(), base)
    text = lock.read_bytes().replace(b"\r\n", b"\n")
    key = hashlib.sha256(text + b"\0" + wanted.encode()).hexdigest()[:12]
    folder = base / "env"
    folder.mkdir(parents=True, exist_ok=True)
    tries = sorted((int(path.name.rpartition("-")[2]), path) for path in folder.glob(f"{key}-*")
                   if path.name.rpartition("-")[2].isdigit())
    for _, env in reversed(tries):
        if usable(env, wanted):
            return env
    env = folder / f"{key}-{tries[-1][0] + 1 if tries else 1}"
    env.mkdir()
    must(call([str(interpreter()), "-I", "-m", "venv", str(env)], PIP_LIMIT_S, base), "Cannot create the environment")
    python = str(env_python(env))
    must(call([python, "-I", "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--require-hashes", "-r",
               str(lock)], PIP_LIMIT_S, base), "pip install failed")
    must(call([python, "-I", "-m", "pip", "check"], 120, base), "The packages don't fit together")
    listed = must(call([python, "-I", "-c", PACKAGES], 60, base), "Cannot list the packages").split()
    part = env / f"{COMPLETE}.part"
    with part.open("w", encoding="utf-8") as out:
        json.dump({"identity": wanted, "packages": listed}, out)
        out.flush()
        os.fsync(out.fileno())
    replace(part, env / COMPLETE)
    return env


# Versions

def of_commit(base: Path, commit: str) -> list[Path]:
    return [version for version in versions(base) if version.name.partition("-")[2] == commit[:12]]


def wait_reason(base: Path, commit: str, now: float) -> str | None:
    """Why no attempt at the commit starts now: "installed", "rejected" or "retry later"; None when one may."""
    attempts = of_commit(base, commit)
    if any(marked(version, "rejected") for version in attempts):
        return "rejected"
    if any(marked(version, "ready") and not marked(version, "removed") for version in attempts):
        return "installed"
    failed = [version for version in attempts if not marked(version, "ready")]
    if failed:
        age = now - failed[0].stat().st_mtime
        if -AHEAD_S <= age < (RETRY_LATER_S if len(failed) % 3 == 0 else RETRY_S):
            return "retry later"
    return None


def set_home(code: Path, home: Path) -> None:
    write_atomic(code / locations.HOME_FILE, str(home))


def test_home(version: Path, home: Path, local: Path | None = None) -> Path:
    """A folder with copies of the recordings the tests read, where the version may publish. Nothing leads back to the
    real data."""
    scratch = version / "test-home"
    work = scratch / "inputs" / "auto"
    work.mkdir(parents=True)
    for pattern in TEST_DATA:
        for source in sorted((home / "inputs").glob(pattern)):
            target = scratch / "inputs" / source.relative_to(home / "inputs")
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, target)
    # During setup the record being replaced may be unreadable. Automatic updates use the installed paths.
    paths = game_paths.configured(local)["paths"]
    for name, folder in (("combat_logs_dir", "Logs"), ("combat_log_archive", "Logs/warcraftlogsarchive")):
        for source in sorted(Path(paths[name]).glob(f"*{TEST_LOG}")) if paths.get(name) else ():
            (scratch / "game" / folder).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, scratch / "game" / folder / source.name)
    if (home / "config" / "local.yaml").is_file():
        (scratch / "config").mkdir()
        shutil.copyfile(home / "config" / "local.yaml", scratch / "config" / "local.yaml")
    (work / locations.PUBLISHER).write_text(version.name, encoding="utf-8")
    # The tests make their game folders in the system's folder for temporary files. The one that the settings lead to holds
    # nothing but the log.
    record = {"addon": None, "service": str(scratch), "within": [str(scratch), tempfile.gettempdir()],
              "paths": {"forever_root": str(scratch / "game")}}
    destinations.record_path(scratch).write_text(json.dumps(record), encoding="utf-8")
    return scratch


def run_tests(version: Path, env: Path, changed: list[str] | None) -> Run:
    """The installation tests for the changed files, chosen and run by the new version; every one when changed is None."""
    code = version / "code"
    listing = version / "changed.json"
    listing.write_text(json.dumps(changed), encoding="utf-8")
    return call([str(env_python(env)), str(code / "pipeline" / "install_tests.py"), str(listing)], TEST_LIMIT_S, code)


def install(base: Path, commit: str, changed: list[str] | None, settings: Settings, report: list[str],
            local: Path | None = None) -> Path:
    """Make a version of the commit, which fetch() has brought into the repository, and test it. Returns the ready version.
    Raises Failed or OSError when it could not be finished, and Rejected when its tests failed."""
    with only_one(base / "install.lock"):
        numbers = [number(version) for version in versions(base)]
        version = base / "versions" / f"{max(numbers, default=0) + 1:04d}-{commit[:12]}"
        code = version / "code"
        (version / "marks").mkdir(parents=True)
        began = time.monotonic()
        with reading(base) as repo:
            # Without --no-hardlinks the versions would share git's object files, and one damaged file would reach them all.
            must(call(["git", "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(repo), str(code)], GIT_LIMIT_S, base),
                 "Cannot copy the code")
            must(git(code, "remote", "set-url", "origin", settings.url), "Cannot name the repository")
            must(git(code, "checkout", "--quiet", "--detach", commit), "Cannot check out the commit")
            problem = damage(version)
            if problem:
                raise Failed(problem)
        copied = time.monotonic()
        env = environment(base, code / LOCK)
        built = time.monotonic()
        scratch = test_home(version, settings.home, local)
        set_home(code, scratch)
        tested = run_tests(version, env, changed)
        times = (f"code {copied - began:.0f} s, environment {built - copied:.0f} s, tests {time.monotonic() - built:.0f} s")
        if tested.returncode != 0:
            said = f"({times}):\n\n```\n" + "\n".join((tested.stdout + tested.stderr).strip().splitlines()[-30:]) + "\n```"
            if not child_process.tests_failed(tested):
                raise Failed(f"The tests ended with exit code {tested.returncode} before their result {said}")
            put_mark(version, "rejected")
            raise Rejected(f"The tests failed {said}")
        problem = damage(version)
        if problem:
            raise Failed(f"{problem} after its tests")
        set_home(code, settings.home)
        put_mark(version, "ready", env.name)
        delete(scratch)
        report.append(f"Installed {version.name} beside the running version: {times}.")
        return version


def damage(version: Path) -> str | None:
    """What differs between the version's files and its commit."""
    code = version / "code"
    head = git(code, "rev-parse", "HEAD")
    if head.returncode != 0 or head.stdout.strip()[:12] != version.name.partition("-")[2]:
        return "The code is not at its commit"
    changed = git(code, "status", "--porcelain")
    if changed.returncode != 0:
        return "git can't read the code"
    lines = [line[3:] for line in changed.stdout.splitlines() if line.strip()]
    return f"The code differs from its commit: {', '.join(lines[:5])}" if lines else None


def clean(base: Path, running: Path) -> None:
    """Delete the code of versions that nothing needs, and environments no remaining version names. Kept are the running
    version, the newest other that worked (its mark `proven`; else the newest confirmed one) and newer ones that may still
    start. Marks always stay, so a number is never used again and a rejected commit is not tried again."""
    try:
        with only_one(base / "install.lock"):
            confirmed = [v for v in versions(base) if v != running and marked(v, "confirmed") and not marked(v, "removed")]
            proven = [v for v in confirmed if marked(v, "proven")]
            keep = {running, *(proven or confirmed)[:1]}
            for version in versions(base):
                waiting = (number(version) > number(running) and marked(version, "ready")
                           and not marked(version, "rejected") and not marked(version, "removed"))
                if version in keep or waiting:
                    keep.add(version)
                    delete(version / "test-home")
                elif any((version / name).exists() for name in ("code", "test-home")):
                    put_mark(version, "removed")
                    delete(version / "code")
                    delete(version / "test-home")
            named = {(version / "marks" / "ready").read_text(encoding="utf-8").strip() for version in keep}
            for env in (base / "env").iterdir():
                if env.name not in named:
                    (env / COMPLETE).unlink(missing_ok=True)       # first, so half a folder never looks finished
                    delete(env)
    except (OSError, ValueError):
        pass            # in use now, or an installation is running; the next call goes on
