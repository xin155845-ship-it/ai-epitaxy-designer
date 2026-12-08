import json
import threading

import httpx
import pytest

from backend.app.ai.providers import AIClient
from backend.app.ai.settings import ProviderConfig
from backend.app.performance import device_prediction as prediction
from backend.app.schemas import Project


def context(result=None):
    return prediction.context_payload('project', 'qa', Project(), result)


def service():
    from backend.app.performance import analysis_service
    return analysis_service


def profile():
    return ProviderConfig(name='local fixture', base_url='http://127.0.0.1:9/v1',
                          model='fixture', auth_kind='none', max_retries=0, output_mode='text')


def test_no_api_produces_finite_structural_report_with_derived_widths():
    result = service().analyze(context(), device_type='detector')
    assert result.source == 'local' and result.reason == 'unconfigured'
    metrics = {m.name: m for m in result.report.metrics}
    assert metrics['总厚度'].value == 48
    assert metrics['最薄层厚度'].value == 8
    assert all(m.assumptions for m in result.report.metrics if m.value is not None)
    assert '暗电流' in str(result.report.missing_inputs)
    assert '尚无有效仿真' in result.report.summary
    json.dumps(result.report.model_dump(), allow_nan=False)


@pytest.mark.parametrize('kind', ['http', 'timeout', 'invalid_envelope', 'invalid_json', 'invalid_numbers'])
def test_cloud_failure_returns_local_report_without_remote_secrets(kind):
    def transport(request):
        if kind == 'http': return httpx.Response(503, text='SECRET_VALUE')
        if kind == 'timeout': raise httpx.ReadTimeout('SECRET_VALUE', request=request)
        if kind == 'invalid_envelope': return httpx.Response(200, text='SECRET_VALUE')
        answer = '{broken SECRET_VALUE' if kind == 'invalid_json' else '{"summary":"x","device_type":"x","metrics":[{"name":"bad","value":NaN,"basis":"x","assumptions":["x"]}]}'
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':answer}}]})
    client = AIClient(transport=httpx.MockTransport(transport))
    result = service().analyze(context(), client=client, profile=profile())
    assert result.source == 'local' and result.report.metrics
    assert 'SECRET_VALUE' not in repr(result)


def test_plain_text_cloud_analysis_preserved_but_numbers_not_promoted():
    text = '该量子阱可用于进一步研究载流子限域；实际效率需要输运和复合参数，候选效率20%尚未核验。'
    client = AIClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
        'choices':[{'finish_reason':'stop','message':{'content':text}}]})))
    result = service().analyze(context(), client=client, profile=profile())
    assert result.source == 'cloud_text' and result.cloud_text == text
    assert not any('效率' in m.name and m.value is not None for m in result.report.metrics)


def test_structured_cloud_report_keeps_strict_contract():
    answer = {'summary':'云端候选分析','device_type':'通用','metrics':[{'name':'限制','basis':'输入模型','assumptions':[]}]}
    client = AIClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
        'choices':[{'finish_reason':'stop','message':{'content':json.dumps(answer)}}]})))
    result = service().analyze(context(), client=client, profile=profile())
    assert result.source == 'cloud_structured' and result.report.summary == '云端候选分析'


def test_cancellation_does_not_become_successful_local_fallback():
    from backend.app.design.search import Cancelled
    cancel = threading.Event(); cancel.set()
    with pytest.raises(Cancelled): service().analyze(context(), cancel=cancel)


def test_missing_key_does_not_attempt_authenticated_network_request():
    contacted=[]
    client=AIClient(transport=httpx.MockTransport(lambda request: contacted.append(request)))
    result=service().analyze(context(),client=client,profile=profile().model_copy(update={'auth_kind':'bearer'}))
    assert result.source=='local' and result.reason=='unconfigured' and not contacted


