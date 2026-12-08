"""Real HTTP request/response boundary and protected persistence contracts."""
import importlib
import json
import threading
import pytest
import httpx


def api():
    try:
        return importlib.import_module('backend.app.ai.settings'), importlib.import_module('backend.app.ai.providers')
    except ModuleNotFoundError:
        pytest.fail('Provider configuration and REST adapters are not implemented')


class Vault:
    def protect(self, value):
        return 'protected:' + value.encode().hex()
    def unprotect(self, value):
        return bytes.fromhex(value.removeprefix('protected:')).decode()


def test_store_protects_keys_headers_and_export(tmp_path):
    s, _ = api()
    path = tmp_path/'settings.json'
    store = s.AISettingsStore(path, vault=Vault())
    cfg = s.ProviderConfig(name='private', base_url='https://example.test/v1', model='m', extra_headers={'X-Secret':'top-secret'})
    store.profiles = [cfg]
    store.role_defaults = {'structure':cfg.id}
    store.set_secret(cfg.id, 'key-private')
    store.save()
    assert 'top-secret' not in path.read_text() and 'key-private' not in path.read_text()
    fresh = s.AISettingsStore(path, vault=Vault())
    assert fresh.get_secret(cfg.id) == 'key-private'
    assert fresh.profiles[0].extra_headers['X-Secret'] == 'top-secret'
    portable = json.dumps(fresh.export_config())
    assert 'top-secret' not in portable and 'key-private' not in portable and 'protected:' not in portable
    assert fresh.role_defaults['structure'] == cfg.id


@pytest.mark.parametrize('url', ['http://remote.test/v1','https://user:pass@example.test','https://example.test?key=secret','https://example.test/#x'])
def test_unsafe_urls_rejected(url):
    s, _ = api()
    with pytest.raises(ValueError):
        s.ProviderConfig(name='x', base_url=url, model='m')


@pytest.mark.parametrize('protocol,path,reply', [
 ('responses','/v1/responses',{'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'{"ok":true}'}]}],'usage':{'input_tokens':3,'output_tokens':2}}),
 ('chat','/v1/chat/completions',{'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}],'usage':{'prompt_tokens':3,'completion_tokens':2}}),
 ('anthropic','/v1/messages',{'stop_reason':'end_turn','content':[{'type':'text','text':'{"ok":true}'}],'usage':{'input_tokens':3,'output_tokens':2}}),
 ('gemini','/v1/models/m:generateContent',{'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"ok":true}'}]}}],'usageMetadata':{'promptTokenCount':3,'candidatesTokenCount':2}}),
])
def test_distinct_protocols_construct_real_requests(protocol,path,reply):
    s, p = api()
    def endpoint(request):
        assert request.url.path == path
        body = json.loads(request.content)
        assert 'private-context' in request.content.decode()
        if protocol == 'responses':
            assert body['text']['format']['type'] == 'json_schema' and body['instructions'] == 'build'
        elif protocol == 'chat':
            assert body['response_format']['type'] == 'json_schema' and body['messages'][0]['role']=='system'
        elif protocol == 'anthropic':
            assert request.headers['x-api-key']=='my-key' and request.headers['anthropic-version']
            assert body['output_config']['format']['type']=='json_schema'
        else:
            assert request.headers['x-goog-api-key']=='my-key'
            assert body['generationConfig']['responseMimeType']=='application/json'
            assert body['generationConfig']['responseJsonSchema']['type']=='object'
        return httpx.Response(200,json=reply)
    config = s.ProviderConfig(name='test',protocol=protocol,base_url='https://example.test/v1',model='m',auth_kind={'anthropic':'x-api-key','gemini':'gemini'}.get(protocol,'bearer'))
    out = p.AIClient(transport=httpx.MockTransport(endpoint),key_getter=lambda _: 'my-key').generate(config,'build',{'text':'private-context'},schema={'type':'object'})
    assert out.data == {'ok':True} and out.usage.input_tokens==3 and out.usage.output_tokens==2
    assert out.provider_id == config.id


