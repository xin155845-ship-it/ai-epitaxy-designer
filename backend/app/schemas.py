from __future__ import annotations
from datetime import datetime, timezone
from typing import Literal, Any
from uuid import uuid4
from backend.app.periods import PeriodMember
from pydantic import BaseModel, Field, ConfigDict, model_validator, field_validator

def uid(): return str(uuid4())
def now(): return datetime.now(timezone.utc).isoformat()
class Schema(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,validate_assignment=True)
class ProvenanceRecord(Schema):
    value: float | None = None
    unit: str = ''
    origin: Literal['manual','image','literature','estimate','ai','solver']='manual'
    source_id: str | None = None
    temperature_k: tuple[float,float] = (300,300)
    composition_range: tuple[float,float] = (0,.35)
    uncertainty: float | None = None
    verification_status: str = '来源可追溯，未实验校准'
class Layer(Schema):
    period: PeriodMember | None = Field(default=None, exclude_if=lambda value: value is None,
        json_schema_extra={'x-omit-if-none': True})
    id: str=Field(default_factory=uid,max_length=80)
    material: Literal['GaAs','AlGaAs','InGaAs','InAlAs','InP','GaN','AlGaN']='GaAs'
    composition_definition: str='Al_xGa_(1-x)As；x为III族Al占位分数'
    al_fraction: float=Field(default=0,ge=0,le=.35)
    thickness_nm: float=Field(default=8,ge=.2,le=200)
    doping_type: Literal['none','n','p']='none'
    doping_cm3: float | None=Field(default=None,ge=0,le=1e21)
    donors_cm3: float=Field(default=0,ge=0,le=1e21)
    acceptors_cm3: float=Field(default=0,ge=0,le=1e21)
    crystal_phase: str='zincblende'
    orientation: str='001'
    strain: Literal['ignored','relaxed','strained']='ignored'
    locked: bool=False
    notes: str=Field(default='',max_length=2000)
    source: str='manual'
    @model_validator(mode='after')
    def composition(self):
        if self.material=='GaAs' and self.al_fraction!=0: raise ValueError('GaAs的Al组分必须为0')
        if (self.doping_cm3 or 0)>0 and (self.donors_cm3>0 or self.acceptors_cm3>0):
            raise ValueError('旧掺杂浓度与显式施主/受主通道重复；请仅使用一种指定方式')
        return self
class EpitaxyStructure(Schema):
    @model_validator(mode='after')
    def unique_layer_ids(self):
        if len({l.id for l in self.layers})!=len(self.layers):raise ValueError('各层ID必须唯一，避免逐层概率与编辑对象混淆')
        return self
    substrate: str='GaAs (001)'
    layers: list[Layer]=Field(default_factory=lambda:[Layer(material='AlGaAs',al_fraction=.3,thickness_nm=20),Layer(),Layer(material='AlGaAs',al_fraction=.3,thickness_nm=20)],min_length=1,max_length=81)
class TargetBandProfile(Schema):
    calibrated: bool=True
    well_count: int=Field(default=1,ge=1,le=5)
    width_nm: float | None=Field(default=8,ge=.2,le=40)
    barrier_ev: float | None=Field(default=.24,ge=0,le=.5)
    transition_ev: float | None=Field(default=None,gt=0,le=3)
    points: list[tuple[float,float]]=Field(default_factory=list,max_length=500)
    notes: str='人工设定目标，不是计算结果'
class BoundaryConditions(Schema):
    type: Literal['dirichlet']='dirichlet'
    bias_v: float=0
    ignore_doping: bool=False
    domain_assumption: str='有限计算域两端波函数为0；衬底不进入网格'
class PotentialBoundary(Schema):
    kind: Literal['potential','displacement']='potential'
    value: float=0
class ElectrostaticConfig(Schema):
    mode: Literal['band_edges','external_potential','equilibrium_sp']='band_edges'
    left_boundary: PotentialBoundary=Field(default_factory=PotentialBoundary)
    right_boundary: PotentialBoundary=Field(default_factory=PotentialBoundary)
    fermi_mode: Literal['fixed_fermi','fixed_sheet_density']='fixed_fermi'
    fermi_level_ev: float=1.42
    sheet_density_cm2: float=Field(default=1e11,ge=0)
    max_iterations: int=Field(default=200,ge=10,le=1000)
    potential_tolerance_v: float=Field(default=1e-5,gt=0)
    density_tolerance: float=Field(default=1e-4,gt=0)
    mixing: float=Field(default=.15,gt=0,le=1)
    max_states: int=Field(default=256,ge=16,le=512)
    @model_validator(mode='after')
    def potential_reference(self):
        if self.left_boundary.kind==self.right_boundary.kind=='displacement':
            raise ValueError('至少一端必须指定电势；不支持全位移边界或隐式规范固定')
        return self
class InterfaceParameters(Schema):
    left_layer_id: str=Field(min_length=1,max_length=80)
    right_layer_id: str=Field(min_length=1,max_length=80)
    sheet_density_cm2: float=0
    grading_width_nm: float=Field(default=0,ge=0)
    source: str='manual'
    notes: str=Field(default='',max_length=2000)
