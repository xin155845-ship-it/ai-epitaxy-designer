"""One request produces structure, candidate parameters and a reviewable run input."""
from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass
import re
from pydantic import Field
from backend.app.catalog.models import Closed
from backend.app.catalog.service import expanded_layers
from backend.app.physics.exploration import (ExplorationInput, ExplorationLayer, ExplorationMaterial,
    MaterialValues, FieldEvidence, FIELD_LABELS)
from backend.app.periods import PeriodMember
from .blueprints import StructureDraft,compile_blueprint


class SimulationDraft(Closed):
    dz_nm: float | None
    states: int | None
    temperature_k: float | None
    left_potential_v: float | None
    right_potential_v: float | None


class CompleteDraft(StructureDraft):
    material_parameters: list[MaterialValues] = Field(default_factory=list,max_length=200)
    simulation: SimulationDraft | None = None


@dataclass
class GenerationResult:
    blueprint: object
    exploration: ExplorationInput | None
    assumptions: list[str]
    notice: str = ''
    numerical_compatible: bool = False


def complete_schema():
    from .assistant import model_schema
    return model_schema(CompleteDraft)


SEED_URL='https://github.com/microsoft/qmt/blob/master/materials.md'
# Exact values from the author's archived QMT table, not 300K calibrated data.
# The common hole mass 1m0 below is explicitly a placeholder, not from QMT.
SEEDS={
    'InAs':(-4.9,.417,.026,15.15),
    'GaSb':(-4.06,.812,.039,15.7),
    'InP':(-4.38,1.4236,.0795,12.5),
    'Si':(-4.05,3.48,1.108,11.7),
}


def material_key(layer):
    fractions=','.join(f'{k}={v:g}' for k,v in sorted(layer.composition.items()))
    return layer.material+(' ['+fractions+']' if fractions else '')


def seed_material(layer):
    key=material_key(layer)
    def evidence(kind, source, conditions):
        return {k: FieldEvidence(kind=kind,source=source,conditions=conditions) for k in FIELD_LABELS}
    if layer.material in ('GaAs','AlGaAs') and not set(layer.composition)-{'Al'} and 0<=layer.composition.get('Al',0)<=.35:
        from backend.app.physics.core import material
        values=material(layer.composition.get('Al',0))
        return ExplorationMaterial(material=key,ec_ev=values['ec_ev'],gap_ev=values['gap_ev'],electron_mass=values['electron_mass'],
            hole_mass=values['hh_mass'],dielectric=values['dielectric'],source_ids=[],
            field_evidence=evidence('reference','NSM，内置GaAs/AlGaAs参数集','300K，Al组分0～0.35，GaAs价带顶=0eV'),
            basis='内置NSM300K标量参数；GaAs价带顶=0eV；与其他真空参考材料混用时必须重新对齐带边。')
    if layer.material in SEEDS:
        ec,gap,mass,eps=SEEDS[layer.material]
        refs=evidence('reference',SEED_URL,'按QMT原表，温度条件待核对')
        refs['hole_mass']=FieldEvidence(kind='placeholder',source='内置探索默认1m₀',conditions='演示假设，需按晶向和温度替换')
        return ExplorationMaterial(material=key,ec_ev=ec,gap_ev=gap,electron_mass=mass,hole_mass=1.,dielectric=eps,source_ids=[],field_evidence=refs,
            basis='内置探索种子：Ec=-电子亲和势、Eg、me、ε取QMT原表，温度条件未统一核实，不作温度外推；mh=1m0为演示占位假设。'+SEED_URL)
    return ExplorationMaterial(material=key,ec_ev=-4.,gap_ev=1.,electron_mass=1.,hole_mass=1.,dielectric=10.,source_ids=[],
        field_evidence=evidence('placeholder','通用数值初值','材料及适用条件待核对'),
        basis='无已核实材料数据：Ec=-4eV、Eg=1eV、me=mh=1m0、ε=10均为通用数值演示占位值，不代表'+layer.material+'；请编辑后再作物理判断。')


