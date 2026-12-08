"""Explicit provisional inputs; independent of the validated GaAs result contract."""
from __future__ import annotations
from typing import Annotated, Literal
from types import SimpleNamespace
import json
import numpy as np
from pydantic import Field, model_validator
from scipy.constants import elementary_charge
from scipy.special import ndtr
from backend.app.catalog.models import Closed, Name, Text
from backend.app.periods import PeriodMember


class MaterialValues(Closed):
    material: Name
    ec_ev: Annotated[float, Field(ge=-30,le=30)]
    gap_ev: Annotated[float, Field(gt=0,le=30)]
    electron_mass: Annotated[float, Field(gt=.0001,le=100)]
    hole_mass: Annotated[float, Field(gt=.0001,le=100)]
    dielectric: Annotated[float, Field(ge=1,le=1000)]
    basis: Text
    source_ids: list[Name] = Field(default_factory=list,max_length=30)


EvidenceKind = Literal['user', 'reference', 'estimate', 'placeholder', 'unverified']
MaterialField = Literal['ec_ev', 'gap_ev', 'electron_mass', 'hole_mass', 'dielectric']
FIELD_LABELS = {'ec_ev':'Ec', 'gap_ev':'Eg', 'electron_mass':'电子质量', 'hole_mass':'空穴质量', 'dielectric':'介电常数'}
KIND_LABELS = {'user':'用户输入', 'reference':'来源记录', 'estimate':'估算', 'placeholder':'占位', 'unverified':'待核对'}


class FieldEvidence(Closed):
    kind: EvidenceKind
    source: Annotated[str, Field(max_length=500)] = ''
    conditions: Annotated[str, Field(max_length=500)] = ''


class ExplorationMaterial(MaterialValues):
    field_evidence: dict[MaterialField, FieldEvidence] = Field(default_factory=dict, exclude_if=lambda value: not value)


class ExplorationLayer(Closed):
    period: PeriodMember | None = Field(default=None, exclude_if=lambda value: value is None)
    material: Name
    thickness_nm: Annotated[float, Field(ge=.02,le=10000)]
    donors_cm3: Annotated[float, Field(ge=0,le=1e23)] = 0.
    acceptors_cm3: Annotated[float, Field(ge=0,le=1e23)] = 0.
    sheet_density_cm2: Annotated[float, Field(ge=-1e16,le=1e16)] = 0.
    grading_width_nm: Annotated[float, Field(ge=0,le=10000)] = 0.
    notes: Text = ''
    locked: bool = False


class ExplorationInput(Closed):
    format: Literal['epitaxy-exploration-1'] = 'epitaxy-exploration-1'
    name: Name
    layers: list[ExplorationLayer] = Field(min_length=1,max_length=1000)
    materials: list[ExplorationMaterial] = Field(min_length=1,max_length=200)
    dz_nm: Annotated[float, Field(ge=.02,le=10)] = .2
    states: Annotated[int, Field(ge=1,le=16)] = 6
    temperature_k: Annotated[float, Field(gt=0,le=2000)] = 300.
    left_potential_v: Annotated[float, Field(ge=-10,le=10)] = 0.
    right_potential_v: Annotated[float, Field(ge=-10,le=10)] = 0.
    assumptions: list[Text] = Field(default_factory=list,max_length=500)
    source_ids: list[Name] = Field(default_factory=list,max_length=100)

    @model_validator(mode='after')
    def usable(self):
        names=[m.material for m in self.materials]
        if len(names)!=len(set(names)):raise ValueError('材料参数表名称不能重复')
        if {l.material for l in self.layers}-set(names):raise ValueError('每种材料都必须有候选参数')
        if sum(l.thickness_nm for l in self.layers)>5000:raise ValueError('探索计算域上限5000nm；原始蓝图不变')
        if sum(int(np.ceil(l.thickness_nm/self.dz_nm)) for l in self.layers)>12001:
            raise ValueError('探索网格上限12001点，请增大网格间距；原始层数和厚度不变')
        for left,right in zip(self.layers,self.layers[1:]):
            if left.grading_width_nm>min(left.thickness_nm,right.thickness_nm):raise ValueError('渐变宽度不能超过相邻层厚')
        if self.layers[-1].sheet_density_cm2 or self.layers[-1].grading_width_nm:
            raise ValueError('末层之后没有可绑定的内部界面')
        return self


def load_exploration(raw):
    from backend.app.catalog.service import _read_json
    from backend.app.storage.project_files import MAX_PROJECT_FILE_BYTES
    return ExplorationInput.model_validate(_read_json(raw,limit=MAX_PROJECT_FILE_BYTES))


