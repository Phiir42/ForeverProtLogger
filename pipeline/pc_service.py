"""Keep the background refresh running and this checkout current, with nobody at the PC.

fpl_service.py runs this on a PC whose task was not moved to installed versions, and version_service.py uses parts
of it. It runs
`fpl_refresh.py --watch` as a child process and starts it again if it stops. Every CHECK_S seconds it fetches the
checkout's upstream branch. A commit on GitHub waits until every check named in .github/required-checks.txt
passed on it and no other check failed. A fast-forward that passes
its fast tests (tests_for) is kept; a failing one is undone and that commit is
not tried again. When the installed addon differs from the checkout's, tools/deploy.ps1 copies it, also while the
game runs: the client reads the addon's files, its .toc included, at each /reload, so the next /reload loads the
update. After a change to the table code (TABLE_CODE) the watcher restarts on the new code, and because its saved
state names the code revision (fpl_refresh.code_revision) it rebuilds the tables from the current save.

A running build is never stopped for an update. An update that leaves TABLE_CODE alone (the addon, docs, tests,
tools) is applied while the build runs. One that changes it waits: the service keeps the update-waiting file
fresh (checkout_lock.hold_builds), the watcher starts no new build meanwhile, and the update takes the lock as
soon as the running build ends, so a run of merges can't keep the tables from being built.

The process and its children run below normal priority. Events go to inputs/auto/service.log and the latest
update attempt to inputs/auto/last-update.md.
"""
import datetime as dt
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TypedDict, TypeVar
import urllib.error
import urllib.request

from pipeline import locations
from pipeline import child_process, destinations, game_paths, service_health, table_install
from pipeline import build_revision
from pipeline.checkout_lock import RefreshBusy, checkout_lock, hold_builds, release_builds
from pipeline.version_marks import PROBLEM

ROOT = Path(__file__).resolve().parents[1]
WORK = locations.WORK
PY = re.sub(r"pythonw(\.exe)?$", r"python\1", sys.executable)   # child output goes to a file; pythonw has none
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BELOW_NORMAL = 0x4000            # BELOW_NORMAL_PRIORITY_CLASS; child processes inherit it
LOOP_S = 30                      # seconds between looks at the watcher
# Seconds between fetches of the upstream branch. GitHub is asked about a commit's checks only while a fetched
# commit waits for them (a few minutes after a merge), not for a rejected commit, so 60 s keeps within the
# anonymous limit of 60 requests an hour.
CHECK_S = 60
# A commit whose CI failed is asked about again after this many seconds (a re-run on GitHub can pass), not at every
# check, so a failed commit costs 6 requests an hour.
CI_FAILED_S = 600
CI_FAILED = "CI failed on"
FETCH_TIMEOUT_S = 300
TEST_TIMEOUT_S = 900
# Folders whose files build the tables; fpl_refresh.code_revision names the same three.
TABLE_CODE = ("pipeline/", "model/", "config/")
LOG_BYTES = 256 * 1024           # service.log and watcher.log are cut to their newest half past this size
INSTALL_TESTS = ("tests.test_deploy", "tests.test_load_order", "tests.test_table_format",
                 "tests.test_fpl_service.RequiredChecks")
SERVICE_TESTS = (*INSTALL_TESTS, "tests.test_fpl_service", "tests.test_paired_build")
ADDON_TESTS = ("tests.test_deploy", "tests.test_load_order", "tests.test_addon", "tests.test_rotation_display",
               "tests.test_workarounds", "tests.test_table_format")
FAST_TESTS = ("tests.test_fpl_refresh", "tests.test_fpl_refresh_reliability", "tests.test_score_pipeline",
              *ADDON_TESTS, "tests.test_fpl_service", "tests.test_run_orders", "tests.test_whole_runs")
# requirements.lock pins every package with its hashes (compiled from the two range files); a change to any of the
# three installs the lock.
LOCK = "requirements.lock"
REQUIREMENTS = build_revision.PACKAGES
# The lines deploy.ps1 adds to the toc.
TABLES = {"ItemScoreData.lua", "RotationData.lua", "AdviceData.lua", "RunReviewData.lua", service_health.FILE}
# The metadata line deploy.ps1 adds to the toc: the commit the addon was installed from.
BUILD_LINE = "## X-Build:"
# The files this process runs. After an update that changes one, serve() returns RESTART and the supervising
# process (main) starts the service again on the new code, so no task restart or logon is needed.
SERVICE_CODE = {"pipeline/fpl_service.py", "pipeline/pc_service.py", "pipeline/build_revision.py",
                "pipeline/checkout_lock.py", "pipeline/locations.py", "pipeline/ownership.py", "pipeline/child_process.py",
                "pipeline/table_install.py", "pipeline/game_paths.py", "pipeline/generated.py",
                "pipeline/service_health.py", "pipeline/version_marks.py", "pipeline/destinations.py", "pipeline/_paths.py"}
