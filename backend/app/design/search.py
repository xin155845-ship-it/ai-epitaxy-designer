import numpy as np
from backend.app.schemas import Project, Layer, SearchOptions, ParameterScan, SearchOptionsV2, TemplateParameters
from backend.app.physics.core import simulate, validate_model, SOLVER_VERSION, MATERIAL_VERSION

class Cancelled(Exception): pass


def _guard_template_physics(p):
    if p.electrostatics.mode!='band_edges' or p.interfaces or any((l.doping_cm3 or 0)>0 or l.donors_cm3 or l.acceptors_cm3 for l in p.structure.layers):
        raise ValueError('模板搜索会重建层序，尚不支持保留掺杂、界面或电势配置；请使用保持对象ID的层厚扫描')

def template(count=1,width=8.,barrier=3.,al=.3,outer=20.):
    p=Project(name=['','GaAs / AlGaAs 单量子阱','对称双量子阱'][count] if count<3 else f'{count}周期多量子阱')
    layers=[Layer(material='AlGaAs',al_fraction=al,thickness_nm=outer)]
    for i in range(count):
        layers.append(Layer(thickness_nm=width))
        if i<count-1: layers.append(Layer(material='AlGaAs',al_fraction=al,thickness_nm=barrier))
    layers.append(Layer(material='AlGaAs',al_fraction=al,thickness_nm=outer))
    p.structure.layers=layers; p.target.well_count=count; p.target.width_nm=width
    return p

def _search_legacy(p:Project,o:SearchOptions,progress,cancel):
    _guard_template_physics(p)
    validate_model(p)
    if any(l.locked for l in p.structure.layers): raise ValueError('模板搜索会生成新层序；请先解除层锁，或用扫描保持锁定层')
    n=o.samples; total=n*n*n; done=0; accepted=[]; rejected=0
    calibrated=p.target.calibrated
    for width in np.linspace(*o.width_range,n):
        for barrier in np.linspace(*o.barrier_range,n):
            for al in np.linspace(*o.al_range,n):
                if cancel(): raise Cancelled()
                q=template(p.target.well_count,float(width),float(barrier),float(al),outer=float(barrier))
                q.config=p.config.model_copy(deep=True)
                q.boundary=p.boundary.model_copy(deep=True); q.target=p.target.model_copy(deep=True)
                evaluation=q.model_copy(deep=True); evaluation.config.refine_check=False
                r=simulate(evaluation); done+=1; progress(done,total)
                if not r['electrons'] or any(not s['numerically_localized'] for s in r['electrons'][:1]): rejected+=1; continue
                t=r['transition']['energy_ev'] if r['transition'] else None
                if o.max_transition_error_ev is not None and (not calibrated or p.target.transition_ev is None): raise ValueError('跃迁硬约束需要已校准的目标跃迁能量')
                if o.max_transition_error_ev is not None and (t is None or abs(t-p.target.transition_ev)>o.max_transition_error_ev): rejected+=1; continue
                c={}
                if calibrated:
                    if p.target.width_nm is not None: c['width']=abs(width-p.target.width_nm)/max(p.target.width_nm,1)
                    if p.target.barrier_ev is not None: c['barrier']=abs(.79*al-p.target.barrier_ev)/max(p.target.barrier_ev,.05)
                    if p.target.transition_ev is not None:
                        if t is None: rejected+=1; continue
                        c['transition']=abs(t-p.target.transition_ev)/.05
                    if p.target.points:
                        xy=np.array(p.target.points); order=np.argsort(xy[:,0]); xy=xy[order]
                        if xy[0,0]<0 or xy[-1,0]>r['z_nm'][-1]: rejected+=1; continue
                        actual=np.interp(xy[:,0],r['z_nm'],r['ec_ev'])-1.424-q.config.energy_shift_ev
                        c['curve_rmse']=float(np.sqrt(np.mean((actual-xy[:,1])**2))/.05)
                else: c['topology']=0.0
                score=float(sum(c.values())/max(len(c),1))
                accepted.append({'project':q.model_dump(),'score':score,'contributions':{k:float(v) for k,v in c.items()},
                                 'metrics':{'electron_ev':r['electrons'][0]['energy_ev'],'transition_ev':t,'barrier_ev':.79*float(al)},
                                 'result':r,'assumptions':r['warnings'],'unmet':[],
                                 'scoring':'各启用项等权平均；阱宽按目标归一、带阶按max(目标,0.05eV)、跃迁及曲线RMSE按0.05eV归一'})
                # Bound retained wavefunction arrays independently of search sample count.
                accepted.sort(key=lambda item:item['score'])
                unique=[]; fingerprints=set()
                for item in accepted:
                    ls=item['project']['structure']['layers']
                    key=(round(ls[1]['thickness_nm'],6),round(ls[0]['al_fraction'],6),round(ls[2]['thickness_nm'],6) if p.target.well_count>1 else None)
                    if key not in fingerprints:
                        fingerprints.add(key);unique.append(item)
                accepted=unique[:10]
    accepted.sort(key=lambda x:x['score']); diverse=accepted[:5]
    return {'candidates':diverse,'evaluated':done,'rejected':rejected,'scoring_mode':'quantitative' if calibrated else 'relative_topology',
            'message':'当前搜索范围内的候选排序，非全局最优' if diverse else '在本次材料库、模板、搜索范围和约束下未找到。可尝试放宽跃迁容差或扩大有效范围。',
            'search_options':o.model_dump(),'barrier_scope':'搜索厚度应用于所有AlGaAs层，包括外侧有限域势垒','target':p.target.model_dump()}

