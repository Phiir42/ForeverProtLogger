"""The PC service's scheduled task runs this script: `pythonw -I service_launcher.py <checkout> [service arguments]`.

tools/install-refresh-task.ps1 copies it with pipeline/service_start.py and pipeline/checkout_lock.py into one folder
outside the checkout, so no update can break them. An update that failed or was cut short is undone before any of its
code runs. With --help, which the installer uses to try the launcher, nothing is undone or ended."""
from pathlib import Path
import runpy
import sys

HERE = str(Path(__file__).resolve().parent)
sys.path.insert(0, HERE)             # python -I leaves the script's own folder out
import checkout_lock
import service_start
sys.path.remove(HERE)


def main() -> None:
    """Run the service in this process, so that ending the scheduled task still ends the supervisor."""
    root = Path(sys.argv[1]).resolve()
    if "--help" not in sys.argv[2:]:
        service_start.recover(root, checkout_lock.checkout_lock)
    script = root / service_start.SERVICE
    sys.argv = [str(script), *sys.argv[2:]]
    sys.path.insert(0, str(script.parent))       # where Python itself puts a script's folder; _paths.py is there
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