USAGE_S = 900                   # seconds between readings of the subscription meters (tools/usage_meter.py)
RESTART = 3                     # serve()'s exit code for a restart on new code
NOT_OWNER = 4                   # and when an installed version owns the PC
CRASH_WAIT_S = 60               # the supervisor's wait before starting a service that stopped for another reason
# Reasons the checkout can't update that pass without anyone acting: CI still working on a commit, or a commit
# whose CI failed (agents see that on GitHub; the installed code keeps working).
WAITING = ("CI on ", "CI still running", CI_FAILED)
# An upstream commit on GitHub is taken only once every check it must have finished with success (REQUIRED_CHECKS
# as listed in the installed commit and in the new one, so a commit can't drop a check from its own list) and no
# other check failed (the project's rule: install after CI). The anonymous API allows 60 requests an hour; the
# service asks at most once per CHECK_S, plus one retry with a login when the repository is private.
GITHUB_REMOTE = re.compile(r"github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$")
REQUIRED_CHECKS = ".github/required-checks.txt"
CI_TIMEOUT_S = 30
CI_PAGE = 100
CI_MAX_PAGES = 5
CI_PASSED = {"success", "neutral", "skipped"}   # a check outside the required list
CI_REQUIRED_PASS = {"success"}                  # a required check that was skipped did not test the commit
# A fast-forward, a pip install or a test run that stopped at its timeout can fail for reasons outside the commit
# (a file held open by another program, the package index unreachable, a slow disk), so the service tries the same
# commit again RETRY_S later, up to MAX_ATTEMPTS times. Failed tests reject the commit at once. Both numbers are a
# judgement: 15 minutes of retries.
RETRY_S = 300
MAX_ATTEMPTS = 3
TIMED_OUT = 124                                 # returncode of run() and git() when the command hit its timeout
NOT_STARTED = 127                               # and when the system could not start it
KEPT, REJECTED, RETRY = "kept", "rejected", "retry"   # apply_update's outcomes
T = TypeVar("T")
Run = subprocess.CompletedProcess[str]


class UpdateState(TypedDict, total=False):
    """inputs/auto/update-state.json: the reason the last check could not update (logged once), the upstream commit
    that is not tried again (its tests failed, or it failed MAX_ATTEMPTS times), the commit that failed for a reason
    outside its code with its attempt count, the commit waiting for the running build, the last deploy.ps1
    failure (reported once), the commit to move back to after a failed update that could not move back, the
    short hash of a commit whose CI failed with the time that was read, since when the checkout has been
    blocked and since when an update has waited for a build, each with whether that was reported in game
    (service_health), and the version whose failed start was reported (version_service.py)."""
    blocked: str
    rejected: str
    retrying: str
    attempts: int
    retry_at: float
    waiting: str
    deploy_failed: str
    move_back_to: str
    ci_failed: str
    ci_failed_at: float
    blocked_since: float
    blocked_reported: bool
    waiting_since: float
    waiting_reported: bool
    not_started: str


class ServiceCodeChanged(Exception):
    """An installed update changed SERVICE_CODE: the service restarts on the new code."""


def health(part: str, ok: bool, message: str, commit: str | None = None) -> bool:
    """Record an outcome for the game (service_health.record). A checkout without a game path still records it in
    inputs/."""
    try:
        sv: str | None = saved_variables()
    except Exception:                                    # no config, or a path the config can't complete
        sv = None
    return service_health.record(WORK, sv, part, ok, message, commit=commit)


def note(message: str, log: Path | None = None) -> None:
    """Append a timestamped line to service.log, keeping the newest half once it passes LOG_BYTES."""
    log = log or WORK / "service.log"
    try:
        WORK.mkdir(parents=True, exist_ok=True)
        trim(log)
        with log.open("a", encoding="utf-8") as out:
            out.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
    except OSError:
        pass


def trim(path: Path) -> None:
    try:
        if path.stat().st_size > LOG_BYTES:
            data = path.read_bytes()[-LOG_BYTES // 2:]
            path.write_bytes(data[data.find(b"\n") + 1:])
    except OSError:
        pass


def lower_priority() -> None:
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), BELOW_NORMAL)
    else:
        try:
            os.nice(5)
        except OSError:
            pass


