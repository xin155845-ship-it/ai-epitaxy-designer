import copy
import json
import sqlite3

import pytest
from backend.app import schemas
from backend.app.schemas import Project


def interface(p, **changes):
    return dict(left_layer_id=p.structure.layers[0].id,
                right_layer_id=p.structure.layers[1].id, **changes)


def test_project_defaults_use_12_and_explicit_electrostatics():
    p = Project()
    assert p.schema_version == '1.2'
    assert p.material_set_id == 'nsm-300k-1.0'
    assert p.interfaces == []
    assert p.electrostatics.mode == 'band_edges'
    assert p.electrostatics.left_boundary.kind == 'potential'
    assert p.electrostatics.left_boundary.value == 0
    assert p.electrostatics.fermi_level_ev == 1.42
    assert p.structure.layers[0].donors_cm3 == 0


@pytest.mark.parametrize('version', ['1.0', '1.1'])
def test_old_project_migrates_without_mutation(version):
    raw = Project().model_dump(mode='json')
    raw['schema_version'] = version
    for key in ('electrostatics', 'interfaces', 'material_set_id'):
        raw.pop(key, None)
    for layer in raw['structure']['layers']:
        layer.pop('donors_cm3', None)
        layer.pop('acceptors_cm3', None)
    raw['structure']['layers'][1].update(doping_type='n', doping_cm3=4e17, notes='preserve')
    before = copy.deepcopy(raw)
    p = Project.model_validate(raw)
    assert p.schema_version == '1.2'
    assert p.structure.layers[1].doping_cm3 == 4e17
    assert p.structure.layers[1].notes == 'preserve'
    assert raw == before


def test_future_version_rejected():
    with pytest.raises(ValueError):
        Project.model_validate({'schema_version': '1.3'})


@pytest.mark.parametrize('changes', [
    {'donors_cm3': -1}, {'acceptors_cm3': float('inf')},
    {'donors_cm3': 2e17, 'doping_type': 'n', 'doping_cm3': 2e17},
])
def test_invalid_or_duplicate_doping_rejected(changes):
    with pytest.raises(ValueError):
        schemas.Layer(**changes)


@pytest.mark.parametrize('changes', [
    {'mixing': 0}, {'mixing': 1.01}, {'potential_tolerance_v': 0},
    {'density_tolerance': -1}, {'max_states': 15}, {'max_iterations': 9},
    {'fermi_level_ev': float('nan')}, {'sheet_density_cm2': -1},
    {'left_boundary': {'kind': 'displacement', 'value': 0},
     'right_boundary': {'kind': 'displacement', 'value': 0}},
])
def test_invalid_electrostatics_rejected(changes):
    cls = getattr(schemas, 'ElectrostaticConfig', None)
    assert cls is not None, 'ElectrostaticConfig contract missing'
    with pytest.raises(ValueError):
        cls(**changes)


def test_interfaces_validate_adjacent_order_and_uniqueness():
    p = Project()
    raw = p.model_dump()
    raw['interfaces'] = [interface(p, sheet_density_cm2=-2e11, grading_width_nm=1)]
    q = Project.model_validate(raw)
    assert q.interfaces[0].sheet_density_cm2 == -2e11
    for bad in [
        [interface(p, grading_width_nm=-1)],
        [interface(p), interface(p)],
        [dict(left_layer_id=p.structure.layers[1].id, right_layer_id=p.structure.layers[0].id)],
        [dict(left_layer_id=p.structure.layers[0].id, right_layer_id=p.structure.layers[2].id)],
        [dict(left_layer_id='deleted', right_layer_id=p.structure.layers[1].id)],
        [interface(p, sheet_density_cm2=float('inf'))],
    ]:
        raw['interfaces'] = bad
        with pytest.raises(ValueError):
            Project.model_validate(raw)


def test_new_physics_inputs_all_change_hash():
    from backend.app.fingerprints import physics_key
    p = Project()
    original = physics_key(p)
    for name, value in [
        ('material_set_id', 'unknown-material-set'),
        ('interfaces', [interface(p, sheet_density_cm2=1e11)]),
        ('interfaces', [interface(p, grading_width_nm=1)]),
        ('electrostatics', {'mode': 'external_potential', 'right_boundary': {'kind': 'potential', 'value': .1}}),
        ('electrostatics', {'fermi_level_ev': 1.5}),
    ]:
        raw = p.model_dump()
        raw[name] = value
        assert physics_key(Project.model_validate(raw)) != original
    raw = p.model_dump()
    raw['structure']['layers'][0]['donors_cm3'] = 1e17
    assert physics_key(Project.model_validate(raw)) != original


@pytest.mark.parametrize('version', ['1.0', '1.1'])
def test_legacy_results_and_input_snapshots_remain_readable(version):
    from backend.app.physics.core import simulate
    p = Project()
    p.config.refine_check = False
    raw = simulate(p)
    raw['schema_version'] = version
    raw.pop('electrostatics', None)
    raw['input_snapshot']['schema_version'] = version
    for key in ('electrostatics', 'interfaces', 'material_set_id'):
        raw['input_snapshot'].pop(key, None)
    r = schemas.SimulationResult.model_validate(raw)
    assert r.schema_version == version
    assert getattr(r, 'electrostatics', 'missing') is None
    assert getattr(r.diagnostics, 'self_consistency', 'missing') is None
    assert r.input_snapshot.schema_version == '1.2'


def test_12_result_accepts_optional_self_consistency_payload():
    from backend.app.physics.core import simulate
    p = Project()
    p.config.refine_check = False
    raw = simulate(p)
    raw.update(schema_version='1.2', electrostatics={'phi_v': [0.0]})
    raw['diagnostics']['self_consistency'] = {'converged': False}
    r = schemas.SimulationResult.model_validate(raw)
    assert r.electrostatics['phi_v'] == [0.0]
    assert r.diagnostics.self_consistency['converged'] is False


def test_11_database_backup_once_for_12_upgrade(tmp_path):
    from backend.app.storage.migrations import backup_before_legacy_write
    path = tmp_path / 'projects.sqlite3'
    raw = Project().model_dump(mode='json')
    raw['schema_version'] = '1.1'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE projects (content TEXT)')
        c.execute('INSERT INTO projects VALUES (?)', (json.dumps(raw),))
    backup_before_legacy_write(path)
    backups = list((tmp_path / 'backups').glob('*.sqlite3'))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as c:
        assert json.loads(c.execute('SELECT content FROM projects').fetchone()[0])['schema_version'] == '1.1'
    backup_before_legacy_write(path)
    assert list((tmp_path / 'backups').glob('*.sqlite3')) == backups


def test_unconverged_result_never_matches_even_with_valid_hash():
    from backend.app.fingerprints import result_matches
    from backend.app.physics.core import simulate
    p = Project()
    p.config.refine_check = False
    result = simulate(p)
    assert result_matches(p, result)
    result['electrostatics'] = {'mode': 'equilibrium_sp', 'converged': False}
    result['diagnostics']['self_consistency'] = {'converged': False, 'status': 'not_converged'}
    assert not result_matches(p, result)
