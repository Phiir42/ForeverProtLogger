"""Keep the background refresh running and this checkout current, with nobody at the PC.

The scheduled task from tools/install-refresh-task.ps1 starts this script at Windows logon. It runs
`fpl_refresh.py --watch` as a child process and starts it again if it stops. Every CHECK_S seconds it fetches the
checkout's upstream branch. A fast-forward that passes FAST_TESTS is kept; a failing one is undone and that commit is
not tried again. When the installed addon differs from the checkout's, tools/deploy.ps1 copies it, also while the
game runs: the client reads the addon's files, its .toc included, at each /reload, so the next /reload loads the
update. After a code change the watcher restarts on the new code, and because its saved state names the code
revision (fpl_refresh.code_revision) it rebuilds the tables from the current save.

The process and its children run below normal priority. Events go to inputs/auto/service.log and the latest
update attempt to inputs/auto/last-update.md.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import yaml

from checkout_lock import RefreshBusy, checkout_lock

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "inputs" / "auto"
PY = re.sub(r"pythonw(\.exe)?$", r"python\1", sys.executable)   # child output goes to a file; pythonw has none
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BELOW_NORMAL = 0x4000            # BELOW_NORMAL_PRIORITY_CLASS; child processes inherit it
LOOP_S = 30                      # seconds between looks at the watcher
CHECK_S = 300                    # seconds between fetches of the upstream branch
FETCH_TIMEOUT_S = 300
TEST_TIMEOUT_S = 900
LOCK_WAIT_S = 60                 # seconds to wait for the lock after stopping the watcher's build
LOG_BYTES = 256 * 1024           # service.log and watcher.log are cut to their newest half past this size
# The tests an update must pass on this PC: the refresh, the table loader, deploy.ps1 and the addon in the mock.
# They take about 35 s; the full suite runs on GitHub for every pull request.
FAST_TESTS = ("tests.test_fpl_refresh", "tests.test_fpl_refresh_reliability", "tests.test_score_pipeline",
              "tests.test_deploy", "tests.test_load_order", "tests.test_addon", "tests.test_rotation_display",
              "tests.test_workarounds", "tests.test_fpl_service")
REQUIREMENTS = ("pipeline/requirements.txt", "tests/requirements-test.txt")
TABLES = {"ItemScoreData.lua", "RotationData.lua", "AdviceData.lua"}   # lines deploy.ps1 adds to the toc


def note(message, log=None):
    """Append a timestamped line to service.log, keeping the newest half once it passes LOG_BYTES."""
    log = log or WORK / "service.log"
    try:
        WORK.mkdir(parents=True, exist_ok=True)
        trim(log)
        with log.open("a", encoding="utf-8") as out:
            out.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
    except OSError:
        pass


def trim(path):
    try:
        if path.stat().st_size > LOG_BYTES:
            data = path.read_bytes()[-LOG_BYTES // 2:]
            path.write_bytes(data[data.find(b"\n") + 1:])
    except OSError:
        pass


def lower_priority():
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), BELOW_NORMAL)
    else:
        try:
            os.nice(5)
        except OSError:
            pass


def git(*args, timeout=120):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, env=env,
                              creationflags=NO_WINDOW, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(["git", *args], 1, "", f"git {args[0]} stopped after {timeout} s")


def last_line(result):
    lines = (result.stdout + result.stderr).strip().splitlines()
    return lines[-1] if lines else f"exit code {result.returncode}"


def pending():
    """(head, target) when the upstream branch is ahead of HEAD by a fast-forward, None when up to date, or a str
    saying why the checkout can't be updated."""
    upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if upstream.returncode != 0 or "/" not in upstream.stdout:
        return "the checkout's branch has no upstream branch"
    remote, branch = upstream.stdout.strip().split("/", 1)
    fetched = git("fetch", "--quiet", remote, branch, timeout=FETCH_TIMEOUT_S)
    if fetched.returncode != 0:
        return f"fetch failed: {last_line(fetched)}"
    head = git("rev-parse", "HEAD").stdout.strip()
    target = git("rev-parse", "@{u}").stdout.strip()
    if not head or not target:
        return "cannot read HEAD or the upstream branch"
    if head == target:
        return None
    if git("merge-base", "--is-ancestor", head, target).returncode != 0:
        return f"HEAD {head[:7]} has commits the upstream branch lacks; update by hand"
    dirty = git("status", "--porcelain", "--untracked-files=no").stdout.split("\n")
    dirty = [line[3:] for line in dirty if line.strip()]
    if dirty:
        return f"local changes in {', '.join(dirty[:5])}; commit or discard them"
    return head, target


