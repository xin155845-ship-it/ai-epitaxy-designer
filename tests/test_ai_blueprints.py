import copy
import json
import httpx
import pytest
from jsonschema import Draft202012Validator
from backend.app.ai.assistant import Assistant
from backend.app.ai.providers import AIClient
from backend.app.ai.settings import ProviderConfig
from backend.app.schemas import Project


def draft():
    layer=lambda material:dict(role='周期层',material=material,thickness_nm=None,composition=[],donors_cm3=None,acceptors_cm3=None,interface_after=None,notes='')
    return dict(name='InAs/GaSb十周期超晶格',family='锑化物',device='通用超晶格',substrate='待填',description='按生长+z排列',
                blocks=[dict(label='超晶格周期',repeat=10,layers=[layer('InAs'),layer('GaSb')])],questions=['请填写层厚、掺杂和衬底'],assumptions=[],source_ids=[])


def test_blueprint_roundtrip_preserves_periods_unknowns_and_local_ids():
    from backend.app.ai.blueprints import compile_blueprint
    from backend.app.catalog.service import expanded_layers,export_json,import_json,conversion_issues
    result=compile_blueprint(draft())
    assert result.model_scope=='structure_only'
    assert len(expanded_layers(result))==20
    assert result.blocks[0].repeat==10
    assert all(l.thickness_nm is None and l.donors_cm3 is None for l in result.blocks[0].layers)
    assert result.source_ids==['ai-user-request']
    assert conversion_issues(result)
    assert import_json(export_json(result))==result
    assert len({l.id for b in result.blocks for l in b.layers})==2


@pytest.mark.parametrize('change',[lambda d:d.update(code='exec()'),lambda d:d['blocks'][0].update(repeat=0),lambda d:d['blocks'][0]['layers'][0].update(id='remote-id'),lambda d:d.update(source_ids=['fake-paper']),lambda d:d['blocks'][0]['layers'][0].update(thickness_nm=float('nan'))])
def test_blueprint_rejects_invalid_data_and_invented_sources(change):
    from backend.app.ai.blueprints import compile_blueprint
    data=draft();change(data)
    with pytest.raises(ValueError):compile_blueprint(data)


def test_blueprint_schema_closed_no_dynamic_property_maps():
    from backend.app.ai.blueprints import blueprint_schema
    schema=blueprint_schema();Draft202012Validator(schema).validate(draft())
    def walk(value):
        if isinstance(value,list):
            for v in value:walk(v)
        elif isinstance(value,dict):
            if value.get('type')=='object':
                assert value['additionalProperties'] is False
                assert set(value['required'])==set(value['properties'])
            for v in value.values():walk(v)
    walk(schema)


@pytest.mark.parametrize('prompt,expected',[('搭建10个周期的InAs/GaSb超晶格',True),('搭建GaN/AlGaN量子阱',True),('生成Si/SiGe结构',True),('生成3个GaAs阱，AlGaAs垒',False),('只修改层厚',False)])
def test_auto_generation_routes_materials(prompt,expected):
    from backend.app.ai.blueprints import needs_blueprint
    assert needs_blueprint(prompt)==expected


def test_assistant_generic_creation_real_wire_contract_and_immutable_project():
    p=Project();before=copy.deepcopy(p.model_dump());requests=[]
    def respond(request):
        body=json.loads(request.content);requests.append(body)
        assert 'thickness_nm' in body['messages'][0]['content']
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(draft())}}]})
    config=ProviderConfig(name='local',base_url='http://127.0.0.1:12345/v1',model='test',auth_kind='none',output_mode='json_object')
    blueprint=Assistant(AIClient(transport=httpx.MockTransport(respond))).create_blueprint(config,p,'搭建10个周期的InAs/GaSb超晶格')
    assert blueprint.blocks[0].repeat==10 and p.model_dump()==before and len(requests)==1
