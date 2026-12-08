import numpy as np
import pytest
from scipy.constants import electron_mass, hbar, Boltzmann, elementary_charge
from tests.test_electrostatics import slab


def run_sp(g=None, **kw):
    from backend.app.physics.electrostatics import ElectrostaticBoundary as B
    from backend.app.physics.self_consistent import solve_self_consistent
    g=g or slab(80);n=len(g.centers_nm)
    params=dict(fermi_level_ev=.02,max_iterations=200,mixing=.3)
    params.update(kw)
    return solve_self_consistent(g,params.pop('ec0_ev',np.zeros(n)),np.full(n,.067),params.pop('mass_parallel',np.full(n,.067)),np.full(n,12.),params.pop('donors',np.zeros(n)),np.zeros(n),params.pop('left',B('potential',0)),params.pop('right',B('potential',0)),**params)


def test_empty_density_and_final_spectrum():
    from backend.app.physics.grid import solve_grid
    g=slab(80);s=run_sp(g,fermi_level_ev=-10.)
    assert s.converged and s.occupancy_complete
    assert np.max(s.electron_density_cm3)<1e-100
    assert np.max(abs(s.poisson.phi_v))<1e-12
    ref=solve_grid(g,-s.poisson.phi_v,np.full(80,.067),len(s.energies_ev))
    assert np.allclose(s.energies_ev,ref.energies_ev,atol=1e-11)


def test_fermi_dirac_occupation_weighted_dos_and_integral():
    g=slab(80);mass=np.where(g.centers_nm<10,.04,.1)
    s=run_sp(g,mass_parallel=mass)
    inv=np.sum(s.psi**2*g.weights_nm[:,None]/mass[:,None],axis=0)
    kT=Boltzmann*300
    ns=electron_mass/inv*kT/(np.pi*hbar**2)*np.logaddexp(0,(s.fermi_level_ev-s.energies_ev)*elementary_charge/kT)/1e4
    assert s.converged and s.occupancy_complete
    assert np.allclose(s.subband_sheet_density_cm2,ns,rtol=1e-11)
    assert np.dot(s.electron_density_cm3,g.weights_nm*1e-7)==pytest.approx(sum(ns),rel=1e-10)
    assert s.sheet_density_cm2==pytest.approx(sum(ns),rel=1e-10)


def test_feedback_same_final_iterate_and_fixed_sheet():
    from backend.app.physics.grid import solve_grid
    from backend.app.physics.electrostatics import solve_poisson, ElectrostaticBoundary as B
    g=slab(80);s=run_sp(g,fermi_level_ev=None,sheet_density_cm2=1e11)
    assert s.converged and s.sheet_density_cm2==pytest.approx(1e11,rel=1e-9)
    # The sheet-capacitor scale q Ns L/epsilon is 30mV; the symmetric
    # distributed finite slab gives a several-mV negative potential.
    assert min(s.poisson.phi_v)<-.001
    p=solve_poisson(g,np.full(80,12.),-elementary_charge*s.electron_density_cm3*1e6,B('potential',0),B('potential',0))
    assert max(abs(p.phi_v-s.poisson.phi_v))<1e-5
    q=solve_grid(g,-s.poisson.phi_v,np.full(80,.067),len(s.energies_ev))
    assert np.allclose(q.energies_ev,s.energies_ev,atol=1e-11)
    assert s.gauss_relative_error<1e-4


def test_gauge_and_mass_scaling():
    from backend.app.physics.electrostatics import ElectrostaticBoundary as B
    a=run_sp();b=run_sp(ec0_ev=np.full(80,1.),fermi_level_ev=1.02)
    assert np.allclose(a.electron_density_cm3,b.electron_density_cm3,rtol=1e-8)
    assert np.allclose(a.energies_ev+1,b.energies_ev,atol=1e-10)
    c=run_sp(left=B('potential',.3),right=B('potential',.3),fermi_level_ev=-.28)
    assert np.allclose(a.electron_density_cm3,c.electron_density_cm3,rtol=1e-7)
    # At negligible density the electrostatic feedback vanishes and 2D DOS is linear in mass.
    low=run_sp(fermi_level_ev=-.5);heavy=run_sp(fermi_level_ev=-.5,mass_parallel=np.full(80,.134))
    assert heavy.sheet_density_cm2/low.sheet_density_cm2==pytest.approx(2.,rel=1e-6)


def test_incomplete_occupancy_and_iteration_cap_are_failure():
    a=run_sp(slab(200,200.),fermi_level_ev=1.,max_states=2,max_iterations=3)
    assert not a.converged and not a.occupancy_complete
    b=run_sp(max_iterations=1)
    assert not b.converged
    assert b.poisson.gauss_error_c_m2!=0


def test_cancellation_and_progress_exceptions_propagate():
    calls=[]
    with pytest.raises(InterruptedError):
        run_sp(cancel=lambda:len(calls)>0,progress=lambda *a:calls.append(a))
    def timeout(*args):raise TimeoutError('budget')
    with pytest.raises(TimeoutError):run_sp(progress=timeout)


def test_mutually_exclusive_carrier_controls():
    with pytest.raises(ValueError):run_sp(sheet_density_cm2=1e11)
    with pytest.raises(ValueError):run_sp(fermi_level_ev=None)


def test_finite_box_analytic_spectrum_includes_above_edge_electrons():
    g=slab(160);s=run_sp(g,fermi_level_ev=-.5)
    j=np.arange(1,5)
    energies=(hbar*j*np.pi/(20e-9))**2/(2*.067*electron_mass*elementary_charge)
    assert np.allclose(s.energies_ev[:4],energies,rtol=6e-4)
    kT=Boltzmann*300
    ns=.067*electron_mass*kT/(np.pi*hbar**2)*sum(np.logaddexp(0,(-.5-energies)*elementary_charge/kT))/1e4
    assert s.sheet_density_cm2==pytest.approx(ns,rel=3e-4)
    assert np.all(s.energies_ev>0) and s.sheet_density_cm2>0
    assert np.allclose(np.sum(s.psi**2*g.weights_nm[:,None],axis=0),1,atol=1e-12)


@pytest.mark.parametrize('nd',[1e16,1e18,1e19])
def test_strong_doping_feedback_converges_without_dense_matrix(nd,monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Dense matrix allocated')
    monkeypatch.setattr(np,'diag',forbidden)
    g=slab(200,100)
    s=run_sp(g,donors=np.full(200,nd),mixing=.15)
    assert s.converged and s.occupancy_complete
    assert s.nonlinear_residual_v<1e-5 and s.gauss_relative_error<1e-4
    actual=(s.poisson.right_displacement_c_m2-s.poisson.left_displacement_c_m2
        -elementary_charge*np.dot(nd-s.electron_density_cm3,g.weights_nm*1e-3))
    assert actual==pytest.approx(s.poisson.gauss_error_c_m2,abs=1e-16)
