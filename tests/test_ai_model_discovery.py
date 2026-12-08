import httpx
from backend.app.ai.discovery import discover_models
from backend.app.ai.settings import provider_presets


def test_discovery_is_explicit_and_bounded_no_cross_origin():
    cfg=provider_presets()[1]
    seen=[]
    def endpoint(req):
        seen.append(req)
        assert req.url.host=='api.deepseek.com' and req.url.path=='/v1/models'
        return httpx.Response(200,json={'data':[{'id':'deepseek-chat'},{'id':'deepseek-chat'},{'id':'deepseek-reasoner'}]})
    out=discover_models(cfg,key='test',transport=httpx.MockTransport(endpoint))
    assert out.model_ids==['deepseek-chat','deepseek-reasoner'] and len(seen)==1
    out=discover_models(cfg,key='test',transport=httpx.MockTransport(lambda r:httpx.Response(401,json={'error':'private-key'})))
    assert not out.model_ids and out.status=='authentication_failed' and 'private-key' not in out.model_dump_json()


def test_gemini_filters_non_generating_models_and_ignores_unsafe_next_url():
    cfg=provider_presets()[4]
    out=discover_models(cfg,key='test',transport=httpx.MockTransport(lambda r:httpx.Response(200,json={
        'models':[{'name':'models/text-model','supportedGenerationMethods':['generateContent']},{'name':'models/embed','supportedGenerationMethods':['embedContent']}],
        'nextPageToken':'https://evil.test/?key=secret'})))
    assert out.model_ids==['text-model'] and out.truncated
