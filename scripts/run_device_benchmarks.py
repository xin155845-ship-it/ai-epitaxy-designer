"""Independent electrostatic/occupation checks and actual SP reproducibility."""
import argparse,csv,json,time
from pathlib import Path
import numpy as np
from scipy.constants import elementary_charge,epsilon_0,hbar,electron_mass,Boltzmann
from backend.app.schemas import Project,Layer
from backend.app.physics.grid import build_grid,solve_grid
from backend.app.physics.electrostatics import ElectrostaticBoundary as B,solve_poisson
from backend.app.physics.core import simulate
from backend.app.results import is_predictive_result


def run(output):
    cases=[];started=time.perf_counter()
    def add(name,value,limit,**extra):cases.append(dict(name=name,value=float(value),limit=float(limit),passed=bool(value<=limit),**extra))
    p=Project();p.structure.layers=[Layer(thickness_nm=20)];p.config.grid_scheme='aligned_fv'
    grid=build_grid(p,.1,'aligned_fv');z=grid.centers_nm*1e-9;length=20e-9
    rho=elementary_charge*1e23;eps=12.9
    solution=solve_poisson(grid,np.full(len(z),eps),np.full(len(z),rho),B('potential',0),B('potential',0))
    exact=rho*z*(length-z)/(2*epsilon_0*eps)
    add('uniform_volume_charge_analytic_potential',max(abs(solution.phi_v-exact)),1e-6,unit='V')
    p.structure.layers=[Layer(thickness_nm=10),Layer(thickness_nm=10)]
    grid=build_grid(p,.1,'aligned_fv');z=grid.centers_nm*1e-9;dielectric=np.where(z<10e-9,10.,14.)
    sigma=elementary_charge*1e15;rleft=10e-9/(epsilon_0*10);rright=10e-9/(epsilon_0*14)
    dl=-sigma*rright/(rleft+rright);dr=dl+sigma
    solution=solve_poisson(grid,dielectric,np.zeros(len(z)),B('potential',0),B('potential',0),[(10.,sigma)])
    exact=np.where(z<10e-9,-dl*z/(epsilon_0*10),dr*(length-z)/(epsilon_0*14))
    add('dielectric_sheet_charge_analytic_potential',max(abs(solution.phi_v-exact)),1e-12,unit='V')
    eig=solve_grid(grid,np.zeros(len(z)),np.full(len(z),.067),8)
    analytic=(hbar*np.pi/length)**2/(2*.067*electron_mass*elementary_charge)
    add('finite_box_ground_energy',abs(eig.energies_ev[0]-analytic),1e-5,unit='eV')
    from backend.app.design.search import template
    p=template();p.config.grid_scheme='aligned_fv';p.config.dz_nm=.2;p.config.heavy_holes=False;p.config.refine_check=True
    p.electrostatics.mode='equilibrium_sp';p.electrostatics.fermi_mode='fixed_sheet_density';p.electrostatics.sheet_density_cm2=1e11
    p.structure.layers[0].donors_cm3=1e17
    ls=p.structure.layers
    p.interfaces=[dict(left_layer_id=ls[0].id,right_layer_id=ls[1].id,sheet_density_cm2=1e10,grading_width_nm=.5,source='benchmark assumption, not measured')]
    p=Project.model_validate(p.model_dump());r=simulate(p);e=r['electrostatics'];w=np.asarray(r['integration_weights_nm']);d=r['diagnostics']['self_consistency']
    integrated=np.dot(e['electron_density_cm3'],w)*1e-7
    add('fixed_sheet_density_integral',abs(integrated/1e11-1),1e-8,unit='relative')
    add('SP_potential_residual',d['potential_residual_v'],p.electrostatics.potential_tolerance_v,unit='V')
    add('SP_gauss_conservation',d['gauss_relative_error'],p.electrostatics.density_tolerance,unit='relative')
    add('SP_grid_charge_check',0 if r['diagnostics']['checks']['grid_charge']['status']=='passed' else 1,0,unit='failure flag')
    p.config.energy_shift_ev=.4;shifted=simulate(p)
    add('reference_shift_potential_invariance',max(abs(np.asarray(e['potential_v'])-shifted['electrostatics']['potential_v'])),1e-10,unit='V')
    p.config.refine_check=False;p.electrostatics.max_iterations=10;p.electrostatics.mixing=.001;p.electrostatics.sheet_density_cm2=1e13
    failed=simulate(p);add('unconverged_prediction_rejected',1 if is_predictive_result(failed) else 0,0,unit='failure flag')
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    report={'passed':all(c['passed'] for c in cases),'cases':cases,'elapsed_seconds':time.perf_counter()-started,
        'actual_sp':{'iterations':d['iterations'],'sheet_density_cm2':e['sheet_density_cm2'],'gauss_error_c_m2':e['gauss_error_c_m2'],'ground_energy_ev':r['electrons'][0]['energy_ev'] if r['electrons'] else None},
        'scope':'finite closed slab, equilibrium electrons, full ionization, NSM GaAs/AlGaAs300K; not experimental calibration'}
    (output/'device-benchmarks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    with (output/'device-benchmarks.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for c in cases for k in c)));writer.writeheader();writer.writerows(cases)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    report=run(args.output);print(json.dumps(report,ensure_ascii=False,indent=2));raise SystemExit(0 if report['passed'] else 1)
