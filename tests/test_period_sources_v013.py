import json
import pytest

from backend.app.ai.complete import complete_generation, fallback_generation
from backend.app.periods import block_rows, neighboring_interfaces
from backend.app.physics.exploration import load_exploration, run_exploration
from backend.app.schemas import Project, InterfaceParameters
from native_app.model import Document
from native_app.exploration_document import ExplorationDocument
from native_app.period_editor import bind_existing


def test_twenty_layer_project_edit_third_cycle_undo_save_reopen():
    value=fallback_generation('搭建10个周期的InAs/GaSb超晶格','offline').exploration
    doc=ExplorationDocument(value)
    assert block_rows(value.layers,4)==list(range(0,20,2))
    assert neighboring_interfaces([4],20)==[(3,4),(4,5)]
    assert doc.edit_period(4,'selected','thickness_nm',6.25)
    assert all(doc.value.layers[i].thickness_nm==5. for i in range(20) if i!=4)
    assert doc.value.layers[4].thickness_nm==6.25
    reopened=load_exploration(doc.value.model_dump_json().encode())
    assert reopened==doc.value and len(run_exploration(reopened)['z_nm'])>20
    assert doc.edit_period(4,'all','donors_cm3',2e16)
    assert all(doc.value.layers[i].donors_cm3==(0. if i%2 else 2e16) for i in range(20))
    doc.history()
    assert doc.value==reopened
    doc.history()
    assert doc.value==value
    assert value.materials[0].field_evidence['hole_mass'].kind=='placeholder'
    assert value.materials[0].field_evidence['electron_mass'].kind=='reference'


def test_period_link_protects_locked_layers_and_keeps_internal_interfaces():
    doc=Document(Project())
    a,b=doc.project.structure.layers[:2]
    doc.set_interfaces([InterfaceParameters(left_layer_id=a.id,right_layer_id=b.id,sheet_density_cm2=1e11)])
    doc.repeat_layers(0,1,10)
    assert len(doc.project.interfaces)==10 and len(doc.project.structure.layers)==21
    assert all(record.sheet_density_cm2==1e11 for record in doc.project.interfaces)
    doc.edit_layer(2,locked=True)
    before=doc.project.model_dump()
    with pytest.raises(ValueError,match='锁定'):
        doc.edit_period(0,'all','thickness_nm',7)
    assert doc.project.model_dump()==before
    doc.edit_period(0,'selected','thickness_nm',7)
    assert Project.model_validate_json(doc.project.model_dump_json()).structure.layers[0].period.slot==1
    doc.undo()
    assert doc.project.model_dump()==before


def test_legacy_expanded_block_can_be_bound_without_duplicating_or_inventing_rows():
    data=fallback_generation('InAs/GaSb10周期','offline').exploration.model_dump()
    for layer in data['layers']:
        layer.pop('period')
    for material in data['materials']:
        material.pop('field_evidence')
    old=load_exploration(json.dumps(data).encode())
    assert data==old.model_dump()
    doc=ExplorationDocument(old)
    bind_existing(doc,0,2,10)
    assert len(doc.value.layers)==20 and block_rows(doc.value.layers,4)==list(range(0,20,2))
    doc.layers('delete',4)
    assert all(layer.period is None for layer in doc.value.layers)


def test_partial_material_retains_distinct_evidence_for_supplied_and_filled_fields():
    payload={'blocks':[{'layers':[{'material':'InAs','thickness_nm':4.5}]}],
             'material_parameters':[{'material':'InAs','gap_ev':.6}]}
    material=complete_generation(payload,'x').exploration.materials[0]
    assert material.gap_ev==.6 and material.field_evidence['gap_ev'].kind=='estimate'
    assert material.field_evidence['hole_mass'].kind=='placeholder'
    assert material.field_evidence['dielectric'].kind=='reference'


def test_main_workspace_period_edit_and_material_evidence(monkeypatch,tmp_path):
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path))
    from native_app.window import create_app, MainWindow
    from native_app.period_editor import edit_period
    from PySide6 import QtWidgets as W, QtCore as C
    app=create_app()
    main=MainWindow(recovery_prompt=False)
    original=fallback_generation('InAs/GaSb，10个周期','offline').exploration
    page=main.show_exploration(original)
    try:
        page.layer_table.selectRow(4)
        assert '3.1' in page.layer_table.verticalHeaderItem(4).text()
        def set_thickness():
            dialog=app.activeModalWidget()
            dialog.findChild(W.QLineEdit).setText('6.5')
            dialog.accept()
        C.QTimer.singleShot(0,set_thickness)
        edit_period(page,page.document,4,page.restore_document)
        assert page.read_value().layers[4].thickness_nm==6.5
        page.material_table.item(0,2).setText('0.46')
        m=page.read_value().materials[0]
        assert m.field_evidence['gap_ev'].kind=='user' and m.field_evidence['hole_mass'].kind=='placeholder'
        path=tmp_path/'research.epiexplore.json'
        page.save_project(path)
        saved=load_exploration(path.read_bytes())
        assert saved.layers[4].period.cycle==3 and saved.materials[0].field_evidence['gap_ev'].kind=='user'
    finally:
        main.force_close=True;main.close();app.processEvents()
