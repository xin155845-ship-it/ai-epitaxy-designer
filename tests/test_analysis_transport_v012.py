import json
import httpx
from backend.app.ai.providers import AIClient,AIError
from backend.app.ai.settings import ProviderConfig


def config(url='https://api.deepseek.com/v1'):
    return ProviderConfig(name='fixture',base_url=url,model='deepseek-flash',auth_kind='none',output_mode='text')


def test_analysis_request_disables_deepseek_thinking_only_on_official_origin():
    client=AIClient(analysis_mode=True)
    _,_,body=client._request(config(),'approved prompt',{},None,())
    assert body['thinking']=={'type':'disabled'} and body['max_tokens']==4096
    for c in [config('https://api.example.org/v1'),config().model_copy(update={'protocol':'responses'})]:
        assert 'thinking' not in client._request(c,'prompt',{},None,())[2]
    assert 'thinking' not in AIClient()._request(config(),'prompt',{},None,())[2]


def test_length_limit_has_specific_safe_diagnostic_and_preserves_public_text_only():
    chunks=[{'choices':[{'delta':{'reasoning_content':'PRIVATE_REASONING'}}]},
            {'choices':[{'delta':{'content':'已返回的公开结论'},'finish_reason':'length'}]}]
    wire=''.join('data: '+json.dumps(p)+'\n\n' for p in chunks)+'data: [DONE]\n\n'
    client=AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,headers={'content-type':'text/event-stream'},content=wire)))
    events=[];client.event_callback=events.append
    try:client.generate(config(),'prompt',{})
    except AIError as error:
        assert error.code=='output_limit'
        assert '上限' in str(error)
        assert error.public_text=='已返回的公开结论'
    else:assert False,'truncated response must remain unsuccessful'
    assert events[-1].payload['error_code']=='output_limit'
    assert 'PRIVATE_REASONING' not in repr(events)


def test_http_error_has_actionable_status_without_remote_body():
    client=AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(401,text='SECRET_SERVER_BODY')))
    events=list(client.stream_generate(config(),'prompt',{}))
    terminal=events[-1].payload
    assert terminal['http_status']==401 and terminal['error_code']=='authentication'
    assert '密钥' in terminal['message']
    assert 'SECRET_SERVER_BODY' not in repr(events)


def test_controller_keeps_wire_diagnostic(tmp_path):
    from backend.app.ai.events import RunEvent,RunEventStore
    from native_app.run_controller import RunController
    from native_app.window import create_app
    app=create_app();controller=RunController(RunEventStore(tmp_path/'runs.sqlite3'))
    run=controller.begin('test')
    controller.receive(run,RunEvent(run_id='wire',task_id='wire',seq=1,kind='terminal',payload={'status':'failed','error_code':'output_limit','message':'输出达到上限','http_status':None}))
    assert controller.runs[run]['wire_error']['error_code']=='output_limit'
    assert '上限' in controller.subscribe(run)[-1].payload['message']
