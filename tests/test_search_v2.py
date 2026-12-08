import pytest
from backend.app.schemas import Project
from backend.app.design.search import template,search

def options(**kw):
    from backend.app.schemas import SearchOptionsV2
    return SearchOptionsV2(samples_per_axis=2,**kw)

def test_inner_barrier_search_does_not_change_outer_domain():
    p=template(2);o=options();r=search(p,o,lambda *_:None,lambda:False)
    assert r['evaluated']==8
    assert r['candidates']
    for c in r['candidates']:
        ls=c['project']['structure']['layers']
        assert ls[0]['thickness_nm']==ls[-1]['thickness_nm']==20
        assert 1<=ls[2]['thickness_nm']<=8 and c['candidate_id'] and c['source_design_key']

def test_single_well_does_not_repeat_unused_axis():
    r=search(Project(),options(),lambda *_:None,lambda:False)
    assert r['evaluated']==4

def test_budget_is_checked_before_start():
    progress=[]
    with pytest.raises(ValueError,match='预算'):search(Project(),options(max_evaluations=3),lambda *x:progress.append(x),lambda:False)
    assert not progress

def test_weights_and_hard_constraints_are_traceable():
    p=Project();p.target.transition_ev=1.49
    r=search(p,options(weights={'width':0,'barrier':0,'transition':1,'curve_rmse':0}),lambda *_:None,lambda:False)
    for c in r['candidates']:assert c['score']==pytest.approx(c['contributions']['transition'])
    with pytest.raises(ValueError):options(weights={'width':0})

def test_lock_or_target_change_invalidates_candidates():
    p=Project();p.structure.layers[1].locked=True
    with pytest.raises(ValueError,match='锁'):search(p,options(),lambda *_:None,lambda:False)
