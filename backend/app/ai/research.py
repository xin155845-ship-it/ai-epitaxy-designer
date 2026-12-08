"""Finite local research. Screening and final verification are separate, budgeted solves.

All candidates are complete copies of the input. No insertion, identity replacement,
material model change, provider call, or growth process inference occurs here.
"""
from __future__ import annotations
import math
import re
import time
import numpy as np
from backend.app.schemas import Project
from backend.app.physics.core import simulate, validate_model
from backend.app.physics.validation import matched_delta
from backend.app.results import is_predictive_result
from backend.app.ai.research_types import ResearchPlan


def _location(project,v):
    if v.scope=='layer':
        found=next((l for l in project.structure.layers if l.id==v.layer_id),None)
        if found is None:raise ValueError('unknown stable layer ID')
        if found.locked:raise ValueError('layer is locked / 锁定')
        if v.field=='al_fraction' and found.material!='AlGaAs':raise ValueError('Al fraction variable requires AlGaAs')
        if v.field in ('donors_cm3','acceptors_cm3'):
            if project.electrostatics.mode=='band_edges':raise ValueError('doping variable requires charge-feedback mode')
            if found.doping_cm3:raise ValueError('legacy doping conflicts with explicit donor/acceptor channel')
        return found
    if v.scope=='interface':
        found=next((i for i in project.interfaces if (i.left_layer_id,i.right_layer_id)==(v.left_layer_id,v.right_layer_id)),None)
        if found is None:raise ValueError('unknown existing adjacent interface pair')
        if any(l.locked and l.id in (v.left_layer_id,v.right_layer_id) for l in project.structure.layers):raise ValueError('adjacent layer is locked / 锁定')
        if v.field=='sheet_density_cm2' and project.electrostatics.mode=='band_edges':raise ValueError('sheet charge requires charge-feedback mode')
        if project.config.grid_scheme!='aligned_fv':raise ValueError('interface variables require aligned_fv')
        return found
    if project.electrostatics.mode!='equilibrium_sp':raise ValueError('density or EF variable requires equilibrium_sp')
    required='fixed_sheet_density' if v.field=='sheet_density_cm2' else 'fixed_fermi'
    if project.electrostatics.fermi_mode!=required:raise ValueError('variable is inactive under selected Fermi constraint')
    if any(l.locked for l in project.structure.layers):raise ValueError('electrostatic changes affect locked layer / 锁定')
    return project.electrostatics


def _candidate(project,variables,values):
    q=project.model_copy(deep=True)
    for v in variables:setattr(_location(q,v),v.field,float(values[v.key]))
    return validate_model(q)


def _metrics(project,result,required):
    metrics={'total_thickness_nm':sum(l.thickness_nm for l in project.structure.layers),
             'mean_al_fraction':sum(l.al_fraction*l.thickness_nm for l in project.structure.layers)/sum(l.thickness_nm for l in project.structure.layers)}
    for kind,key in [('electrons','electron_energy_ev'),('holes','hole_energy_ev')]:
        if result.get(kind):metrics[key]=float(result[kind][0]['energy_ev'])
    if result.get('transition'):
        metrics['transition_ev']=float(result['transition']['energy_ev']);metrics['overlap']=float(result['transition']['overlap'])
    if not required.issubset(metrics):raise ValueError('requested observable unavailable (no valid bound state or transition)')
    if any(not math.isfinite(metrics[k]) for k in required):raise ValueError('nonfinite observable')
    return metrics


