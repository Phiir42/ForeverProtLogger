import sys, time, json, pickle, os
sys.path.insert(0,'W60')
import forge, base
from pathlib import Path
from pipeline import score_tables as bis
if __name__=='__main__':
    L=int(sys.argv[1]); tag=sys.argv[2] if len(sys.argv)>2 else str(L)
    t=time.time(); data,db,consts=forge.forge(L)
    W=Path(f'W60/out/m{tag}.json')
    if tag=='54plain': pass
    inp=bis.gear_inputs(data,db,consts,base.HIST,write=W); print('inputs',round(time.time()-t),flush=True)