@pytest.mark.parametrize('reply', [
 {'choices':[{'finish_reason':'length','message':{'content':'{}'}}]},
 {'choices':[{'finish_reason':'stop','message':{'content':'{}','refusal':'no'}}]},
 {'choices':[{'finish_reason':'stop','message':{'content':'not JSON'}}]},
 {'choices':[{'finish_reason':'stop','message':{'content':'[]'}}]},
 {'choices':[]},
])
def test_bad_outputs_are_not_success(reply):
    s,p=api()
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m')
    with pytest.raises(p.AIError):
        p.AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=reply))).generate(cfg,'x',{},schema={'type':'object'})


def test_retry_auth_redaction_cancellation_and_bounded_body():
    s,p=api()
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m',max_retries=2)
    calls=[]
    def endpoint(r):
        calls.append(r)
        return httpx.Response(429,text='SECRET PROVIDER DIAGNOSTIC')
    with pytest.raises(p.AIError) as exc:
        p.AIClient(transport=httpx.MockTransport(endpoint)).generate(cfg,'x',{})
    assert len(calls)==3 and 'SECRET' not in str(exc.value)
    calls.clear()
    event=threading.Event(); event.set()
    with pytest.raises(p.AIError,match='cancel'):
        p.AIClient(transport=httpx.MockTransport(endpoint)).generate(cfg,'x',{},cancel=event)
    assert not calls
    with pytest.raises(p.AIError,match='size'):
        p.AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,content=b'x'*(2_000_001)))).generate(cfg,'x',{})


def test_redirect_does_not_forward_credentials():
    s,p=api(); calls=[]
    def endpoint(r):
        calls.append(r)
        return httpx.Response(307,headers={'Location':'https://other.test'})
    with pytest.raises(p.AIError):
        p.AIClient(transport=httpx.MockTransport(endpoint),key_getter=lambda _: 'private').generate(s.ProviderConfig(name='x',base_url='https://example.test',model='m'),'x',{})
    assert len(calls)==1


def test_windows_dpapi_roundtrip_and_origin_binding(tmp_path):
    s,_=api()
    from backend.app.ai.credentials import WindowsVault, CredentialError
    vault=WindowsVault()
    try:
        wrapped=vault.protect('roundtrip-private')
    except CredentialError:
        # Restricted Windows sessions can lack a usable user DPAPI profile.
        store=s.AISettingsStore(tmp_path/'must-not-write.json')
        cfg=s.ProviderConfig(name='x',base_url='https://first.test',model='m')
        store.profiles=[cfg]
        with pytest.raises(CredentialError):
            store.set_secret(cfg.id,'roundtrip-private')
        assert not store.path.exists()
    else:
        assert 'roundtrip-private' not in wrapped
        assert vault.unprotect(wrapped)=='roundtrip-private'
    store=s.AISettingsStore(tmp_path/'protected.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://first.test',model='m')
    store.profiles=[cfg]; store.set_secret(cfg.id,'private'); store.save()
    cfg.base_url='https://second.test'
    assert store.get_secret(cfg.id)==''


@pytest.mark.parametrize('reply', [[],None,{'choices':[{'finish_reason':'stop','message':{'content':'{"bad": NaN}'}}]}])
def test_malformed_remote_payload_is_safe_error(reply):
    s,p=api()
    with pytest.raises(p.AIError):
        p.AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,content=json.dumps(reply).encode()))).generate(s.ProviderConfig(name='x',base_url='https://example.test',model='m'),'x',{},schema={})


def test_cancellation_during_response_stream():
    s,p=api(); cancel=threading.Event()
    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            yield b' ' * 16384
            cancel.set()
            yield b' ' * 16384
    with pytest.raises(p.AIError,match='cancel'):
        p.AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,stream=Stream()))).generate(s.ProviderConfig(name='x',base_url='https://example.test',model='m'),'x',{},cancel=cancel)


