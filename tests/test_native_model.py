import pytest
from backend.app.schemas import Project
from native_app.model import Document

def test_edit_undo_invalidates_result():
    d=Document(Project()); before=d.project.model_dump()
    d.edit_layer(1, thickness_nm=10)
    assert d.project.structure.layers[1].thickness_nm==10
    assert before['structure']['layers'][1]['thickness_nm']==8
    d.undo(); assert d.project.structure.layers[1].thickness_nm==8
    d.redo(); assert d.project.structure.layers[1].thickness_nm==10

def test_locked_layer_and_invalid_edit_are_atomic():
    d=Document(Project()); d.edit_layer(1,locked=True)
    with pytest.raises(ValueError): d.edit_layer(1,thickness_nm=9)
    assert d.project.structure.layers[1].thickness_nm==8
    d.edit_layer(1,locked=False)
    with pytest.raises(ValueError): d.edit_layer(1,thickness_nm=-1)
    assert d.project.structure.layers[1].thickness_nm==8
