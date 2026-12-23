"""Select CI tests and the local score comparison from both sides of a change."""
import subprocess
import sys

LUA = ("addon/",)
ADDON = "addon/ForeverProtLogger/"
# The files known not to reach the score build, which runs only Python on config and recorded inputs and never the
# addon (Chris, 19 December 2026). An allowlist rather than a list of model folders, because config files and other
# inputs also change scores; a file not named here keeps the comparison.
DOC_FOLDERS = ("docs/", "workflow/")
# Addon files that write what the PC pipeline reads (snapshots, pulls, self-checks, the rotation's pull records). A
# change to one is checked against the pipeline's readers (tests/test_fpl_export.py, test_addon_records.py,
# test_self_checks*.py) as well as the mock tests.
CAPTURE = tuple(ADDON + name for name in ("Events.lua", "Pulls.lua", "Recovery.lua", "Rotation.lua", "RotationEvents.lua",
                                          "SelfCheck.lua", "SnapshotStore.lua", "Snapshots.lua", "Workarounds.lua"))

# Unknown pipeline modules default to Windows. The listed reports use portable calculations and text I/O.
PORTABLE = {"pipeline/run_mana.py", "pipeline/whole_run_mana.py", "pipeline/play_disagreements.py",
            "pipeline/disagreement_report.py", "pipeline/rotation_report.py", "pipeline/pull_sim_report.py"}
WINDOWS_TESTS = ("tests/test_fpl_service", "tests/test_deploy", "tests/test_paired_build", "tests/test_child_process",
                 "tests/test_refresh_task", "tests/test_version", "tests/test_history_files", "tests/test_step_",
                 "tests/test_destinations", "tests/test_ownership", "tests/test_service_processes",
                 "tests/test_fpl_refresh", "tests/test_game_paths", "tests/test_table_install",
                 "tests/test_checkout_lock", "tests/test_after_run_job", "tests/test_score_pipeline",
                 "tests/test_review_script",
                 "tests/test_ci_gate", "tests/test_changed_parts")
DOC_TESTS = "document_links docs_flags facts version owner_rules".split()
ADDON_TESTS = """
addon addon_records advice_data cleanse_overlay client_behavior consumable_scoring deploy emergency
gear_payload gear_set_display inventory_verdicts item_scores load_order mock_addon_checks mock_fidelity
mock_selftest options page_glow prep_inventory reload_timers restricted_auras rotation_display rotation_frame
run_review score_pipeline worn_slots self_check service_health settings_coverage shared_snapshots survival_cover
table_format workarounds fpl_export lua_constants self_checks_report size_limits recovery_recording
""".split()


def windows(name: str) -> bool:
    """Process, path, packaging, deployment and workflow changes need the Windows interpreter."""
    if name.endswith(".md") or name in PORTABLE:
        return False
    return (name.startswith(("pipeline/", ".github/", "tools/", *WINDOWS_TESTS))
            or name.endswith((".ps1", ".lock", ".bat", ".cmd"))
            or name in ("pyproject.toml", "requirements.in", "tests/requirements-test.txt"))


def suite(names: list[str] | None) -> str:
    if not names:
        return "full"
    code = [name for name in names if not name.endswith(".md")]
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
    if name.startswith("tests/") or name.startswith(DOC_FOLDERS):
        return True
    return "/" not in name and name.endswith(".md")


def capture(names: list[str]) -> list[str]:
    """The changed addon files that write data the pipeline reads."""
    return [n for n in names if n in CAPTURE]


def parts(names: list[str]) -> dict[str, bool]:
    """{"python": ..., "lua": ..., "score_build": ..., "windows": ...} for the changed paths names (forward slashes,
    relative to the root)."""
    lua = any(n.startswith(LUA) or n == ".luacheckrc" for n in names)
    python = any(not (n.startswith(LUA) or n.endswith(".md") or n == ".luacheckrc")
                 for n in names)
    return {"python": python, "lua": lua, "score_build": not all(score_safe(n) for n in names),
            "windows": any(windows(n) for n in names)}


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


def main() -> None:
    if sys.argv[1:2] == ["--test"]:
        mode = sys.argv[2]
        args = ["discover", "-s", "tests"]
        if mode in ("docs", "addon"):
            names = DOC_TESTS + (ADDON_TESTS if mode == "addon" else [])
            args = [f"tests.test_{name}" for name in names]
        sys.exit(subprocess.call([sys.executable, "-m", "unittest", *args]))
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
