"""Small, closed AI formula plan. Plans require human review before GUI adoption."""
from typing import Literal
from pydantic import Field,model_validator
from .contracts import Contract
from .registry import FORMULAS
from .analytic import evaluate_formula


class FormulaPlan(Contract):
    formula_id: Literal['photon_wavelength','sheet_resistance','responsivity','temperature_rise','mirror_loss','threshold_gain']
    inputs: dict[str,float|None] = Field(max_length=12)
    input_evidence: dict[str,str] = Field(default_factory=dict,max_length=12)
    assumptions: list[str] = Field(default_factory=list,max_length=20)
    missing_inputs: list[str] = Field(default_factory=list,max_length=12)

    @model_validator(mode='after')
    def registered(self):
        if set(self.inputs)-set(FORMULAS[self.formula_id]['inputs']):raise ValueError('未注册输入')
        for k,v in self.inputs.items():
            if v is not None and not self.input_evidence.get(k):raise ValueError('每个数值必须有输入证据')
        if any(len(v)>2000 for v in self.input_evidence.values()):raise ValueError('输入证据过长')
        return self


def execute_formula_plan(plan):
    plan=FormulaPlan.model_validate(plan)
    return evaluate_formula(plan.formula_id,plan.inputs,source_ids=['user-reviewed AI parameter extraction'])


def formula_plan_schema():
    """Closed nullable input slots are supported by strict commercial APIs."""
    keys=sorted({key for formula in FORMULAS.values() for key in formula['inputs']})
    def slots(kind):return {'type':'object','properties':{k:{'anyOf':[{'type':kind},{'type':'null'}]} for k in keys},'required':keys,'additionalProperties':False}
    properties={'schema_version':{'type':'integer','const':1},'formula_id':{'type':'string','enum':list(FORMULAS)},'inputs':slots('number'),'input_evidence':slots('string'),
                'assumptions':{'type':'array','items':{'type':'string'},'maxItems':20},'missing_inputs':{'type':'array','items':{'type':'string'},'maxItems':12}}
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}


def parse_formula_plan(data,user_prompt):
    from jsonschema import Draft202012Validator
    Draft202012Validator(formula_plan_schema()).validate(data)
    row=dict(data);row['inputs']={k:v for k,v in row['inputs'].items() if v is not None};row['input_evidence']={k:v for k,v in row['input_evidence'].items() if v is not None}
    plan=FormulaPlan.model_validate(row)
    if any(not text.strip() or text not in user_prompt for text in plan.input_evidence.values()):raise ValueError('参数证据不在用户输入中')
    return plan
