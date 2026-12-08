import csv
from .contracts import DataAsset,Column,data_hash
from backend.app.performance.contracts import ConditionSet
from backend.app.results import require_predictive_result
from backend.app.fingerprints import result_matches


def make_asset(*,name,source_kind,columns,values,conditions,provenance=(),derived_from=()):
    columns=tuple(Column.model_validate(c) for c in columns);conditions=ConditionSet.model_validate(conditions)
    values={k:tuple(float(x) if x is not None else None for x in v) for k,v in values.items()}
    digest=data_hash(columns,values,conditions,source_kind,tuple(provenance),tuple(derived_from))
    return DataAsset(id=digest,name=name,content_hash=digest,source_kind=source_kind,columns=columns,values=values,conditions=conditions,
                     provenance=tuple(provenance),derived_from=tuple(derived_from))


def asset_from_result(project,result,fields):
    require_predictive_result(result)
    if not result_matches(project,result):raise ValueError('当前结构已改变，请重新计算后导入绘图')
    allowed={'ec_ev':'eV','ev_ev':'eV','gap_ev':'eV'}
    if not fields or any(k not in allowed for k in fields):raise ValueError('Unsupported result field')
    columns=[Column(key='z_nm',unit='nm',label='z')]+[Column(key=k,unit=allowed[k]) for k in fields]
    return [make_asset(name=project.name+' · 能带',source_kind='simulation',columns=columns,values={k:result[k] for k in ['z_nm',*fields]},
                       conditions={'temperature_k':project.config.temperature_k} if hasattr(project.config,'temperature_k') else {'temperature_k':300},
                       provenance=[f'input_hash={result["input_hash"]}',result.get('model',''),result.get('energy_reference',''),
                                   'experimentally_calibrated='+str(result.get('diagnostics',{}).get('experimentally_calibrated',False))])]


def asset_from_table(path,column_map,conditions):
    from pathlib import Path
    path=Path(path)
    if path.suffix.lower()!='.csv' or path.stat().st_size>20_000_000:raise ValueError('请选择20MB以内的CSV数值表')
    columns=[Column.model_validate(dict(v,key=k)) if isinstance(v,dict) else Column(key=k,unit=v) for k,v in column_map.items()]
    values={k:[] for k in column_map}
    with path.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream)
        if not set(values).issubset(reader.fieldnames or []):raise ValueError('CSV缺少所选列')
        for row in reader:
            if len(next(iter(values.values())))>=200000:raise ValueError('数据行数超过上限')
            for key in values:
                cell=row[key].strip();values[key].append(None if not cell else float(cell))
    return make_asset(name=path.stem,source_kind='measured',columns=columns,values=values,conditions=conditions,provenance=['Imported table: '+path.name])


def asset_from_exploration(value,result,fields=('ec_ev','ev_ev')):
    """Keep provisional model provenance; never coerce it into a calibrated result."""
    from backend.app.fingerprints import digest
    if result.get('format')!='epitaxy-exploration-result-1' or result.get('input_hash')!=digest(value.model_dump(mode='json')):
        raise ValueError('当前探索结构已改变，请重新计算后导入绘图')
    units={'ec_ev':'eV','ev_ev':'eV','phi_v':'V'}
    if not fields or any(k not in units for k in fields):raise ValueError('Unsupported exploration field')
    return [make_asset(name=value.name+' · 探索能带（未校准）',source_kind='simulation',
        columns=[Column(key='z_nm',unit='nm',label='生长方向z')]+[Column(key=k,unit=units[k]) for k in fields],
        values={k:result[k] for k in ['z_nm',*fields]},conditions={'temperature_k':value.temperature_k},
        provenance=['input_hash='+result['input_hash'],'provisional scalar model; uncalibrated; fixed charge only',
                    'Ec reference: user-supplied material offsets',*result.get('warnings',[])])]