def test_nonfinite_result_is_discarded_without_destroying_structural_analysis():
    payload=context({'z_nm':[0,1], 'ec_ev':[1,float('nan')], 'ev_ev':[0,0]})
    json.dumps(payload,allow_nan=False)
    assert payload['simulation'] is None
    assert service().local_report(payload).metrics


def test_context_retains_materials_and_full_result_extrema_before_sampling():
    result = {'z_nm':list(range(1000)), 'ec_ev':[2.0]*1000, 'ev_ev':[0.0]*1000,
              'electron_levels_ev':[2.1], 'hole_valence_levels_ev':[-0.1]}
    result['ec_ev'][2] = 3.0
    payload = context(result)
    assert len(payload['simulation']['z_nm']) <= 256
    assert payload['derived']['ec_range_ev'] == [2, 3]
    assert payload['material_parameters'][0]['parameters']['gap_ev'] > 1.4


def test_short_curve_context_preserves_both_endpoints_and_all_samples():
    payload=context({'z_nm':[0,1,2], 'ec_ev':[1,2,3], 'ev_ev':[0,0,0]})
    assert payload['simulation']['z_nm']==[0,1,2]
    assert payload['simulation']['ec_ev']==[1,2,3]


def test_local_transition_uses_solver_value_and_crossband_overlap_blocks_it():
    good = context({'transition':{'energy_ev':1.5}, 'ec_ev':[2, 2], 'ev_ev':[0, 0], 'z_nm':[0, 1]})
    report = service().local_report(good)
    metric = next(m for m in report.metrics if m.name == '基态能量差的真空波长换算')
    assert metric.value == pytest.approx(826.5613226667)
    bad = context({'transition':{'energy_ev':1.5}, 'ec_ev':[-1, 2], 'ev_ev':[0, 0], 'z_nm':[0, 1]})
    assert not any(m.unit == 'nm' and '波长' in m.name for m in service().local_report(bad).metrics)


def test_local_report_exploration_doping_interfaces_and_limits():
    from backend.app.ai.complete import fallback_generation
    value = fallback_generation('InAs/GaSb2周期', 'QA').exploration
    value.layers[0].donors_cm3 = 1e18
    value.layers[0].sheet_density_cm2 = 2e11
    payload = prediction.context_payload('exploration', 'qa', value, None)
    report = service().local_report(payload, 'hemt')
    assert any(m.name == '输入净掺杂面剂量' and m.value > 0 for m in report.metrics)
    assert any(m.name == '输入界面面电荷总和' and m.value == 2e11 for m in report.metrics)
    assert '迁移率' in str(report.missing_inputs)
    assert not any('波长' in m.name for m in report.metrics)


def test_ordinary_poisson_potential_is_included_in_report_and_cloud_context():
    from backend.app.design.search import template
    from backend.app.physics.core import simulate
    p=template();p.config.grid_scheme='aligned_fv';p.config.refine_check=False;p.electrostatics.mode='external_potential';p.structure.layers[1].donors_cm3=1e17
    result=simulate(p);phi=result['electrostatics']['potential_v'];context=prediction.context_payload('project','test',p,result)
    assert context['derived']['phi_range_v']==[min(phi),max(phi)]
    assert len(context['simulation']['phi_v'])==len(context['simulation']['z_nm'])
    assert context['simulation']['phi_v'][-1]==phi[-1]
    assert any(m.name=='静电势范围' for m in service().local_report(context).metrics)


