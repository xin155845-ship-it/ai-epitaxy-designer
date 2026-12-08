import pytest


def test_failed_self_consistency_is_diagnostic_only():
    from backend.app.results import is_predictive_result, require_predictive_result
    r={'electrostatics':{'mode':'equilibrium_sp','converged':False},'diagnostics':{'self_consistency':{'converged':False}}}
    assert not is_predictive_result(r)
    with pytest.raises(ValueError,match='自洽'):require_predictive_result(r)


def test_legacy_and_converged_results_are_predictive():
    from backend.app.results import is_predictive_result
    assert is_predictive_result({'electrons':[],'diagnostics':{}})
    assert is_predictive_result({'electrostatics':{'mode':'external_potential'},'diagnostics':{}})
    assert is_predictive_result({'electrostatics':{'mode':'equilibrium_sp','converged':True,'occupancy_complete':True},'diagnostics':{'self_consistency':{'converged':True}}})
    assert not is_predictive_result({'electrostatics':{'mode':'equilibrium_sp','converged':True,'occupancy_complete':False},'diagnostics':{'self_consistency':{'converged':True}}})
