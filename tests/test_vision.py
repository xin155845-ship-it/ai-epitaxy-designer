import base64
import io
import json
import httpx
import pytest
from PIL import Image
from backend.app.ai.vision import interpret,VisionError

def image():
    b=io.BytesIO();Image.new('RGB',(20,20),'white').save(b,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(b.getvalue()).decode()

def test_real_adapter_contract_with_explicit_test_transport(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','test-only-secret')
    def handler(req):
        body=json.loads(req.content);assert req.url.path=='/v1/responses'
        assert body['store'] is False and body['text']['format']['type']=='json_schema'
        assert body['input'][0]['content'][1]['type']=='input_image'
        answer={'input_type':'band','fields':[{'role':'width','raw_text':'8nm','value':8,'unit':'nm','region':[.1,.2,.1,.1],'confidence_description':'人工待核验'}],'alternatives':[]}
        return httpx.Response(200,json={'output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(answer)}]}]})
    r=interpret(image(),'band',True,httpx.Client(transport=httpx.MockTransport(handler)))
    assert r.fields[0].value==8 and r.fields[0].confirmed is False
    assert r.calibrated is False

def test_malformed_service_output_and_rate_limit(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','test-only-secret')
    for code,body in [(200,{'output':[]}),(401,{'secret':'upstream response must not leak'}),(429,{})]:
        c=httpx.Client(transport=httpx.MockTransport(lambda _:httpx.Response(code,json=body)))
        with pytest.raises(VisionError) as e: interpret(image(),'band',True,c)
        assert 'secret' not in str(e.value)

def test_bad_image_and_no_consent(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','test-only-secret')
    with pytest.raises(PermissionError): interpret(image(),'band',False)
    with pytest.raises(VisionError,match='格式异常'): interpret('data:image/png;base64,YQ==','band',True)
