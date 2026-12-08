"""Numeric comparisons and publication assets from the sweep's saved source."""
import numpy as np
from backend.app.band_data import band_curve
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column
from .band_sweep import PARAMETER_CATALOG
from .sweep_export import frame_metrics


def aligned_bands(frame, anchor):
    if frame['status'] != 'succeeded':
        raise ValueError('所选帧未有效收敛，无法比较或送入论文图')
    result = frame['result']
    z, ec = band_curve(result, 'ec_ev')
    _, ev = band_curve(result, 'ev_ev')
    edges = result.get('interfaces_nm') or result.get('domain_nm') or [z[0], z[-1]]
    origin = {'left': edges[0], 'center': (edges[0] + edges[-1])/2, 'right': edges[-1]}[anchor]
    return np.asarray(z)-origin, np.asarray(ec), np.asarray(ev)


def compare_bands(frame, baseline, anchor='left'):
    if frame['result'] and baseline['result']:
        if frame['result'].get('energy_reference') != baseline['result'].get('energy_reference'):
            raise ValueError('两个能量参考不同，请先统一参考零点')
    a, b = aligned_bands(frame, anchor), aligned_bands(baseline, anchor)
    lo, hi = max(a[0][0], b[0][0]), min(a[0][-1], b[0][-1])
    if lo >= hi:
        raise ValueError('对齐后的两帧没有公共坐标区间')
    knots = np.union1d(a[0], b[0])
    knots = knots[(knots >= lo) & (knots <= hi)]
    # Keep both one-sided samples at step boundaries, avoiding ramps across
    # abrupt heterointerfaces on nonmatching meshes.
    steps = np.union1d(a[0][1:][np.diff(a[0]) == 0], b[0][1:][np.diff(b[0]) == 0])
    z = np.repeat(knots, 1 + np.isin(knots, steps).astype(int))
    def interpolate(x, y):
        out = np.interp(z, x, y)
        duplicate = np.flatnonzero(np.diff(z) == 0)
        first = np.searchsorted(x, z[duplicate])
        exact = (first < len(x)) & (x[np.minimum(first, len(x)-1)] == z[duplicate])
        out[duplicate[exact]] = y[first[exact]]
        return out
    return z, *(interpolate(a[0], a[i])-interpolate(b[0], b[i]) for i in [1,2])


def publication_asset(bundle, index, kind='frame', baseline=None, anchor='left'):
    frames = bundle['frames']
    frame = frames[index]
    parameter = bundle['options']['parameter']
    meta = PARAMETER_CATALOG[parameter]
    unit = {'cm⁻³':'cm^-3','cm⁻²':'cm^-2','':'1'}.get(meta['unit'], meta['unit'])
    provenance = ['扫描源结构='+bundle['source_hash'], '模型='+bundle['kind'],
                  '扫描参数='+parameter, '未经实验校准']
    if kind == 'trend':
        values = {'parameter':[f['value'] for f in frames],
                  'e1_ev':[frame_metrics(f)[0] if f['status']=='succeeded' else None for f in frames]}
        if not any(v is not None for v in values['e1_ev']):
            raise ValueError('当前扫描没有有效电子基态')
        columns = [Column(key='parameter',unit=unit,label=meta['label']),Column(key='e1_ev',unit='eV',label='电子基态')]
        title = meta['label']+'扫描 · 电子基态'
        from backend.app.fingerprints import digest
        provenance.append('扫描设置='+digest(bundle['options']))
        provenance.append('逐点输入与状态='+digest([(f.get('input_hash'),f['status']) for f in frames]))
    else:
        provenance += [f'选中帧={index+1}', 'input_hash='+str(frame['input_hash']), '空间对齐='+anchor]
        result = frame.get('result') or {}
        provenance.append('能量参考='+str(result.get('energy_reference') or '同一扫描源中的材料带边参考'))
        if kind == 'difference':
            if baseline is None:raise ValueError('请先锁定基准帧')
            z, ec, ev = compare_bands(frame,frames[baseline],anchor)
            provenance += [f'基准帧={baseline+1}', '基准input_hash='+str(frames[baseline]['input_hash'])]
            title,fields = f'第{index+1}帧减第{baseline+1}帧', ['dEc','dEv']
        else:
            z, ec, ev = aligned_bands(frame, anchor)
            title,fields = f'第{index+1}帧 · {meta["label"]}={frame["value"]:.5g}{meta["unit"]}', ['Ec','Ev']
        columns = [Column(key='z_nm',unit='nm',label='生长方向')]+[Column(key=k,unit='eV') for k in fields]
        values = dict(zip(['z_nm',*fields],[z,ec,ev]))
    return make_asset(name=title,source_kind='derived' if kind!='frame' else 'simulation',
                      columns=columns,values=values,conditions={},provenance=provenance)
