"""Identify the table inputs and the separate after-run scripts in the installed commit."""
import hashlib

# These scripts run after publication. Move a script out if the table build starts using it.
REPORT_ONLY = frozenset("pipeline/" + name + ".py" for name in (
    "after_run", "pack_replay", "disagreement_report", "play_disagreements", "run_mana", "whole_run_mana",
))
# These install and run the service. No table build uses them.
SERVICE_ONLY = frozenset("pipeline/" + name + ".py" for name in (
    "fpl_service", "pc_service", "service_launcher", "version_marks", "versions", "version_service", "version_setup",
    "install_tests",
))
PACKAGES = ("requirements.lock", "pipeline/requirements.txt", "tests/requirements-test.txt")


def revisions(listing: bytes) -> str:
    """Hash git ls-tree -rz records including the path, mode and blob for each input."""
    tables, reports = hashlib.sha256(), hashlib.sha256()
    for record in listing.split(b"\0"):
        if record:
            path = record.split(b"\t", 1)[1].decode("utf-8", "surrogateescape")
            if path not in SERVICE_ONLY:
                target = reports if path in REPORT_ONLY else tables
                target.update(record + b"\0")
    return tables.hexdigest() + ":" + reports.hexdigest()