def _points(plan,n):
    """Bounded grid covers midpoint and endpoints first; LHS has one point per stratum."""
    rng=np.random.default_rng(plan.seed);d=len(plan.variables)
    if plan.mode=='sensitivity':
        points=[np.full(d,.5)]
        for axis in range(d):
            for x in (0.,1.):
                row=np.full(d,.5);row[axis]=x;points.append(row)
        normalized=np.asarray(points[:n])
    elif plan.sampling=='grid':
        # Nested dyadic sequence avoids materializing exponentially large Cartesian grids.
        rows=[np.full(d,.5),np.zeros(d),np.ones(d)]
        level=2
        while len(rows)<n:
            for axis in range(d):
                for numerator in range(1,2**level,2):
                    row=np.full(d,.5);row[axis]=numerator/2**level;rows.append(row)
                    if len(rows)>=n:break
                if len(rows)>=n:break
            level+=1
        normalized=np.asarray(rows[:n])
    elif plan.sampling=='random': normalized=rng.random((n,d))
    else:normalized=np.stack([(rng.permutation(n)+rng.random(n))/n for _ in range(d)],axis=1)
    output=[]
    for row in normalized:
        values={}
        for i,v in enumerate(plan.variables):
            x=float(row[i])
            if plan.mode=='uncertainty' and v.distribution=='normal':
                from scipy.special import ndtr,ndtri
                low=ndtr((v.lower-v.mean)/v.sigma);high=ndtr((v.upper-v.mean)/v.sigma)
                value=float(v.mean+v.sigma*ndtri(np.clip(low+x*(high-low),1e-15,1-1e-15)))
            else:value=v.lower+x*(v.upper-v.lower)
            values[v.key]=float(np.clip(value,v.lower,v.upper))
        output.append(values)
    return output


