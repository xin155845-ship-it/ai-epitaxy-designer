"""Local, user-defined structure snapshots. Adoption always uses proposal review."""
from copy import deepcopy
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Literal
from uuid import UUID, uuid4
from pydantic import Field, model_validator
from backend.app.runtime import user_data_dir
from backend.app.schemas import (Schema, Layer, Project, SimulationConfig,
    ElectrostaticConfig, BoundaryConditions, InterfaceParameters, now)
from .proposals import check_project
from .recipes import build_recipe


def _json(value):
    try: raw=json.dumps(value,ensure_ascii=False,allow_nan=False)
    except (ValueError,TypeError,RecursionError) as e: raise ValueError('模板必须为有限JSON数据') from e
    if len(raw.encode('utf-8'))>250_000:raise ValueError('模板超过250KB限制')
    return raw


class _Slot(Schema):
    slot_id: str
    layer: dict
    @model_validator(mode='after')
    def check(self):
        UUID(self.slot_id)
        if {'id','locked'}&self.layer.keys():raise ValueError('模板层不允许保存源ID或锁定字段')
        object.__setattr__(self,'layer',Layer.model_validate(self.layer,strict=True).model_dump(exclude={'id','locked'}))
        return self


class _Interface(Schema):
    left_position: int=Field(ge=1,le=80)
    right_position: int=Field(ge=2,le=81)
    parameters: dict


class _Record(Schema):
    version: Literal[1]=1
    id: str
    name: str=Field(min_length=1,max_length=150)
    created_at: str
    kind: Literal['user']='user'
    origin: Literal['user_defined']='user_defined'
    verification_status: Literal['用户自定义，未经实验校准']='用户自定义，未经实验校准'
    scope: Literal['whole','selected_block']
    substrate: str
    material_set_id: str
    layers: list[_Slot]=Field(min_length=1,max_length=81)
    interfaces: list[_Interface]=Field(max_length=80)
    excluded_interface_count: int=Field(ge=0,le=80)
    config: SimulationConfig
    electrostatics: ElectrostaticConfig
    boundary: BoundaryConditions
    @model_validator(mode='after')
    def check(self):
        UUID(self.id)
        if not self.name.strip():raise ValueError('模板名称不能为空')
        if len({s.slot_id for s in self.layers})!=len(self.layers):raise ValueError('模板层槽位必须唯一')
        layers=[dict(s.layer,id=s.slot_id) for s in self.layers]
        interfaces=[]
        for entry in self.interfaces:
            if entry.right_position!=entry.left_position+1 or entry.right_position>len(layers):raise ValueError('模板界面位置无效')
            if {'left_layer_id','right_layer_id'}&entry.parameters.keys():raise ValueError('模板界面不能保留原层ID')
            interfaces.append(InterfaceParameters.model_validate(dict(entry.parameters,left_layer_id=layers[entry.left_position-1]['id'],right_layer_id=layers[entry.right_position-1]['id']),strict=True))
        p=Project(structure=dict(substrate=self.substrate,layers=layers),interfaces=interfaces,
                  config=self.config,electrostatics=self.electrostatics,boundary=self.boundary,material_set_id=self.material_set_id)
        errors=[d['message'] for d in check_project(p) if d['severity']=='error']
        if errors:raise ValueError('；'.join(errors))
        return self


def _validated(record):
    _json(record)
    return _Record.model_validate(record,strict=True).model_dump()