def load_state(path=None):
    try:
        return json.loads((path or WORK / "update-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state, path=None):
    path = path or WORK / "update-state.json"
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        note(f"Cannot write {path.name}: {exc}")


def run(cmd, timeout):
    try:
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=NO_WINDOW,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", f"stopped after {timeout} s")


def apply_update(head, target, report):
    """Fast-forward to target and run FAST_TESTS. A failure moves HEAD back to head. Returns True when kept."""
    changed = git("diff", "--name-only", head, target).stdout.split()
    merged = git("merge", "--ff-only", "--quiet", target)
    if merged.returncode != 0:
        report.append(f"Fast-forward failed: {last_line(merged)}")
        return False
    if any(name in changed for name in REQUIREMENTS):
        args = [PY, "-m", "pip", "install", "--quiet"]
        for name in REQUIREMENTS:
            args += ["-r", name]
        installed = run(args, TEST_TIMEOUT_S)
        report.append(f"Requirements changed; pip install {'ok' if installed.returncode == 0 else 'failed'}: "
                      f"{last_line(installed)}")
    started = time.monotonic()
    tests = run([PY, "-m", "unittest", *FAST_TESTS], TEST_TIMEOUT_S)
    tail = (tests.stdout + tests.stderr).strip().splitlines()
    report.append(f"Fast tests {'passed' if tests.returncode == 0 else 'failed'} "
                  f"({time.monotonic() - started:.0f} s): {' / '.join(tail[-3:])}")
    if tests.returncode == 0:
        if {"pipeline/fpl_service.py", "pipeline/checkout_lock.py"} & set(changed):
            report.append("This service's own code changed. It runs the new version after the next Windows logon "
                          "or tools/install-refresh-task.ps1.")
        return True
    report += ["", "```", *tail[-40:], "```"]
    back = git("reset", "--keep", head)
    report.append(f"Moved back to {head[:7]}" if back.returncode == 0 else
                  f"Could not move back to {head[:7]}: {last_line(back)}")
    return False


def saved_variables():
    with (ROOT / "config" / "constants.yaml").open(encoding="utf-8") as f:
        return yaml.safe_load(f)["paths"]["saved_variables"]


def addon_dest(sv):
    """<game>/WTF/Account/<account>/SavedVariables/<file> -> <game>/Interface/AddOns/ForeverProtLogger."""
    return Path(sv).parents[4] / "Interface" / "AddOns" / "ForeverProtLogger"


def toc_lines(text):
    return [line.rstrip() for line in text.splitlines() if line.strip()]


def addon_differs(dest, source=None):
    """The names of the files deploy.ps1 copies that are missing or different in dest. The installed toc is
    compared without the table lines deploy.ps1 adds."""
    source = source or ROOT / "addon" / "ForeverProtLogger"
    toc = (source / "ForeverProtLogger.toc").read_text(encoding="utf-8-sig")
    files = [line.strip() for line in toc.splitlines() if re.match(r"^[^#\s].*\.(lua|xml)$", line.strip())]
    if (source / "Bindings.xml").is_file():
        files.append("Bindings.xml")
    differ = []
    try:
        installed = (dest / "ForeverProtLogger.toc").read_text(encoding="utf-8-sig")
        if [line for line in toc_lines(installed) if line not in TABLES] != toc_lines(toc):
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


def deploy(dest):
    shell = "powershell"
    result = run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "deploy.ps1"),
                  "-Destination", str(dest)], 300)
    return result.returncode == 0, last_line(result)


def write_report(report):
    stamp = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}"
    try:
        tmp = WORK / "last-update.tmp"
        tmp.write_text(f"# Code update, {stamp}\n\n" + "\n".join(report) + "\n", encoding="utf-8")
        os.replace(tmp, WORK / "last-update.md")
    except OSError as exc:
        note(f"Cannot write last-update.md: {exc}")


def update(dest, state, stop_watcher):
    """One update check under the checkout lock, which also keeps the watcher from starting a build. Calls
    stop_watcher before the checkout changes, so the next watcher runs the new code.

    While the watcher holds the lock and a fast-forward is waiting, the watcher's build runs on code the update
    replaces, and the new watcher builds the tables again, so that build is stopped. Without this the update
    waits for a moment when no build runs, and a save that comes before each build finishes starts a new build
    and holds the lock again. Raises RefreshBusy when the lock is still held LOCK_WAIT_S after the watcher stopped
    (a refresh started by hand), or when no update is waiting."""
    try:
        return locked(lambda: checkout_update(dest, state, stop_watcher))
    except RefreshBusy:
        found = pending()                       # fetch changes only remote refs and needs no lock
        if not isinstance(found, tuple) or found[1] == state.get("rejected"):
            raise
    note(f"Stopping the watcher's build to update to {found[1][:7]}.")
    stop_watcher()
    return locked(lambda: checkout_update(dest, state, stop_watcher), LOCK_WAIT_S)


