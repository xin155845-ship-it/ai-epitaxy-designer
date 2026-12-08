import numpy as np
import pytest
from backend.app.optics.transfer_matrix import reflectance_transmittance
from backend.app.optics.cavity import fp_modes


def test_fresnel_and_quarterwave_dbr_against_closed_forms():
    r,t=reflectance_transmittance([],[],1000,n_in=1,n_out=1.5)
    assert r==pytest.approx(.04) and r+t==pytest.approx(1)
    ns=[3.5,3.0]*10;thickness=[1000/(4*n) for n in ns]
    r,t=reflectance_transmittance(ns,thickness,1000,n_in=1,n_out=1)
    ratio=(3.5/3.0)**20
    assert r==pytest.approx(((ratio-1)/(ratio+1))**2,abs=1e-12)
    assert r+t==pytest.approx(1,abs=1e-12)


def test_absorption_stable_and_energy_accounting():
    r,t=reflectance_transmittance([2+10j],[1e9],1000,n_in=1,n_out=1)
    assert np.isfinite([r,t]).all() and 0<=r<=1 and t==pytest.approx(0,abs=1e-14)
    assert r+t<1
    with pytest.raises(ValueError):reflectance_transmittance([2-1j],[100],1000)


def test_fp_constant_index_modes_and_fsr():
    out=fp_modes(length_m=.001,phase_index=3.5,group_index=3.6,wavelength_min_nm=970,wavelength_max_nm=990)
    assert len(out['wavelength_nm'])>10
    assert out['fsr_hz']==pytest.approx(299792458/(2*3.6*.001))
    for m,w in zip(out['orders'],out['wavelength_nm']):assert w==pytest.approx(2*3.5*.001/m*1e9)
    assert 'lasing_wavelength' not in out
