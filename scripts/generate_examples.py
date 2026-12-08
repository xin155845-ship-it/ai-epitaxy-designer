"""Generate reproducible numerical examples with the installed solver, never hand-enter arrays."""
import csv
import json
from pathlib import Path
from backend.app.design.search import template,search
from backend.app.schemas import SearchOptions
from backend.app.physics.core import simulate
from backend.app.exports import export_bundle

ROOT=Path(__file__).resolve().parents[1]
def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def generate():
    for name,count in [('single',1),('double',2),('target',1)]:
        p=template(count);p.id='example-'+name
        for i,l in enumerate(p.structure.layers):l.id=f'{name}-layer-{i+1}';l.source='built-in-template'
        if name=='target':p.name='目标矩形阱反向设计';p.target.width_nm=10;p.target.barrier_ev=.22
        write(ROOT/f'examples/{name}.json',p.model_dump())
        result=simulate(p)
        write(ROOT/f'examples/generated/{name}-result.json',result)
        (ROOT/f'examples/generated/{name}-design.zip').write_bytes(export_bundle(result))
        if name=='target':
            found=search(p,SearchOptions(samples=3),lambda *_:None,lambda:False)
            write(ROOT/'examples/generated/target-candidates.json',found)
    coupling=[]
    for barrier in (1.,2.,3.,5.,8.):
        p=template(2,barrier=barrier);r=simulate(p);e=r['electrons']
        coupling.append({'barrier_nm':barrier,'e1_ev':e[0]['energy_ev'],'e2_ev':e[1]['energy_ev'],'splitting_mev':(e[1]['energy_ev']-e[0]['energy_ev'])*1000,'input_snapshot':p.model_dump(),'diagnostics':r['diagnostics']})
    write(ROOT/'examples/generated/double-coupling.json',coupling)
    with (ROOT/'examples/generated/double-coupling.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=['barrier_nm','e1_ev','e2_ev','splitting_mev'],extrasaction='ignore');w.writeheader();w.writerows(coupling)
    print('Generated 3 example projects, 3 computed result bundles, target candidates and double-well coupling scan.')
if __name__=='__main__':generate()
