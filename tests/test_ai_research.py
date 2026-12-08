import importlib
import math
import pytest
from backend.app.schemas import Project, InterfaceParameters
from backend.app.physics.core import simulate


def api():
    spec = importlib.util.find_spec('backend.app.ai.research')
    assert spec is not None, 'finite research engine must be implemented'
    from backend.app.ai.research import evaluate_plan
    from backend.app.ai.research_types import ResearchPlan
    return evaluate_plan, ResearchPlan


def project():
    p=Project(); p.config.grid_scheme='aligned_fv'; p.config.dz_nm=.2
    return p


def plan(p, **kw):
    data=dict(mode='search',variables=[dict(key='w',scope='layer',field='thickness_nm',layer_id=p.structure.layers[1].id,lower=6,upper=10,unit='nm')],objectives=[dict(metric='electron_energy_ev',target=1.46,scale=.01)],sampling='grid',max_evaluations=8)
    data.update(kw); return data


def test_real_grid_search_keeps_snapshot_budget_and_independent_final():
    evaluate, Plan=api(); p=project(); before=p.model_dump(mode='json')
    target=simulate(p)['electrons'][0]['energy_ev']
    out=evaluate(p,Plan(**plan(p,objectives=[dict(metric='electron_energy_ev',target=target,scale=.01)])))
    assert p.model_dump(mode='json')==before
    assert out['solver_calls']<=8
    assert out['final_candidate']['values']['w']==8
    assert out['final_candidate']['verified'] is True
    assert out['final_candidate']['result']['input_snapshot']['config']==before['config']
    assert len(out['evaluations'])>=4
    assert out['final_candidate']['metrics']['electron_energy_ev']==pytest.approx(target)


def test_budget_one_and_cancel_never_hide_recomputation():
    evaluate,Plan=api(); p=project()
    out=evaluate(p,Plan(**plan(p,max_evaluations=1)))
    assert out['solver_calls']==1 and out['final_candidate'] is None
    assert len(out['evaluations'])==1
    stopped=evaluate(p,Plan(**plan(p)),cancel=lambda:True)
    assert stopped['solver_calls']==0 and stopped['status']=='cancelled'


def test_locks_invalid_units_bounds_and_nonfinite_rejected_before_solver():
    evaluate,Plan=api(); p=project(); p.structure.layers[1].locked=True
    with pytest.raises(ValueError,match='lock|锁'): evaluate(p,Plan(**plan(p)))
    p.structure.layers[1].locked=False
    for patch in [dict(unit='cm^-2'),dict(lower=float('nan')),dict(lower=11),dict(field='al_fraction',lower=0,upper=.2,unit='1')]:
        d=plan(p); d['variables'][0].update(patch)
        with pytest.raises(ValueError): evaluate(p,Plan(**d))
    d=plan(p); d['objectives'][0]['metric']='energy'
    with pytest.raises(ValueError): Plan(**d)


def test_fit_actual_measurements_and_sigma_residual_not_calibration():
    evaluate,Plan=api(); p=project(); y=simulate(p)['electrons'][0]['energy_ev']
    out=evaluate(p,Plan(**plan(p,mode='fit',observations=[dict(metric='electron_energy_ev',value=y,sigma=.001,unit='eV',conditions='300K; independent-particle energy reference')])) )
    assert out['final_candidate']['values']['w']==8
    assert out['summary']['weighted_residual_sum_squares']<1e-12
    assert any('辨识' in w or 'underdetermined' in w for w in out['warnings'])
    assert out['summary']['experimentally_calibrated'] is False


def test_seed_sensitivity_uncertainty_and_next_point_are_real():
    evaluate,Plan=api(); p=project()
    a=evaluate(p,Plan(**plan(p,sampling='lhs',seed=11)))
    b=evaluate(p,Plan(**plan(p,sampling='lhs',seed=11)))
    assert [e['values'] for e in a['evaluations']]==[e['values'] for e in b['evaluations']]
    s=evaluate(p,Plan(**plan(p,mode='sensitivity')))
    assert s['summary']['derivatives']['w']['electron_energy_ev']<0
    u=evaluate(p,Plan(**plan(p,mode='uncertainty')))
    assert u['summary']['interpretation']=='scenario_analysis'
    assert u['summary']['metrics']['electron_energy_ev']['max']>u['summary']['metrics']['electron_energy_ev']['min']
    n=evaluate(p,Plan(**plan(p,mode='next_point')))
    assert n['summary']['ranking'] and 'heuristic' in n['summary']['method']


