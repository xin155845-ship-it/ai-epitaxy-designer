import numpy as np
import pytest
from scipy.constants import epsilon_0
from backend.app.physics.grid import Grid1D


def slab(n=100, length=20.):
    f=np.linspace(0.,length,n+1)
    return Grid1D((f[:-1]+f[1:])/2,f,np.diff(f),np.zeros(n,int),np.array([0.,length]),(0.,length),'aligned_fv')


def test_linear_and_parabolic_poisson():
    from backend.app.physics.electrostatics import ElectrostaticBoundary as B, solve_poisson
    g=slab();z=g.centers_nm*1e-9;L=g.faces_nm[-1]*1e-9
    s=solve_poisson(g,np.full(100,12.),np.zeros(100),B('potential',.2),B('potential',.7))
    assert np.allclose(s.phi_v,.2+.5*z/L,atol=1e-12)
    assert np.allclose(s.field_v_m,-.5/L,rtol=1e-11)
    rho=1e5
    s=solve_poisson(g,np.full(100,12.),np.full(100,rho),B('potential',0.),B('potential',0.))
    assert np.max(abs(s.phi_v-rho*z*(L-z)/(2*12*epsilon_0)))<6e-6
    assert abs(s.gauss_error_c_m2)<1e-14
    assert s.relative_residual<1e-12


@pytest.mark.parametrize('sig',[-2e-4,2e-4])
def test_dielectric_sheet_and_displacement_convention(sig):
    from backend.app.physics.electrostatics import ElectrostaticBoundary as B, solve_poisson
    g=slab();er=np.where(g.centers_nm<10.,10.,20.);D=3e-4
    s=solve_poisson(g,er,np.zeros(100),B('potential',.4),B('displacement',D),[(10.,sig)])
    z=g.centers_nm*1e-9
    expected=.4-(D-sig)*np.minimum(z,1e-8)/(epsilon_0*10)-D*np.maximum(z-1e-8,0)/(epsilon_0*20)
    assert np.allclose(s.phi_v,expected,atol=1e-12)
    assert s.left_displacement_c_m2==pytest.approx(D-sig,abs=1e-13)
    assert s.right_displacement_c_m2==pytest.approx(D,abs=1e-13)
    assert abs(s.gauss_error_c_m2)<1e-13
    t=solve_poisson(g,er,np.zeros(100),B('displacement',D-sig),B('potential',expected[-1]-D*(.1e-9)/(epsilon_0*20)),[(10.,sig)])
    assert np.allclose(t.phi_v,s.phi_v,atol=1e-12)


def test_nonuniform_grid_dielectric_flux_and_no_dense_allocation(monkeypatch):
    from backend.app.physics.electrostatics import ElectrostaticBoundary as B, solve_poisson
    f=np.r_[np.linspace(0,3,100,endpoint=False),np.linspace(3,20,201)]
    z=(f[:-1]+f[1:])/2
    g=Grid1D(z,f,np.diff(f),np.where(z<3,0,1),np.array([0.,3.,20.]),(0.,20.),'aligned_fv')
    def forbidden(*args,**kwargs):raise AssertionError('Dense matrix allocated')
    monkeypatch.setattr(np,'diag',forbidden)
    er=np.where(z<3,8.,16.);D=2e-4
    s=solve_poisson(g,er,np.zeros(len(z)),B('potential',0),B('displacement',D))
    expected=-D/epsilon_0*(np.minimum(z,3)/8+np.maximum(z-3,0)/16)*1e-9
    assert np.allclose(s.phi_v,expected,atol=1e-11)
    assert np.allclose(s.field_v_m*er*epsilon_0,D,atol=1e-13)


def test_invalid_all_neumann_and_nonface_sheet_rejected():
    from backend.app.physics.electrostatics import ElectrostaticBoundary as B, solve_poisson
    g=slab()
    with pytest.raises(ValueError,match='potential|电势'):
        solve_poisson(g,np.ones(100),np.zeros(100),B('displacement',0),B('displacement',0))
    with pytest.raises(ValueError,match='face|界面|面'):
        solve_poisson(g,np.ones(100),np.zeros(100),B('potential',0),B('potential',0),[(10.03,1e-4)])
