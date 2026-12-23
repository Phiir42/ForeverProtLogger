"""Select CI tests and the local score comparison from both sides of a change."""
import concurrent.futures
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LUA = ("addon/",)
ADDON = "addon/ForeverProtLogger/"
# The files known not to reach the score build, which runs only Python on config and recorded inputs and never the
# addon (Chris, 19 December 2026). An allowlist rather than a list of model folders, because config files and other
# inputs also change scores; a file not named here keeps the comparison.
DOC_FOLDERS = ("docs/", "workflow/")
# Offline studies. Nothing the game or the PC service runs imports them, so only a change here runs their tests.
RESEARCH = "research/"
# Addon files that write what the PC pipeline reads (snapshots, pulls, self-checks, the rotation's pull records). A
# change to one is checked against the pipeline's readers (tests/test_fpl_export.py, test_addon_records.py,
# test_self_checks*.py) as well as the mock tests.
CAPTURE = tuple(ADDON + name for name in ("Events.lua", "Pulls.lua", "Recovery.lua", "Rotation.lua", "RotationEvents.lua",
                                          "SelfCheck.lua", "SnapshotStore.lua", "Snapshots.lua", "Workarounds.lua"))

# Windows matters where the PC service, processes, file replacement or PowerShell are involved. Other pipeline code
# is plain Python that the Ubuntu job covers. A Python file that mentions one of WINDOWS_CALLS also counts, so a new
# script that starts a process or branches on the platform needs no entry here.
WINDOWS_CODE = ("pipeline/after_run_job.", "pipeline/checkout_lock.", "pipeline/child_process.",
                "pipeline/destinations.", "pipeline/fpl_refresh.", "pipeline/fpl_service.", "pipeline/game_paths.",
                "pipeline/generated.", "pipeline/history_", "pipeline/locations.", "pipeline/ownership.",
                "pipeline/paired_build.", "pipeline/pc_service.", "pipeline/service_", "pipeline/step_",
                "pipeline/table_install.", "pipeline/version", "pipeline/_paths.", "tools/protected_run.", ".github/")
WINDOWS_CALLS = re.compile(r"\b(subprocess|ctypes|msvcrt|winreg|child_process|sys\.platform|os\.(kill|name|replace))\b")
# The tests of that code. The Windows job runs these and no others (.github/windows_tests.py).
WINDOWS_TESTS = ("test_after_run_job", "test_child_process", "test_deploy", "test_destinations", "test_fpl_refresh",
                 "test_fpl_service", "test_game_paths", "test_history_files", "test_ownership", "test_paired_build",
                 "test_protected_run", "test_refresh_task", "test_review_script", "test_score_pipeline",
                 "test_scripts_start", "test_service_", "test_step_", "test_table_install", "test_version")
DOC_TESTS = "document_links docs_flags facts version owner_rules".split()
ADDON_TESTS = """
addon addon_records advice_data cleanse_overlay client_behavior consumable_scoring deploy emergency
gear_payload gear_set_display inventory_verdicts item_scores load_order mock_addon_checks mock_fidelity
mock_selftest options page_glow prep_inventory reload_timers restricted_auras rotation_display rotation_frame
run_review score_pipeline worn_slots self_check service_health settings_coverage shared_snapshots survival_cover
table_format workarounds fpl_export lua_constants self_checks_report size_limits recovery_recording
""".split()


GROUP = 6   # modules in one process: starting Python and importing the model costs about a second each time


def windows(name: str) -> bool:
    """The service, processes, PowerShell, packages and the workflows need the Windows job."""
    if name.endswith(".md"):
        return False
    if (name.startswith(WINDOWS_CODE) or name.endswith((".ps1", ".lock", ".bat", ".cmd"))
            or name.startswith(tuple("tests/" + test for test in WINDOWS_TESTS)) or name == "tests/private_home.py"):
        return True
    path = ROOT / name
    return (name.startswith(("pipeline/", "model/")) and name.endswith(".py") and path.is_file()
            and bool(WINDOWS_CALLS.search(path.read_text(encoding="utf-8"))))


