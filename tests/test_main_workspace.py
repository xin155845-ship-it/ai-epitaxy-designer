import time
import pytest
from PySide6 import QtCore as C,QtWidgets as W
from PySide6 import QtGui as G
from native_app.window import MainWindow,create_app
from backend.app.ai.complete import fallback_generation


def wait(app,predicate):
    end=time.monotonic()+12
    while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.003)
    assert predicate()


def test_ai_generic_candidate_is_visible_in_main_workspace_and_toolbar_runs_it(tmp_path,monkeypatch):
    app=create_app();w=MainWindow(recovery_prompt=False);w.show()
    try:
        before=w.doc.project.model_dump();p=w.ai_panel
        p.prompt.setPlainText('InAs/GaSb10周期');p.local_candidate()
        editor=w.active_exploration()
        assert editor is not None
        assert not editor.isWindow() and w.project_tabs.currentWidget() is editor
        assert editor.layer_table.rowCount()==20 and editor.layer_table.item(0,0).text()=='InAs'
        assert editor.layer_table.isVisible() and editor.plot.isVisible() and editor.ai_performance_button.isVisible()
        normal_only=[a for a in w.findChildren(G.QAction) if a.property('normal_only')]
        assert normal_only and all(not a.isEnabled() for a in normal_only)
        assert editor.plot.listDataItems(), '尚未计算时也要显示候选材料带边'
        assert not editor.adopted and w.doc.project.model_dump()==before
        w.run_action.trigger();wait(app,lambda:editor.work is None and editor._pool.activeThreadCount()==0)
        assert editor.adopted and editor.result and len(editor.result['input_snapshot']['layers'])==20
        path=tmp_path/'主项目.epiexplore.json';monkeypatch.setattr(W.QFileDialog,'getSaveFileName',lambda *a,**k:(str(path),''))
        w.save();assert path.exists()
        assert 'InAs' in path.read_text(encoding='utf-8') and w.doc.project.model_dump()==before
        editor.layer_table.item(0,1).setText('6')
        assert editor.result is None
        w.calculate();wait(app,lambda:editor.work is None and editor._pool.activeThreadCount()==0)
        assert editor.result['input_snapshot']['layers'][0]['thickness_nm']==6
        w.project_tabs.setCurrentIndex(0);assert w.active_exploration() is None
        assert w.doc.project.model_dump()==before
    finally:w.force_close=True;w.close();app.processEvents()


def test_new_generation_uses_generic_context_and_knowledge_scope(tmp_path,monkeypatch):
    import threading
    from backend.app.ai.settings import AISettingsStore,ProviderConfig
    app=create_app();w=MainWindow(recovery_prompt=False);entered=threading.Event();release=threading.Event();captured={}
    try:
        page=w.show_exploration(fallback_generation('InAs/GaSb','QA').exploration)
        panel=w.ai_panel;settings=AISettingsStore(tmp_path/'settings.json')
        settings.profiles=[ProviderConfig(name='QA',base_url='http://127.0.0.1:9/v1',model='fixture',auth_kind='none')]
        panel.settings=settings;panel.reload_profiles();panel.use_memory.setChecked(True);panel.retrieve_sources.setChecked(True)
        keys=[];monkeypatch.setattr(panel.knowledge,'get_memory',lambda key:(keys.append(key) or {}))
        monkeypatch.setattr(panel.knowledge,'search',lambda text,project_id,limit:(keys.append(project_id) or []))
        def generate(*args,**kwargs):captured.update(kwargs);entered.set();release.wait(5);return fallback_generation('InAs/GaSb','QA')
        monkeypatch.setattr(panel.assistant,'generate_complete',generate)
        panel.prompt.setPlainText('当前结构改成3周期');panel.request('create');wait(app,entered.is_set)
        assert keys==[page.workspace_id,page.workspace_id]
        assert captured['current_context']['input']['layers'][0]['material']=='InAs'
        assert 'AlGaAs' not in str(captured['current_context'])
        panel.cancel();release.set();wait(app,lambda:panel.work is None and not panel.pool.activeThreadCount())
    finally:
        release.set();w.ai_panel.pool.waitForDone(12000);w.force_close=True;w.close();app.processEvents()


def test_open_saved_generic_project_activates_main_page(tmp_path):
    app=create_app();w=MainWindow(recovery_prompt=False);w.show()
    try:
        value=fallback_generation('InAs/GaSb3周期','QA').exploration
        path=tmp_path/'saved.json';path.write_text(value.model_dump_json(),encoding='utf-8')
        editor=w.open_project_path(path)
        assert w.active_exploration() is editor and not editor.isWindow()
        assert editor.read_value()==value and w.project_tabs.count()==2
    finally:w.force_close=True;w.close();app.processEvents()


def test_workspace_tab_close_can_cancel_and_keep_unsaved_values(monkeypatch):
    app=create_app();w=MainWindow(recovery_prompt=False);w.show()
    try:
        editor=w.show_exploration(fallback_generation('InAs/GaSb2周期','QA').exploration)
        editor.layer_table.item(0,1).setText('7')
        monkeypatch.setattr(W.QMessageBox,'question',lambda *a,**k:W.QMessageBox.StandardButton.Cancel)
        w.close_workspace(editor)
        assert w.active_exploration() is editor and editor.read_value().layers[0].thickness_nm==7
        monkeypatch.setattr(W.QMessageBox,'question',lambda *a,**k:W.QMessageBox.StandardButton.Discard)
        w.close_workspace(editor);app.processEvents()
        assert w.active_exploration() is None
    finally:w.force_close=True;w.close();app.processEvents()


def test_hidden_normal_save_and_cancel_main_close_preserve_generic(monkeypatch):
    app=create_app();w=MainWindow(recovery_prompt=False);w.show()
    try:
        w.doc.edit_layer(1,thickness_nm=9)
        page=w.show_exploration(fallback_generation('InAs/GaSb','QA').exploration)
        saved=[];monkeypatch.setattr(w,'save_normal_project',lambda:saved.append('normal'))
        monkeypatch.setattr(W.QMessageBox,'question',lambda *a,**k:W.QMessageBox.StandardButton.Save)
        assert w.confirm_leave() and saved==['normal']
        page.layer_table.item(0,1).setText('8')
        monkeypatch.setattr(w,'confirm_leave',lambda:False)
        w.close();app.processEvents()
        assert not getattr(page,'_plots_closed',False) and w.active_exploration() is page
        assert page.read_value().layers[0].thickness_nm==8
    finally:w.force_close=True;w.close();app.processEvents()
