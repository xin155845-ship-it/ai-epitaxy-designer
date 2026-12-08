"""Validate untrusted structure proposals locally before adoption."""
from copy import deepcopy
from dataclasses import dataclass, field
import json
import re
from backend.app.schemas import Project, Layer, SimulationConfig, ElectrostaticConfig, InterfaceParameters, uid
from backend.app.fingerprints import TaskContext, digest
from backend.app.materials.registry import material_capabilities

_OPS = {
    'create_structure': {'layers','substrate'}, 'set_layer': {'layer_id','changes'},
    'insert_layer': {'index','after_layer_id','layer'}, 'delete_layer': {'layer_id'},
    'move_layer': {'layer_id','to_index'}, 'repeat_block': {'layer_ids','count'},
    'set_interface': {'left_layer_id','right_layer_id','changes'},
    'remove_interface': {'left_layer_id','right_layer_id'},
    'set_simulation': {'changes'}, 'set_electrostatics': {'changes'},
}

def _closed(value, allowed, path='proposal'):
    if not isinstance(value,dict):raise ValueError(path+'必须为JSON对象')
    unknown=set(value)-set(allowed)
    if unknown:
        names=', '.join(str(k)[:80] for k in sorted(unknown)[:8])
        raise ValueError(path+'：未知或不允许的字段 '+names+'；请按结构合同重新生成')

def _index(value, size, endpoint=False):
    if type(value) is not int or not 0<=value<size+int(endpoint):
        raise ValueError('层索引超出范围')
    return value

def _new_layer(value):
    _closed(value, set(Layer.model_fields)-{'locked'})
    if value.get('id') is not None: raise ValueError('新层ID必须由本机生成')
    value={k:v for k,v in value.items() if v is not None}
    if not {'material','thickness_nm'}<=value.keys() or value.get('material')=='AlGaAs' and 'al_fraction' not in value:
        raise ValueError('新层必须明确材料、厚度与合金组分')
    return Layer.model_validate(dict(value,id=uid(),source='ai'),strict=True).model_dump()

def check_project(project):
    p=Project.model_validate(project.model_dump()); issues=[]
    def add(code,message,severity='error',object='project'):
        issues.append(dict(code=code,message=message,severity=severity,object=object))
    caps={c['material']:c for c in material_capabilities()}
    if p.material_set_id not in {c['material_set_id'] for c in caps.values()}:add('parameter_set','未知材料参数集')
    if p.config.temperature_k!=300:add('temperature','材料模型仅支持300K仿真温度')
    if p.structure.substrate!='GaAs (001)':add('substrate','材料模型仅支持GaAs (001)衬底')
    for l in p.structure.layers:
        if l.material not in caps:add('material',f'{l.material}没有已验证材料参数',object=l.id)
        if l.orientation!='001' or l.crystal_phase!='zincblende' or l.strain!='ignored':add('crystal','仅支持忽略应变的闪锌矿(001)',object=l.id)
        if (l.doping_cm3 or 0)>0 and l.doping_type=='none':add('doping','旧掺杂浓度必须明确n或p',object=l.id)
    charged=any((l.doping_cm3 or 0)>0 or l.donors_cm3 or l.acceptors_cm3 for l in p.structure.layers) or any(i.sheet_density_cm2 for i in p.interfaces)
    if p.electrostatics.mode=='band_edges' and (charged or p.boundary.bias_v):
        add('physics_mode','带边模式不计算电荷或偏压；请明确改为外电势或平衡SP模式','question')
    if p.electrostatics.mode=='external_potential' and charged:
        add('fixed_charge_mode','外电势模式计算全电离施主/受主及界面固定电荷的Poisson电势；未计算自由电子/空穴密度反馈，未自洽','warning')
    if p.electrostatics.mode=='equilibrium_sp' and p.config.heavy_holes:
        add('electron_only','平衡SP仅反馈电子占据；重空穴仅为标量近似','warning')
    return issues

def _protect(before, after):
    old=before.structure.layers; new=after.structure.layers
    for index,l in enumerate(old):
        if l.locked and (index>=len(new) or new[index].model_dump()!=l.model_dump()):
            raise ValueError('AI不能修改、删除或移动锁定层')
    locked={l.id for l in old if l.locked}
    a={(i.left_layer_id,i.right_layer_id):i.model_dump() for i in before.interfaces}
    b={(i.left_layer_id,i.right_layer_id):i.model_dump() for i in after.interfaces}
    if any(a.get(pair)!=b.get(pair) and locked.intersection(pair) for pair in a.keys()|b.keys()):
        raise ValueError('锁定层界面不能修改')

