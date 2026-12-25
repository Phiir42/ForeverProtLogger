"""Realistic steps at 60, played fight by fight. python real.py L runs"""
import sys,math,os; W=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,W)
import best as B, sets as S, forge, obj as O, acq as Q, base
if __name__=='__main__':
    L=int(sys.argv[1]); runs=int(sys.argv[2])
    data,cache,cap,src=S.prepare(L); C=B.Common(cache,cap); B.SRC.update(src); V=B.Verify(L,*forge.forge(L)); spec={i['name']:i for i in base.cands()[0]['items']}
    have={o['item']['name'] for o in C.inv}
    def plan(names):
        p=[]
        for n in names:
            o=[o for o in C.inv if o['item']['name']==n and o['slot'] not in {q['slot'] for q in p}]
            if not o: print('missing',n); continue
            p.append(max(o,key=lambda o:C([(o,)])[0][1]['balanced']))
        return tuple(p)
    sm={n for n,i in spec.items() if Q.kind(i)=='smith'}|{'Deathbone Gauntlets'}; off={n for n,i in spec.items() if not Q.plate(i)}; rare={n for n,i in spec.items() if Q.kind(i)=='rare'}
    smith={n for n in sm if n!='Deathbone Gauntlets'}
    sc=B.scenarios(src)
    D,_=B.find(C,sc['dungeon'],ban=sm|off|rare); Ds,_=B.find(C,sc['dungeon'],ban=off|rare|{'Deathbone Gauntlets'})
    buy=['Sageblade','Evergreen Shield']; sf='Soulforge '
    G={'shield bought':['Evergreen Shield'],'sword and shield bought':buy,'plus Stockade Pauldrons':buy+['Stockade Pauldrons'],
     'chain step 1 (bracers) with sword and shield':buy+[sf+'Wristguards'],
     'chain steps 1-2':buy+[sf+x for x in ('Wristguards','Waistguard','Handguards')],
     'chain steps 1-3':buy+[sf+x for x in ('Wristguards','Waistguard','Handguards','Sabatons','Legguards','Pauldrons')],
     'chain done':buy+[sf+x for x in ('Wristguards','Waistguard','Handguards','Sabatons','Legguards','Pauldrons','Faceguard','Chestguards')]}
    P={k:plan([n for n in v if n in have]) for k,v in G.items()}; P['best bosses, quests and shop, not a blacksmith']=D; P['the same, blacksmith']=Ds
    ref={b:V.play(b,V.kroldok(b,V.b[b][1],B.RES,runs),runs) for b in V.b}
    for k,p in P.items():
        m=C([p])[0][1]; out=[]
        for i,b in enumerate(C.lab+['Single boss']):
            r=V.play(b,O.cases_for(C,V,b,i,p),runs); out.append((100*(r['survival']/ref[b]['survival']-1),100*(r['threat']/ref[b]['threat']-1),100*(r['seconds']/ref[b]['seconds']-1)))
        print(f"{k}: score {m['balanced']:+.0f} | survival cost 1/2-4/5+/boss "+' '.join(f'{x[0]:+.0f}' for x in out)+'% | threat '+' '.join(f'{x[1]:+.0f}' for x in out)+'% | seconds '+' '.join(f'{x[2]:+.1f}' for x in out)+'%',flush=True)
        if 'best' in k or 'same' in k: print('    ',[f"{o['item']['name']} ({src.get(o['item']['name'],('owned',''))[1]})" for o in sorted(p,key=lambda o:o['slot'])])