def normalize_partial(payload):
    """Only supply absent metadata/fields, never replace an explicit numeric value."""
    if not isinstance(payload,dict):raise ValueError('AI输出不是结构对象')
    data=deepcopy(payload);changed=False
    if 'blocks' not in data and isinstance(data.get('layers'),list):
        data['blocks']=[dict(label='AI层序',repeat=1,layers=data.pop('layers'))];changed=True
    for key,value in dict(name='AI完整候选',family='通用材料',device='一维探索',substrate='待填',description='AI候选，元数据由本机补全',questions=[],assumptions=[],source_ids=[]).items():
        if key not in data:data[key]=value;changed=True
    if not isinstance(data.get('blocks'),list):raise ValueError('结构缺少有效层序')
    simulation=data.get('simulation')
    if isinstance(simulation,dict):
        for key in SimulationDraft.model_fields:
            if key not in simulation:simulation[key]=None;changed=True
    for bi,block in enumerate(data['blocks'],1):
        if not isinstance(block,dict):raise ValueError('结构层块格式错误')
        for key,value in dict(label=f'层块{bi}',repeat=1).items():
            if key not in block:block[key]=value;changed=True
        if not isinstance(block.get('layers'),list):raise ValueError('层块缺少有效层序')
        for layer in block['layers']:
            if not isinstance(layer,dict):raise ValueError('层参数格式错误')
            for key,value in dict(role='候选层',thickness_nm=None,composition=[],donors_cm3=None,acceptors_cm3=None,interface_after=None,notes='').items():
                if key not in layer:layer[key]=value;changed=True
            if isinstance(layer['composition'],dict):
                layer['composition']=[dict(element=k,fraction=v) for k,v in layer['composition'].items()];changed=True
            qualified=re.fullmatch(r'([A-Za-z0-9.]+)\s*\[\s*([A-Z][a-z]?)\s*=\s*([0-9.]+)\s*\]',str(layer.get('material','')))
            if qualified:
                component=dict(element=qualified[2],fraction=float(qualified[3]))
                if layer['composition'] and layer['composition']!=[component]:raise ValueError('材料名称中的组分与独立组分字段矛盾')
                layer.update(material=qualified[1],composition=[component]);changed=True
            interface=layer['interface_after']
            if isinstance(interface,dict):
                for key,value in dict(sheet_density_cm2=None,grading_width_nm=None,notes='').items():
                    if key not in interface:interface[key]=value;changed=True
    # Partial material rows keep their explicit numbers. Fill the remaining
    # columns from an honestly labeled seed, never discard the whole geometry.
    materials=data.get('material_parameters',[])
    if isinstance(materials,list):
        from types import SimpleNamespace
        for row in materials:
            if not isinstance(row,dict) or not isinstance(row.get('material'),str):continue
            defaults=seed_material(SimpleNamespace(material=row['material'],composition={})).model_dump(exclude={'field_evidence'})
            missing=[]
            for key,value in defaults.items():
                if key not in row:row[key]=value;missing.append(key);changed=True
            if missing:row['basis']=('本机缺项补全默认：'+', '.join(missing)+'；'+str(row['basis']))[:4000]
    if changed and isinstance(data['assumptions'],list):data['assumptions'].append('AI响应缺项已由本机补全；所有显式数值与层序保留，新增值按候选假设核对。')
    return data


