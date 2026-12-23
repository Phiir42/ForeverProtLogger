"""Check the checkout revision and the folders an installed service may use."""
import json
from pathlib import Path

from pipeline import destinations, game_paths, locations, pc_service, table_install, versions
from pipeline.version_marks import marked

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
