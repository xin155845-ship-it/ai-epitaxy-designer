import pytest
from backend.app.schemas import Project, InterfaceParameters
from native_app.model import Document
from backend.app.ai import proposals

def payload(*ops, **kw):
    return dict(title='草案', summary='仅结构与仿真参数', operations=list(ops), questions=[], assumptions=[], sources=[], **kw)

def test_atomic_apply_undo_and_replay():
    d=Document(Project()); original=d.project.model_dump()
    p=proposals.compile_proposal(d.project,payload(dict(op='set_layer',layer_id=d.project.structure.layers[1].id,changes=dict(thickness_nm=9))),d.session_id)
    assert p.apply_allowed and p.differences[0]['before']==8
    proposals.apply_proposal(d,p)
    assert d.project.structure.layers[1].thickness_nm==9 and len(d.past)==1
    with pytest.raises(ValueError): proposals.apply_proposal(d,p)
    d.undo(); assert d.project.model_dump()==original
    with pytest.raises(ValueError): proposals.apply_proposal(d,p)

def test_invalid_field_error_names_operation_and_field():
    p=Project()
    with pytest.raises(ValueError,match=r'operations\[0\].*growth_temperature'):
        proposals.compile_proposal(p,payload(dict(op='set_layer',layer_id=p.structure.layers[1].id,changes={'growth_temperature':700})),'s')

@pytest.mark.parametrize('op', ['set_layer','delete_layer','move_layer','create_structure','insert_layer'])
def test_locked_objects_cannot_change_or_move(op):
    p=Project(); p.structure.layers[1].locked=True; lid=p.structure.layers[1].id
    operations=dict(set_layer=dict(layer_id=lid,changes={'locked':False}),delete_layer=dict(layer_id=lid),move_layer=dict(layer_id=lid,to_index=0),create_structure=dict(layers=[{'material':'GaAs','thickness_nm':8}],substrate='GaAs (001)'),insert_layer=dict(index=0,layer={'material':'GaAs','thickness_nm':1}))
    with pytest.raises(ValueError): proposals.compile_proposal(p,payload(dict(op=op,**operations[op])),'s')

def test_interface_insertion_requires_explicit_removal():
    p=Project(); a,b=p.structure.layers[:2]; p.interfaces=[InterfaceParameters(left_layer_id=a.id,right_layer_id=b.id,sheet_density_cm2=1e11)]
    op=dict(op='insert_layer',index=1,layer=dict(material='GaAs',thickness_nm=1))
    with pytest.raises(ValueError): proposals.compile_proposal(p,payload(op),'s')
    c=proposals.compile_proposal(p,payload(dict(op='remove_interface',left_layer_id=a.id,right_layer_id=b.id),op),'s')
    assert len(c.candidate.structure.layers)==4 and not c.candidate.interfaces

@pytest.mark.parametrize('changes', [{'thickness_nm':float('nan')},{'growth_temperature':700},{'material':'GaN'},{'id':'different'}])
def test_untrusted_changes_rejected(changes):
    p=Project()
    with pytest.raises(ValueError): proposals.compile_proposal(p,payload(dict(op='set_layer',layer_id=p.structure.layers[1].id,changes=changes)),'s')

def test_doping_requires_physics_mode_and_explicit_channel_switch():
    p=Project(); lid=p.structure.layers[1].id
    c=proposals.compile_proposal(p,payload(dict(op='set_layer',layer_id=lid,changes=dict(donors_cm3=1e17))),'s')
    assert not c.apply_allowed and c.questions
    c=proposals.compile_proposal(p,payload(dict(op='set_layer',layer_id=lid,changes=dict(donors_cm3=1e17)),dict(op='set_electrostatics',changes=dict(mode='equilibrium_sp'))),'s')
    assert c.apply_allowed

def test_stale_session_and_same_physics_other_project_rejected():
    d=Document(Project()); c=proposals.compile_proposal(d.project,payload(dict(op='set_simulation',changes=dict(states=3))),d.session_id)
    d.project.name='changed'
    with pytest.raises(ValueError): proposals.apply_proposal(d,c)
    d=Document(c.candidate)
    with pytest.raises(ValueError): proposals.apply_proposal(d,c)

