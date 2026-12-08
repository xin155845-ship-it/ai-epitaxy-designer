import json
import numpy as np
import pytest


def example():
    from backend.app.physics.exploration import ExplorationInput
    return ExplorationInput.model_validate(dict(name='解析阱',layers=[dict(material='demo',thickness_nm=10)],
        materials=[dict(material='demo',ec_ev=0,gap_ev=1,electron_mass=.1,hole_mass=.5,dielectric=12,
                        basis='演示输入，非真实材料',source_ids=[])],assumptions=['演示'],source_ids=[]))


def test_exploration_square_well_and_reproducible_roundtrip():
    from backend.app.physics.exploration import ExplorationInput,run_exploration
    from backend.app.physics.core import KINETIC
    value=example();value.dz_nm=.05
    result=run_exploration(value)
    exact=KINETIC*np.pi**2/(.1*10**2)
    assert result['electron_levels_ev'][0]==pytest.approx(exact,rel=3e-5)
    assert result['relative_residual']<1e-10
    assert result['normalization_error']<1e-10
    assert result['model_applicable'] is False and result['experimentally_calibrated'] is False
    reopened=ExplorationInput.model_validate_json(value.model_dump_json())
    assert run_exploration(reopened)['input_hash']==result['input_hash']
    assert all(np.isfinite(result['ec_ev']))
    json.dumps(result,allow_nan=False)


def test_exploration_fixed_charge_and_bias_are_actually_solved():
    from backend.app.physics.exploration import run_exploration
    value=example();value.right_potential_v=.1;value.layers[0].donors_cm3=1e16
    result=run_exploration(value)
    assert np.ptp(result['phi_v'])>.09
    assert result['gauss_error_c_m2']<1e-12
    assert '未自洽' in '\n'.join(result['warnings'])
    assert np.allclose(result['ec_ev'],-np.array(result['phi_v']))


def test_exploration_broken_gap_never_becomes_laser_wavelength():
    from backend.app.physics.exploration import run_exploration,ExplorationLayer,ExplorationMaterial
    value=example();value.layers.append(ExplorationLayer(material='other',thickness_nm=100))
    value.materials.append(ExplorationMaterial(material='other',ec_ev=-3,gap_ev=.2,electron_mass=.5,hole_mass=.5,dielectric=12,basis='演示',source_ids=[]))
    result=run_exploration(value)
    assert result['transition'] is None
    assert any('跨带' in w for w in result['warnings'])


def test_exploration_validates_constants_membership_and_resources():
    from backend.app.physics.exploration import ExplorationInput
    value=example().model_dump()
    value['materials'][0]['electron_mass']=float('nan')
    with pytest.raises(ValueError):ExplorationInput.model_validate(value)
    value=example().model_dump();value['materials']=[]
    with pytest.raises(ValueError):ExplorationInput.model_validate(value)
    value=example().model_dump();value['layers'][0]['thickness_nm']=6000
    with pytest.raises(ValueError,match='计算域'):ExplorationInput.model_validate(value)


def test_exploration_cancel():
    from backend.app.physics.exploration import run_exploration
    from backend.app.design.search import Cancelled
    with pytest.raises(Cancelled):run_exploration(example(),cancel=lambda:True)
