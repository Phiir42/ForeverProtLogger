"""Scratch: logged armor of enemies by level from the dungeon history, against today's line.
python armor.py dungeon-history.json"""
import json, sys, statistics as st
from collections import defaultdict
h = json.load(open(sys.argv[1], encoding="utf-8"))
seen = defaultdict(list); missing = defaultdict(int); total = defaultdict(int); boss = {}
sessions = h["sessions"]
for key, s in sessions.items():
    if s.get("projected") or key[:10] > "2026-12-22": continue
    for r in s["rows"]:
        for e in r.get("roster") or r.get("enemies") or ():
            lv = e.get("level") or 0
            if lv <= 0: continue
            total[lv] += 1
            if e.get("armor") is None: missing[lv] += 1; continue
            seen[e.get("id"), lv, bool(r.get("profile")) and e.get("name") in (r.get("profile") or "")].append(e["armor"])
by = defaultdict(list)
for (i, lv, b), v in seen.items(): by[lv, b].append(st.median(v))
print("level boss | creatures | logged armor min q1 median q3 max | today's line | enemies, without armor")
for (lv, b), v in sorted(by.items()):
    v.sort(); n = len(v)
    print(lv, "boss" if b else "-", "|", n, "|", *(round(x) for x in (v[0], v[n//4], st.median(v), v[3*n//4], v[-1])), "|", round(50.4*lv-217), "|", total[lv], missing[lv])
