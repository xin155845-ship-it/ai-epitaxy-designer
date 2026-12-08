import csv,io,json,zipfile
import numpy as np
import pytest
from backend.app.design.search import template
from backend.app.physics.core import simulate
from backend.app.exports import export_bundle


def result():
    p=template();p.config.grid_scheme='aligned_fv';p.config.heavy_holes=False;p.config.refine_check=False;p.config.dz_nm=.2
    p.electrostatics.mode='equilibrium_sp';p.electrostatics.fermi_mode='fixed_sheet_density'
    return simulate(p)


def test_sp_exports_actual_fields_occupations_and_no_fake_holes():
    r=result();z=zipfile.ZipFile(io.BytesIO(export_bundle(r)))
    assert {'electrostatics.csv','interfaces.csv','subbands.csv','convergence.csv'}<=set(z.namelist())
    rows=list(csv.DictReader(io.StringIO(z.read('electrostatics.csv').decode('utf-8-sig'))))
    assert len(rows)==len(r['z_nm']) and 'hole_density_cm3' not in rows[0]
    assert [float(v['potential_v']) for v in rows]==r['electrostatics']['potential_v']
    assert 'Schrödinger' in z.read('bands.svg').decode()
    assert '未自洽带边模型 / GaAs' not in z.read('bands.svg').decode()
    assert json.loads(z.read('result.json'))['electrostatics']==r['electrostatics']


def test_nonconverged_can_only_export_explicit_diagnostic_bundle():
    from backend.app.exports import export_diagnostic_bundle
    r=result();r['electrostatics']['converged']=False;r['diagnostics']['self_consistency']['converged']=False
    with pytest.raises(ValueError,match='自洽'):export_bundle(r)
    z=zipfile.ZipFile(io.BytesIO(export_diagnostic_bundle(r)))
    assert json.loads(z.read('diagnostic.json'))['electrostatics']['converged'] is False
    assert 'bands.svg' not in z.namelist()


def test_continuous_band_plot_keeps_abrupt_material_jumps_exact():
    from backend.app.band_data import band_curve
    r=result();x,y=band_curve(r,'ec_ev');faces=np.array(r['grid_faces_nm'])
    assert len(x)==2*len(r['z_nm'])
    assert abs(y[1]-y[0])>0  # physical potential changes inside a constant-material cell
    j=np.where(np.isclose(faces,20))[0][0]
    assert x[2*j-1]==x[2*j]==20
    assert y[2*j]-y[2*j-1]==pytest.approx(-.79*.3,abs=1e-10)


def test_comparison_reports_potential_and_sheet_density_without_zero_fills():
    from backend.app.comparison import ComparisonEntry,compare_results
    r=result();s=result();s['electrostatics']['sheet_density_cm2']*=2
    entries=[ComparisonEntry('a',1,'a','A',r),ComparisonEntry('b',1,'b','B',s)]
    report=compare_results(entries)
    assert report['differences'][1]['sheet_density_delta_cm2']==pytest.approx(1e11)
    assert report['entries'][0]['electrostatic_mode']=='equilibrium_sp'
    s['electrostatics']['converged']=False
    with pytest.raises(ValueError,match='自洽'):compare_results(entries)
