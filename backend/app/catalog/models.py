"""Bounded generic structure descriptions, deliberately separate from solver inputs."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Text = Annotated[str, Field(max_length=4000)]
Name = Annotated[str, Field(min_length=1, max_length=250)]
Identifier = Annotated[str, Field(min_length=1, max_length=80, pattern=r'^[A-Za-z0-9][A-Za-z0-9_.:-]*$')]
Fraction = Annotated[float, Field(ge=0, le=1)]

class Closed(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False, validate_assignment=True)

class Interface(Closed):
    sheet_density_cm2: Annotated[float, Field(ge=-1e16, le=1e16)] | None
    grading_width_nm: Annotated[float, Field(ge=0, le=10000)] | None
    notes: Text

class BlueprintLayer(Closed):
    id: Identifier
    role: Name
    material: Name
    thickness_nm: Annotated[float, Field(gt=0, le=1e7)] | None
    composition: dict[Annotated[str, Field(min_length=1, max_length=80)], Fraction | None] = Field(max_length=20)
    donors_cm3: Annotated[float, Field(ge=0, le=1e23)] | None
    acceptors_cm3: Annotated[float, Field(ge=0, le=1e23)] | None
    interface_after: Interface | None
    notes: Text

class Block(Closed):
    id: Identifier
    label: Name
    repeat: int = Field(ge=1, le=10000)
    layers: list[BlueprintLayer] = Field(min_length=1, max_length=81)

class Entry(Closed):
    id: Identifier
    name: Name
    family: Name
    device: Name
    attachment_index: int | None = Field(default=None, ge=1, le=30)
    description: Text
    model_scope: Literal['quantum_demo', 'structure_only']
    substrate: Name
    blocks: list[Block] = Field(min_length=1, max_length=81)
    assumptions: list[Text] = Field(max_length=100)
    limitations: list[Text] = Field(max_length=100)
    source_ids: list[Identifier] = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def unique_ids(self):
        for ids in ([b.id for b in self.blocks], [l.id for b in self.blocks for l in b.layers], self.source_ids):
            if len(ids) != len(set(ids)):
                raise ValueError('结构内块、层及来源ID必须分别唯一')
        return self

class Blueprint(Entry):
    blueprint_id: str = Field(default_factory=lambda: str(uuid4()), max_length=36)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(), max_length=64)

    @field_validator('blueprint_id')
    @classmethod
    def valid_uuid(cls, value):
        if str(UUID(value)) != value:
            raise ValueError('蓝图ID必须为规范UUID')
        return value

    @field_validator('created_at')
    @classmethod
    def valid_time(cls, value):
        if datetime.fromisoformat(value).tzinfo is None:
            raise ValueError('创建时间必须包含时区')
        return value

class Source(Closed):
    id: Identifier
    title: Name
    url: Annotated[str, Field(min_length=1, max_length=2000)]
    locator: Text
    evidence_basis: Text
    supports: list[Text] = Field(min_length=1, max_length=100)

class Catalog(Closed):
    version: Literal[1]
    sources: list[Source] = Field(min_length=1, max_length=200)
    entries: list[Entry] = Field(min_length=1, max_length=200)

    @field_validator('version', mode='before')
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError('目录版本必须为整数1')
        return value

    @model_validator(mode='after')
    def references(self):
        known={s.id for s in self.sources}
        if len(known)!=len(self.sources) or len({e.id for e in self.entries})!=len(self.entries):
            raise ValueError('目录来源及条目ID必须唯一')
        indices=[e.attachment_index for e in self.entries if e.attachment_index is not None]
        if len(indices)!=len(set(indices)):
            raise ValueError('兼容序号必须唯一')
        if any(set(e.source_ids)-known for e in self.entries):
            raise ValueError('结构引用了未知来源ID')
        return self
