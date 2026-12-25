"""Expected gain from repeated runs. python career.py L careers"""
import sys,random,itertools,collections,functools,json; sys.path.insert(0,'W60')
import acq as Q, best as B
L=int(sys.argv[1]); N=int(sys.argv[2]); C,src,spec=Q.load(L)
import os
M=os.environ.get('METRIC','balanced'); EX=os.environ.get('EXCL','').split(',') if os.environ.get('EXCL') else []; SC=float(os.environ.get('DEF','1'))
def bal(p):
    m=C([tuple(p)])[0][1]; return dict(m,balanced=m[M])
if SC!=1:
    g0=B.gs._MeasuredPlans._weapon_groups; K={'Defense':SC,'Dodge (1%)':SC,'Parry (1%)':SC,'Block value':SC,'Block (1%)':SC,'Armor':(SC+.65-.55)}
    def g(self,plans): return {k:{i:{n:v*K.get(n,1) for n,v in d.items()} for i,d in x.items()} for k,x in g0(self,plans).items()}
    B.gs._MeasuredPlans._weapon_groups=g
FACT=[float(x) for x in sys.argv[3].split(',')] if len(sys.argv)>3 else None
kro={s for s,r in C.worn.items() if "Krol'dok" in r['name']}
inv=[o for o in C.inv if o['slot'] not in B.SKIP and o['item']['name'] in spec and Q.plate(spec[o['item']['name']])]
val={}
for o in inv: val[(o['item']['name'],o['slot'])]=bal((o,))['balanced']
def pair(names):  # set terms from the evaluator
    p=[max((o for o in inv if o['item']['name']==n),key=lambda o:val[(n,o['slot'])]) for n in names]; return bal(p)['balanced']-sum(val[(o['item']['name'],o['slot'])] for o in p)
ref={1:'Foreman\'s Head Protector',3:'Stockade Pauldrons',5:'Energized Chestplate',7:'Legplates of Valor',10:"Warder's Gloves"}
KR=[0,0]+[sum(pair([ref[s] for s in c]) for c in itertools.combinations(ref,k))/len(list(itertools.combinations(ref,k))) for k in range(2,6)]
dk=['Deathbone Girdle','Deathbone Sabatons','Deathbone Legguards','Deathbone Chestplate','Deathbone Gauntlets']
DS=[0,0,pair(dk[:2]),pair(dk[:3]),pair(dk[:4])-KR[2],pair(dk)-KR[3]]
print('Krol\'dok terms',[round(x,1) for x in KR],'Deathbone terms',[round(x,1) for x in DS])
slots=collections.defaultdict(list)
for (n,s),v in val.items(): slots[s].append((v,n))
@functools.lru_cache(None)
def best(owned):
    st={(0,0):0.}      # (krol'dok broken, deathbone worn) -> value; rings may not repeat an item, small effect ignored
    for s,row in slots.items():
        cand=[(v,n) for v,n in row if n in owned]
        plain=max((v for v,n in cand if not n.startswith('Deathbone')),default=None); db=max((v for v,n in cand if n.startswith('Deathbone')),default=None)
        if plain is None and db is None: continue
        new=dict(st)
        for (k,d),x in st.items():
            for v,dd in ((plain,0),(db,1)):
                if v is None: continue
                key=(k+(s in kro),d+dd)
                if new.get(key,-1e9)<x+v: new[key]=x+v
        st=new
    return max(x+KR[k]+DS[d] for (k,d),x in st.items())
drops=collections.defaultdict(list)
for n in {n for n,_ in val}:
    if (spec[n].get('req_level') or 0)>L or max(v for (m,_),v in val.items() if m==n)<=0 and not n.startswith('Deathbone'): continue
    d,ch=Q.where(spec[n])
    if any(n.startswith(e) for e in EX): continue
    if d and (spec[n].get('from') not in Q.SUMMON): drops[d].append((n,ch))
quests=[n for n in {n for n,_ in val} if Q.kind(spec[n])=='quest' and (spec[n].get('req_level') or 0)<=L]
print('all listed quest rewards together',round(best(frozenset(quests)),1),[n for n in quests if best(frozenset(quests))-best(frozenset(q for q in quests if q!=n))>.3])
START={'nothing bought':frozenset(),'sword and shield bought':frozenset(n for n in ('Sageblade','Evergreen Shield') if n in {a for a,_ in val}),
 'sword, shield, shoulders bought':frozenset(n for n in ('Sageblade','Evergreen Shield','Stockade Pauldrons') if n in {a for a,_ in val})}
def one(start,d,win,r,runs):
    own=set(start); out=[]
    for k in range(runs):
        for n,ch in drops[d]:
            if n not in own and r.random()<ch*win: own.add(n)
        out.append(best(frozenset(own)))
    return out
frac={'Blackrock Depths':1.}
for sn,start in START.items():
    print(f'\n== {sn}: start {best(start):+.0f}')
    for win in (1.,.5):
        rows=[]
        for d in drops:
            r=random.Random(5); cs=[one(start,d,win,r,20) for _ in range(N)]; b=best(start)
            rows.append((d,[sum(c[i] for c in cs)/N-b for i in (0,4,9,19)]))
        rows.sort(key=lambda x:-x[1][1]/Q.MIN[x[0]])
        print(f' win {win:.0%} | dungeon, min | gain after 1, 5, 10, 20 runs | per hour over the first 5')
        for d,g in rows: print(f"   {d:<22}{Q.MIN[d]:>4} | "+' '.join(f'{x:6.1f}' for x in g)+f" | {60*g[1]/5/Q.MIN[d]:5.1f}")
print('\nWhat drives each dungeon (value alone, chance):')
for d in drops: print('  ',d,[(n,round(max(v for (m,_),v in val.items() if m==n)),f'{ch:.0%}') for n,ch in sorted(drops[d],key=lambda x:-x[1]*max(v for (m,_),v in val.items() if m==x[0]))[:7]])
# Lightforge pieces for the chain
def need(chs,win,r):
    t=0; left=dict(chs)
    while left:
        t+=1; left={n:c for n,c in left.items() if r.random()>=c*win}
    return t
LF={'Stratholme undead':{'legs':.09},'Stratholme live':{'gloves':.18,'boots':.14},'Scholomance':{'helm':.09},'Upper Blackrock Spire':{'chest':.10,'shoulders':.17}}
for win in (1.,.5):
    r=random.Random(3); T=[]; R=collections.Counter()
    for _ in range(4000):
        x={d:need(c,win,r) for d,c in LF.items()}; R.update(x); T.append(sum(Q.MIN[d]*k for d,k in x.items())/60)
    T.sort(); print(f'Lightforge pieces, win {win:.0%}: runs',{d:round(k/4000,1) for d,k in R.items()},'hours median',round(T[2000]),'middle half',round(T[1000]),round(T[3000]),'mean',round(sum(T)/4000))
