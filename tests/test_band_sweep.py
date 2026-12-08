import json

import numpy as np
import pytest

from backend.app.schemas import Project, InterfaceParameters
from backend.app.physics.exploration import ExplorationInput, ExplorationMaterial
from backend.app.fingerprints import digest, physics_key


def ordinary():
    p = Project()
    p.config.dz_nm = .3
    p.config.states = 2
    p.config.refine_check = False
    return p


def exploration():
    return ExplorationInput.model_validate(dict(name='演示', layers=[dict(material='demo', thickness_nm=10.)] * 3,
        materials=[dict(material='demo', ec_ev=0., gap_ev=1., electron_mass=.1,
                        hole_mass=.5, dielectric=12., basis='演示参数', source_ids=[])]))


def sweep(kind, value, parameter='thickness_nm', **kw):
    from backend.app.design.band_sweep import SweepOptions, run_band_sweep
    callbacks = {k: kw.pop(k) for k in ('cancel', 'progress', 'on_frame') if k in kw}
    args = dict(parameter=parameter, layer_indices=[1], start=6., stop=10., points=3)
    args.update(kw)
    return run_band_sweep(kind, value, SweepOptions(**args), **callbacks)


def test_real_ordinary_frames_snapshot_hash_and_stream_isolation():
    p = ordinary()
    before = p.model_dump(mode='json')
    progress = []
    seen = []
    def collect(frame):
        seen.append(frame['index'])
        frame['result']['ec_ev'][0] = -12345
    out = sweep('ordinary', p, progress=lambda n,t: progress.append((n,t)), on_frame=collect)
    assert p.model_dump(mode='json') == before == out['input_snapshot']
    assert out['source_hash'] == digest(before)
    assert seen == [0, 1, 2] and progress == [(1,3),(2,3),(3,3)]
    assert all(f['status'] == 'succeeded' for f in out['frames'])
    assert len({f['input_hash'] for f in out['frames']}) == 3
    energies = []
    for f in out['frames']:
        q = Project.model_validate(f['input_snapshot'])
        assert f['input_hash'] == physics_key(q) == f['result']['input_hash']
        assert f['result']['input_snapshot'] == f['input_snapshot']
        assert f['result']['ec_ev'][0] != -12345
        assert [l.id for l in q.structure.layers] == [l.id for l in p.structure.layers]
        energies.append(f['result']['electrons'][0]['energy_ev'])
    assert energies[0] > energies[-1]
    json.dumps(out, allow_nan=False)


def test_ordinary_composition_really_changes_gaas_layer():
    p = ordinary()
    out = sweep('ordinary', p, 'al_fraction', start=0., stop=.3)
    assert all(f['status'] == 'succeeded' for f in out['frames'])
    last = out['frames'][-1]
    assert last['input_snapshot']['structure']['layers'][1]['material'] == 'AlGaAs'
    assert min(last['result']['ec_ev']) > min(out['frames'][0]['result']['ec_ev'])
    assert p.structure.layers[1].material == 'GaAs'


def test_charge_requires_explicit_electrostatic_choice_and_changes_potential():
    p = ordinary()
    with pytest.raises(ValueError, match='电势'):
        sweep('ordinary', p, 'donors_cm3', start=0., stop=1e17)
    out = sweep('ordinary', p, 'donors_cm3', start=0., stop=1e17, electrostatic_mode='external_potential')
    a, b = out['frames'][0], out['frames'][-1]
    assert a['status'] == b['status'] == 'succeeded'
    assert not np.allclose(a['result']['ec_ev'], b['result']['ec_ev'])
    assert b['input_snapshot']['config']['grid_scheme'] == 'aligned_fv'
    assert p.electrostatics.mode == 'band_edges'


def test_existing_legacy_doping_other_channel_is_preserved():
    p = ordinary()
    p.structure.layers[1].doping_type = 'p'
    p.structure.layers[1].doping_cm3 = 2e16
    out = sweep('ordinary', p, 'donors_cm3', start=1e16, stop=3e16, electrostatic_mode='external_potential')
    l = out['frames'][0]['input_snapshot']['structure']['layers'][1]
    assert l['doping_cm3'] is None and l['acceptors_cm3'] == 2e16 and l['donors_cm3'] == 1e16