@dataclass
class CompiledProposal:
    base_session_id: str
    base_design_key: str
    candidate: Project
    differences: list[dict]
    questions: list[str]
    assumptions: list[str]
    warnings: list[str]
    title: str
    summary: str
    payload: dict
    context: TaskContext
    base_snapshot_key: str
    candidate_key: str
    _applied: bool=field(default=False,repr=False)
    @property
    def valid(self):return not self.questions
    @property
    def apply_allowed(self):return self.valid and not self._applied

def compile_proposal(project: Project, payload: dict, session_id: str)->CompiledProposal:
    project=Project.model_validate(project.model_dump())
    _closed(payload,{'title','summary','operations','questions','assumptions','sources'})
    try: encoded=json.dumps(payload,allow_nan=False,ensure_ascii=False)
    except (TypeError,ValueError) as e:raise ValueError('提案必须为有限JSON数据') from e
    if len(encoded)>300_000:raise ValueError('提案过大')
    for name in ('title','summary'):
        if not isinstance(payload.get(name),str) or len(payload[name])>8000:raise ValueError('提案标题或说明无效')
    for name in ('questions','assumptions'):
        if not isinstance(payload.get(name),list) or len(payload[name])>100 or any(not isinstance(s,str) or len(s)>4000 for s in payload[name]):raise ValueError('提案文字列表无效')
    if not isinstance(payload.get('sources'),list) or len(payload['sources'])>100 or any(not isinstance(s,dict) for s in payload['sources']):raise ValueError('来源必须为记录列表')
    ops=payload.get('operations')
    if not isinstance(ops,list) or not 1<=len(ops)<=200:raise ValueError('提案必须包含1至200项操作')
    data=project.model_dump(); differences=[]; new_aliases={}
    for op_index,op in enumerate(ops):
        op_path=f'operations[{op_index}]'
        if not isinstance(op,dict) or not isinstance(op.get('op'),str) or op['op'] not in _OPS:raise ValueError('未知操作')
        # Strict providers return a flat envelope with irrelevant fields set to null.
        _closed(op,{'op'}|set.union(*_OPS.values()),op_path)
        kind=op['op']; op={k:v for k,v in op.items() if v is not None};_closed(op,{'op'}|_OPS[kind],op_path)
        if 'changes' in op:
            _closed(op['changes'],set(Layer.model_fields)|set(SimulationConfig.model_fields)|set(ElectrostaticConfig.model_fields)|set(InterfaceParameters.model_fields),op_path+'.changes')
            op['changes']={k:v for k,v in op['changes'].items() if v is not None}
            if not op['changes']:raise ValueError('修改字段不能为空；清除掺杂通道请显式填0')
        def resolve(lid):
            if isinstance(lid,str) and lid.startswith('new:'):
                if not re.fullmatch(r'new:[1-9][0-9]*',lid) or lid not in new_aliases:
                    raise ValueError('新层别名必须为本提案已创建层的new:1、new:2等一基序号')
                return new_aliases[lid]
            return lid
        for name in ('layer_id','after_layer_id','left_layer_id','right_layer_id'):
            if name in op:op[name]=resolve(op[name])
        if isinstance(op.get('layer_ids'),list):op['layer_ids']=[resolve(lid) for lid in op['layer_ids']]
        layers=data['structure']['layers']; before=deepcopy(data)
        def find(lid):
            found=[i for i,l in enumerate(layers) if l['id']==lid]
            if len(found)!=1:raise ValueError('层ID不存在或不唯一')
            return found[0]
        if kind=='create_structure':
            if any(l['locked'] for l in layers):raise ValueError('存在锁定层，禁止整体替换')
            if data['interfaces']:raise ValueError('先显式移除现有界面再替换结构')
            if not isinstance(op.get('layers'),list) or not 1<=len(op['layers'])<=81:raise ValueError('结构层数应为1至81')
            data['structure']={'substrate':op.get('substrate',data['structure']['substrate']),'layers':[_new_layer(l) for l in op['layers']]}
            new_aliases={f'new:{index}':layer['id'] for index,layer in enumerate(data['structure']['layers'],1)}
        elif kind=='set_layer':
            i=find(op.get('layer_id')); changes=op.get('changes'); _closed(changes,set(Layer.model_fields)-{'id','locked'},op_path+'.changes')
            if layers[i]['locked']:raise ValueError('层已锁定')
            layers[i].update(changes)
        elif kind=='insert_layer':
            if ('index' in op)==('after_layer_id' in op):raise ValueError('插入位置必须唯一明确')
            i=_index(op['index'],len(layers),True) if 'index' in op else find(op['after_layer_id'])+1
            layers.insert(i,_new_layer(op.get('layer')))
        elif kind=='delete_layer':layers.pop(find(op.get('layer_id')))
        elif kind=='move_layer':
            i=find(op.get('layer_id')); j=_index(op.get('to_index'),len(layers)); layers.insert(j,layers.pop(i))
        elif kind=='repeat_block':
            ids=op.get('layer_ids'); count=op.get('count')
            if not isinstance(ids,list) or not ids or any(not isinstance(lid,str) for lid in ids) or len(set(ids))!=len(ids) or type(count) is not int or not 2<=count<=81:raise ValueError('重复块或重复总次数无效')
            indices=[find(lid) for lid in ids]
            if indices!=list(range(indices[0],indices[0]+len(ids))):raise ValueError('重复块必须按生长顺序连续')
            if any(layers[i]['locked'] for i in indices):raise ValueError('锁定层不能重复')
            if any(i['left_layer_id'] in ids or i['right_layer_id'] in ids for i in data['interfaces']):raise ValueError('带界面的重复块需显式展开并重新绑定界面')
            if len(layers)+(count-1)*len(ids)>81:raise ValueError('结构最多81层')
            block=deepcopy(layers[indices[0]:indices[-1]+1]); copied=[]
            for _ in range(count-1):
                for layer in block:copied.append(dict(layer,id=uid(),source='ai'))
            layers[indices[-1]+1:indices[-1]+1]=copied
        elif kind in ('set_interface','remove_interface'):
            pair=(op.get('left_layer_id'),op.get('right_layer_id')); find(pair[0]);find(pair[1])
            if find(pair[1])!=find(pair[0])+1:raise ValueError('界面必须绑定相邻层')
            existing=[i for i in data['interfaces'] if (i['left_layer_id'],i['right_layer_id'])==pair]
            if kind=='remove_interface':
                if not existing:raise ValueError('界面不存在')
                data['interfaces'].remove(existing[0])
            else:
                changes=op.get('changes');_closed(changes,set(InterfaceParameters.model_fields)-{'left_layer_id','right_layer_id'},op_path+'.changes')
                if existing:existing[0].update(changes)
                else:data['interfaces'].append(InterfaceParameters(left_layer_id=pair[0],right_layer_id=pair[1],**changes).model_dump())
        else:
            section='config' if kind=='set_simulation' else 'electrostatics'
            model=SimulationConfig if section=='config' else ElectrostaticConfig
            _closed(op.get('changes'),model.model_fields,op_path+'.changes');data[section].update(op['changes'])
        # Check the complete project after every operation: no temporarily orphaned charge records.
        candidate=Project.model_validate(data,strict=True);_protect(project,candidate)
        after=candidate.model_dump(); data=after
        if kind=='set_layer':
            old=next(l for l in before['structure']['layers'] if l['id']==op['layer_id'])
            new=next(l for l in after['structure']['layers'] if l['id']==op['layer_id'])
            for name in op['changes']:
                if old[name]!=new[name]:differences.append(dict(object=op['layer_id'],field=name,before=old[name],after=new[name],source='ai',operation=kind))
        else:
            section='config' if kind=='set_simulation' else 'electrostatics' if kind=='set_electrostatics' else 'interfaces' if 'interface' in kind else 'structure'
            differences.append(dict(object=section,field=section,before=before[section],after=after[section],source='ai',operation=kind))
    diagnostics=check_project(candidate)
    errors=[d['message'] for d in diagnostics if d['severity']=='error']
    if errors:raise ValueError('；'.join(errors))
    questions=list(payload['questions'])+[d['message'] for d in diagnostics if d['severity']=='question']
    context=TaskContext.create(project,session_id)
    return CompiledProposal(session_id,context.design_key,candidate,differences,questions,list(payload['assumptions']),[d['message'] for d in diagnostics if d['severity']=='warning'],payload['title'],payload['summary'],deepcopy(payload),context,digest(project.model_dump()),digest(candidate.model_dump()))

