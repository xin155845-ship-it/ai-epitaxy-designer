"""Portable, bounded project archive. Members are read in memory, never extracted."""
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import tempfile
import zipfile

from backend.app.catalog.service import _read_json
from backend.app.design.sweep_export import validate_sweep
from backend.app.figures.assistant import validate_plot
from backend.app.figures.contracts import FigureProject
from backend.app.fingerprints import digest, normalized_physics_key
from backend.app.results import is_predictive_result
from backend.app.physics.exploration import ExplorationInput
from backend.app.schemas import Project, SimulationResult


FORMAT = 'epitaxy-workspace-1'
MB = 1024 * 1024
LIMITS = {'manifest.json': 64 * 1024, 'input.json': 32 * MB,
          'result.json': 64 * MB, 'sweep.json': 128 * MB, 'figure.json': 32 * MB}


@dataclass
class PortableWorkspace:
    value: Project | ExplorationInput
    result: dict | None = None
    sweep: dict | None = None
    frame: int = 0
    figure: FigureProject | None = None
    figure_origin: str | None = None


def _curve(values, length):
    return isinstance(values, list) and len(values) == length and all(
        type(v) in (float, int) and math.isfinite(v) for v in values)


def check_result(value, result, *, diagnostic=False):
    if result is None:
        return
    z = result['z_nm']
    if not 2 <= len(z) <= 200_000 or not all(_curve(result[k], len(z)) for k in ('z_nm','ec_ev','ev_ev')) or any(a >= b for a,b in zip(z,z[1:])):
        raise ValueError('已保存结果的带边曲线无效')
    if isinstance(value, Project):
        parsed=SimulationResult.model_validate(result)
        from backend.app.physics.core import MATERIAL_VERSION,SOLVER_VERSION
        if (normalized_physics_key(value)!=result['input_hash'] or normalized_physics_key(parsed.input_snapshot)!=result['input_hash']
            or parsed.input_snapshot.id!=value.id or parsed.input_snapshot.target!=value.target
            or parsed.solver_version!=SOLVER_VERSION or parsed.material_version!=MATERIAL_VERSION
            or diagnostic==is_predictive_result(result)):
            raise ValueError('计算结果与结构或求解器不匹配')
        n=len(z)
        if (parsed.diagnostics.grid_points!=n or not _curve(result['gap_ev'],n)
            or len(parsed.layer_index)!=n or any(i<0 or i>=len(value.structure.layers) for i in parsed.layer_index)
            or not all(math.isclose(ec-ev,gap,rel_tol=1e-9,abs_tol=1e-9)
                       for ec,ev,gap in zip(result['ec_ev'],result['ev_ev'],result['gap_ev']))):
            raise ValueError('网格、带隙或层索引与计算结果不一致')
        if parsed.band_plot_z_nm or parsed.band_plot_ec_ev or parsed.band_plot_ev_ev:
            m=len(parsed.band_plot_z_nm)
            if not 2<=m<=2*n or not all(_curve(result[k],m) for k in ('band_plot_z_nm','band_plot_ec_ev','band_plot_ev_ev')):
                raise ValueError('绘图带边与坐标数目不一致')
        if parsed.grid_scheme=='aligned_fv' and not (_curve(result['grid_faces_nm'],n+1) and _curve(result['integration_weights_nm'],n)):
            raise ValueError('有限体积网格面或积分权重不完整')
        for state in result['electrons'] + result['holes']:
            if not all(_curve(state[k],len(z)) for k in ('psi','density_per_nm')):
                raise ValueError('量子态数组与网格不匹配')
        if parsed.transition:
            if not parsed.electrons or not parsed.holes or not math.isclose(parsed.transition.energy_ev,
                    parsed.electrons[0].energy_ev-parsed.holes[0].energy_ev,rel_tol=1e-8,abs_tol=1e-9):
                raise ValueError('跃迁能量与电子、空穴能级不一致')
            _check_wavelength(parsed.transition.energy_ev,parsed.transition.wavelength_nm)
        return
    if (result['format'] != 'epitaxy-exploration-result-1' or result['input_hash'] != digest(value.model_dump(mode='json'))
        or result['input_snapshot'] != value.model_dump(mode='json') or result['grid_points'] != len(z)):
        raise ValueError('探索结果与层结构不匹配')
    if (not _curve(result['phi_v'],len(z)) or result['model_applicable'] is not False
        or result['experimentally_calibrated'] is not False):
        raise ValueError('探索电势或模型校准状态无效')
    for key,density in (('electron_levels_ev','electron_density_per_nm'),('hole_valence_levels_ev','hole_density_per_nm')):
        if (not _curve(result[key],len(result[key])) or len(result[key])!=len(result[density])
            or any(not _curve(row,len(z)) or min(row)<0 for row in result[density])):
            raise ValueError('探索能级无效')
    for key in ('relative_residual','normalization_error'):
        if not math.isfinite(result[key]):
            raise ValueError('探索数值诊断无效')
    if not isinstance(result['warnings'],list) or not all(isinstance(s,str) for s in result['warnings']):
        raise ValueError('探索诊断信息无效')
    trans = result['transition']
    if trans is not None and not (math.isfinite(trans['energy_ev']) and math.isfinite(trans['vacuum_wavelength_nm']) and isinstance(trans['label'],str)):
        raise ValueError('探索跃迁数据无效')
    if trans is not None:
        if not math.isclose(trans['energy_ev'],result['electron_levels_ev'][0]-result['hole_valence_levels_ev'][0],rel_tol=1e-8,abs_tol=1e-9):
            raise ValueError('探索跃迁与量子态能量不一致')
        _check_wavelength(trans['energy_ev'],trans['vacuum_wavelength_nm'])


