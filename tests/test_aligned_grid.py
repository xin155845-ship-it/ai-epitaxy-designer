import numpy as np
import pytest
from scipy.linalg import eigh
from backend.app.schemas import Project

def test_interfaces_are_exact_faces_without_changing_layer_thickness():
    from backend.app.physics.grid import build_grid
    p=Project();p.structure.layers[1].thickness_nm=8.13;before=p.model_dump()
    g=build_grid(p,.13,'aligned_fv')
    assert all(np.min(abs(g.faces_nm-x))<1e-12 for x in g.interfaces_nm)
    assert max(g.weights_nm)<=.13+1e-12 and np.all(g.weights_nm>0)
    assert p.model_dump()==before

def test_weighted_hamiltonian_is_self_adjoint():
    from backend.app.physics.grid import build_grid,operator_grid,solve_grid
    g=build_grid(Project(),.5,'aligned_fv');m=np.where(g.layer_index==1,.063,.09);v=np.where(g.layer_index==1,0,.237)
    d,o=operator_grid(g,v,m);H=np.diag(d)+np.diag(o,1)+np.diag(o,-1)
    exact,_=eigh(H,subset_by_index=(0,3));s=solve_grid(g,v,m,4)
    assert np.allclose(s.energies_ev,exact,atol=1e-10)
    assert np.allclose(s.psi.T@(s.psi*g.weights_nm[:,None]),np.eye(4),atol=1e-9)
    assert s.relative_residual<1e-10

def test_uniform_limit_matches_legacy_within_discretization_error():
    from backend.app.physics.core import simulate
    p=Project();a=simulate(p);p.config.grid_scheme='aligned_fv';b=simulate(p)
    assert b['grid_scheme']=='aligned_fv'
    assert abs(a['electrons'][0]['energy_ev']-b['electrons'][0]['energy_ev'])<.001
    for s in b['electrons']+b['holes']:
        assert sum(s['region_probabilities'].values())==pytest.approx(1,abs=1e-9)

def test_no_dense_matrix_for_production_grid(monkeypatch):
    from backend.app.physics.grid import build_grid,solve_grid
    p=Project();g=build_grid(p,.02,'aligned_fv')
    def forbidden(*a,**kw):raise AssertionError('dense matrix allocated')
    monkeypatch.setattr(np,'diag',forbidden)
    s=solve_grid(g,np.zeros(len(g.centers_nm)),np.full(len(g.centers_nm),.067),4)
    assert s.psi.shape[1]==4
