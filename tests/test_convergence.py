from backend.app.schemas import Project
from backend.app.physics.core import simulate

def test_domain_check_does_not_mutate_input():
    p=Project();p.config.domain_check=True;before=p.model_dump();r=simulate(p)
    assert p.model_dump()==before
    d=r['diagnostics']['checks']
    assert d['domain']['status']=='passed'
    assert d['grid_electrons']['status'] in ('passed','failed')
    assert d['grid_holes']['status'] in ('passed','failed')

def test_missing_or_degenerate_states_are_not_false_convergence():
    p=Project();p.structure.layers=p.structure.layers[:1];r=simulate(p)
    assert not r['electrons']
    assert r['diagnostics']['checks']['grid_electrons']['status']=='not_applicable'
    assert r['diagnostics']['numerically_converged'] is False

def test_checks_not_run_are_explicit():
    p=Project();p.config.refine_check=False;r=simulate(p)
    assert r['diagnostics']['checks']['grid_electrons']['status']=='not_run'
    assert r['diagnostics']['checks']['domain']['status']=='not_run'

def test_degenerate_states_are_compared_as_subspace():
    from backend.app.physics.validation import matched_delta
    import numpy as np
    base={'z_nm':[0,1,2,3],'integration_weights_nm':[1,1,1,1],'electrons':[{'energy_ev':1.,'psi':[1.,0,0,0]},{'energy_ev':1.0000001,'psi':[0,1.,0,0]}]}
    q=2**-.5
    other={'z_nm':[0,1,2,3],'electrons':[{'energy_ev':1.,'psi':[q,q,0,0]},{'energy_ev':1.0000001,'psi':[q,-q,0,0]}]}
    c=matched_delta(base,other,'electrons')
    assert c['status']=='passed' and c['minimum_subspace_overlap']>.999

def test_unmatched_state_is_not_called_converged():
    from backend.app.physics.validation import matched_delta
    a={'z_nm':[0,1,2,3],'integration_weights_nm':[1,1,1,1],'electrons':[{'energy_ev':1.,'psi':[1.,0,0,0]}]}
    b={'z_nm':[0,1,2,3],'electrons':[{'energy_ev':1.,'psi':[0,0,1.,0]}]}
    assert matched_delta(a,b,'electrons')['status']=='failed'

def test_domain_validation_snapshot_contains_only_computational_inputs():
    p=Project();p.config.domain_check=True;p.sketch.image_data='data:image/png;base64,AA=='
    r=simulate(p);snapshot=r['diagnostics']['checks']['domain']['validation_snapshot']
    assert 'sketch' not in snapshot and {'structure','config','boundary'}<=snapshot.keys()

def test_hole_enumeration_must_not_borrow_electron_completion():
    p=Project();p.structure.layers[1].thickness_nm=20;p.config.states=6
    r=simulate(p);assert len(r['electrons'])<6 and len(r['holes'])==6
    assert r['diagnostics']['checks']['enumeration']['status']!='passed'
    assert r['diagnostics']['checks']['enumeration']['carrier_checks']['holes']['status']=='not_run'
    p.config.states=16;s=simulate(p);assert len(s['holes'])>6

def test_joint_grid_flag_does_not_hide_failed_hole_check():
    p=Project();p.config.dz_nm=.5;r=simulate(p)
    assert r['diagnostics']['checks']['grid_electrons']['status']=='passed'
    assert r['diagnostics']['checks']['grid_holes']['status']=='failed'
    assert r['diagnostics']['numerically_converged'] is False
