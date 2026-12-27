"""Installing generated tables into the game's addon folder: the folder beside the SavedVariables, the files the
installed TOC loads, and a publish step that copies the files, verifies them and restores the old ones on failure."""
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import shutil
import tempfile

from pipeline import child_process, locations
from pipeline.generated import remove, replace


FileVersion = tuple[int, int, int]
KEPT = 5            # copies of the installed addon (keep_addon); a judgement


def file_version(path: str | Path) -> FileVersion | None:
    """Detect in-place writes as well as replacement files with a preserved timestamp."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def drop(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def keep_report(report: Path, dest: Path, log: list[str]) -> None:
    """Move a report no table depends on beside the tables. One that can't be moved must not hold them back."""
    try:
        replace(report, dest / report.name)
    except OSError as exc:
        log.append(f"{report.name} keeps its previous version: {exc}")


def addon_dir(sv: str | Path) -> Path:
    """The installed addon beside the save file: <game>/WTF/Account/<account>/SavedVariables/<file> ->
    <game>/Interface/AddOns/ForeverProtLogger."""
    return Path(sv).resolve().parents[4] / "Interface" / "AddOns" / "ForeverProtLogger"


def toc_files(text: str) -> list[str]:
    """The files a .toc loads, in order: its lines that are neither blank nor comments ("#", "##" metadata).
    tools/deploy.ps1 reads the source .toc the same way."""
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def toc_entries(sv: str | Path) -> set[str] | None:
    """The files the installed .toc loads, or None without one. Only file lines load Lua, even if the notes
    mention a table by name."""
    try:
        toc = (addon_dir(sv) / "ForeverProtLogger.toc").read_text(encoding="utf-8-sig")
    except OSError:
        return None
    return set(toc_files(toc))


@contextmanager
def publish(files: Iterable[Path], dest: Path, verify: Callable[[], None],
            restore_errors: list[str] | None = None) -> Iterator[None]:
    """Keep the old files until every destination has accepted the same build."""
    files = list(files)
    errors: list[str] = [] if restore_errors is None else restore_errors
    retained: set[Path] = set()

    def discard(backup: Path) -> None:
        if backup not in retained:
            drop(backup)

    def restore(target: Path, backup: Path | None, version: FileVersion | None) -> None:
        # A separate deploy.ps1 does not hold this checkout's refresh lock.
        current = file_version(target)
        if current is not None and current != version:
            return
        try:
            if backup is None:
                remove(target)
            else:
                retained.add(backup)
                if current is None:
                    raise OSError("Cannot verify which file is installed.")
                replace(backup, target)
                retained.discard(backup)
        except OSError as exc:
            note = f"Could not restore {target}. {exc}"
            if backup is not None:
                note += f" Previous file retained at {backup}."
            errors.append(note)
            raise OSError("\n".join(errors)) from exc

    with tempfile.TemporaryDirectory(dir=dest,
                                     prefix=".fpl-") as folder, ExitStack() as backups, ExitStack() as rollback:
        staged: list[tuple[Path, Path, Path | None, FileVersion | None]] = []
        for src in files:
            target = dest / src.name
            previous = file_version(target)
            if same(src, target):
                continue
            part = Path(folder) / src.name
            shutil.copyfile(src, part)
            backup: Path | None = None
            if target.exists():
                # A failed restore must survive the removal of the staging directory.
                backup = dest / f"{part.parent.name}-{target.name}.old"
                backups.callback(discard, backup)
                shutil.copyfile(target, backup)
            staged.append((part, target, backup, previous))
        for part, target, backup, previous in staged:
            verify()
            if file_version(target) != previous:
                raise OSError(f"{target} changed during publication.")
            # Ctrl+C can arrive as soon as the replacement returns.
            rollback.callback(restore, target, backup, file_version(part))
            replace(part, target)
        if not all(same(src, dest / src.name) for src in files):
            raise OSError(f"Published files in {dest} differ from the build.")
        verify()
        yield
        rollback.pop_all()


def hold_file() -> Path:
    """While this file exists (tools/restore_addon.py), neither the service nor a table build changes the installed addon."""
    return locations.WORK / "addon-hold"


@contextmanager
def changing_addon() -> Iterator[None]:
    """Held by the service while it deploys and by tools/restore_addon.py, so that neither works on the other's files."""
    with child_process.only_one(locations.WORK / "addon.lock", 60):     # seconds; deploy.ps1 takes a few
        yield


@contextmanager
def unbroken() -> Iterator[None]:
    """Held for the seconds in which a stop would leave tables of two builds in the game, or a copied save whose snapshots are
    not archived. The service takes it before it ends the watcher for a pause. OSError when it can't be had in a minute."""
    with child_process.only_one(locations.WORK / "unbroken.lock", 60):
        yield


def kept_addons() -> list[Path]:
    """The kept copies of the installed addon, newest first."""
    return sorted((locations.WORK / "kept-addons").glob("[!.]*"), key=lambda p: p.stat().st_mtime_ns, reverse=True)


def keep_addon(dest: Path, name: str) -> None:
    """Copy the installed addon with its tables as inputs/auto/kept-addons/<name>, in place of an earlier copy of that name.
    The newest KEPT copies stay. OSError when it can't be copied."""
    toc = dest / "ForeverProtLogger.toc"
    if not toc.is_file():
        return
    text = toc.read_text(encoding="utf-8-sig")
    kept = locations.WORK / "kept-addons" / name
    kept.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=kept.parent, prefix=".") as folder:
        copy = Path(folder) / "addon"
        copy.mkdir()
        for file in (*toc_files(text), "Bindings.xml", toc.name):
            if (dest / file).is_file():
                shutil.copyfile(dest / file, copy / file)
        if kept.exists():
            shutil.rmtree(kept)
        os.replace(copy, kept)
    for old in kept_addons()[KEPT:]:
        shutil.rmtree(old, ignore_errors=True)


def installed(sv: str | Path, tables: Iterable[Path]) -> bool:
    listed = toc_entries(sv) or set()
    return all(t.name in listed and same(t, addon_dir(sv) / t.name) for t in tables)


def install_tables(sv: str | Path, tables: list[Path], verify: Callable[[], None] | None = None,
                   restore_errors: list[str] | None = None) -> tuple[bool, str]:
    """Copy only the generated tables into the installed addon, whatever branch the checkout is on: the addon's own
    code is deploy.ps1's job. A table the installed toc doesn't list yet needs deploy.ps1 and a /reload."""
    dest = addon_dir(sv)
    if hold_file().exists():
        return True, "The restored addon stays as it is, so the new tables are not installed (tools/restore_addon.py)."
    listed = toc_entries(sv)
    if listed is None:
        return False, f"No installed addon at {dest}: run tools/deploy.ps1."
    missing = [t.name for t in tables if t.name not in listed]
    if missing:
        return False, (f"The installed addon doesn't load {', '.join(missing)} yet: run tools/deploy.ps1 once "
                       "and /reload.")

    def check_manifest() -> None:
        if verify:
            verify()
        if hold_file().exists():
            raise OSError("The addon was restored during the installation.")
        if not {t.name for t in tables}.issubset(toc_entries(sv) or set()):
            raise OSError("The addon manifest changed during installation.")

    with unbroken(), publish(tables, dest, check_manifest, restore_errors):
        return True, "Installed " + ", ".join(t.name for t in tables) + " in the game: type /reload to load it."


def same(a: str | Path, b: str | Path) -> bool:
    """Whether two files hold the same bytes (a missing one differs)."""
    try:
        return Path(a).read_bytes() == Path(b).read_bytes()
    except OSError:
        return False
