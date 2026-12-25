"""Sets chosen by today's score and by damage, played with harder enemies. python obj.py L runs [seed]"""
import sys, math
sys.path.insert(0,'W60')
import best as B, sets as S, forge
from research import flip_assumptions as fa
def cases_for(C,V,band,i,plan):
    d,char=B.net(C,min(i,2),plan); b=band
    lost=d.get("Krol'dok Resolve healing",0)<0; st=d.get('Stacking Stamina',0)<0
    keep=V.kroldok(b,V.b[b][1],0. if lost else B.RES,1)
    if st: keep=V.b[b][1] if lost else [(w,(B.replace(c,ogre=o.ogre),e,x)) for (w,(c,e,x)),(_,(o,_,_)) in zip(keep,V.b[b][1])]
    old=V.b[b]; V.b[b]=(old[0],keep); cs,left=V.cases(b,d,char); V.b[b]=old
    return cs
def harder(cs,f): return cs if f==1 else [(w,(c,fa.enemy_damage(e,f),x)) for w,(c,e,x) in cs]
if __name__=='__main__':
    L=int(sys.argv[1]); runs=int(sys.argv[2]); seed=int(sys.argv[3]) if len(sys.argv)>3 else 0
    data,cache,cap,src=S.prepare(L); C=B.Common(cache,cap); B.SRC.update(src); sc=B.scenarios(src); V=B.Verify(L,*forge.forge(L))
    plans={'worn now':()}
    for name in ('dungeon','chain'):
        inv=[o for o in C.inv if o['slot'] not in B.SKIP and (o['item']['name'] not in src or sc[name](o['item']['name']))]
        res,_=B.gs.search(inv,C.worn,C,1); top,m=max(res,key=lambda r:r[1]['balanced']); plans[name+' balanced']=top
        for q in (None,0,.25,.5,.75):
            ok=[r for r in res if q is None or r[1]['survival']>=q*m['survival']]
            p=max(ok,key=lambda r:r[1]['damage']); plans[f"{name} damage, "+('no floor' if q is None else f'survival at least {q:.0%} of balanced')]=p[0]
    print('Level',L,'| runs a shape',runs,'| seed',seed,'| survival cost is healer mana per pull, lower is better; everything simulated on projected enemies\n')
    done={}
    for n,p in plans.items():
        r=C([tuple(p)])[0][1]; key=tuple(sorted(o['item']['name'] for o in p))
        print(f"### {n}"+(f' (same set as {done[key]})' if key in done else '')); done.setdefault(key,n)
        if p: print(f"  score: balanced {r['balanced']:.0f}, survival {r['survival']:.0f}, threat {r['threat']:+.1f}%, damage {r['damage']:+.1f}%, mana {r['mana']:.0f}\n  "+', '.join(f"{o['slot']}:{o['item']['name']}" for o in sorted(p,key=lambda o:o['slot'])))
    print()
    for key,n in done.items():
        p=plans[n]; print('###',n)
        for i,b in enumerate(C.lab+['Single boss']):
            cs=cases_for(C,V,b,i,p); r=V.play(b,cs,runs,seed)
            print(f"  {b:<14} sec {r['seconds']:.2f} dps {r['dps']:.1f} threat {r['threat']:.0f} spend {r['spend']:.0f} healer mana {r['healer_mana']:.3f} lowest {r['lowest']:.3f} survival {r['survival']:.3f} ± {r['survival_se']:.3f} | died% x1 {100*r['died']:.1f} "+' '.join(f"x{f} {100*V.play(b,harder(cs,f),runs,seed)['died']:.1f}" for f in (1.5,2,2.5)),flush=True)