def test_usage_budget_blocks_without_network(tmp_path):
    s,p=api(); calls=[]
    store=s.AISettingsStore(tmp_path/'usage.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m',input_token_price=0.01,output_token_price=0.02)
    def endpoint(r):
        calls.append(r)
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'answer'}}],'usage':{'prompt_tokens':3,'completion_tokens':2}})
    store.profiles=[cfg]; store.budgets={'max_calls':1}
    client=p.AIClient(store,transport=httpx.MockTransport(endpoint))
    client.generate(cfg,'x',{})
    assert store.usage_history[0]['estimated_cost']==pytest.approx(0.07)
    assert 'answer' not in store.path.read_text()
    with pytest.raises(p.AIError,match='budget'):
        client.generate(cfg,'x',{})
    assert len(calls)==1


def test_json_object_mode_does_not_claim_schema_and_vision_is_explicit():
    s,p=api()
    def endpoint(r):
        body=json.loads(r.content)
        assert body['response_format']=={'type':'json_object'}
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]})
    cfg=s.ProviderConfig(name='x',base_url='http://127.0.0.1:9999/v1',model='m',output_mode='json_object',auth_kind='none')
    assert p.AIClient(transport=httpx.MockTransport(endpoint)).generate(cfg,'x',{},schema={'type':'object'}).data=={}
    with pytest.raises(p.AIError,match='image capability'):
        p.AIClient().generate(cfg,'x',{},images=['data:image/png;base64,YQ=='])


@pytest.mark.parametrize('protocol', ['responses','anthropic','gemini'])
def test_wrong_top_level_payload_never_escapes_as_internal_error(protocol):
    s,p=api()
    with pytest.raises(p.AIError):
        p.AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=[]))).generate(s.ProviderConfig(name='x',protocol=protocol,base_url='https://example.test',model='m'),'x',{})


def test_invalid_header_characters_rejected_before_network():
    s,_=api()
    for headers in [{'X-Key':'secret\nvalue'},{'Host':'other.test'},{'X-Key':'密钥'}]:
        with pytest.raises(ValueError):
            s.ProviderConfig(name='x',base_url='https://example.test',model='m',extra_headers=headers)


def test_bad_credential_and_nonfinite_response_have_safe_errors():
    s,p=api()
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m')
    with pytest.raises(p.AIError) as exc:
        p.AIClient(key_getter=lambda _: 'secret\ncredential').generate(cfg,'x',{})
    assert 'secret' not in str(exc.value)
    with pytest.raises(p.AIError):
        p.AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,content=b'{"usage": NaN}'))).generate(cfg,'x',{})


def test_budget_totals_survive_bounded_history(tmp_path):
    s,p=api(); store=s.AISettingsStore(tmp_path/'usage.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m')
    store.usage_history=[{'status':'success','estimated_cost':1} for _ in range(500)]
    store.budgets={'max_calls':501}
    store.record_usage({'status':'success','estimated_cost':1})
    assert len(store.usage_history)==500
    with pytest.raises(p.AIError,match='budget'):
        p.AIClient(store,transport=httpx.MockTransport(lambda r:pytest.fail('budget bypass'))).generate(cfg,'x',{})


def test_custom_secret_headers_cannot_follow_changed_endpoint(tmp_path):
    s,p=api(); store=s.AISettingsStore(tmp_path/'headers.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://first.test',model='m',extra_headers={'X-Secret':'private-header'})
    store.profiles=[cfg]; store.save()
    cfg.base_url='https://other.test'
    with pytest.raises(p.AIError,match='header'):
        p.AIClient(store,transport=httpx.MockTransport(lambda r:pytest.fail('secret forwarded'))).generate(cfg,'x',{})


def test_inference_read_timeout_allows_model_latency_separately_from_connect():
    s,p=api()
    def endpoint(r):
        assert r.extensions['timeout']['read']>30
        assert r.extensions['timeout']['connect']<=10
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'ok'}}]})
    result=p.AIClient(transport=httpx.MockTransport(endpoint)).generate(s.ProviderConfig(name='x',base_url='https://example.test',model='m'),'x',{})
    assert result.text=='ok'


