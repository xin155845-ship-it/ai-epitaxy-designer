from pathlib import Path
import pytest

def test_independent_benchmarks_meet_declared_thresholds():
    from scripts.run_benchmarks import run_benchmarks
    report=run_benchmarks(Path('work/optimization/benchmark-test'))
    assert report['passed']
    assert {c['name'] for c in report['cases']} >= {'infinite_well','finite_well','variable_mass_well','double_well_splitting','no_bound_state'}
    assert all('measured' in c and 'reference' in c and 'tolerance' in c for c in report['cases'])

def test_material_registry_does_not_promote_scalar_holes():
    from backend.app.materials.registry import material_parameters
    r=material_parameters(.3,300,'nsm-300k-1.0')
    assert r['parameters']['ec_ev']==pytest.approx(1.661)
    assert '标量' in r['records']['hh_mass']['verification_status']
    with pytest.raises(ValueError):material_parameters(.3,77,'nsm-300k-1.0')