def git(*args: str, timeout: float = 120) -> Run:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        return child_process.run(["git", *args], timeout=timeout, cwd=ROOT, env=env, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(["git", *args], TIMED_OUT, "", f"git {args[0]} stopped after {timeout} s")
    except OSError as exc:
        return subprocess.CompletedProcess(["git", *args], NOT_STARTED, "", str(exc))


def last_line(result: Run) -> str:
    lines = (result.stdout + result.stderr).strip().splitlines()
    return lines[-1] if lines else f"exit code {result.returncode}"


def answer(result: Run, what: str) -> str:
    """What git answered. OSError when it failed: its output is then no answer, also when it is empty."""
    if result.returncode != 0:
        raise OSError(f"cannot read {what}: {last_line(result)}")
    return result.stdout.strip()


def git_value(*args: str, allow_empty: bool = False) -> str:
    """A failed Git command can produce partial output. Never use it to authorize an update."""
    result = git(*args)
    if result.returncode:
        raise OSError(f"git {args[0]} failed: {last_line(result)}")
    value = result.stdout.strip()
    if not value and not allow_empty:
        raise OSError(f"git {args[0]} returned no value")
    return value


def upstream() -> tuple[str, str] | str:
    """(remote, branch) of the checkout's upstream branch, or a str saying why there is none."""
    # Read the remote and its branch separately: either name may contain "/".
    try:
        ref = git_value("symbolic-ref", "-q", "HEAD")
        listed = git_value("for-each-ref", "--format=%(upstream:remotename)%00%(upstream:remoteref)", ref,
                           allow_empty=True)
    except OSError as exc:
        return str(exc)
    remote, _, merge = listed.partition("\0")
    if not remote or not merge.startswith("refs/heads/"):
        return "the checkout's branch has no upstream branch"
    return remote, merge[len("refs/heads/"):]


def fetch_upstream() -> str | None:
    """Fetch the upstream branch; a str saying why it failed, else None. A fetch changes only the remote-tracking
    ref, never the files a build reads, so update() runs it before taking the checkout lock."""
    found = upstream()
    if isinstance(found, str):
        return found
    fetched = git("fetch", "--quiet", *found, timeout=FETCH_TIMEOUT_S)
    return None if fetched.returncode == 0 else f"fetch failed: {last_line(fetched)}"


def pending(fetch: bool = True, skip: Callable[[str], bool] | None = None) -> tuple[str, str] | str | None:
    """(head, target) when the upstream branch is ahead of HEAD by a fast-forward, None when up to date or when
    skip(target) is true, or a str saying why the checkout can't be updated. fetch=False uses the remote-tracking
    ref as last fetched."""
    found = upstream()
    if isinstance(found, str):
        return found
    remote = found[0]
    problem = fetch_upstream() if fetch else None
    if problem:
        return problem
    try:
        head, target = git_value("rev-parse", "HEAD"), git_value("rev-parse", "@{u}")
        if head == target or (skip is not None and skip(target)):
            return None
        inside = git("merge-base", "--is-ancestor", head, target)
        if inside.returncode == 1:
            return f"HEAD {head[:7]} has commits the upstream branch lacks; update by hand"
        answer(inside, "whether the upstream branch contains HEAD")
        dirty = [line[3:] for line in git_status().splitlines()]
        if dirty:
            return f"local changes in {', '.join(dirty[:5])}; commit or discard them"
        ci = ci_result(git_value("remote", "get-url", remote), target,
                       checks_to_pass(git, head, target))
    except OSError as exc:
        return str(exc)
    return ci if ci is not None else (head, target)


def git_status() -> str:
    """The tracked files with local changes, as `git status` lists them. OSError when git can't say."""
    changed = git("status", "--porcelain", "--untracked-files=no")
    answer(changed, "the local changes")
    return changed.stdout


def checks_to_pass(ask: Callable[..., Run], *commits: str) -> set[str] | None:
    """The checks an update must pass: those listed at the installed commit and at the new one, so a commit can't remove a
    check from its own list. Renaming a required job takes two commits: one that adds the new name, then (once the
    first is installed) one that removes the old. None when no commit has a list. ask runs git in the repository that
    holds the commits. OSError when it can't answer."""
    lists = [names for names in (required_checks(ask, sha) for sha in commits) if names is not None]
    return set().union(*lists) if lists else None


def required_checks(ask: Callable[..., Run], sha: str) -> set[str] | None:
    """The check names listed in REQUIRED_CHECKS at commit sha, or None when that commit has no list."""
    if not answer(ask("ls-tree", "--name-only", sha, "--", REQUIRED_CHECKS), f"the files of {sha[:7]}"):
        return None
    listed = answer(ask("show", f"{sha}:{REQUIRED_CHECKS}"), f"the required checks of {sha[:7]}")
    names = (line.split("#", 1)[0].strip() for line in listed.splitlines())
    return {name for name in names if name}


def github_token() -> str | None:
    """A GitHub token for the API: FPL_GITHUB_TOKEN, else the credential git itself uses for github.com (Git
    Credential Manager on Windows), so a private repository is read with the same login that lets `git fetch`
    work. None when neither exists. Prompts are turned off: the service runs with nobody at the PC."""
    token = os.environ.get("FPL_GITHUB_TOKEN")
    if token:
        return token
    try:
        filled = subprocess.run(["git", "credential", "fill"], cwd=ROOT, input="protocol=https\nhost=github.com\n\n",
                                capture_output=True, text=True, timeout=CI_TIMEOUT_S, creationflags=NO_WINDOW,
                                env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if filled.returncode != 0:
        return None
    fields = dict(line.partition("=")[::2] for line in filled.stdout.splitlines() if "=" in line)
    return fields.get("password") or None


def tls_context() -> ssl.SSLContext:
    """The TLS context for GitHub's API: the certificate chain and host name are checked by the operating system's
    verifier (truststore; CryptoAPI on Windows), else by Python's standard context, which checks both too.
    Windows installs a trusted third-party root only when its own verifier first needs it, and Python's OpenSSL reads
    the roots already installed, so a server that moves to a root this PC has not used fails under OpenSSL with
    "unable to get issuer certificate" until something else on the PC asks Windows for that root. truststore asks."""
    try:
        import truststore
    except ImportError:   # before the service has installed a requirements.lock that pins it
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def check_runs(owner: str, repo: str, sha: str, token: str | None = None) -> list[dict]:
    """Every check run GitHub reports for commit sha (the latest run of each name), reading all pages."""
    runs: list[dict] = []
    page = 1
    context = tls_context()
    while True:
        api = (f"https://api.github.com/repos/{owner}/{repo}/commits/{sha}/check-runs"
               f"?per_page={CI_PAGE}&page={page}")
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "ForeverProtLogger-service"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        with urllib.request.urlopen(urllib.request.Request(api, headers=headers), timeout=CI_TIMEOUT_S,
                                    context=context) as response:
            found = json.load(response).get("check_runs")
        if not isinstance(found, list):
            raise ValueError("GitHub's answer lists no check runs")
        runs += found
        if len(found) < CI_PAGE or page >= CI_MAX_PAGES:
            return runs
        page += 1


def read_check_runs(owner: str, repo: str, sha: str) -> list[dict]:
    """check_runs without a login first (works while the repository is public, and needs no credential); on 401,
    403 or 404, which a private repository answers to an anonymous request, again with github_token()."""
    try:
        return check_runs(owner, repo, sha)
    except urllib.error.HTTPError as exc:
        if exc.code not in (401, 403, 404):
            raise
        token = github_token()
        if not token:
            raise OSError(f"HTTP {exc.code} without a login, and no GitHub credential is stored for git") from exc
        return check_runs(owner, repo, sha, token)


def ci_result(url: str, sha: str, required: set[str] | None = None) -> str | None:
    """None when commit sha may be installed: every check named in required finished with success and every other
    check GitHub ran on it passed, or the remote isn't on GitHub (a checkout without CI). Otherwise a str saying why
    it waits: no list of required checks, checks running or not yet reported, a check failed, or none readable."""
    found = GITHUB_REMOTE.search(url)
    if not found:
        return None
    if not required:
        return f"{sha[:7]} has no {REQUIRED_CHECKS}; waiting for a commit that names its checks"
    try:
        runs = read_check_runs(found[1], found[2], sha)
    except (OSError, ValueError) as exc:
        return f"cannot read CI for {sha[:7]}: {exc}"
    by_name = {run.get("name") or "?": run for run in runs}
    missing = sorted(set(required) - set(by_name))
    if missing:
        return f"CI on {sha[:7]} has not reported {', '.join(missing)} yet"
    if any(run.get("status") != "completed" for run in runs):
        return f"CI still running on {sha[:7]}"
    failed = sorted(name for name, run in by_name.items()
                    if run.get("conclusion") not in (CI_REQUIRED_PASS if name in required else CI_PASSED))
    if failed:
        return f"{CI_FAILED} {sha[:7]} ({', '.join(failed)}); waiting for a newer commit or a re-run"
    return None


def load_state(path: Path | None = None) -> UpdateState:
    """The saved state without values of a wrong type, which a damaged file can hold. OSError when it can't be read now."""
    try:
        raw = json.loads((path or WORK / "update-state.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    state: UpdateState = {}
    if isinstance(raw, dict):
        for key, kind in UpdateState.__annotations__.items():
            if isinstance(raw.get(key), (int, float) if kind is float else kind):
                state[key] = raw[key]       # type: ignore[literal-required]
    return state


def save_state(state: UpdateState, path: Path | None = None) -> None:
    path = path or WORK / "update-state.json"
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        note(f"Cannot write {path.name}: {exc}")


def run(cmd: list[str], timeout: float) -> Run:
    try:
        return child_process.run(cmd, timeout=timeout, cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                                 creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, TIMED_OUT, "", f"stopped after {timeout} s")
    except OSError as exc:
        return subprocess.CompletedProcess(cmd, NOT_STARTED, "", str(exc))


def installed_packages() -> list[str] | None:
    """The environment's packages as `pip freeze` lines, or None when pip can't list them."""
    frozen = run([PY, "-m", "pip", "freeze", "--exclude-editable"], TEST_TIMEOUT_S)
    return frozen.stdout.splitlines() if frozen.returncode == 0 else None


def restore_packages(before: list[str] | None, report: list[str]) -> None:
    """Put the environment back after the checkout moved back: remove the packages the install added (`pip freeze`
    lines before) and install the checkout's own requirements.lock again, hashes checked."""
    if before is None:
        report.append("Could not restore the packages: pip freeze failed before the install.")
        return
    name = re.compile(r"^([A-Za-z0-9_.-]+)")
    kept = {m[1].lower() for m in map(name.match, before) if m}
    after = installed_packages()
    if after is None:
        report.append("pip freeze failed, so packages that the update added may be left.")
    added = sorted({m[1] for m in map(name.match, after or []) if m and m[1].lower() not in kept})
    if added:
        run([PY, "-m", "pip", "uninstall", "--yes", "--quiet", *added], TEST_TIMEOUT_S)
    restored = run([PY, "-m", "pip", "install", "--quiet", "--require-hashes", "-r", LOCK], TEST_TIMEOUT_S)
    report.append("Restored the packages from before the update" if restored.returncode == 0 else
                  f"Could not restore the packages: {last_line(restored)}")


def install_requirements(report: list[str]) -> tuple[bool, list[str] | None]:
    """pip install the locked requirements, hashes checked. Returns (ok, the `pip freeze` lines from before)."""
    before = installed_packages()
    installed = run([PY, "-m", "pip", "install", "--quiet", "--require-hashes", "-r", LOCK], TEST_TIMEOUT_S)
    report.append(f"Requirements changed; pip install {'ok' if installed.returncode == 0 else 'failed'}: "
                  f"{last_line(installed)}")
    return installed.returncode == 0, before


def apply_update(head: str, target: str, report: list[str], changed: list[str]) -> tuple[str, bool]:
    """Fast-forward to target (changed: the files that differ) and run tests_for(changed). A failed pip install or
    failed tests move HEAD back to head and restore the packages from before. The first result is KEPT, REJECTED
    or RETRY. The second says whether the checkout is safe to use."""
    merged = git("merge", "--ff-only", "--quiet", target)
    if merged.returncode != 0:
        report.append(f"Fast-forward failed: {last_line(merged)}")
        return RETRY, move_back(head, report)
    packages: list[str] | None = None
    ok: bool | None = None
    outcome = RETRY
    if any(name in changed for name in REQUIREMENTS):
        ok, packages = install_requirements(report)
    if ok is False:
        tail: list[str] = []
    else:
        started = time.monotonic()
        tests = run([PY, "-m", "unittest", *tests_for(changed)], TEST_TIMEOUT_S)
        tail = (tests.stdout + tests.stderr).strip().splitlines()
        report.append(f"Fast tests {'passed' if tests.returncode == 0 else 'failed'} "
                      f"({time.monotonic() - started:.0f} s): {' / '.join(tail[-3:])}")
        if tests.returncode == 0:
            if SERVICE_CODE & set(changed):
                report.append("This service's own code changed. It restarts on the new version.")
            return KEPT, True
        if child_process.tests_failed(tests):
            outcome = REJECTED
        report += ["", "```", *tail[-40:], "```"]
    restored = move_back(head, report)
    if ok is not None:
        restore_packages(packages, report)
    return outcome, restored


def move_back(head: str, report: list[str]) -> bool:
    """Put HEAD, the index and the tracked files back at head after a failed update. pending() found no local
    changes to tracked files before the update, so whatever differs now came from the update, and `reset --hard`
    may discard it when `reset --keep` refuses or keeps a changed file (a fast-forward that stopped partway leaves
    changed files, and `--keep` keeps a change to a file that is the same in HEAD and head)."""
    for mode in ("--keep", "--hard"):
        back = git("reset", mode, head)
        try:
            if back.returncode == 0 and answer(git("rev-parse", "HEAD"), "HEAD") == head and not git_status():
                report.append(f"Moved back to {head[:7]}")
                return True
        except OSError as exc:
            report.append(str(exc))
    report.append(f"Could not move back to {head[:7]}: {last_line(back)}")
    return False


def saved_variables() -> str:
    return game_paths.configured()["paths"]["saved_variables"]


def lines(text: str) -> list[str]:
    """A .toc's non-blank lines, metadata included, for comparing the installed one with the source."""
    return [line.rstrip() for line in text.splitlines() if line.strip()]


def addon_differs(dest: Path, source: Path | None = None) -> list[str]:
    """The names of the files deploy.ps1 copies that are missing or different in dest. The installed toc is
    compared without the table and build lines deploy.ps1 adds."""
    source = source or ROOT / "addon" / "ForeverProtLogger"
    toc = (source / "ForeverProtLogger.toc").read_text(encoding="utf-8-sig")
    files = table_install.toc_files(toc)
    if (source / "Bindings.xml").is_file():
        files.append("Bindings.xml")
    differ = []
    try:
        installed = (dest / "ForeverProtLogger.toc").read_text(encoding="utf-8-sig")
        own = [line for line in lines(installed) if line not in TABLES and not line.startswith(BUILD_LINE)]
        if own != lines(toc):
            differ.append("ForeverProtLogger.toc")
    except OSError:
        differ.append("ForeverProtLogger.toc")
    for name in files:
        try:
            if (dest / name).read_bytes() != (source / name).read_bytes():
                differ.append(name)
        except OSError:
            differ.append(name)
    return differ


def deploy(dest: Path) -> tuple[bool, str]:
    refused = destinations.problem(dest)
    if refused:
        return False, refused
    shell = "powershell"
    result = run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "deploy.ps1"),
                  "-Inputs", str(WORK.parent), "-Destination", str(dest)], 300)
    return result.returncode == 0, last_line(result)


def write_report(report: list[str]) -> None:
    stamp = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}"
    try:
        tmp = WORK / "last-update.tmp"
        tmp.write_text(f"# Code update, {stamp}\n\n" + "\n".join(report) + "\n", encoding="utf-8")
        os.replace(tmp, WORK / "last-update.md")
    except OSError as exc:
        note(f"Cannot write last-update.md: {exc}")


