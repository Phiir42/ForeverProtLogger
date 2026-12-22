"""The PC service of an installed version (versions.py), started by service_launcher.py: `version_service.py <service
folder>`.

A version gets the right to publish in three stages. First the service ends what an earlier one left running, takes the
service lock and checks that this version can use the PC's settings and recorded history. Then it starts the watcher,
`fpl_refresh.py --watch`, and waits until that has completed TRIAL_PASSES passes of its loop; without the right to
publish these build nothing. Only then is the version confirmed and, between two builds, named in
inputs/auto/publisher. Tables, the addon, history and paired files are written by the named version alone, so a version
that was rejected or never confirmed changes nothing, and neither does a build left over from another version. The
version counts as installed (the mark `proven`) once its watcher has published for STEADY_S. When its watcher keeps
stopping instead, the version rests and the one before it runs.

The service keeps the watcher running, copies the addon into the game when the installed one differs, and looks
for new commits every CHECK_S seconds. A new commit whose GitHub checks passed is installed as a separate version while
the watcher goes on (versions.install). When version_marks.pick() names another version, the service waits for a
running build to end, stops the watcher and leaves with HANDOVER, and the launcher starts that version.

Events go to inputs/auto/service.log, the latest update attempt to inputs/auto/last-update.md."""
import argparse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import sys
import time

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import pc_service as service
from pipeline import destinations, history_restore, locations, ownership, service_health, table_install, version_marks, versions
from pipeline.checkout_lock import PULSE, RefreshBusy, checkout_lock, hold_builds, release_builds
from pipeline.generated import write_atomic
from pipeline.pc_service import UpdateState, git, health, last_line, note
from pipeline.version_marks import HANDOVER, STEADY_S, STOPPED, UP, marked, only_one, pick, put_mark

VERSION = locations.CODE.parent
WORK = locations.WORK
HOME = locations.HOME
STATE = "version-state.json"    # what was already reported; losing it repeats a message and nothing else
LOCK_WAIT_S = 30
CHECK_LIMIT_S = 200             # with TRIAL_LIMIT_S and LOCK_WAIT_S below service_launcher.START_LIMIT_S
TRIAL_PASSES = 3                # a judgement: passes are 15 to 30 s apart, so the watcher has run its loop and waited twice
TRIAL_LIMIT_S = 180
PIP_LIMIT_S = 900
LOOK_AGAIN_S = 600


class NotStarted(Exception):
    """This version can't run here now."""


def check() -> None:
    """Raise NotStarted unless this version is whole and can use the PC's settings and data. Writes nothing."""
    problem = versions.damage(VERSION) or destinations.problem(table_install.addon_dir(service.saved_variables()))
    if problem:
        raise NotStarted(problem)
    done = service.run([service.PY, str(locations.CODE / "pipeline" / "fpl_refresh.py"), "--check"], CHECK_LIMIT_S)
    if done.returncode != 0:
        raise NotStarted(last_line(done))


