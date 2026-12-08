import pytest
from jsonschema import Draft202012Validator,ValidationError


def test_task_contract_requires_interface_changes_and_allows_explicit_zero():
    from backend.app.ai.proposals import task_proposal_schema
    schema=task_proposal_schema('create')
    root={k:[] for k in ('operations','questions','assumptions','sources')};root.update(title='test',summary='test')
    interface=next(v for v in schema['properties']['operations']['items']['anyOf'] if v['properties']['op']['enum']==['set_interface'])
    changes={k:None for k in interface['properties']['changes']['properties']}
    changes.update(sheet_density_cm2=0.,grading_width_nm=0.)
    root['operations']=[dict(op='set_interface',left_layer_id='new:1',right_layer_id='new:2',changes=changes)]
    Draft202012Validator(schema).validate(root)
    root['operations'][0]['changes']=None
    with pytest.raises(ValidationError):Draft202012Validator(schema).validate(root)


def test_fill_contract_cannot_emit_create_or_irrelevant_fields():
    from backend.app.ai.proposals import task_proposal_schema
    operations=task_proposal_schema('fill')['properties']['operations']['items']['anyOf']
    assert {op['properties']['op']['enum'][0] for op in operations}=={'set_layer','set_interface','set_simulation','set_electrostatics'}
    layer=next(op for op in operations if op['properties']['op']['enum']==['set_layer'])
    assert 'temperature_k' not in layer['properties']['changes']['properties']
    assert 'locked' not in layer['properties']['changes']['properties']
