import pytest
from backend.app.design.search import template
from native_app.model import Document


def test_interface_edits_honor_both_adjacent_locks_and_undo():
    p=template();doc=Document(p);left,right=p.structure.layers[:2]
    record={'left_layer_id':left.id,'right_layer_id':right.id,'sheet_density_cm2':1e11}
    doc.set_interfaces([record]);assert doc.project.interfaces[0].sheet_density_cm2==1e11
    doc.edit_layer(1,locked=True);before=doc.project.model_dump()
    with pytest.raises(ValueError,match='锁定'):doc.set_interfaces([])
    assert doc.project.model_dump()==before
    doc.undo();doc.set_interfaces([]);doc.undo()
    assert len(doc.project.interfaces)==1


def test_layer_deletion_never_reassigns_charged_interface():
    doc=Document(template());layers=doc.project.structure.layers
    doc.set_interfaces([{'left_layer_id':layers[0].id,'right_layer_id':layers[1].id,'sheet_density_cm2':-1e11}])
    before=doc.project.model_dump()
    with pytest.raises(ValueError):doc.change(lambda p:p['structure']['layers'].pop(1))
    assert doc.project.model_dump()==before
