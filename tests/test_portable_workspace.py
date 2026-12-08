import json
import zipfile

import pytest

from backend.app.ai.complete import fallback_generation
from backend.app.design.band_sweep import SweepOptions, run_band_sweep
from backend.app.physics.core import simulate
from backend.app.physics.exploration import run_exploration
from backend.app.schemas import Project
from backend.app.storage.portable_workspace import PortableWorkspace, read_workspace, write_workspace
from native_app.window import MainWindow, create_app
from native_app.portable_workspace import save_package, recent_files, provenance_text


def test_selected_scan_and_figure_survive_moved_project_and_ctrl_s(tmp_path,monkeypatch):
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path/'data'))
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        p=w.doc.project
        w.doc.result=simulate(p);w.refresh()
        bundle=run_band_sweep('project',p,SweepOptions(parameter='thickness_nm',layer_indices=[1],points=3,start=6.,stop=10.))
        scan=w.scan_dialog();scan.restore_bundle(bundle,index=2)
        figure=w.figure_dialog()
        path=tmp_path/'project.epiwork.zip'
        save_package(w,path,scan,figure)
        moved=tmp_path/'moved'/'研究.epiwork.zip';moved.parent.mkdir();path.rename(moved)
        w.open_project_path(moved)
        binding=w.doc.portable_binding
        assert w.current_result() and w.doc.result['electrons'][0]==bundle['frames'][1]['result']['electrons'][0]
        # JSON preserves numerical values; in-memory domain tuples become lists.
        archived_bundle=json.loads(json.dumps(bundle))
        assert binding.scan.slider.value()==2 and binding.scan.bundle==archived_bundle
        assert binding.figure.spec==figure.spec
        assert binding.figure.assets==figure.assets
        record=provenance_text(w)
        assert '3/3' in record and bundle['frames'][2]['input_hash'] in record
        assert next(iter(figure.assets)) in record
        binding.scan.close();binding.figure.force_close=True;binding.figure.close()
        w.doc.edit_layer(1,thickness_nm=9.);w.refresh();w.save()
        saved=read_workspace(moved)
        assert saved.result is None and saved.value.structure.layers[1].thickness_nm==9.
        assert saved.sweep==archived_bundle and saved.frame==2 and saved.figure.spec==figure.spec
        assert recent_files()[0]==moved.resolve()
    finally:w.force_close=True;w.close();app.processEvents()


def test_generic_candidate_reopens_calculation_and_resaves(tmp_path,monkeypatch):
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path/'data'))
    p=fallback_generation('生成InAs/GaSb，10个周期','验收').exploration
    result=run_exploration(p)
    path=tmp_path/'通用.epiwork.zip'
    write_workspace(path,PortableWorkspace(p,result))
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        page=w.open_project_path(path)
        assert page.layer_table.rowCount()==20
        assert page.result==result and page.export_result_button.isEnabled()
        assert '归一误差' in page.summary.toPlainText()
        w.save();assert read_workspace(path).result==result
    finally:w.force_close=True;w.close();app.processEvents()


def test_package_rejects_changed_members_and_extra_paths_before_document_switch(tmp_path):
    path=tmp_path/'demo.epiwork.zip'
    write_workspace(path,PortableWorkspace(Project()))
    with zipfile.ZipFile(path) as archive:members={n:archive.read(n) for n in archive.namelist()}
    bad=tmp_path/'bad.epiwork.zip'
    with zipfile.ZipFile(bad,'w') as archive:
        for n,raw in members.items():archive.writestr(n,raw+b' ' if n=='input.json' else raw)
    with pytest.raises(ValueError,match='校验失败'):read_workspace(bad)
    with zipfile.ZipFile(path,'a') as archive:archive.writestr('../input.json',b'{}')
    with pytest.raises(ValueError,match='目录无效'):read_workspace(path)
