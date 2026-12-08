import csv
import io
import json
from copy import deepcopy
import pytest


def entry():
    return dict(id='demo-qw',name='示例量子阱',family='GaAs',device='QW',attachment_index=None,description='仅演示',model_scope='quantum_demo',substrate='GaAs (001)',blocks=[dict(id='period',label='周期',repeat=1,layers=[dict(id='barrier',role='barrier',material='AlGaAs',thickness_nm=20.,composition={'Al':.3},donors_cm3=0.,acceptors_cm3=0.,interface_after=None,notes=''),dict(id='well',role='well',material='GaAs',thickness_nm=8.,composition={},donors_cm3=0.,acceptors_cm3=0.,interface_after=None,notes=''),dict(id='cap',role='barrier',material='AlGaAs',thickness_nm=20.,composition={'Al':.3},donors_cm3=0.,acceptors_cm3=0.,interface_after=None,notes='')])],assumptions=['尺寸为演示假设'],limitations=['无器件性能预测'],source_ids=['src'])


def test_catalog_validates_sources_and_copies(tmp_path):
    from backend.app.catalog import load_catalog, instantiate
    raw=dict(version=1,sources=[dict(id='src',title='文献',url='https://example.org/paper',locator='Fig. 1',evidence_basis='结构',supports=['架构'])],entries=[entry()])
    path=tmp_path/'catalog.json'; path.write_text(json.dumps(raw),encoding='utf-8')
    catalog=load_catalog(path); b=instantiate(catalog.entries[0]); b.blocks[0].layers[0].thickness_nm=30
    assert catalog.entries[0].blocks[0].layers[0].thickness_nm==20
    raw['entries'][0]['source_ids']=['unknown']; path.write_text(json.dumps(raw),encoding='utf-8')
    with pytest.raises(ValueError):load_catalog(path)


def test_roundtrip_unknowns_and_bounded_expansion(tmp_path):
    from backend.app.catalog import instantiate, export_json, import_json, export_csv, expanded_layers, CatalogStore
    raw=entry(); raw['blocks'][0]['layers'][0]['thickness_nm']=None
    b=instantiate(raw); reopened=import_json(export_json(b)); assert reopened.model_dump()==b.model_dump()
    rows=list(csv.DictReader(io.StringIO(export_csv(b).decode('utf-8-sig'))))
    assert rows[0]['thickness_nm']=='' and rows[0]['block_id']=='period'
    assert expanded_layers(b)[0]['layer_id']=='barrier'
    store=CatalogStore(tmp_path/'saved.sqlite3'); key=store.save(b)
    assert store.load(key).model_dump()==b.model_dump() and len(store.list())==1
    b.name='已改'; assert store.save(b)==key and store.load(key).name=='已改'
    assert len(store.list())==1; store.delete(key)
    assert store.list()==[]
    with pytest.raises(ValueError):store.load(key)
    b.blocks[0].repeat=10000
    assert import_json(export_json(b)).blocks[0].repeat==10000
    with pytest.raises(ValueError,match='5000'):export_csv(b)


@pytest.mark.parametrize('mutate',[
    lambda x:x.update(unknown=1),
    lambda x:x['blocks'][0].update(repeat=True),
    lambda x:x['blocks'][0].update(repeat=10001),
    lambda x:x['blocks'][0]['layers'][0].update(thickness_nm=float('nan')),
    lambda x:x['blocks'][0]['layers'][0].update(donors_cm3=-1),
    lambda x:x['blocks'][0]['layers'][1].update(id='barrier'),
    lambda x:x['blocks'][0]['layers'][0].update(composition={'Al':1.1}),
    lambda x:x['blocks'][0]['layers'][0].update(notes='x'*4001),
])
def test_strict_blueprint_rejects_invalid(mutate):
    from backend.app.catalog import instantiate
    raw=entry(); mutate(raw)
    with pytest.raises(ValueError):instantiate(raw)


def test_import_rejects_duplicate_keys_nonfinite_and_oversize():
    from backend.app.catalog import import_json
    for value in ['{"id":"x","id":"y"}','{"value":NaN}',b'x'*2_000_001]:
        with pytest.raises(ValueError):import_json(value)


def test_supported_conversion_simulates_and_undo_preserves_original():
    from backend.app.catalog import instantiate, compile_supported
    from backend.app.schemas import Project
    from backend.app.ai.proposals import apply_proposal
    from native_app.model import Document
    from backend.app.physics.core import simulate
    d=Document(Project()); original=d.project.model_dump()
    c=compile_supported(d.project,instantiate(entry()),d.session_id)
    assert c.apply_allowed and c.candidate.config.temperature_k==300
    assert c.candidate.config.dz_nm==.2 and len(c.candidate.structure.layers)==3
    assert simulate(c.candidate)['diagnostics']['model_applicable']
    apply_proposal(d,c); d.undo(); assert d.project.model_dump()==original