def locked(action, wait_s=0):
    """action() under the checkout lock, trying again every 2 s for up to wait_s seconds while it is held."""
    deadline = time.monotonic() + wait_s
    while True:
        lock = checkout_lock(WORK)
        try:
            lock.__enter__()
        except RefreshBusy:
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)
            continue
        try:
            return action()
        finally:
            lock.__exit__(None, None, None)


def checkout_update(dest, state, stop_watcher):
    """The body of update, run while this process holds the checkout lock."""
    found = pending()
    report = []
    if isinstance(found, str):
        if state.get("blocked") != found:       # say it once, not every CHECK_S
            note(f"No update: {found}")
            state["blocked"] = found
        found = None
    else:
        state.pop("blocked", None)
    if found and found[1] != state.get("rejected"):
        head, target = found
        subject = git("log", "-1", "--format=%s", target).stdout.strip()
        report.append(f"Updating {head[:7]} -> {target[:7]} ({subject}).")
        stop_watcher()
        if apply_update(head, target, report):
            state.pop("rejected", None)
            note(f"Updated to {target[:7]}")
        else:
            state["rejected"] = target
            note(f"Update to {target[:7]} not kept; see last-update.md")
    differ = addon_differs(dest)
    if differ:
        ok, tail = deploy(dest)
        report.append(f"deploy.ps1 {'copied' if ok else 'failed for'} the addon ({', '.join(differ[:6])}"
                      f"{' ...' if len(differ) > 6 else ''}): {tail}")
        note(f"deploy.ps1 {'ok' if ok else 'failed'}: {tail}")
    if report:
        write_report(report)
    save_state(state)


class Watcher:
    """fpl_refresh.py --watch as a child process, restarted when it stops."""

    def __init__(self):
        self.proc = None
        self.started = 0.0
        self.quick_exits = 0
        self.wait_until = 0.0

    def start(self):
        log = WORK / "watcher.log"
        trim(log)
        out = log.open("ab")
        self.proc = subprocess.Popen([PY, str(ROOT / "pipeline" / "fpl_refresh.py"), "--watch"], cwd=ROOT,
                                     stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        out.close()
        try:
            (WORK / "watcher.pid").write_text(str(self.proc.pid), encoding="ascii")
        except OSError:
            pass
        self.started = time.monotonic()
        note(f"Watcher started (process {self.proc.pid}).")

    def stop(self):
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

    def keep_running(self, now):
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


def kill_tree(pid):
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW,
                       timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def end_stale_watcher():
    """Stop the watcher a previous service started, if it outlived that service, with its child processes."""
    try:
        pid = int((WORK / "watcher.pid").read_text(encoding="ascii"))
    except (OSError, ValueError):
        return
    if os.name != "nt":
        return
    try:
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                text=True, creationflags=NO_WINDOW, timeout=60).stdout
        if re.match(r'^"pythonw?\.exe"', listed.strip(), re.IGNORECASE):
            kill_tree(pid)
            note(f"Stopped the previous watcher (process {pid}).")
    except (OSError, subprocess.SubprocessError):
        pass


def serve(update_code=True):
    """Run until the process ends: every CHECK_S seconds look for new code on the upstream branch (update), and keep
    the refresh watcher running. A failed update check is logged and retried; a busy checkout is retried in two
    minutes."""
    lower_priority()
    note("Service started.")
    end_stale_watcher()
    dest = addon_dest(saved_variables())
    state = load_state()
    watcher = Watcher()
    last_check = -CHECK_S
    while True:
        now = time.monotonic()
        if now - last_check >= CHECK_S:
            last_check = now
            try:
                if update_code:
                    update(dest, state, watcher.stop)
            except RefreshBusy:
                last_check = now - CHECK_S + LOOP_S * 4      # look again in two minutes
            except Exception as exc:                         # keep the watcher going after any failure
                note(f"Update check failed ({type(exc).__name__}): {exc}")
        watcher.keep_running(time.monotonic())
        time.sleep(LOOP_S)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-update", action="store_true",
                    help="keep the watcher running but don't pull, test or deploy new code")
    args = ap.parse_args()
    serve(update_code=not args.no_update)


if __name__ == "__main__":
    main()
