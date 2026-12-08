"""Stable reflection/transmission recursion; no exponentially growing propagation terms."""
import cmath
import math


def reflectance_transmittance(indices,thickness_nm,wavelength_nm,*,n_in=1.,n_out=1.):
    if len(indices)!=len(thickness_nm) or len(indices)>2048:raise ValueError('Layer count mismatch or limit exceeded')
    if not math.isfinite(wavelength_nm) or wavelength_nm<=0:raise ValueError('Wavelength must be positive')
    if any(not math.isfinite(d) or d<0 for d in thickness_nm):raise ValueError('Thickness must be finite and nonnegative')
    ns=[complex(n_in),*[complex(n) for n in indices],complex(n_out)]
    if any(not math.isfinite(n.real) or not math.isfinite(n.imag) or n.real<=0 or n.imag<0 for n in ns):raise ValueError('Passive positive-index media required; gain/negative-index unsupported')
    if ns[0].imag or ns[-1].imag:raise ValueError('External incident and substrate media must be lossless')
    r=(ns[-2]-ns[-1])/(ns[-2]+ns[-1]);t=2*ns[-2]/(ns[-2]+ns[-1])
    for j in range(len(indices)-1,-1,-1):
        p=cmath.exp(2j*math.pi*ns[j+1]*thickness_nm[j]/wavelength_nm)
        interface_r=(ns[j]-ns[j+1])/(ns[j]+ns[j+1]);interface_t=2*ns[j]/(ns[j]+ns[j+1]);den=1+interface_r*r*p*p
        t=interface_t*t*p/den;r=(interface_r+r*p*p)/den
    return abs(r)**2,ns[-1].real/ns[0].real*abs(t)**2
