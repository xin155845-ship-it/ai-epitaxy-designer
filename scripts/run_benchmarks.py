"""Independent analytic reference benchmarks. No stored synthetic pass results."""
import argparse,csv,json,platform,sys
from pathlib import Path
import numpy as np
from scipy.optimize import brentq
from backend.app.physics.core import KINETIC,solve_1d,simulate
from backend.app.design.search import template

def finite_roots(width=8.,barrier=.237,mass_w=.063,mass_b=.09):
    a=width/2;top=a*np.sqrt(barrier*mass_w/KINETIC);roots=[]
    for i in range(int(np.ceil(top/(np.pi/2)))):
        lo=i*np.pi/2+1e-10;hi=min((i+1)*np.pi/2-1e-10,top-1e-10)
        if lo>=hi:continue
        def f(q):
            k=q/a;kappa=np.sqrt((barrier-KINETIC*q*q/(mass_w*a*a))*mass_b/KINETIC)
            return k/mass_w*(np.tan(q) if i%2==0 else -1/np.tan(q))-kappa/mass_b
        if f(lo)*f(hi)<0:roots.append(KINETIC*brentq(f,lo,hi)**2/(mass_w*a*a))
    return np.array(roots)

def run_benchmarks(output_dir: Path) -> dict:
    cases=[]
    def add(name,measured,reference,tolerance,error=None):
        error=float(np.max(abs(np.asarray(measured,dtype=float)-np.asarray(reference,dtype=float)))) if error is None else float(error)
        cases.append({'name':name,'measured':np.asarray(measured).tolist(),'reference':np.asarray(reference).tolist(),'error':error,'tolerance':tolerance,'passed':error<=tolerance})
    z=np.linspace(0,10,1001);e,psi=solve_1d(z,np.zeros(len(z)),np.full(len(z),.067),4)
    exact=KINETIC/.067*(np.arange(1,5)*np.pi/10)**2
    add('infinite_well',e,exact,1e-4,np.max(abs(e/exact-1)))
    add('orthonormality',psi.T@psi*.01,np.eye(4),1e-8)
    for name,mw,mb in [('finite_well',.067,.067),('variable_mass_well',.063,.09)]:
        z=np.linspace(-30,30,6001);v=np.where(abs(z)<4,0.,.237);m=np.where(abs(z)<4,mw,mb)
        e,_=solve_1d(z,v,m,6);reference=finite_roots(mass_w=mw,mass_b=mb)
        add(name,e[e<.237],reference,.0002,abs(e[0]-reference[0]))
        cases[-1]['metric']='ground_state_absolute_ev'
    p=template();p.config.grid_scheme='aligned_fv';p.config.dz_nm=.02;p.config.refine_check=False
    r=simulate(p);ref=finite_roots(mass_w=.063,mass_b=.063+.083*.3)[0]+1.424
    add('aligned_fv_finite_well',r['electrons'][0]['energy_ev'],ref,.0002)
    splitting=[]
    for barrier in [1.,8.]:
        p=template(2,barrier=barrier);p.config.refine_check=False;r=simulate(p)
        splitting.append(r['electrons'][1]['energy_ev']-r['electrons'][0]['energy_ev'])
    add('double_well_splitting',bool(splitting[0]>splitting[1]>0),True,0)
    cases[-1]['splitting_ev']=splitting
    p=template();p.structure.layers=p.structure.layers[:1];p.config.refine_check=False
    add('no_bound_state',len(simulate(p)['electrons']),0,0)
    a=template();a.config.refine_check=False;r=simulate(a);a.config.energy_shift_ev=.4;s=simulate(a)
    add('transition_shift_invariance',s['transition']['energy_ev'],r['transition']['energy_ev'],1e-10)
    report={'passed':all(c['passed'] for c in cases),'cases':cases,'python':sys.version,'platform':platform.platform()}
    output_dir=Path(output_dir);output_dir.mkdir(parents=True,exist_ok=True)
    (output_dir/'benchmarks.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    with (output_dir/'benchmarks.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for c in cases for k in c)));w.writeheader();w.writerows(cases)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args();r=run_benchmarks(args.output);print(json.dumps(r,indent=2));sys.exit(0 if r['passed'] else 1)