def test_full_charge_interface_boundary_and_adjacent_locks_preserved():
    evaluate,Plan=api(); p=project(); p.electrostatics.mode='external_potential'
    p.structure.layers[0].donors_cm3=1e14
    p.interfaces=[InterfaceParameters(left_layer_id=p.structure.layers[0].id,right_layer_id=p.structure.layers[1].id,sheet_density_cm2=-1e9,grading_width_nm=.3)]
    out=evaluate(p,Plan(**plan(p,max_evaluations=4)))
    for e in out['evaluations']:
        assert e['project']['interfaces']==p.model_dump(mode='json')['interfaces']
        assert e['project']['structure']['layers'][0]['donors_cm3']==1e14
        assert e['project']['electrostatics']==p.model_dump(mode='json')['electrostatics']
    v=dict(key='q',scope='interface',field='sheet_density_cm2',left_layer_id=p.structure.layers[0].id,right_layer_id=p.structure.layers[1].id,lower=-2e9,upper=0,unit='cm^-2')
    p.structure.layers[0].locked=True
    with pytest.raises(ValueError,match='lock|锁'):evaluate(p,Plan(**plan(p,variables=[v])))


def test_failures_record_count_and_pareto_dominance(monkeypatch):
    evaluate,Plan=api(); p=project()
    import backend.app.ai.research as engine
    real=engine.simulate
    def failing(q,**kw):
        if q.structure.layers[1].thickness_nm<7: raise ValueError('controlled solver rejection')
        return real(q,**kw)
    monkeypatch.setattr(engine,'simulate',failing)
    out=evaluate(p,Plan(**plan(p)))
    assert out['solver_calls']<=8
    assert any(e['status']=='failed' and 'controlled' in e['error'] for e in out['evaluations'])
    for candidate in out['candidates']:
        if candidate['id'] in out['pareto_ids']:
            assert not any(all(a<=b for a,b in zip(other['objective_errors'],candidate['objective_errors'])) and any(a<b for a,b in zip(other['objective_errors'],candidate['objective_errors'])) for other in out['candidates'])


def test_fit_uses_declared_sigmas_and_preserves_conditions():
    evaluate,Plan=api(); p=project(); y=simulate(p)['electrons'][0]['energy_ev']
    obs=[dict(metric='electron_energy_ev',value=y+.001,sigma=.001,unit='eV',conditions='300K'),dict(metric='electron_energy_ev',value=y+.002,sigma=.002,unit='eV',conditions='300K; second independent datum')]
    out=evaluate(p,Plan(**plan(p,mode='fit',observations=obs)))
    assert out['summary']['weighted_residual_sum_squares']==pytest.approx(2.)
    assert out['summary']['observations'][1]['conditions']=='300K; second independent datum'


def test_device_domain_checks_do_not_extend_physical_device():
    evaluate,Plan=api(); p=project(); p.electrostatics.mode='external_potential';p.config.domain_check=True
    out=evaluate(p,Plan(**plan(p,max_evaluations=5)))
    assert out['final_candidate'] is not None
    assert out['final_candidate']['result']['diagnostics']['research_independent_checks']['domain']['status']=='not_applicable'
    assert all(e['project']['structure']==out['input_snapshot']['structure'] or e['values']['w']!=8 for e in out['evaluations'])


def test_declared_uq_and_incomplete_sensitivity_are_explicit():
    evaluate,Plan=api(); p=project();d=plan(p,mode='uncertainty')
    d['variables'][0].update(distribution='normal',mean=8,sigma=.1,distribution_source='assumed manufacturing tolerance, not measured')
    out=evaluate(p,Plan(**d))
    assert out['summary']['interpretation']=='assumed_distribution_propagation'
    assert out['summary']['metrics']['electron_energy_ev']['std']>0
    s=evaluate(p,Plan(**plan(p,mode='sensitivity',max_evaluations=1)))
    assert any('sensitivity' in w.lower() for w in s['warnings'])


