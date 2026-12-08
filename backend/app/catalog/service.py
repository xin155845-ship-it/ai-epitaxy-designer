"""Persistence, bounded interchange, and conservative solver conversion."""
from __future__ import annotations
from contextlib import contextmanager
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
import sqlite3
from backend.app.runtime import resource_root, user_data_dir
from .models import Blueprint, Catalog, Entry

MAX_JSON_BYTES = 2_000_000
MAX_CATALOG_BYTES = 10_000_000


def _read_json(value, limit=MAX_JSON_BYTES):
    if not isinstance(value, (bytes, str)):
        raise ValueError('请输入JSON文本或UTF-8字节')
    if len(value) > limit or isinstance(value, str) and len(value.encode('utf-8')) > limit:
        raise ValueError('JSON文件过大')
    def pairs(items):
        result={}
        for key,val in items:
            if key in result:
                raise ValueError('JSON包含重复字段')
            result[key]=val
        return result
    def invalid(value):
        raise ValueError('JSON不能包含NaN或无穷大')
    try:
        return json.loads(value, object_pairs_hook=pairs, parse_constant=invalid)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('JSON编码或嵌套深度无效') from exc


def load_catalog(path=None):
    path=Path(path) if path is not None else resource_root()/'data'/'structures'/'catalog.json'
    if path.stat().st_size>MAX_CATALOG_BYTES:
        raise ValueError('目录文件过大')
    return Catalog.model_validate(_read_json(path.read_bytes(), MAX_CATALOG_BYTES))


def instantiate(entry):
    if isinstance(entry, Entry):
        entry=entry.model_dump(exclude={'blueprint_id', 'created_at'})
    record=Entry.model_validate(deepcopy(entry))
    return Blueprint.model_validate(record.model_dump())


def validate_blueprint(value):
    if isinstance(value, Blueprint):
        value=value.model_dump()
    return Blueprint.model_validate(deepcopy(value))


def expanded_layers(blueprint, limit=5000):
    b=validate_blueprint(blueprint)
    if type(limit) is not int or not 1<=limit<=5000:
        raise ValueError('展开上限必须为1至5000层')
    total=sum(block.repeat*len(block.layers) for block in b.blocks)
    if total>limit:
        raise ValueError(f'展开共{total}层，超过{limit}层上限（最大5000）')
    return [dict(layer.model_dump(exclude={'id'}), block_id=block.id,
                 repeat_index=repeat_index, layer_id=layer.id)
            for block in b.blocks for repeat_index in range(1, block.repeat+1) for layer in block.layers]


def export_json(blueprint):
    b=validate_blueprint(blueprint)
    raw=json.dumps(b.model_dump(),ensure_ascii=False,allow_nan=False,indent=2).encode('utf-8')
    if len(raw)>MAX_JSON_BYTES:
        raise ValueError('JSON文件过大')
    return raw


def import_json(value):
    return validate_blueprint(_read_json(value))


def export_csv(blueprint):
    rows=expanded_layers(blueprint)
    output=io.StringIO(newline='')
    columns=['block_id','repeat_index','layer_id','role','material','thickness_nm','composition','donors_cm3','acceptors_cm3','interface_after','notes']
    writer=csv.DictWriter(output,fieldnames=columns); writer.writeheader()
    for row in rows:
        for field in ('composition','interface_after'):
            row[field]='' if row[field] is None else json.dumps(row[field],ensure_ascii=False,allow_nan=False)
        # Quoted cells are still executable in spreadsheet applications. Prefix only
        # textual display fields; machine interchange remains lossless in JSON.
        for field in ('block_id','layer_id','role','material','notes'):
            if row[field].lstrip().startswith(('=','+','-','@')):
                row[field]="'"+row[field]
        writer.writerow(row)
    return output.getvalue().encode('utf-8-sig')


class CatalogStore:
    def __init__(self, path=None):
        self.path=Path(path) if path is not None else user_data_dir()/'catalog'/'blueprints.sqlite3'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS blueprints (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, record TEXT NOT NULL)')

    @contextmanager
    def _connect(self):
        db=sqlite3.connect(self.path,timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, blueprint):
        b=validate_blueprint(blueprint); record=export_json(b).decode('utf-8')
        with self._connect() as db:
            db.execute('INSERT INTO blueprints VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET created_at=excluded.created_at, record=excluded.record', (b.blueprint_id,b.created_at,record))
        return b.blueprint_id

    def list(self):
        with self._connect() as db:
            rows=db.execute('SELECT record FROM blueprints ORDER BY created_at,id').fetchall()
        return [import_json(row[0]) for row in rows]

    def load(self, id):
        with self._connect() as db:
            row=db.execute('SELECT record FROM blueprints WHERE id=?',(id,)).fetchone()
        if row is None:
            raise ValueError('保存的结构蓝图不存在')
        return import_json(row[0])

    def delete(self, id):
        with self._connect() as db:
            db.execute('DELETE FROM blueprints WHERE id=?',(id,))


