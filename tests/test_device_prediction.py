import time
import pytest
from PySide6 import QtWidgets as W
from native_app.window import MainWindow,create_app
from backend.app.ai.complete import fallback_generation
from backend.app.physics.exploration import run_exploration


def test_prediction_uses_visible_generic_structure_and_current_bands():
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        page=w.show_exploration(fallback_generation('InAs/GaSb2周期','QA').exploration)
        page.result=run_exploration(page.read_value())
        context=w.performance_context()
        assert context['kind']=='exploration'
        assert len(context['input']['layers'])==4
        assert context['input']['layers'][0]['material']=='InAs'
        assert context['simulation']['ec_ev'] and context['simulation']['ev_ev']
        assert context['simulation']['input_hash']==page.result['input_hash']
        assert 'AlGaAs' not in str(context)
        assert page.ai_performance_button.accessibleName()=='AI结构与结果综合分析'
        page.ai_performance_button.click()
        dialog=w.performance_windows[-1]
        assert dialog.context['input']==context['input'] and dialog.context['workspace_id']==context['workspace_id'] and dialog.isVisible()
        assert dialog.context['analysis_region']['key'] in {'project','bands','structure'}
        page.layer_table.item(0,1).setText('7')
        dialog.check_freshness()
        assert not dialog.is_current() and '已改变' in dialog.status.text()
        assert w.performance_context()['simulation'] is None
    finally:w.force_close=True;w.close();app.processEvents()


def test_normal_round_button_and_stale_tab_switch():
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        assert w.ai_performance_button.width()==w.ai_performance_button.height()
        w.ai_performance_button.click();dialog=w.performance_windows[-1]
        assert dialog.context['kind']=='project'
        w.show_exploration(fallback_generation('InAs/GaSb','QA').exploration)
        assert not dialog.is_current()
        dialog.check_freshness();assert not dialog.export_button.isEnabled()
    finally:w.force_close=True;w.close();app.processEvents()


def test_estimate_contract_is_finite_bounded_and_separate_from_physics():
    from backend.app.performance.device_prediction import DeviceReport,local_observations
    data={'summary':'候选','device_type':'激光器','metrics':[{'name':'候选发光波段','value':900,'unit':'nm','basis':'假设','assumptions':['未校准']}],'missing_inputs':['腔长'],'next_steps':['验证增益']}
    assert DeviceReport.model_validate(data).metrics[0].value==900
    with pytest.raises(ValueError):DeviceReport.model_validate(data|{'metrics':[data['metrics'][0]|{'value':float('nan')}]})
    with pytest.raises(ValueError):DeviceReport.model_validate(data|{'metrics':[data['metrics'][0]|{'lower':1000,'upper':500}]})
    with pytest.raises(ValueError):DeviceReport.model_validate(data|{'metrics':[data['metrics'][0]|{'value':None,'lower':10,'upper':20,'assumptions':[]}]})
    context={'input':{'layers':[]},'simulation':{'transition':{'energy_ev':1.5,'wavelength_nm':826.56}}}
    observations=local_observations(context)
    assert '本机' in observations and '激射' in observations and '826.' in observations


def test_native_prediction_real_http_stream_export_and_stale(tmp_path):
    from native_app.prediction_selftest import run_prediction_selftest
    report=run_prediction_selftest(create_app(),tmp_path/'acceptance.json')
    assert report['success'] and report['request_count']==1
    assert report['stream_before_completion'] and report['stale_export_blocked']


@pytest.mark.parametrize('action',['cancel','edit','switch'])
def test_inflight_prediction_cancel_or_input_change_never_adopts(tmp_path,monkeypatch,action):
    import threading
    from types import SimpleNamespace
    from backend.app.ai.settings import AISettingsStore,ProviderConfig
    from backend.app.ai.providers import AIClient
    app=create_app();w=MainWindow(recovery_prompt=False);release=threading.Event();entered=threading.Event();d=None
    data={'summary':'候选','device_type':'通用','metrics':[{'name':'限制','basis':'需要多带','assumptions':[]}], 'missing_inputs':[], 'next_steps':[]}
    def generate(*args,**kwargs):entered.set();release.wait(8);return SimpleNamespace(data=data)
    monkeypatch.setattr(AIClient,'generate',generate)
    def wait(predicate):
        end=time.monotonic()+12
        while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.003)
        assert predicate()
    try:
        settings=AISettingsStore(tmp_path/'settings.json');settings.profiles=[ProviderConfig(name='test',base_url='http://127.0.0.1:9/v1',model='fixture',auth_kind='none')]
        w.ai_panel.settings=settings;w.ai_panel.reload_profiles()
        page=w.show_exploration(fallback_generation('InAs/GaSb','QA').exploration)
        d=w.ai_performance_dialog();d.start();wait(entered.is_set)
        if action=='cancel':d.cancel()
        elif action=='edit':page.layer_table.item(0,1).setText('6')
        else:w.project_tabs.setCurrentIndex(0)
        d.check_freshness();release.set();wait(lambda:d._work is None and not d._pool.activeThreadCount())
        assert d.report is None and not d.export_button.isEnabled()
        assert w.ai_panel.run_controller.subscribe(d._run)[-1].payload['status'] in {'cancelled','stale'}
    finally:
        release.set()
        if d:d._pool.waitForDone(12000)
        w.force_close=True;w.close();app.processEvents()
