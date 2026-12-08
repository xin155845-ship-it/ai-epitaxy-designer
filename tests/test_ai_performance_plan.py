import pytest
from backend.app.performance.planning import FormulaPlan,execute_formula_plan


def test_ai_plan_rejects_unregistered_tools_and_requires_explicit_parameters():
    with pytest.raises(ValueError):FormulaPlan.model_validate({'tool':'exec','formula_id':'photon_wavelength','inputs':{'energy_ev':1}})
    plan=FormulaPlan(formula_id='responsivity',inputs={'wavelength_nm':980},input_evidence={'wavelength_nm':'用户描述980nm'})
    result=execute_formula_plan(plan)
    assert result.value is None and 'quantum_efficiency' in result.missing_inputs
    with pytest.raises(ValueError):FormulaPlan(formula_id='unknown',inputs={})
    with pytest.raises(ValueError):FormulaPlan(formula_id='photon_wavelength',inputs={'energy_ev':1},input_evidence={})


def test_provider_schema_can_express_values_without_open_maps():
    from backend.app.performance.planning import formula_plan_schema,parse_formula_plan
    from jsonschema import Draft202012Validator
    schema=formula_plan_schema()
    properties=schema['properties']['inputs']['properties']
    row={'schema_version':1,'formula_id':'responsivity','inputs':{k:None for k in properties},'input_evidence':{k:None for k in properties},'assumptions':[],'missing_inputs':[]}
    row['inputs'].update(wavelength_nm=980,quantum_efficiency=.8)
    row['input_evidence'].update(wavelength_nm='980nm',quantum_efficiency='量子效率0.8')
    Draft202012Validator(schema).validate(row)
    plan=parse_formula_plan(row,'980nm，量子效率0.8')
    assert execute_formula_plan(plan).value>0
    with pytest.raises(ValueError):parse_formula_plan(row,'没有提供这些数值')
