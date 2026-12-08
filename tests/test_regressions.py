import io
import csv
import zipfile
import numpy as np
from backend.app.physics.core import simulate,solve_1d,input_hash,KINETIC
from backend.app.schemas import Project
from backend.app.exports import export_bundle

def test_export_matches_solver_exactly():
    r=simulate(Project());z=zipfile.ZipFile(io.BytesIO(export_bundle(r)))
    rows=list(csv.DictReader(io.StringIO(z.read('bands.csv').decode('utf-8-sig'))))
    assert np.allclose([float(a['Ec_eV']) for a in rows],r['ec_ev'],rtol=0,atol=0)
    assert '未自洽' in z.read('bands.svg').decode()
    assert '目标' in z.read('bands.svg').decode()
    assert r['input_hash'] in z.read('report.md').decode()
    assert 'SOURCES.md' in z.namelist()

def test_domain_and_grid_are_independent_checks():
    p=Project();p.config.dz_nm=.1;a=simulate(p)
    p.structure.layers[0].thickness_nm=30;p.structure.layers[-1].thickness_nm=30;b=simulate(p)
    assert abs(a['electrons'][0]['energy_ev']-b['electrons'][0]['energy_ev'])<.0001
    p.config.dz_nm=.05;c=simulate(p)
    assert abs(b['electrons'][0]['energy_ev']-c['electrons'][0]['energy_ev'])<.001
    assert input_hash(p)!=a['input_hash']

def test_kinetic_unit_conversion():
    assert abs(KINETIC-.0380998212)<1e-8

def test_variable_mass_finite_well_ben_daniel_duke():
    from scipy.optimize import brentq
    mass_w=.063;mass_b=.09;V=.237;half_width=4.
    def f(e):
        k=np.sqrt(e*mass_w/KINETIC);kappa=np.sqrt((V-e)*mass_b/KINETIC)
        return k/mass_w*np.tan(k*half_width)-kappa/mass_b
    upper=min(V,KINETIC/mass_w*(np.pi/2/half_width)**2)
    exact=brentq(f,1e-10,upper-1e-10)
    z=np.linspace(-30,30,6001);v=np.where(abs(z)<half_width,0.,V);m=np.where(abs(z)<half_width,mass_w,mass_b)
    e,_=solve_1d(z,v,m,3)
    assert abs(e[0]-exact)<.0002


def test_search_barriers_and_adoption_preserve_user_config():
    from backend.app.design.search import search
    from backend.app.schemas import SearchOptions
    p=Project()
    r=search(p,SearchOptions(samples=2,barrier_range=(18,22)),lambda *_:None,lambda:False)
    assert r['candidates']
    for c in r['candidates']:
        assert c['project']['config']['refine_check'] is True
        assert all(18<=l['thickness_nm']<=22 for l in c['project']['structure']['layers'] if l['material']=='AlGaAs')

def test_svg_includes_actual_convergence_state():
    from backend.app.exports import svg_plot
    p=Project();p.config.refine_check=False
    r=simulate(p)
    assert '收敛未确认' in svg_plot(r)

def test_interface_diagnostic_uses_effective_grid_face():
    r=simulate(Project())
    assert r['diagnostics']['interface_snap_max_nm']>0
    assert r['diagnostics']['interface_snap_max_nm']<=r['diagnostics']['actual_dz_nm']/2+1e-10

def test_duplicate_layer_ids_are_rejected_before_solving():
    from backend.app.schemas import Project
    from backend.app.physics.core import simulate
    import pytest
    p=Project();p.structure.layers[1].id=p.structure.layers[0].id
    with pytest.raises(ValueError,match='ID'):simulate(p)
