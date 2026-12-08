import numpy as np
import pytest
from scipy.optimize import brentq
from backend.app.physics.core import KINETIC, operator_diagonals, solve_1d, simulate
from backend.app.schemas import Project, Layer

def test_infinite_well_and_normalization():
    z=np.linspace(0,10,1001)
    e,p=solve_1d(z,np.zeros(len(z)),np.full(len(z),.067),4)
    exact=KINETIC/.067*(np.arange(1,5)*np.pi/10)**2
    assert np.max(abs(e/exact-1)) < .01
    assert np.max(abs(p.T@p*(z[1]-z[0])-np.eye(4))) < 1e-6

def test_finite_well_against_independent_transcendental():
    mass=.067; v=.24; width=8.; a=width/2
    z=np.linspace(-24,24,4801); potential=np.where(abs(z)<a,0.,v)
    e,p=solve_1d(z,potential,np.full(len(z),mass),8)
    # q0 is dimensionless; roots alternate even q*tan(q)=sqrt(q0²-q²), odd -q*cot(q).
    q0=a*np.sqrt(v*mass/KINETIC); roots=[]
    for i in range(int(np.ceil(q0/(np.pi/2)))):
        lo=i*np.pi/2+1e-9; hi=min((i+1)*np.pi/2-1e-9,q0-1e-9)
        if lo>=hi: continue
        f=(lambda q:q*np.tan(q)-np.sqrt(q0*q0-q*q)) if i%2==0 else (lambda q:-q/np.tan(q)-np.sqrt(q0*q0-q*q))
        if f(lo)*f(hi)<0: roots.append(brentq(f,lo,hi)**2*KINETIC/(mass*a*a))
    bound=e[e<v]
    assert len(bound)==len(roots)
    assert np.max(abs(bound-np.array(roots))) < .001
    assert np.sum(p[abs(z)>a,0]**2)*(z[1]-z[0]) > .005

def test_variable_mass_self_adjoint_and_uniform_limit():
    z=np.linspace(0,20,1001); m=np.where(z<10,.067,.095)
    d,o=operator_diagonals(z,np.zeros(len(z)),m)
    h=np.diag(d)+np.diag(o,1)+np.diag(o,-1)
    assert np.allclose(h,h.T)
    e,p=solve_1d(z,np.zeros(len(z)),m,3)
    # Face coefficient is reciprocal arithmetic mass (harmonic of inverse mass).
    flux=np.diff(p[:,0])/np.diff(z) * 2/(m[:-1]+m[1:])
    assert abs(flux[499]-flux[500]) < .02
    fine,_=solve_1d(np.linspace(0,20,2001),np.zeros(2001),np.where(np.linspace(0,20,2001)<10,.067,.095),3)
    assert max(abs(e-fine))<.0002

def test_energy_shift_and_thickness_trend():
    z=np.linspace(0,10,501); m=np.full(len(z),.067)
    a,_=solve_1d(z,np.zeros(len(z)),m,2)
    b,_=solve_1d(z,np.full(len(z),.42),m,2)
    c,_=solve_1d(z*1.2,np.zeros(len(z)),m,2)
    assert np.allclose(b-a,.42)
    assert np.all(c<a)

def test_simulation_hole_sign_and_gap():
    r=simulate(Project())
    assert np.allclose(np.array(r['ec_ev'])-np.array(r['ev_ev']),r['gap_ev'])
    assert len(r['electrons'])>0 and len(r['holes'])>0
    assert r['holes'][0]['energy_ev'] < 0
    t=r['transition']
    assert t['energy_ev']==pytest.approx(r['electrons'][0]['energy_ev']-r['holes'][0]['energy_ev'])
    assert 0<=t['overlap']<=1+1e-9
    assert r['diagnostics']['normalization_error']<1e-6

@pytest.mark.parametrize('kwargs',[{'thickness_nm':-1},{'thickness_nm':float('nan')},{'al_fraction':.4},{'al_fraction':-.01}])
def test_invalid_layer(kwargs):
    with pytest.raises(ValueError): Layer(**kwargs)

def test_unsupported_physics_is_rejected():
    p=Project(); p.boundary.bias_v=1
    with pytest.raises(ValueError,match='偏压'): simulate(p)
    p=Project(); p.structure.layers[1].doping_cm3=1e17
    with pytest.raises(ValueError,match='掺杂'): simulate(p)
