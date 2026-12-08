"""Snapshot-preserving parameter sweeps with real, independently solved frames."""
from __future__ import annotations

from copy import deepcopy
import json
import math
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from backend.app.schemas import Schema, Project, InterfaceParameters
from backend.app.physics.core import simulate
from backend.app.physics.exploration import ExplorationInput, ExplorationMaterial, run_exploration
from backend.app.design.search import Cancelled
from backend.app.fingerprints import digest, physics_key
from backend.app.results import is_predictive_result


# Bound Python float/list retention as well as the serialized export size. The
# estimate is deliberately conservative; no wavefunction arrays are downsampled.
MAX_SWEEP_SCALARS = 4_000_000
MAX_SWEEP_BYTES = 128 * 1024 * 1024


def _parameter(label, unit, scope, start, stop, low, high, kinds=('project', 'exploration')):
    return dict(label=label, unit=unit, scope=scope, default_start=start, default_stop=stop,
                min=low, max=high, kinds=list(kinds))


PARAMETER_CATALOG = {
    'al_fraction': _parameter('Al组分', '', 'layer', 0., .35, 0., .35, ('project',)),
    'composition_fraction': _parameter('端点材料混合分数', '', 'layer', 0., 1., 0., 1., ('exploration',)),
    'thickness_nm': _parameter('层厚', 'nm', 'layer', 4., 16., .02, 10000.),
    'donors_cm3': _parameter('施主浓度', 'cm⁻³', 'layer', 0., 1e17, 0., 1e23),
    'acceptors_cm3': _parameter('受主浓度', 'cm⁻³', 'layer', 0., 1e17, 0., 1e23),
    'sheet_density_cm2': _parameter('界面面电荷（有符号）', 'cm⁻²', 'interface', 0., 1e11, -1e16, 1e16),
    'grading_width_nm': _parameter('界面渐变宽度', 'nm', 'interface', 0., 2., 0., 10000.),
    'left_potential_v': _parameter('左端电势', 'V', 'boundary', 0., .1, -10., 10.),
    'right_potential_v': _parameter('右端电势', 'V', 'boundary', 0., .1, -10., 10.),
}
CHARGE_PARAMETERS = {'donors_cm3', 'acceptors_cm3', 'sheet_density_cm2',
                     'left_potential_v', 'right_potential_v'}
MIX_FIELDS = ('ec_ev', 'gap_ev', 'electron_mass', 'hole_mass', 'dielectric')
MIX_ASSUMPTION = '扫描组分为两个显式端点材料参数的线性混合候选模型；不含合金弯曲、应变或极化修正，未经材料适用性验证。'


class SweepOptions(Schema):
    parameter: Literal['al_fraction', 'composition_fraction', 'thickness_nm', 'donors_cm3',
                       'acceptors_cm3', 'sheet_density_cm2', 'grading_width_nm',
                       'left_potential_v', 'right_potential_v']
    layer_indices: list[int] = Field(default_factory=list, max_length=1000)
    start: float
    stop: float
    points: int = Field(default=21, ge=2, le=101)
    spacing: Literal['linear', 'log'] = 'linear'
    electrostatic_mode: Literal['keep', 'external_potential', 'equilibrium_sp'] = 'keep'
    composition_start: ExplorationMaterial | None = None
    composition_stop: ExplorationMaterial | None = None

    @model_validator(mode='after')
    def valid_sampling(self):
        if self.start == self.stop:
            raise ValueError('扫描起点和终点不能相同')
        if self.spacing == 'log' and min(self.start, self.stop) <= 0:
            raise ValueError('对数扫描的起点与终点必须大于0')
        if any(i < 0 for i in self.layer_indices) or len(set(self.layer_indices)) != len(self.layer_indices):
            raise ValueError('扫描层索引必须非负且不重复')
        if self.parameter == 'composition_fraction':
            if self.composition_start is None or self.composition_stop is None:
                raise ValueError('通用材料组分扫描必须提供两个显式端点材料参数')
            if not any(getattr(self.composition_start, k) != getattr(self.composition_stop, k) for k in MIX_FIELDS):
                raise ValueError('两个端点材料物理参数相同，不能形成有效组分扫描')
        return self


