import copy
import numpy as np
import pytest
from backend.app.schemas import Project,Layer,InterfaceParameters
from backend.app.design.search import template,search,Cancelled
from backend.app.physics.core import simulate


def device(mode='equilibrium_sp'):
    p=template();p.config.grid_scheme='aligned_fv';p.config.dz_nm=.2
    p.config.refine_check=False;p.config.domain_check=False;p.config.heavy_holes=False
    p.electrostatics.mode=mode
    return p


def test_external_potential_is_actual_solved_linear_field():
    p=device('external_potential');p.structure.layers=[Layer(thickness_nm=20)]
    p.electrostatics.right_boundary.value=.04
    r=simulate(p);e=r['electrostatics'];z=np.array(r['z_nm'])
    np.testing.assert_allclose(e['potential_v'],.04*z/20,atol=1e-12)
    np.testing.assert_allclose(e['field_v_m'],-2e6,rtol=1e-10)
    np.testing.assert_allclose(r['ec_ev'],1.424-.04*z/20,atol=1e-12)
    assert e['electron_density_cm3'] is None and e['fermi_level_ev'] is None


def test_interface_charge_and_self_consistency_bend_actual_bands():
    p=device();p.electrostatics.fermi_mode='fixed_sheet_density';p.electrostatics.sheet_density_cm2=1e11
    left,right=p.structure.layers[:2]
    p.interfaces=[InterfaceParameters(left_layer_id=left.id,right_layer_id=right.id,sheet_density_cm2=2e11,source='test assumption')]
    r=simulate(p);e=r['electrostatics'];w=np.array(r['integration_weights_nm'])
    assert e['converged'] and r['diagnostics']['self_consistency']['converged']
    assert e['sheet_density_cm2']==pytest.approx(1e11,rel=1e-8)
    assert np.dot(e['electron_density_cm3'],w)*1e-7==pytest.approx(1e11,rel=1e-8)
    assert np.ptp(e['potential_v'])>.005
    assert r['holes']==[] and r['transition'] is None and e['hole_density_cm3'] is None
    assert '未计算' in ' '.join(r['warnings'])


def test_global_reference_shift_does_not_change_self_consistent_physics():
    p=device();r=simulate(p);p.config.energy_shift_ev=.4;s=simulate(p)
    np.testing.assert_allclose(r['electrostatics']['potential_v'],s['electrostatics']['potential_v'],atol=1e-10)
    np.testing.assert_allclose(r['electrostatics']['electron_density_cm3'],s['electrostatics']['electron_density_cm3'],rtol=1e-8)
    np.testing.assert_allclose(np.array(s['ec_ev'])-r['ec_ev'],.4,atol=1e-12)
    assert s['electrostatics']['fermi_level_ev']-r['electrostatics']['fermi_level_ev']==pytest.approx(.4)


def test_failed_self_consistency_retained_as_diagnostic_and_cancel_propagates():
    p=device();p.electrostatics.max_iterations=10;p.electrostatics.mixing=.001
    p.electrostatics.fermi_mode='fixed_sheet_density';p.electrostatics.sheet_density_cm2=1e13
    r=simulate(p)
    assert not r['electrostatics']['converged']
    from backend.app.results import is_predictive_result
    assert not is_predictive_result(r)
    with pytest.raises(Cancelled):simulate(p,cancel=lambda:True)


def test_interface_smoothing_only_is_explicit_and_new_physics_requires_fv():
    p=device('band_edges');r=simulate(p)
    p.interfaces=[InterfaceParameters(left_layer_id=p.structure.layers[0].id,right_layer_id=p.structure.layers[1].id,grading_width_nm=2)]
    s=simulate(p);assert np.max(abs(np.array(r['ec_ev'])-s['ec_ev']))>.01
    p.config.grid_scheme='legacy_uniform'
    with pytest.raises(ValueError,match='界面对齐'):simulate(p)


def test_new_doping_cannot_be_silently_dropped_by_legacy_mode_or_search():
    p=device('band_edges');p.structure.layers[0].donors_cm3=1e17
    with pytest.raises(ValueError,match='掺杂'):simulate(p)
    p=device()
    from backend.app.schemas import SearchOptionsV2
    with pytest.raises(ValueError,match='模板搜索'):search(p,SearchOptionsV2(samples_per_axis=2),lambda *_:None,lambda:False)


def test_sp_grid_diagnostics_and_domain_conditions_are_separate():
    p=device();p.config.refine_check=True;p.config.domain_check=True
    r=simulate(p);checks=r['diagnostics']['checks']
    assert checks['self_consistency']['status']=='passed'
    assert checks['grid_electrons']['status'] in ('passed','not_applicable')
    assert checks['grid_charge']['status']=='passed'
    assert checks['domain']['status']=='not_applicable'


def test_unknown_material_dataset_is_rejected_in_every_mode():
    p=device('band_edges');p.material_set_id='not-validated'
    with pytest.raises(ValueError,match='参数集'):simulate(p)


def test_joint_grid_flag_includes_charge_and_potential_check(monkeypatch):
    from backend.app.cache import physics_cache
    physics_cache.clear()
    from backend.app.physics import device as module
    original=module._validate_device
    def failed_charge(*args,**kwargs):
        checks=original(*args,**kwargs);checks['grid_charge']['status']='failed'
        return checks
    monkeypatch.setattr(module,'_validate_device',failed_charge)
    p=device();p.config.refine_check=True;r=simulate(p)
    assert r['diagnostics']['checks']['grid_electrons']['status']=='passed'
    assert not r['diagnostics']['numerically_converged']