def complete_generation(payload,prompt,*,source_ids=()):
    """Fill absent data only. Explicit out-of-domain values are never clipped."""
    draft=CompleteDraft.model_validate(normalize_partial(payload))
    if set(draft.source_ids)-set(source_ids):raise ValueError('蓝图来源必须为本次实际选中的资料ID')
    data=draft.model_dump(exclude={'material_parameters','simulation'})
    assumptions=list(draft.assumptions)
    assumptions.append('原始需求（供逐项核对）：'+prompt[:3000])
    assumptions.append('AI候选：所有未与原文逐项核验的数值均按建议/估算处理，用户确认后使用；不保证实验精度。')
    if data['substrate'] in ('待填','未知','不确定'):
        materials=[l['material'] for b in data['blocks'] for l in b['layers']]
        data['substrate']='GaAs (001)' if set(materials)<={'GaAs','AlGaAs'} else materials[0]+' (001)'
        assumptions.append('默认衬底：'+data['substrate']+'；未指定取向时暂用(001)，探索模型忽略衬底与应变。')
    for bi,block in enumerate(data['blocks'],1):
        for li,layer in enumerate(block['layers'],1):
            defaults={}
            for key,value in [('thickness_nm',20. if '垒' in layer['role'] else 8. if layer['material']=='GaAs' else 5.),('donors_cm3',0.),('acceptors_cm3',0.)]:
                if layer[key] is None:layer[key]=value;defaults[key]=value
            if layer['material']=='AlGaAs' and not layer['composition']:
                layer['composition']=[dict(element='Al',fraction=.3)];defaults['Al']=.3
            for c in layer['composition']:
                if c['fraction'] is None:c['fraction']=.3 if c['element']=='Al' else .5;defaults['组分'+c['element']]=c['fraction']
            if layer['interface_after'] is not None:
                for key in ('sheet_density_cm2','grading_width_nm'):
                    if layer['interface_after'][key] is None:layer['interface_after'][key]=0.;defaults['界面'+key]=0.
            else:
                defaults['界面']='无面电荷、突变界面'
            if defaults:
                label=f'块{bi}/层{li}估算默认：'+', '.join(f'{k}={v}' for k,v in defaults.items())
                assumptions.append(label)
                layer['notes']=(layer['notes']+'\n'+label).strip()[:4000]
    if data['questions']:
        assumptions.extend('待用户核对（不阻断完整候选）：'+q for q in data['questions'])
    data['questions']=[]
    # Keep bounded Blueprint text separate from the complete exploration audit.
    data['assumptions']=assumptions[:100]
    blueprint=compile_blueprint(data,source_ids=source_ids)
    bp_data=blueprint.model_dump()
    bp_data['limitations']=['AI完整候选，含估算与默认假设，尚未人工核验。',
        '通用材料使用独立的一维标量探索计算；不代表多带、应变、输运或激光模型。']
    from backend.app.catalog.service import validate_blueprint
    blueprint=validate_blueprint(bp_data)
    def valid_nsm(layer):
        if layer.material=='GaAs':return not layer.composition or layer.composition=={'Al':0.}
        return layer.material=='AlGaAs' and set(layer.composition)=={'Al'} and 0<=layer.composition['Al']<=.35
    numerical=blueprint.substrate=='GaAs (001)' and all(valid_nsm(l) for b in blueprint.blocks for l in b.layers) and not draft.material_parameters
    try:
        rows=expanded_layers(blueprint,1000)
        mats={};layers=[];supplied={m.material:m for m in draft.material_parameters}
        if len(supplied)!=len(draft.material_parameters):raise ValueError('材料参数名称重复')
        known_keys={material_key(l) for b in blueprint.blocks for l in b.layers}
        known_names={l.material for b in blueprint.blocks for l in b.layers}
        if set(supplied)-(known_keys|known_names):raise ValueError('材料参数包含结构中没有的材料')
        # NSM uses GaAs VBM=0; mixed families must instead share vacuum=0.
        mixed=bool(known_names-{'GaAs','AlGaAs'})
        for block in blueprint.blocks:
            for layer in block.layers:
                key=material_key(layer)
                value=supplied.get(key) or supplied.get(layer.material)
                if value:
                    if set(value.source_ids)-set(source_ids):raise ValueError('材料参数来源不是本次选中资料')
                    from types import SimpleNamespace
                    original=next(r for r in payload['material_parameters'] if r['material']==value.material)
                    refs=seed_material(SimpleNamespace(material=value.material,composition={})).field_evidence.copy()
                    for field in FIELD_LABELS:
                        if field in original:
                            refs[field]=FieldEvidence(kind='estimate',source='AI建议值，资料ID：'+', '.join(value.source_ids)[:460] if value.source_ids else 'AI建议值',conditions='来源内容未逐值核验')
                    value=ExplorationMaterial(**(value.model_dump() | {'material':key,'basis':('AI材料候选（来源内容未逐值核验）：'+value.basis)[:4000],'field_evidence':refs}))
                else:
                    value=seed_material(layer)
                    if mixed and layer.material in ('GaAs','AlGaAs'):
                        value=value.model_copy(update={'ec_ev':value.ec_ev-5.494,'basis':value.basis+' 混合族时减去5.494eV作粗略真空参考对齐，此偏移为估算。'})
                        value.field_evidence['ec_ev']=FieldEvidence(kind='estimate',source='NSM带边按估计的5.494eV偏移对齐',conditions='混合材料族，真空能级参考近似')
                mats[key]=value
        slots={(block.id,l.id):slot for block in blueprint.blocks if block.repeat>1 for slot,l in enumerate(block.layers,1)}
        for row in rows:
            from types import SimpleNamespace
            key=material_key(SimpleNamespace(**row));interface=row['interface_after'] or {}
            slot=slots.get((row['block_id'],row['layer_id']))
            member=PeriodMember(block=row['block_id'],cycle=row['repeat_index'],slot=slot) if slot else None
            layers.append(ExplorationLayer(period=member,material=key,thickness_nm=row['thickness_nm'],donors_cm3=row['donors_cm3'],acceptors_cm3=row['acceptors_cm3'],
                sheet_density_cm2=interface.get('sheet_density_cm2') or 0.,grading_width_nm=interface.get('grading_width_nm') or 0.,notes=row['notes']))
        settings={k:v for k,v in (draft.simulation.model_dump() if draft.simulation else {}).items() if v is not None}
        if 'dz_nm' not in settings:
            settings['dz_nm']=max(.2,sum(l.thickness_nm for l in layers)/10000)
        assumptions.append('仿真默认：未提供时300K、两端0V、6个有限域态、0.2nm或按计算域调整的网格；固定电荷未自洽。')
        exploration=ExplorationInput(name=blueprint.name,layers=layers,materials=list(mats.values()),assumptions=assumptions[:500],source_ids=draft.source_ids,**settings)
        return GenerationResult(blueprint,exploration,assumptions,numerical_compatible=numerical and exploration.temperature_k==300)
    except ValueError as e:
        return GenerationResult(blueprint,None,assumptions,'结构已保留；探索输入需要调整：'+str(e),False)