def test_failed_retry_reserves_each_wire_attempt_and_reloads_budget(tmp_path):
    s,p=api(); path=tmp_path/'attempts.json'; store=s.AISettingsStore(path,vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m',max_retries=2)
    store.profiles=[cfg]; store.budgets={'max_calls':1}; store.save()
    calls=[]
    def endpoint(r):
        persisted=json.loads(path.read_text())
        assert persisted['attempt_totals']['calls']==1
        assert persisted['usage_history'][-1]['status']=='in_progress'
        calls.append(r)
        return httpx.Response(500,text='SECRET remote failure')
    with pytest.raises(p.AIError,match='budget'):
        p.AIClient(store,transport=httpx.MockTransport(endpoint)).generate(cfg,'x',{})
    assert len(calls)==1
    fresh=s.AISettingsStore(path,vault=Vault())
    assert fresh.attempt_totals['calls']==1
    assert fresh.usage_history[-1]['status']=='failed'
    assert fresh.usage_history[-1]['estimated_cost'] is None
    assert fresh.usage_history[-1]['input_tokens'] is None
    assert 'SECRET' not in path.read_text()
    with pytest.raises(p.AIError,match='budget'):
        p.AIClient(fresh,transport=httpx.MockTransport(lambda r:pytest.fail('exceeded persisted attempt budget'))).generate(cfg,'x',{})


def test_attempt_failure_timeout_and_cancellation_are_unknown_cost(tmp_path):
    s,p=api()
    for outcome in ['timeout','cancel']:
        store=s.AISettingsStore(tmp_path/(outcome+'.json'),vault=Vault())
        cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m')
        event=threading.Event()
        def endpoint(r):
            if outcome=='timeout':
                raise httpx.ReadTimeout('PRIVATE transport detail')
            event.set()
            return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'ok'}}]})
        with pytest.raises(p.AIError):
            p.AIClient(store,transport=httpx.MockTransport(endpoint)).generate(cfg,'x',{},cancel=event)
        assert store.attempt_totals['calls']==1
        assert store.usage_history[-1]['status']==('timeout' if outcome=='timeout' else 'cancelled')
        assert store.usage_history[-1]['estimated_cost'] is None
        assert store.usage_totals['calls']==0


def test_success_updates_reserved_attempt_without_double_counting(tmp_path):
    s,p=api(); store=s.AISettingsStore(tmp_path/'success.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m')
    transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'ok'}}]}))
    p.AIClient(store,transport=transport).generate(cfg,'x',{})
    assert store.attempt_totals['calls']==1
    assert store.usage_totals['calls']==1
    assert len(store.usage_history)==1 and store.usage_history[0]['status']=='success'


