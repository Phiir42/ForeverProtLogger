"""Whether GitHub's checks allow the PC service (fpl_service.py) to install an upstream commit."""
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CI_FAILED = "CI failed on"
# An upstream commit on GitHub is taken only once every check it must have finished with success (REQUIRED_CHECKS
# as listed in the installed commit and in the new one, so a commit can't drop a check from its own list) and no
# other check failed (the project's rule: install after CI). The anonymous API allows 60 requests an hour; the
# service asks at most once per CHECK_S, plus one retry with a login when the repository is private.
GITHUB_REMOTE = re.compile(r"github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$")
REQUIRED_CHECKS = ".github/required-checks.txt"
CI_TIMEOUT_S = 30
CI_PAGE = 100
CI_MAX_PAGES = 5
CI_PASSED = {"success", "neutral", "skipped"}   # a check outside the required list
CI_REQUIRED_PASS = {"success"}                  # a required check that was skipped did not test the commit


def github_token() -> str | None:
    """A GitHub token for the API: FPL_GITHUB_TOKEN, else the credential git itself uses for github.com (Git
    Credential Manager on Windows), so a private repository is read with the same login that lets `git fetch`
    work. None when neither exists. Prompts are turned off: the service runs with nobody at the PC."""
    token = os.environ.get("FPL_GITHUB_TOKEN")
    if token:
        return token
    try:
        filled = subprocess.run(["git", "credential", "fill"], cwd=ROOT, input="protocol=https\nhost=github.com\n\n",
                                capture_output=True, text=True, timeout=CI_TIMEOUT_S, creationflags=NO_WINDOW,
                                env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if filled.returncode != 0:
        return None
    fields = dict(line.partition("=")[::2] for line in filled.stdout.splitlines() if "=" in line)
    return fields.get("password") or None


def tls_context() -> ssl.SSLContext:
    """The TLS context for GitHub's API: the certificate chain and host name are checked by the operating system's
    verifier (truststore; CryptoAPI on Windows), else by Python's standard context, which checks both too.
    Windows installs a trusted third-party root only when its own verifier first needs it, and Python's OpenSSL reads
    the roots already installed, so a server that moves to a root this PC has not used fails under OpenSSL with
    "unable to get issuer certificate" until something else on the PC asks Windows for that root. truststore asks."""
    try:
        import truststore
    except ImportError:   # before the service has installed a requirements.lock that pins it
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def check_runs(owner: str, repo: str, sha: str, token: str | None = None) -> list[dict]:
    """Every check run GitHub reports for commit sha (the latest run of each name), reading all pages."""
    runs: list[dict] = []
    page = 1
    context = tls_context()
    while True:
        api = (f"https://api.github.com/repos/{owner}/{repo}/commits/{sha}/check-runs"
               f"?per_page={CI_PAGE}&page={page}")
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "ForeverProtLogger-service"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        with urllib.request.urlopen(urllib.request.Request(api, headers=headers), timeout=CI_TIMEOUT_S,
                                    context=context) as response:
            found = json.load(response).get("check_runs") or []
        runs += found
        if len(found) < CI_PAGE or page >= CI_MAX_PAGES:
            return runs
        page += 1


def read_check_runs(owner: str, repo: str, sha: str) -> list[dict]:
    """check_runs without a login first (works while the repository is public, and needs no credential); on 401,
    403 or 404, which a private repository answers to an anonymous request, again with github_token()."""
    try:
        return check_runs(owner, repo, sha)
    except urllib.error.HTTPError as exc:
        if exc.code not in (401, 403, 404):
            raise
        token = github_token()
        if not token:
            raise OSError(f"HTTP {exc.code} without a login, and no GitHub credential is stored for git") from exc
        return check_runs(owner, repo, sha, token)


def ci_result(url: str, sha: str, required: set[str] | None = None) -> str | None:
    """None when commit sha may be installed: every check named in required finished with success and every other
    check GitHub ran on it passed, or the remote isn't on GitHub (a checkout without CI). Otherwise a str saying why
    it waits: no list of required checks, checks running or not yet reported, a check failed, or none readable."""
    found = GITHUB_REMOTE.search(url)
    if not found:
        return None
    if not required:
        return f"{sha[:7]} has no {REQUIRED_CHECKS}; waiting for a commit that names its checks"
    try:
        runs = read_check_runs(found[1], found[2], sha)
    except (OSError, ValueError) as exc:
        return f"cannot read CI for {sha[:7]}: {exc}"
    by_name = {run.get("name") or "?": run for run in runs}
    missing = sorted(set(required) - set(by_name))
    if missing:
        return f"CI on {sha[:7]} has not reported {', '.join(missing)} yet"
    if any(run.get("status") != "completed" for run in runs):
        return f"CI still running on {sha[:7]}"
    failed = sorted(name for name, run in by_name.items()
                    if run.get("conclusion") not in (CI_REQUIRED_PASS if name in required else CI_PASSED))
    if failed:
        return f"{CI_FAILED} {sha[:7]} ({', '.join(failed)}); waiting for a newer commit or a re-run"
    return None
