import pytest
from native_app.window import create_app,MainWindow

@pytest.fixture
def ai_window():
    app=create_app();w=MainWindow(recovery_prompt=False);w.show();app.processEvents()
    yield app,w
    w.force_close=True;w.close();w.pool.waitForDone(5000)

def test_native_one_click_entries_exist_and_unconfigured_does_not_mutate(ai_window):
    app,w=ai_window
    assert hasattr(w,'ai_panel'),'原生桌面需要AI助手入口'
    panel=w.ai_panel;before=w.doc.project.model_dump()
    panel.prompt.setPlainText('生成3个GaAs量子阱，各8nm')
    panel.generate_structure.click();app.processEvents()
    assert w.doc.project.model_dump()==before
    assert '配置' in panel.output.toPlainText()

def test_proposal_preview_apply_is_one_undo_and_obeys_staleness(ai_window):
    app,w=ai_window
    assert hasattr(w,'ai_panel'),'需要可审阅的原生结构提案'
    panel=w.ai_panel
    payload={'title':'fill','summary':'','operations':[{'op':'set_layer','layer_id':w.doc.project.structure.layers[1].id,'changes':{'thickness_nm':9}}],'questions':[],'assumptions':[],'sources':[]}
    panel.preview_payload(payload)
    assert panel.pending and w.doc.project.structure.layers[1].thickness_nm==8
    panel.apply_pending()
    assert w.doc.project.structure.layers[1].thickness_nm==9
    w.history(False);assert w.doc.project.structure.layers[1].thickness_nm==8
    panel.preview_payload(payload)
    w.doc.edit_layer(0,thickness_nm=21);w.refresh()
    with pytest.raises(ValueError):panel.apply_pending()
    assert w.doc.project.structure.layers[1].thickness_nm==8

def test_table_import_native_preview_and_apply(ai_window):
    app,w=ai_window
    assert hasattr(w,'ai_panel'),'需要层表导入预览'
    panel=w.ai_panel
    panel.preview_table('material,al_fraction,thickness_nm\nAlGaAs,0.3,20\nGaAs,0,8\nAlGaAs,0.3,20')
    assert len(panel.pending.candidate.structure.layers)==3
    panel.apply_pending()
    assert sum(l.thickness_nm for l in w.doc.project.structure.layers)==48

def test_switching_project_clears_selected_private_ai_attachments(ai_window):
    from native_app.model import Document
    from backend.app.design.search import template
    app,w=ai_window;panel=w.ai_panel
    panel.sources=[{'id':'private-source'}];panel.images=['private-image']
    w.doc=Document(template(2));w.refresh()
    assert panel.sources==[] and panel.images==[]

def test_explanation_report_uses_original_retrieved_sources(ai_window,monkeypatch):
    from types import SimpleNamespace
    from threading import Event
    from backend.app.fingerprints import TaskContext
    from PySide6 import QtWidgets
    import backend.app.ai.reporting as reporting
    app,w=ai_window;panel=w.ai_panel
    original=[{'id':'retrieved-source','title':'original','text':'evidence'}]
    panel._request_sources=original
    panel._request_context=TaskContext.create(w.doc.project,w.doc.session_id)
    panel.work=SimpleNamespace(cancelled=Event())
    panel._finished('AI knowledge','原始资料说明')
    panel.sources=[{'id':'other-source','title':'later'}]
    original[0]['title']='modified request list'
    sent={}
    def export(*args,**kwargs):sent.update(kwargs);return b'zip'
    monkeypatch.setattr(reporting,'export_report',export)
    monkeypatch.setattr(QtWidgets.QFileDialog,'getSaveFileName',lambda *a,**k:('',''))
    panel.export_report()
    assert sent['sources']==[{'id':'retrieved-source','title':'original','text':'evidence'}]

@pytest.mark.parametrize('filename',['settings.json','knowledge.sqlite3','audit.sqlite3'])
def test_optional_ai_data_corruption_keeps_native_editor_usable(tmp_path,monkeypatch,filename):
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path))
    target=tmp_path/'ai'/filename;target.parent.mkdir();target.write_bytes(b'corrupted original data')
    app=create_app();w=None
    try:
        w=MainWindow(recovery_prompt=False)
        assert len(w.doc.project.structure.layers)==3
        assert target.read_bytes()==b'corrupted original data'
        assert w.ai_panel.startup_warnings
        w.doc.edit_layer(1,thickness_nm=9);w.refresh()
        assert w.doc.project.structure.layers[1].thickness_nm==9
    finally:
        if w:w.force_close=True;w.close();w.pool.waitForDone(5000)