def scan(p:Project,o:ParameterScan,progress,cancel):
    layer=next((l for l in p.structure.layers if l.id==o.layer_id),None)
    if layer is None: raise ValueError('扫描层不存在')
    if layer.locked: raise ValueError('扫描层已锁定，请先解锁')
    points=[]
    metadata={'solver_version':SOLVER_VERSION,'material_version':MATERIAL_VERSION,'material_set_id':p.material_set_id}
    for i,width in enumerate(np.linspace(o.start,o.stop,o.points)):
        if cancel(): raise Cancelled()
        q=p.model_copy(deep=True)
        next(l for l in q.structure.layers if l.id==o.layer_id).thickness_nm=float(width)
        q.config.refine_check=False;q.config.domain_check=False
        try:
            r=simulate(q,cancel=cancel)
            from backend.app.results import is_predictive_result
            if not is_predictive_result(r):raise ValueError('自洽未收敛，本扫描点没有有效预测')
            metadata={'solver_version':r['solver_version'],'material_version':r['material_version'],
                      'material_set_id':r['input_snapshot']['material_set_id']}
            e=r['electrons'][0]['energy_ev'] if r['electrons'] else None
            points.append({'width_nm':float(width),'electron_ev':e,'transition_ev':r['transition']['energy_ev'] if r['transition'] else None,
                           'status':'succeeded' if e is not None else 'no_bound_state','input_hash':r['input_hash'],
                           'project':q.model_dump(),'metrics':r['diagnostics'],'warnings':r['warnings'],**metadata})
        except ValueError as ex: points.append({'width_nm':float(width),'status':'failed','error':str(ex),'project':q.model_dump()})
        progress(i+1,o.points)
    return {'points':points,'scan':o.model_dump(),**metadata,'input_snapshot':p.model_dump()}


def build_template(params: TemplateParameters):
    return template(params.well_count,params.width_nm,params.inner_barrier_nm,params.al_fraction,params.outer_barrier_nm)

def search(p,o,progress,cancel):
    _guard_template_physics(p)
    if not isinstance(o,SearchOptionsV2):return _search_legacy(p,o,progress,cancel)
    from backend.app.design.scoring import evaluate_objective
    from backend.app.fingerprints import design_key,digest
    validate_model(p)
    if any(l.locked for l in p.structure.layers):raise ValueError('模板搜索不能覆盖锁定层，请先解锁')
    if o.max_transition_error_ev is not None and (not p.target.calibrated or p.target.transition_ev is None):raise ValueError('跃迁硬约束需要已校准跃迁目标')
    widths=np.unique(np.linspace(*o.well_width_range_nm,o.samples_per_axis));als=np.unique(np.linspace(*o.al_fraction_range,o.samples_per_axis))
    inners=np.unique(np.linspace(*o.inner_barrier_range_nm,o.samples_per_axis)) if p.target.well_count>1 else [3.]
    total=len(widths)*len(als)*len(inners)
    if total>o.max_evaluations:raise ValueError(f'预计{total}次计算超过预算{o.max_evaluations}，请调整采样或预算')
    accepted=[];done=0;rejections={};source=design_key(p);options_key=design_key(p,o.model_dump(mode='json'))
    for width in widths:
        for inner in inners:
            for al in als:
                if cancel():raise Cancelled()
                params=TemplateParameters(well_count=p.target.well_count,width_nm=float(width),inner_barrier_nm=float(inner),outer_barrier_nm=o.outer_barrier_nm,al_fraction=float(al))
                q=build_template(params);q.config=p.config.model_copy(deep=True);q.boundary=p.boundary.model_copy(deep=True);q.target=p.target.model_copy(deep=True)
                evaluation=q.model_copy(deep=True);evaluation.config.refine_check=False;evaluation.config.domain_check=False
                reason=None
                try:
                    r=simulate(evaluation)
                    if not r['electrons']:reason='没有电子束缚态'
                    elif not r['electrons'][0]['numerically_localized']:reason='基态边界泄漏'
                    else:
                        score=evaluate_objective(q,r,o)
                        if not score['feasible']:reason='、'.join(score['unmet'])
                except ValueError as ex:reason=str(ex)
                done+=1;progress(done,total)
                if reason:rejections[reason]=rejections.get(reason,0)+1;continue
                accepted.append({'candidate_id':digest(params.model_dump(mode='json'))[:24],'source_design_key':source,'search_key':options_key,'project':q.model_dump(mode='json'),'result':r,**score,'metrics':{'electron_ev':r['electrons'][0]['energy_ev'],'transition_ev':r['transition']['energy_ev'] if r['transition'] else None,'barrier_ev':.79*float(al),'boundary_probability':r['electrons'][0]['boundary_probability']},'refined':False,'assumptions':r['warnings'],'scoring':'加权归一化目标偏差；粗网格候选须采用前复算'})
                accepted.sort(key=lambda c:(c['score'],c['candidate_id']));accepted=accepted[:5]
    return {'candidates':accepted,'evaluated':done,'rejected':sum(rejections.values()),'rejection_reasons':rejections,'source_design_key':source,'search_key':options_key,'search_options':o.model_dump(mode='json'),'scoring_mode':'quantitative' if p.target.calibrated else 'relative_topology','message':'本次有限模板内候选，非全局最优；采用前按完整设置复算' if accepted else '本次范围内未找到候选：'+str(rejections),'barrier_scope':'阱间势垒参与搜索，外侧势垒厚度独立固定','target':p.target.model_dump(mode='json')}
