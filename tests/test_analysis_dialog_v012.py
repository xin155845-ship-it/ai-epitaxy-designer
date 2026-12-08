import json,time
import httpx
from PySide6 import QtCore as C
from backend.app.ai.providers import AIClient
from backend.app.ai.settings import ProviderConfig
from backend.app.performance.analysis_service import analyze
from backend.app.performance.device_prediction import context_payload
from backend.app.schemas import Project


def test_analysis_overrides_json_mode_and_keeps_profile_unmodified():
    seen=[]
    profile=ProviderConfig(name='DeepSeek',base_url='https://api.deepseek.com/v1',model='deepseek-flash',auth_kind='none',output_mode='json_object')
    def endpoint(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'该结构具有限域条件，候选跃迁需结合有效能级判断，不能据此直接确定激射阈值。'}}]})
    client=AIClient(transport=httpx.MockTransport(endpoint))
    result=analyze(context_payload('project','demo',Project(),None),client=client,profile=profile)
    assert result.source=='cloud_text' and seen[0]['thinking']=={'type':'disabled'}
    assert 'response_format' not in seen[0]
    assert profile.output_mode=='json_object' and client.analysis_mode is False
    assert 'Markdown' in seen[0]['messages'][0]['content'] and '仅输出给定DeviceReport JSON' not in seen[0]['messages'][0]['content']


def test_target_callback_and_actual_prompt_visible_without_confirmation(tmp_path,monkeypatch):
    from native_app.window import MainWindow,create_app
    from native_app.dialogs.device_prediction import DevicePredictionDialog
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path));app=create_app();owner=MainWindow(recovery_prompt=False)
    state={'fingerprint':'target-1'}
    def target():
        result=owner.performance_context();result['analysis_region']={'key':'bands','label':'能带图'};result['fingerprint']=state['fingerprint'];return result
    dialog=DevicePredictionDialog(owner,context_provider=target)
    try:
        assert dialog.context['fingerprint']=='target-1' and '能带图' in dialog.context_label.text()
        assert 'Markdown' in dialog.instructions.toPlainText()
        assert dialog.is_current()
        state['fingerprint']='target-2';dialog.check_freshness()
        assert not dialog.start_button.isEnabled()
        dialog.refresh_context();assert dialog.is_current()
    finally:dialog.close();owner.force_close=True;owner.close();app.processEvents()


def test_full_result_hash_detects_unsampled_swap():
    result={'z_nm':list(range(2001)),'ec_ev':[float(i%11) for i in range(2001)],'ev_ev':[-5.0]*2001}
    original=context_payload('project','demo',Project(),result)
    result['ec_ev'][2],result['ec_ev'][3]=result['ec_ev'][3],result['ec_ev'][2]
    changed=context_payload('project','demo',Project(),result)
    assert changed['simulation']==original['simulation']
    assert changed['fingerprint']!=original['fingerprint']
