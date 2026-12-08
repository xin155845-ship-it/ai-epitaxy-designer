import threading
import time

import pytest
from PySide6 import QtCore as C, QtTest

from backend.app.ai.complete import fallback_generation
from backend.app.ai.settings import AISettingsStore, ProviderConfig
from native_app.window import MainWindow, create_app


def wait(app, condition):
    end=time.monotonic()+18
    while not condition() and time.monotonic()<end:
        app.processEvents()
        time.sleep(.005)
    assert condition()


@pytest.fixture
def sentence_window(tmp_path,monkeypatch):
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path/'data'))
    app=create_app()
    window=MainWindow(recovery_prompt=False)
    panel=window.ai_panel
    panel.settings=AISettingsStore(tmp_path/'settings.json')
    panel.reload_profiles()
    window.show();app.processEvents()
    try:
        yield app,window,panel
    finally:
        panel.cancel();panel.pool.waitForDone(5000)
        window.force_close=True;window.close();app.processEvents()


def test_actual_toolbar_builds_repeatedly_in_new_tabs_and_advanced_state_is_independent(sentence_window):
    app,window,panel=sentence_window
    panel.level.setCurrentIndex(panel.level.findData('L0'))
    panel.generation_target.setCurrentIndex(panel.generation_target.findData('blueprint'))
    panel.scope.setCurrentIndex(panel.scope.findData('selected'))
    panel.prompt.setPlainText('以前在高级助手里输入的内容')
    original=window.doc.project.model_dump()
    widget=window.tools.widgetForAction(window.sentence_action)
    QtTest.QTest.mouseClick(widget,C.Qt.MouseButton.LeftButton)
    dialog=panel.sentence_dialog
    assert dialog.isVisible() and panel.work is None and len(window.exploration_windows)==0
    dialog.prompt.setPlainText('10个周期的InAs/GaSb超晶格')
    QtTest.QTest.mouseClick(dialog.generate_button,C.Qt.MouseButton.LeftButton)
    first=window.active_exploration()
    wait(app,lambda:first and first.result and first.work is None)
    assert first.layer_table.rowCount()==20 and first.adopted and not dialog.isVisible()
    assert '本地候选' in first.generation_details and '10个周期' in first.generation_details
    window.sentence_action.trigger();app.processEvents()
    dialog.prompt.setPlainText('我想做个量子阱')
    QtTest.QTest.keyClick(dialog.prompt,C.Qt.Key.Key_Return,C.Qt.KeyboardModifier.ControlModifier)
    wait(app,lambda:window.active_exploration() is not first and window.active_exploration().result)
    assert window.active_exploration().layer_table.rowCount()>=3 and first.result
    assert window.doc.project.model_dump()==original and panel.level.currentData()=='L0'


@pytest.mark.parametrize('end_state',['success','failed','cancelled','stale'])
def test_async_single_sentence_releases_ui_and_applies_only_current_result(sentence_window, monkeypatch, end_state):
    app,window,panel=sentence_window
    profile=ProviderConfig(name='controlled',model='fixture',base_url='http://127.0.0.1:9/v1',auth_kind='none')
    panel.settings.profiles=[profile];panel.reload_profiles()
    panel.images=['private-image'];panel.sources=[{'id':'private-source'}]
    entered=threading.Event();release=threading.Event();calls=[]
    def provider(_profile,_project,text,**params):
        calls.append((text,params));entered.set();release.wait(6)
        if end_state=='failed':raise ValueError('服务返回503')
        return fallback_generation(text,'受控响应')
    monkeypatch.setattr(panel.assistant,'generate_complete',provider)
    window.sentence_action.trigger()
    dialog=panel.sentence_dialog
    assert not calls
    dialog.prompt.setPlainText('InAs/GaSb，2个周期');dialog.generate_button.click()
    wait(app,entered.is_set)
    assert dialog.busy and not dialog.generate_button.isEnabled()
    dialog.submit()
    if end_state=='cancelled':dialog.reject()
    if end_state=='stale':window.doc.edit_layer(0,thickness_nm=21);window.refresh()
    release.set();wait(app,lambda:panel.work is None and not dialog.busy)
    assert len(calls)==1
    _,params=calls[0]
    assert params['current_context']=={} and not params['images'] and not params['sources']
    if end_state in ('cancelled','stale'):
        assert not window.exploration_windows
        assert ('取消' if end_state=='cancelled' else '改变') in dialog.status.text()
    else:
        page=window.active_exploration()
        wait(app,lambda:page and page.result and page.work is None)
        assert page.adopted and page.layer_table.rowCount()==4
        if end_state=='failed':assert '503' in page.generation_details
