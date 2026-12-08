import json
import pytest
import httpx
from backend.app.design.search import template
from backend.app.ai.assistant import Assistant
from backend.app.ai.providers import AIClient
from backend.app.ai.settings import ProviderConfig

def client_for(payload):
    return AIClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(payload)}}]})))

def test_natural_language_research_plan_validates_actual_layer_ids():
    p=template()
    payload={'mode':'search','variables':[{'key':'width','scope':'layer','field':'thickness_nm','layer_id':p.structure.layers[1].id,'lower':6,'upper':10,'unit':'nm'}],
             'objectives':[{'metric':'electron_energy_ev','target':1.46,'scale':.01}],'max_evaluations':9}
    config=ProviderConfig(name='test',base_url='http://127.0.0.1:12345/v1',model='test',auth_kind='none',output_mode='json_object')
    plan=Assistant(client_for(payload)).plan(config,p,'扫描第2层厚度6到10nm，9次计算')
    assert plan.variables[0].layer_id==p.structure.layers[1].id and plan.max_evaluations==9
    payload['variables'][0]['layer_id']='missing'
    with pytest.raises(ValueError):Assistant(client_for(payload)).plan(config,p,'扫描')

def test_parameter_extraction_only_accepts_current_selected_source_ids():
    p=template();config=ProviderConfig(name='test',base_url='http://127.0.0.1:12345',model='test',auth_kind='none',output_mode='json_object')
    payload={'records':[{'name':'epsilon','value':12.9,'unit':'1','conditions':'300K','source_id':'source-a','notes':'原文标注'}]}
    assistant=Assistant(client_for(payload))
    records=assistant.extract_parameters(config,p,'摘录参数',sources=[{'id':'source-a','text':'epsilon=12.9','title':'source','page':2,'digest':'abc'}])
    assert records[0]['value']==12.9 and records[0]['verification']=='AI提取，待人工核验'
    payload['records'][0]['source_id']='invented'
    with pytest.raises(ValueError):Assistant(client_for(payload)).extract_parameters(config,p,'摘录',sources=[{'id':'source-a'}])

def test_audit_history_replays_operations_and_rejects_changed_snapshot(tmp_path):
    from backend.app.ai.audit import AuditStore,replay_history
    from backend.app.ai.proposals import compile_proposal,apply_proposal
    from native_app.model import Document
    from backend.app.fingerprints import digest
    p=template();doc=Document(p)
    payload={'title':'change','summary':'','operations':[{'op':'set_layer','layer_id':p.structure.layers[1].id,'changes':{'thickness_nm':9}}],'questions':[],'assumptions':[],'sources':[]}
    compiled=compile_proposal(p,payload,doc.session_id);apply_proposal(doc,compiled)
    entry={'event':'adopt','payload':payload,'input_snapshot':doc.project.model_dump(mode='json'),'base_snapshot_key':digest(p.model_dump()),'adopted_key':digest(doc.project.model_dump())}
    store=AuditStore(tmp_path/'audit.sqlite3');store.append(p.id,entry)
    rows=store.list(p.id);assert len(rows)==1
    result=replay_history(p,rows);assert result.structure.layers[1].thickness_nm==9
    rows[0]['input_snapshot']['structure']['layers'][1]['thickness_nm']=10
    with pytest.raises(ValueError):replay_history(p,rows)

@pytest.mark.parametrize('task',['plan','extract_parameters'])
def test_advanced_tasks_honor_selected_transmission_scope(task):
    from types import SimpleNamespace
    p=template();p.name='private project';selected=p.structure.layers[1].id
    payload={'records':[]} if task=='extract_parameters' else {
        'variables':[{'key':'w','scope':'layer','field':'thickness_nm','layer_id':selected,'lower':6,'upper':10,'unit':'nm'}],
        'objectives':[{'metric':'electron_energy_ev','target':1.46,'scale':.01}]}
    class RecordingClient:
        def generate(self,config,prompt,context,**kwargs):
            self.context=context
            return SimpleNamespace(data=payload)
    client=RecordingClient();assistant=Assistant(client)
    getattr(assistant,task)(None,p,'request',scope='selected',selected_ids=[selected],sources=[{'id':'s','text':'source'}])
    assert [l['id'] for l in client.context['layers']]==[selected]
    assert client.context['interfaces']==[]
    assert 'project_name' not in client.context and 'target' not in client.context
