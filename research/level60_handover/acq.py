"""How fast gear improves by farming each dungeon. python acq.py L careers [win] [defense scale]"""
import sys, json, time, math, random, collections, itertools
sys.path.insert(0,'W60')
import best as B, sets as S, base
SIDE=lambda f:None
UND={"Nerub'enkan",'Baron Rivendare','Baroness Anastari','Black Guard Swordsmith','Magistrate Barthilas','Maleki the Pallid','Ramstein the Gorger','Stonespine'}
LIVE={'Cannon Master Willey','Crimson Hammersmith','Ezra Grimm','Hearthsinger Forresten','Malor the Zealous','Skul','The Unforgiven','Timmy the Cruel'}
MIN={'Scholomance':44,'Stratholme undead':54,'Stratholme live':54,'Lower Blackrock Spire':50,'Upper Blackrock Spire':50,'Dire Maul East':44,'Dire Maul West':44,'Dire Maul North':44,'Blackmaw Hold':58,"The Shaper's Terrace":51,'Blackrock Depths':92,'Sunken Temple':53}
DB={'Deathbone Girdle':.110,'Deathbone Sabatons':.100,'Deathbone Legguards':.102,'Deathbone Chestplate':.105}
SUMMON={'Kormok','Lord Valthalak','Isalien','Mor Grayhoof',"Lord Hel'nurath",'Skul','Panzor the Invincible','Burning Felguard','Spirestone Butcher','Spirestone Lord Magus','Bannok Grimaxe','Jed Runewatcher','Sothos and Jarien\'s Heirlooms','Hearthsinger Forresten','Stonespine'}
def where(it):
    p,f=it.get('place'),it.get('from') or ''; ch=it.get('chance')
    if it['name'] in DB: return 'Scholomance',DB[it['name']]
    if it['name']=='Lightforge Boots': return 'Stratholme live',.14
    if p=='Stratholme': p='Stratholme undead' if f in UND else 'Stratholme live' if f in LIVE else None
    return (p,ch) if ch and p in MIN else (None,None)
def kind(it):
    f=it.get('from') or ''
    if 'upgrade chain' in f: return 'chain'
    if f.startswith('Quest') or f.startswith('Vendor'): return 'quest'
    if 'bind on equip' in f or 'World drop' in f: return 'buy'
    if f.startswith('Blacksmithing'): return 'smith'
    if where(it)[0]: return 'drop'
    return 'rare'
def load(L):
    data,cache,cap,src=S.prepare(L); C=B.Common(cache,cap); B.SRC.update(src)
    spec={i['name']:i for i in base.cands()[0]['items']}
    return C,src,spec
def plate(it): return not (it.get('armor_type') and it['equip_loc']!='INVTYPE_CLOAK')
if __name__=='__main__':
    L=int(sys.argv[1]); t=time.time(); C,src,spec=load(L); print('loaded',round(time.time()-t))
    bal=lambda p:C([tuple(p)])[0][1]
    inv=[o for o in C.inv if o['slot'] not in B.SKIP and o['item']['name'] in spec and plate(spec[o['item']['name']])]
    one={}
    for o in inv:
        m=bal((o,)); n=o['item']['name']
        if n not in one or m['balanced']>one[n][0]['balanced']: one[n]=(m,o)
    print(len(one),'items',round(time.time()-t))
    for k in ('quest','buy','smith','drop','rare','chain'):
        rows=sorted(((m['balanced'],m['survival'],m['threat'],n,o['slot'],src[n]) for n,(m,o) in one.items() if kind(spec[n])==k),reverse=True)[:26]
        print('##',k); [print(f"  {a:+6.1f} surv {b:+6.1f} thr {c:+5.1f}% slot {s:>2} {n} {q}") for a,b,c,n,s,q in rows if a>0]
