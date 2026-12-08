"""Strict portable contracts for bounded, local numerical research (no provider calls)."""
from typing import Literal
from pydantic import Field, model_validator
from backend.app.schemas import Schema

Metric = Literal['electron_energy_ev','hole_energy_ev','transition_ev','overlap','total_thickness_nm','mean_al_fraction']
METRIC_UNITS={'electron_energy_ev':'eV','hole_energy_ev':'eV','transition_ev':'eV','overlap':'1','total_thickness_nm':'nm','mean_al_fraction':'1'}

class ResearchVariable(Schema):
    key: str=Field(min_length=1,max_length=80)
    scope: Literal['layer','interface','electrostatics']='layer'
    field: Literal['thickness_nm','al_fraction','donors_cm3','acceptors_cm3','sheet_density_cm2','grading_width_nm','fermi_level_ev']
    layer_id: str | None=None
    left_layer_id: str | None=None
    right_layer_id: str | None=None
    lower: float
    upper: float
    unit: str
    distribution: Literal['uniform','normal'] | None=None
    mean: float | None=None
    sigma: float | None=Field(default=None,gt=0)
    distribution_source: str=Field(default='',max_length=2000)

    @model_validator(mode='after')
    def bounds(self):
        if self.lower>=self.upper: raise ValueError('variable lower must be below upper')
        allowed={'layer':{'thickness_nm':('nm',.2,200),'al_fraction':('1',0,.35),'donors_cm3':('cm^-3',0,1e21),'acceptors_cm3':('cm^-3',0,1e21)},'interface':{'sheet_density_cm2':('cm^-2',-1e16,1e16),'grading_width_nm':('nm',0,200)},'electrostatics':{'sheet_density_cm2':('cm^-2',0,1e16),'fermi_level_ev':('eV',-10,10)}}
        if self.field not in allowed[self.scope]: raise ValueError('field does not belong to variable scope')
        unit,lo,hi=allowed[self.scope][self.field]
        if self.unit!=unit or not lo<=self.lower<self.upper<=hi: raise ValueError('invalid physical bounds or unit')
        if self.scope=='layer' and not self.layer_id: raise ValueError('stable layer_id required')
        if self.scope=='interface' and not (self.left_layer_id and self.right_layer_id):raise ValueError('stable adjacent interface pair required')
        if self.distribution=='normal' and (self.mean is None or self.sigma is None or not self.lower<=self.mean<=self.upper):raise ValueError('bounded normal requires mean and sigma')
        return self

class ResearchObjective(Schema):
    metric: Metric
    target: float=Field(ge=-1e6,le=1e6)
    scale: float=Field(default=1,ge=1e-12,le=1e6)
    weight: float=Field(default=1,gt=0,le=1e6)

class ResearchObservation(Schema):
    metric: Metric
    value: float=Field(ge=-1e6,le=1e6)
    sigma: float=Field(ge=1e-12,le=1e6)
    unit: str
    conditions: str=Field(min_length=1,max_length=2000)
    @model_validator(mode='after')
    def units(self):
        if self.unit!=METRIC_UNITS[self.metric]:raise ValueError('measurement unit differs from metric unit')
        return self

class ResearchPlan(Schema):
    mode: Literal['search','sensitivity','uncertainty','fit','next_point']='search'
    variables: list[ResearchVariable]=Field(min_length=1,max_length=12)
    objectives: list[ResearchObjective]=Field(min_length=1,max_length=12)
    max_evaluations: int=Field(default=12,ge=1,le=128)
    seed: int=Field(default=0,ge=0,le=2**32-1)
    sampling: Literal['grid','random','lhs']='lhs'
    observations: list[ResearchObservation]=Field(default_factory=list,max_length=100)
    correlation_source: str=Field(default='',max_length=2000)
    timeout_seconds: float=Field(default=120,gt=0,le=3600)
    @model_validator(mode='after')
    def uniqueness(self):
        if len({v.key for v in self.variables})!=len(self.variables):raise ValueError('variable keys must be unique')
        locations=[(v.scope,v.layer_id,v.left_layer_id,v.right_layer_id,v.field) for v in self.variables]
        if len(set(locations))!=len(locations): raise ValueError('duplicate variable location')
        if len({o.metric for o in self.objectives})!=len(self.objectives):raise ValueError('duplicate ambiguous objective')
        if self.mode=='fit' and not self.observations:raise ValueError('fit requires actual observations with sigma and conditions')
        return self