def _preflight(kind, source, options):
    metadata = PARAMETER_CATALOG[options.parameter]
    if kind not in metadata['kinds']:
        raise ValueError('当前结构类型不支持该扫描参数')
    layers = source.structure.layers if kind == 'project' else source.layers
    selected = options.layer_indices
    if metadata['scope'] != 'boundary' and not selected:
        raise ValueError('请选择至少一层进行扫描')
    if any(i >= len(layers) for i in selected):
        raise ValueError('扫描层索引超出当前结构')
    if metadata['scope'] != 'boundary':
        affected = set(selected)
        if metadata['scope'] == 'interface':
            if any(i + 1 >= len(layers) for i in selected):
                raise ValueError('末层之后没有内部界面；请选择左层到下一层的界面')
            affected.update(i + 1 for i in selected)
        if any(layers[i].locked for i in affected):
            raise ValueError('扫描涉及锁定层，请先明确解锁')
    if kind == 'project':
        mode = source.electrostatics.mode if options.electrostatic_mode == 'keep' else options.electrostatic_mode
        if options.parameter in CHARGE_PARAMETERS and mode == 'band_edges':
            raise ValueError('电荷和边界电势扫描必须显式选择电势或平衡自洽模式；带阶模式不求解电势')
        if options.parameter == 'al_fraction' and any(layers[i].material not in ('GaAs', 'AlGaAs') for i in selected):
            raise ValueError('普通组分扫描仅支持GaAs/AlGaAs材料关系')
    elif options.electrostatic_mode == 'equilibrium_sp':
        raise ValueError('探索计算仅支持固定电荷电势，不支持平衡自洽')
    total = sum(l.thickness_nm for l in layers)
    if options.parameter == 'thickness_nm':
        total += sum(max(layers[i].thickness_nm, options.start, options.stop) - layers[i].thickness_nm for i in selected)
    config = source.config if kind == 'project' else source
    nodes = min(12001, math.ceil(max(0., total) / config.dz_nm) + len(layers) + 1)
    scalars_per_node = 32 + 4 * config.states if kind == 'project' else 12 + 2 * config.states
    if nodes * scalars_per_node * options.points > MAX_SWEEP_SCALARS:
        raise ValueError('扫描完整波函数预计超过内存预算，请减少步数、能级数或增大网格间距')


def _prepare_point(kind, snapshot, options, value):
    """Modify plain data first, so even schema-invalid points retain their input."""
    raw = deepcopy(snapshot)
    layers = raw['structure']['layers'] if kind == 'project' else raw['layers']
    parameter = options.parameter
    if kind == 'project':
        if options.electrostatic_mode != 'keep':
            raw['electrostatics']['mode'] = options.electrostatic_mode
        mode = raw['electrostatics']['mode']
        if mode != 'band_edges':
            raw['config']['grid_scheme'] = 'aligned_fv'
            raw['boundary']['ignore_doping'] = False
        if mode == 'equilibrium_sp':
            raw['config']['heavy_holes'] = False
        if parameter == 'grading_width_nm':
            raw['config']['grid_scheme'] = 'aligned_fv'
    scope = PARAMETER_CATALOG[parameter]['scope']
    if scope == 'boundary':
        if kind == 'project':
            side = 'left_boundary' if parameter == 'left_potential_v' else 'right_boundary'
            raw['electrostatics'][side] = dict(kind='potential', value=value)
        else:
            raw[parameter] = value
        return raw
    for index in options.layer_indices:
        layer = layers[index]
        if scope == 'interface' and kind == 'project':
            pair = (layer['id'], layers[index + 1]['id'])
            interface = next((i for i in raw['interfaces'] if (i['left_layer_id'], i['right_layer_id']) == pair), None)
            if interface is None:
                interface = InterfaceParameters(left_layer_id=pair[0], right_layer_id=pair[1]).model_dump(mode='json')
                raw['interfaces'].append(interface)
            interface[parameter] = value
        elif parameter == 'composition_fraction':
            a, b = options.composition_start, options.composition_stop
            names = {m['material'] for m in raw['materials']}
            name = f'sweep-mix-layer-{index + 1}'
            while name in names:
                name += '_'
            material = dict(material=name, **{key: (1-value)*getattr(a,key)+value*getattr(b,key) for key in MIX_FIELDS},
                basis=f'{MIX_ASSUMPTION} 端点：{a.material} / {b.material}；混合分数={value:.12g}',
                source_ids=list(dict.fromkeys(a.source_ids+b.source_ids)))
            # Preserve pre-0.13 composition archive snapshots with unannotated endpoints.
            if a.field_evidence or b.field_evidence:
                material['field_evidence']={field:{'kind':'estimate','source':f'扫描端点 {a.material}、{b.material} 线性混合',
                    'conditions':'未包含合金弯曲、应变或极化'} for field in MIX_FIELDS}
            raw['materials'].append(material)
            layer['material'] = name
        else:
            if kind == 'project' and parameter == 'al_fraction':
                layer['material'] = 'AlGaAs'
            if kind == 'project' and parameter in ('donors_cm3', 'acceptors_cm3'):
                old = layer.get('doping_cm3') or 0.
                if old:
                    channel = {'n': 'donors_cm3', 'p': 'acceptors_cm3'}.get(layer['doping_type'])
                    if channel:
                        layer[channel] = old
                layer['doping_cm3'] = None
                layer['doping_type'] = 'none'
            layer[parameter] = value
    if parameter == 'composition_fraction':
        raw['assumptions'].append(MIX_ASSUMPTION)
    return raw


def axis_values(options):
    sampler = np.geomspace if options.spacing == 'log' else np.linspace
    return [float(x) for x in sampler(options.start, options.stop, options.points)]