def evaluate_plan(project,plan,progress=lambda done,total:None,cancel=lambda:False):
    """Return a portable result dict; max_evaluations counts EVERY simulate invocation.

    Intermediate solves deliberately omit grid/domain checks and are labelled screening.
    The final candidate is recomputed from the original configuration with independent
    requested refinement/domain checks. Budget exhaustion cannot promote screening.
    """
    plan=ResearchPlan.model_validate(plan.model_dump() if isinstance(plan,ResearchPlan) else plan)
    project=validate_model(Project.model_validate(project.model_dump()))
    required={o.metric for o in plan.objectives}|{o.metric for o in plan.observations}
    for observation in plan.observations:
        temperatures=re.findall(r'(?<![\w.])(\d+(?:\.\d+)?)\s*(?:K\b|开尔文)',observation.conditions,re.IGNORECASE)
        if any(float(value)!=project.config.temperature_k for value in temperatures):raise ValueError('measurement conditions specify an unsupported temperature')
    if not project.config.heavy_holes and required & {'hole_energy_ev','transition_ev','overlap'}:raise ValueError('hole/transition metrics require a supported hole model')
    for v in plan.variables:
        _location(project,v)
        for endpoint in (v.lower,v.upper):
            values={w.key:getattr(_location(project,w),w.field) for w in plan.variables}
            values[v.key]=endpoint;_candidate(project,plan.variables,values)
    # Combined upper bounds must obey finite domain limits before any solver work.
    _candidate(project,plan.variables,{v.key:v.upper for v in plan.variables})
    start=time.monotonic();calls=0;status='completed';evaluations=[]
    warnings=['Finite sampled candidates; no unique or global optimum is established.',
              'Screening results omit independent grid/domain verification; only final_candidate is independently checked.']
    def stopped():return bool(cancel()) or time.monotonic()-start>=plan.timeout_seconds
    class Stop(Exception):pass
    def solve(q,**kwargs):
        nonlocal calls,status
        if stopped():
            status='cancelled' if cancel() else 'timed_out';raise Stop()
        if calls>=plan.max_evaluations:raise Stop()
        calls+=1;progress(calls,plan.max_evaluations)
        try:return simulate(q,_checks=False,cancel=stopped,**kwargs)
        except Exception:
            if stopped():status='cancelled' if cancel() else 'timed_out';raise Stop()
            raise
    def evaluate(values,phase):
        entry={'id':f'eval-{len(evaluations)+1}','phase':phase,'values':dict(values),'status':'failed','verified':False}
        evaluations.append(entry)
        try:
            q=_candidate(project,plan.variables,values);entry['project']=q.model_dump(mode='json')
            result=solve(q);entry['result']=result
            if not is_predictive_result(result):raise ValueError('SP not converged or occupancy incomplete; diagnostics only')
            metrics=_metrics(q,result,required);entry['metrics']=metrics
            errors=[abs(metrics[o.metric]-o.target)/o.scale for o in plan.objectives]
            residuals=[(metrics[o.metric]-o.value)/o.sigma for o in plan.observations]
            entry.update(objective_errors=errors,score=float(sum(o.weight*x*x for o,x in zip(plan.objectives,errors))),measurement_residuals=residuals)
            if plan.mode=='fit':entry['score']=float(sum(x*x for x in residuals))
            if phase=='final':
                checks={}
                if q.config.refine_check:
                    finer=solve(q,_max_dz=q.config.dz_nm/2)
                    if not is_predictive_result(finer):raise ValueError('independent fine-grid SP is not predictive')
                    for kind in ['electrons']+(['holes'] if q.config.heavy_holes else []):
                        c=matched_delta(result,finer,kind);checks['grid_'+kind]=c
                        if c['status']!='passed' or c['delta_ev']>q.config.grid_tolerance_ev:raise ValueError('independent refinement failed for '+kind)
                    if q.electrostatics.mode=='equilibrium_sp':
                        a=result['electrostatics']['sheet_density_cm2'];b=finer['electrostatics']['sheet_density_cm2']
                        relative=abs(a-b)/max(abs(a),abs(b),1.)
                        phi=np.asarray(result['electrostatics']['potential_v'])
                        other=np.interp(result['z_nm'],finer['z_nm'],finer['electrostatics']['potential_v'])
                        delta=float(max(abs(phi-other)))
                        checks['grid_charge']={'status':'passed' if relative<=.01 and delta<=.001 else 'failed','relative_sheet_change':relative,'potential_delta_v':delta}
                        if checks['grid_charge']['status']!='passed':raise ValueError('independent SP charge/potential refinement failed')
                if q.config.domain_check and q.electrostatics.mode!='band_edges':
                    checks['domain']={'status':'not_applicable','reason':'device potential boundaries define the physical finite device; extension would change the problem'}
                if q.config.domain_check and q.electrostatics.mode=='band_edges':
                    layers=q.structure.layers
                    if len(layers)<3 or layers[0].material!='AlGaAs' or layers[-1].material!='AlGaAs' or layers[0].al_fraction!=layers[-1].al_fraction:raise ValueError('requested domain check is not applicable')
                    bigger=q.model_copy(deep=True)
                    bigger.structure.layers[0].thickness_nm+=q.config.domain_extension_nm
                    bigger.structure.layers[-1].thickness_nm+=q.config.domain_extension_nm
                    other=solve(bigger)
                    for kind in ['electrons']+(['holes'] if q.config.heavy_holes else []):
                        c=matched_delta(result,other,kind,q.config.domain_extension_nm);checks['domain_'+kind]=c
                        if c['status']!='passed' or c['delta_ev']>q.config.domain_tolerance_ev:raise ValueError('independent domain check failed')
                if result['diagnostics']['relative_residual']>=1e-9:raise ValueError('solver residual check failed')
                if q.electrostatics.mode=='equilibrium_sp' and result['diagnostics']['self_consistency']['gauss_relative_error']>q.electrostatics.density_tolerance:raise ValueError('SP Gauss conservation check failed')
                if any(not s['numerically_localized'] for s in result['electrons']+result['holes']):raise ValueError('bound-state localization check failed')
                if not result['diagnostics']['bound_state_count_complete']:raise ValueError('bound-state enumeration incomplete')
                result['diagnostics']['research_independent_checks']=checks
                result['diagnostics']['checks'].update(checks)
                result['diagnostics']['refinement_delta_ev']=checks.get('grid_electrons',{}).get('delta_ev')
                result['diagnostics']['numerically_converged']=bool(q.config.refine_check)
                entry['verified']=True
            entry['status']='success'
        except Stop:entry['error']='cancelled, timed out, or solver-call budget exhausted'
        except Exception as exc:entry['error']=str(exc)[:2000]
        return entry
    final_cost=1+int(project.config.refine_check)+int(project.config.domain_check and project.electrostatics.mode=='band_edges')
    sample_count=max(1,plan.max_evaluations-final_cost)
    for values in _points(plan,sample_count):
        if stopped():status='cancelled' if cancel() else 'timed_out';break
        if calls>=plan.max_evaluations:break
        evaluate(values,'screening')
    candidates=[e for e in evaluations if e['status']=='success' and e['phase']=='screening']
    pareto=[e['id'] for e in candidates if not any(all(a<=b for a,b in zip(other['objective_errors'],e['objective_errors'])) and any(a<b for a,b in zip(other['objective_errors'],e['objective_errors'])) for other in candidates)]
    final=None
    if candidates and not stopped() and calls+final_cost<=plan.max_evaluations:
        verified=evaluate(min(candidates,key=lambda e:e['score'])['values'],'final')
        if verified['status']=='success' and verified['verified']:final=verified
    if final is None:warnings.append('No independently verified final candidate: insufficient budget, cancellation, or failed numerical verification.')
    if stopped():status='cancelled' if cancel() else 'timed_out'
    summary={'experimentally_calibrated':False,'method':plan.sampling+' finite local sampling','successful_screening_points':len(candidates)}
    if plan.mode=='fit':
        warnings.append('All observations are fitted to this one input snapshot and energy reference; conditions are retained metadata, with explicit Kelvin mismatches rejected. Other condition differences require separate plans.')
        warnings.append('参数可辨识性未证明；underdetermined with a single measurement; residual fitting is not experimental calibration validation.' if len(plan.observations)<=len(plan.variables) else 'Parameter identifiability and independent validation remain unproven.')
        best=final or (min(candidates,key=lambda e:e['score']) if candidates else None)
        summary.update(weighted_residual_sum_squares=best['score'] if best else None,observations=[o.model_dump() for o in plan.observations],measurement_residuals=best.get('measurement_residuals') if best else None)
    if plan.mode=='sensitivity':
        derivatives={}
        for v in plan.variables:
            others=[w for w in plan.variables if w.key!=v.key]
            axis=[e for e in candidates if all(abs(e['values'][w.key]-(w.lower+w.upper)/2)<1e-10*max(1,abs(w.upper)) for w in others)]
            axis.sort(key=lambda e:e['values'][v.key])
            if len(axis)>=2:
                a,b=axis[0],axis[-1];dx=b['values'][v.key]-a['values'][v.key]
                if dx:derivatives[v.key]={m:(b['metrics'][m]-a['metrics'][m])/dx for m in required}
        summary.update(derivatives=derivatives,derivative_method='actual bounded endpoint finite differences; other variables at midpoint')
        if len(derivatives)!=len(plan.variables):warnings.append('Sensitivity budget or solver failures did not provide two distinct perturbations for every variable.')
    if plan.mode=='uncertainty':
        supported=all(v.distribution and v.distribution_source for v in plan.variables)
        summary.update(interpretation='assumed_distribution_propagation' if supported else 'scenario_analysis',distributions=[v.model_dump() for v in plan.variables],input_correlations='independent sampling assumed; physical correlations unknown',correlation_source=plan.correlation_source,
                       metrics={m:{'mean':float(np.mean([e['metrics'][m] for e in candidates])),'std':float(np.std([e['metrics'][m] for e in candidates])),'min':min(e['metrics'][m] for e in candidates),'max':max(e['metrics'][m] for e in candidates)} for m in required} if candidates else {})
        warnings.append('Input independence is an assumption; no covariance was inferred. Finite-sample ranges are not coverage guarantees.')
    if plan.mode=='next_point':
        center={v.key:(v.lower+v.upper)/2 for v in plan.variables}
        ranking=[]
        for e in candidates:
            distance=math.sqrt(sum(((e['values'][v.key]-center[v.key])/(v.upper-v.lower))**2 for v in plan.variables))
            contrast=sum(abs(e['metrics'][o.metric]-np.mean([other['metrics'][o.metric] for other in candidates]))/o.scale for o in plan.objectives)
            ranking.append({'evaluation_id':e['id'],'values':e['values'],'response_contrast':float(contrast),'normalized_distance':distance,'information_score':float(contrast*distance)})
        summary.update(method='actual-response contrast times normalized distance heuristic; not Bayesian information gain',ranking=sorted(ranking,key=lambda x:x['information_score'],reverse=True))
    return {'status':status,'input_snapshot':project.model_dump(mode='json'),'plan':plan.model_dump(mode='json'),'solver_calls':calls,'evaluations':evaluations,'candidates':candidates,'pareto_ids':pareto,'final_candidate':final,'summary':summary,'warnings':warnings}