def test_native_no_api_immediately_readable_exportable_and_stale_blocked(tmp_path):
    from native_app.window import MainWindow, create_app
    from backend.app.ai.settings import AISettingsStore
    app = create_app(); owner = MainWindow(recovery_prompt=False)
    try:
        owner.ai_panel.settings = AISettingsStore(tmp_path/'empty.json')
        owner.ai_panel.reload_profiles()
        dialog = owner.ai_performance_dialog()
        assert dialog.report and dialog.export_button.isEnabled()
        dialog.start()
        assert dialog.report and dialog._work is None and '本地' in dialog.status.text()
        path = tmp_path/'analysis.json'; dialog.export_to(path)
        data = json.loads(path.read_text(encoding='utf-8'))
        assert data['analysis']['source'] == 'local'
        assert data['analysis']['reason'] == 'unconfigured'
        assert data['context']['input']['structure']['layers']
        owner.show_exploration(__import__('backend.app.ai.complete', fromlist=['fallback_generation']).fallback_generation('InAs/GaSb', 'QA').exploration)
        dialog.check_freshness()
        with pytest.raises(ValueError): dialog.export_to(tmp_path/'stale.json')
    finally:
        owner.force_close=True; owner.close(); app.processEvents()


@pytest.mark.parametrize('mode', ['text', 'structured', 'malformed', 'http_error', 'disconnect'])
def test_native_real_sse_fallback_and_public_stages(tmp_path, mode):
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from native_app.window import MainWindow, create_app
    from backend.app.ai.settings import AISettingsStore
    answer='根据当前结构，应先核验载流子限域和接触条件；缺少迁移率不能确定实际器件电流。'
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            self.send_response(503 if mode=='http_error' else 200)
            self.send_header('Content-Type','text/event-stream');self.end_headers()
            if mode=='http_error':self.wfile.write(b'SECRET_REMOTE_BODY');return
            text=answer if mode=='text' else '{malformed'
            if mode=='structured':text=json.dumps({'summary':'云端综合分析','device_type':'通用','metrics':[{'name':'模型限制','basis':'尚缺少迁移率','assumptions':[]}]})
            def frame(text,reason=None):
                data={'choices':[{'index':0,'delta':{'content':text},'finish_reason':reason}]}
                self.wfile.write(('data: '+json.dumps(data)+'\n\n').encode());self.wfile.flush()
            frame(text)
            if mode=='disconnect':return
            frame('','stop');self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush()
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    app=create_app();owner=MainWindow(recovery_prompt=False);dialog=None
    try:
        settings=AISettingsStore(tmp_path/'settings.json')
        settings.profiles=[profile().model_copy(update={'base_url':f'http://127.0.0.1:{server.server_port}/v1'})]
        owner.ai_panel.settings=settings;owner.ai_panel.reload_profiles()
        dialog=owner.ai_performance_dialog();dialog.start()
        end=time.monotonic()+15
        while dialog._work is not None and time.monotonic()<end:app.processEvents();time.sleep(.003)
        assert dialog._work is None and dialog.report and dialog.export_button.isEnabled()
        assert '公开运行阶段' in dialog.stage_status.text()
        assert '总厚度' in dialog.output.toPlainText()
        assert dialog.analysis.source==({'text':'cloud_text','structured':'cloud_structured','disconnect':'cloud_partial'}.get(mode,'local'))
        terminal=owner.ai_panel.run_controller.subscribe(dialog._run)[-1]
        assert terminal.payload['status']==('completed' if mode in {'text','structured'} else 'failed')
        assert terminal.payload['cloud_succeeded']==(mode in {'text','structured'})
        assert terminal.payload['cloud_status']==('completed' if mode in {'text','structured'} else 'failed')
        if mode not in {'text','structured'}:assert '本地综合分析已完成；云端未完成' in terminal.payload['message']
        if mode=='text':assert answer in dialog.output.toPlainText()
        assert 'SECRET_REMOTE_BODY' not in dialog.output.toPlainText()+dialog.status.text()
        assert len(requests)==1 and requests[0]['stream']
        path=tmp_path/'result.json';dialog.export_to(path)
        assert json.loads(path.read_text(encoding='utf-8'))['analysis']['source']==dialog.analysis.source
    finally:
        if dialog:dialog.cancel();dialog._pool.waitForDone(15000)
        owner.force_close=True;owner.close();app.processEvents()
        server.shutdown();server.server_close();thread.join(2)