def apply_proposal(document,compiled)->None:
    if not compiled.apply_allowed:raise ValueError('提案存在待确认问题或已采用')
    p=document.project
    if not compiled.context.matches(p,document.session_id) or digest(p.model_dump())!=compiled.base_snapshot_key:raise ValueError('提案已过期，请重新生成')
    candidate=Project.model_validate(compiled.candidate.model_dump())
    if digest(candidate.model_dump())!=compiled.candidate_key:raise ValueError('提案候选已被修改，请重新校验')
    _protect(p,candidate)
    if any(d['severity'] in ('error','question') for d in check_project(candidate)):raise ValueError('提案未通过本机检查')
    candidate.revision=p.revision+1
    document.replace(candidate)
    compiled._applied=True

def proposal_schema():
    """Closed typed schema; optional operation fields are nullable for strict providers."""
    def closed(properties):return dict(type='object',properties=properties,required=list(properties),additionalProperties=False)
    def nullable(schema):return {'anyOf':[schema,{'type':'null'}]}
    # Pydantic field schemas carry bounds and enums; flatten local refs for provider portability.
    def fields(model,exclude=()):
        schema=model.model_json_schema(); defs=schema.get('$defs',{})
        def expand(v):
            if isinstance(v,list):return [expand(x) for x in v]
            if not isinstance(v,dict):return v
            if '$ref' in v:return expand(defs[v['$ref'].split('/')[-1]])
            result={k:expand(x) for k,x in v.items() if k not in ('default','title')}
            if result.get('type')=='object':result.update(additionalProperties=False,required=list(result.get('properties',{})))
            return result
        return {k:nullable(expand(v)) for k,v in schema['properties'].items() if k not in exclude}
    layer=closed(fields(Layer,{'id','locked'})); changes=closed({**fields(Layer,{'id','locked'}),**fields(SimulationConfig),**fields(ElectrostaticConfig),**fields(InterfaceParameters,{'left_layer_id','right_layer_id'})})
    props={'op':{'type':'string','enum':list(_OPS)}}
    for k in ('layer_id','after_layer_id','left_layer_id','right_layer_id','substrate'):
        props[k]=nullable({'type':'string'})
        if k!='substrate':props[k]['description']='Existing stable layer ID, or new:1 / new:2 (one-based original creation order) only after create_structure in this same proposal. Aliases resolve to locally generated stable IDs; never supply IDs for new layers.'
    for k in ('index','to_index','count'):props[k]=nullable({'type':'integer'})
    props.update(changes=nullable(changes),layer=nullable(layer),layers=nullable({'type':'array','items':layer,'maxItems':81}),layer_ids=nullable({'type':'array','items':{'type':'string','description':'Existing stable ID or new:1 / new:2 alias after create_structure in this same proposal.'},'maxItems':81}))
    texts={'type':'array','items':{'type':'string'},'maxItems':100}
    return closed(dict(title={'type':'string'},summary={'type':'string'},operations={'type':'array','items':closed(props),'minItems':1,'maxItems':200},questions=texts,assumptions=texts,sources={'type':'array','items':closed(dict(id={'type':'string'},title={'type':'string'},location={'type':'string'})),'maxItems':100}))


