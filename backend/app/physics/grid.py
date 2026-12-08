"""Layer-exact cell-centred finite volumes with weighted self-adjoint solve."""
from dataclasses import dataclass
import numpy as np
from scipy.linalg import eigh_tridiagonal

@dataclass(frozen=True)
class Grid1D:
    centers_nm: np.ndarray
    faces_nm: np.ndarray
    weights_nm: np.ndarray
    layer_index: np.ndarray
    interfaces_nm: np.ndarray
    domain_nm: tuple[float,float]
    scheme: str

@dataclass(frozen=True)
class EigenSolution:
    energies_ev: np.ndarray
    psi: np.ndarray
    relative_residual: float

def build_grid(project,max_dz_nm,scheme):
    if not np.isfinite(max_dz_nm) or max_dz_nm<=0:raise ValueError('网格步长必须有限且大于0')
    edges=np.r_[0.,np.cumsum([l.thickness_nm for l in project.structure.layers])]
    if scheme=='aligned_fv':
        counts=np.ceil(np.diff(edges)/max_dz_nm).astype(int)
        if sum(counts)>12001:raise ValueError('细化网格超过12001点上限')
        faces=np.concatenate([np.linspace(edges[i],edges[i+1],n+1)[:-1] for i,n in enumerate(counts)]+[edges[-1:]])
        z=(faces[:-1]+faces[1:])/2
        idx=np.repeat(np.arange(len(counts)),counts)
    elif scheme=='legacy_uniform':
        n=int(np.ceil(edges[-1]/max_dz_nm))
        if n+1>12001:raise ValueError('细化网格超过12001点上限')
        z=np.linspace(0,edges[-1],n+1)
        if len(z)<5:raise ValueError('网格至少需要5个点；请减小步长')
        faces=np.r_[z[0],(z[:-1]+z[1:])/2,z[-1]]
        idx=np.clip(np.searchsorted(edges,z,side='right')-1,0,len(edges)-2)
    else:raise ValueError('未知网格方案')
    return Grid1D(z,faces,np.diff(faces),idx,edges,(0.,float(edges[-1])),scheme)

def operator_grid(grid,potential_ev,mass_m0):
    from backend.app.physics.core import KINETIC
    w=grid.weights_nm;m=np.asarray(mass_m0,dtype=float);v=np.asarray(potential_ev,dtype=float)
    if len(m)!=len(w) or len(v)!=len(w) or not np.all(np.isfinite([m,v])) or np.any(m<=0):raise ValueError('网格、势能和质量不合法')
    faces=KINETIC/(m[:-1]*w[:-1]/2+m[1:]*w[1:]/2)
    left=np.r_[KINETIC/(m[0]*w[0]/2),faces];right=np.r_[faces,KINETIC/(m[-1]*w[-1]/2)]
    return (left+right)/w+v,-faces/np.sqrt(w[:-1]*w[1:])

def solve_grid(grid,potential_ev,mass_m0,states):
    from backend.app.physics.core import solve_1d,operator_diagonals
    if grid.scheme=='legacy_uniform':
        d,o=operator_diagonals(grid.centers_nm,potential_ev,mass_m0)
        e,u=eigh_tridiagonal(d,o,select='i',select_range=(0,min(states,len(d))-1))
        psi=np.pad(u,((1,1),(0,0)))/np.sqrt(grid.centers_nm[1]-grid.centers_nm[0])
        for i in range(psi.shape[1]):
            if psi[np.argmax(abs(psi[:,i])),i]<0:psi[:,i]*=-1;u[:,i]*=-1
    else:
        d,o=operator_grid(grid,potential_ev,mass_m0)
        e,u=eigh_tridiagonal(d,o,select='i',select_range=(0,min(states,len(d))-1))
        psi=u/np.sqrt(grid.weights_nm[:,None])
        for i in range(psi.shape[1]):
            if psi[np.argmax(abs(psi[:,i])),i]<0:psi[:,i]*=-1;u[:,i]*=-1
    residual=(d[:,None]-e)*u;residual[:-1]+=o[:,None]*u[1:];residual[1:]+=o[:,None]*u[:-1]
    scale=max(float(np.max(abs(d)))+2*float(np.max(abs(o),initial=0))+float(np.max(abs(e))),1)
    error=float(np.max(np.linalg.norm(residual,axis=0)))/scale
    return EigenSolution(e,psi,error)