def conversion_issues(blueprint):
    b=validate_blueprint(blueprint); issues=[]
    if b.model_scope!='quantum_demo':
        issues.append('此条目仅为结构蓝图，器件物理不在当前一维量子演示模型内')
    if b.substrate!='GaAs (001)':
        issues.append('当前模型仅支持GaAs (001)衬底')
    count=sum(block.repeat*len(block.layers) for block in b.blocks)
    if count>81:
        issues.append('当前求解模型最多81层；重复块仍保留在蓝图中')
    for block in b.blocks:
        for layer in block.layers:
            prefix=f'{block.label}/{layer.id}：'
            if len(layer.notes)>2000 or layer.interface_after and len(layer.interface_after.notes)>2000:
                issues.append(prefix+'当前项目层与界面备注上限为2000字符；蓝图原备注仍保留')
            if layer.material not in ('GaAs','AlGaAs'):
                issues.append(prefix+'材料尚无当前已验证参数')
            valid_composition=(not layer.composition or layer.composition=={'Al':0.}) if layer.material=='GaAs' else (set(layer.composition)=={'Al'} and layer.composition['Al'] is not None and 0<=layer.composition['Al']<=.35)
            if not valid_composition:
                issues.append(prefix+'须明确GaAs组分为空或Al=0，AlGaAs仅含Al分数且不超过0.35')
            if layer.thickness_nm is None or not .2<=layer.thickness_nm<=200:
                issues.append(prefix+'层厚须明确且为0.2至200nm')
            if layer.donors_cm3 is None or layer.acceptors_cm3 is None:
                issues.append(prefix+'施主与受主浓度待填，未知不等同于0')
            elif layer.donors_cm3!=0 or layer.acceptors_cm3!=0:
                issues.append(prefix+'此量子演示仅接受显式零掺杂；非零电荷需独立静电模型审查')
            interface=layer.interface_after
            if interface:
                if interface.sheet_density_cm2 is None or interface.grading_width_nm is None:
                    issues.append(prefix+'界面电荷及渐变宽度均须明确')
                elif interface.sheet_density_cm2!=0:
                    issues.append(prefix+'量子演示不忽略非零界面电荷，须独立静电模型审查')
    last=b.blocks[-1].layers[-1]
    if last.interface_after is not None:
        issues.append('末层之后没有相邻层，不能绑定外界面参数')
    if count<=81:
        layers=expanded_layers(b,81)
        for left,right in zip(layers,layers[1:]):
            interface=left['interface_after']
            if interface and interface['grading_width_nm'] is not None:
                width=interface['grading_width_nm']
                if left['thickness_nm'] is not None and right['thickness_nm'] is not None and width>min(left['thickness_nm'],right['thickness_nm']):
                    issues.append('界面渐变宽度不能超过相邻层厚度')
        if all(l['thickness_nm'] is not None for l in layers):
            import math
            if sum(l['thickness_nm'] for l in layers)>500:
                issues.append('当前求解计算域上限为500nm')
            if sum(math.ceil(l['thickness_nm']/.2) for l in layers)>12001:
                issues.append('展开结构超出当前12001网格点数上限')
    return list(dict.fromkeys(issues))


def compile_supported(project, blueprint, session_id):
    from backend.app.ai.proposals import compile_proposal
    b=validate_blueprint(blueprint); issues=conversion_issues(b)
    if issues:
        raise ValueError('；'.join(issues))
    layers=expanded_layers(b,81)
    operations=[dict(op='remove_interface',left_layer_id=i.left_layer_id,right_layer_id=i.right_layer_id) for i in project.interfaces]
    new_layers=[dict(material=l['material'],al_fraction=l['composition'].get('Al',0.),thickness_nm=l['thickness_nm'],donors_cm3=l['donors_cm3'],acceptors_cm3=l['acceptors_cm3'],notes=l['notes']) for l in layers]
    operations.append(dict(op='create_structure',substrate=b.substrate,layers=new_layers))
    for index,layer in enumerate(layers[:-1],1):
        interface=layer['interface_after']
        if interface is not None:
            operations.append(dict(op='set_interface',left_layer_id=f'new:{index}',right_layer_id=f'new:{index+1}',changes=interface|{'source':'catalog:'+b.id}))
    operations.extend([dict(op='set_simulation',changes=dict(temperature_k=300.,dz_nm=.2,grid_scheme='aligned_fv')),dict(op='set_electrostatics',changes=dict(mode='band_edges'))])
    questions=[]
    if project.electrostatics.mode!='band_edges':
        questions.append('此量子演示采用带边模式；将替换当前静电模式，请审查后在项目设置中确认再生成草案。')
    if project.boundary.bias_v or project.boundary.ignore_doping or any(x.kind!='potential' or x.value!=0 for x in (project.electrostatics.left_boundary,project.electrostatics.right_boundary)):
        questions.append('当前边界与零偏压、两端零电势演示假设不同；边界已保留，请先核对设置再生成草案。')
    if any(i.sheet_density_cm2!=0 for i in project.interfaces):
        questions.append('当前项目存在非零界面电荷，替换将显式移除；请先在项目中审查并处理电荷后再生成草案。')
    if any(l.donors_cm3 or l.acceptors_cm3 or l.doping_cm3 for l in project.structure.layers):
        questions.append('当前项目存在非零体掺杂电荷，替换将移除；请先审查并处理原掺杂后再生成草案。')
    payload=dict(title='结构库：'+b.name,summary='按+z顺序生成可审查草案；仅为一维带边量子演示，不预测器件性能。',operations=operations,questions=questions,assumptions=b.assumptions+b.limitations+['采用300K、0.2nm对齐网格、显式零掺杂带边模式；示例尺寸未经实验校准。'],sources=[dict(id=s,title='结构架构来源：'+s) for s in b.source_ids])
    compiled=compile_proposal(project,payload,session_id)
    # Reuse the released provider's exact sampling checks: overlapping alloy
    # grading can overshoot its domain even when every endpoint is legal.
    from backend.app.physics.grid import build_grid
    from backend.app.materials.registry import sample_material_profile
    sample_material_profile(compiled.candidate,build_grid(compiled.candidate,.2,'aligned_fv'))
    return compiled