def test_failed_attempt_totals_survive_history_truncation(tmp_path):
    s,p=api(); path=tmp_path/'truncated.json'; store=s.AISettingsStore(path,vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m',max_retries=2)
    store.attempt_totals={'calls':501,'reserved_cost':0,'unknown_cost_attempts':501,'unpriced_attempts':501}
    store.usage_history=[{'status':'failed','estimated_cost':None} for _ in range(500)]
    store.budgets={'max_calls':502}
    calls=[]
    def endpoint(r):
        calls.append(r)
        return httpx.Response(500)
    with pytest.raises(p.AIError,match='budget'):
        p.AIClient(store,transport=httpx.MockTransport(endpoint)).generate(cfg,'x',{})
    fresh=s.AISettingsStore(path,vault=Vault())
    assert fresh.attempt_totals['calls']==502 and len(fresh.usage_history)==500
    assert len(calls)==1 and fresh.usage_totals['calls']==0


def test_settings_startup_and_save_do_not_reserve_or_call_model(tmp_path,monkeypatch):
    s,p=api()
    def forbidden(*args,**kwargs):
        pytest.fail('Configuration caused an HTTP client to start')
    monkeypatch.setattr(httpx,'Client',forbidden)
    path=tmp_path/'idle.json'; store=s.AISettingsStore(path,vault=Vault())
    store.profiles=s.provider_presets(); store.save()
    fresh=s.AISettingsStore(path,vault=Vault()); p.AIClient(fresh)
    assert fresh.attempt_totals['calls']==0 and fresh.usage_history==[]


def test_retry_failure_preserves_unknown_reserved_cost(tmp_path):
    s,p=api(); store=s.AISettingsStore(tmp_path/'cost.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m',input_token_price=0.001,output_token_price=0.001,max_output_tokens=5,max_retries=2)
    store.budgets={'max_calls':2,'max_estimated_cost':100}
    calls=[]
    def endpoint(r):
        calls.append(r)
        return httpx.Response(500)
    with pytest.raises(p.AIError,match='budget'):
        p.AIClient(store,transport=httpx.MockTransport(endpoint)).generate(cfg,'x',{})
    assert len(calls)==2
    assert store.attempt_totals['unknown_cost_attempts']==2
    assert store.attempt_totals['reserved_cost']>0
    assert all(row['estimated_cost'] is None and row['status']=='failed' for row in store.usage_history)


@pytest.mark.parametrize('protocol,reply', [
 ('responses',{'status':'completed','output':[{'type':'function_call','name':'epitaxy_noop','arguments':'{"ok":true}'}],'usage':{'input_tokens':7,'output_tokens':4}}),
 ('chat',{'choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'type':'function','function':{'name':'epitaxy_noop','arguments':'{"ok":true}'}}]}}],'usage':{'prompt_tokens':7,'completion_tokens':4}}),
 ('anthropic',{'stop_reason':'tool_use','content':[{'type':'tool_use','name':'epitaxy_noop','input':{'ok':True}}],'usage':{'input_tokens':7,'output_tokens':4}}),
 ('gemini',{'candidates':[{'finishReason':'STOP','content':{'parts':[{'functionCall':{'name':'epitaxy_noop','args':{'ok':True}}}]}}],'usageMetadata':{'promptTokenCount':7,'candidatesTokenCount':4}}),
])
def test_native_tool_capability_probe_wire_and_metering(protocol,reply,tmp_path,monkeypatch):
    s,p=api(); store=s.AISettingsStore(tmp_path/'probe.json',vault=Vault()); store.budgets={'max_calls':1}
    cfg=s.ProviderConfig(name='x',protocol=protocol,base_url='https://example.test',model='m',output_mode='json_object')
    calls=[]
    def forbidden(*args,**kwargs):
        pytest.fail('Tool probe executed an operating-system command')
    import subprocess
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    def endpoint(r):
        calls.append(r); body=json.loads(r.content)
        assert len(body['tools'])==1
        assert 'response_format' not in body and 'output_config' not in body
        if protocol=='responses':
            tool=body['tools'][0]; params=tool['parameters']
            assert tool['name']=='epitaxy_noop' and tool['strict'] is True
            assert body['tool_choice']=={'type':'function','name':'epitaxy_noop'}
        elif protocol=='chat':
            tool=body['tools'][0]['function']; params=tool['parameters']
            assert tool['name']=='epitaxy_noop' and tool['strict'] is True
            assert body['tool_choice']=={'type':'function','function':{'name':'epitaxy_noop'}}
        elif protocol=='anthropic':
            tool=body['tools'][0]; params=tool['input_schema']
            assert tool['name']=='epitaxy_noop'
            assert body['tool_choice']['type']=='tool' and body['tool_choice']['name']=='epitaxy_noop'
        else:
            declarations=body['tools'][0]['functionDeclarations']; assert len(declarations)==1
            params=declarations[0]['parametersJsonSchema']
            assert declarations[0]['name']=='epitaxy_noop'
            assert body['toolConfig']['functionCallingConfig']=={'mode':'ANY','allowedFunctionNames':['epitaxy_noop']}
            assert 'responseMimeType' not in body['generationConfig']
        assert params=={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}
        return httpx.Response(200,json=reply)
    client=p.AIClient(store,transport=httpx.MockTransport(endpoint))
    assert hasattr(client,'probe_tools'), 'Explicit native tool probe is missing'
    result=client.probe_tools(cfg)
    assert result.data=={'ok':True} and json.loads(result.text)=={'ok':True}
    assert result.usage.input_tokens==7 and result.usage.output_tokens==4
    with pytest.raises(p.AIError,match='budget'):
        client.probe_tools(cfg)
    assert len(calls)==1 and store.attempt_totals['calls']==1


@pytest.mark.parametrize('calls,finish,refusal', [
 ([{'type':'function','function':{'name':'shell','arguments':'{"ok":true}'}}],'tool_calls',None),
 ([{'type':'function','function':{'name':'epitaxy_noop','arguments':'not json'}}],'tool_calls',None),
 ([{'type':'function','function':{'name':'epitaxy_noop','arguments':'{"ok":1}'}}],'tool_calls',None),
 ([{'type':'function','function':{'name':'epitaxy_noop','arguments':'{"ok":false}'}}],'tool_calls',None),
 ([{'type':'function','function':{'name':'epitaxy_noop','arguments':'{"ok":true,"command":"whoami"}'}}],'tool_calls',None),
 ([{'type':'function','function':{'name':'epitaxy_noop','arguments':'{"ok":true}'}}]*2,'tool_calls',None),
 ([], 'stop',None),
 ([{'type':'function','function':{'name':'epitaxy_noop','arguments':'{"ok":true}'}}],'length',None),
 ([{'type':'function','function':{'name':'epitaxy_noop','arguments':'{"ok":true}'}}],'tool_calls','refused'),
])
def test_tool_probe_rejects_ambiguous_or_non_noop_calls(calls,finish,refusal):
    s,p=api(); client=p.AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'choices':[{'finish_reason':finish,'message':{'content':'{"ok":true}','tool_calls':calls,'refusal':refusal}}]})))
    assert hasattr(client,'probe_tools'), 'Explicit native tool probe is missing'
    with pytest.raises(p.AIError):
        client.probe_tools(s.ProviderConfig(name='x',base_url='https://example.test',model='m'))