class SimulationConfig(Schema):
    grid_scheme: Literal['legacy_uniform','aligned_fv']='legacy_uniform'
    domain_check: bool=False
    domain_extension_nm: float=Field(default=10,gt=0,le=50)
    grid_tolerance_ev: float=Field(default=.001,gt=0,le=.1)
    domain_tolerance_ev: float=Field(default=.0001,gt=0,le=.1)
    boundary_probability_limit: float=Field(default=1e-4,gt=0,le=.1)
    temperature_k: float=300
    dz_nm: float=Field(default=.1,ge=.02,le=.5)
    states: int=Field(default=6,ge=1,le=16)
    heavy_holes: bool=True
    refine_check: bool=True
    energy_shift_ev: float=Field(default=0,ge=-10,le=10)
    random_seed: int=0
    timeout_seconds: int=Field(default=120,ge=1,le=300)
class SketchField(Schema):
    role: str
    raw_text: str
    value: float | None=None
    unit: str | None=None
    region: tuple[float,float,float,float] | None=None
    method: str='manual'
    confidence_description: str='待人工确认；非校准概率'
    confirmed: bool=False
class SketchInterpretation(Schema):
    input_type: Literal['band','layers','unknown']='unknown'
    calibrated: bool=False
    image_data: str | None=Field(default=None,max_length=12_000_000)
    fields: list[SketchField]=Field(default_factory=list,max_length=100)
    alternatives: list[str]=Field(default_factory=list,max_length=20)
    calibration: dict[str,float]=Field(default_factory=dict)
    relative_points: list[tuple[float,float]]=Field(default_factory=list,max_length=500)
    @field_validator('image_data')
    @classmethod
    def local_image(cls,value):
        if value is not None:
            import re
            if not re.fullmatch(r'data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+',value):
                raise ValueError('项目原图只能是内嵌PNG/JPG/WebP；不允许外部URL或活动内容')
        return value
class ExperimentRecord(Schema):
    id: str=Field(default_factory=uid)
    sample_id: str=Field(max_length=100)
    measurement: str=Field(max_length=100)
    value: float | None=None
    unit: str=''
    conditions: str=''
    notes: str=''
    structure_snapshot: EpitaxyStructure | None=None
class Project(Schema):
    @model_validator(mode='before')
    @classmethod
    def migrate_version(cls,value):
        from backend.app.storage.migrations import normalize_project_payload
        return normalize_project_payload(value)
    schema_version: Literal['1.2']='1.2'
    material_set_id: str='nsm-300k-1.0'
    id: str=Field(default_factory=uid,max_length=80)
    name: str=Field(default='GaAs / AlGaAs 单量子阱',min_length=1,max_length=150)
    revision: int=Field(default=1,ge=1)
    created_at: str=Field(default_factory=now)
    updated_at: str=Field(default_factory=now)
    structure: EpitaxyStructure=Field(default_factory=EpitaxyStructure)
    target: TargetBandProfile=Field(default_factory=TargetBandProfile)
    config: SimulationConfig=Field(default_factory=SimulationConfig)
    boundary: BoundaryConditions=Field(default_factory=BoundaryConditions)
    electrostatics: ElectrostaticConfig=Field(default_factory=ElectrostaticConfig)
    interfaces: list[InterfaceParameters]=Field(default_factory=list,max_length=80)
    sketch: SketchInterpretation=Field(default_factory=SketchInterpretation)
    provenance: list[ProvenanceRecord]=Field(default_factory=list)
    experiments: list[ExperimentRecord]=Field(default_factory=list,max_length=100)
    assumptions: list[str]=Field(default_factory=lambda:['未自洽；不含电荷反馈','忽略微小失配应变','无偏压；300K'])
    @model_validator(mode='after')
    def adjacent_unique_interfaces(self):
        layers=self.structure.layers
        adjacent={(left.id,right.id) for left,right in zip(layers,layers[1:])}
        seen=set()
        for interface in self.interfaces:
            pair=(interface.left_layer_id,interface.right_layer_id)
            if pair not in adjacent:raise ValueError('界面必须绑定按生长+z顺序相邻的现有层')
            if pair in seen:raise ValueError('同一相邻层对只能有一条界面记录')
            seen.add(pair)
        return self
class MaterialParameterSet(Schema):
    version: str
    source_id: str
    parameters: dict[str,ProvenanceRecord]
class QuantumState(Schema):
    index: int
    energy_ev: float
    confinement_ev: float
    psi: list[float]
    density_per_nm: list[float]
    boundary_probability: float
    region_probabilities: dict[str,float]
    numerically_localized: bool
class Diagnostics(Schema):
    self_consistency: dict[str,Any] | None=None
    electron_count_complete: bool | None=None
    hole_count_complete: bool | None=None
    cache_hit: bool=False
    checks: dict[str,Any]=Field(default_factory=dict)
    relative_residual: float=0
    actual_dz_nm: float
    grid_points: int
    effective_interfaces_nm: list[float]
    interface_snap_max_nm: float
    normalization_error: float
    refinement_delta_ev: float | None
    numerically_converged: bool
    model_applicable: bool
    experimentally_calibrated: bool
    requested_states: int
    bound_state_count_complete: bool
