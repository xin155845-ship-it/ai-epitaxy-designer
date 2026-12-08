import io,zipfile,csv
import numpy as np
from backend.app.schemas import Project
from backend.app.physics.core import simulate
from backend.app.exports import export_bundle

def test_csv_values_match_original_arrays_exactly():
    p=Project();p.config.grid_scheme='aligned_fv';r=simulate(p)
    z=zipfile.ZipFile(io.BytesIO(export_bundle(r)));rows=list(csv.DictReader(io.StringIO(z.read('bands.csv').decode('utf-8-sig'))))
    assert [float(x['Ec_eV']) for x in rows]==r['ec_ev']
    assert [float(x['integration_weight_nm']) for x in rows]==r['integration_weights_nm']
    svg=z.read('bands.svg').decode();assert 'aligned_fv' in svg and '域检查' in svg

def test_probability_integrals_use_grid_weights():
    p=Project();p.config.grid_scheme='aligned_fv';p.structure.layers[1].thickness_nm=8.13;r=simulate(p)
    for state in r['electrons']+r['holes']:
        assert abs(np.sum(np.array(state['density_per_nm'])*r['integration_weights_nm'])-1)<1e-9
