"""Prepare a version and its settings without changing the scheduled task.
Replace unreadable settings and installation records after saving copies. Print the launch paths as JSON."""
import argparse
import contextlib
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import time

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import destinations, game_paths, locations, pc_service, table_install, versions
from pipeline.version_marks import PROBLEM, marked, may_run, pick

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
    if not versions.contains(home, "@{u}", commit):
        raise versions.Failed("The checkout has commits that are not on the branch it follows")
    url = versions.must(versions.git(home, "remote", "get-url", remote), "Cannot read the repository's address")
    return url, merge.removeprefix("refs/heads/"), commit


def write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with part.open("wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.replace(part, path)


def served(base: Path) -> str | None:
    """The data folder of the service in base; None before its first start. Where the settings are damaged the finished
    versions say it, so that no other checkout takes the service over by repairing it."""
    settings = destinations.read(base / versions.SETTINGS)
    if settings is None:
        return None
    if destinations.absolute(settings.get("home")):
        return settings["home"]
    for version in versions.versions(base):
        if marked(version, "ready"):
            try:
                home = Path((version / "code" / locations.HOME_FILE).read_text(encoding="utf-8").strip())
            except (FileNotFoundError, UnicodeDecodeError):         # its code was deleted, or this is damaged too
                continue
            if home.is_absolute() and home.is_dir():
                return str(home)
    return None


def belongs(home: Path, base: Path) -> None:
    """Failed when the service in base serves another checkout."""
    now = served(base)
    if now and destinations.real(now) != destinations.real(home):
        raise versions.Failed(f"The service in {base} serves {now}")


def record(home: Path, base: Path, within: Path | None) -> bytes:
    """The record of where the installation may write (destinations.py), after checking that a trial stays in its folder and
    that neither takes the other's data. The paths are the ones that the settings name now."""
    bounds = [str(within)] if within else None
    problem = destinations.trial_problem(base, home, bounds)
    if problem:
        raise versions.Failed(problem)
    # A damaged file says neither and is replaced: running the installer again is the documented repair.
    known = (destinations.read(destinations.record_path(home)) or {}).get("service")
    if isinstance(known, str) and destinations.real(known) != destinations.real(base):
        raise versions.Failed(f"{home} belongs to the service in {known}")
    belongs(home, base)
    local = home / "config" / "local.yaml"
    addon = table_install.addon_dir(game_paths.configured(local)["paths"]["saved_variables"])
    for path in (addon, destinations.shared_folder(home)):
        if path and within and not destinations.inside(path, within):
            raise versions.Failed(f"The settings lead to {path}, outside this trial installation ({within})")
    return json.dumps({"addon": str(addon), "service": str(base), "within": bounds,
                       "paths": game_paths.local_settings(local).get("paths") or {}}, indent=1).encode()


def mend(home: Path, base: Path) -> None:
    """Put the planned settings and record in place at once where the present ones are damaged, which no service can use. While
    nobody can read where the real installation writes, no other copy of the code may write anywhere
    (destinations.live_problem): not even the tests of the version that is to repair it."""
    record, settings = destinations.record_path(home), base / versions.SETTINGS
    if destinations.read(settings) is None:
        return                                          # nothing is installed yet
    held = destinations.read(record) or {}
    # Other installations must be able to identify the live game folder while the setup tests run.
    addon = held.get("addon")
    # A trial can be confined to its folder without naming an addon. The live service must name the game.
    bounds = held.get("within")
    trial = bounds and destinations.valid_bounds(bounds) and destinations.real(base) != destinations.real(destinations.live_service())
    usable = isinstance(held.get("paths"), dict) and (
        (addon is None or destinations.absolute(addon)) if trial else destinations.live_addon(addon))
    damaged = [] if usable else [record]
    try:
        versions.load_settings(base)
    except versions.Failed:
        damaged.append(settings)
    for path in damaged:
        with contextlib.suppress(FileNotFoundError):
            write(path.with_name(f"{path.name}.damaged"), path.read_bytes())
        write(path, (base / "next" / path.name).read_bytes())


def verified(home: Path, repo: Path) -> tuple[str, str, str]:
    """followed() for a checkout whose commit passed the GitHub checks that it requires. Failed when it did not, or when
    GitHub can't be asked: no service starts on code that nobody checked."""
    url, branch, commit = followed(home)
    waits = pc_service.ci_result(url, commit, pc_service.checks_to_pass(lambda *args: versions.git(repo, *args), commit))
    if waits:
        raise versions.Failed(f"The checkout's commit can't be used: {waits}")
    return url, branch, commit


def returnable(home: Path, base: Path) -> None:
    """Failed unless the checkout's own service may take the PC back: its files are those of a commit that passed, and it may
    write where its settings lead (destinations.py)."""
    belongs(home, base)
    verified(home, home)
    if versions.must(versions.git(home, "status", "--porcelain", "--untracked-files=no"), "Cannot read the checkout"):
        raise versions.Failed("The checkout has local changes")
    refused = destinations.problem(table_install.addon_dir(pc_service.saved_variables()), destinations.shared_folder(home))
    if refused:
        raise versions.Failed(refused)


def can_run(base: Path, version: Path, staged: Path, home: Path) -> versions.Run:
    """The version's own check of this PC, with the planned record."""
    code = version / "code"
    try:
        name = (version / "marks" / "ready").read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError("Invalid environment name")
        python = versions.env_python(base / "env" / name)
        if not python.is_file():
            raise ValueError("Missing interpreter")
        # The staged record overrides path settings during --check. Startup also requires this exact data folder.
        data = locations.home(code)
        if data == code or not data.samefile(home):
            raise ValueError(f"{locations.HOME_FILE} does not name {home}")
    except PermissionError as exc:
        return versions.Run([], versions.NOT_STARTED, "", str(exc))
    except (OSError, ValueError) as exc:
        return versions.Run([], 1, "", str(exc))
    script = code / "pipeline" / "version_service.py"
    return versions.call([str(python), str(script), str(base), "--check"], 300, base,
                         {locations.TRY_RECORD: str(staged)})


def prepare(home: Path, base: Path, update: bool, report: list[str], within: Path | None = None) -> dict[str, str]:
    """Make everything ready in the service folder without changing what the present service uses. The new settings and the
    new record lie in its folder `next` until the installer puts them in place, just before it starts the new service."""
    planned = record(home, base, within)
    base.mkdir(parents=True, exist_ok=True)
    url, branch, commit = verified(home, home)
    destinations.record_path(home).parent.mkdir(parents=True, exist_ok=True)        # a new checkout has no folder for its data
    settings = versions.Settings(home, url, branch, update)
    versions.renew(base)            # a fetch doesn't notice a damaged file
    versions.fetch(base, settings)
    files = {name: (CODE / name).read_bytes() for name in LAUNCHER}
    # Named by its content, so a new launcher is never written over one in use.
    folder = base / "launcher" / hashlib.sha256(b"\0".join(files.values())).hexdigest()[:12] / "pipeline"
    for name, data in files.items():
        write(folder / name, data)
    staged = base / "next" / destinations.record_path(home).name
    write(staged, planned)
    write(base / "next" / versions.SETTINGS,
          json.dumps({"home": str(home), "url": url, "branch": branch, "update": update}, indent=1).encode())
    mend(home, base)
    now = time.time()
    version = pick(base, now)
    if version and may_run(version, now) and not destinations.record_path(home).with_name(PROBLEM).exists():
        check = can_run(base, version, staged, home)
        if check.returncode in (versions.TIMED_OUT, versions.NOT_STARTED):
            versions.must(check, f"Could not check {version.name}")
        if check.returncode:
            version = None
    else:
        version = None
    if version is None:
        version = versions.install(base, commit, None, settings, report, home / "config" / "local.yaml")
        versions.must(can_run(base, version, staged, home), f"{version.name} can't run here")
    base_python = versions.interpreter()
    windowless = base_python.with_name("pythonw.exe")
    return {"python": str(windowless if windowless.is_file() else base_python), "launcher": str((folder / LAUNCHER[0]).resolve()),
            "base": str(base.resolve()), "version": version.name}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", type=Path, required=True, help="the checkout that holds inputs/ and config/local.yaml")
    ap.add_argument("--base", type=Path, required=True, help="the service folder")
    ap.add_argument("--no-update", action="store_true", help="the service installs no new commits")
    ap.add_argument("--within", type=Path, help="for a trial: the folder that the checkout, the service and the game lie in")
    ap.add_argument("--may-return", action="store_true",
                    help="only say whether the checkout's own service may run again: its commit passed its GitHub checks")
    args = ap.parse_args()
    report: list[str] = []
    try:
        if args.may_return:
            return returnable(args.home.resolve(), args.base.resolve())
        ready = prepare(args.home.resolve(), args.base.resolve(), not args.no_update, report,
                        args.within.resolve() if args.within else None)
    except (versions.Failed, versions.Rejected, OSError, ValueError) as exc:
        sys.exit(f"{exc}\nNo version runs because of this; the scheduled task and the service are as they were.")
    print("\n".join(report))
    print(json.dumps(ready))


if __name__ == "__main__":
    main()
