"""Best common set across pack sizes, then a fight-by-fight check. python best.py L scenario runs"""
import sys, json, time, math, collections, re
sys.path.insert(0,'W60')
import sets as S, forge, base
from pathlib import Path
from dataclasses import replace
from model import gear_sets as gs, item_catalog as ic
from pipeline import gear_trials as gt, live_encounters as le, enemy_lifetimes as el, rotation_cumulative as rc, sim_pool
RES=28.154; BLOCKS={'1 attacker':.139,'2-4 attackers':.319,'5+ attackers':.512,'Single boss':.321}; SKIP={13,14}; SRC={}
W={'1 attacker':.12,'2-4 attackers':.36,'5+ attackers':.52}
def raid_ids():
    ids=set(); names=set()
    for l in open('/mnt/project-files/overnight/gear/items-55-to-60.md',encoding='utf-8'):
        c=[x.strip() for x in l.split('|')]
        if len(c)>7 and re.search(r'Onyxia|Hyjal|Barrow',c[7]): names.add(c[3])
    return {i['id'] for i in ic.read()['items'] if i['name'] in names and (i.get('req_level') or 0)==60}
def scenarios(src):
    place=lambda n:(src.get(n) or ('?',None,None))[0] or '?'
    frm=lambda n:str((src.get(n) or ('?','',None))[1])
    return {'dungeon':lambda n:n in src and 'set upgrade chain' not in frm(n) and place(n)!='raid/other',
            'chain':lambda n:n in src and place(n)!='raid/other',
            'raid':lambda n:n in src}
class Common:
    def __init__(s,cache,cap):
        s.lab=[p['label'] for p in cache['profiles']]; s.sc=[]; s.idx=[]
        for model,d,inputs,pulls,inv in cap:
            worn={r['slot']:r for r in d['items'].get('equipped') or []}
            s.sc.append(gs._MeasuredPlans(model,d,inputs,worn,{},{None:inputs['CHAR']},pulls,gs.GOALS))
            s.idx.append({(o['i'],o['slot']):o for o in inv}); s.worn=worn
        s.inv=[o for o in cap[0][4] if all((o['i'],o['slot']) in x for x in s.idx)]
    def bands(s,plans):
        return [sc([tuple(x[(o['i'],o['slot'])] for o in p) for p in plans]) for sc,x in zip(s.sc,s.idx)]
    def __call__(s,plans):
        if not plans: return []
        rows=s.bands(plans); out=[]
        for k,p in enumerate(plans):
            m=collections.defaultdict(float)
            for lab,r in zip(s.lab,rows):
                for g in ('balanced','survival','threat','damage','mana'): m[g]+=W[lab]*r[k][1][g]
            m['measured']=True; m['stamina_log_cost']=.2; out.append((p,dict(m)))
        return out
def find(C,allow,goal='balanced',ban=()):
    inv=[o for o in C.inv if o['item']['name'] not in ban and o['slot'] not in SKIP and (o['item']['name'] not in SRC or allow(o['item']['name']))]
    res,_=gs.search(inv,C.worn,C,1)
    return max(res,key=lambda r:r[1][goal])
def net(C,b,plan):
    sc,x=C.sc[b],C.idx[b]; p=tuple(x[(o['i'],o['slot'])] for o in plan)
    (key,g),=sc._weapon_groups([p]).items(); return g[0],(sc.chars[key] if key is not None else None)
