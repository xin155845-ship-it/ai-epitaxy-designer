"""Final review regressions: energy references, scan provenance and layer changes."""
import copy
import csv
import io
import json
import zipfile

import numpy as np
import pytest

from backend.app.comparison import ComparisonEntry, compare_results
from backend.app.design.search import scan, template
from backend.app.exports import export_bundle
from backend.app.physics.core import simulate
from backend.app.schemas import ParameterScan


def device(mode='equilibrium_sp'):
    p=template()
    p.config.grid_scheme='aligned_fv'
    p.config.dz_nm=.3
    p.config.refine_check=False
    p.config.domain_check=False
    p.config.heavy_holes=False
    p.electrostatics.mode=mode
    return p


def exported_rows(result, name):
    with zipfile.ZipFile(io.BytesIO(export_bundle(result))) as bundle:
        return list(csv.DictReader(io.StringIO(bundle.read(name).decode('utf-8-sig'))))


def test_shifted_fixed_fermi_history_and_csv_use_display_reference(monkeypatch):
    from backend.app.physics import device as adapter
    original=adapter.solve_self_consistent
    captured=[]
    def capture(*args,**kwargs):
        solution=original(*args,**kwargs)
        captured.append((solution,copy.deepcopy(solution.iteration_history)))
        return solution
    monkeypatch.setattr(adapter,'solve_self_consistent',capture)
    p=device()
    p.config.energy_shift_ev=.4
    p.electrostatics.fermi_level_ev=1.42
    r=simulate(p)
    e=r['electrostatics']
    assert e['converged']
    assert e['fermi_level_ev']==pytest.approx(1.82)
    assert all(row['fermi_level_ev']==pytest.approx(1.82) for row in e['iteration_history'])
    assert all(float(row['fermi_level_ev'])==pytest.approx(1.82) for row in exported_rows(r,'convergence.csv'))
    assert [float(row['energy_ev']) for row in exported_rows(r,'subbands.csv')]==e['subband_energies_ev']
    solution,before=captured[0]
    assert solution.iteration_history==before
    assert all(row['fermi_level_ev']==1.42 for row in before)


def test_sp_scan_reports_current_solver_and_material_metadata_per_point():
    p=device()
    options=ParameterScan(layer_id=p.structure.layers[1].id,start=8,stop=9,points=2)
    report=scan(p,options,lambda *_:None,lambda:False)
    assert report['solver_version']=='fv-bdd-sp-1.2'
    assert report['material_version']=='nsm-300k-1.0'
    assert report['material_set_id']==p.material_set_id
    assert len(report['points'])==2
    for point in report['points']:
        assert point['status']=='succeeded'
        assert point['solver_version']==report['solver_version']
        assert point['material_version']==report['material_version']
        assert point['material_set_id']==p.material_set_id
        assert point['metrics']['self_consistency']['converged'] is True


@pytest.mark.parametrize('doping',[
    {'donors_cm3':1e16}, {'acceptors_cm3':1e16},
    {'doping_type':'n','doping_cm3':1e16},
])
def test_comparison_detects_doping_only_layer_changes(doping):
    p=device('external_potential')
    a=simulate(p)
    q=p.model_copy(deep=True)
    for field,value in doping.items():
        setattr(q.structure.layers[1],field,value)
    b=simulate(q)
    entries=[ComparisonEntry(p.id,1,'a','A',a),ComparisonEntry(p.id,2,'b','B',b)]
    report=compare_results(entries)
    changes=report['layer_differences'][1]['changes']
    assert len(changes)==1
    assert changes[0]['layer']==2
    for field,value in doping.items():
        assert changes[0]['compared'][field]==value
        assert changes[0]['reference'][field]!=value


def test_comparison_defaults_missing_old_doping_fields_without_false_changes():
    p=device('external_potential')
    r=simulate(p)
    old=copy.deepcopy(r)
    for layer in old['input_snapshot']['structure']['layers']:
        for field in ('donors_cm3','acceptors_cm3','doping_type','doping_cm3'):
            layer.pop(field,None)
    entries=[ComparisonEntry(p.id,1,'old','Old',old),ComparisonEntry(p.id,2,'new','New',r)]
    assert compare_results(entries)['layer_differences'][1]['changes']==[]


@pytest.mark.parametrize('shift',[0.,.4])
def test_zero_fixed_density_has_no_finite_exported_fermi_level(shift,monkeypatch):
    from backend.app.physics import device as adapter
    original=adapter.solve_self_consistent
    captured=[]
    def capture(*args,**kwargs):
        solution=original(*args,**kwargs)
        captured.append((solution,copy.deepcopy(solution.iteration_history)))
        return solution
    monkeypatch.setattr(adapter,'solve_self_consistent',capture)
    p=device()
    p.config.energy_shift_ev=shift
    p.electrostatics.fermi_mode='fixed_sheet_density'
    p.electrostatics.sheet_density_cm2=0.
    r=simulate(p)
    e=r['electrostatics']
    assert e['converged'] and e['sheet_density_cm2']==0.
    assert not np.any(e['electron_density_cm3'])
    assert not np.any(e['volume_charge_c_m3'])
    assert e['hole_density_cm3'] is None
    assert e['fermi_level_ev'] is None
    assert e['fermi_status']=='zero_density_limit'
    assert all(row['fermi_level_ev'] is None for row in e['iteration_history'])
    assert all(row['fermi_level_ev']=='' for row in exported_rows(r,'convergence.csv'))
    assert any('零面密度' in warning and '有限' in warning and 'EF' in warning for warning in r['warnings'])
    with zipfile.ZipFile(io.BytesIO(export_bundle(r))) as bundle:
        assert json.loads(bundle.read('result.json'))['electrostatics']['fermi_level_ev'] is None
    solution,before=captured[0]
    assert np.isfinite(solution.fermi_level_ev)
    assert solution.iteration_history==before
    assert all(np.isfinite(row['fermi_level_ev']) for row in before)


def test_native_history_fermi_column_identifies_display_reference():
    from native_app.window import create_app, MainWindow
    app=create_app()
    window=MainWindow(recovery_prompt=False)
    try:
        p=device()
        p.config.energy_shift_ev=.4
        r=simulate(p)
        window.show_device_results(r)
        table=window.convergence_table
        columns={table.horizontalHeaderItem(i).text():i for i in range(table.columnCount())}
        ef_columns=[(label,index) for label,index in columns.items() if label.startswith('EF')]
        assert len(ef_columns)==1
        label,index=ef_columns[0]
        assert '显示参考' in label
        assert float(table.item(0,index).text())==pytest.approx(1.82)
    finally:
        window.force_close=True
        window.close()
        window.pool.waitForDone(5000)
        app.processEvents()
