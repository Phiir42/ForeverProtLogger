"""Best complete sets at level L from the measured weights. python sets.py L [raid]"""
import sys, json, time, pickle, collections, itertools
sys.path.insert(0,'W60')
import forge, base, yaml
from pathlib import Path
from pipeline import score_tables as bis, candidate_items
from model import gear_sets as gs, item_catalog as ic, model_modes as mm, encounter_scores as es
CAP=[]
def capture(model,data,inputs,pulls,inventory):
    CAP.append((model,data,inputs,pulls,inventory)); return dict(lines=[],slots=[],tested=0,excluded=0,exact=False,objectives={},selected={})
def prepare(L,raid=False,extra=()):
    data,db,consts=forge.forge(L)
    inp=bis.gear_inputs(data,db,consts,base.HIST,read=Path(f'W60/out/m{L}.json'))
    spec,_=base.cands()
    items=[i for i in spec['items'] if (i.get('req_level') or 0)<=L]
    have={i.get('id') for i in items}; src={i['name']:(i.get('place'),i.get('from'),i.get('req_level')) for i in items}
    if raid or extra:
        KNOWN={k for i in spec['items'] for k in i.get('stats') or {}}
        for it in ic.read()['items']:
            if it['id'] in have or not (it['id'] in extra or (raid and it['id'] in raid)): continue
            items.append(dict(name=it['name'],id=it['id'],equip_loc=it['equip_loc'],req_level=it.get('req_level'),stats={k:v for k,v in it['stats'].items() if k in KNOWN},
                 unscored=it.get('lines') or [],**({'weapon':it['weapon']} if it.get('weapon') else {}),
                 **({'equip_limit':dict(group=None,count=1)} if it.get('unique') else {}))); src[it['name']]=('raid/other',None,it.get('req_level'))
    cands=candidate_items.records(dict(items=items))
    orig=bis._scored_items
    def scored(data,records,consts,extra_bags,inventory,level):
        records,data=orig(data,records,consts,(),None,level)
        records={**records,'bags':[*records['bags'],*cands]}
        return records,{**data,'items':{**data['items'],'bags':[*data['items']['bags'],*cands]}}
    bis.gear_groups=lambda o,z=None:(z,[]); bis._scored_items=scored; bp=gs.best_plan; gs.best_plan=capture; es.best_plan=capture
    es.gear_sets=gs
    CAP.clear()
    try: cache=bis.build(data,db,consts,None,recordings=([],{}),inventory={},**inp)
    finally: bis._scored_items=orig; gs.best_plan=bp
    return data,cache,list(CAP),src
if __name__=='__main__':
    t=time.time(); L=int(sys.argv[1]); data,cache,cap,src=prepare(L)
    print('profiles',[p['label'] for p in cache['profiles']],len(cap),[len(c[4]) for c in cap],round(time.time()-t))
    import multiprocessing as mp
    for (label,(model,d,inputs,pulls,inventory)) in zip([p['label'] for p in cache['profiles']],cap):
        t=time.time(); inv=[o for o in inventory]
        plan=gs.best_plan(model,d,inputs,pulls,inv)
        print('==',label,'tested',plan['tested'],'exact',plan['exact'],round(time.time()-t,1),'s'); 
        b=plan['objectives'].get('balanced'); print(json.dumps(b,default=str)[:3000])
