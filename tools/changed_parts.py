"""Which parts of the repository a change touches, for the CI workflow's job conditions.

Prints `python=true|false`, `lua=true|false`, `score_build=true|false` and `windows=true|false` lines for
$GITHUB_OUTPUT. lua: a file under addon/ or .luacheckrc changed. python: any other file changed outside docs/ and the
Markdown files (code, tests, config, the workflow itself). score_build: some changed file is outside SCORE_SAFE, so the
pull request needs the before/after score comparison (AGENTS.md, "Fixing bugs"). windows: the change touches code the
PC service runs on Windows (windows()), so a pull request runs the Windows tests too. When the base commit is missing (a
new branch, a force push) or git can't compare, all four are true, so the full set of jobs runs and the comparison
stays required.

With --summary it prints the score comparison verdict and any capture or serialization Lua in Markdown instead, for
$GITHUB_STEP_SUMMARY."""
import subprocess
import sys

DOCS = ("docs/",)
LUA = ("addon/",)
ADDON = "addon/ForeverProtLogger/"
# The files known not to reach the score build, which runs only Python on config and recorded inputs and never the
# addon (Chris, 19 December 2026). An allowlist rather than a list of model folders, because config files and other
# inputs also change scores; a file not named here keeps the comparison.
DOC_FOLDERS = ("docs/", "workflow/")
# Addon files that write what the PC pipeline reads (snapshots, pulls, self-checks, the rotation's pull records). A
# change to one is checked against the pipeline's readers (tests/test_fpl_export.py, test_addon_records.py,
# test_self_checks*.py) as well as the mock tests.
CAPTURE = tuple(ADDON + name for name in ("Events.lua", "Pulls.lua", "Rotation.lua", "RotationEvents.lua",
                                          "SelfCheck.lua", "SnapshotStore.lua", "Snapshots.lua", "Workarounds.lua"))

# What the PC service runs on Windows: the pipeline's Python (the service, the refresh and the table builds), the
# PowerShell that installs the addon and the task, the package lock it installs, and the test workflow. A pull request
# changing one runs the Windows tests before the merge (Chris, 19 December 2026), because a Windows-only failure such as
# PR 447's timeout hang passes the Ubuntu tests. Model, test and config changes wait for the Windows run on master.
WINDOWS_FILES = ("requirements.lock", ".github/workflows/tests.yml")


def windows(name: str) -> bool:
    """True for a path the PC service runs on Windows."""
    return (name.startswith("pipeline/") and name.endswith(".py")) or name in WINDOWS_FILES or (
        name.startswith("tools/") and name.endswith(".ps1"))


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
    python = any(not (n.startswith(LUA) or n.startswith(DOCS) or n.endswith(".md") or n == ".luacheckrc")
                 for n in names)
    return {"python": python, "lua": lua, "score_build": not all(score_safe(n) for n in names),
            "windows": any(windows(n) for n in names)}


def changed(base: str) -> list[str] | None:
    """The paths changed between base and HEAD, or None when they can't be listed."""
    if not base or set(base) == {"0"}:
        return None
    result = subprocess.run(["git", "diff", "--name-only", base, "HEAD"], capture_output=True, text=True)
    return result.stdout.split() if result.returncode == 0 else None


def summary(names: list[str] | None) -> str:
    """Markdown for the job summary: whether the score comparison is needed, and capture files that changed."""
    if names is None:
        return "Score comparison: required (the changed files could not be listed).\n"
    if parts(names)["score_build"]:
        lines = ["Score comparison: required (a changed file is outside the allowlist in tools/changed_parts.py)."]
    else:
        lines = ["Score comparison: not needed (only addon Lua, the TOC, tests and documentation changed). Independent "
                 "review, the full suite, ruff, luacheck and tests/measure_scenarios.py still apply."]
    found = capture(names)
    if found:
        lines.append("Capture or serialization Lua changed (" + ", ".join(found) + "): check the pipeline's readers.")
    return "\n\n".join(lines) + "\n"


def main() -> None:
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