def _check_wavelength(energy,wavelength):
    if energy<=0 or not math.isclose(energy*wavelength,1239.841984,rel_tol=1e-7):
        raise ValueError('跃迁能量与真空波长不一致')


def validate(workspace):
    check_result(workspace.value, workspace.result)
    if workspace.sweep is not None:
        validate_sweep(workspace.sweep)
        if not 0 <= workspace.frame < len(workspace.sweep['frames']):
            raise ValueError('当前扫描帧无效')
        model=Project if workspace.sweep['kind']=='project' else ExplorationInput
        for frame in workspace.sweep['frames']:
            if frame.get('result') is not None:
                if frame['status']=='failed' or (frame['status']=='invalid' and model is ExplorationInput):
                    raise ValueError('扫描帧状态与计算结果不一致')
                check_result(model.model_validate(frame['input_snapshot']),frame['result'],diagnostic=frame['status']=='invalid')
    if workspace.figure is not None:
        validate_plot(workspace.figure.spec, {a.id:a for a in workspace.figure.assets})


def write_workspace(path, workspace):
    validate(workspace)
    path=Path(path)
    fd, temporary=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
    os.close(fd)
    try:
        hashes={}
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
            def put(name, data):
                raw=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
                if len(raw)>LIMITS[name]:
                    raise ValueError('内容超过便携包成员大小上限：'+name)
                archive.writestr(name,raw)
                hashes[name]=sha256(raw).hexdigest()
            put('input.json',workspace.value.model_dump(mode='json'))
            if workspace.result is not None:put('result.json',workspace.result)
            if workspace.sweep is not None:put('sweep.json',workspace.sweep)
            if workspace.figure is not None:put('figure.json',workspace.figure.model_dump(mode='json'))
            put('manifest.json',dict(format=FORMAT, kind='project' if isinstance(workspace.value,Project) else 'exploration',
                members=hashes.copy(), selected_frame=workspace.frame, figure_origin=workspace.figure_origin))
        os.replace(temporary,path)
    finally:
        Path(temporary).unlink(missing_ok=True)


