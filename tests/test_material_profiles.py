import numpy as np
import pytest
from backend.app.schemas import Project
from backend.app.physics.grid import build_grid
from backend.app.materials import registry


def sample(p):
    fn = getattr(registry, 'sample_material_profile', None)
    assert fn is not None, 'material sampler contract missing'
    return fn(p, build_grid(p, .1, 'aligned_fv'))


def test_zero_width_profile_backmatches_all_legacy_parameters():
    p = Project()
    p.config.energy_shift_ev = .1
    grid = build_grid(p, .1, 'aligned_fv')
    profile = sample(p)
    assert profile.material_version == p.material_set_id
    assert set(profile.arrays) == {'gap_ev', 'ec_ev', 'ev_ev', 'electron_mass', 'electron_mass_parallel',
                                   'hh_mass', 'lattice_angstrom', 'dielectric', 'donors_cm3', 'acceptors_cm3'}
    for i, layer in enumerate(p.structure.layers):
        old = registry.material_parameters(layer.al_fraction, 300, p.material_set_id)['parameters']
        for key, value in old.items():
            expected = value + (.1 if key in ('ec_ev', 'ev_ev') else 0)
            np.testing.assert_allclose(profile.arrays[key][grid.layer_index == i], expected)
    assert np.all(profile.arrays['dielectric'] > 0)
    np.testing.assert_array_equal(profile.arrays['electron_mass'], profile.arrays['electron_mass_parallel'])
    assert len(profile.layer_materials) == 3


@pytest.mark.parametrize('kind,channel', [('n', 'donors_cm3'), ('p', 'acceptors_cm3')])
def test_legacy_doping_is_resolved_into_explicit_profile_channel(kind, channel):
    p = Project()
    p.structure.layers[1].doping_type = kind
    p.structure.layers[1].doping_cm3 = 2e17
    a = sample(p).arrays
    grid = build_grid(p, .1, 'aligned_fv')
    assert np.all(a[channel][grid.layer_index == 1] == 2e17)
    other = 'acceptors_cm3' if channel == 'donors_cm3' else 'donors_cm3'
    assert np.all(a[other] == 0)
    assert p.structure.layers[1].doping_cm3 == 2e17


def test_explicit_donors_and_acceptors_preserved_separately():
    p = Project()
    p.structure.layers[0].donors_cm3 = 2e17
    p.structure.layers[0].acceptors_cm3 = 1e17
    a = sample(p).arrays
    grid = build_grid(p, .1, 'aligned_fv')
    assert np.all(a['donors_cm3'][grid.layer_index == 0] == 2e17)
    assert np.all(a['acceptors_cm3'][grid.layer_index == 0] == 1e17)


def test_grading_uses_gaussian_composition_before_all_material_parameters():
    from scipy.special import ndtr
    from backend.app.physics.core import material
    p = Project()
    raw = p.model_dump()
    raw['interfaces'] = [dict(left_layer_id=p.structure.layers[i].id,
                              right_layer_id=p.structure.layers[i+1].id,
                              grading_width_nm=2, sheet_density_cm2=(-1)**i * 1e11,
                              source='assumed') for i in range(2)]
    p = Project.model_validate(raw)
    grid = build_grid(p, .1, 'aligned_fv')
    a = sample(p)
    sigma = 2 / (2*np.sqrt(2*np.log(2)))
    expected_x = .3 - .3*ndtr((grid.centers_nm-20)/sigma) + .3*ndtr((grid.centers_nm-28)/sigma)
    for key, expected in material(expected_x).items():
        np.testing.assert_allclose(a.arrays[key], expected, atol=2e-15)
    np.testing.assert_allclose(a.arrays['ec_ev']-a.arrays['ev_ev'], a.arrays['gap_ev'])
    assert a.interface_records[0]['position_nm'] == 20
    assert a.interface_records[0]['sheet_density_cm2'] == 1e11
    assert a.interface_records[0]['source'] == 'assumed'


def test_width_tending_to_zero_recovers_abrupt_profile():
    p = Project()
    abrupt = sample(p)
    raw = p.model_dump()
    raw['interfaces'] = [dict(left_layer_id=p.structure.layers[0].id,
                              right_layer_id=p.structure.layers[1].id, grading_width_nm=1e-8)]
    smooth = sample(Project.model_validate(raw))
    for key in abrupt.arrays:
        np.testing.assert_allclose(smooth.arrays[key], abrupt.arrays[key], atol=1e-15)


@pytest.mark.parametrize('change', [
    lambda p: setattr(p, 'material_set_id', 'unknown'),
    lambda p: setattr(p.config, 'temperature_k', 77),
    lambda p: setattr(p.structure.layers[0], 'material', 'InP'),
    lambda p: setattr(p.structure.layers[0], 'orientation', '111'),
    lambda p: setattr(p.structure.layers[0], 'strain', 'strained'),
])
def test_unsupported_material_conditions_rejected(change):
    p = Project()
    if not hasattr(p, 'material_set_id'):
        pytest.fail('material set contract missing')
    change(p)
    with pytest.raises(ValueError):
        sample(p)


def test_material_capabilities_explain_released_scope():
    fn = getattr(registry, 'material_capabilities', None)
    assert fn is not None, 'material capability contract missing'
    capabilities = fn()
    assert isinstance(capabilities, list) and capabilities
    accepted = [c for c in capabilities if c['supported']]
    assert {c['material'] for c in accepted} == {'GaAs', 'AlGaAs'}
    for c in accepted:
        assert c['material_set_id'] == 'nsm-300k-1.0'
        assert c['temperature_k'] == 300 and c['limitations']


def test_overlapping_variable_widths_cannot_silently_clip_composition():
    p = Project()
    raw = p.model_dump()
    raw['interfaces'] = [dict(left_layer_id=p.structure.layers[1].id,
                              right_layer_id=p.structure.layers[2].id, grading_width_nm=100)]
    if not hasattr(p, 'interfaces'):
        pytest.fail('interface grading contract missing')
    with pytest.raises(ValueError, match='组分|composition'):
        sample(Project.model_validate(raw))
