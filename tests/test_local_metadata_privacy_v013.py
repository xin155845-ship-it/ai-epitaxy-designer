import json
import pytest

from backend.app.ai.assistant import Assistant
from backend.app.ai.complete import fallback_generation
from backend.app.ai.providers import AIClient
from backend.app.ai.settings import ProviderConfig
from backend.app.performance.device_prediction import context_payload
from backend.app.performance.region_context import build_region_context,build_analysis_request

SECRET='LOCAL_ONLY_SENTINEL_V013'


def test_composition_sweep_does_not_send_local_notes_from_endpoints_or_frames():
    model=fallback_generation('InAs/GaSb10周期','offline').exploration
    model.materials[0].field_evidence['ec_ev'].source=SECRET
    raw=model.model_dump()
    context=context_payload('exploration','model',model,None)
    endpoint=raw['materials'][0] | {'unknown_upload_field':SECRET}
    options={'parameter':'composition_fraction','layer_indices':[0],'start':0.,'stop':1.,'points':3,
             'composition_start':endpoint,'composition_stop':endpoint,'private_attachment':SECRET}
    bundle={'kind':'exploration','input_snapshot':raw,'options':options,'frames':[
        {'index':0,'value':0.,'status':'succeeded','input_snapshot':raw,'result':{'input_hash':'test'}}]}
    snapshot=build_region_context(context,'sweep',sweep=bundle,frame_index=0)
    assert SECRET not in json.dumps(snapshot)
    assert snapshot['region_data']['options']['composition_start']['ec_ev']==endpoint['ec_ev']
    assert 'period' not in snapshot['input']['layers'][0]
    # An older caller hands the final boundary a previously prepared snapshot.
    snapshot['region_data']['options']=options
    snapshot['material_parameters'][0]['local_evidence']={'anything':SECRET}
    request=build_analysis_request(snapshot)
    assert SECRET not in json.dumps(request)
    assert request['payload']['context']['region_data']['options']['points']==3
    assert snapshot['region_data']['options']['private_attachment']==SECRET


@pytest.mark.parametrize('protocol',['chat','responses','anthropic','gemini'])
def test_every_provider_omits_local_metadata_but_preserves_scalar_period(protocol):
    cfg=ProviderConfig(name='fixture',base_url='https://example.test/v1',model='model',protocol=protocol,
                       auth_kind='none',output_mode='text')
    context={'inputs':[{'period':{'block':SECRET},'field_evidence':{'extra':SECRET},'x':2}],
             'settings':{'local_evidence':SECRET,'period':14.75}}
    body=AIClient()._request(cfg,'explain',context,None,())[2]
    assert SECRET not in json.dumps(body)
    assert '14.75' in json.dumps(body)


def test_compare_does_not_flatten_editor_metadata_into_diff_paths():
    from backend.app.ai.compare_assistant import _inputs,_diff
    from backend.app.schemas import Project
    from backend.app.periods import PeriodMember
    project=Project()
    old=_inputs(project)
    project.structure.layers[0].period=PeriodMember(block=SECRET,cycle=1,slot=1)
    assert not _diff(old,_inputs(project))
