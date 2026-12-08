"""Independent 1D conservative single-band solver; energies eV, z nm, masses m0."""
from pathlib import Path
import hashlib
import json
import numpy as np
from scipy.constants import hbar, electron_mass, elementary_charge
from scipy.linalg import eigh_tridiagonal
from backend.app.schemas import Project, SimulationResult, now

KINETIC=hbar*hbar/(2*electron_mass*elementary_charge)*1e18
SOLVER_VERSION='fv-bdd-sp-1.2'
MATERIAL_DB=json.loads((Path(__file__).resolve().parents[3]/'data/materials/gaas_algaas_300k.json').read_text(encoding='utf-8'))
MATERIAL_VERSION=MATERIAL_DB['version']
COEFF={k:v['value'] for k,v in MATERIAL_DB['parameters'].items()}
ASSUMPTIONS=['未自洽的带边模型：不含电势和载流子反馈','300K，Γ单谷抛物线单带近似，Al组分0–0.35','忽略微小失配应变；未进行实验校准','不含激子、多体、非抛物线及重轻空穴混合','重空穴采用各向同性标量质量，仅为实验性近似，非精确(001)多带预测']

def input_hash(p:Project):
    from backend.app.fingerprints import physics_key
    return physics_key(p)


def operator_diagonals(z,v,m):
    z,v,m=map(lambda a:np.asarray(a,dtype=float),(z,v,m))
    if len(z)<5 or len(z)!=len(v) or len(z)!=len(m): raise ValueError('网格维数错误')
    dz=np.diff(z)
    if not np.all(np.isfinite([z,v,m])) or np.any(m<=0) or dz[0]<=0 or not np.allclose(dz,dz[0]): raise ValueError('需要有限正质量和均匀递增网格')
    # Flux at half-grid: harmonic average of inverse mass, equivalently 2/(m_i+m_j).
    face=KINETIC*2/(m[:-1]+m[1:])/dz[0]**2
    return face[:-1]+face[1:]+v[1:-1],-face[1:-1]

def solve_1d(z,v,m,states=6):
    d,o=operator_diagonals(z,v,m)
    e,p=eigh_tridiagonal(d,o,select='i',select_range=(0,min(states,len(d))-1),check_finite=True)
    p=np.pad(p,((1,1),(0,0)))/np.sqrt(z[1]-z[0])
    # Choose reproducible sign for visualization; physical phase remains arbitrary.
    for i in range(p.shape[1]):
        if p[np.argmax(abs(p[:,i])),i]<0: p[:,i]*=-1
    return e,p

def material(x):
    # NSM band discontinuity 0.79x and linear Eg; enforce Ec-Ev=Eg exactly.
    gap=COEFF['gap0']+COEFF['gap_slope']*x
    ec=COEFF['gap0']+COEFF['ec_slope']*x
    return {'gap_ev':gap,'ec_ev':ec,'ev_ev':ec-gap,'electron_mass':COEFF['me0']+COEFF['me_slope']*x,
            'hh_mass':COEFF['mh0']+COEFF['mh_slope']*x,'lattice_angstrom':COEFF['a0']+COEFF['a_slope']*x,'dielectric':COEFF['eps0']+COEFF['eps_slope']*x}

def validate_model(p):
    # Revalidate even when called from standalone scripts after in-place list edits.
    p=Project.model_validate(p.model_dump())
    if p.material_set_id!=MATERIAL_VERSION:raise ValueError('未知材料参数集，尚无经验证的求解能力')
    if p.config.temperature_k!=300: raise ValueError('首版材料参数仅支持300K，请恢复温度')
    if p.boundary.bias_v!=0: raise ValueError('偏压模型未支持；请将偏压设为0')
    if p.structure.substrate!='GaAs (001)': raise ValueError('当前求解仅支持GaAs (001)衬底')
    for l in p.structure.layers:
        if l.material not in ('GaAs','AlGaAs'): raise ValueError(f'{l.material}仅结构编辑，未支持求解')
        if l.crystal_phase!='zincblende' or l.orientation!='001': raise ValueError('首版只支持闪锌矿(001)')
        if l.strain!='ignored': raise ValueError('应变修正未支持，请明确选择忽略微小失配应变')
        if ((l.doping_cm3 or 0)>0 or l.donors_cm3>0 or l.acceptors_cm3>0) and p.electrostatics.mode=='band_edges' and not p.boundary.ignore_doping: raise ValueError('带阶模式不计算掺杂反馈；请选平衡自洽或明确忽略掺杂')
    active_interfaces=any(i.sheet_density_cm2 or i.grading_width_nm for i in p.interfaces)
    if (p.electrostatics.mode!='band_edges' or active_interfaces) and p.config.grid_scheme!='aligned_fv':raise ValueError('电势、界面电荷或组分过渡需要界面对齐有限体积网格')
    if p.electrostatics.mode=='band_edges' and any(i.sheet_density_cm2 for i in p.interfaces):raise ValueError('固定界面电荷需要电势或平衡自洽模式，不能在带阶模式中忽略')
    if p.electrostatics.mode!='band_edges' and p.boundary.ignore_doping:raise ValueError('电势模式不使用旧的忽略掺杂选项，请取消后重算')
    if p.electrostatics.mode=='equilibrium_sp' and p.config.heavy_holes:raise ValueError('首个平衡自洽模型仅计算电子占据；请关闭标量重空穴，空穴将标记未计算')
    total=sum(l.thickness_nm for l in p.structure.layers)
    if total>500 or np.ceil(total/p.config.dz_nm)+1>12001: raise ValueError('计算域上限500nm，网格点上限12001；请缩短域或加粗网格')
    return p