def fallback_generation(prompt,reason):
    from .device_seed import device_fallback
    from .sentence import parse_sentence,catalog_start
    device=device_fallback(prompt,reason)
    if device is not None:
        return device
    sentence=parse_sentence(prompt)
    names=[r['material'] for b in sentence.blocks for r in b['layers']]
    assumptions=['本地默认候选：'+reason[:1000]+'；根据可识别的材料、层序、周期及带单位的参数搭建。请核对未解析的约束。',
                 '原始需求：'+prompt[:3000], *sentence.assumptions]
    payload=dict(name=('本地候选：'+'/'.join(names))[:250],family='候选结构',device='一维探索',substrate=sentence.substrate or '待填',
        description='按原文可识别的结构与参数生成；缺项按已标记假设补全。',blocks=sentence.blocks,
        simulation={'temperature_k':sentence.temperature_k},questions=[],assumptions=assumptions,source_ids=[])
    catalog=catalog_start(prompt,sentence)
    if catalog:
        payload.update(catalog)
        payload['assumptions']=[a for a in assumptions if not a.startswith('未指定材料，采用GaAs阱')]
        payload['assumptions'].append('器件功能层取自内置结构库“'+catalog['name']+'”。未给定的材料系、尺寸与掺杂为演示假设，器件性能待独立验证。')
    result=complete_generation(payload,prompt)
    result.notice='已提供本地候选（未完成AI调研）：'+reason+('；'+result.notice if result.notice else '')
    return result


def compile_numerical(project,result,session_id):
    """Use the validated provider only when parameters and geometry fit its scope."""
    if not result.numerical_compatible or result.exploration is None:raise ValueError('该候选使用独立探索计算')
    from .proposals import compile_proposal
    p=result.exploration
    rows=expanded_layers(result.blueprint,81)
    operations=[dict(op='remove_interface',left_layer_id=i.left_layer_id,right_layer_id=i.right_layer_id) for i in project.interfaces]
    operations.append(dict(op='create_structure',substrate='GaAs (001)',layers=[dict(material=r['material'],al_fraction=r['composition'].get('Al',0.),
        thickness_nm=r['thickness_nm'],donors_cm3=r['donors_cm3'],acceptors_cm3=r['acceptors_cm3'],notes=r['notes'][:2000]) for r in rows]))
    charged=any(l.donors_cm3 or l.acceptors_cm3 or l.sheet_density_cm2 for l in p.layers)
    for i,l in enumerate(p.layers[:-1],1):
        if l.sheet_density_cm2 or l.grading_width_nm:
            operations.append(dict(op='set_interface',left_layer_id=f'new:{i}',right_layer_id=f'new:{i+1}',changes=dict(sheet_density_cm2=l.sheet_density_cm2,grading_width_nm=l.grading_width_nm)))
    operations.extend([dict(op='set_simulation',changes=dict(temperature_k=p.temperature_k,dz_nm=p.dz_nm,states=p.states,grid_scheme='aligned_fv')),
        dict(op='set_electrostatics',changes=dict(mode='external_potential' if charged or p.left_potential_v or p.right_potential_v or project.boundary.bias_v else 'band_edges',
            left_boundary=dict(kind='potential',value=p.left_potential_v),right_boundary=dict(kind='potential',value=p.right_potential_v)))])
    compiled=compile_proposal(project,dict(title=result.blueprint.name,summary='结构与参数已一起生成；含建议/默认值，确认后可导入运行。',operations=operations,
        questions=[],assumptions=result.assumptions[:100],sources=[dict(id=s,title='本次所选资料',location='AI引用，尚待核对') for s in result.blueprint.source_ids if s!='ai-user-request']),session_id)
    # Assumptions are part of the saved input and must survive adoption/reopen.
    compiled.candidate.assumptions=list(result.assumptions)
    if compiled.apply_allowed and len(compiled.candidate.structure.layers)==len(p.layers):
        for target,source_layer in zip(compiled.candidate.structure.layers,p.layers):
            target.period=source_layer.period
    from backend.app.fingerprints import digest
    compiled.candidate_key=digest(compiled.candidate.model_dump())
    return compiled