def test_repeat_contiguous_block_total_count_and_cap():
    p=Project(); ids=[l.id for l in p.structure.layers]
    c=proposals.compile_proposal(p,payload(dict(op='repeat_block',layer_ids=ids,count=2)),'s')
    assert len(c.candidate.structure.layers)==6
    assert len({l.id for l in c.candidate.structure.layers})==6
    with pytest.raises(ValueError): proposals.compile_proposal(p,payload(dict(op='repeat_block',layer_ids=ids,count=28)),'s')
    with pytest.raises(ValueError): proposals.compile_proposal(p,payload(dict(op='repeat_block',layer_ids=ids[::2],count=2)),'s')

def test_schema_closed_and_diagnostics_capabilities():
    schema=proposals.proposal_schema()
    assert schema['type']=='object' and schema['additionalProperties'] is False
    p=Project(); p.config.temperature_k=400
    assert any(d['severity']=='error' for d in proposals.check_project(p))

def test_strict_provider_nullable_envelope_compiles():
    p=Project(); schema=proposals.proposal_schema()
    operation_schema=schema['properties']['operations']['items']
    op={k:None for k in operation_schema['properties']}
    change_schema=operation_schema['properties']['changes']['anyOf'][0]
    op.update(op='set_layer',layer_id=p.structure.layers[1].id,changes={k:None for k in change_schema['properties']})
    op['changes']['thickness_nm']=12
    c=proposals.compile_proposal(p,payload(op),'s')
    assert c.candidate.structure.layers[1].thickness_nm==12

@pytest.mark.parametrize('op', [dict(op='create_structure',layers=[{}]),dict(op='set_layer'),dict(op='repeat_block',layer_ids=['x'],count=2),dict(op='set_simulation'),dict(op='insert_layer',index=1),dict(op='set_electrostatics',changes={})])
def test_incomplete_or_empty_operations_raise_valueerror(op):
    with pytest.raises(ValueError): proposals.compile_proposal(Project(),payload(op),'s')

def test_duplicate_new_ids_and_tampered_candidate_rejected():
    p=Project(); lid=p.structure.layers[0].id
    with pytest.raises(ValueError):proposals.compile_proposal(p,payload(dict(op='create_structure',layers=[dict(id=lid,material='GaAs',thickness_nm=8)])),'s')
    d=Document(p); c=proposals.compile_proposal(p,payload(dict(op='set_simulation',changes=dict(states=3))),d.session_id)
    c.candidate.structure.layers[1].thickness_nm=17
    with pytest.raises(ValueError):proposals.apply_proposal(d,c)
    assert not d.past

def test_interface_repeat_and_orphan_delete_rejected():
    p=Project(); a,b=p.structure.layers[:2];p.interfaces=[InterfaceParameters(left_layer_id=a.id,right_layer_id=b.id)]
    for op in [dict(op='repeat_block',layer_ids=[a.id,b.id],count=2),dict(op='delete_layer',layer_id=b.id)]:
        with pytest.raises(ValueError):proposals.compile_proposal(p,payload(op),'s')

@pytest.mark.parametrize('operation',[{'op':[]},{'op':'repeat_block','layer_ids':[{}],'count':2},{'op':'create_structure','layers':[dict(material='AlGaAs',thickness_nm=8)]}])
def test_malformed_json_shapes_are_validation_errors(operation):
    with pytest.raises(ValueError):proposals.compile_proposal(Project(),payload(operation),'s')

@pytest.mark.parametrize('value',[True,'8',10**1000])
def test_numeric_fields_require_finite_typed_numbers(value):
    p=Project()
    with pytest.raises(ValueError):proposals.compile_proposal(p,payload(dict(op='set_layer',layer_id=p.structure.layers[1].id,changes=dict(thickness_nm=value))),'s')

def test_external_potential_accepts_fixed_donors_and_solves_poisson():
    from backend.app.physics.device import simulate_device
    p=Project(); lid=p.structure.layers[1].id
    c=proposals.compile_proposal(p,payload(
        dict(op='set_layer',layer_id=lid,changes=dict(donors_cm3=1e17)),
        dict(op='set_electrostatics',changes=dict(mode='external_potential')),
        dict(op='set_simulation',changes=dict(refine_check=False,heavy_holes=False,states=2,dz_nm=.2))), 's')
    assert c.apply_allowed and not c.questions
    assert any('自由' in warning for warning in c.warnings)
    result=simulate_device(c.candidate)
    electrostatic=result['electrostatics']
    assert max(abs(v) for v in electrostatic['potential_v'])>1e-6
    assert max(abs(v) for v in electrostatic['field_v_m'])>1
    assert max(electrostatic['volume_charge_c_m3'])>0
    assert electrostatic['electron_density_cm3'] is None

