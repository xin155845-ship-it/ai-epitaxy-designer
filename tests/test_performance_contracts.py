import pytest
from pydantic import ValidationError
from backend.app.performance.contracts import PredictionRequest, PredictionResult, ConditionSet
from backend.app.performance.capabilities import CapabilityContext, check_metric


def request(metric='transition_wavelength'):
    return PredictionRequest(metric_id=metric, input_snapshot_id='test', input_hash='a'*64, conditions=ConditionSet())


def test_results_need_finite_units_conditions_and_interval_basis():
    base=dict(metric_id='transition_wavelength',value=1000,unit='nm',kind='analytic',status='completed',
              conditions={},model_id='test',model_version='1',input_hash='a'*64)
    assert PredictionResult(**base).value == 1000
    for change in ({'value':float('nan')},{'unit':'invented'},{'interval':[900,1100]}, {'value':None}):
        with pytest.raises(ValidationError): PredictionResult(**(base|change))
    with pytest.raises(ValidationError): PredictionResult(**{k:v for k,v in base.items() if k!='conditions'})


def test_ai_cannot_unlock_unsupported_blueprint_or_missing_holes():
    decision=check_metric(request(),CapabilityContext(solver_supported=True,electron_states=True))
    assert not decision.allowed and 'hole_states' in decision.missing_inputs
    decision=check_metric(request(),CapabilityContext())
    assert not decision.allowed and not decision.available_engines
    decision=check_metric(request('lasing_wavelength'),CapabilityContext(solver_supported=True,electron_states=True,hole_states=True))
    assert not decision.allowed and 'validated_gain_model' in decision.missing_inputs
