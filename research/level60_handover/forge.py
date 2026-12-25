"""Raise the saved level 54 character to level L, in memory only."""
import copy, re, sys
sys.path.insert(0,'R60'); sys.path.insert(0,'W60')
import base
from pipeline import recordings, fpl_items, fpl_sv
# classic human paladin base stats with the Undead offsets he shows at 48-54 (linear between checked ends)
B54=dict(STR=92,AGI=57,STA=90,INT=61,SPI=72); B60=dict(STR=104,AGI=63,STA=101,INT=68,SPI=80)
HP0={54:842,60:1101}; MB={54:1365,55:1392,56:1419,57:1446,58:1458,59:1485,60:1512}
NEW=[ # name, rank, level, cost after Benediction 5 (x0.9), tooltip edits
 ('Seal of Fury',7,58,180,dict(hit=29,judge=(125,137)),20423),
 ('Holy Strike',8,60,18,dict(wpn=50,holy=(41,52)),10333),
 ('Consecration',5,60,508,dict(every=96,first=216),20924),
 ('Holy Shield',4,60,216,dict(block=181),1239570),
 ('Retribution Aura',5,56,None,dict(ret=20),10301),
 ('Exorcism',6,60,310,dict(dmg=(505,563)),10314),
 ('Hammer of Wrath',3,60,382,dict(how=(474,523)),24239),
 ('Hammer of Justice',4,54,90,{},10308),
 ('Devotion Aura',7,60,None,dict(armor=735),10293)]