def _arrays(p,refine=1):
    edges=np.r_[0,np.cumsum([l.thickness_nm for l in p.structure.layers])]
    n=int(np.ceil(edges[-1]/p.config.dz_nm))*refine
    z=np.linspace(0,edges[-1],n+1)
    idx=np.clip(np.searchsorted(edges,z,side='right')-1,0,len(edges)-2)
    mats=[material(l.al_fraction) for l in p.structure.layers]
    arrays={k:np.array([a[k] for a in mats])[idx] for k in mats[0]}
    arrays['ec_ev']+=p.config.energy_shift_ev; arrays['ev_ev']+=p.config.energy_shift_ev
    return z,edges,idx,mats,arrays

def _states(grid,solution,threshold,layers,hole=False,leak_limit=1e-4):
    out=[];z=grid.centers_nm;weights=grid.weights_nm;lo,hi=grid.domain_nm
    border=min(2,(hi-lo)*.05)
    for i,e in enumerate(solution.energies_ev):
        if e>=threshold-1e-9:continue
        prob=solution.psi[:,i]**2
        leakage=float(np.sum(prob[(z<lo+border)|(z>hi-border)]*weights[(z<lo+border)|(z>hi-border)]))
        out.append({'index':len(out)+1,'energy_ev':float(-e if hole else e),'confinement_ev':float(e),'psi':solution.psi[:,i].tolist(),'density_per_nm':prob.tolist(),'boundary_probability':leakage,'region_probabilities':{l.id:float(np.sum(prob[grid.layer_index==j]*weights[grid.layer_index==j])) for j,l in enumerate(layers)},'numerically_localized':leakage<leak_limit})
    return out

