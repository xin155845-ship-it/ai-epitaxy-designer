import json
import threading
import httpx
import pytest
from backend.app.ai.providers import AIClient
from backend.app.ai.settings import ProviderConfig, AISettingsStore


class Chunks(httpx.SyncByteStream):
    def __init__(self,chunks):self.chunks=chunks
    def __iter__(self):yield from self.chunks


def cfg(protocol='chat'):
    return ProviderConfig(name='stream-test',protocol=protocol,base_url='https://example.test/v1',model='m',output_mode='text')


def sse(obj):return ('data: '+json.dumps(obj,ensure_ascii=False)+'\n\n').encode()


def test_chat_yields_before_final_chunk_and_validates_usage():
    released=[]
    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            yield sse({'choices':[{'index':0,'delta':{'content':'实际'}}]})
            assert released, 'delta must be visible before final data is read'
            yield sse({'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]})
            yield sse({'choices':[],'usage':{'prompt_tokens':3,'completion_tokens':2}})
            yield b'data: [DONE]\n\n'
    client=AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,headers={'content-type':'text/event-stream'},stream=Stream())))
    events=[]
    for e in client.stream_generate(cfg(),'hello',{}):
        events.append(e)
        if e.kind=='text_delta':released.append(e.payload['text'])
    assert released==['实际']
    assert events[-1].payload['status']=='completed'
    assert events[-1].payload['response']['usage']['input_tokens']==3
    assert sum(e.kind=='terminal' for e in events)==1


@pytest.mark.parametrize('protocol,parts',[
 ('responses',[{'type':'response.output_text.delta','delta':'结果'},{'type':'response.completed','response':{'status':'completed','output':[{'content':[{'type':'output_text','text':'结果'}]}],'usage':{'input_tokens':2,'output_tokens':1}}}]),
 ('anthropic',[{'type':'message_start','message':{'usage':{'input_tokens':2}}},{'type':'content_block_delta','delta':{'type':'text_delta','text':'结果'}},{'type':'message_delta','delta':{'stop_reason':'end_turn'},'usage':{'output_tokens':1}},{'type':'message_stop'}]),
 ('gemini',[{'candidates':[{'content':{'parts':[{'text':'结果'}]}}]},{'candidates':[{'finishReason':'STOP','content':{'parts':[]}}],'usageMetadata':{'promptTokenCount':2,'candidatesTokenCount':1}}]),
])
def test_native_protocols_split_utf8_and_sse_frames(protocol,parts):
    raw=b': heartbeat\r\n\r\n'+b''.join(sse(p) for p in parts)
    chunks=[raw[i:i+1] for i in range(len(raw))]
    def endpoint(r):
        body=json.loads(r.content)
        if protocol=='gemini':assert r.url.params['alt']=='sse' and ':streamGenerateContent' in r.url.path
        else:assert body['stream'] is True
        return httpx.Response(200,headers={'content-type':'text/event-stream'},stream=Chunks(chunks))
    events=list(AIClient(transport=httpx.MockTransport(endpoint)).stream_generate(cfg(protocol),'test',{}))
    assert ''.join(e.payload['text'] for e in events if e.kind=='text_delta')=='结果'
    assert events[-1].payload['response']['text']=='结果'
    assert events[-1].payload['response']['usage']['output_tokens']==1


@pytest.mark.parametrize('parts',[
 [{'choices':[{'delta':{'content':'partial'}}]}],
 [{'choices':[{'delta':{'refusal':'no'},'finish_reason':'stop'}]}],
 [{'choices':[{'delta':{'content':'x'},'finish_reason':'length'}]}],
 [{'error':{'message':'key-secret'}}],
])
def test_partial_refusal_and_incomplete_are_not_success(parts):
    client=AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,headers={'content-type':'text/event-stream'},stream=Chunks([sse(p) for p in parts]))))
    events=list(client.stream_generate(cfg(),'hello',{},schema={'type':'object'}))
    assert events[-1].kind=='terminal' and events[-1].payload['status']=='failed'
    assert 'response' not in events[-1].payload and 'key-secret' not in events[-1].model_dump_json()


def test_stream_cancellation_and_strict_schema():
    cancel=threading.Event()
    raw=[sse({'choices':[{'delta':{'content':'{"x":1}'}}]}),sse({'choices':[{'delta':{},'finish_reason':'stop'}]}),b'data: [DONE]\n\n']
    client=AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,headers={'content-type':'text/event-stream'},stream=Chunks(raw))))
    events=[]
    for e in client.stream_generate(cfg(),'test',{},cancel=cancel):
        events.append(e)
        if e.kind=='text_delta':cancel.set()
    assert events[-1].payload['status']=='cancelled'
    events=list(client.stream_generate(cfg(),'test',{},schema={'type':'object','properties':{'x':{'type':'string'}},'required':['x'],'additionalProperties':False}))
    assert events[-1].payload['status']=='failed'


def test_final_chat_chunk_may_contain_text_and_never_retries_partial(tmp_path):
    from tests.test_ai_quick_setup import Vault
    store=AISettingsStore(tmp_path/'settings.json',vault=Vault());config=cfg().model_copy(update={'max_retries':2});store.profiles=[config]
    requests=[]
    def endpoint(r):
        requests.append(r)
        return httpx.Response(200,headers={'content-type':'text/event-stream'},stream=Chunks([
            sse({'choices':[{'delta':{'content':'final'},'finish_reason':'stop'}]}),b'data: [DONE]\n\n']))
    events=list(AIClient(store,transport=httpx.MockTransport(endpoint)).stream_generate(config,'test',{}))
    assert events[-1].payload['status']=='completed' and events[-1].payload['response']['text']=='final'
    assert store.attempt_totals['calls']==1 and store.usage_totals['calls']==1
    assert events[-1].payload['response']['usage']['input_tokens'] is None


def test_real_local_sse_delivers_before_server_releases_completion():
    from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
    import time
    release=threading.Event();seen=threading.Event()
    first_chunk_written=threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
            self.wfile.write(sse({'choices':[{'delta':{'content':'已到达'}}]}));self.wfile.flush()
            first_chunk_written.set()
            if not release.wait(15):return
            self.wfile.write(sse({'choices':[{'delta':{},'finish_reason':'stop'}]})+b'data: [DONE]\n\n');self.wfile.flush()
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    events=[]
    def consume():
        config=cfg().model_copy(update={'base_url':f'http://127.0.0.1:{server.server_port}/v1'})
        for event in AIClient().stream_generate(config,'test',{}):
            events.append(event)
            if event.kind=='text_delta':seen.set()
    worker=threading.Thread(target=consume);worker.start()
    try:
        assert first_chunk_written.wait(30), 'Loopback server did not write the first chunk'
        assert seen.wait(5), 'Must receive actual delta while server is still waiting'
        assert not any(e.kind=='terminal' for e in events)
    finally:
        release.set();worker.join(5);server.shutdown();server.server_close();thread.join(2)
    assert events[-1].payload['status']=='completed'


def test_json_object_provider_receives_explicit_output_contract():
    schema={'type':'object','properties':{'requested_field':{'type':'number'}},'required':['requested_field'],'additionalProperties':False}
    def endpoint(request):
        body=json.loads(request.content)
        sent_text=json.dumps(body,ensure_ascii=False)
        assert 'requested_field' in sent_text and 'additionalProperties' in sent_text
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'{"requested_field":1}'}}]})
    config=cfg().model_copy(update={'output_mode':'json_object'})
    result=AIClient(transport=httpx.MockTransport(endpoint)).generate(config,'Return the required object',{},schema=schema)
    assert result.data=={'requested_field':1}
