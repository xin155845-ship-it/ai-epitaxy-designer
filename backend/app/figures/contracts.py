import hashlib
import json
from typing import Literal
from pydantic import Field, ConfigDict, model_validator
from backend.app.performance.contracts import Contract,ConditionSet
from backend.app.release import VERSION


class Column(Contract):
    key: str = Field(min_length=1,max_length=100,pattern=r'^[\w .^/()⁻³²+-]+$')
    unit: Literal['nm','m','eV','V','V/m','m^-3','cm^-3','cm^-2','nm^-1','m^-1','m^-2','m^2/V/s','A/W','ohm/sq','K','K/W','W','Hz','1']
    label: str = Field(default='',max_length=200)
    role: Literal['value','uncertainty'] = 'value'
    uncertainty_for: str | None = Field(default=None,max_length=100)
    uncertainty_basis: str | None = Field(default=None,max_length=1000)


def data_hash(columns,values,conditions,source_kind,provenance,derived_from):
    body={'columns':[c.model_dump(mode='json') for c in columns],'values':values,'conditions':conditions.model_dump(mode='json'),
          'source_kind':source_kind,'provenance':provenance,'derived_from':derived_from}
    return hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest()


class DataAsset(Contract):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,frozen=True)
    id: str = Field(pattern=r'^[a-f0-9]{64}$')
    name: str = Field(min_length=1,max_length=200)
    content_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    source_kind: Literal['simulation','measured','analytic','derived','synthetic_test']
    conditions: ConditionSet
    columns: tuple[Column,...] = Field(min_length=2,max_length=64)
    values: dict[str,tuple[float|None,...]]
    provenance: tuple[str,...] = Field(default=(),max_length=100)
    derived_from: tuple[str,...] = Field(default=(),max_length=64)

    @model_validator(mode='after')
    def coherent(self):
        keys=[c.key for c in self.columns]
        if self.id!=self.content_hash:raise ValueError('Asset identity must equal its immutable content hash')
        if len(set(keys))!=len(keys) or set(keys)!=set(self.values):raise ValueError('Columns and data must agree exactly')
        for column in self.columns:
            if column.role=='uncertainty' and (column.uncertainty_for not in keys or not column.uncertainty_basis):raise ValueError('Uncertainty columns need a corresponding value column and explicit basis')
        lengths={len(v) for v in self.values.values()}
        if len(lengths)!=1 or not 1<=next(iter(lengths))<=200000:raise ValueError('Column length mismatch or limit exceeded')
        expected=data_hash(self.columns,self.values,self.conditions,self.source_kind,self.provenance,self.derived_from)
        if self.content_hash!=expected:raise ValueError('Data content hash mismatch')
        return self


class PlotSeries(Contract):
    data_id: str = Field(min_length=1,max_length=100)
    x: str = Field(min_length=1,max_length=100)
    y: str = Field(min_length=1,max_length=100)
    error: str | None = Field(default=None,max_length=100)
    z: str | None = Field(default=None,max_length=100)
    kind: Literal['line','scatter','errorbar','heatmap','band_diagram'] = 'line'
    panel: int = Field(default=0,ge=0,le=8)
    label: str = Field(default='',max_length=200)
    color: Literal['auto','blue','orange','green','red','purple','black'] = 'auto'
    linewidth: float = Field(default=1.6,gt=0,le=6)
    linestyle: Literal['solid','dashed','dotted','dashdot'] = 'solid'
    visible: bool = True
    marker: Literal['none','circle','square','triangle','cross','point'] = 'none'
    marker_size: float = Field(default=4,ge=1,le=16)


class AnnotationSpec(Contract):
    panel: int = Field(default=0,ge=0,le=8)
    kind: Literal['text','hline','vline'] = 'text'
    x: float = 0
    y: float = 0
    text: str = Field(default='',max_length=300)


class AxisSpec(Contract):
    panel: int = Field(default=0,ge=0,le=8)
    x_label: str = Field(default='',max_length=200)
    y_label: str = Field(default='',max_length=200)
    x_min: float | None = None
    x_max: float | None = None
    y_min: float | None = None
    y_max: float | None = None

    @model_validator(mode='after')
    def ordered(self):
        for low,high in [(self.x_min,self.x_max),(self.y_min,self.y_max)]:
            if low is not None and high is not None and low>=high:raise ValueError('坐标最小值必须小于最大值')
        return self


class PlotSpec(Contract):
    schema_version: Literal[2] = 2
    title: str = Field(default='科学绘图',max_length=300)
    series: list[PlotSeries] = Field(min_length=1,max_length=24)
    columns: int = Field(default=1,ge=1,le=3)
    x_scale: Literal['linear','log'] = 'linear'
    y_scale: Literal['linear','log'] = 'linear'
    grid: bool = False
    legend: bool = True
    font: Literal['Arial','Times New Roman','Microsoft YaHei','SimSun','DejaVu Sans'] = 'Arial'
    font_size: int = Field(default=10,ge=7,le=24)
    caption: str = Field(default='',max_length=2000)
    width_mm: float = Field(default=180,ge=50,le=500)
    height_mm: float = Field(default=120,ge=40,le=500)
    dpi: int = Field(default=300,ge=72,le=1200)
    axes: list[AxisSpec] = Field(default_factory=list,max_length=9)
    share_x: bool = False
    share_y: bool = False
    annotations: list[AnnotationSpec] = Field(default_factory=list,max_length=50)

    @model_validator(mode='after')
    def axes_valid(self):
        panels={s.panel for s in self.series};seen=set()
        if any(a.panel not in panels for a in self.annotations):raise ValueError('标注引用了不存在的子图')
        for axis in self.axes:
            if axis.panel in seen or axis.panel not in panels:raise ValueError('坐标设置引用了重复或不存在的子图')
            seen.add(axis.panel)
            for scale,limits in [(self.x_scale,(axis.x_min,axis.x_max)),(self.y_scale,(axis.y_min,axis.y_max))]:
                if scale=='log' and any(v is not None and v<=0 for v in limits):raise ValueError('对数坐标范围必须为正数')
        return self


class FigureProject(Contract):
    name: str = Field(min_length=1,max_length=200)
    spec: PlotSpec
    assets: list[DataAsset] = Field(min_length=1,max_length=32)
    app_version: str = VERSION
