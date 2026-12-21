"""Check the exact merge tested by a successful pull request before reusing its jobs on master."""
import hashlib
import json
import os
import subprocess
import sys

import changed_parts


def proof(base, head, tree):
    return hashlib.sha256(f"{base} {head} {tree}".encode()).hexdigest()


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path], timeout=15))


def matches(run, jobs, repo, head, token, windows, docs=False):
    if (run["event"] != "pull_request" or run["conclusion"] != "success"
            or run["path"] != ".github/workflows/tests.yml" or run["head_sha"] != head
            or (run.get("head_repository") or {}).get("full_name") != repo):
        return False
    required = {"changes", "Ubuntu 3.11 " + token, "gate"}
    if not docs:
        required.add("lint")
    if windows:
        required.add("Windows 3.11")
    return required <= {job["name"] for job in jobs if job["conclusion"] == "success"}


def reuse(repo, before, parents, names, token, windows):
    # A different base, direct push, or change to the verification rules needs fresh jobs.
    if len(parents) != 2 or parents[0] != before or not names or any(
            name.startswith(".github/") or name in ("tools/ci_gate.py", "tools/changed_parts.py") for name in names):
        return False
    head = parents[1]
    prefix = f"repos/{repo}/actions"
    try:
        runs = api(f"{prefix}/workflows/tests.yml/runs?event=pull_request&head_sha={head}&per_page=5")
        for run in runs["workflow_runs"][:5]:
            if run["conclusion"] != "success":
                continue
            jobs = api(f"{prefix}/runs/{int(run['id'])}/jobs")["jobs"]
            if matches(run, jobs, repo, head, token, windows, changed_parts.suite(names) == "docs"):
                print(f"Verified PR run {run['id']} for both parents and the merged tree.", file=sys.stderr)
                return True
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print("Cannot verify the PR run. Running fresh checks.", file=sys.stderr)
    return False


def plan():
    base = os.environ["BASE"]
    names = changed_parts.changed(base)
    # The PR checkout is GitHub's test merge. A normal merge commit has the same two parents and tree.
    fields = subprocess.check_output(["git", "show", "-s", "--format=%T %P", "HEAD"], text=True).split()
    tree, parents = fields[0], fields[1:]
    token = proof(*parents, tree) if len(parents) == 2 else tree
    flags = changed_parts.parts(names) if names is not None else dict.fromkeys(changed_parts.parts([]), True)
    verified = os.environ["GITHUB_EVENT_NAME"] == "push" and reuse(
        os.environ["GITHUB_REPOSITORY"], base, parents, names, token, flags["windows"])
    for name, value in dict(flags, reuse=verified).items():
        print(f"{name}={str(value).lower()}")
    print(f"proof={token}")
    print(f"suite={changed_parts.suite(names)}")


def passed(results, reused, windows, docs=False):
    expected = {"changes": "success", "quick": "success", "lint": "success", "windows": "success"}
    if reused:
        expected.update(quick="skipped", lint="skipped")
    if docs:
        expected["lint"] = "skipped"
    if reused or not windows:
        expected["windows"] = "skipped"
    return results == expected


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        needs = json.loads(os.environ["RESULTS"])
        outputs = needs["changes"]["outputs"]
        results = {name: job["result"] for name, job in needs.items()}
        print(results)
        valid = passed(results, outputs["reuse"] == "true", outputs["windows"] == "true", outputs["suite"] == "docs")
        sys.exit(0 if valid else 1)
    plan()