class TemplateStore:
    def __init__(self,path=None):
        self.path=Path(path) if path is not None else user_data_dir()/'ai'/'templates.sqlite3'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS templates (id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL, record TEXT NOT NULL)')

    @contextmanager
    def _connect(self):
        db=sqlite3.connect(self.path,timeout=5)
        try:
            with db:yield db
        finally:db.close()

    def save(self,name,project,layer_ids=None):
        p=Project.model_validate(project.model_dump()); layers=p.structure.layers
        scope='whole' if layer_ids is None else 'selected_block'
        if layer_ids is not None:
            if not isinstance(layer_ids,(list,tuple)) or not layer_ids or any(not isinstance(x,str) for x in layer_ids) or len(set(layer_ids))!=len(layer_ids):raise ValueError('请选择不重复的连续层块')
            positions={l.id:i for i,l in enumerate(layers)}
            if any(x not in positions for x in layer_ids):raise ValueError('所选层不属于当前项目')
            indices=[positions[x] for x in layer_ids]
            if indices!=list(range(indices[0],indices[0]+len(indices))):raise ValueError('所选层必须按生长顺序连续')
            layers=[layers[i] for i in indices]
        selected={l.id:i for i,l in enumerate(layers,1)}; interfaces=[]; excluded=0
        for entry in p.interfaces:
            if entry.left_layer_id in selected and entry.right_layer_id in selected:
                interfaces.append(dict(left_position=selected[entry.left_layer_id],right_position=selected[entry.right_layer_id],parameters=entry.model_dump(exclude={'left_layer_id','right_layer_id'})))
            elif entry.left_layer_id in selected or entry.right_layer_id in selected:excluded+=1
        record=_validated(dict(id=str(uuid4()),name=name,created_at=now(),scope=scope,
            substrate=p.structure.substrate,material_set_id=p.material_set_id,
            layers=[dict(slot_id=str(uuid4()),layer=l.model_dump(exclude={'id','locked'})) for l in layers],
            interfaces=interfaces,excluded_interface_count=excluded,
            config=p.config.model_dump(),electrostatics=p.electrostatics.model_dump(),boundary=p.boundary.model_dump()))
        with self._connect() as db:db.execute('INSERT INTO templates VALUES (?,?,?,?)',(record['id'],record['name'],record['created_at'],_json(record)))
        return record['id']

    def list(self):
        with self._connect() as db:rows=db.execute('SELECT record FROM templates ORDER BY created_at,id').fetchall()
        return [{k:r[k] for k in ('id','name','created_at','scope','kind','verification_status')}|{'layer_count':len(r['layers'])} for (raw,) in rows for r in [_validated(json.loads(raw))]]

    def load(self,id):
        with self._connect() as db:row=db.execute('SELECT record FROM templates WHERE id=?',(id,)).fetchone()
        if row is None:raise ValueError('用户模板不存在')
        return _validated(json.loads(row[0]))

    def delete(self,id):
        with self._connect() as db:db.execute('DELETE FROM templates WHERE id=?',(id,))


def builtin_catalog():
    """Public catalog seam: future sourced structures can be offered separately."""
    return [dict(id='builtin:'+kind,kind=kind,name=name,parameters=dict(well_count=count,width_nm=8.,inner_barrier_nm=3.,outer_barrier_nm=20.,al_fraction=.3))
        for kind,name,count in [('single_well','单量子阱示例',1),('double_well','双量子阱示例',2),('multiple_well','三量子阱示例（7层，70nm）',3)]]


def template_proposal(project,record,*,include_global_settings=False):
    """Create a review payload; never apply or silently alter document boundaries."""
    if type(include_global_settings) is not bool:raise ValueError('全局设置选项必须明确')
    if isinstance(record,dict) and record.get('kind') in ('single_well','double_well','multiple_well'):
        if record not in builtin_catalog():raise ValueError('未知内置模板')
        payload=build_recipe(project,record['kind'],record['parameters'])
        payload['assumptions'].append('内置尺寸仅为假设示例，未经实验校准。')
    else:
        r=_validated(record)
        payload=dict(title='用户模板：'+r['name'],summary='按生长+z顺序建立新层；用户定义快照，未经实验校准。',
            operations=[dict(op='create_structure',substrate=r['substrate'],layers=[deepcopy(s['layer']) for s in r['layers']])],
            questions=[],assumptions=['用户自定义模板，未经实验校准；源层ID与锁定状态不继承。'],
            sources=[dict(id=r['id'],title=r['name'],location='本机用户模板库；'+r['created_at'])])
        for entry in r['interfaces']:
            payload['operations'].append(dict(op='set_interface',left_layer_id=f"new:{entry['left_position']}",right_layer_id=f"new:{entry['right_position']}",changes=deepcopy(entry['parameters'])))
        if include_global_settings:
            payload['operations'].extend([dict(op='set_simulation',changes=deepcopy(r['config'])),dict(op='set_electrostatics',changes=deepcopy(r['electrostatics']))])
        else:payload['assumptions'].append('保留当前项目仿真与静电设置；模板原设置仅作记录。')
        if r['boundary']!=project.boundary.model_dump():
            payload['questions'].append('模板原边界与当前项目不同；当前边界已保留，请在项目边界设置中核对后重新生成草案。')
        if r['scope']=='selected_block':
            payload['questions'].append('此模板仅保存所选连续层块；接触与外部相邻层需重新审查，未重新绑定外部界面电荷。')
    removals=[dict(op='remove_interface',left_layer_id=i.left_layer_id,right_layer_id=i.right_layer_id) for i in project.interfaces]
    payload['operations']=removals+payload['operations']
    return payload