class MissingWorkspaceMembers(ValueError):
    def __init__(self,names):
        self.names=tuple(sorted(names))
        super().__init__('便携包缺少文件：'+'、'.join(self.names))


def _replacement_bytes(choices):
    replacements={}
    backups={}
    for name,path in choices.items():
        path=Path(path)
        if path.suffix.lower()=='.zip':
            backups.setdefault(path,[]).append(name)
        else:
            if path.name.casefold()!=name.casefold():
                raise ValueError('请为 '+name+' 选择同名原始文件')
            with path.open('rb') as file:
                raw=file.read(LIMITS[name]+1)
            if len(raw)>LIMITS[name]:raise ValueError('重新定位的文件过大：'+name)
            replacements[name]=raw
    for path,names in backups.items():
        # Retain exact member bytes from the same open handle used to validate the backup.
        captured={}
        _load_workspace(path,capture=(set(names),captured))
        missing=set(names)-captured.keys()
        if missing:raise ValueError('所选备份中没有：'+'、'.join(sorted(missing)))
        replacements.update(captured)
    return replacements


def read_workspace(path,*,replacements=None):
    """Only replace missing members, in memory, using original manifest hashes."""
    return _load_workspace(path,replacements)


def _load_workspace(path,replacements=None,capture=None):
    try:
        if Path(path).stat().st_size > sum(LIMITS.values()) + MB:
            raise ValueError('便携包超过支持的大小')
        with zipfile.ZipFile(path) as archive:
            infos=archive.infolist()
            names={i.filename for i in infos}
            if len(names)!=len(infos) or not names <= LIMITS.keys():
                raise ValueError('便携包目录无效')
            if 'manifest.json' not in names:
                raise ValueError('便携包缺少manifest.json，无法核对原始文件清单与校验值')
            if any(i.file_size>LIMITS[i.filename] for i in infos):
                raise ValueError('便携包成员过大')
            manifest=_read_json(archive.read('manifest.json'),limit=LIMITS['manifest.json'])
            if manifest.get('format')!=FORMAT or manifest.get('kind') not in ('project','exploration'):
                raise ValueError('不支持的便携包版本或项目类型')
            hashes=manifest['members']
            allowed=LIMITS.keys()-{'manifest.json'}
            if (not isinstance(hashes,dict) or 'input.json' not in hashes or not hashes.keys()<=allowed
                or not all(isinstance(h,str) and re.fullmatch('[0-9a-f]{64}',h) for h in hashes.values())
                or names-{'manifest.json'}-hashes.keys()):
                raise ValueError('便携包文件清单无效')
            missing=hashes.keys()-names
            choices=replacements or {}
            if choices.keys()-missing:
                raise ValueError('只能重新定位原清单中缺少的文件')
            if missing-choices.keys():
                raise MissingWorkspaceMembers(missing-choices.keys())
            located=_replacement_bytes(choices) if choices else {}
            def get(name):
                if name not in hashes:return None
                raw=located[name] if name in located else archive.read(name)
                if sha256(raw).hexdigest()!=hashes[name]:raise ValueError('便携包文件校验失败：'+name)
                if capture and name in capture[0]:capture[1][name]=raw
                return _read_json(raw,limit=LIMITS[name])
            model=Project if manifest['kind']=='project' else ExplorationInput
            value=model.model_validate(get('input.json'))
            raw_figure=get('figure.json')
            workspace=PortableWorkspace(value,get('result.json'),get('sweep.json'),manifest['selected_frame'],
                FigureProject.model_validate(raw_figure) if raw_figure is not None else None,manifest.get('figure_origin'))
            if type(workspace.frame) is not int:raise ValueError('扫描帧编号无效')
            validate(workspace)
            return workspace
    except (RuntimeError,zipfile.BadZipFile,TypeError,KeyError,AttributeError,OverflowError,IndexError) as error:
        raise ValueError('便携包不能打开，请检查文件和来源版本。') from error
