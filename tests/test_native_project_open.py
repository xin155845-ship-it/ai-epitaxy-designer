"""Regression for opening a saved exploration JSON through the ordinary File menu."""
import json
import time
import pytest
from PySide6 import QtWidgets as W
from native_app.window import MainWindow,create_app
from backend.app.ai.complete import fallback_generation
from backend.app.schemas import Project


@pytest.mark.parametrize('suffix',['.epiexplore.json','.json'])
def test_file_open_routes_saved_exploration_and_preserves_every_parameter(tmp_path,monkeypatch,suffix):
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        candidate=fallback_generation('InAs/GaSb10周期','测试').exploration
        candidate.materials[0].gap_ev=.37;candidate.layers[0].donors_cm3=1e16
        candidate.layers[0].sheet_density_cm2=2e9;candidate.right_potential_v=.12
        path=tmp_path/('用户保存的项目'+suffix);path.write_text(candidate.model_dump_json(indent=2),encoding='utf-8-sig')
        original_bytes=path.read_bytes()
        w.doc.edit_layer(1,thickness_nm=9);before=w.doc.project.model_dump();session=w.doc.session_id
        monkeypatch.setattr(W.QFileDialog,'getOpenFileName',lambda *a,**k:(str(path),''))
        monkeypatch.setattr(w,'confirm_leave',lambda:pytest.fail('打开独立探索窗口不应要求丢弃主项目'))
        w.open_file()
        assert len(w.exploration_windows)==1
        dialog=w.exploration_windows[-1]
        assert dialog.isVisible() and dialog.read_value()==candidate
        assert w.doc.project.model_dump()==before and w.doc.session_id==session
        assert path.read_bytes()==original_bytes
        dialog.start();end=time.monotonic()+10
        while (dialog.work is not None or dialog._pool.activeThreadCount()) and time.monotonic()<end:app.processEvents();time.sleep(.003)
        assert dialog.result and dialog.result['input_snapshot']==candidate.model_dump(mode='json')
        dialog.close()
    finally:w.force_close=True;w.close();app.processEvents()


@pytest.mark.parametrize('version',['1.0','1.1','1.2'])
def test_file_open_keeps_ordinary_project_migrations(tmp_path,monkeypatch,version):
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        project=Project(name='普通已保存项目');data=project.model_dump(mode='json');data['schema_version']=version
        path=tmp_path/'项目.json';path.write_text(json.dumps(data),encoding='utf-8')
        monkeypatch.setattr(W.QFileDialog,'getOpenFileName',lambda *a,**k:(str(path),''))
        w.open_file()
        assert w.doc.project.name==project.name and w.doc.project.schema_version=='1.2'
        assert not w.exploration_windows
    finally:w.force_close=True;w.close();app.processEvents()


def test_file_open_recovers_inputs_from_exploration_result_without_trusting_old_results(tmp_path,monkeypatch):
    from backend.app.physics.exploration import run_exploration
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        candidate=fallback_generation('InAs/GaSb3周期','测试').exploration
        result=run_exploration(candidate)
        path=tmp_path/'导出的结果.json';path.write_text(json.dumps(result),encoding='utf-8')
        monkeypatch.setattr(W.QFileDialog,'getOpenFileName',lambda *a,**k:(str(path),''))
        w.open_file();dialog=w.exploration_windows[-1]
        assert dialog.read_value()==candidate and dialog.result is None
        assert not dialog.export_result_button.isEnabled()
        dialog.close()
    finally:w.force_close=True;w.close();app.processEvents()


@pytest.mark.parametrize('body',[
    '{"format":"epitaxy-exploration-99"}',
    '{"format":"epitaxy-exploration-1","layers":[]}',
    '{"format":"epitaxy-exploration-1","format":"epitaxy-exploration-99"}',
])
def test_invalid_project_does_not_modify_open_document_and_has_clear_error(tmp_path,monkeypatch,body):
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        before=w.doc.project.model_dump();path=tmp_path/'坏项目.json';path.write_text(body,encoding='utf-8')
        monkeypatch.setattr(W.QFileDialog,'getOpenFileName',lambda *a,**k:(str(path),''))
        with pytest.raises(ValueError) as error:w.open_file()
        assert 'pydantic.dev' not in str(error.value)
        assert w.doc.project.model_dump()==before and not w.exploration_windows
    finally:w.force_close=True;w.close();app.processEvents()


def test_valid_saved_exploration_above_two_mb_can_reopen(tmp_path):
    from native_app.dialogs.exploration import ExplorationDialog
    app=create_app();w=MainWindow(recovery_prompt=False);dialog=None;reopened=None
    try:
        value=fallback_generation('InAs/GaSb2周期','测试').exploration
        value.assumptions=['假设'*2000]*200
        dialog=ExplorationDialog(w,value);path=tmp_path/'资料说明较多.epiexplore.json';dialog.save_project(path)
        assert path.stat().st_size>2_000_000
        reopened=ExplorationDialog.from_path(w,path)
        assert reopened.read_value()==value
    finally:
        for item in (reopened,dialog):
            if item:item.close()
        w.force_close=True;w.close();app.processEvents()