def test_new_layer_aliases_bind_generated_stable_ids_and_fixed_interface_charge():
    from backend.app.physics.device import simulate_device
    p=Project()
    c=proposals.compile_proposal(p,payload(
        dict(op='create_structure',substrate='GaAs (001)',layers=[dict(material='AlGaAs',al_fraction=.3,thickness_nm=20),dict(material='GaAs',thickness_nm=8),dict(material='AlGaAs',al_fraction=.3,thickness_nm=20)]),
        dict(op='set_layer',layer_id='new:2',changes=dict(donors_cm3=1e16)),
        dict(op='set_interface',left_layer_id='new:1',right_layer_id='new:2',changes=dict(sheet_density_cm2=1e11)),
        dict(op='set_electrostatics',changes=dict(mode='external_potential')),
        dict(op='set_simulation',changes=dict(refine_check=False,heavy_holes=False,states=2,dz_nm=.2))), 's')
    assert c.apply_allowed
    layers=c.candidate.structure.layers; interface=c.candidate.interfaces[0]
    assert interface.left_layer_id==layers[0].id and interface.right_layer_id==layers[1].id
    assert all(l.id not in {old.id for old in p.structure.layers} and not l.id.startswith('new:') for l in layers)
    assert layers[1].donors_cm3==1e16
    result=simulate_device(c.candidate)['electrostatics']
    assert result['interface_records'][0]['sheet_density_cm2']==1e11
    assert max(abs(v) for v in result['field_v_m'])>1
    assert 'new:1' in proposals.proposal_schema()['properties']['operations']['items']['properties']['left_layer_id']['description']

@pytest.mark.parametrize('alias',['new:0','new:01','new:-1','new:2','new:abc'])
def test_new_aliases_out_of_range_or_malformed_are_rejected(alias):
    create=dict(op='create_structure',layers=[dict(material='GaAs',thickness_nm=8)])
    with pytest.raises(ValueError):proposals.compile_proposal(Project(),payload(create,dict(op='set_layer',layer_id=alias,changes=dict(thickness_nm=9))),'s')

def test_new_alias_before_creation_cannot_bind_existing_layer():
    p=Project();p.structure.layers[0].id='new:1'
    with pytest.raises(ValueError):proposals.compile_proposal(p,payload(dict(op='set_layer',layer_id='new:1',changes=dict(thickness_nm=9))),'s')

def test_alias_keeps_original_creation_identity_after_insert_move_and_repeat():
    c=proposals.compile_proposal(Project(),payload(
        dict(op='create_structure',layers=[dict(material='GaAs',thickness_nm=8),dict(material='GaAs',thickness_nm=9)]),
        dict(op='insert_layer',after_layer_id='new:1',layer=dict(material='GaAs',thickness_nm=1)),
        dict(op='move_layer',layer_id='new:2',to_index=0),
        dict(op='repeat_block',layer_ids=['new:2','new:1'],count=2),
        dict(op='set_layer',layer_id='new:1',changes=dict(thickness_nm=10))), 's')
    assert [l.thickness_nm for l in c.candidate.structure.layers]==[9,10,9,8,1]

def test_strict_schema_nullable_envelope_supports_create_then_interface_alias():
    schema=proposals.proposal_schema()['properties']['operations']['items']['properties']
    def envelope(**values):return dict({k:None for k in schema},**values)
    c=proposals.compile_proposal(Project(),payload(
        envelope(op='create_structure',layers=[dict(material='GaAs',thickness_nm=8),dict(material='GaAs',thickness_nm=8)]),
        envelope(op='set_interface',left_layer_id='new:1',right_layer_id='new:2',changes=dict(sheet_density_cm2=1e11)),
        envelope(op='set_electrostatics',changes=dict(mode='external_potential'))), 's')
    assert c.apply_allowed and len(c.candidate.interfaces)==1
