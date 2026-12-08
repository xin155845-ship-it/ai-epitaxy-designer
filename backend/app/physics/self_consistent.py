"""Equilibrium electron-only Schrödinger–Poisson on a closed finite slab.

All finite-box states needed by Fermi occupation are retained, including states
above barriers. Envelopes have integral |psi|² dz_nm=1. Spin degeneracy is two;
the in-plane mass is 1/<1/m_parallel>. No classical carrier channel is added.
"""
from dataclasses import dataclass
import numpy as np
from scipy.constants import electron_mass, hbar, Boltzmann, elementary_charge
from scipy.optimize import brentq
from scipy.special import expit
from .electrostatics import _PoissonSystem, _array, PoissonSolution
from .grid import solve_grid


@dataclass(frozen=True)
class SelfConsistentSolution:
    poisson: PoissonSolution
    electron_density_cm3: np.ndarray
    sheet_density_cm2: float
    fermi_level_ev: float
    energies_ev: np.ndarray
    psi: np.ndarray
    subband_sheet_density_cm2: np.ndarray
    iteration_history: list[dict]
    converged: bool
    reason: str
    occupancy_complete: bool
    nonlinear_residual_v: float
    relative_density_change: float
    gauss_relative_error: float


def solve_self_consistent(grid,ec0_ev,mass_z_m0,mass_parallel_m0,dielectric,
        donors_cm3,acceptors_cm3,left,right,*,fermi_level_ev:float|None,
        sheet_density_cm2:float|None=None,temperature_k=300,sheet_charges=(),
        max_iterations=200,potential_tolerance_v=1e-5,density_tolerance=1e-4,
        mixing=.15,max_states=256,progress=None,cancel=None):
    """Return a coherent final iterate, including explicit failed diagnostics.

    ``progress(iteration, max_iterations, message)`` and ``cancel()`` are called
    during each iteration and adaptive spectral expansion. Exceptions from
    callbacks (including a caller's timeout) deliberately propagate.
    """
    if (fermi_level_ev is None)==(sheet_density_cm2 is None):
        raise ValueError('Specify exactly one of fixed Fermi level or sheet density')
    if not np.isfinite(temperature_k) or temperature_k<=0:
        raise ValueError('Temperature must be finite and positive')
    if fermi_level_ev is not None and not np.isfinite(fermi_level_ev):
        raise ValueError('Fermi level must be finite')
    if sheet_density_cm2 is not None and (not np.isfinite(sheet_density_cm2) or sheet_density_cm2<0):
        raise ValueError('Sheet density must be finite and nonnegative')
    if not isinstance(max_iterations,(int,np.integer)) or max_iterations<1 or not isinstance(max_states,(int,np.integer)) or max_states<1:
        raise ValueError('Iteration and state caps must be positive integers')
    if not np.isfinite(mixing) or not 0<mixing<=1 or not np.isfinite(potential_tolerance_v) or potential_tolerance_v<=0 or not np.isfinite(density_tolerance) or density_tolerance<=0:
        raise ValueError('Invalid convergence controls')
    n=len(grid.centers_nm)
    ec=_array(ec0_ev,n,'unbent conduction band')
    mz=_array(mass_z_m0,n,'normal mass',True)
    mp=_array(mass_parallel_m0,n,'in-plane mass',True)
    nd=_array(donors_cm3,n,'donors');na=_array(acceptors_cm3,n,'acceptors')
    if np.any(nd<0) or np.any(na<0):raise ValueError('Dopant concentrations must be nonnegative')
    system=_PoissonSystem(grid,dielectric,left,right,sheet_charges)
    ionic=elementary_charge*(nd-na)*1e6
    kT=Boltzmann*temperature_k; ktev=kT/elementary_charge
    cap=min(max_states,n)
    state_count=min(16,cap)
    history=[]

    def checkpoint(iteration,message):
        if cancel is not None and cancel():raise InterruptedError('Self-consistency cancelled')
        if progress is not None:progress(iteration,max_iterations,message)
        if cancel is not None and cancel():raise InterruptedError('Self-consistency cancelled')

    def carriers(phi,iteration):
        nonlocal state_count
        while True:
            checkpoint(iteration,'Self-consistent electron spectrum')
            eig=solve_grid(grid,ec-phi,mz,state_count)
            prob=eig.psi**2
            mass=1/np.sum(prob*grid.weights_nm[:,None]/mp[:,None],axis=0)
            pref=mass*electron_mass*kT/(np.pi*hbar**2)  # m^-2, spin=2
            def occupation(ef):return pref*np.logaddexp(0.,(ef-eig.energies_ev)/ktev)
            if sheet_density_cm2 is None:
                ef=float(fermi_level_ev); occ=occupation(ef)
            elif sheet_density_cm2==0:
                ef=float(eig.energies_ev[0]-800*ktev);occ=np.zeros(len(pref))
            else:
                target=sheet_density_cm2*1e4
                lower=float(eig.energies_ev[0]-max(100*ktev,1.))
                upper=float(max(eig.energies_ev[-1],eig.energies_ev[0]+target/sum(pref)*ktev)+100*ktev)
                while sum(occupation(lower))>target:lower-=max(abs(lower),1.)
                while sum(occupation(upper))<target:upper+=max(abs(upper),1.)
                ef=float(brentq(lambda x:sum(occupation(x))-target,lower,upper,xtol=1e-13,rtol=1e-14))
                occ=occupation(ef)
            # The finite discrete box has at most n states. Otherwise demand
            # E_last > EF+20kT AND a conservative bound on every omitted state.
            # All omitted energies >= E_last and DOS masses <= max(mp).
            tail=(n-state_count)*np.max(mp)*electron_mass*kT/(np.pi*hbar**2)*np.logaddexp(0.,(ef-eig.energies_ev[-1])/ktev)
            complete=state_count==n or (eig.energies_ev[-1]>ef+20*ktev and tail<=max(sum(occ)*1e-8,1.))
            if complete or state_count==cap:break
            state_count=min(cap,state_count*2)
        # psi² is nm^-1; convert it to m^-1 before multiplying by sheets.
        density=prob@occ*1e9
        susceptibility=prob@(pref*expit((ef-eig.energies_ev)/ktev)/ktev)*1e9
        return eig,ef,occ,density,susceptibility,bool(complete)

    # The externally imposed potential is the initial guess. Large bare dopant
    # fields are included through the iteration, not an unbounded first guess.
    phi=system.solve(system.rhs(np.zeros(n)))
    previous_density=None
    converged=False;reason='maximum iterations reached'
    for iteration in range(1,max_iterations+1):
        checkpoint(iteration,'Schrodinger-Poisson iteration')
        eig,ef,occ,density,chi,complete=carriers(phi,iteration)
        rho=ionic-elementary_charge*density
        rhs=system.rhs(rho)
        defect=rhs-system.apply(phi)
        correction=system.solve(defect)
        residual=float(np.max(abs(correction)))
        poisson=system.evaluate(phi,rho)
        charge_scale=max(float(np.dot(abs(rho),system.w)+sum(abs(system.sigma))),abs(poisson.left_displacement_c_m2),abs(poisson.right_displacement_c_m2),1e-20)
        gauss=float(abs(poisson.gauss_error_c_m2)/charge_scale)
        change=0. if previous_density is None and residual<=potential_tolerance_v else (float('inf') if previous_density is None else float(np.dot(abs(density-previous_density),system.w)/max(np.dot(density,system.w),np.dot(previous_density,system.w),1.)))
        # JSON-safe history: the first density comparison is unavailable.
        history.append(dict(iteration=iteration,potential_residual_v=residual,
            density_relative_change=None if not np.isfinite(change) else change,
            gauss_error_c_m2=poisson.gauss_error_c_m2,gauss_relative_error=gauss,
            sheet_density_cm2=float(sum(occ)/1e4),fermi_level_ev=ef,
            states=len(occ),occupancy_complete=complete))
        if not complete:
            reason='occupied-state cutoff incomplete: increase max_states or refine the quantum domain';break
        if residual<=potential_tolerance_v and change<=density_tolerance and gauss<=density_tolerance:
            converged=True;reason='converged';break
        if iteration==max_iterations:break
        previous_density=density.copy()
        # Local positive susceptibility preconditions the otherwise unstable
        # Poisson fixed point. It is a tridiagonal quasi-Newton solve; no dense
        # N x N response matrix is formed. For fixed total N, subtract the
        # chemical-potential response by a rank-one Sherman-Morrison update.
        diagonal=elementary_charge*chi*system.w
        delta=system.solve(defect,diagonal)
        if sheet_density_cm2 is not None and np.sum(diagonal)>1e-30:
            u=diagonal;v=diagonal/sum(diagonal)
            response=system.solve(u,diagonal)
            denominator=1-float(np.dot(v,response))
            if denominator>1e-12:delta+=response*np.dot(v,delta)/denominator
        # Limit initial excursions; the supplied mixing is the maximum step.
        step=mixing*min(1.,.2/max(float(np.max(abs(delta))),1e-30))
        phi=phi+step*delta
    checkpoint(iteration,'Self-consistent final diagnostics')
    return SelfConsistentSolution(poisson,density/1e6,float(sum(occ)/1e4),ef,
        eig.energies_ev,eig.psi,occ/1e4,history,converged,reason,complete,
        residual,change if np.isfinite(change) else 1.,gauss)