@pytest.mark.parametrize('protocol,reply', [
 ('responses',{'status':'incomplete','output':[{'type':'function_call','name':'epitaxy_noop','arguments':'{"ok":true}'}]}),
 ('responses',{'status':'completed','output':[{'type':'message','content':[{'type':'refusal','refusal':'no'}]}]}),
 ('responses',{'status':'completed','output':[{'type':'function_call','name':'epitaxy_noop','arguments':'{"ok":true,"ok":false}'}]}),
 ('anthropic',{'stop_reason':'max_tokens','content':[{'type':'tool_use','name':'epitaxy_noop','input':{'ok':True}}]}),
 ('anthropic',{'stop_reason':'tool_use','content':[{'type':'tool_use','name':'epitaxy_noop','input':{'ok':True}}]*2}),
 ('anthropic',{'stop_reason':'tool_use','content':[{'type':'tool_use','name':'run_command','input':{'command':'whoami'}}]}),
 ('gemini',{'candidates':[{'finishReason':'MAX_TOKENS','content':{'parts':[{'functionCall':{'name':'epitaxy_noop','args':{'ok':True}}}]}}]}),
 ('gemini',{'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"ok":true}'}]}}]}),
 ('gemini',{'candidates':[{'finishReason':'STOP','content':{'parts':[{'functionCall':{'name':'epitaxy_noop','args':{'ok':'true'}}}]}}]}),
])
def test_native_probe_rejects_refusal_truncation_and_unsafe_arguments(protocol,reply):
    s,p=api()
    with pytest.raises(p.AIError):
        p.AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=reply))).probe_tools(s.ProviderConfig(name='x',protocol=protocol,base_url='https://example.test',model='m'))