class UpdateWaiting(RefreshBusy):
    """An update that changes the table code waits for the running build to finish."""


def tests_for(changed: list[str]) -> tuple[str, ...]:
    """Keep score generation for every unknown path and every possible score input."""
    if not changed:
        return FAST_TESTS
    checks: list[str] = []
    for name in changed:
        if name in REQUIREMENTS:
            return FAST_TESTS
        if name.startswith("addon/"):
            checks.extend(ADDON_TESTS)
        elif name in build_revision.REPORT_ONLY:
            checks.extend(INSTALL_TESTS)
            checks.extend(("tests.test_after_run", "tests.test_play_disagreements", "tests.test_run_mana"))
        elif name in {"pipeline/fpl_service.py", "pipeline/pc_service.py", "pipeline/paired_build.py",
                      "pipeline/build_revision.py"}:
            checks.extend(SERVICE_TESTS)
        elif name.endswith(".md") or name.startswith((".github/", "tests/")) or name in {
                "tools/changed_parts.py", "tools/ci_gate.py", "pyproject.toml", ".luacheckrc"}:
            checks.extend(INSTALL_TESTS)
        else:
            return FAST_TESTS
    return tuple(dict.fromkeys(checks))


def touches_tables(changed: list[str]) -> bool:
    """True when a changed file builds the tables, or changes the packages they run on."""
    return any(name.startswith(TABLE_CODE) or name in REQUIREMENTS for name in changed)


