"""Disposable Windows checks on public synthetic recordings."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import rehearse as r


def update():
    master, _ = r.prepare("old")
    assert master.startswith("3a94597d")
    r.old_service(master)
    prior = r.sessions()
    merged = r.merge()
    r.taken_by_checkout(merged)
    r.one_service(r.CHECKOUT_RUNS)
    assert r.git(r.ROOT, "rev-parse", "HEAD") == merged
    later = r.push("Exercise the next ordinary checkout update", r.harmless(73))
    r.taken_by_checkout(later)
    r.one_service(r.CHECKOUT_RUNS)
    r.histories_hold(prior)


def paired():
    r.prepare("merged")
    assert r.git(r.ROOT, "rev-parse", "HEAD^{tree}") == r.git(r.UNDER, "rev-parse", r.TESTED + "^{tree}")
    code = """
from pathlib import Path
from pipeline import paired_build as p, fpl_refresh
root = Path.cwd()
work = root / "inputs" / "auto"
box = p.Exchange(root.parent / "trial-transfer", b"a"*32)
identity = dict(code=fpl_refresh.code_revision(), player="A", builder="B")
assert identity["code"]
paths = p.paths_for_player()
def player(previous):
    return p.player_tick(box, identity, paths, work, previous, lambda: None)
version, _ = player(None)
version, _ = player(version)
print(p.builder_tick(box, identity, root.parent / "trial-builder", 4, lambda: None))
_, result = player(version)
print(result)
assert result == "Tables and reports received", result
"""
    result = r.run([r.PYTHON, "-c", code], cwd=r.ROOT, limit=7200, good=False)
    r.say(result.stdout[-500:])
    r.check("a real paired build installs its reply", result.returncode == 0, result.stderr[-1300:])
    r.tables_are_whole()


def watcher():
    r.prepare("merged")
    watcher = [r.PYTHON, r.ROOT / "pipeline" / "fpl_refresh.py", "--watch", "--interval", "1"]
    with (r.ROOT / "watcher.out").open("w") as out:
        process = subprocess.Popen(watcher, cwd=r.ROOT, stdout=out, stderr=out)
        lock = r.WORK / "watcher.lock"
        r.wait("watcher holds its lock", lambda: lock.exists() and int(lock.read_bytes()[:20]) > 0, 60)
        pid = int(lock.read_bytes()[:20])
        start = time.monotonic()
        second = r.run(watcher, cwd=r.ROOT, limit=40, good=False)
        r.check(f"second watcher refused after {time.monotonic()-start:.1f} s",
                second.returncode != 0 and "BlockingIOError" in second.stderr and process.poll() is None, second.stderr[-500:])
        def processes():
            raw = r.shell("ConvertTo-Json -Compress @(Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Select-Object ProcessId,ParentProcessId,CommandLine)")
            return {row["ProcessId"]: row for row in json.loads(raw)}
        seen = set()
        def building():
            rows = processes()
            if pid not in rows or process.poll() is not None:
                raise AssertionError("the first watcher ended early")
            assert pid == process.pid or rows[pid]["ParentProcessId"] == process.pid
            assert "fpl_refresh.py" in rows[pid]["CommandLine"]
            family = {pid}
            for _ in range(15):
                family.update(n for n,row in rows.items() if row["ParentProcessId"] in family)
            if any("spawn_main" in (rows[n]["CommandLine"] or "") for n in family):
                seen.update(family)
                return True
            return False
        r.wait("watcher has live simulation workers", building, 900, 1)
        r.say(f"watcher and descendants {len(seen)}")
        r.run(["taskkill", "/F", "/PID", str(pid)])
        process.wait(timeout=30)
        r.wait("watcher and its workers all ended", lambda: seen.isdisjoint(processes()), 30)


def policy():
    r.prepare("merged")
    prior = r.ROOT.parent / "test-before"
    r.run(["git", "clone", "--quiet", r.UNDER, prior])
    r.git(prior, "checkout", "-q", "27e8ac0d")
    for classic in (True, False):
        env = dict(os.environ, PSExecutionPolicyPreference="Restricted")
        if classic:
            env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not (Path(p) / "pwsh.exe").exists())
            assert not shutil.which("pwsh", path=env["PATH"])
        for folder in (prior, r.ROOT):
            done = r.run([r.PYTHON, "-m", "unittest", "tests.test_deploy", "tests.test_score_pipeline", "-v"],
                         cwd=folder, env=env, limit=1200, good=False)
            lines = done.stderr.splitlines()
            failed = [s for s in lines if s.startswith(("FAIL:", "ERROR:"))]
            r.say(f"classic={classic} {folder.name}: {failed} {lines[-4:]}")
            if folder == prior:
                r.check("only the missing process options fail", len(failed) == 1 and "test_damaged_trial_bounds" in failed[0]
                        and "trial folder" in done.stderr, done.stderr[-900:])
            else:
                r.check("all deployment and score checks pass", done.returncode == 0, done.stderr[-900:])


if __name__ == "__main__":
    assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted" and sys.platform == "win32"
    {"paired": paired, "watcher": watcher, "update": update, "policy": policy}[sys.argv[1]]()
    sys.exit(bool(r.failures))