def simulate(p:Project,*,_checks=True,_max_dz=None,progress=None,cancel=None):
    from backend.app.physics.grid import build_grid,solve_grid
    p=validate_model(p)
    if cancel is not None and cancel():
        from backend.app.design.search import Cancelled
        raise Cancelled()
    if p.electrostatics.mode!='band_edges' or any(i.sheet_density_cm2 or i.grading_width_nm for i in p.interfaces):
        from backend.app.physics.device import simulate_device
        return simulate_device(p,_checks=_checks,_max_dz=_max_dz,progress=progress,cancel=cancel)
    from backend.app.fingerprints import normalized_physics_key
    cache_key=normalized_physics_key(p)
    cache_eligible=_checks and _max_dz is None and (p.config.refine_check or p.config.domain_check)
    if cache_eligible:
        from backend.app.cache import physics_cache
        cached=physics_cache.get(cache_key)
        if cached is not None:
            cached['input_snapshot']=p.model_dump(mode='json');cached['project_revision']=p.revision;cached['diagnostics']['cache_hit']=True
            return cached
    grid=build_grid(p,_max_dz or p.config.dz_nm,p.config.grid_scheme)
    z=grid.centers_nm;idx=grid.layer_index;edges=grid.interfaces_nm;mats=[material(l.al_fraction) for l in p.structure.layers]
    arrays={k:np.array([a[k] for a in mats])[idx] for k in mats[0]}
    arrays['ec_ev']+=p.config.energy_shift_ev;arrays['ev_ev']+=p.config.energy_shift_ev
    ep=solve_grid(grid,arrays['ec_ev'],arrays['electron_mass'],p.config.states)
    electrons=_states(grid,ep,min(arrays['ec_ev'][0],arrays['ec_ev'][-1]),p.structure.layers,leak_limit=p.config.boundary_probability_limit)
    holes=[];hp=None
    if p.config.heavy_holes:
        hp=solve_grid(grid,-arrays['ev_ev'],arrays['hh_mass'],p.config.states)
        holes=_states(grid,hp,min(-arrays['ev_ev'][0],-arrays['ev_ev'][-1]),p.structure.layers,True,p.config.boundary_probability_limit)
    warnings=list(ASSUMPTIONS)
    if p.boundary.ignore_doping:warnings.append('用户明确忽略掺杂；浓度字段未参与电荷求解')
    if not electrons:warnings.append('未找到低于两端势垒的电子束缚态；盒中连续谱未显示为束缚态')
    if any(not s['numerically_localized'] for s in electrons+holes):warnings.append('部分态边界泄漏偏大，请扩大计算域独立复核')
    transition=None
    if electrons and holes:
        energy=electrons[0]['energy_ev']-holes[0]['energy_ev']
        overlap=float(np.sum(ep.psi[:,0]*hp.psi[:,0]*grid.weights_nm)**2)
        transition={'energy_ev':energy,'wavelength_nm':1239.841984/energy,'overlap':overlap,'label':'独立粒子e1–hh1，忽略激子；重空穴实验性近似'}
    norm=float(np.max(abs(ep.psi.T@(ep.psi*grid.weights_nm[:,None])-np.eye(ep.psi.shape[1]))))
    snapped=grid.faces_nm[1:-1][np.diff(idx)!=0]
    snap_errors=[abs(e-float(snapped[i])) for i,e in enumerate(edges[1:-1])]
    r={'schema_version':'1.1','solver_version':SOLVER_VERSION,'material_version':MATERIAL_VERSION,'input_hash':cache_key,'project_revision':p.revision,'created_at':now(),'random_seed':p.config.random_seed,'model':'未自洽的带边模型','energy_reference':'未偏移GaAs价带顶=0eV；全局平移='+str(p.config.energy_shift_ev)+'eV','units':{'z':'nm','energy':'eV','psi':'nm^(-1/2)','density':'nm^(-1)'},'z_nm':z.tolist(),'ec_ev':arrays['ec_ev'].tolist(),'ev_ev':arrays['ev_ev'].tolist(),'gap_ev':arrays['gap_ev'].tolist(),'interfaces_nm':edges.tolist(),'layer_index':idx.tolist(),'grid_scheme':grid.scheme,'grid_faces_nm':grid.faces_nm.tolist(),'integration_weights_nm':grid.weights_nm.tolist(),'domain_nm':grid.domain_nm,'electrons':electrons,'holes':holes,'transition':transition,
    'layers':[{'id':l.id,'material':l.material,'al_fraction':l.al_fraction,'thickness_nm':l.thickness_nm,'parameters':m,'mismatch':(m['lattice_angstrom']-5.6533)/5.6533,'source_id':'NSM-AlGaAs','parameter_records':{k:{'value':v,'unit':('eV' if k.endswith('_ev') else 'm0' if 'mass' in k else 'angstrom' if k=='lattice_angstrom' else '1'),'origin':'literature','source_id':'NSM-AlGaAs','temperature_k':[300,300],'composition_range':[0,.35],'uncertainty':None,'verification_status':'实验性标量近似' if k=='hh_mass' else 'NSM参数；未实验校准'} for k,v in m.items()}} for l,m in zip(p.structure.layers,mats)],
    'diagnostics':{'actual_dz_nm':float(max(grid.weights_nm)),'grid_points':len(z),'effective_interfaces_nm':snapped.tolist(),'interface_snap_max_nm':max(snap_errors,default=0),'normalization_error':norm,'relative_residual':max(ep.relative_residual,hp.relative_residual if hp else 0),'refinement_delta_ev':None,'numerically_converged':False,'model_applicable':True,'experimentally_calibrated':False,'requested_states':p.config.states,'electron_count_complete':len(electrons)<p.config.states,'hole_count_complete':len(holes)<p.config.states if p.config.heavy_holes else None,'bound_state_count_complete':len(electrons)<p.config.states and (not p.config.heavy_holes or len(holes)<p.config.states)},'warnings':warnings,'input_snapshot':p}
    if _checks:
        from backend.app.physics.validation import validate_numerics
        checks=validate_numerics(p,r);r['diagnostics']['checks']=checks
        c=checks['grid_electrons'];r['diagnostics']['refinement_delta_ev']=c.get('delta_ev')
        r['diagnostics']['numerically_converged']=c['status']=='passed' and (not p.config.heavy_holes or checks['grid_holes']['status']=='passed')
        for name,c in checks.items():
            if c['status']=='failed':warnings.append(name+'检查未通过：'+c.get('reason',''))
    result=SimulationResult.model_validate(r).model_dump()
    if cache_eligible:physics_cache.put(cache_key,result)
    return result
