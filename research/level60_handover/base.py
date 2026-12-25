import sys, time, json, pickle
sys.path.insert(0,'R60')
from pathlib import Path
import yaml
from model import model_modes
from pipeline import fpl_common, fpl_sv, candidate_items, score_tables as bis
A=Path('R60/inputs/auto')
EXPORT=A/'Sunken_Temple_20261219_0045_snap324.json'
SV=A/'save-copy/ForeverProtLogger.lua'
HIST=A/'dungeon-history.json'
def load():
    data=model_modes.load_inputs(EXPORT); consts=fpl_common.load_constants(); db=fpl_sv.load_sv(SV)
    data['selection']['pooled_zone']="The Temple of Atal'Hakkar"
    return data,db,consts
def cands():
    spec=yaml.safe_load(open('R60/config/candidates/levels_48_60.yaml',encoding='utf-8'))
    return spec, candidate_items.records(spec)
if __name__=='__main__':
    t=time.time()
    data,db,consts=load()
    inp=bis.gear_inputs(data,db,consts,HIST); print('inputs',time.time()-t, inp.keys(), flush=True)
    pickle.dump({k:v for k,v in inp.items() if k!='sessions'},open('W60/out/inputs54.pkl','wb'))
    spec,c=cands()
    cache=bis.build(data,db,consts,None,extra_bags=c,recordings=([],{}),**inp); print('build',time.time()-t)
    pickle.dump(cache,open('W60/out/cache54.pkl','wb'))
