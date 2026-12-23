"""Put back an earlier copy of the installed addon with its tables, and keep updates away from it.

    python tools/restore_addon.py             the newest kept copy that differs from what is installed
    python tools/restore_addon.py --list      the kept copies
    python tools/restore_addon.py --copy NAME a copy from that list
    python tools/restore_addon.py --resume    install the current addon and tables, and allow updates again

The PC service keeps a copy before each update that changes the addon or how its tables are built. Your saves and
histories stay as they are, and builds go on. The next /reload loads what was put back. Run it from the main checkout."""
import argparse
import datetime as dt
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import pc_service, service_health, table_install

TOC = "ForeverProtLogger.toc"


def differs(copy: Path, dest: Path) -> bool:
    """Whether the addon or its tables differ. The service rewrites its own status table all the time."""
    return any(p.name != service_health.FILE and not table_install.same(p, dest / p.name) for p in copy.iterdir())


def restore(copy: Path, dest: Path) -> None:
    hold = table_install.hold_file()
    held = hold.exists()
    hold.write_text(f"{copy.name}, {dt.datetime.now():%Y-%m-%d %H:%M}\n", encoding="utf-8")
    files = sorted((p for p in copy.iterdir()), key=lambda p: p.name == TOC)        # the .toc last, as deploy.ps1 does
    try:
        with table_install.publish(files, dest, lambda: None):
            pass
    except BaseException:       # publish() put the installed files back
        if not held:
            hold.unlink()
        raise


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--list", action="store_true", help="show the kept copies")
    what.add_argument("--copy", metavar="NAME", help="the copy to put back")
    what.add_argument("--resume", action="store_true", help="install the current addon and allow updates again")
    args = ap.parse_args()
    dest = table_install.addon_dir(pc_service.saved_variables())
    kept = table_install.kept_addons()
    if args.list:
        if not kept:
            print("No copies are kept yet. The service keeps the first one before the next update of the addon or the builds.")
        for copy in kept:
            print(f"{copy.name}  kept {dt.datetime.fromtimestamp(copy.stat().st_mtime):%Y-%m-%d %H:%M}")
        return 0
    if args.resume:
        with table_install.changing_addon():
            table_install.hold_file().unlink(missing_ok=True)
            ok, said = pc_service.deploy(dest)
        print("Installed the current addon and tables. /reload loads them." if ok else f"deploy.ps1 failed: {said}")
        return 0 if ok else 1
    found = [c for c in kept if (c.name == args.copy if args.copy else differs(c, dest))]
    if not found:
        print("No such kept copy. --list shows them." if args.copy else "No kept copy differs from the installed addon.")
        return 1
    try:
        with table_install.changing_addon():
            restore(found[0], dest)
    except OSError as exc:
        print(f"The copy was not put back: {exc}")
        return 1
    print(f"Put back {found[0].name}. /reload loads it. Updates to the installed addon wait until --resume.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
