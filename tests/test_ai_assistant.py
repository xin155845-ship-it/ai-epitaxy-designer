import json
import pytest
from backend.app.design.search import template
from backend.app.physics.core import simulate


def test_selected_context_does_not_send_other_layers_or_project_image():
    from backend.app.ai.assistant import build_context
    p=template();p.structure.layers[0].notes='unselected-private-marker'
    p.name='project-private-marker'
    context=build_context(p,scope='selected',selected_ids=[p.structure.layers[1].id])
    encoded=json.dumps(context,ensure_ascii=False)
    assert 'unselected-private-marker' not in encoded and 'project-private-marker' not in encoded
    assert [l['id'] for l in context['layers']]==[p.structure.layers[1].id]
    assert context['capabilities'][0]['material'] in ('GaAs','AlGaAs')


def test_result_context_rejects_stale_or_failed_prediction():
    from backend.app.ai.assistant import build_context
    p=template();r=simulate(p)
    c=build_context(p,r,purpose='explain')
    assert c['result']['electron_levels_ev'][0]==r['electrons'][0]['energy_ev']
    assert 'psi' not in json.dumps(c)
    p.structure.layers[1].thickness_nm=9
    with pytest.raises(ValueError,match='当前|过期|匹配'):build_context(p,r,purpose='explain')

def test_failed_sp_diagnosis_sends_diagnostics_without_prediction():
    from backend.app.ai.assistant import build_context
    p=template();p.config.grid_scheme='aligned_fv';p.config.dz_nm=.3
    p.config.heavy_holes=False;p.config.refine_check=False
    p.electrostatics.mode='equilibrium_sp';p.electrostatics.max_iterations=10
    p.electrostatics.potential_tolerance_v=1e-12
    p.electrostatics.density_tolerance=1e-12
    r=simulate(p)
    assert not r['electrostatics']['converged']
    summary=build_context(p,r,purpose='diagnose')['result']
    assert summary['diagnostics_only'] is True
    assert summary['diagnostics']
    assert not {'electron_levels_ev','hole_levels_ev','transition'} & summary.keys()
    assert not {'sheet_density_cm2','fermi_level_ev'} & summary['electrostatics'].keys()


def test_one_click_fill_cannot_replace_structure_or_unlock_layer():
    from backend.app.ai.assistant import validate_task_payload
    p=template()
    payload={'title':'fill','summary':'','operations':[{'op':'create_structure','layers':[{'material':'GaAs','thickness_nm':8}]}],'questions':[],'assumptions':[],'sources':[]}
    with pytest.raises(ValueError):validate_task_payload('fill',p,payload)
    payload['operations']=[{'op':'set_layer','layer_id':p.structure.layers[1].id,'changes':{'locked':False}}]
    with pytest.raises(ValueError):validate_task_payload('fill',p,payload)


def test_assistant_returns_compiled_proposal_from_real_wire_response():
    from backend.app.ai.assistant import Assistant
    from backend.app.ai.providers import AIClient
    from backend.app.ai.settings import ProviderConfig
    import httpx
    p=template();identifier=p.structure.layers[1].id
    payload={'title':'change','summary':'阱厚改为9nm','operations':[{'op':'set_layer','layer_id':identifier,'changes':{'thickness_nm':9}}],'questions':[],'assumptions':[],'sources':[]}
    def respond(request):
        sent=json.loads(request.content)
        assert identifier in json.dumps(sent)
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(payload)}}]})
    config=ProviderConfig(name='local',base_url='http://127.0.0.1:12345/v1',model='test',auth_kind='none',output_mode='json_object')
    result=Assistant(AIClient(transport=httpx.MockTransport(respond))).propose(config,p,'session','edit','阱厚改成9nm')
    assert result.candidate.structure.layers[1].thickness_nm==9
    assert p.structure.layers[1].thickness_nm==8

@pytest.mark.parametrize('payload',[{'operations':None},{'operations':[{'op':'set_layer','changes':[]}]}])
def test_malformed_task_payload_is_clean_validation_error(payload):
    from backend.app.ai.assistant import validate_task_payload
    with pytest.raises(ValueError):validate_task_payload('fill',template(),payload)