def solve_point(kind, snapshot, coordinates, index, cancel=None):
    model = Project if kind == 'project' else ExplorationInput
    raw = snapshot
    for axis, coordinate in coordinates:
        raw = _prepare_point(kind, raw, axis, coordinate)
    number = coordinates[0][1]
    frame = dict(index=index, value=float(number), status='failed', input_snapshot=raw,
                 input_hash=None, result=None, error=None)
    try:
        if any(axis.parameter == 'composition_fraction' and not 0 <= v <= 1 for axis,v in coordinates):
            raise ValueError('端点材料混合分数必须在0–1之间')
        point = model.model_validate(raw)
        frame['input_snapshot'] = point.model_dump(mode='json')
        frame['input_hash'] = physics_key(point) if kind == 'project' else digest(frame['input_snapshot'])
        result = simulate(point, cancel=cancel) if kind == 'project' else run_exploration(point, cancel=cancel)
        json.dumps(result, allow_nan=False)
        frame['result'] = result
        frame['status'] = 'succeeded' if kind == 'exploration' or is_predictive_result(result) else 'invalid'
        if frame['status'] == 'invalid':
            frame['error'] = '自洽未收敛或占据态不完整；本帧仅为诊断结果'
    except (ValueError, ArithmeticError, RuntimeError) as error:
        frame['error'] = str(error)
    return frame


def run_band_sweep(kind, value, options, progress=None, cancel=None, on_frame=None, *, resume=None):
    """Return full immutable-by-copy frames; cancellation preserves completed work.

    ``progress(completed, total)`` and ``on_frame(frame)`` run synchronously after
    each point. A caller's TimeoutError is deliberately never converted to a
    failed point or cancellation. ``ordinary`` is a legacy alias for ``project``.
    """
    kind = 'project' if kind == 'ordinary' else kind
    if kind not in ('project', 'exploration'):
        raise ValueError('未知扫描结构类型')
    model = Project if kind == 'project' else ExplorationInput
    source = model.model_validate(value.model_dump(mode='json') if hasattr(value, 'model_dump') else deepcopy(value))
    options = SweepOptions.model_validate(options.model_dump() if isinstance(options, SweepOptions) else options)
    _preflight(kind, source, options)
    snapshot = source.model_dump(mode='json')
    warnings = []
    if options.parameter == 'composition_fraction':
        warnings.append(MIX_ASSUMPTION)
    if kind == 'project' and options.electrostatic_mode != 'keep':
        warnings.append('逐帧采用所选电势模式与界面对齐网格；完整输入记录所有配置，原项目保持不变。')
    if kind == 'project' and (options.electrostatic_mode == 'equilibrium_sp' or source.electrostatics.mode == 'equilibrium_sp' and options.electrostatic_mode == 'keep'):
        warnings.append('平衡自洽仅支持电子占据，逐帧关闭标量重空穴。未收敛结果仅作诊断。')
    if kind == 'project' and options.parameter == 'al_fraction':
        warnings.append('选中GaAs层显式转换为AlGaAs，使用300K、Al组分0–0.35的材料关系。')
    output = dict(format='epitaxy-band-sweep-1', kind=kind, input_snapshot=snapshot,
        source_hash=digest(snapshot), options=options.model_dump(mode='json'), frames=[], cancelled=False,
        truncated=False, warnings=warnings)
    previous = []
    if resume is not None:
        from .sweep_export import validate_sweep
        validate_sweep(resume)
        if (resume['source_hash'] != output['source_hash'] or resume['kind'] != kind or
                SweepOptions.model_validate(resume['options']) != options):
            raise ValueError('源结构或扫描设置已改变；请选择原图集续算')
        previous = list(resume['frames'])
        output['frames'] = previous.copy()
    values = axis_values(options)
    def encoded_bytes(value):
        return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8'))
    retained_bytes = encoded_bytes(output)
    for index, number in enumerate(values):
        try:
            if cancel and cancel():
                raise Cancelled()
            if index < len(previous) and previous[index]['status'] == 'succeeded':
                if progress:
                    progress(index + 1, options.points)
                continue
            frame = solve_point(kind, snapshot, [(options, number)], index, cancel)
            encoded_size = len(json.dumps(frame, ensure_ascii=False, allow_nan=False).encode('utf-8'))
            if index < len(previous):
                retained_bytes -= encoded_bytes(previous[index])
            if retained_bytes + encoded_size > MAX_SWEEP_BYTES:
                frame.update(status='failed', result=None, error='完整扫描帧超过内存预算；已保留此前结果，请减少扫描规模')
                output['truncated'] = True
                output['warnings'].append(frame['error'])
            if index < len(previous):
                output['frames'][index] = frame
            else:
                output['frames'].append(frame)
            retained_bytes += encoded_size
            if on_frame:
                on_frame(deepcopy(frame))
            if progress:
                progress(index + 1, options.points)
            if output['truncated']:
                break
        except Cancelled:
            output['cancelled'] = True
            break
    return output