@pytest.mark.parametrize('mutate',[
    lambda x:x.update(model_scope='structure_only'),
    lambda x:x.update(substrate='InP'),
    lambda x:x['blocks'][0].update(repeat=28),
    lambda x:x['blocks'][0]['layers'][0].update(thickness_nm=None),
    lambda x:x['blocks'][0]['layers'][0].update(material='GaN'),
    lambda x:x['blocks'][0]['layers'][0].update(composition={'Al':.4}),
    lambda x:x['blocks'][0]['layers'][0].update(composition={'Al':.3,'strain':.1}),
    lambda x:x['blocks'][0]['layers'][0].update(donors_cm3=None),
    lambda x:x['blocks'][0]['layers'][0].update(donors_cm3=1e17),
    lambda x:x['blocks'][0]['layers'][0].update(interface_after=dict(sheet_density_cm2=1e11,grading_width_nm=0.,notes='电荷')),
    lambda x:x['blocks'][0]['layers'][-1].update(interface_after=dict(sheet_density_cm2=0.,grading_width_nm=0.,notes='外界面')),
])
def test_conversion_blocks_missing_or_unsupported_physics(mutate):
    from backend.app.catalog import instantiate, conversion_issues, compile_supported
    from backend.app.schemas import Project
    raw=entry(); mutate(raw); b=instantiate(raw)
    assert conversion_issues(b)
    with pytest.raises(ValueError):compile_supported(Project(),b,'s')


def test_conversion_rebinds_direction_and_preserves_review_of_removed_charge_and_settings():
    from backend.app.catalog import instantiate, compile_supported
    from backend.app.schemas import Project, InterfaceParameters
    p=Project(); a,b=p.structure.layers[:2]
    p.interfaces=[InterfaceParameters(left_layer_id=a.id,right_layer_id=b.id,sheet_density_cm2=-1e11)]
    p.electrostatics.mode='external_potential'
    raw=entry(); raw['blocks'][0]['layers'][0]['interface_after']=dict(sheet_density_cm2=0.,grading_width_nm=.4,notes='按+z')
    c=compile_supported(p,instantiate(raw),'s')
    assert c.questions and c.payload['operations'][0]['op']=='remove_interface'
    i=c.candidate.interfaces[0]; assert i.left_layer_id==c.candidate.structure.layers[0].id
    assert i.right_layer_id==c.candidate.structure.layers[1].id and i.grading_width_nm==.4
    assert c.candidate.config.grid_scheme=='aligned_fv'
    p.structure.layers[0].locked=True
    with pytest.raises(ValueError,match='锁定'):compile_supported(p,instantiate(raw),'s')


def test_conversion_checks_actual_domain_and_nested_mutation_validation():
    from backend.app.catalog import instantiate, conversion_issues, validate_blueprint
    raw=entry(); raw['blocks'][0]['repeat']=11
    b=instantiate(raw)
    assert any('500' in issue for issue in conversion_issues(b))
    b.blocks[0].layers[0].composition['Al']=float('nan')
    with pytest.raises(ValueError):validate_blueprint(b)


def test_grading_width_and_unknown_interface_are_not_silently_normalized():
    from backend.app.catalog import instantiate, conversion_issues
    raw=entry(); raw['blocks'][0]['layers'][0]['interface_after']=dict(sheet_density_cm2=None,grading_width_nm=None,notes='未知')
    assert conversion_issues(instantiate(raw))
    raw['blocks'][0]['layers'][0]['interface_after']=dict(sheet_density_cm2=0.,grading_width_nm=9.,notes='过宽')
    assert conversion_issues(instantiate(raw))


def test_catalog_rejects_boolean_version_duplicate_entries_and_attachment(tmp_path):
    from backend.app.catalog import load_catalog
    raw=dict(version=True,sources=[dict(id='src',title='文献',url='https://example.org',locator='Fig1',evidence_basis='架构',supports=['结构'])],entries=[entry()])
    path=tmp_path/'c.json'
    path.write_text(json.dumps(raw),encoding='utf-8')
    with pytest.raises(ValueError):load_catalog(path)
    raw['version']=1; raw['entries'].append(deepcopy(raw['entries'][0]))
    path.write_text(json.dumps(raw),encoding='utf-8')
    with pytest.raises(ValueError):load_catalog(path)
    raw['entries'][1]['id']='another'; raw['entries'][0]['attachment_index']=1; raw['entries'][1]['attachment_index']=1
    path.write_text(json.dumps(raw),encoding='utf-8')
    with pytest.raises(ValueError):load_catalog(path)


def test_conversion_preflights_solver_note_bounds():
    from backend.app.catalog import instantiate, conversion_issues
    raw=entry(); raw['blocks'][0]['layers'][0]['notes']='x'*2001
    assert conversion_issues(instantiate(raw))


def test_csv_unknown_doping_stays_empty_and_formula_text_is_inert():
    from backend.app.catalog import instantiate, export_csv
    raw=entry(); raw['blocks'][0]['layers'][0].update(donors_cm3=None, notes='=1+1')
    row=list(csv.DictReader(io.StringIO(export_csv(instantiate(raw)).decode('utf-8-sig'))))[0]
    assert row['donors_cm3']=='' and row['notes']=="'=1+1"


def test_conversion_requires_review_before_removing_existing_volume_charge():
    from backend.app.catalog import instantiate, compile_supported
    from backend.app.schemas import Project
    p=Project(); p.structure.layers[0].donors_cm3=1e17
    c=compile_supported(p,instantiate(entry()),'s')
    assert not c.apply_allowed and any('体掺杂' in q for q in c.questions)
