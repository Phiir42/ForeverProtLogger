"""Run the refresh once from master and once from claude/lua-reader on copies of the PC's data; report differences.

Writes only under %TEMP%/fpl-reader-check and git worktree metadata (removed at the end). Nothing is installed
(--no-deploy). Run with C:/CharacterExport/.venv/Scripts/python.exe."""
import difflib, hashlib, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
import yaml

REPO = Path(r"C:\CharacterExport")
PY = REPO / ".venv" / "Scripts" / "python.exe"
TOP = Path(tempfile.gettempdir()) / "fpl-reader-check"
REFS = {"old": "origin/master", "new": "origin/claude/lua-reader"}


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)


consts = yaml.safe_load((REPO / "config" / "constants.yaml").read_text(encoding="utf-8"))
live_sv = Path(consts["paths"]["saved_variables"])
if TOP.exists():
    for name in REFS:
        git("worktree", "remove", "--force", str(TOP / name))
    shutil.rmtree(TOP)
TOP.mkdir(parents=True)
print(git("fetch", "--quiet", "origin", "master", "claude/lua-reader").stderr.strip() or "fetched")
procs = {}
start = time.time()
for name, ref in REFS.items():
    wt = TOP / name
    r = git("worktree", "add", "--detach", str(wt), ref)
    print(name, ref, git("rev-parse", ref).stdout.strip(), r.returncode, r.stderr.strip()[-200:])
    shutil.copytree(REPO / "inputs" / "auto", wt / "inputs" / "auto", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("*.lock", "*.part", ".build-*"))
    sv = TOP / f"sv-{name}" / live_sv.name
    sv.parent.mkdir()
    shutil.copy2(live_sv, sv)
    log = open(TOP / f"{name}.log", "w", encoding="utf-8")
    procs[name] = (subprocess.Popen([str(PY), "pipeline/fpl_refresh.py", "--no-deploy", "--no-cache", "--sv", str(sv)],
                                    cwd=wt, stdout=log, stderr=subprocess.STDOUT), log)
for name, (p, log) in procs.items():
    code = p.wait()
    log.close()
    print(f"{name}: refresh exit {code} after {time.time() - start:.0f} s")
    print("   last lines:", " / ".join((TOP / f"{name}.log").read_text(encoding="utf-8").strip().splitlines()[-4:]))


def changed(root):
    base = root / "inputs" / "auto"
    return {p.relative_to(base).as_posix(): p for p in base.rglob("*") if p.is_file() and p.stat().st_mtime >= start}


old, new = changed(TOP / "old"), changed(TOP / "new")
print("files written: old", len(old), "new", len(new))
for key in sorted(set(old) - set(new)):
    print("only old wrote", key)
for key in sorted(set(new) - set(old)):
    print("only new wrote", key)
same = 0
for key in sorted(set(old) & set(new)):
    a, b = old[key].read_bytes(), new[key].read_bytes()
    if a == b:
        same += 1
        continue
    print(f"DIFFERS {key} ({len(a)} vs {len(b)} bytes)")
    if key.endswith((".xz", ".gz")):
        continue
    lines = list(difflib.unified_diff(a.decode("utf-8", "replace").splitlines(), b.decode("utf-8", "replace").splitlines(),
                                      "old", "new", n=0, lineterm=""))
    for ln in lines[:40]:
        print("   ", ln[:200])
    if len(lines) > 40:
        print(f"    ... {len(lines) - 40} more diff lines")
print("identical files:", same)
for name in REFS:
    print("remove worktree", name, git("worktree", "remove", "--force", str(TOP / name)).returncode)
git("worktree", "prune")
