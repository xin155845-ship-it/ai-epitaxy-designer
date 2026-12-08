"""Independent grid/domain diagnostics; no alteration of the user's structure."""
import numpy as np
from scipy.optimize import linear_sum_assignment

def check(status,reason='',**values):return dict(status=status,reason=reason,**values)

def matched_delta(a,b,kind,shift=0.):
    available=a[kind];count=min(3,len(available))
    while count<len(available) and abs(available[count]['energy_ev']-available[count-1]['energy_ev'])<1e-5:count+=1
    states=available[:count];other=b[kind]
    if not states:return check('not_applicable','没有束缚态')
    if len(other)<len(states):return check('failed','细化或扩大域后束缚态数量不足，不能匹配')
    za=np.array(a['z_nm']);zb=np.array(b['z_nm'])-shift;w=np.array(a['integration_weights_nm'])
    gram=np.array([[np.sum(np.array(s['psi'])*np.interp(za,zb,t['psi'],left=0,right=0)*w) for t in other] for s in states])
    overlaps=abs(gram)**2;rows,cols=linear_sum_assignment(-overlaps);matched=dict(zip(rows,cols))
    groups=[]
    for i in range(len(states)):
        if not groups or abs(states[i]['energy_ev']-states[i-1]['energy_ev'])>=1e-5:groups.append([i])
        else:groups[-1].append(i)
    subspace=[];deltas=[]
    for group in groups:
        selected=[matched[i] for i in group]
        subspace.append(float(np.min(np.linalg.svd(gram[np.ix_(group,selected)],compute_uv=False))**2))
        ea=sorted(states[i]['energy_ev'] for i in group);eb=sorted(other[i]['energy_ev'] for i in selected)
        deltas.extend(abs(x-y) for x,y in zip(ea,eb))
    minimum=min(subspace)
    return check('passed' if minimum>=.5 else 'failed','态/近简并子空间匹配不足' if minimum<.5 else '',delta_ev=float(max(deltas)),minimum_overlap=float(min(overlaps[rows,cols])),minimum_subspace_overlap=minimum,degeneracy_threshold_ev=1e-5,matching='weighted_overlap_and_degenerate_subspace')


def validate_numerics(project,result):
    from backend.app.physics.core import simulate
    cfg=project.config
    checks={name:check('not_run','未启用') for name in ['grid_electrons','grid_holes','domain']}
    if cfg.refine_check:
        q=project.model_copy(deep=True)
        try:
            fine=simulate(q,_checks=False,_max_dz=cfg.dz_nm/2)
            for kind,key in [('electrons','grid_electrons'),('holes','grid_holes')]:
                c=matched_delta(result,fine,kind)
                if c.get('delta_ev',0)>cfg.grid_tolerance_ev:c['status']='failed';c['reason']='网格变化超过容差'
                c['tolerance_ev']=cfg.grid_tolerance_ev;checks[key]=c
        except ValueError as e:
            for key in ['grid_electrons','grid_holes']:checks[key]=check('not_run',str(e))
    if not cfg.heavy_holes:checks['grid_holes']=check('not_applicable','未启用重空穴')
    if cfg.domain_check:
        ls=project.structure.layers
        if len(ls)<3 or ls[0].material!='AlGaAs' or ls[-1].material!='AlGaAs' or ls[0].al_fraction!=ls[-1].al_fraction:
            checks['domain']=check('not_applicable','仅在两端相同AlGaAs恒定势垒时检查')
        else:
            q=project.model_copy(deep=True);extend=cfg.domain_extension_nm
            try:
                q.structure.layers[0].thickness_nm+=extend;q.structure.layers[-1].thickness_nm+=extend
                bigger=simulate(q,_checks=False)
                parts={kind:matched_delta(result,bigger,kind,extend) for kind in ['electrons','holes'] if kind=='electrons' or cfg.heavy_holes}
                deltas=[v['delta_ev'] for v in parts.values() if 'delta_ev' in v]
                status='not_applicable' if not deltas else 'failed' if any(v['status']=='failed' for v in parts.values()) or max(deltas)>cfg.domain_tolerance_ev else 'passed'
                checks['domain']=check(status,'比较副本向两端延长，按有源区配准',delta_ev=max(deltas,default=None),tolerance_ev=cfg.domain_tolerance_ev,extension_nm=extend,coordinate_shift_nm=extend,carrier_checks=parts,validation_snapshot=q.model_dump(mode='json',include={'structure','config','boundary'}))
            except ValueError as e:checks['domain']=check('not_run',str(e))
    probability=max([s['boundary_probability'] for s in result['electrons']+result['holes']],default=0.)
    checks['boundary']=check('not_applicable' if not result['electrons'] and not result['holes'] else 'passed' if probability<cfg.boundary_probability_limit else 'failed',max_probability=probability,tolerance=cfg.boundary_probability_limit)
    residual=result['diagnostics']['relative_residual']
    checks['residual']=check('passed' if residual<1e-9 else 'failed',value=residual,tolerance=1e-9)
    carrier_checks={'electrons':check('passed' if result['diagnostics']['electron_count_complete'] else 'not_run')}
    carrier_checks['holes']=check('not_applicable' if not cfg.heavy_holes else 'passed' if result['diagnostics']['hole_count_complete'] else 'not_run')
    checks['enumeration']=check('passed' if result['diagnostics']['bound_state_count_complete'] else 'not_run','请求态数已耗尽时不能确认束缚态总数',carrier_checks=carrier_checks)
    return checks