def update(dest: Path, state: UpdateState, stop_watcher: Callable[[], None]) -> None:
    """One update check. Under the checkout lock (no build running) the update is applied at once. While a build
    holds the lock, an update outside TABLE_CODE is applied beside it, and one inside TABLE_CODE raises
    UpdateWaiting after asking the watcher to start no new build. Raises RefreshBusy when the lock is held and
    no update is waiting."""
    problem = fetch_upstream()          # outside the lock: a slow fetch never holds up a build
    try:
        return locked(lambda: checkout_update(dest, state, stop_watcher, fetched=True, fetch_error=problem))
    except UpdateWaiting:
        raise
    except RefreshBusy:
        return checkout_update(dest, state, stop_watcher, build_running=True, fetched=True,
                               fetch_error=problem)


def record_outcome(state: UpdateState, target: str, outcome: str, report: list[str], tables: bool) -> None:
    """Keep state's rejected/retrying/attempts in step with apply_update's outcome for target."""
    attempts = state.get("attempts", 0) + 1 if state.get("retrying") == target else 1
    state.pop("retrying", None)
    state.pop("attempts", None)
    state.pop("retry_at", None)
    if outcome == KEPT:
        state.pop("rejected", None)
        note(f"Updated to {target[:7]}" + ("" if tables else " (table code unchanged; no rebuild)"))
        health("update", True, f"Installed {target[:7]}.", commit=target[:7])
    elif outcome == RETRY and attempts < MAX_ATTEMPTS:
        state["retrying"], state["attempts"], state["retry_at"] = target, attempts, time.time() + RETRY_S
        report.append(f"Attempt {attempts} of {MAX_ATTEMPTS}; the service tries this commit again in "
                      f"{RETRY_S // 60} minutes.")
        note(f"Update to {target[:7]} failed outside its tests (attempt {attempts} of {MAX_ATTEMPTS}); "
             "see last-update.md")
    else:
        state["rejected"] = target
        if outcome == RETRY:
            report.append(f"Failed {attempts} times; the service waits for a newer commit.")
            why = f"failed {attempts} times outside its tests"
        else:
            why = "failed its tests on the PC"
        note(f"Update to {target[:7]} not kept; see last-update.md")
        health("update", False, f"Update to {target[:7]} {why}; the PC keeps the code it had. See last-update.md.",
               commit=target[:7])


