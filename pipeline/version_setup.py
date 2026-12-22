"""Prepare the service folder for tools/install-refresh-task.ps1: the settings, the launcher and a first version made
from this checkout's commit with every installation test. The scheduled task, the running service and the data are not
touched. Prints what the task must run, as JSON on the last line."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import versions
from pipeline.version_marks import may_run, pick

CODE = Path(__file__).resolve().parent
LAUNCHER = ("service_launcher.py", "version_marks.py", "_paths.py")


def followed(home: Path) -> tuple[str, str, str]:
    """(url, branch, commit) of the checkout. Failed when its commit is not on the branch it follows."""
    ref = versions.must(versions.git(home, "symbolic-ref", "-q", "HEAD"), "The checkout is on no branch")
    listed = versions.must(versions.git(home, "for-each-ref", "--format=%(upstream:remotename) %(upstream:remoteref)", ref),
                           "Cannot read the branch")
    remote, _, merge = listed.partition(" ")
    if not remote or not merge.startswith("refs/heads/"):
        raise versions.Failed("The checkout's branch follows no remote branch")
    commit = versions.must(versions.git(home, "rev-parse", "HEAD"), "Cannot read the commit")
    if versions.git(home, "merge-base", "--is-ancestor", commit, "@{u}").returncode != 0:
        raise versions.Failed("The checkout has commits that are not on the branch it follows")
    url = versions.must(versions.git(home, "remote", "get-url", remote), "Cannot read the repository's address")
    return url, merge.removeprefix("refs/heads/"), commit


def write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    os.replace(part, path)


def prepare(home: Path, base: Path, update: bool, report: list[str]) -> dict[str, str]:
    base.mkdir(parents=True, exist_ok=True)
    url, branch, commit = followed(home)
    settings = versions.Settings(home, url, branch, update)
    versions.fetch(base, settings)
    files = {name: (CODE / name).read_bytes() for name in LAUNCHER}
    # Named by its content, so a new launcher is never written over one in use.
    folder = base / "launcher" / hashlib.sha256(b"\0".join(files.values())).hexdigest()[:12] / "pipeline"
    for name, data in files.items():
        write(folder / name, data)
    raw = {"home": str(home), "url": url, "branch": branch, "update": update}
    write(base / versions.SETTINGS, json.dumps(raw, indent=1).encode())
    now = time.time()
    version = pick(base, now)
    if version is None or not may_run(version, now):        # none yet, or none that starts
        version = versions.install(base, commit, None, settings, report)
    env = base / "env" / (version / "marks" / "ready").read_text(encoding="utf-8")
    script = version / "code" / "pipeline" / "version_service.py"
    versions.must(versions.call([str(versions.env_python(env)), str(script), str(base), "--check"], 300, base),
                  f"{version.name} can't run here")
    base_python = versions.interpreter()
    windowless = base_python.with_name("pythonw.exe")
    return {"python": str(windowless if windowless.is_file() else base_python), "launcher": str(folder / LAUNCHER[0]),
            "version": version.name}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", type=Path, required=True, help="the checkout that holds inputs/ and config/local.yaml")
    ap.add_argument("--base", type=Path, required=True, help="the service folder")
    ap.add_argument("--no-update", action="store_true", help="the service installs no new commits")
    args = ap.parse_args()
    report: list[str] = []
    try:
        ready = prepare(args.home.resolve(), args.base.resolve(), not args.no_update, report)
    except (versions.Failed, versions.Rejected, OSError) as exc:
        sys.exit(f"{exc}\nNothing was changed outside the service folder.")
    print("\n".join(report))
    print(json.dumps(ready))


if __name__ == "__main__":
    main()
