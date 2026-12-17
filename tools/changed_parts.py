"""Which parts of the repository a change touches, for the CI workflow's job conditions.

Prints `python=true|false` and `lua=true|false` lines for $GITHUB_OUTPUT. lua: a file under addon/ or .luacheckrc
changed. python: any other file changed outside docs/ and the Markdown files (code, tests, config, the workflow
itself). When the base commit is missing (a new branch, a force push) or git can't compare, both are true, so the
full set of jobs runs."""
import subprocess
import sys

DOCS = ("docs/",)
LUA = ("addon/",)


def parts(names: list[str]) -> dict[str, bool]:
    """{"python": ..., "lua": ...} for the changed paths names (forward slashes, relative to the root)."""
    lua = any(n.startswith(LUA) or n == ".luacheckrc" for n in names)
    python = any(not (n.startswith(LUA) or n.startswith(DOCS) or n.endswith(".md") or n == ".luacheckrc")
                 for n in names)
    return {"python": python, "lua": lua}


def changed(base: str) -> list[str] | None:
    """The paths changed between base and HEAD, or None when they can't be listed."""
    if not base or set(base) == {"0"}:
        return None
    result = subprocess.run(["git", "diff", "--name-only", base, "HEAD"], capture_output=True, text=True)
    return result.stdout.split() if result.returncode == 0 else None


def main() -> None:
    names = changed(sys.argv[1] if len(sys.argv) > 1 else "")
    found = parts(names) if names is not None else {"python": True, "lua": True}
    for key, value in found.items():
        print(f"{key}={'true' if value else 'false'}")


if __name__ == "__main__":
    main()