def test_interface_preserves_other_fields_and_adjacency():
    p = ordinary()
    p.interfaces = [InterfaceParameters(left_layer_id=p.structure.layers[0].id,
        right_layer_id=p.structure.layers[1].id, grading_width_nm=.5, notes='keep')]
    out = sweep('ordinary', p, 'sheet_density_cm2', layer_indices=[0], start=0., stop=1e11,
                electrostatic_mode='external_potential')
    i = out['frames'][-1]['input_snapshot']['interfaces'][0]
    assert i['grading_width_nm'] == .5 and i['notes'] == 'keep'
    assert i['sheet_density_cm2'] == 1e11
    with pytest.raises(ValueError, match='界面'):
        sweep('ordinary', p, 'sheet_density_cm2', layer_indices=[2], start=0., stop=1e11)


@pytest.mark.parametrize('kind', ['ordinary', 'exploration'])
def test_locked_rejected_and_disjoint_selection_preserved(kind):
    p = ordinary() if kind == 'ordinary' else exploration()
    ls = p.structure.layers if kind == 'ordinary' else p.layers
    ls[1].locked = True
    with pytest.raises(ValueError, match='锁定'):
        sweep(kind, p)
    out = sweep(kind, p, layer_indices=[0,2])
    assert all(f['status'] == 'succeeded' for f in out['frames'])
    middle = out['frames'][-1]['input_snapshot']
    middle = middle['structure']['layers'][1] if kind == 'ordinary' else middle['layers'][1]
    assert middle == ls[1].model_dump(mode='json')
    with pytest.raises(ValueError, match='锁定'):
        sweep(kind, p, 'grading_width_nm', layer_indices=[0], start=0., stop=1.)


def test_invalid_point_retained_then_continues():
    out = sweep('ordinary', ordinary(), start=.1, stop=4.1)
    assert [f['status'] for f in out['frames']] == ['failed', 'succeeded', 'succeeded']
    assert out['frames'][0]['error'] and out['frames'][0]['input_snapshot']['structure']['layers'][1]['thickness_nm'] == .1
    assert out['frames'][0]['result'] is None


def test_cancellation_returns_completed_frames_and_timeout_propagates():
    state = {'stop': False}
    out = sweep('ordinary', ordinary(), cancel=lambda: state['stop'],
        on_frame=lambda f: state.update(stop=True))
    assert out['cancelled'] and len(out['frames']) == 1
    assert sweep('ordinary', ordinary(), cancel=lambda: True)['frames'] == []
    def timeout():
        raise TimeoutError('deadline')
    with pytest.raises(TimeoutError, match='deadline'):
        sweep('ordinary', ordinary(), cancel=timeout)


def test_exploration_composition_endpoints_unique_per_layer():
    p = exploration()
    before = p.model_dump(mode='json')
    start = p.materials[0]
    stop = ExplorationMaterial(material='other', ec_ev=.5, gap_ev=2., electron_mass=.2,
        hole_mass=.8, dielectric=14., basis='第二端点', source_ids=['source'])
    with pytest.raises(ValueError, match='端点'):
        sweep('exploration', p, 'composition_fraction', start=0., stop=1.)
    out = sweep('exploration', p, 'composition_fraction', layer_indices=[0,1], start=0., stop=1.,
                composition_start=start, composition_stop=stop)
    mid = out['frames'][1]
    assert all(f['status'] == 'succeeded' for f in out['frames'])
    q = ExplorationInput.model_validate(mid['input_snapshot'])
    table = {m.material:m for m in q.materials}
    assert len({l.material for l in q.layers}) == 3
    assert table[q.layers[0].material].ec_ev == .25
    assert table[q.layers[1].material].dielectric == 13
    assert table[q.layers[2].material].ec_ev == 0
    assert '线性' in '\n'.join(q.assumptions + out['warnings'])
    assert mid['input_hash'] == digest(mid['input_snapshot'])
    assert p.model_dump(mode='json') == before


def test_boundary_scan_and_exploration_charge_real():
    p = exploration()
    out = sweep('exploration', p, 'right_potential_v', layer_indices=[], start=0., stop=.2)
    assert np.ptp(out['frames'][-1]['result']['phi_v']) > .19
    charge = sweep('exploration', p, 'acceptors_cm3', start=0., stop=1e17)
    assert not np.allclose(charge['frames'][0]['result']['phi_v'], charge['frames'][-1]['result']['phi_v'])
    with pytest.raises(ValueError, match='自洽'):
        sweep('exploration', p, electrostatic_mode='equilibrium_sp')


