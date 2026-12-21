"""Select the paired refresh role for this PC. Run from the installed checkout."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.generated import write_atomic


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("role", choices=["player", "builder", "local"])
    ap.add_argument("peer", nargs="?", help="other PC's Windows computer name")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    args = ap.parse_args()
    path = ROOT / "inputs" / "paired" / "settings.json"
    if args.role == "local":
        path.unlink(missing_ok=True)
        print("Local refresh resumes when the watcher restarts.")
        return
    here = os.environ["COMPUTERNAME"].upper()
    peer = (args.peer or "").strip().upper()
    if not peer or peer == here or not 1 <= args.workers <= (os.cpu_count() or 1):
        ap.error("Give a different computer name and a worker count within the local CPU count.")
    folder = Path(os.environ["OneDrive"]) / "ForeverProtLogger Builds"
    if not folder.is_dir():
        ap.error("Wait for the private ForeverProtLogger Builds folder to sync to this PC.")
    if path.exists():
        settings = json.loads(path.read_text(encoding="utf-8"))
        if {here, peer} != {settings["player"], settings["builder"]}:
            ap.error("Return to local mode before changing the paired PC.")
        key = settings["key"]
    else:
        secret = getpass.getpass("New shared pairing passphrase (same on both PCs): ")
        if len(secret) < 24 or secret != getpass.getpass("Repeat pairing passphrase: "):
            ap.error("Use the same random phrase of at least 24 characters twice.")
        salt = "ForeverProtLogger:" + ":".join(sorted([here, peer]))
        key = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt.encode(), 600000).hex()
    player, builder = (here, peer) if args.role == "player" else (peer, here)
    write_atomic(path, json.dumps(dict(role=args.role, player=player, builder=builder, folder=str(folder),
                                      key=key, workers=args.workers)))
    print("Role saved. Check inputs/auto/paired-status.txt on both PCs.")


if __name__ == "__main__":
    main()