def forge(L, talents=True, ranks=True):
    data,db,consts=base.load()
    if L==54: return data,db,consts
    f=(L-54)/6
    d={k:round((B60[k]-B54[k])*f) for k in B54}
    snap=recordings.saved_character(data,db,consts)[0]
    real=next(s for s in fpl_sv.snapshots(db) if s.get('id')==snap['id'])
    for s in {id(real):real,id(snap):snap}.values():
        s['header']['level']=L
    K=1.1; sp=fpl_sv.holy_sp(snap)
    dfl=4 if L==60 else max(0,L-56)
    for which,c in data['CHAR'].items():
        def add(k,v): 
            if k in c: c[k]['value']=round(c[k]['value']+v,4)
        agi0=70
        add('LEVEL',L-54); add('HP',(HP0[60]-HP0[54])*f+15*K*d['STA']); add('DEF',5*(L-54))
        ap=3*(L-54)+2*K*d['STR']; add('AP',ap); add('STR',K*d['STR'])
        ws=2.2; add('W_MIN',ap/14*ws); add('W_MAX',ap/14*ws)
        r=17.668+(20-17.668)*f; dag=(agi0+K*d['AGI'])/r-agi0/17.668
        add('DODGE',dag); add('CRIT',dag); add('ARMOR',2*K*d['AGI']+(146 if L==60 else 0))
        ir=53.191+(59.5-53.191)*f; i0=c['INT']['value']
        add('INT',K*d['INT']); add('SPI',K*d['SPI']); add('HOLY_CRIT',(i0+K*d['INT'])/ir-i0/53.191)
        add('MANA',MB[L]-MB[54]+15*K*d['INT'])
        if talents: add('PARRY',dfl)
    A=data['ASSUMPTIONS']
    def setA(k,v): A[k]={**(A.get(k) if isinstance(A.get(k),dict) else {}),'value':v}
    setA('AGI_PER_CRIT',r); setA('AGI_PER_DODGE',r); setA('INT_PER_SPELL_CRIT',ir); setA('COST_J',round(.06*.9*MB[L]))
    book=fpl_sv.as_list(real['spellbook']['spells'])
    jc=round(.06*.9*MB[L])
    for s in book:
        if s.get('name')=='Judgement':
            for q in s['cost']: q['cost']=q['min_cost']=jc
            for line in s['tooltip']:
                if 'l' in line: line['l']=re.sub(r'\d+ Mana',f'{jc} Mana',line['l'])
    if ranks:
      for name,rank,lvl,cost,e,sid in NEW:
        if L<lvl: continue
        old=[s for s in book if s.get('name')==name]
        if not old: print('no',name); continue
        src=max(old,key=lambda s:fpl_items.rank_no(s.get('rank')) or 1); s=copy.deepcopy(src)
        s['rank']=f'Rank {rank}'; s['spell_id']=sid; s['slot']=900+sid%97
        if cost is not None:
            for q in s['cost']: q['cost']=q['min_cost']=cost
        for line in s['tooltip']:
            t=line.get('l','')
            if 'Mana' in t and cost: t=re.sub(r'\d+ Mana',f'{cost} Mana',t)
            if name=='Seal of Fury':
                t=re.sub(r'additional \d+ Holy',f"additional {round(e['hit']+.0828*sp)} Holy",t)
                a,b=(round(x+.3517*sp) for x in e['judge']); t=re.sub(r'inflicts \d+ to \d+',f'inflicts {a} to {b}',t)
            elif name=='Holy Strike':
                a,b=(round(x+.1981*sp) for x in e['holy']); t=re.sub(r'causes \d+% weapon damage plus an additional \d+ to \d+',f"causes {e['wpn']}% weapon damage plus an additional {a} to {b}",t)
            elif name=='Consecration':
                t=re.sub(r'doing \d+ Holy',f"doing {e['every']} Holy",t); t=re.sub(r'additional \d+ damage over',f"additional {round(e['first']+8*.042*sp)} damage over",t)
            elif name=='Holy Shield': t=re.sub(r'deals \d+ Holy',f"deals {round(e['block']+.0654*sp)} Holy",t)
            elif name=='Retribution Aura': t=re.sub(r'Causes \d+',f"Causes {e['ret']}",t)
            elif name=='Exorcism': t=re.sub(r'Causes \d+ to \d+',"Causes %d to %d"%tuple(round(x+.43*sp) for x in e['dmg']),t)
            elif name=='Hammer of Wrath': t=re.sub(r'for \d+ to \d+','for %d to %d'%tuple(round(x+.429*sp) for x in e['how']),t)
            elif name=='Hammer of Justice': t=re.sub(r'for \d+ sec','for 6 sec',t)
            elif name=='Devotion Aura': t=re.sub(r'Gives \d+',f"Gives {e['armor']}",t)
            line['l']=t
        if isinstance(real['spellbook']['spells'],list): real['spellbook']['spells'].append(s)
        else: real['spellbook']['spells'][max(k for k in real['spellbook']['spells'] if isinstance(k,int))+1]=s
      if L>=58: setA('SOF_BASE',29.); setA('JOF_BASE',131.); setA('COST_SEAL',180)
      if L>=60:
        setA('HSTRIKE_BASE',46.5); setA('HSTRIKE_WPN',.5); setA('COST_HSTRIKE',18); setA('CONS_TICK',39.); setA('CONS_EXTRA_TARGET_TICK',12.)
        setA('COST_CONS',508); setA('HSHIELD_DMG',181.); setA('COST_HSHIELD',216)
      if L>=56: setA('RET_BASE',20.)
    for n in fpl_sv.as_list(real['talents']['nodes']):
        if talents:
            if n['name']=='Sanctified Judgement': n['rank']=3; n['desc_rank']=n['desc']
            if n['name']=='Sacred Arbiter' and L>=56: n['rank']=1
            if n['name']=='Deflection': n['rank']=dfl
    data['snapshot']['level']=L; data['selection']['pull_levels']=[L]
    data.setdefault('_forged',L)
    return data,db,consts
if __name__=='__main__':
    data,db,consts=forge(60)
    from pipeline import rotation_character as rt
    from pipeline import live_encounters as le
    ch=rt.Character(data,db,consts)
    print({k:round(v,2) if isinstance(v,float) else v for k,v in ch.char.items()})
    for n,b in ch.bases.items(): print(n,max(b.items()))
    for n,s in ch.spells.items():
        if n in('Seal of Fury','Holy Strike','Consecration','Holy Shield','Exorcism','Judgement','Devotion Aura'): print(n,{k:v for k,v in s.items() if k in('rank','mana_cost','cooldown','spell_id')})
    for n in fpl_sv.as_list(ch.snap['talents']['nodes']):
        if n['name'] in('Sanctified Judgement','Sacred Arbiter','Deflection'): print(n['name'],n['rank'],n['desc_rank'],'|',n['desc'][:120])