def suite(names: list[str] | None) -> str:
    if not names:
        return "full"
    code = [name for name in names if not name.endswith(".md") and not name.startswith(RESEARCH)]
    if not code:
        return "docs"
    tests = {f"tests/test_{name}.py" for name in ADDON_TESTS + DOC_TESTS}
    if (any(name.startswith(LUA) or name == ".luacheckrc" for name in code)
            and all(name.startswith(LUA) or name == ".luacheckrc" or name in tests for name in code)):
        return "addon"
    return "full"


def score_safe(name: str) -> bool:
    """True for a path that can't change the score build: addon Lua, the TOC, tests or documentation."""
    if name.startswith(ADDON) and "/" not in name[len(ADDON):]:
        return name.endswith((".lua", ".toc"))
    if name.startswith(("tests/", RESEARCH, *DOC_FOLDERS)):
        return True
    return "/" not in name and name.endswith(".md")


def capture(names: list[str]) -> list[str]:
    """The changed addon files that write data the pipeline reads."""
    return [n for n in names if n in CAPTURE]


def parts(names: list[str]) -> dict[str, bool]:
    """{"python": ..., "lua": ..., "score_build": ..., "windows": ..., "research": ...} for the changed paths names
    (forward slashes, relative to the root)."""
    lua = any(n.startswith(LUA) or n == ".luacheckrc" for n in names)
    python = any(not (n.startswith(LUA) or n.endswith(".md") or n == ".luacheckrc")
                 for n in names)
    return {"python": python, "lua": lua, "score_build": not all(score_safe(n) for n in names),
            "windows": any(windows(n) for n in names), "research": any(n.startswith(RESEARCH) for n in names)}


def changed(base: str) -> list[str] | None:
    """The paths changed between base and HEAD, or None when they can't be listed."""
    if not base or set(base) == {"0"}:
        return None
    result = subprocess.run(["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD"],
                            capture_output=True, encoding="utf-8")
    if result.returncode:
        return None
    return result.stdout.split("\0")[:-1]


def summary(names: list[str] | None) -> str:
    """Markdown for the job summary: whether the score comparison is needed, and capture files that changed."""
    if names is None:
        return "Score comparison: required (the changed files could not be listed).\n"
    if parts(names)["score_build"]:
        lines = ["Score comparison: required (a changed file is outside the allowlist in tools/changed_parts.py)."]
    else:
        lines = ["Score comparison: not needed (only addon Lua, the TOC, tests and documentation changed). "
                 "See AGENTS.md for the applicable tests and review."]
    found = capture(names)
    if found:
        lines.append("Capture or serialization Lua changed (" + ", ".join(found) + "): check the pipeline's readers.")
    return "\n\n".join(lines) + "\n"


def run_tests(names: list[str]) -> bool:
    """Run test modules in one process per core, a few modules at a time, and print each group's output. True when
    all pass."""
    groups = [names[i:i + GROUP] for i in range(0, len(names), GROUP)]
    passed = True

    def run(group: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-m", "unittest", *group], cwd=ROOT, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")

    with concurrent.futures.ThreadPoolExecutor(min(os.cpu_count() or 1, 8)) as pool:
        for group, result in zip(groups, pool.map(run, groups)):
            print(" ".join(group), result.stdout, sep="\n", flush=True)
            passed = passed and result.returncode == 0
    print("All test groups passed." if passed else "A test group failed; its output is above.")
    return passed


def main() -> None:
    if sys.argv[1:2] == ["--test"]:
        names = DOC_TESTS + (ADDON_TESTS if sys.argv[2] == "addon" else [])
        if sys.argv[2] == "full":
            names = [path.stem[len("test_"):] for path in sorted((ROOT / "tests").glob("test_*.py"))]
        sys.exit(not run_tests([f"tests.test_{name}" for name in names]))
    args = [a for a in sys.argv[1:] if a != "--summary"]
    names = changed(args[0] if args else "")
    if "--summary" in sys.argv[1:]:
        print(summary(names), end="")
        return
    found = parts(names) if names is not None else dict.fromkeys(parts([]), True)
    for key, value in found.items():
        print(f"{key}={'true' if value else 'false'}")


if __name__ == "__main__":
    main()