def skipped(state: UpdateState, target: str) -> bool:
    """True for a commit the service doesn't try now: one it rejected, or one whose retry waits RETRY_S after
    the failure. pending() asks this before it reads the commit's CI, so a rejected commit costs no GitHub calls."""
    if target == state.get("rejected"):
        return True
    failed = state.get("ci_failed")
    if failed and target.startswith(failed) and time.time() < state.get("ci_failed_at", 0) + CI_FAILED_S:
        return True
    return target == state.get("retrying") and time.time() < state.get("retry_at", 0)


def stuck_moved_back(state: UpdateState, report: list[str], build_running: bool) -> bool:
    """After an update that failed and could not move HEAD back, try again; True once HEAD is back. Until then
    the watcher starts no build on the failed code and no update is tried."""
    head = state["move_back_to"]
    if not build_running and move_back(head, report):
        state.pop("move_back_to", None)
        release_builds(WORK)
        note(f"Moved back to {head[:7]} after the failed update")
        write_report(report)
        save_state(state)
        return True
    hold_builds(WORK)
    problem = f"still on a failed update; cannot move back to {head[:7]}"
    if state.get("blocked") != problem:       # say it once, not every CHECK_S
        note(f"No update: {problem}; see last-update.md")
        state["blocked"] = problem
        write_report(report)
        health("update", False, f"Stuck on a failed update: cannot move back to {head[:7]}, so no tables are "
               "built. See last-update.md.")
    save_state(state)
    return False


def report_blocked(state: UpdateState, problem: str | None) -> None:
    """Tell the game and service.log when the checkout has been blocked for service_health.STALE_S by something
    that won't pass by itself (local changes, a failing fetch, no upstream), and tell the game again when updates
    resume."""
    if problem is None or problem.startswith(WAITING):
        state.pop("blocked_since", None)
        if state.pop("blocked_reported", False) and not state.get("waiting_reported"):
            health("update", True, "Code updates resumed.")
        return
    since = state.setdefault("blocked_since", time.time())
    if not state.get("blocked_reported") and time.time() - since >= service_health.STALE_S:
        state["blocked_reported"] = True
        message = f"No code updates for {(time.time() - since) / 3600:.0f} h: {problem}."
        note(message)
        health("update", False, message)


def report_waiting(state: UpdateState, target: str) -> None:
    """Tell the game and service.log once when updates have waited service_health.STALE_S for a running build.
    The clock runs from the first wait and isn't reset by a newer commit or by CI on it, because a build that
    never ends holds every update back: on 19 December 2026 one held 17 commits for 11 hours with no report."""
    since = state.setdefault("waiting_since", time.time())
    if not state.get("waiting_reported") and time.time() - since >= service_health.STALE_S:
        state["waiting_reported"] = True
        message = (f"No code updates for {(time.time() - since) / 3600:.0f} h: {target[:7]} waits for a table "
                   "build that has not ended.")
        note(message)
        health("update", False, message)


def end_waiting(state: UpdateState) -> None:
    """No update waits for a build any more. Called before an update is applied, so the update's own outcome is
    what the game shows after it. Updates count as resumed only when no other lasting block is reported
    (report_blocked), and report_blocked checks this wait the same way."""
    state.pop("waiting", None)
    state.pop("waiting_since", None)
    if state.pop("waiting_reported", False) and not state.get("blocked_reported"):
        health("update", True, "Code updates resumed.")


def locked(action: Callable[[], T]) -> T:
    """action() under the checkout lock; RefreshBusy when another process holds it."""
    with checkout_lock(WORK):
        return action()