class Watcher(service.Watcher):
    """The watcher of this version, with a count of its successive failures: exits with an error within STEADY_S. A
    watcher that hangs is stopped and counts as one."""

    def __init__(self) -> None:
        super().__init__()
        self.failures = 0
        self.silent_since: float | None = None

    def hangs(self, now: float) -> bool:
        """Whether no pass of the watcher's loop ended for STEADY_S although no build held the refresh lock."""
        try:
            with checkout_lock(WORK):
                quiet = time.time() - (WORK / PULSE).stat().st_mtime > 2 * service.CHECK_S
        except RefreshBusy:
            quiet = False
        except OSError:
            quiet = True
        if not quiet or self.silent_since is None:
            self.silent_since = now if quiet else None
        return self.silent_since is not None and now - max(self.silent_since, self.started) > STEADY_S

    def keep_running(self, now: float) -> None:
        if self.proc and self.proc.poll() is None and self.hangs(now):
            note(f"The watcher did nothing for {STEADY_S // 60} min and was stopped.")
            proc, self.silent_since = self.proc, None
            self.stop()
            self.proc = proc
            self.started = now                      # so that it counts as a failure
        if self.proc and self.proc.poll() is not None:
            if now - self.started >= STEADY_S:
                self.failures = 0
            elif self.proc.returncode != 0:         # it ends with 0 when the pairing settings changed
                self.failures += 1
                health("update", False, f"The watcher of {VERSION.name.partition('-')[2][:7]} stopped "
                       f"(failures in a row: {self.failures}). See watcher.log.")
        super().keep_running(now)

    def runs(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def trial(self, wait: Callable[[float], None] = time.sleep) -> None:
        """Start the watcher. Raise NotStarted unless it completes TRIAL_PASSES passes of its loop."""
        pulse = WORK / PULSE
        pulse.unlink(missing_ok=True)
        self.start()
        end = time.monotonic() + TRIAL_LIMIT_S
        while self.runs():
            if pulse.exists() and pulse.stat().st_size >= TRIAL_PASSES:
                return
            if time.monotonic() > end:
                raise NotStarted(f"its watcher did not get through {TRIAL_PASSES} passes in {TRIAL_LIMIT_S} s")
            wait(0.5)
        assert self.proc is not None
        raise NotStarted(f"its watcher stopped with exit code {self.proc.returncode}; see watcher.log")


class Follower:
    """Keep the person's own checkout at the installed commit: a fast-forward and nothing else, only when it can't
    disturb local work. The service doesn't depend on it."""

    def __init__(self, settings: versions.Settings) -> None:
        self.settings = settings
        self.said: str | None = None
        self.next_at = self.packages_at = 0.0

    def checkout(self, *args: str) -> str:
        return versions.must(versions.git(self.settings.home, "--no-optional-locks", *args), f"git {args[0]} failed there")

    def obstacle(self, commit: str) -> str | None:
        """Why the checkout is left where it is; None when it can advance."""
        home, branch = self.settings.home, f"refs/heads/{self.settings.branch}"
        ref = versions.git(home, "symbolic-ref", "-q", "HEAD").stdout.strip()
        follows = self.checkout("for-each-ref", "--format=%(upstream:remotename) %(upstream:remoteref)", ref) if ref else ""
        remote, _, merge = follows.partition(" ")
        if merge != branch or versions.git(home, "remote", "get-url", remote).stdout.strip() != self.settings.url:
            return f"it is not on a branch that follows {self.settings.branch}"
        folder = Path(self.checkout("rev-parse", "--absolute-git-dir"))
        busy = [name for name in ("index.lock", "HEAD.lock", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG",
                                  "rebase-merge", "rebase-apply") if (folder / name).exists()]
        if busy:
            return f"git is at work in it ({', '.join(busy)})"
        changed = self.checkout("status", "--porcelain", "--untracked-files=no")
        if changed:
            return "tracked files have local changes"
        self.checkout("fetch", "--quiet", remote)
        if versions.git(home, "merge-base", "--is-ancestor", "HEAD", commit).returncode != 0:
            return "it has commits that the installed version lacks"
        return None

    def follow(self) -> None:
        """Advance the checkout, then its own packages. Says once why it can't, and looks again after LOOK_AGAIN_S."""
        if time.time() < self.next_at:
            return
        try:
            commit = git("rev-parse", "HEAD").stdout.strip()
            head = self.checkout("rev-parse", "HEAD")
            if head != commit:
                if versions.git(self.settings.home, "merge-base", "--is-ancestor", commit, "HEAD").returncode == 0:
                    return                      # someone pulled a commit that is not installed yet
                problem = self.obstacle(commit)
                if problem:
                    return self.say(f"Left {self.settings.home} at {head[:7]}: {problem}.")
                self.checkout("merge", "--ff-only", "--quiet", commit)
                note(f"Advanced {self.settings.home} to {commit[:7]}.")
            self.packages()
            self.said = None
        except (versions.Failed, OSError) as exc:
            self.say(f"Left {self.settings.home} as it is: {exc}.")

    def say(self, message: str) -> None:
        if message != self.said:
            self.said = message
            note(message)
        self.next_at = time.time() + LOOK_AGAIN_S

    def packages(self) -> None:
        """Install the checkout's locked packages into its own .venv when they changed. The developer's other packages
        stay. A failure is tried again after RETRY_LATER_S."""
        env = self.settings.home / ".venv"
        lock = self.settings.home / versions.LOCK
        stamp = env / ".fpl-installed-lock"
        if not versions.env_python(env).is_file():
            return
        wanted = hashlib.sha256(lock.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if stamp.is_file() and stamp.read_text(encoding="utf-8") == wanted or time.time() < self.packages_at:
            return
        self.packages_at = time.time() + versions.RETRY_LATER_S
        versions.must(versions.call([str(versions.env_python(env)), "-m", "pip", "install", "--quiet", "--require-hashes",
                                     "-r", str(lock)], PIP_LIMIT_S, self.settings.home), "pip install failed")
        write_atomic(stamp, wanted)


class Updates:
    """Looking for a new commit and installing it as a version."""

    def __init__(self, base: Path, settings: versions.Settings, state: UpdateState) -> None:
        self.base, self.settings, self.state = base, settings, state
        self.not_before = 0.0

    def found(self) -> tuple[str, str] | str | None:
        """(this version's commit, the branch's commit) when the branch has a commit to install; None when it has none, or
        the text of what holds it back."""
        try:
            target = versions.fetch(self.base, self.settings)
        except (versions.Failed, OSError) as exc:
            return str(exc)
        head = git("rev-parse", "HEAD").stdout.strip()
        if not head:
            return "cannot read this version's commit"
        if head == target or versions.wait_reason(self.base, target, time.time()):
            return None
        repo = versions.repository(self.base)
        if versions.git(repo, "merge-base", "--is-ancestor", head, target).returncode != 0:
            return f"the branch no longer contains the installed commit {head[:7]}; install by hand"
        if service.skipped(self.state, target):
            return None
        names = [service.required_names(versions.git(repo, "show", f"{commit}:{service.REQUIRED_CHECKS}"))
                 for commit in (head, target)]
        lists = [listed for listed in names if listed is not None]
        waits = service.ci_result(self.settings.url, target, set().union(*lists) if lists else None)
        return waits if waits else (head, target)

    def look(self) -> None:
        """One check. Whatever fails here leaves the running version, its watcher and the data alone."""
        if time.time() < self.not_before:
            return
        found = self.found()
        if isinstance(found, str):
            if found.startswith(service.CI_FAILED):
                self.state["ci_failed"], self.state["ci_failed_at"] = found.split()[3], time.time()
            if self.state.get("blocked") != found:
                note(f"No update: {found}")
                self.state["blocked"] = found
            return service.report_blocked(self.state, found)
        self.state.pop("blocked", None)
        service.report_blocked(self.state, None)
        if found:
            self.install(*found)

    def install(self, head: str, target: str) -> None:
        repo = versions.repository(self.base)
        subject = versions.git(repo, "log", "-1", "--format=%s", target).stdout.strip()
        report = [f"Update {head[:7]} -> {target[:7]} ({subject})."]
        short = target[:7]
        try:
            diff = versions.must(versions.git(repo, "diff", "-z", "--no-renames", "--name-only", head, target),
                                 "Cannot list the changed files")
            versions.install(self.base, target, [name for name in diff.split("\0") if name], self.settings, report)
            note(f"Installed {short}; it runs next.")
        except versions.Rejected as exc:
            report.append(str(exc))
            note(f"Update to {short} not kept: its tests failed; see last-update.md")
            health("update", False, f"Update to {short} failed its tests on the PC; the PC keeps the code it had. "
                   "See last-update.md.", commit=short)
        except (versions.Failed, OSError) as exc:
            self.not_before = time.time() + versions.RETRY_S        # also when no folder could record the attempt
            report.append(f"Not installed: {exc}. The service tries again.")
            note(f"Update to {short} failed outside its tests: {exc}")
            if len(versions.of_commit(self.base, target)) >= 3:
                health("update", False, f"Update to {short} keeps failing: {exc}", commit=short)
        service.write_report(report)


def take_over() -> bool:
    """Bring the history files to this version's format and name this version the publisher. No build can run
    meanwhile, so none sees the one without the other, and no process of the version before can write any more
    (ownership.py). False while another process holds one of the two locks, and after the checkout's service claimed the
    PC."""
    try:
        with checkout_lock(WORK), ownership.changing():
            if (WORK / locations.STOPPED).exists():
                return False
            for line in history_restore.prepare(WORK):
                note(line)
            if not locations.publisher(locations.CODE):
                write_atomic(WORK / locations.PUBLISHER, VERSION.name)
        return True
    except RefreshBusy:
        return False
    except ownership.Busy as exc:
        note(f"Cannot take over: {exc}")
        service.end_stale(ownership.LOCK, "publishing process")
        return False


def give_way(base: Path, watcher: service.Watcher, state: UpdateState) -> bool:
    """When another version should run: stop the watcher between two builds and return True. The watcher begins no new
    build meanwhile (hold_builds)."""
    now = time.time()
    following = pick(base, now, version_marks.skipped(base, now))
    if following is None or following == VERSION:
        if state.get("waiting_since"):
            service.end_waiting(state)
            release_builds(WORK)
        return False
    hold_builds(WORK)
    try:
        with checkout_lock(WORK):
            watcher.stop()
    except RefreshBusy:
        service.report_waiting(state, following.name.partition("-")[2])
        return False
    service.end_waiting(state)
    release_builds(WORK)
    note(f"Handing over to {following.name}.")
    return True


def rest(base: Path, watcher: Watcher) -> None:
    """Let the version before run when this one's watcher keeps stopping, or stopped once before the version was proven.
    With no other version that may run, the fault is probably outside the versions, and this one goes on starting its
    watcher."""
    now = time.time()
    skipped = version_marks.skipped(base, now)
    if watcher.failures >= (version_marks.MAX_STARTS if marked(VERSION, "proven") else 1) and any(
            v != VERSION and v not in skipped and marked(v, "confirmed") and version_marks.may_run(v, now) for v in version_marks.versions(base)):
        put_mark(VERSION, "resting")
        note(f"The watcher of {VERSION.name} failed; its failures in a row: {watcher.failures}.")


def report_unstarted(base: Path, state: UpdateState) -> None:
    """Say in service.log and in the game, once, that this version runs because a newer one doesn't start or keeps
    stopping."""
    newer = next((v for v in version_marks.versions(base) if marked(v, "ready") and not marked(v, "rejected")), VERSION)
    if version_marks.number(newer) <= version_marks.number(VERSION):
        state.pop("not_started", None)
    elif state.get("not_started") != newer.name:
        state["not_started"] = newer.name
        short = newer.name.partition("-")[2][:7]
        note(f"{newer.name} does not keep running; {VERSION.name} runs. The newer one is tried again every "
             f"{version_marks.REST_S // 3600} h.")
        health("update", False, f"Update {short} does not keep running; the PC uses the version it had. See service.log.",
               commit=short)


def deploy(dest: Path, state: UpdateState) -> None:
    locations.require_publisher()
    report: list[str] = []
    service.deploy_if_needed(dest, state, report)
    if report:
        service.write_report(report)
        if not marked(VERSION, "proven") and "deploy_failed" not in state:
            short = VERSION.name.partition("-")[2][:7]
            health("update", True, f"Trying update {short}. Its addon is copied; /reload loads it.", commit=short)


def attempt(part: Callable[..., None], *args: object) -> None:
    """One part of a check. Its failure is logged and holds back neither the other parts nor the watcher."""
    try:
        part(*args)
    except Exception as exc:
        note(f"{part.__name__} failed ({type(exc).__name__}): {exc}")


def serve(base: Path, settings: versions.Settings, watcher: Watcher, wait: Callable[[float], None] = time.sleep) -> int:
    """The service after its version is confirmed. Returns HANDOVER when another version should run,
    STOPPED when none may."""
    sv = service.saved_variables()
    dest = table_install.addon_dir(sv)
    state = service.load_state(WORK / STATE)
    heartbeat, meter = service_health.Heartbeat(), service.UsageMeter()
    follower, updates = Follower(settings), Updates(base, settings, state)
    commit = VERSION.name.partition("-")[2][:7]
    publishes = False
    since = 0.0
    last_check = float("-inf")
    while True:
        now = time.monotonic()
        if (WORK / locations.STOPPED).exists():
            release_builds(WORK)
            return STOPPED
        if not publishes:
            hold_builds(WORK)
            publishes, since = take_over(), now
            if publishes:
                watcher.keep_running(now)
                if watcher.runs():
                    attempt(deploy, dest, state)    # the first tables follow the addon that reads them
                release_builds(WORK)
                attempt(report_unstarted, base, state)
        if publishes:
            watcher.keep_running(now)
            attempt(rest, base, watcher)
            if watcher.runs() and watcher.silent_since is None and now - max(since, watcher.started) >= STEADY_S:
                new = not marked(VERSION, "proven")
                if new:
                    attempt(put_mark, VERSION, "proven")
                    new = marked(VERSION, "proven")
                if new:
                    note(f"{VERSION.name} works.")
                if new or watcher.failures:
                    health("update", True, f"Installed {commit}." if new else "The watcher runs again.", commit=commit)
                watcher.failures = 0
            if give_way(base, watcher, state):
                return HANDOVER
        if publishes and now - last_check >= service.CHECK_S:
            last_check = now
            if watcher.runs():
                attempt(deploy, dest, state)
            if marked(VERSION, "proven"):       # until then the service may go back to the version before
                attempt(follower.follow)
                attempt(versions.clean, base, VERSION)
            if settings.update:
                attempt(updates.look)
            service.save_state(state, WORK / STATE)
        heartbeat.beat(WORK, sv)
        meter.keep_reading(time.monotonic())
        wait(service.LOOP_S)


@contextmanager
def service_lock() -> Iterator[None]:
    """Hold inputs/auto/service.lock: one service at a time. Waits for one that is ending."""
    end = time.monotonic() + LOCK_WAIT_S
    while True:
        lock = only_one(WORK / "service.lock")
        try:
            lock.__enter__()
            break
        except BlockingIOError:
            if time.monotonic() > end:
                raise NotStarted("another service still runs") from None
            time.sleep(1)
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def start(base: Path) -> int:
    settings = versions.load_settings(base)
    if locations.CODE == HOME or not HOME.samefile(settings.home):
        raise NotStarted(f"{locations.HOME_FILE} does not name {settings.home}")
    if (WORK / locations.STOPPED).exists():
        return STOPPED
    problem = destinations.service_problem(base)
    if problem:
        raise NotStarted(problem)
    for name, what in (("service.pid", "service"), ("watcher.pid", "watcher")):
        if not service.end_stale(name, what):
            raise NotStarted(f"the previous {what} still runs and can't be stopped")
    with service_lock():
        service.write_pid("service.pid", os.getpid())
        check()
        watcher = Watcher()
        try:
            if not locations.publisher(locations.CODE):
                watcher.trial()
            if not marked(VERSION, "confirmed"):
                put_mark(VERSION, "confirmed")
            write_atomic(base / UP, str(os.getpid()))
            note(f"Service started: {VERSION.name}.")
            return serve(base, settings, watcher)
        finally:
            watcher.stop()
            if not (WORK / locations.STOPPED).exists():     # else the file is the restored service's
                (WORK / "watcher.pid").unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", type=Path, help="the service folder")
    ap.add_argument("--check", action="store_true", help="say whether this version could run; change nothing")
    args = ap.parse_args()
    service.lower_priority()
    try:
        if args.check:
            check()
            return
        sys.exit(start(args.base.resolve()))
    except NotStarted as exc:
        print(exc)
        if not args.check:
            note(f"{VERSION.name} did not start: {exc}")
        sys.exit(1)
    except Exception as exc:
        note(f"{VERSION.name} stopped: {type(exc).__name__}: {exc}")
        raise


if __name__ == "__main__":
    main()
