"""Material adapters and auditable native result assembly for electrostatics.

The generic kernels use SI. This adapter's currently validated provider is NSM
GaAs/AlGaAs300K. Quantum charge is a closed, finite electron slab; there is no
additional classical carrier channel, open contact injection, or hole feedback.
"""
import numpy as np
from types import SimpleNamespace
from scipy.constants import elementary_charge,epsilon_0
from backend.app.schemas import SimulationResult,now
from backend.app.physics.grid import build_grid,solve_grid,EigenSolution,operator_grid
from backend.app.physics.electrostatics import ElectrostaticBoundary,solve_poisson
from backend.app.physics.self_consistent import solve_self_consistent
from backend.app.materials.registry import sample_material_profile,material_parameters
from backend.app.fingerprints import normalized_physics_key
from backend.app.physics.validation import check,matched_delta


def _band_geometry(p,grid,arrays,phi,poisson,records):
    """Draw continuous potential inside each cell, retaining material jumps.

    Material-only samples are evaluated on each side of every physical cell
    face. The ordinary electrostatic sheet has continuous potential; its flux
    jump is included in the two half-cell resistance reconstruction.
    """
    faces=grid.faces_nm
    material_left=sample_material_profile(p,SimpleNamespace(centers_nm=faces[:-1],layer_index=grid.layer_index)).arrays
    material_right=sample_material_profile(p,SimpleNamespace(centers_nm=faces[1:],layer_index=grid.layer_index)).arrays
    potential=np.zeros(len(faces))
    if poisson is not None:
        eps=arrays['dielectric']*epsilon_0;w=grid.weights_nm*1e-9
        left=w[:-1]/(2*eps[:-1]);right=w[1:]/(2*eps[1:]);sheets=np.zeros(len(phi)-1)
        for record in records:
            j=int(np.argmin(abs(faces-record['position_nm'])))
            sheets[j-1]+=record['sigma_c_m2']
        potential[1:-1]=(right*phi[:-1]+left*phi[1:]+sheets*left*right)/(left+right)
        potential[0]=phi[0]+poisson.left_displacement_c_m2*w[0]/(2*eps[0])
        potential[-1]=phi[-1]-poisson.right_displacement_c_m2*w[-1]/(2*eps[-1])
    coordinates=np.column_stack([faces[:-1],faces[1:]]).ravel()
    ec=np.column_stack([material_left['ec_ev']-potential[:-1],material_right['ec_ev']-potential[1:]]).ravel()
    ev=np.column_stack([material_left['ev_ev']-potential[:-1],material_right['ev_ev']-potential[1:]]).ravel()
    return {'band_plot_z_nm':coordinates.tolist(),'band_plot_ec_ev':ec.tolist(),'band_plot_ev_ev':ev.tolist()}


def _quantum_residual(grid,potential,mass,energies,psi):
    d,o=operator_grid(grid,potential,mass);u=psi*np.sqrt(grid.weights_nm[:,None])
    residual=(d[:,None]-energies)*u
    residual[:-1]+=o[:,None]*u[1:];residual[1:]+=o[:,None]*u[:-1]
    scale=max(float(np.max(abs(d)))+2*float(np.max(abs(o),initial=0))+float(np.max(abs(energies))),1.)
    return float(np.max(np.linalg.norm(residual,axis=0)))/scale


