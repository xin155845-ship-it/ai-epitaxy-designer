import json
from types import SimpleNamespace

import pytest

from backend.app.ai.complete import fallback_generation
from backend.app.performance.analysis_service import local_report
from backend.app.performance.evidence import compare_claims
from backend.app.performance.region_context import build_analysis_request


def material_project(marker):
    p=fallback_generation('InAs/GaSb 2周期','offline').exploration
    p.materials[0].field_evidence['gap_ev'].source=marker
    return p


def test_unstructured_overflow_preserves_exportable_report():
    rows=[dict(name='总厚度',unit='nm',value=48)]
    claims=compare_claims(None,rows,'总厚度：'+'9'*310+'nm\n总厚度：48nm')
    assert len(claims)==1 and claims[0]['value']==48
    json.dumps(claims,allow_nan=False)


def test_empty_import_and_damaged_failed_frame_are_bound_to_own_snapshot():
    from PySide6 import QtWidgets as W
    from native_app.analysis_regions import sweep_context_provider
    from native_app.window import create_app
    app=create_app()
    w=W.QWidget()
    try:
        w.slider=W.QSlider(w)
        w.context=SimpleNamespace(value=material_project('ORIGINAL-WORKSPACE'))
        imported=material_project('IMPORTED-ONLY').model_dump(mode='json')
        w.bundle=dict(kind='exploration',input_snapshot=imported,options={},frames=[],warnings=[])
        w.frames=w.bundle['frames']
        provide=sweep_context_provider(w)
        assert provide.local_materials()[0]['field_evidence']['gap_ev']['source']=='IMPORTED-ONLY'
        assert 'IMPORTED-ONLY' not in json.dumps(build_analysis_request(provide()))
        damaged=material_project('DAMAGED-FRAME').model_dump(mode='json')
        damaged['materials'][0]['field_evidence']='broken'
        w.frames.append(dict(index=0,value=1.,input_snapshot=damaged,status='failed',error='test',result=None))
        evidence=provide.local_materials()
        assert all(m['material']!=damaged['materials'][0]['material'] for m in evidence)
        assert local_report(provide(),'auto').metrics
        assert damaged['materials'][0]['field_evidence']=='broken'
        damaged['materials']=[None]
        assert provide.local_materials()==[] and local_report(provide(),'auto').metrics
    finally:
        w.close()
        app.processEvents()


def test_grid_uses_selected_frame_with_detached_local_materials(tmp_path):
    from backend.app.design.band_sweep import SweepOptions
    from backend.app.design.sweep_grid import SweepGrid
    from native_app.dialogs.sweep_grid import SweepGridDialog
    x=SweepOptions(parameter='thickness_nm',layer_indices=[0],start=3.,stop=4.,points=2)
    y=SweepOptions(parameter='thickness_nm',layer_indices=[1],start=3.,stop=4.,points=2)
    y=y.model_copy(update={'parameter':'donors_cm3','start':1e13,'stop':1e14})
    grid=SweepGrid(tmp_path,'exploration',material_project('PRIVATE-GRID-SOURCE'),x,y)
    grid.compute()
    grid.selected=3
    window=SimpleNamespace(grid=grid,_closed=lambda:False,_analysis_identity='grid')
    provide=SweepGridDialog.selected_band_provider(window)
    payload=provide()
    materials=provide.local_materials()
    assert materials[0]['field_evidence']['gap_ev']['source']=='PRIVATE-GRID-SOURCE'
    materials[0]['field_evidence']['gap_ev']['source']='edited local copy'
    assert provide.local_materials()[0]['field_evidence']['gap_ev']['source']=='PRIVATE-GRID-SOURCE'
    assert 'PRIVATE-GRID-SOURCE' not in json.dumps(build_analysis_request(payload))
    grid.selected=2
    with pytest.raises(ValueError,match='切换'):
        provide.local_materials()
