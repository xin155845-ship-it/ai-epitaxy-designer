import math
import pytest
from backend.app.performance.analytic import evaluate_formula,transition_wavelength,evaluate_metric
from backend.app.performance.contracts import PredictionRequest


def test_photon_reference_and_provenance():
    r=transition_wavelength(1,{'input_hash':'a'*64,'conditions':{},'source_ids':['known-input'],'energy_reference_matches':True})
    assert r.value==pytest.approx(1239.8419843320026) and r.kind=='analytic'
    for energy in (0,-1,float('nan')):
        with pytest.raises(ValueError):transition_wavelength(energy,{'energy_reference_matches':True})
    with pytest.raises(ValueError):transition_wavelength(1,{'energy_reference_matches':False})


@pytest.mark.parametrize('formula,inputs,expected,unit',[
 ('sheet_resistance',{'sheet_density_m2':1e16,'mobility_m2_vs':.1},1/(1.602176634e-19*1e16*.1),'ohm/sq'),
 ('responsivity',{'wavelength_nm':1239.8419843320026,'quantum_efficiency':.5},.5,'A/W'),
 ('temperature_rise',{'thermal_resistance_k_w':10,'power_w':2},20,'K'),
 ('mirror_loss',{'cavity_length_m':.001,'reflectivity_1':.3,'reflectivity_2':.9},math.log(1/.27)/.002,'m^-1'),
 ('threshold_gain',{'internal_loss_m1':100,'mirror_loss_m1':200,'confinement_factor':.03},10000,'m^-1'),
])
def test_formula_independent_references(formula,inputs,expected,unit):
    result=evaluate_formula(formula,inputs)
    assert result.value==pytest.approx(expected) and result.unit==unit
    assert result.source_ids and result.model_id and result.conditions


def test_missing_parameters_are_reported_not_invented():
    r=evaluate_formula('responsivity',{'wavelength_nm':980})
    assert r.status=='unavailable' and r.value is None and 'quantum_efficiency' in r.missing_inputs
    with pytest.raises(ValueError):evaluate_formula('responsivity',{'wavelength_nm':980,'quantum_efficiency':1.1})
    with pytest.raises(ValueError):evaluate_formula('mirror_loss',{'cavity_length_m':.001,'reflectivity_1':0,'reflectivity_2':.9})
    req=PredictionRequest(metric_id='lasing_wavelength',input_snapshot_id='t',input_hash='a'*64,conditions={})
    result=evaluate_metric(req,{'transition':{'energy_ev':1}})
    assert result.status=='unavailable' and result.value is None