def simulate_device(p,*,_checks=True,_max_dz=None,progress=None,cancel=None):
    from backend.app.physics.core import _states,SOLVER_VERSION
    from backend.app.design.search import Cancelled
    from backend.app.cache import physics_cache
    def checkpoint():
        if cancel is not None and cancel():raise Cancelled()
    checkpoint();cfg=p.config;settings=p.electrostatics;mode=settings.mode
    key=normalized_physics_key(p)
    cache_eligible=_checks and _max_dz is None and (cfg.refine_check or cfg.domain_check)
    if cache_eligible:
        cached=physics_cache.get(key)
        if cached is not None:
            cached['input_snapshot']=p.model_dump(mode='json');cached['project_revision']=p.revision;cached['diagnostics']['cache_hit']=True
            return cached
    grid=build_grid(p,_max_dz or cfg.dz_nm,'aligned_fv');profile=sample_material_profile(p,grid)
    a=profile.arrays;z=grid.centers_nm;n=len(z);shift=cfg.energy_shift_ev
    left=ElectrostaticBoundary(settings.left_boundary.kind,settings.left_boundary.value)
    right=ElectrostaticBoundary(settings.right_boundary.kind,settings.right_boundary.value)
    records=[dict(r,sigma_c_m2=r['sheet_density_cm2']*1e4*elementary_charge) for r in profile.interface_records]
    sheets=[(r['position_nm'],r['sigma_c_m2']) for r in records if r['sigma_c_m2']]
    ionic=elementary_charge*(a['donors_cm3']-a['acceptors_cm3'])*1e6
    sc=None;electrostatic=None;sol=None
    warnings=['NSM材料能力：GaAs/AlGaAs、300K、闪锌矿(001)、Al≤0.35；未实验校准',
              '一维有限量子域，两端ψ=0；无开放接触、源漏电流或非平衡注入',
              '电子Γ单谷抛物线，质量采用各向同性标量近似；不含应变、极化、陷阱、偶极、非抛物及激子']
    if mode=='equilibrium_sp':
        def report(done,total,message):
            checkpoint()
            if progress is not None:progress(done,total)
        try:
            sol=solve_self_consistent(grid,a['ec_ev']-shift,a['electron_mass'],a['electron_mass_parallel'],a['dielectric'],a['donors_cm3'],a['acceptors_cm3'],left,right,
                fermi_level_ev=settings.fermi_level_ev if settings.fermi_mode=='fixed_fermi' else None,
                sheet_density_cm2=settings.sheet_density_cm2 if settings.fermi_mode=='fixed_sheet_density' else None,
                temperature_k=cfg.temperature_k,sheet_charges=sheets,max_iterations=settings.max_iterations,
                potential_tolerance_v=settings.potential_tolerance_v,density_tolerance=settings.density_tolerance,
                mixing=settings.mixing,max_states=settings.max_states,progress=report,cancel=cancel)
        except InterruptedError:raise Cancelled()
        poisson=sol.poisson;phi=poisson.phi_v;ec=a['ec_ev']-phi;ev=a['ev_ev']-phi
        error=_quantum_residual(grid,ec,a['electron_mass'],sol.energies_ev+shift,sol.psi)
        ep=EigenSolution(sol.energies_ev[:cfg.states]+shift,sol.psi[:,:cfg.states],error)
        sc={'status':'converged' if sol.converged else 'not_converged','converged':sol.converged,'iterations':len(sol.iteration_history),
            'potential_residual_v':sol.nonlinear_residual_v,'density_relative_change':sol.relative_density_change,
            'gauss_relative_error':sol.gauss_relative_error,'gauss_error_c_m2':poisson.gauss_error_c_m2,
            'occupancy_complete':sol.occupancy_complete,'potential_tolerance_v':settings.potential_tolerance_v,
            'density_tolerance':settings.density_tolerance,'reason':sol.reason}
        reason='达到自洽容差' if sol.converged else '自洽未收敛：'+sol.reason
        density=sol.electron_density_cm3
        zero_density_limit=settings.fermi_mode=='fixed_sheet_density' and settings.sheet_density_cm2==0
        # The kernel retains its finite empty-population sentinel internally.
        # Output energies share the display reference; never mutate its history.
        history=[dict(row,fermi_level_ev=None if zero_density_limit else row['fermi_level_ev']+shift)
                 for row in sol.iteration_history]
        electrostatic={'mode':mode,'converged':sol.converged,'occupancy_complete':sol.occupancy_complete,'reason':reason,
            'electron_density_cm3':density.tolist(),'hole_density_cm3':None,'fermi_level_ev':None if zero_density_limit else sol.fermi_level_ev+shift,
            'fermi_status':'zero_density_limit' if zero_density_limit else 'fixed_fermi' if settings.fermi_mode=='fixed_fermi' else 'solved_sheet_density',
            'sheet_density_cm2':sol.sheet_density_cm2,'iteration_history':history,
            'subband_energies_ev':(sol.energies_ev+shift).tolist(),'subband_sheet_density_cm2':sol.subband_sheet_density_cm2.tolist(),
            'quantum_domain':'closed_finite_slab','carrier_model':'electrons_spin2_gamma_isotropic_full_ionization'}
        warnings.extend(['空穴密度与占据反馈未计算；未以0代替；不输出e–hh跃迁',
                         '施主/受主按全电离近似；全部需要的有限盒态参与占据，与显示束缚态数分开',
                         '电势边界由用户给定；不自动推断欧姆/肖特基势垒或表面钉扎'])
        if zero_density_limit:warnings.append('固定零面密度为电子空占据极限；有限温度下不存在对应的有限EF，结果与迭代EF留空，内部数值哨兵不作为物理化学势输出')
        if not sol.converged:warnings.append(reason+'；本结果仅供诊断，不能作为有效预测')
    elif mode=='external_potential':
        poisson=solve_poisson(grid,a['dielectric'],ionic,left,right,sheets)
        phi=poisson.phi_v;ec=a['ec_ev']-phi;ev=a['ev_ev']-phi
        ep=solve_grid(grid,ec,a['electron_mass'],cfg.states)
        electrostatic={'mode':mode,'converged':None,'reason':'给定电荷与边界电势，未做自由载流子反馈',
            'electron_density_cm3':None,'hole_density_cm3':None,'fermi_level_ev':None,'sheet_density_cm2':None,'iteration_history':[]}
        warnings.append('外加模式仅求全电离固定电荷和边界条件的Poisson电势；自由电子/空穴密度未计算，未自洽')
    else:
        phi=np.zeros(n);ec=a['ec_ev'];ev=a['ev_ev'];poisson=None;density=None
        ep=solve_grid(grid,ec,a['electron_mass'],cfg.states)
        warnings.append('材料带阶与组分过渡模式，未计算电荷反馈；无非零界面电荷')
        if p.boundary.ignore_doping:warnings.append('用户明确忽略掺杂，浓度未参与求解')
    checkpoint()
    if electrostatic is not None:
        rho=ionic-elementary_charge*np.asarray(electrostatic['electron_density_cm3'])*1e6 if electrostatic['electron_density_cm3'] is not None else ionic
        electrostatic.update(potential_v=phi.tolist(),field_v_m=poisson.field_v_m.tolist(),
            donors_cm3=a['donors_cm3'].tolist(),acceptors_cm3=a['acceptors_cm3'].tolist(),
            volume_charge_c_m3=rho.tolist(),interface_records=records,
            left_displacement_c_m2=poisson.left_displacement_c_m2,right_displacement_c_m2=poisson.right_displacement_c_m2,
            gauss_error_c_m2=poisson.gauss_error_c_m2,poisson_relative_residual=poisson.relative_residual,
            boundary_conditions={'left':settings.left_boundary.model_dump(),'right':settings.right_boundary.model_dump(),'displacement_direction':'+z at both boundaries'},
            fermi_reference='unshifted provider reference as input; display/global shift added to output',
            hole_status='not_computed')
    electrons=_states(grid,ep,min(ec[0],ec[-1]),p.structure.layers,leak_limit=cfg.boundary_probability_limit)
    hp=None;holes=[]
    if cfg.heavy_holes and mode!='equilibrium_sp':
        hp=solve_grid(grid,-ev,a['hh_mass'],cfg.states)
        holes=_states(grid,hp,min(-ev[0],-ev[-1]),p.structure.layers,True,cfg.boundary_probability_limit)
        warnings.append('重空穴仅实验性标量限域态；未计算占据电荷')
    transition=None
    if electrons and holes:
        energy=electrons[0]['energy_ev']-holes[0]['energy_ev']
        if energy>0:transition={'energy_ev':energy,'wavelength_nm':1239.841984/energy,
            'overlap':float(np.sum(ep.psi[:,0]*hp.psi[:,0]*grid.weights_nm)**2),'label':'独立粒子e1–hh1；标量重空穴近似，不含激子'}
    if not electrons:warnings.append('未找到低于两端带边的电子束缚态；有限盒占据仍可能非零，不能将其误认为无电子')
    norm=float(np.max(abs(ep.psi.T@(ep.psi*grid.weights_nm[:,None])-np.eye(ep.psi.shape[1]))))
    layer_records=[]
    for l,m in zip(p.structure.layers,profile.layer_materials):
        provenance=material_parameters(l.al_fraction,cfg.temperature_k,p.material_set_id)['records']
        provenance={k:dict(v,origin='literature') for k,v in provenance.items()}
        layer_records.append({'id':l.id,'material':l.material,'al_fraction':l.al_fraction,'thickness_nm':l.thickness_nm,'parameters':m,
            'mismatch':(m['lattice_angstrom']-5.6533)/5.6533,'source_id':'NSM-AlGaAs','parameter_records':provenance})
    complete=len(electrons)<cfg.states
    r={'schema_version':'1.2','solver_version':SOLVER_VERSION,'material_version':profile.material_version,'input_hash':key,'project_revision':p.revision,'created_at':now(),'random_seed':cfg.random_seed,
       'model':{'band_edges':'组分过渡材料带阶（未自洽）','external_potential':'给定电荷/边界电势（未自洽）','equilibrium_sp':'一维平衡电子Schrödinger–Poisson（封闭有限量子域）'}[mode],
       'energy_reference':'NSM未偏移GaAs价带顶=0eV；全局显示平移='+str(shift)+'eV；电势与化学势参考分别记录',
       'units':{'z':'nm','energy':'eV','psi':'nm^(-1/2)','density':'nm^(-1)','potential':'V','field':'V/m','carrier_density':'cm^-3','sheet_density':'cm^-2','volume_charge':'C/m^3'},
       'z_nm':z.tolist(),'ec_ev':ec.tolist(),'ev_ev':ev.tolist(),'gap_ev':a['gap_ev'].tolist(),
       'interfaces_nm':grid.interfaces_nm.tolist(),'layer_index':grid.layer_index.tolist(),'grid_scheme':grid.scheme,
       'grid_faces_nm':grid.faces_nm.tolist(),'integration_weights_nm':grid.weights_nm.tolist(),'domain_nm':grid.domain_nm,
       'electrons':electrons,'holes':holes,'transition':transition,'layers':layer_records,'electrostatics':electrostatic,
       'diagnostics':{'actual_dz_nm':float(max(grid.weights_nm)),'grid_points':n,'effective_interfaces_nm':grid.interfaces_nm[1:-1].tolist(),
            'interface_snap_max_nm':0.,'normalization_error':norm,'relative_residual':max(ep.relative_residual,hp.relative_residual if hp else 0.),
            'refinement_delta_ev':None,'numerically_converged':False,'model_applicable':True,'experimentally_calibrated':False,
            'requested_states':cfg.states,'electron_count_complete':complete,'hole_count_complete':len(holes)<cfg.states if hp else None,
            'bound_state_count_complete':complete and (hp is None or len(holes)<cfg.states),'self_consistency':sc,'checks':{}},
       'warnings':warnings,'input_snapshot':p.model_dump(mode='json')}
    r.update(_band_geometry(p,grid,a,phi,poisson,records))
    if _checks:
        checks=_validate_device(p,r,progress,cancel);r['diagnostics']['checks']=checks
        cg=checks['grid_electrons'];r['diagnostics']['refinement_delta_ev']=cg.get('delta_ev')
        r['diagnostics']['numerically_converged']=cg['status']=='passed' and (hp is None or checks['grid_holes']['status']=='passed') and (mode!='equilibrium_sp' or checks['grid_charge']['status']=='passed')
        for name,c in checks.items():
            if c['status']=='failed':warnings.append(name+'检查未通过：'+c.get('reason',''))
    checkpoint();result=SimulationResult.model_validate(r).model_dump(mode='json')
    from backend.app.results import is_predictive_result
    if cache_eligible and is_predictive_result(result):physics_cache.put(key,result)
    return result


