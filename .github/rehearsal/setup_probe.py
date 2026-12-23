import tempfile
from pathlib import Path
from unittest import mock
from pipeline import version_marks as m, version_setup as s, versions as v
for text in ("gone", "", "\0"):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        t = Path(t).resolve()
        home, base = t / "home", t / "service"
        old = base / "versions" / "0001-aaaaaaaaaaaa"
        m.put_mark(old, "ready", text)
        m.put_mark(old, "confirmed")
        with (mock.patch.object(s, "record", return_value=b"{}"),
              mock.patch.object(s, "verified", return_value=("u", "main", "b" * 40)),
              mock.patch.object(v, "renew"), mock.patch.object(v, "fetch"),
              mock.patch.object(v, "install", side_effect=v.Failed("INSTALL REACHED"))):
            try:
                s.prepare(home, base, True, [])
            except Exception as exc:
                print(repr(text), type(exc).__name__, exc)
import json, os, subprocess, sys, tempfile
from pathlib import Path
from unittest import mock
from pipeline import version_marks as m, version_setup as s, versions as v
root = Path.cwd()
def git(*args):
    return subprocess.run(["git", *map(str, args)], check=True, capture_output=True, text=True).stdout.strip()
commit = git("rev-parse", "HEAD")
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
    t = Path(t).resolve()
    os.environ["USERPROFILE"] = str(t / "profile")
    a, b, base = t / "a", t / "b", t / "service"
    for home in (a, b):
        (home / "inputs" / "auto").mkdir(parents=True)
        (home / "config").mkdir()
        (home / "config" / "local.yaml").write_text(json.dumps({"paths": {"forever_root": str(t / "game")}}))
    version = base / "versions" / f"0001-{commit[:12]}"
    code = version / "code"
    code.parent.mkdir(parents=True)
    git("clone", "-q", root, code)
    git("-C", code, "checkout", "-q", "--detach", commit)
    (code / ".data-home").write_text(str(a))
    m.put_mark(version, "ready", "env")
    with (mock.patch.object(s, "verified", return_value=("u", "main", commit)),
          mock.patch.object(v, "renew"), mock.patch.object(v, "fetch"),
          mock.patch.object(v, "env_python", return_value=Path(sys.executable)),
          mock.patch.object(v, "install", side_effect=v.Failed("INSTALL REACHED"))):
        try:
            print("REUSED", s.prepare(b, base, True, [], t)["version"])
        except v.Failed as exc:
            print(exc)
    (base / "settings.json").write_bytes((base / "next" / "settings.json").read_bytes())
    done = subprocess.run([sys.executable, str(code / "pipeline" / "version_service.py"), str(base)],
                          capture_output=True, text=True, timeout=30)
    print(done.returncode, done.stdout.strip(), done.stderr[-500:])
