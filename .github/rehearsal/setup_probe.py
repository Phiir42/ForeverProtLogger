import subprocess, tempfile
from pathlib import Path
from unittest import mock
from pipeline import pc_service, version_marks as m, version_service as vs, version_setup as s, versions as v
def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *map(str, args)],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
    t = Path(t).resolve()
    origin, home, base = t / "origin.git", t / "home", t / "service"
    git(t, "init", "-q", "--bare", "-b", "main", origin)
    git(t, "clone", "-q", origin, home)
    git(home, "checkout", "-q", "-B", "main")
    git(home, "commit", "-q", "--allow-empty", "-m", "one")
    git(home, "push", "-q", "-u", "origin", "main")
    git(home, "checkout", "-q", "-b", "side")
    git(home, "commit", "-q", "--allow-empty", "-m", "side")
    git(home, "push", "-q", "-u", "origin", "side")
    side = git(home, "rev-parse", "HEAD")
    version = base / "versions" / f"0001-{side[:12]}"
    version.mkdir(parents=True)
    git(t, "clone", "-q", "-b", "side", origin, version / "code")
    git(home, "checkout", "-q", "main")
    git(home, "commit", "-q", "--allow-empty", "-m", "two")
    git(home, "push", "-q", "origin", "main")
    v.set_home(version / "code", home)
    m.put_mark(version, "ready", "env")
    m.put_mark(version, "confirmed")
    with (mock.patch.object(s, "record", return_value=b"{}"),
          mock.patch.object(s, "can_run", return_value=v.Run([], 0, "", "")),
          mock.patch.object(v, "install", side_effect=v.Failed("INSTALL REACHED"))):
        try:
            print("REUSED", s.prepare(home, base, True, [])["version"])
        except v.Failed as exc:
            print(exc)
    with mock.patch.object(pc_service, "ROOT", version / "code"):
        print("UPDATE:", vs.Updates(base, v.Settings(home, str(origin), "main"), {}).found())
import tempfile
from pathlib import Path
from unittest import mock
from pipeline import version_marks as m, version_setup as s, versions as v
for data in (b"", b"MZ"):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        t = Path(t).resolve()
        home, base = t / "home", t / "service"
        (home / "inputs").mkdir(parents=True)
        old = base / "versions" / "0001-aaaaaaaaaaaa"
        (old / "code").mkdir(parents=True)
        v.set_home(old / "code", home)
        m.put_mark(old, "ready", "env")
        m.put_mark(old, "confirmed")
        python = v.env_python(base / "env" / "env")
        python.parent.mkdir(parents=True)
        python.write_bytes(data)
        with (mock.patch.object(s, "record", return_value=b"{}"),
              mock.patch.object(s, "verified", return_value=("u", "main", "b" * 40)),
              mock.patch.object(v, "renew"), mock.patch.object(v, "fetch"),
              mock.patch.object(v, "install", side_effect=v.Failed("INSTALL REACHED"))):
            try:
                s.prepare(home, base, True, [])
            except Exception as exc:
                print(data, type(exc).__name__, exc)
