from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, validate_assignment=True)
    schema_version: Literal[1] = 1


class ConditionSet(Contract):
    temperature_k: float | None = Field(default=None, gt=0)
    bias_v: float | None = None
    carrier_density_m3: float | None = Field(default=None, ge=0)
    pump_kind: Literal['electrical','optical','equilibrium'] | None = None
    cavity_id: str | None = Field(default=None, max_length=200)


class PredictionRequest(Contract):
    metric_id: str = Field(min_length=1, max_length=100)
    input_snapshot_id: str = Field(min_length=1, max_length=200)
    input_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    conditions: ConditionSet
    engine_preference: Literal['auto','analytic','physics','surrogate'] = 'auto'
    budget: int = Field(default=12, ge=1, le=128)
    selected_source_ids: list[str] = Field(default_factory=list, max_length=100)


class PredictionResult(Contract):
    metric_id: str = Field(min_length=1, max_length=100)
    value: float | None
    unit: Literal['nm','eV','ohm/sq','A/W','K','m^-1','m^-3','Hz','1']
    kind: Literal['physics','analytic','empirical','surrogate','ai_analysis','unavailable']
    status: Literal['completed','experimental','unavailable','outside_domain']
    conditions: ConditionSet
    model_id: str = Field(min_length=1, max_length=200)
    model_version: str = Field(min_length=1, max_length=100)
    input_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    data_ids: list[str] = Field(default_factory=list, max_length=100)
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    assumptions: list[str] = Field(default_factory=list, max_length=100)
    missing_inputs: list[str] = Field(default_factory=list, max_length=100)
    domain_check: str = Field(default='within declared formula domain', max_length=2000)
    validation_record: str = Field(default='analytic reference', max_length=2000)
    interval: tuple[float,float] | None = None
    interval_basis: str | None = Field(default=None, max_length=2000)

    @model_validator(mode='after')
    def consistent(self):
        if self.status in {'completed','experimental'} and self.value is None:
            raise ValueError('A completed result needs a value')
        if self.status in {'unavailable','outside_domain'} and self.value is not None:
            raise ValueError('Unavailable results must not contain a numeric prediction')
        if self.kind in {'unavailable','ai_analysis'} and self.value is not None:
            raise ValueError('AI prose is not a numerical prediction')
        if self.interval is not None:
            if not self.interval_basis or self.value is None or not self.interval[0] <= self.value <= self.interval[1]:
                raise ValueError('An interval needs a basis and ordered bounds around the value')
        return self
