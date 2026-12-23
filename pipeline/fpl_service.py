"""The PC service that updates the checkout itself (pc_service.py), started at Windows logon by a scheduled task from
before the installed versions (version_service.py)."""
import argparse
import sys

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import pc_service


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-update", action="store_true",
                    help="keep the watcher running but don't pull, test or deploy new code")
    ap.add_argument("--child", action="store_true",
                    help="run the service itself; without it this process supervises one and restarts it")
    args = ap.parse_args()
    if args.child:
        sys.exit(pc_service.serve(update_code=not args.no_update))
    pc_service.supervise(["--no-update"] if args.no_update else [])


if __name__ == "__main__":
    main()
