"""Name-free character sheets of all saved snapshots, for the overnight mechanics study.
Run from a checkout:  python sheets.py SAVED_VARIABLES_COPY OUT.json.gz   (reads only the copy and the archive beside it)"""
import sys, os, gzip, json
sys.path.insert(0, os.getcwd())
from pipeline import fpl_sv as sv

CUT = 1797958800     # 12:00 ET, 22 December 2026: later snapshots are reserved
db = sv.load_sv(sys.argv[1])
snaps = [s for s in sv.snapshots(db) if s.get("time", 0) < CUT]
try:
    sv.restore_slimmed(db, snaps)
except Exception as err:
    print("restore_slimmed:", repr(err))


def rows_of(x):
    return list(x.values()) if isinstance(x, dict) else (x or [])


def few(x, keys):
    return [{k: r.get(k) for k in keys if r.get(k) is not None} for r in rows_of(x) if isinstance(r, dict)]


out = []
for s in snaps:
    eq = s.get("equipped")
    gear = {str(k): {q: v.get(q) for q in ("item_id", "id", "name", "enchant_id", "enchant") if v.get(q) is not None}
            for k, v in (eq.items() if isinstance(eq, dict) else enumerate(eq or [])) if isinstance(v, dict)}
    tal = s.get("talents")
    out.append(dict(id=s["id"], time=s["time"], level=sv.level_of(s), stats=s.get("stats"), gear=gear,
                    auras=few(s.get("auras"), ("name", "spell_id", "duration", "v_remaining", "count", "filter")),
                    talents=tal, spells=few((s.get("spellbook") or {}).get("spells"), ("name", "rank", "spell_id", "mana_cost", "tooltip", "lines", "text"))))
text = json.dumps(out)
print(len(out), "snapshots, 'Player-' in text:", "Player-" in text, "keys of equipped/spell samples:",
      [sorted(r) for r in rows_of(snaps[-1].get("equipped"))[:1] if isinstance(r, dict)],
      [sorted(r) for r in rows_of(snaps[-1].get("spellbook"))[:1] if isinstance(r, dict)])
with gzip.open(sys.argv[2], "wt", encoding="utf-8") as fh:
    fh.write(text)
