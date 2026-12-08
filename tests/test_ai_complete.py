import copy
import pytest
from test_ai_blueprints import draft


def test_incomplete_generic_candidate_is_completed_with_visible_estimates():
    from backend.app.ai.complete import complete_generation
    result=complete_generation(draft(),'搭建10个周期的InAs/GaSb超晶格')
    assert result.blueprint.blocks[0].repeat==10
    assert len(result.exploration.layers)==20
    assert {l.material for l in result.exploration.layers}=={'InAs','GaSb'}
    assert all(l.thickness_nm>0 for l in result.exploration.layers)
    assert all(l.donors_cm3==0 and l.acceptors_cm3==0 for l in result.exploration.layers)
    assert len(result.exploration.materials)==2
    assert any('估算' in a or '假设' in a for a in result.assumptions)
    assert result.blueprint.questions if hasattr(result.blueprint,'questions') else result.blueprint.assumptions
    assert result.blueprint.model_scope=='structure_only'


def test_completion_preserves_explicit_numbers_and_keeps_evidence_honest():
    from backend.app.ai.complete import complete_generation
    payload=draft();payload['blocks'][0]['layers'][0].update(thickness_nm=4.7,donors_cm3=2e16,acceptors_cm3=0)
    result=complete_generation(payload,'保持给定参数')
    assert result.exploration.layers[0].thickness_nm==4.7
    assert result.exploration.layers[0].donors_cm3==2e16
    assert result.exploration.materials[0].basis
    assert any('AI' in a for a in result.assumptions)
    bad=copy.deepcopy(payload);bad['source_ids']=['invented-paper']
    with pytest.raises(ValueError,match='来源'):complete_generation(bad,'x')


def test_vague_local_fallback_is_a_complete_runnable_candidate():
    from backend.app.ai.complete import fallback_generation,compile_numerical
    from backend.app.schemas import Project
    from backend.app.physics.core import simulate
    result=fallback_generation('做一个量子阱','没有可用API')
    assert '本地候选' in result.notice
    compiled=compile_numerical(Project(),result,'test-session')
    assert compiled.apply_allowed and not compiled.questions
    output=simulate(compiled.candidate)
    assert output['electrons']
    assert any('默认' in a for a in result.assumptions)


@pytest.mark.parametrize('text,repeat',[('InAs/GaSb，10个周期',10),('InAs/GaSb十周期',10),('InAs/GaSb 3 periods',3)])
def test_fallback_keeps_requested_materials_and_periods(text,repeat):
    from backend.app.ai.complete import fallback_generation
    result=fallback_generation(text,'JSON格式异常')
    assert result.blueprint.blocks[0].repeat==repeat
    assert len(result.exploration.layers)==2*repeat


def test_complete_contract_accepts_old_draft_and_new_material_table():
    from backend.app.ai.complete import complete_schema,complete_generation
    from jsonschema import Draft202012Validator
    data=draft();data.update(material_parameters=[],simulation=None)
    Draft202012Validator(complete_schema()).validate(data)
    result=complete_generation(data,'x')
    assert result.exploration.states==6


def test_large_period_blueprint_kept_instead_of_silently_truncated():
    from backend.app.ai.complete import complete_generation
    value=draft();value['blocks'][0]['repeat']=10000
    result=complete_generation(value,'10000周期')
    assert result.blueprint.blocks[0].repeat==10000
    assert result.exploration is None
    assert '上限' in result.notice


def test_partial_response_can_keep_actual_structure_instead_of_replacing_it():
    from backend.app.ai.complete import complete_generation
    value={'name':'用户的三周期','blocks':[{'repeat':3,'layers':[{'material':'InAs','thickness_nm':4.1},{'material':'GaSb','thickness_nm':6.2}]}]}
    result=complete_generation(value,'三周期')
    assert len(result.exploration.layers)==6
    assert result.exploration.layers[0].thickness_nm==4.1
    assert result.exploration.layers[1].thickness_nm==6.2
    assert '补全' in '\n'.join(result.assumptions)