def task_proposal_schema(task):
    """Narrow generation contracts; compiler still accepts legacy nullable envelopes."""
    schema=proposal_schema()
    props=schema['properties']['operations']['items']['properties']
    def closed(properties):return dict(type='object',properties=properties,required=list(properties),additionalProperties=False)
    def unnullable(value):
        value=deepcopy(value)
        if 'anyOf' in value:
            choices=[v for v in value['anyOf'] if v.get('type')!='null']
            if len(choices)==1:return choices[0]
        return value
    mandatory={
        'create_structure':{'layers'},'set_layer':{'layer_id','changes'},
        'insert_layer':{'layer'},'delete_layer':{'layer_id'},'move_layer':{'layer_id','to_index'},
        'repeat_block':{'layer_ids','count'},'set_interface':{'left_layer_id','right_layer_id','changes'},
        'remove_interface':{'left_layer_id','right_layer_id'},'set_simulation':{'changes'},'set_electrostatics':{'changes'},
    }
    change_fields={'set_layer':set(Layer.model_fields)-{'id','locked'},
                   'set_interface':set(InterfaceParameters.model_fields)-{'left_layer_id','right_layer_id'},
                   'set_simulation':set(SimulationConfig.model_fields),'set_electrostatics':set(ElectrostaticConfig.model_fields)}
    alternatives=[]
    for kind,fields in _OPS.items():
        if task=='fill' and kind not in change_fields:continue
        operation={'op':dict(type='string',enum=[kind])}
        for name in sorted(fields):
            operation[name]=unnullable(props[name]) if name in mandatory[kind] else deepcopy(props[name])
        if kind in change_fields:
            all_changes=unnullable(props['changes'])['properties']
            operation['changes']=closed({k:deepcopy(v) for k,v in all_changes.items() if k in change_fields[kind]})
            operation['changes']['description']='Actual edits only. At least one relevant value must be non-null. To explicitly clear charge or grading, use numeric 0, never null.'
        if kind in {'create_structure','insert_layer'}:
            layer=operation['layers']['items'] if kind=='create_structure' else operation['layer']
            for name in ('material','thickness_nm'):layer['properties'][name]=unnullable(layer['properties'][name])
            if kind=='create_structure':operation['layers']['minItems']=1
        if kind=='repeat_block':operation['count'].update(minimum=2,maximum=81)
        alternatives.append(closed(operation))
    schema['properties']['operations']['items']={'anyOf':alternatives}
    return schema
