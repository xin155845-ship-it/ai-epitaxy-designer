from types import SimpleNamespace
import pytest
from backend.app.design.search import template
from backend.app.fingerprints import digest
from native_app.model import Document
from native_app.workspace_context import active_context, project_result_context


def test_visible_exploration_never_falls_back_to_hidden_project():
    value=template()
    page=SimpleNamespace(workspace_id='visible',read_value=lambda:value,
                         result={'input_hash':digest(value.model_dump(mode='json')),'ec_ev':[2.]})
    owner=SimpleNamespace(doc=Document(template()),active_exploration=lambda:page)
    owner.doc.result={'hidden':True}
    context=active_context(owner)
    assert context.identity=='visible' and context.kind=='exploration'
    context.result['ec_ev'][0]=9
    assert page.result['ec_ev']==[2.]
    with pytest.raises(ValueError,match='通用材料'):
        project_result_context(owner)
    value.revision+=1
    assert active_context(owner).result is None


def test_project_context_is_a_snapshot_and_rejects_stale_result():
    owner=SimpleNamespace(doc=Document(template()),active_exploration=lambda:None)
    owner.doc.result={'input_hash':'old'}
    context=active_context(owner)
    assert context.result is None
    context.value.name='changed copy'
    assert owner.doc.project.name!='changed copy'