def test_options_limits_logarithm_and_no_noop_temperature():
    from backend.app.design.band_sweep import SweepOptions
    args = dict(parameter='thickness_nm', layer_indices=[1], start=1., stop=100., points=3, spacing='log')
    out = sweep('exploration', exploration(), **{k:v for k,v in args.items() if k != 'parameter'})
    assert [f['value'] for f in out['frames']] == pytest.approx([1,10,100])
    for bad in (dict(points=102), dict(start=0.), dict(start=100.), dict(parameter='temperature_k'), dict(layer_indices=[1,1])):
        with pytest.raises(ValueError):
            SweepOptions(**(args | bad))


def test_nonconverged_result_not_marked_success(monkeypatch):
    import backend.app.design.band_sweep as mod
    def solver(p, **kw):
        return dict(input_hash=physics_key(p), input_snapshot=p.model_dump(mode='json'),
            electrostatics=dict(mode='equilibrium_sp', converged=False), diagnostics={}, warnings=['未收敛'])
    monkeypatch.setattr(mod, 'simulate', solver)
    out = sweep('ordinary', ordinary(), electrostatic_mode='equilibrium_sp')
    assert all(f['status'] == 'invalid' and f['result'] and f['error'] for f in out['frames'])


def test_memory_guard_before_running(monkeypatch):
    import backend.app.design.band_sweep as mod
    monkeypatch.setattr(mod, 'MAX_SWEEP_SCALARS', 10)
    with pytest.raises(ValueError, match='内存'):
        sweep('ordinary', ordinary())


def test_runtime_budget_retains_completed_frames(monkeypatch):
    import backend.app.design.band_sweep as mod
    def cap_after_first(frame):
        monkeypatch.setattr(mod, 'MAX_SWEEP_BYTES', 1)
    out = sweep('project', ordinary(), on_frame=cap_after_first)
    assert out['truncated'] and not out['cancelled']
    assert [f['status'] for f in out['frames']] == ['succeeded', 'failed']
    assert out['frames'][0]['result'] and out['frames'][1]['result'] is None
    assert '内存' in out['frames'][1]['error']


def test_solver_runtime_failure_is_a_frame_and_next_point_runs(monkeypatch):
    import backend.app.design.band_sweep as mod
    real = mod.simulate
    calls = []
    def solver(p, **kw):
        calls.append(p.structure.layers[1].thickness_nm)
        if len(calls) == 2:
            raise RuntimeError('solver did not finish')
        return real(p, **kw)
    monkeypatch.setattr(mod, 'simulate', solver)
    out = sweep('project', ordinary())
    assert [f['status'] for f in out['frames']] == ['succeeded', 'failed', 'succeeded']
    assert out['frames'][1]['error'] == 'solver did not finish'


def test_cancel_during_solver_retains_previous_frame(monkeypatch):
    import backend.app.design.band_sweep as mod
    from backend.app.design.search import Cancelled
    real = mod.simulate
    count = []
    def solver(p, **kw):
        count.append(1)
        if len(count) == 2:
            raise Cancelled()
        return real(p, **kw)
    monkeypatch.setattr(mod, 'simulate', solver)
    out = sweep('project', ordinary())
    assert out['cancelled'] and len(out['frames']) == 1


def test_ordinary_boundary_and_grading_are_solved():
    p = ordinary()
    out = sweep('project', p, 'left_potential_v', layer_indices=[], start=0., stop=.2,
                electrostatic_mode='external_potential')
    assert all(f['status'] == 'succeeded' for f in out['frames'])
    assert out['frames'][-1]['input_snapshot']['electrostatics']['left_boundary'] == dict(kind='potential', value=.2)
    assert not np.allclose(out['frames'][0]['result']['ec_ev'], out['frames'][-1]['result']['ec_ev'])
    graded = sweep('project', p, 'grading_width_nm', layer_indices=[0], start=0., stop=2.)
    assert all(f['status'] == 'succeeded' for f in graded['frames'])
    assert not np.allclose(graded['frames'][0]['result']['ec_ev'], graded['frames'][-1]['result']['ec_ev'])