def test_tool_probe_unknown_usage_is_not_reported_as_free(tmp_path):
    s,p=api(); store=s.AISettingsStore(tmp_path/'unknown-probe.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m',input_token_price=0.01,output_token_price=0.01)
    reply={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'type':'function','function':{'name':'epitaxy_noop','arguments':'{"ok":true}'}}]}}]}
    result=p.AIClient(store,transport=httpx.MockTransport(lambda r:httpx.Response(200,json=reply))).probe_tools(cfg)
    assert result.usage.input_tokens is None and result.usage.output_tokens is None
    assert store.usage_history[-1]['estimated_cost'] is None
    assert store.attempt_totals['reserved_cost']>0


def test_cancelled_tool_probe_never_sends(tmp_path):
    s,p=api(); store=s.AISettingsStore(tmp_path/'cancel-probe.json',vault=Vault())
    cancel=threading.Event(); cancel.set()
    with pytest.raises(p.AIError,match='cancel'):
        p.AIClient(store,transport=httpx.MockTransport(lambda r:pytest.fail('cancelled probe sent request'))).probe_tools(s.ProviderConfig(name='x',base_url='https://example.test',model='m'),cancel=cancel)
    assert store.attempt_totals['calls']==0


@pytest.mark.parametrize('protocol,reply', [
 ('responses',{'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'ok'}]}],'usage':{'input_tokens':7}}),
 ('chat',{'choices':[{'finish_reason':'stop','message':{'content':'ok'}}],'usage':{'prompt_tokens':7}}),
 ('anthropic',{'stop_reason':'end_turn','content':[{'type':'text','text':'ok'}],'usage':{'input_tokens':7}}),
 ('gemini',{'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'ok'}]}}],'usageMetadata':{'promptTokenCount':7}}),
])
def test_regular_generation_preserves_partial_unknown_usage(protocol,reply,tmp_path):
    s,p=api(); store=s.AISettingsStore(tmp_path/'partial.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',protocol=protocol,base_url='https://example.test',model='m',input_token_price=0.01,output_token_price=0.01)
    result=p.AIClient(store,transport=httpx.MockTransport(lambda r:httpx.Response(200,json=reply))).generate(cfg,'x',{})
    assert result.usage.input_tokens==7 and result.usage.output_tokens is None
    assert store.usage_history[-1]['estimated_cost'] is None
    assert store.attempt_totals['reserved_cost']>0
    assert store.attempt_totals['unknown_cost_attempts']==1


@pytest.mark.parametrize('usage,expected', [(None,(None,None)),({'prompt_tokens':0,'completion_tokens':0},(0,0))])
def test_regular_missing_and_reported_zero_usage_have_distinct_budget_state(usage,expected,tmp_path):
    s,p=api(); store=s.AISettingsStore(tmp_path/'zero-or-unknown.json',vault=Vault())
    cfg=s.ProviderConfig(name='x',base_url='https://example.test',model='m',input_token_price=0.01,output_token_price=0.01,max_output_tokens=10)
    store.budgets={'max_estimated_cost':100}
    reply={'choices':[{'finish_reason':'stop','message':{'content':'ok'}}]}
    if usage is not None:
        reply['usage']=usage
    result=p.AIClient(store,transport=httpx.MockTransport(lambda r:httpx.Response(200,json=reply))).generate(cfg,'x',{})
    assert (result.usage.input_tokens,result.usage.output_tokens)==expected
    record=store.usage_history[-1]
    if usage is None:
        assert record['input_tokens'] is None and record['output_tokens'] is None
        assert record['estimated_cost'] is None and store.attempt_totals['reserved_cost']>0
        assert store.attempt_totals['unknown_cost_attempts']==1
    else:
        assert record['estimated_cost']==0 and store.attempt_totals['reserved_cost']==0
        assert store.attempt_totals['unknown_cost_attempts']==0