def _validate_device(p,r,progress,cancel):
    mode=p.electrostatics.mode;cfg=p.config;sc=r['diagnostics']['self_consistency']
    checks={name:check('not_run','未启用') for name in ['grid_electrons','grid_holes','grid_charge','domain']}
    if mode=='equilibrium_sp':
        checks['self_consistency']=check('passed' if sc['converged'] else 'failed',sc['reason'],**{k:v for k,v in sc.items() if k not in ('status','reason')})
        checks['occupation']=check('passed' if sc['occupancy_complete'] else 'failed','所有参与电荷的盒态占据截断检查，与显示态数不同')
    else:checks['self_consistency']=check('not_applicable','未启用电荷自洽')
    if cfg.refine_check and (mode!='equilibrium_sp' or sc['converged']):
        try:
            fine=simulate_device(p,_checks=False,_max_dz=cfg.dz_nm/2,progress=progress,cancel=cancel)
            if mode=='equilibrium_sp' and not fine['electrostatics']['converged']:raise ValueError('细网格自洽未收敛')
            for kind,key in [('electrons','grid_electrons'),('holes','grid_holes')]:
                c=matched_delta(r,fine,kind);c['tolerance_ev']=cfg.grid_tolerance_ev
                if c.get('delta_ev',0)>cfg.grid_tolerance_ev:c.update(status='failed',reason='网格能级变化超过容差')
                checks[key]=c
            if mode=='equilibrium_sp':
                a=r['electrostatics']['sheet_density_cm2'];b=fine['electrostatics']['sheet_density_cm2'];relative=abs(a-b)/max(abs(a),abs(b),1.)
                phi=np.asarray(r['electrostatics']['potential_v']);other=np.interp(r['z_nm'],fine['z_nm'],fine['electrostatics']['potential_v'])
                delta=float(max(abs(phi-other)))
                # Static potential accuracy and density stability are reported
                # independently; this is a numerical threshold, not experiment.
                checks['grid_charge']=check('passed' if relative<=.01 and delta<=.001 else 'failed','片密度与电势网格复核',relative_sheet_change=relative,tolerance_relative=.01,potential_delta_v=delta,potential_tolerance_v=.001)
        except ValueError as error:
            for key in ['grid_electrons','grid_holes','grid_charge']:checks[key]=check('not_run',str(error))
    if not cfg.heavy_holes:checks['grid_holes']=check('not_applicable','空穴未计算')
    if mode!='equilibrium_sp':checks['grid_charge']=check('not_applicable','自由载流子未计算')
    if cfg.domain_check:checks['domain']=check('not_applicable','电势边界定义实际有限器件；扩大外层会改变物理条件，不自动当作域误差检查')
    probability=max([s['boundary_probability'] for s in r['electrons']+r['holes']],default=0.)
    checks['boundary']=check('not_applicable' if not r['electrons'] and not r['holes'] else 'passed' if probability<cfg.boundary_probability_limit else 'failed',max_probability=probability,tolerance=cfg.boundary_probability_limit)
    residual=r['diagnostics']['relative_residual'];checks['residual']=check('passed' if residual<1e-9 else 'failed',value=residual,tolerance=1e-9)
    e=r.get('electrostatics')
    if e:checks['gauss']=check('passed' if mode!='equilibrium_sp' or sc['gauss_relative_error']<=p.electrostatics.density_tolerance else 'failed',error_c_m2=e['gauss_error_c_m2'],left_displacement_c_m2=e['left_displacement_c_m2'],right_displacement_c_m2=e['right_displacement_c_m2'])
    checks['enumeration']=check('passed' if r['diagnostics']['bound_state_count_complete'] else 'not_run','显示态数耗尽时不能确认全部束缚态；载流子占据另行检查')
    return checks
