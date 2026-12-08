"""Conservative SI finite volumes: D=-epsilon*dphi/dz, dD/dz=rho.

Boundary displacements both point in the growth (+z) direction. An internal
sheet has D(right)-D(left)=sigma; its two half-cell dielectric resistances
determine the source allocation, preserving potential continuity exactly.
"""
from dataclasses import dataclass
import numpy as np
from scipy.constants import epsilon_0
from scipy.linalg import solve_banded


@dataclass(frozen=True)
class ElectrostaticBoundary:
    kind: str
    value: float


@dataclass(frozen=True)
class PoissonSolution:
    phi_v: np.ndarray
    field_v_m: np.ndarray
    left_displacement_c_m2: float
    right_displacement_c_m2: float
    gauss_error_c_m2: float
    relative_residual: float


def _array(values, n, name, positive=False):
    a=np.asarray(values,dtype=float)
    if a.shape!=(n,) or not np.all(np.isfinite(a)) or (positive and np.any(a<=0)):
        raise ValueError(f'{name} must be a finite array of length {n}' + (' with positive entries' if positive else ''))
    return a


class _PoissonSystem:
    def __init__(self,grid,dielectric,left,right,sheet_charges):
        self.n=len(grid.centers_nm)
        if grid.scheme!='aligned_fv' or self.n<2:
            raise ValueError('Poisson requires an aligned_fv grid with at least two cells')
        self.w=_array(grid.weights_nm,self.n,'cell widths',True)*1e-9
        z=_array(grid.centers_nm,self.n,'cell centers')*1e-9
        f=_array(grid.faces_nm,self.n+1,'cell faces')*1e-9
        if np.any(np.diff(f)<=0) or not np.allclose(np.diff(f),self.w,rtol=1e-10,atol=1e-22) or np.any(z<=f[:-1]) or np.any(z>=f[1:]):
            raise ValueError('Invalid finite-volume geometry')
        self.eps=_array(dielectric,self.n,'relative dielectric',True)*epsilon_0
        for boundary in (left,right):
            if boundary.kind not in ('potential','displacement') or not np.isfinite(boundary.value):
                raise ValueError('Invalid electrostatic boundary')
        if left.kind==right.kind=='displacement':
            raise ValueError('At least one potential boundary is required; no implicit gauge fixing')
        self.left,self.right=left,right
        a=(f[1:-1]-z[:-1])/self.eps[:-1]
        b=(z[1:]-f[1:-1])/self.eps[1:]
        self.g=1/(a+b)
        self.gl=self.eps[0]/(z[0]-f[0])
        self.gr=self.eps[-1]/(f[-1]-z[-1])
        self.sigma=np.zeros(self.n-1)
        for position,sigma in sheet_charges:
            if not np.isfinite(position) or not np.isfinite(sigma):
                raise ValueError('Nonfinite sheet charge')
            i=int(np.argmin(abs(grid.faces_nm-position)))
            if i==0 or i==self.n or abs(grid.faces_nm[i]-position)>1e-8:
                raise ValueError('Sheet charge must coincide with an interior grid face')
            self.sigma[i-1]+=sigma
        self.minus=-self.sigma*b/(a+b)
        self.plus=self.sigma*a/(a+b)
        self.diag=np.r_[self.g,0.]+np.r_[0.,self.g]
        self.off=-self.g
        self.source=np.r_[-self.minus,0.]+np.r_[0.,self.plus]
        if left.kind=='potential':
            self.diag[0]+=self.gl;self.source[0]+=self.gl*left.value
        else:self.source[0]+=left.value
        if right.kind=='potential':
            self.diag[-1]+=self.gr;self.source[-1]+=self.gr*right.value
        else:self.source[-1]-=right.value

    def apply(self,phi):
        r=self.diag*phi
        r[:-1]+=self.off*phi[1:];r[1:]+=self.off*phi[:-1]
        return r

    def rhs(self,rho):
        return _array(rho,self.n,'volume charge')*self.w+self.source

    def solve(self,rhs,extra_diagonal=None):
        ab=np.zeros((3,self.n))
        ab[0,1:]=self.off;ab[2,:-1]=self.off
        ab[1]=self.diag if extra_diagonal is None else self.diag+extra_diagonal
        return solve_banded((1,1),ab,rhs,check_finite=True)

    def evaluate(self,phi,rho):
        phi=_array(phi,self.n,'potential')
        rho=_array(rho,self.n,'volume charge')
        interior=self.g*(phi[:-1]-phi[1:])
        dl=self.gl*(self.left.value-phi[0]) if self.left.kind=='potential' else self.left.value
        dr=self.gr*(phi[-1]-self.right.value) if self.right.kind=='potential' else self.right.value
        cell_left=np.r_[dl,interior+self.plus]
        cell_right=np.r_[interior+self.minus,dr]
        # The face flux includes the dielectric sheet jump; average E, not D,
        # within each homogeneous cell. No numerical gradient crosses epsilon.
        field=(cell_left+cell_right)/(2*self.eps)
        residual=cell_right-cell_left-rho*self.w
        scale=max(float(np.max(abs(self.rhs(rho)))),float(np.max(abs(self.diag*phi))),1e-30)
        return PoissonSolution(phi.copy(),field,float(dl),float(dr),
            float(dr-dl-np.dot(rho,self.w)-sum(self.sigma)),float(np.max(abs(residual))/scale))


def solve_poisson(grid,dielectric,charge_c_m3,left,right,sheet_charges=()):
    """Solve -(epsilon phi')'=rho with relative dielectric and SI charge."""
    system=_PoissonSystem(grid,dielectric,left,right,sheet_charges)
    phi=system.solve(system.rhs(charge_c_m3))
    return system.evaluate(phi,charge_c_m3)