def checkout_update(dest: Path, state: UpdateState, stop_watcher: Callable[[], None],
                    build_running: bool = False, fetched: bool = False, fetch_error: str | None = None) -> None:
    """The body of update. With build_running the lock is held by a build: the checkout may change only outside
    TABLE_CODE, and the watcher keeps running. fetched: update() already fetched, with fetch_error its failure."""
    report: list[str] = []
    restart = False
    if state.get("move_back_to") and not stuck_moved_back(state, report, build_running):
        return
    found = (fetch_error or pending(fetch=False, skip=lambda sha: skipped(state, sha))) if fetched \
        else pending(skip=lambda sha: skipped(state, sha))
    if isinstance(found, str):
        if found.startswith(CI_FAILED):
            state["ci_failed"] = found.split()[3]
            state["ci_failed_at"] = time.time()
        if state.get("blocked") != found:       # say it once, not every CHECK_S
            note(f"No update: {found}")
            state["blocked"] = found
        report_blocked(state, found)
        found = None
    else:
        state.pop("blocked", None)
        report_blocked(state, None)
    if build_running and not found:
        release_builds(WORK)
        raise RefreshBusy("A build is running and no update waits.")
    if found:
        head, target = found
        diff = git("diff", "-z", "--no-renames", "--name-only", head, target)
        if diff.returncode:
            raise OSError("Cannot determine the files changed by the update.")
        changed = [name for name in diff.stdout.split("\0") if name]
        tables = touches_tables(changed)
        if build_running and tables:
            if state.get("waiting") != target:
                note(f"Waiting for the running build to finish before updating to {target[:7]}.")
                state["waiting"] = target
            hold_builds(WORK)
            report_waiting(state, target)
            raise UpdateWaiting(f"{target[:7]} waits for the running build.")
        end_waiting(state)
        subject = git("log", "-1", "--format=%s", target).stdout.strip()
        report.append(f"Updating {head[:7]} -> {target[:7]} ({subject})"
                      + (" beside the running build: the table code is unchanged." if build_running else "."))
        if tables:
            stop_watcher()
        outcome, safe = apply_update(head, target, report, changed)
        if not safe:
            state["move_back_to"] = head
            hold_builds(WORK)
            save_state(state)
        record_outcome(state, target, outcome, report, tables)
        if not safe:
            save_state(state)
            write_report(report)
            return
        restart = outcome == KEPT and bool(SERVICE_CODE & set(changed))
    end_waiting(state)
    release_builds(WORK)
    deploy_if_needed(dest, state, report)
    if report:
        write_report(report)
    save_state(state)
    if restart:
        raise ServiceCodeChanged(f"{git('rev-parse', '--short', 'HEAD').stdout.strip()} changed the service's code")


def deploy_if_needed(dest: Path, state: UpdateState, report: list[str]) -> None:
    """Run deploy.ps1 when the installed addon differs from the checkout's, and say so in report, service.log and
    the game's health table."""
    differ = addon_differs(dest)
    if differ:
        ok, tail = deploy(dest)
        still = addon_differs(dest) if ok else differ
        if ok and still:
            # deploy.ps1 finished, yet the installed addon still differs: on 17 December a service running code
            # older than its checkout compared the .toc without a newly generated table and deployed every minute.
            ok, tail = False, f"the installed addon still differs ({', '.join(still[:6])})"
        elif ok:
            # deploy.ps1 ends with a listing of the installed files, so its last line names one file, not a result.
            tail = "the installed addon matches the checkout"
        # deploy.ps1 runs again at every check while the addon differs; the same failure is reported once.
        if ok or state.get("deploy_failed") != tail:
            report.append(f"deploy.ps1 {'copied' if ok else 'failed for'} the addon ({', '.join(differ[:6])}"
                          f"{' ...' if len(differ) > 6 else ''}): {tail}")
            note(f"deploy.ps1 {'ok' if ok else 'failed'}: {tail}")
            health("update", ok, "Copied the addon; /reload loads it." if ok else f"deploy.ps1 failed: {tail}")
        if ok:
            state.pop("deploy_failed", None)
        else:
            state["deploy_failed"] = tail
    elif state.pop("deploy_failed", None):
        # A failure recorded by an older service whose comparison counted a line deploy.ps1 adds (## X-Build) as a
        # difference: the addon matches now, so the game's warning is cleared.
        note("deploy.ps1 ok: the installed addon matches the checkout")
        health("update", True, "The installed addon matches the checkout.")


class Watcher:
    """fpl_refresh.py --watch as a child process, restarted when it stops."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen[bytes] | None = None
        self.started = 0.0
        self.quick_exits = 0
        self.wait_until = 0.0

    def start(self) -> None:
        log = WORK / "watcher.log"
        trim(log)
        out = log.open("ab")
        self.proc = subprocess.Popen([PY, str(ROOT / "pipeline" / "fpl_refresh.py"), "--watch"], cwd=ROOT,
                                     stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        out.close()
        write_pid("watcher.pid", self.proc.pid)
        self.started = time.monotonic()
        note(f"Watcher started (process {self.proc.pid}).")

    def stop(self) -> None:
        """Stop the watcher with the scripts its build runs. On Windows the venv's python.exe starts the base
        interpreter as a child, and the build's scripts are that child's children, so the whole tree is ended."""
        if self.proc and self.proc.poll() is None:
            if os.name == "nt":
                kill_tree(self.proc.pid)
            self.proc.terminate()
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def keep_running(self, now: float) -> None:
        """Start the watcher if it isn't running. One that exits within a minute waits 1, 2, 4 ... 30 minutes."""
        if self.proc and self.proc.poll() is None:
            return
        if self.proc:
            code = self.proc.returncode
            self.quick_exits = self.quick_exits + 1 if now - self.started < 60 else 0
            delay = min(60 * 2 ** (self.quick_exits - 1), 1800) if self.quick_exits else 0
            note(f"Watcher stopped with exit code {code}; see watcher.log."
                 + (f" Next start in {delay // 60} min." if delay else ""))
            self.proc = None
            self.wait_until = now + delay
        if now >= self.wait_until:
            self.start()


