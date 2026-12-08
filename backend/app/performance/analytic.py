import math
from .contracts import PredictionResult,PredictionRequest,ConditionSet
from .registry import FORMULAS
from backend.app.fingerprints import digest
from backend.app.results import is_predictive_result

Q=1.602176634e-19
HC_EV_NM=1239.8419843320026


def evaluate_formula(formula_id,typed_inputs,*,conditions=None,input_hash=None,source_ids=()):
    if formula_id not in FORMULAS:raise ValueError('未注册的公式')
    formula=FORMULAS[formula_id];unknown=set(typed_inputs)-set(formula['inputs'])
    if unknown:raise ValueError('公式包含未声明输入：'+','.join(sorted(unknown)))
    missing=[key for key in formula['inputs'] if typed_inputs.get(key) is None]
    base=dict(metric_id=formula_id,unit=formula['unit'],conditions=ConditionSet.model_validate(conditions or {}),
              model_id='analytic:'+formula_id,model_version='1',input_hash=input_hash or digest(typed_inputs),
              source_ids=list(source_ids)+[formula['source']],assumptions=[formula['assumption']])
    if missing:return PredictionResult(value=None,kind='unavailable',status='unavailable',missing_inputs=missing,**base)
    x={k:float(v) for k,v in typed_inputs.items()}
    if any(not math.isfinite(v) for v in x.values()):raise ValueError('输入必须为有限数值')
    zero_allowed={'quantum_efficiency','power_w','thermal_resistance_k_w','internal_loss_m1','mirror_loss_m1'}
    if any(v<0 or (v==0 and k not in zero_allowed) for k,v in x.items()):raise ValueError('输入超出公式适用域，需正数或允许的非负数')
    for k in ('quantum_efficiency','reflectivity_1','reflectivity_2','confinement_factor'):
        if k in x and x[k]>1:raise ValueError('效率、反射率和限制因子不得大于1')
    match formula_id:
        case 'photon_wavelength':value=HC_EV_NM/x['energy_ev']
        case 'sheet_resistance':value=1/(Q*x['sheet_density_m2']*x['mobility_m2_vs'])
        case 'responsivity':value=x['quantum_efficiency']*x['wavelength_nm']/HC_EV_NM
        case 'temperature_rise':value=x['thermal_resistance_k_w']*x['power_w']
        case 'mirror_loss':value=(-math.log(x['reflectivity_1'])-math.log(x['reflectivity_2']))/(2*x['cavity_length_m'])
        case 'threshold_gain':value=(x['internal_loss_m1']+x['mirror_loss_m1'])/x['confinement_factor']
    return PredictionResult(value=value,kind='analytic',status='completed',**base)


def transition_wavelength(delta_ev,provenance):
    if provenance.get('energy_reference_matches') is not True:raise ValueError('必须确认电子与空穴态具有相同的能量参考')
    result=evaluate_formula('photon_wavelength',{'energy_ev':delta_ev},conditions=provenance.get('conditions'),input_hash=provenance.get('input_hash'),source_ids=provenance.get('source_ids',()))
    return PredictionResult.model_validate(result.model_dump()|{'metric_id':'transition_wavelength'})


def evaluate_metric(request:PredictionRequest,inputs,*,progress=None,cancel=None):
    request=PredictionRequest.model_validate(request)
    if request.metric_id in FORMULAS:
        return evaluate_formula(request.metric_id,inputs,conditions=request.conditions.model_dump(),input_hash=request.input_hash,source_ids=request.selected_source_ids)
    if request.metric_id=='transition_wavelength':
        missing=[]
        if not is_predictive_result(inputs):missing.append('converged_result')
        if not inputs.get('electrons'):missing.append('electron_states')
        if not inputs.get('holes'):missing.append('hole_states')
        if not inputs.get('energy_reference'):missing.append('energy_reference')
        if inputs.get('input_hash')!=request.input_hash:missing.append('matching_input_snapshot')
        if inputs.get('diagnostics',{}).get('model_applicable') is False:missing.append('applicable_model')
        if not missing:
            delta=inputs['electrons'][0]['energy_ev']-inputs['holes'][0]['energy_ev']
            r=transition_wavelength(delta,{'energy_reference_matches':True,'conditions':request.conditions.model_dump(),'input_hash':request.input_hash,'source_ids':request.selected_source_ids})
            return PredictionResult.model_validate(r.model_dump()|{'kind':'physics','status':'experimental','model_id':'scalar-e1-hh1','assumptions':['实验性独立粒子标量重空穴近似；忽略激子、占据、注入、增益与腔选模；非实际激射波长'],'validation_record':'现有能级求解器；未实验校准'})
    elif request.metric_id=='lasing_wavelength':missing=['validated_gain_model','injection_model','cavity_mode_selection','validated_material_parameters']
    else:raise ValueError('未知性能指标')
    return PredictionResult(metric_id=request.metric_id,value=None,unit='nm',kind='unavailable',status='unavailable',
                            conditions=request.conditions,input_hash=request.input_hash,model_id='capability-check',model_version='1',missing_inputs=missing,
                            assumptions=['不能由电子能级或hc/E换算推断实际器件激射波长'])
