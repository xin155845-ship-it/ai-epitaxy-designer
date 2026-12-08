import pytest
from backend.app.schemas import Project

def test_fresh_default_and_json_roundtrip_have_same_key():
    from backend.app.fingerprints import physics_key
    p=Project();q=Project.model_validate_json(p.model_dump_json())
    assert physics_key(p)==physics_key(q)
    raw=p.model_dump();raw['config']['temperature_k']=300.0
    assert physics_key(p)==physics_key(Project.model_validate(raw))

def test_target_change_invalidates_design_but_not_physics_key():
    from backend.app.fingerprints import physics_key,design_key
    p=Project();q=p.model_copy(deep=True);q.target.width_nm=9
    assert physics_key(p)==physics_key(q) and design_key(p)!=design_key(q)

def test_layer_id_changes_cannot_reuse_wrong_region_probabilities():
    from backend.app.fingerprints import physics_key
    p=Project();q=p.model_copy(deep=True);q.structure.layers[0].id='new-layer-id'
    assert physics_key(p)!=physics_key(q)

def test_task_context_has_document_session_and_unique_id():
    from backend.app.fingerprints import TaskContext
    from native_app.model import Document
    a=Document(Project());b=Document(a.project)
    assert a.session_id!=b.session_id
    c=TaskContext.create(a.project,a.session_id)
    assert c.document_session_id==a.session_id and c.task_id
