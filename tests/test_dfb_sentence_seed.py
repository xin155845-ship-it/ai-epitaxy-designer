import pytest

from backend.app.ai.complete import complete_generation, fallback_generation
from backend.app.physics.exploration import run_exploration


def test_plain_dfb_request_builds_device_and_runs():
    result = fallback_generation('设计目标1310nm的**DFB**激光器', '离线')
    value = result.exploration
    assert '1310nm' in value.name and 'DFB' in value.name
    assert value.layers[0].material == 'InP'
    assert sum('有源量子阱' in layer.notes for layer in value.layers) == 8
    assert any('光栅' in layer.notes for layer in value.layers)
    assert any('设计目标' in note for note in value.assumptions)
    assert all(layer.thickness_nm != 1310 for layer in value.layers)
    solved = run_exploration(value)
    assert solved['input_snapshot'] == value.model_dump(mode='json')
    assert max(solved['ec_ev']) - min(solved['ec_ev']) > 0.1


def test_dfb_well_count_and_well_thickness_are_editable_inputs():
    value = fallback_generation('1.31μm分布反馈激光器，3个量子阱，阱厚7nm', '离线').exploration
    wells = [layer for layer in value.layers if '有源量子阱' in layer.notes]
    assert len(wells) == 3
    assert all(layer.thickness_nm == 7 for layer in wells)
    assert '1310nm' in value.name


def test_plausible_json_for_an_unrelated_device_cannot_replace_dfb():
    from backend.app.ai.device_seed import qualify_device_candidate
    ordinary = complete_generation({'layers': [{'material': 'GaAs', 'thickness_nm': 8}]}, '做个阱')
    with pytest.raises(ValueError):
        qualify_device_candidate(ordinary, '1310nm DFB 外延结构')
    assert qualify_device_candidate(ordinary, '做个阱') is ordinary


def test_dfb_preserves_chinese_count_temperature_and_alternative_family():
    from backend.app.ai.device_seed import device_fallback, qualify_device_candidate
    result = device_fallback('生成1310nmDFB，十二个量子阱，井宽7nm，温度77K', '离线')
    assert result.exploration.temperature_k == 77
    wells = [layer for layer in result.exploration.layers if '有源量子阱' in layer.notes]
    assert len(wells) == 12 and all(layer.thickness_nm == 7 for layer in wells)
    with pytest.raises(ValueError):
        qualify_device_candidate(result, '生成1310nmDFB，三个量子阱')
    assert device_fallback('氮化镓1310nm DFB', '离线') is None


@pytest.mark.parametrize('stream', [False, True])
def test_complete_request_reserves_the_deepseek_budget_for_visible_json(stream):
    import json
    import httpx
    from backend.app.ai.assistant import Assistant
    from backend.app.ai.providers import AIClient
    from backend.app.ai.settings import ProviderConfig
    from backend.app.schemas import Project
    from pathlib import Path
    project = Project.model_validate_json((Path(__file__).resolve().parents[1] / 'examples/single.json').read_bytes())
    bodies = []
    def respond(req):
        bodies.append(json.loads(req.content))
        value = {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"layers":[{"material":"GaAs"}]}'}}]}
        return httpx.Response(200, json=value)
    client = AIClient(transport=httpx.MockTransport(respond))
    if stream:
        client.event_callback = lambda event: None
    profile = ProviderConfig(name='demo',base_url='https://api.deepseek.com/v1',model='deepseek-flash',
                             auth_kind='none',output_mode='json_object')
    result = Assistant(client).generate_complete(profile, project, '生成一个量子阱')
    assert result.exploration
    assert len(bodies) == 1 and bodies[0].get('thinking') == {'type':'disabled'}
    assert profile.max_output_tokens == bodies[0]['max_tokens']