class UsageMeter:
    """tools/usage_meter.py record every USAGE_S seconds: the Claude and Codex meters for the coordinator's pacing
    (workflow/COORDINATOR.md). A separate process, so a hung CLI never holds up updates or the watcher; a reading
    still running when the next is due is left to finish and that turn is skipped."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen[bytes] | None = None
        self.last = -float(USAGE_S)

    def keep_reading(self, now: float) -> None:
        if now - self.last < USAGE_S or (self.proc and self.proc.poll() is None):
            return
        self.last = now
        if not (ROOT / "tools" / "usage_meter.py").exists():
            return
        try:
            self.proc = subprocess.Popen([PY, str(ROOT / "tools" / "usage_meter.py"), "record"], cwd=ROOT,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         creationflags=NO_WINDOW)
        except OSError as exc:
            note(f"Usage meter did not start: {exc}")


def kill_tree(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW,
                       timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def write_pid(name: str, pid: int) -> None:
    try:
        (WORK / name).write_text(str(pid), encoding="ascii")
    except OSError:
        pass


def gave_way() -> bool:
    """Whether an installed version owns the PC now. When the files can't be read the service goes on and asks again at its
    next pass; ownership.permit() asks before every change of a result too."""
    try:
        return not locations.publisher()
    except OSError as exc:
        note(f"Cannot read who publishes results: {exc}")
        return False


def serve(update_code: bool = True) -> int:
    """Run until the process ends, or return RESTART after an update to the service's own code: every CHECK_S
    seconds look for new code on the upstream branch (update), keep the refresh watcher running, and write the
    health heartbeat for the game. A failed update check is logged and retried; a busy checkout is retried in two
    minutes, or in LOOP_S while an update waits for the build. Returns NOT_OWNER when the PC belongs to an installed
    version: only tools/install-refresh-task.ps1 gives it back to the checkout."""
    if not locations.publisher():
        note("The installed versions own this PC; the checkout's service does not run.")
        return NOT_OWNER
    lower_priority()
    try:
        with only_service():
            return serve_alone(update_code)
    except BlockingIOError as exc:
        note(f"Not started: {exc}.")
        return 1


@contextmanager
def only_service() -> Iterator[None]:
    """Be the only service of this data folder, with no watcher left from another. A service or watcher that is still there
    is ended. BlockingIOError when it can't be: the locks, which the system releases when their holder ends, are the only
    proof that it did."""
    with child_process.alone(WORK / "service.lock"):
        write_pid("service.pid", os.getpid())       # first, so that the installer can end a service that waits here
        with child_process.alone(WORK / child_process.WATCHER_LOCK):
            pass
        if not child_process.end_children_with_this_process() and os.name == "nt":
            note("Windows refused a job object: what this service starts can outlive it.")
        yield


def clear_problem() -> None:
    """Delete the launcher's message that no service runs. Every check tries it, because Windows refuses while a program
    in which a person reads the message holds the file."""
    try:
        (WORK / PROBLEM).unlink(missing_ok=True)
    except OSError:
        pass


def serve_alone(update_code: bool) -> int:
    """serve() once no other service or watcher is there."""
    note("Service started.")
    sv = saved_variables()
    dest = table_install.addon_dir(sv)
    state = load_state()
    watcher = Watcher()
    heartbeat = service_health.Heartbeat()
    meter = UsageMeter()
    last_check: float = -CHECK_S
    while True:
        now = time.monotonic()
        if gave_way():
            note("An installed version owns this PC now; the checkout's service ends.")
            watcher.stop()
            return NOT_OWNER
        if now - last_check >= CHECK_S:
            last_check = now
            clear_problem()
            try:
                if update_code:
                    update(dest, state, watcher.stop)
            except ServiceCodeChanged as exc:
                note(f"Restarting: {exc}.")
                watcher.stop()
                for name in ("service.pid", "watcher.pid"):   # a later process may reuse these numbers
                    (WORK / name).unlink(missing_ok=True)
                return RESTART
            except UpdateWaiting:
                last_check = now - CHECK_S + LOOP_S          # look again in 30 s: update as the build ends
            except RefreshBusy:
                last_check = now - CHECK_S + LOOP_S * 4      # look again in two minutes
            except Exception as exc:                         # keep the watcher going after any failure
                note(f"Update check failed ({type(exc).__name__}): {exc}")
        if not state.get("move_back_to"):
            watcher.keep_running(time.monotonic())
        heartbeat.beat(WORK, sv)
        meter.keep_reading(time.monotonic())
        time.sleep(LOOP_S)


def supervise(args: list[str], wait: Callable[[float], None] = time.sleep) -> None:
    """The scheduled task's process: run the service as a child (--child) and start it again when it ends, at once
    after a RESTART for new code, after CRASH_WAIT_S otherwise. Only this loop stays on the code it started with,
    so it is kept small. Returns when the PC belongs to an installed version."""
    while True:
        try:
            code = subprocess.run([PY, str(ROOT / "pipeline" / "fpl_service.py"), "--child", *args], cwd=ROOT,
                                  creationflags=NO_WINDOW).returncode
        except OSError as exc:
            code = None
            note(f"Cannot start the service: {exc}")
        if code == NOT_OWNER:
            return
        if code != RESTART:
            note(f"Service stopped with exit code {code}; starting it again in {CRASH_WAIT_S} s.")
            wait(CRASH_WAIT_S)