class Verify:
    def __init__(s,L,data,db,consts):
        ses=rc.planning_sessions(base.HIST,consts['character']['guid']); s.ch=gt.rt.Character(data,db,consts)
        s.w=rc.weigh(ses,s.ch.char['LEVEL']); s.m=json.load(open(f'W60/out/m{L}.json'))['measurements']; s.b={}; s.bl={}; s.shapes={}
        for band in (*W,'Single boss'):
            su,f,ba=le.finite_setup(s.ch,s.w,band); s.shapes[band]=su['shapes']; s.b[band]=(ba,[(1.,le.healed(el.dynamic_case(ba,f,x))) for x in su['shapes']])
    def cases(s,band,delta,char):
        ba,cs=s.b[band]; st=s.ch.model.stat_steps(ba.char,{},ba.talents,ba.values); tot=collections.Counter(); vals=collections.Counter(); left={}; ogre=None; mana=0
        for k,v in delta.items():
            if k in st:
                for a,u in st[k][0].items(): tot[a]+=u*v
            elif k in gt.ITEM_RATES: vals[gt.ITEM_RATES[k][0]]+=v
            elif k=='Proc healing per s': vals['ITEM_HEAL']+=v
            elif k=='Health': tot['HP']+=v
            elif k=='Use mana per pull': mana+=v
            else: left[k]=v
        def one(c):
            c=gt.changed(c,tot,1); 
            if char is not None:
                sp=math.log((char.get('W_SPEED') or char['SPEED'])/(ba0.get('W_SPEED') or ba0['SPEED'])); dm=math.log((char['W_MIN']+char['W_MAX'])/(ba0['W_MIN']+ba0['W_MAX']))-sp
                c=gt.weapon_sheet(c,dm,sp)
            return replace(c,values=dict(c.values,**{k:c.values.get(k,0.)+v for k,v in vals.items()}))
        ba0=s.ch.char if 'W_MIN' in s.ch.char else ba.char
        return [(w,(one(c),e,replace(st0,item_mana=st0.item_mana+mana))) for w,(c,e,st0) in cs],left
    def kroldok(s,band,cases,resolve,runs):
        from pipeline.defense_observations import OGRE_ICD_MS
        ps=gt.ps; ops=[x.get('ogre') for x in s.shapes[band]]
        out=[]
        for (w,(c,e,st)),op in zip(cases,ops):
            k,age=op or (0,0.); out.append((w,(replace(c,ogre=ps.Ogre(OGRE_ICD_MS/1000,int(k),float(age),health=c.values['HP_PER_STA']*c.values['KINGS']),values=dict(c.values,ITEM_HEAL=c.values.get('ITEM_HEAL',0.)+resolve*s.blocks(band))),e,st)))
        return out
    def blocks(s,band):
        if band not in s.bl:
            r=s.m['blocks'].get(band); s.bl[band]=BLOCKS.get(band,.35)
        return s.bl[band]
    def play(s,band,cases,runs,seed=0):
        ch=s.m['cumulative']['bands'][band]['event']['choice']
        return le.measure(cases,(tuple(ch['priority']),ch['reserve']),s.m['cumulative']['mana_value'],runs,seed)
def show(r): return f"thr {r['threat']:.0f} surv {r['survival']:.3f}±{r['survival_se']:.3f} low {r['lowest']:.3f} died {100*r['died']:.1f}% sec {r['seconds']:.1f}"
if __name__=='__main__':
    L=int(sys.argv[1]); want=sys.argv[2].split(','); runs=int(sys.argv[3]) if len(sys.argv)>3 else 16
    t=time.time(); data,cache,cap,src=S.prepare(L,raid=raid_ids() if 'raid' in want else False); C=Common(cache,cap); sc=scenarios(src); SRC.update(src)
    sc={**sc,'keep':lambda n:sc['chain'](n)}
    V=Verify(L,data,forge.forge(L)[1],forge.forge(L)[2]) if runs else None
    ref={b:V.play(b,V.kroldok(b,V.b[b][1],RES,runs),runs) for b in V.b} if runs else {}
    for b,r in ref.items(): print('WORN',b,show(r))
    for name in want:
        plan,m=find(C,sc[name]); print(f'\n#### {L} {name}',{k:round(v,1) for k,v in m.items()},round(time.time()-t),'s')
        worn={**C.worn}
        for o in sorted(plan,key=lambda o:o['slot']): print('  ',o['slot'],(o['old'] or {}).get('name'),'->',o['item']['name'],src.get(o['item']['name']))
        for b,band in enumerate(C.lab):
            r=C.bands([plan])[b][0][1]; line=f"  {band}: sum {r['balanced']:.0f} (surv {r['survival']:.0f}) thr {r['threat']:.1f}%"
            if runs:
                d,char=net(C,b,plan); cs,left=V.cases(band,d,char); v=V.play(band,cs,runs); s0=ref[band]
                line+=f" | sim {show(v)} | measured survival cost {100*(v['survival']/s0['survival']-1):.0f}% = {100*math.log(s0['survival']/v['survival'])/V.m['weights'][band]['stamina_log_cost']:.0f} Sta, threat {100*(v['value']/s0['value']-1):.1f}% left {left}"
            print(line,flush=True)
        if runs:
            d,char=net(C,2,plan); cs,left=V.cases('Single boss',d,char); v=V.play('Single boss',cs,runs); print('  boss sim',show(v))
            print('  net',{k:round(v,1) for k,v in d.items()})