def test_actual_small_sp_preserves_constraint_and_rejects_hole_metric():
    evaluate,Plan=api();p=project();p.electrostatics.mode='equilibrium_sp';p.config.heavy_holes=False;p.config.refine_check=False
    p.electrostatics.fermi_mode='fixed_sheet_density';p.electrostatics.sheet_density_cm2=1e9
    out=evaluate(p,Plan(**plan(p,max_evaluations=2)))
    assert out['solver_calls']<=2
    for e in out['evaluations']:
        assert e['project']['electrostatics']==p.model_dump(mode='json')['electrostatics']
        if e['status']=='success':assert e['result']['electrostatics']['converged'] is True
    with pytest.raises(ValueError,match='hole'):evaluate(p,Plan(**plan(p,objectives=[dict(metric='transition_ev',target=1.5)])))


def test_failed_fine_sp_cannot_become_verified_final(monkeypatch):
    evaluate,Plan=api();p=project();p.electrostatics.mode='equilibrium_sp';p.config.heavy_holes=False
    p.electrostatics.fermi_mode='fixed_sheet_density';p.electrostatics.sheet_density_cm2=1e9
    import backend.app.ai.research as engine
    real=engine.simulate
    def unconverged_fine(q,**kwargs):
        r=real(q,**kwargs)
        if kwargs.get('_max_dz'):
            r['electrostatics']['converged']=False
            r['diagnostics']['self_consistency']['converged']=False
        return r
    monkeypatch.setattr(engine,'simulate',unconverged_fine)
    out=evaluate(p,Plan(**plan(p,max_evaluations=3)))
    assert out['solver_calls']==3
    assert out['final_candidate'] is None
    assert any('SP' in e.get('error','') for e in out['evaluations'])


def test_extreme_objective_scaling_cannot_emit_nonfinite_scores():
    evaluate,Plan=api();p=project()
    for objective in [dict(metric='electron_energy_ev',target=1e300,scale=1e-300),dict(metric='electron_energy_ev',target=1.4,weight=1e300)]:
        with pytest.raises(ValueError):Plan(**plan(p,objectives=[objective]))


def test_final_diagnostics_expose_independent_grid_check():
    evaluate,Plan=api();p=project()
    out=evaluate(p,Plan(**plan(p,max_evaluations=3)))
    d=out['final_candidate']['result']['diagnostics']
    assert d['checks']['grid_electrons']['status']=='passed'
    assert d['refinement_delta_ev'] is not None


def test_cancel_after_first_solve_retains_completed_work_without_final():
    evaluate,Plan=api();p=project();counts=[]
    def progress(done,total):counts.append(done)
    out=evaluate(p,Plan(**plan(p)),progress=progress,cancel=lambda:len(counts)>0)
    assert out['status']=='cancelled' and out['solver_calls']==1
    assert out['final_candidate'] is None


def test_seven_layer_seventy_nm_project_is_searched_without_rebuilding_ids():
    evaluate,Plan=api()
    from backend.app.schemas import Layer
    p=project();p.config.states=16
    p.structure.layers=[Layer(material='AlGaAs',al_fraction=.3,thickness_nm=20),Layer(thickness_nm=6),Layer(material='AlGaAs',al_fraction=.3,thickness_nm=3),Layer(thickness_nm=6),Layer(material='AlGaAs',al_fraction=.3,thickness_nm=3),Layer(thickness_nm=6),Layer(material='AlGaAs',al_fraction=.3,thickness_nm=26)]
    d=plan(p,max_evaluations=3);d['variables'][0].update(lower=4,upper=8)
    out=evaluate(p,Plan(**d))
    assert sum(l['thickness_nm'] for l in out['input_snapshot']['structure']['layers'])==70
    assert out['final_candidate']['verified'] is True
    assert [l['id'] for l in out['final_candidate']['project']['structure']['layers']]==[l.id for l in p.structure.layers]


def test_measurements_at_unsupported_temperature_are_not_fitted_as_300k():
    evaluate,Plan=api();p=project()
    obs=[dict(metric='electron_energy_ev',value=1.4,sigma=.001,unit='eV',conditions='77K; no bias')]
    with pytest.raises(ValueError,match='condition|温度'):evaluate(p,Plan(**plan(p,mode='fit',observations=obs)))