class Transition(Schema):
    energy_ev: float
    wavelength_nm: float
    overlap: float
    label: str
class CalculatedBandProfile(Schema):
    z_nm: list[float]
    ec_ev: list[float]
    ev_ev: list[float]
    gap_ev: list[float]
    interfaces_nm: list[float]
    layer_index: list[int]
class MaterialLayerResult(Schema):
    id: str
    material: str
    al_fraction: float
    thickness_nm: float
    parameters: dict[str,float]
    mismatch: float
    source_id: str
    parameter_records: dict[str,ProvenanceRecord]
class SimulationResult(CalculatedBandProfile):
    band_plot_z_nm: list[float]=Field(default_factory=list)
    band_plot_ec_ev: list[float]=Field(default_factory=list)
    band_plot_ev_ev: list[float]=Field(default_factory=list)
    grid_scheme: Literal['legacy_uniform','aligned_fv']='legacy_uniform'
    grid_faces_nm: list[float]=Field(default_factory=list)
    integration_weights_nm: list[float]=Field(default_factory=list)
    domain_nm: tuple[float,float]=(0,0)
    schema_version: Literal['1.0','1.1','1.2']
    electrostatics: dict[str,Any] | None=None
    solver_version: str
    material_version: str
    input_hash: str
    project_revision: int
    created_at: str
    random_seed: int
    model: str
    energy_reference: str
    units: dict[str,str]
    electrons: list[QuantumState]
    holes: list[QuantumState]
    transition: Transition | None
    layers: list[MaterialLayerResult]
    diagnostics: Diagnostics
    warnings: list[str]
    input_snapshot: Project
class CandidateDesign(Schema):
    project: Project
    score: float
    contributions: dict[str,float]
    metrics: dict[str,float | None]
class ParameterScan(Schema):
    start: float=Field(default=4,ge=.2,le=40)
    stop: float=Field(default=16,ge=.2,le=40)
    points: int=Field(default=13,ge=2,le=100)
    layer_id: str
    @model_validator(mode='after')
    def interval(self):
        if self.start>=self.stop: raise ValueError('扫描起点必须小于终点')
        return self
class SearchOptions(Schema):
    width_range: tuple[float,float]=(4,14)
    barrier_range: tuple[float,float]=(12,30)
    al_range: tuple[float,float]=(.15,.35)
    samples: int=Field(default=4,ge=2,le=6)
    max_transition_error_ev: float | None=Field(default=None,ge=0,le=2)
    @model_validator(mode='after')
    def ranges(self):
        for name,bounds,lo,hi in [('阱宽',self.width_range,.2,40),('势垒',self.barrier_range,.2,40),('组分',self.al_range,0,.35)]:
            if not lo<=bounds[0]<=bounds[1]<=hi: raise ValueError(f'{name}搜索范围非法')
        return self
class TemplateParameters(Schema):
    well_count: int=Field(default=1,ge=1,le=5)
    width_nm: float=Field(default=8,ge=.2,le=40)
    inner_barrier_nm: float=Field(default=3,ge=.2,le=40)
    outer_barrier_nm: float=Field(default=20,ge=.2,le=200)
    al_fraction: float=Field(default=.3,ge=0,le=.35)

class SearchOptionsV2(Schema):
    well_width_range_nm: tuple[float,float]=(4,14)
    inner_barrier_range_nm: tuple[float,float]=(1,8)
    outer_barrier_nm: float=Field(default=20,ge=.2,le=200)
    al_fraction_range: tuple[float,float]=(.15,.35)
    samples_per_axis: int=Field(default=3,ge=2,le=6)
    weights: dict[str,float]=Field(default_factory=lambda:dict(width=1,barrier=1,transition=1,curve_rmse=1))
    max_evaluations: int=Field(default=500,ge=1,le=5000)
    max_transition_error_ev: float | None=Field(default=None,ge=0,le=2)
    @model_validator(mode='after')
    def validate_ranges(self):
        for bounds,lo,hi in [(self.well_width_range_nm,.2,40),(self.inner_barrier_range_nm,.2,40),(self.al_fraction_range,0,.35)]:
            if not lo<=bounds[0]<=bounds[1]<=hi:raise ValueError('搜索范围非法')
        import math
        if not self.weights or any(k not in {'width','barrier','transition','curve_rmse'} or not math.isfinite(v) or v<0 for k,v in self.weights.items()) or sum(self.weights.values())<=0:raise ValueError('评分权重必须非负且总和大于0')
        return self
class JobRecord(Schema):
    id: str=Field(default_factory=uid)
    kind: str
    status: Literal['queued','running','cancelling','succeeded','failed','cancelled','timed_out','stale']
    input_snapshot: Project
    options: dict[str,Any]=Field(default_factory=dict)
    completed: int=Field(default=0,ge=0)
    total: int=Field(default=0,ge=0)
    created_at: str=Field(default_factory=now)
    updated_at: str=Field(default_factory=now)
    result: dict[str,Any] | None=None
    error: str=''