def test_ai_complete_real_wire_has_one_call_and_no_mutation():
    import httpx,json
    from backend.app.ai.providers import AIClient
    from backend.app.ai.assistant import Assistant
    from backend.app.ai.settings import ProviderConfig
    from backend.app.schemas import Project
    requests=[]
    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(draft())}}]})
    profile=ProviderConfig(name='local',base_url='http://127.0.0.1:12345/v1',model='fixture',auth_kind='none',output_mode='json_object')
    p=Project();before=p.model_dump()
    result=Assistant(AIClient(transport=httpx.MockTransport(respond))).generate_complete(profile,p,'生成InAs/GaSb十周期')
    assert result.exploration and len(result.exploration.layers)==20
    assert len(requests)==1 and p.model_dump()==before
    assert '估算' in requests[0]['messages'][0]['content']


def test_fallback_preserves_repeated_layers_and_individual_thicknesses():
    from backend.app.ai.complete import fallback_generation
    result=fallback_generation('AlGaAs 20nm / GaAs 8nm / AlGaAs 30nm','QA')
    assert [l.material for l in result.exploration.layers]==['AlGaAs [Al=0.3]','GaAs','AlGaAs [Al=0.3]']
    assert [l.thickness_nm for l in result.exploration.layers]==[20,8,30]


def test_partial_simulation_preserves_structure_and_explicit_settings():
    from backend.app.ai.complete import complete_generation
    value=draft();value['blocks'][0]['layers'][0]['thickness_nm']=4.7
    value['simulation']={'right_potential_v':.2}
    result=complete_generation(value,'InAs/GaSb')
    assert result.exploration.right_potential_v==.2
    assert result.exploration.layers[0].thickness_nm==4.7


def test_non_al_composition_cannot_disappear_into_validated_gaas_route():
    from backend.app.ai.complete import complete_generation
    value=draft();value['blocks'][0]['repeat']=1
    value['blocks'][0]['layers']=[dict(role='层',material='GaAs',thickness_nm=8,composition=[dict(element='In',fraction=.2)],donors_cm3=0,acceptors_cm3=0,interface_after=None,notes='')]
    value['substrate']='GaAs (001)'
    result=complete_generation(value,'用户明确组分')
    assert not result.numerical_compatible
    assert result.blueprint.blocks[0].layers[0].composition=={'In':.2}


def test_qualified_alloy_name_is_losslessly_normalized():
    from backend.app.ai.complete import complete_generation
    value=dict(blocks=[dict(layers=[dict(material='AlGaAs [Al=0.3]',thickness_nm=20),dict(material='GaAs',thickness_nm=8),dict(material='AlGaAs [Al=0.3]',thickness_nm=20)])])
    result=complete_generation(value,'量子阱')
    assert result.blueprint.blocks[0].layers[0].material=='AlGaAs'
    assert result.blueprint.blocks[0].layers[0].composition=={'Al':.3}
    assert result.numerical_compatible


def test_partial_material_table_preserves_explicit_material_values():
    from backend.app.ai.complete import complete_generation
    value=draft();value['blocks'][0]['layers'][0]['thickness_nm']=4.7
    value['material_parameters']=[dict(material='InAs',gap_ev=.37)]
    result=complete_generation(value,'InAs/GaSb')
    assert result.exploration.layers[0].thickness_nm==4.7
    assert result.exploration.materials[0].gap_ev==.37
    assert '补全' in result.exploration.materials[0].basis


def test_single_gaas_explicit_thickness_and_unknown_mixed_material_are_preserved():
    from backend.app.ai.complete import fallback_generation
    result=fallback_generation('GaAs 9nm','QA')
    assert result.exploration.layers[1].thickness_nm==9
    mixed=fallback_generation('InAs 4nm / MoS2 2nm / GaSb 6nm','QA')
    assert [l.material for l in mixed.exploration.layers]==['InAs','MoS2','GaSb']
    assert [l.thickness_nm for l in mixed.exploration.layers]==[4,2,6]


def test_period_count_attached_to_compound_does_not_change_material():
    from backend.app.ai.complete import fallback_generation
    for text in ('InAs/GaSb10周期','InAs/GaSb2个周期','InAs/GaSb，10周期'):
        result=fallback_generation(text,'QA')
        assert [l.material for l in result.exploration.layers[:2]]==['InAs','GaSb']
