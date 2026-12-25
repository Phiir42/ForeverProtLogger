"""What each piece adds: alone, within the best set, and Krol'dok against the rest. python steps.py L scenario [maxlevel]"""
import sys, json, itertools
sys.path.insert(0,'W60')
import best as B, sets as S
if __name__=='__main__':
    L=int(sys.argv[1]); name=sys.argv[2]; cut=int(sys.argv[3]) if len(sys.argv)>3 else 60; ban=set(sys.argv[4].split(',')) if len(sys.argv)>4 else set()
    data,cache,cap,src=S.prepare(L); C=B.Common(cache,cap); B.SRC.update(src); sc=B.scenarios(src)
    lv=lambda n:(src.get(n) or (0,0,0))[2] or 0
    allow=lambda n:sc[name](n) and lv(n)<=cut
    f=lambda m:f"{m['balanced']:.0f} (survival {m['survival']:.0f}, threat {m['threat']:+.1f}%)"
    kro={s for s,r in C.worn.items() if "Krol'dok" in r['name']}
    free,m=B.find(C,allow,ban=ban); print(L,name,'items to',cut,'FREE',f(m),[o['item']['name'] for o in free])
    B.SKIP=B.SKIP|kro; keep,mk=B.find(C,allow,ban=ban); B.SKIP=B.SKIP-kro; print('  KEEP Krol\'dok 5/5',f(mk),[o['item']['name'] for o in keep])
    # one Krol'dok slot replaced; two...: best with k broken
    for o in free:
        rest=tuple(x for x in free if x is not o); a=C([rest])[0][1]['balanced']; b=C([(o,)])[0][1]
        print(f"   {o['slot']:>2} {o['item']['name']:<34} alone {b['balanced']:+6.1f} (survival {b['survival']:+.1f})  last piece of the set {m['balanced']-a:+6.1f}  {src.get(o['item']['name'],('owned',))[:3]}")
    ks=[o for o in free if o['slot'] in kro]; others=tuple(o for o in keep)
    for k in range(len(ks)+1):
        rows=C([others+c for c in itertools.combinations(ks,k)]); r=max(rows,key=lambda r:r[1]['balanced']); print(f"   {k} Krol'dok pieces replaced: {f(r[1])}",[o['item']['name'] for o in r[0] if o['slot'] in kro])
