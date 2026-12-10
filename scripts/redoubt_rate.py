"""Redoubt's proc chance by what hit you: each Redoubt aura applied or refreshed on you is credited to the hostile
attack that reached you within 0.06 s before it.

Usage: python scripts/redoubt_rate.py --guid Player-... LOG [LOG ...]
"""
import argparse
import collections
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse_combatlog as pc  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("--guid", required=True, help="your player GUID, as the log writes it")
ap.add_argument("logs", nargs="+")
args = ap.parse_args()
ME = args.guid
tot_n=collections.Counter(); tot_p=collections.Counter()
for path in args.logs:
    st={"events":collections.Counter(),"bad_lines":0,"unexpected_layout":collections.Counter()}
    last=None
    for e in pc.iter_events(path,st):
        if e.dst==ME and e.spell_name=="Redoubt" and e.ev in ("SPELL_AURA_APPLIED","SPELL_AURA_REFRESH"):
            if last and 0<=e.t-last[0]<=0.06 and not last[2]:
                tot_p[last[1]]+=1; last[2]=True
            continue
        if e.dst==ME and pc.is_hostile_npc(e.src,e.src_flags):
            if e.ev=="SWING_DAMAGE":
                d=pc.damage_fields(e.sfx); k="swing "+("crit" if d["crit"] else "blocked" if d["blocked"] else "hit")
            elif e.ev=="SWING_MISSED": k="swing "+pc.miss_fields(e.sfx)["miss_type"].lower()
            elif e.ev=="SPELL_DAMAGE":
                d=pc.damage_fields(e.sfx); k=("special " if (e.school or 0)==1 else "spell ")+("blocked" if d["blocked"] else "hit")
            elif e.ev=="SPELL_MISSED": k=("special " if (e.school or 0)==1 else "spell ")+pc.miss_fields(e.sfx)["miss_type"].lower()
            else: continue
            tot_n[k]+=1; last=[e.t,k,False]
for k in sorted(tot_n, key=lambda k:-tot_n[k]):
    n,p=tot_n[k],tot_p[k]
    if n<20: continue
    r=p/n; print(f"{k:22s} n={n:5d} procs={p:4d} rate={100*r:5.1f}% +/- {100*math.sqrt(r*(1-r)/n):.1f}")
