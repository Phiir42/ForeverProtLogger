"""Choose the CI jobs and tests for a change, and run them."""
import argparse
import concurrent.futures
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LUA = ("addon/",)
# Offline studies. Nothing the game or the PC service runs imports them, so only a change here runs their tests.
RESEARCH = "research/"
# Windows matters where the PC service, processes, file replacement or PowerShell are involved. Other pipeline code
# is plain Python that the Ubuntu job covers. A Python file that mentions one of WINDOWS_CALLS also counts, so a new
# script that starts a process or branches on the platform needs no entry here.
WINDOWS_CODE = ("pipeline/after_run_job.", "pipeline/checkout_lock.", "pipeline/child_process.",
                "pipeline/fpl_refresh.", "pipeline/fpl_service.", "pipeline/game_paths.",
                "pipeline/generated.", "pipeline/history_", "pipeline/locations.",
                "pipeline/paired_build.", "pipeline/pc_service.", "pipeline/service_", "pipeline/step_",
                "pipeline/table_install.", "pipeline/_paths.", "tools/protected_run.",
                "tools/restore_addon.", ".github/")
WINDOWS_CALLS = re.compile(r"\b(subprocess|ctypes|msvcrt|winreg|child_process|sys\.platform|os\.(kill|name|replace))\b")
# The tests of that code. The Windows job runs these and no others (.github/windows_tests.py).
WINDOWS_TESTS = ("test_after_run_job", "test_child_process", "test_deploy", "test_fpl_refresh",
                 "test_fpl_service", "test_game_paths", "test_history_files", "test_paired_build",
                 "test_protected_run", "test_refresh_task", "test_restore_addon", "test_score_pipeline",
                 "test_scripts_start", "test_service_", "test_step_", "test_table_install")
DOC_TESTS = "document_links facts version owner_rules".split()
ADDON_TESTS = """
addon addon_records advice_data cleanse_overlay client_behavior consumable_scoring deploy emergency
gear_payload gear_set_display gear_view inventory_verdicts item_cues item_scores load_order mock_addon_checks mock_fidelity
mock_selftest options page_glow prep_inventory reference_view reload_timers restricted_auras rotation_display rotation_frame
run_review rotation_cues score_pipeline worn_slots self_check service_health settings_coverage shared_snapshots survival_cover
table_format workarounds fpl_export lua_constants self_checks_report recovery_recording ui_kit interface
prep_view nameplates bar_freshness icon_timing opener_continuity opener_pair_budget restricted_opener
rotation_attackers seal_boundaries solo_play stun_cue target_gating panel_footprint trinket_macro trinket_plan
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


def parts(names: list[str]) -> dict[str, bool]:
    """{"python": ..., "lua": ..., "windows": ..., "research": ...} for the changed paths names
    (forward slashes, relative to the root)."""
    lua = any(n.startswith(LUA) or n == ".luacheckrc" for n in names)
    python = any(not (n.startswith(LUA) or n.endswith(".md") or n == ".luacheckrc")
                 for n in names)
    return {"python": python, "lua": lua, "windows": any(windows(n) for n in names),
            "research": any(n.startswith(RESEARCH) for n in names)}


def changed(base: str) -> list[str] | None:
    """The paths changed between base and HEAD, or None when they can't be listed."""
    if not base or set(base) == {"0"}:
        return None
    result = subprocess.run(["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD"],
                            capture_output=True, encoding="utf-8")
    if result.returncode:
        return None
    return result.stdout.split("\0")[:-1]


def run_tests(names: list[str], group: int = GROUP) -> bool:
    """Run test modules in one process per core, a few modules at a time, and print each group's output. True when
    all pass."""
    groups = [names[i:i + group] for i in range(0, len(names), group)]
    passed = True

    def run(modules: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-m", "unittest", *modules], cwd=ROOT, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")

    with concurrent.futures.ThreadPoolExecutor(min(os.cpu_count() or 1, 8)) as pool:
        for modules, result in zip(groups, pool.map(run, groups)):
            print(" ".join(modules), result.stdout, sep="\n", flush=True)
            passed = passed and result.returncode == 0
    print("All test groups passed." if passed else "A test group failed; its output is above.")
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", choices=("docs", "addon", "full"), required=True, help="the tests to run")
    mode = parser.parse_args().test
    names = DOC_TESTS + (ADDON_TESTS if mode == "addon" else [])
    if mode == "full":
        names = [path.stem[len("test_"):] for path in sorted((ROOT / "tests").glob("test_*.py"))]
    sys.exit(not run_tests([f"tests.test_{name}" for name in names]))


if __name__ == "__main__":
    main()
