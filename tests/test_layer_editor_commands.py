import pytest
from native_app.model import Document
from backend.app.design.search import template
from backend.app.schemas import InterfaceParameters


def test_repeat_layer_block_unique_ids_and_one_undo():
    doc=Document(template());before=doc.project.model_dump()
    doc.repeat_layers(0,1,3)
    assert len(doc.project.structure.layers)==7
    assert len({l.id for l in doc.project.structure.layers})==7
    doc.undo();assert doc.project.model_dump()==before


def test_reordering_cannot_rebind_or_remove_locked_interface():
    doc=Document(template());layers=doc.project.structure.layers
    doc.set_interfaces([InterfaceParameters(left_layer_id=layers[0].id,right_layer_id=layers[1].id,sheet_density_cm2=1e11)])
    values=[l.model_dump() for l in layers];values[0],values[1]=values[1],values[0]
    assert doc.replace_layers(values)==1
    assert not doc.project.interfaces
    doc.undo();doc.edit_layer(0,locked=True)
    with pytest.raises(ValueError):doc.replace_layers(values)