def run_exploration(value,*,cancel=None):
    from backend.app.design.search import Cancelled
    from backend.app.fingerprints import digest
    from .grid import build_grid,solve_grid
    from .electrostatics import solve_poisson,ElectrostaticBoundary
    p=ExplorationInput.model_validate(value.model_dump() if isinstance(value,ExplorationInput) else value)
    def checkpoint():
        if cancel and cancel():raise Cancelled()
    checkpoint()
    grid=build_grid(SimpleNamespace(structure=SimpleNamespace(layers=p.layers)),min(p.dz_nm,sum(l.thickness_nm for l in p.layers)/2),'aligned_fv')
    table={m.material:m for m in p.materials};idx=grid.layer_index;z=grid.centers_nm
    fields=('ec_ev','gap_ev','electron_mass','hole_mass','dielectric')
    layer_arrays={key:np.array([getattr(table[l.material],key) for l in p.layers]) for key in fields}
    arrays={key:values[idx].copy() for key,values in layer_arrays.items()}
    # Each interface is a composition-independent provisional interpolation of
    # supplied material values, explicitly not a bowing/strain/multiband model.
    for j,left in enumerate(p.layers[:-1]):
        if left.grading_width_nm:
            sigma=left.grading_width_nm/(2*np.sqrt(2*np.log(2)))
            step=ndtr((z-grid.interfaces_nm[j+1])/sigma)-(idx>j)
            for key,values in layer_arrays.items():arrays[key]+=(values[j+1]-values[j])*step
    for key,a in arrays.items():
        if not np.all(np.isfinite(a)) or key!='ec_ev' and np.any(a<=0):
            raise ValueError('界面插值产生无效'+key+'；请调整候选参数或渐变宽度')
    rho=elementary_charge*1e6*np.array([l.donors_cm3-l.acceptors_cm3 for l in p.layers])[idx]
    sheets=[(grid.interfaces_nm[j+1],l.sheet_density_cm2*1e4*elementary_charge) for j,l in enumerate(p.layers[:-1]) if l.sheet_density_cm2]
    electro=solve_poisson(grid,arrays['dielectric'],rho,ElectrostaticBoundary('potential',p.left_potential_v),
                          ElectrostaticBoundary('potential',p.right_potential_v),sheets)
    checkpoint()
    ec=arrays['ec_ev']-electro.phi_v;ev=ec-arrays['gap_ev']
    electron=solve_grid(grid,ec,arrays['electron_mass'],p.states)
    checkpoint()
    hole=solve_grid(grid,-ev,arrays['hole_mass'],p.states)
    checkpoint()
    warnings=['探索计算：使用用户确认的候选材料参数；未经实验校准，模型适用性未验证。',
              '有限计算域两端波函数为0；列出的是有限域本征态，未判定为真正束缚态。',
              '固定全电离掺杂与界面电荷Poisson电势，未自洽；不反馈电子或空穴屏蔽。',
              '标量抛物线单带模型；不含应变、极化、非抛物线、多带耦合或激子。',
              '温度仅记录参数使用条件，不自动修正材料参数；来源条件须由用户核对。']
    transition=None
    if min(ec)<max(ev):warnings.append('跨带排列存在重叠；需要多带/电荷转移模型，不提供跨带跃迁或波长。')
    else:
        energy=float(electron.energies_ev[0]+hole.energies_ev[0])
        if energy>0:
            transition=dict(energy_ev=energy,vacuum_wavelength_nm=1239.841984/energy,
                label='独立标量电子/空穴基态能量差的真空波长换算；不是激光波长预测')
    if any(l.grading_width_nm for l in p.layers):warnings.append('界面渐变采用材料参数高斯插值，未包含真实合金弯曲参数。')
    norms=[abs(float(np.dot(grid.weights_nm,solution.psi[:,i]**2))-1) for solution in (electron,hole) for i in range(solution.psi.shape[1])]
    return dict(format='epitaxy-exploration-result-1',input_hash=digest(p.model_dump(mode='json')),
        input_snapshot=p.model_dump(mode='json'),model_applicable=False,experimentally_calibrated=False,
        z_nm=z.tolist(),ec_ev=ec.tolist(),ev_ev=ev.tolist(),phi_v=electro.phi_v.tolist(),
        electron_levels_ev=electron.energies_ev.tolist(),hole_valence_levels_ev=(-hole.energies_ev).tolist(),
        electron_density_per_nm=(electron.psi**2).T.tolist(),hole_density_per_nm=(hole.psi**2).T.tolist(),
        interfaces_nm=grid.interfaces_nm.tolist(),grid_points=len(z),transition=transition,
        relative_residual=max(electron.relative_residual,hole.relative_residual),normalization_error=max(norms),
        gauss_error_c_m2=abs(electro.gauss_error_c_m2),warnings=warnings)
