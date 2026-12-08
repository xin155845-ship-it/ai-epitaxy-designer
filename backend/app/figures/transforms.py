import numpy as np

HC_EV_NM=1239.8419843320026


def energy_to_wavelength(energies):
    array=np.asarray(energies,dtype=float)
    if array.ndim!=1 or not np.all(np.isfinite(array)) or np.any(array<=0):raise ValueError('Photon energies must be finite and positive')
    wavelength=HC_EV_NM/array;order=np.argsort(wavelength,kind='stable')
    return wavelength[order].tolist(),order.tolist()
