"""AI generic structures remain bounded blueprints, separate from numerical projects."""
import json
import re
from typing import Annotated
from pydantic import Field, model_validator
from backend.app.catalog.models import Closed, Text, Name, Identifier, Interface, Fraction
from backend.app.catalog.service import instantiate


class Component(Closed):
    element: Name
    fraction: Fraction | None


class DraftLayer(Closed):
    role: Name
    material: Name
    thickness_nm: Annotated[float, Field(gt=0, le=1e7)] | None
    composition: list[Component] = Field(max_length=20)
    donors_cm3: Annotated[float, Field(ge=0, le=1e23)] | None
    acceptors_cm3: Annotated[float, Field(ge=0, le=1e23)] | None
    interface_after: Interface | None
    notes: Text

    @model_validator(mode='after')
    def unique_components(self):
        if len({c.element for c in self.composition})!=len(self.composition):
            raise ValueError('同一层组分名称不能重复')
        return self


class DraftBlock(Closed):
    label: Name
    repeat: int = Field(ge=1, le=10000)
    layers: list[DraftLayer] = Field(min_length=1, max_length=81)


class StructureDraft(Closed):
    name: Name
    family: Name
    device: Name
    substrate: Name
    description: Text
    blocks: list[DraftBlock] = Field(min_length=1, max_length=81)
    questions: list[Text] = Field(max_length=100)
    assumptions: list[Text] = Field(max_length=100)
    source_ids: list[Identifier] = Field(max_length=30)


def blueprint_schema():
    from .assistant import model_schema
    return model_schema(StructureDraft)


def compile_blueprint(payload, *, source_ids=()):
    if len(json.dumps(payload,ensure_ascii=False,allow_nan=False).encode('utf-8'))>300_000:
        raise ValueError('AI结构蓝图超过300KB上限')
    draft=StructureDraft.model_validate(payload)
    if sum(len(b.layers) for b in draft.blocks)>200:
        raise ValueError('AI蓝图最多200个不同层行，请使用周期块')
    if set(draft.source_ids)-set(source_ids):
        raise ValueError('蓝图来源必须为本次实际选中的资料ID')
    blocks=[]
    for bi,block in enumerate(draft.blocks,1):
        layers=[]
        for li,layer in enumerate(block.layers,1):
            record=layer.model_dump(exclude={'composition'})
            record.update(id=f'b{bi}-l{li}',composition={c.element:c.fraction for c in layer.composition})
            layers.append(record)
        blocks.append(dict(id=f'b{bi}',label=block.label,repeat=block.repeat,layers=layers))
    limits=['AI生成的结构草案，尚未人工核验；未知参数不等同于0。',
            '仅用于结构编辑、保存和导出；当前GaAs/AlGaAs一维求解器不能计算该通用蓝图。']
    limits.extend('待填／核对：'+q for q in draft.questions)
    # Entry has a 100-line limit; fixed limitations cannot be removed by a model.
    limits=limits[:100]
    return instantiate(dict(id='ai-generic',name=draft.name,family=draft.family,device=draft.device,
                            attachment_index=None,description=draft.description,model_scope='structure_only',
                            substrate=draft.substrate,blocks=blocks,assumptions=draft.assumptions,
                            limitations=limits,source_ids=draft.source_ids or ['ai-user-request']))


def needs_blueprint(prompt):
    """Conservative local routing; users can explicitly select either target."""
    from backend.app.catalog.service import load_catalog
    supported={'GaAs','AlGaAs'}
    known={l.material for e in load_catalog().entries for b in e.blocks for l in b.layers}
    known.update({'InAs','GaSb','InGaAs','InAlAs','InP','GaN','AlGaN','Si','SiGe','Ge','AlN','SiC','ZnO'})
    for material in sorted(known,key=len,reverse=True):
        if material in supported:continue
        if re.search(r'(?<![A-Za-z])'+re.escape(material)+r'(?![A-Za-z])',prompt):return True
    return any(word in prompt for word in ('通用蓝图','氮化镓','碳化硅','锑化镓','砷化铟'))
