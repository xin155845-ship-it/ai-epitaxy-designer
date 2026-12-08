"""Plot geometry stays independent of Qt and uses actual physical boundaries."""
import numpy as np

def domain(result):return result.get('domain_nm') or (0.,result['z_nm'][-1])

def band_curve(result,key):
    if result.get('band_plot_z_nm') and result.get('band_plot_'+key):
        return np.asarray(result['band_plot_z_nm']),np.asarray(result['band_plot_'+key])
    if result.get('grid_scheme')=='aligned_fv':
        f=np.asarray(result['grid_faces_nm']);return np.column_stack([f[:-1],f[1:]]).ravel(),np.repeat(result[key],2)
    return np.asarray(result['z_nm']),np.asarray(result[key])
