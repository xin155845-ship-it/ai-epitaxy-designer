"""Local comparison of a fixed single-band model with independent reference cases."""
import csv
import io
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from backend.app.design.search import Cancelled
from backend.app.physics.core import simulate
from backend.app.results import require_predictive_result
from backend.app.schemas import Project
from backend.app.fingerprints import physics_key

COLUMNS=('sample_id','group_id','split','source_kind','source','temperature_K','layer_index','thickness_nm','observable','value','unit')
KINDS={'measured':'实测','reference':'参考','synthetic':'合成演示'}
OBS={'transition':'跃迁能量对照','spectral_peak':'谱峰对照'}
MAX_ROWS=200
HC_EV_NM=1239.841984


def template_csv(layer=2,width=8.):
    stream=io.StringIO(newline='')
    writer=csv.writer(stream)
    writer.writerow(COLUMNS)
    for i,(split,offset,energy) in enumerate((('train',0,1.52),('holdout',1,1.50),('holdout',2,1.49)),1):
        writer.writerow([f'DEMO-{i}',f'SYNTH-{i}',split,'synthetic','合成示例，仅供演练',300,layer,max(.2,min(200.,width+offset)),'transition',energy,'eV'])
    return stream.getvalue()


def _positive(value,label):
    value=float(value)
    if not math.isfinite(value) or value<=0:raise ValueError(label+'须为正的有限数')
    return value


def parse_cases(text):
    if len(text)>1_000_000:raise ValueError('CSV超过1MB上限')
    reader=csv.DictReader(io.StringIO(text.lstrip('\ufeff'),newline=''))
    if not reader.fieldnames or len(reader.fieldnames)!=len(COLUMNS) or set(reader.fieldnames)!=set(COLUMNS):
        raise ValueError('表头与模板不符。请先导出CSV模板。')
    cases=[];splits={};used=set();sample_groups={}
    for line,row in enumerate(reader,2):
        if len(cases)>=MAX_ROWS:raise ValueError(f'最多{MAX_ROWS}条记录')
        try:
            if None in row:raise ValueError('列数与表头不符')
            if any(not v or not v.strip() or len(v)>500 for v in row.values()):raise ValueError('字段缺少或超长')
            case={k:v.strip() for k,v in row.items()}
            if case['split'] not in ('train','holdout'):raise ValueError('split应为train或holdout')
            if case['source_kind'] not in KINDS or case['observable'] not in OBS:raise ValueError('来源类型或观测类型未知')
            for field in ('sample_id','group_id'):
                identifier=(field,case[field].casefold())
                if splits.setdefault(identifier,case['split'])!=case['split']:raise ValueError(f'{field}跨训练与留出分组，独立性冲突')
            group=case['group_id'].casefold()
            if sample_groups.setdefault(case['sample_id'].casefold(),group)!=group:
                raise ValueError('同一样品须归入同一个独立分组')
            case['layer_index']=int(case['layer_index'])
            if case['layer_index']<1:raise ValueError('层号从1开始')
            for field in ('temperature_K','thickness_nm','value'):
                case[field]=_positive(case[field],field)
            number=case['value'];unit=case['unit']
            if unit=='eV':energy=number
            elif unit=='meV':energy=number/1000.
            elif unit=='nm':energy=HC_EV_NM/number
            else:raise ValueError('单位须为eV、meV或nm（真空波长）')
            case['reference_ev']=_positive(energy,'参考能量')
            if not math.isfinite(energy*1000):
                raise ValueError('参考能量超出可表示的meV范围')
            identity=(case['sample_id'].casefold(),case['group_id'].casefold(),case['temperature_K'],
                      case['layer_index'],case['thickness_nm'],case['observable'])
            if identity in used:raise ValueError('同一样品与工况重复')
            used.add(identity)
        except (ValueError,TypeError,OverflowError) as error:
            raise ValueError(f'第{line}行：{error}') from None
        cases.append(case)
    if not any(row['split']=='holdout' for row in cases):raise ValueError('至少提供一条独立留出记录')
    return cases


def evaluate(project,text,*,progress=None,cancel=None):
    cases=parse_cases(text)
    project=Project.model_validate(project.model_dump())
    source=project.model_dump(mode='json')
    data={'format':'epitaxy-independent-comparison-1','model_snapshot':{k:source[k] for k in (
        'id','revision','name','schema_version','structure','material_set_id','config','boundary','electrostatics','interfaces')},
        'base_hash':physics_key(project),'rows':[],'summary':[],
        'definition':'预测量为单带电子与重空穴基态能差。谱峰另受激子、温度和展宽等机制影响。残差=预测减参考。训练标记行仅留档，此次使用固定模型。'}
    buckets={}
    for index,row in enumerate(cases,1):
        if cancel and cancel():raise Cancelled()
        entry=row.copy()
        if row['split']=='train':entry['status']='training_record'
        else:
            try:
                if row['temperature_K']!=project.config.temperature_k or project.config.temperature_k!=300:
                    raise ValueError('当前材料参数集只支持300K，参考温度须匹配')
                pos=row['layer_index']-1
                if pos>=len(project.structure.layers):raise ValueError('层号超出源结构')
                if project.structure.layers[pos].locked and project.structure.layers[pos].thickness_nm!=row['thickness_nm']:
                    raise ValueError('参考工况要求修改锁定层')
                point=project.model_copy(deep=True)
                point.structure.layers[pos].thickness_nm=row['thickness_nm']
                raw=require_predictive_result(simulate(point,cancel=cancel))
                diag=raw.get('diagnostics') or {}
                if not (diag.get('numerically_converged') and diag.get('model_applicable')):raise ValueError('数值或模型适用性检查未通过')
                transition=raw.get('transition') or {}
                energy=_positive(transition.get('energy_ev'),'已有基态跃迁能量') if transition else None
                if energy is None:raise ValueError('当前模式没有可比的电子－重空穴基态跃迁')
                residual=(energy-row['reference_ev'])*1000
                entry.update(status='compared',predicted_ev=energy,residual_mev=residual,
                             input_hash=raw['input_hash'],solver_version=raw['solver_version'],material_version=raw['material_version'])
                key=(row['source_kind'],row['observable'])
                buckets.setdefault(key,[]).append(entry)
            except (ValueError,TypeError,ArithmeticError) as error:
                entry.update(status='unavailable',reason=str(error))
        data['rows'].append(entry)
        if progress:progress(index,len(cases))
    for (kind,observable),rows in sorted(buckets.items()):
        values=[r['residual_mev'] for r in rows]
        data['summary'].append(dict(source_kind=kind,observable=observable,count=len(rows),
            independent_groups=len({r['group_id'].casefold() for r in rows}),
            bias_mev=sum(v/len(values) for v in values),mae_mev=sum(abs(v)/len(values) for v in values),
            rmse_mev=math.hypot(*(v/math.sqrt(len(values)) for v in values))))
    return data


def export_report(path,report):
    dest=Path(path)
    if dest.suffix.lower()=='.csv':
        stream=io.StringIO(newline='')
        columns=[*COLUMNS,'reference_ev','predicted_ev','residual_mev','status','reason','input_hash','solver_version','material_version']
        writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore');writer.writeheader()
        for row in report['rows']:
            safe={k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in row.items()}
            writer.writerow(safe)
        content=stream.getvalue().encode('utf-8-sig')
    else:content=json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2).encode('utf-8')
    with NamedTemporaryFile(dir=dest.parent,delete=False) as f:
        partial=Path(f.name)
    try:
        partial.write_bytes(content);os.replace(partial,dest)
    finally:partial.unlink(missing_ok=True)
