"""Exercise the real native blueprint workflow without launching worker pools."""
import json
import pytest
from PySide6 import QtCore, QtWidgets as W
from backend.app.catalog.service import CatalogStore, load_catalog
from native_app.dialogs.structure_catalog import StructureCatalogDialog


def fixture_catalog():
    from backend.app.catalog.models import Catalog
    entries = []
    for index in range(8):
        entries.append(dict(
            id=f'entry-{index}', name=f'测试结构{index}', family='GaAs' if index < 6 else 'InP',
            device='量子阱' if index < 6 else '激光器', attachment_index=None,
            description='受控测试蓝图，非实验数据', model_scope='quantum_demo' if index < 6 else 'structure_only',
            substrate='GaAs (001)', blocks=[dict(id='block', label='层块', repeat=1, layers=[dict(
                id=f'layer-{i}', role='阱' if i == 1 else '势垒', material='GaAs' if i == 1 else 'AlGaAs',
                thickness_nm=(8. if i == 1 else 20.) if index < 6 else None,
                composition={} if i == 1 else {'Al': .3}, donors_cm3=0., acceptors_cm3=0.,
                interface_after=None, notes='',
            ) for i in range(3)])], assumptions=['尺寸为演示假设'], limitations=['无器件性能预测'], source_ids=['src'],
        ))
    return Catalog.model_validate(dict(version=1, entries=entries, sources=[dict(
        id='src', title='测试来源记录', url='https://example.org/fixture', locator='fixture',
        evidence_basis='受控测试，不是实际文献', supports=['测试数据架构'],
    )]))


@pytest.fixture
def dialog(tmp_path, monkeypatch):
    app = W.QApplication.instance() or W.QApplication([])
    d = StructureCatalogDialog(None, store=CatalogStore(tmp_path / 'catalog.sqlite3'), catalog=fixture_catalog())
    yield d
    monkeypatch.setattr(d, '_ask_unsaved', lambda: 'discard')
    d.close()
    d.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()


def test_dirty_replacement_cancel_keeps_edits_and_save_then_replaces(dialog, monkeypatch):
    d = dialog
    select_scope(d, 'quantum_demo')
    d.name.setText('已修改待保存')
    original_id = d.blueprint.blueprint_id
    prompts = []
    monkeypatch.setattr(d, '_ask_unsaved', lambda: prompts.append(1) or 'cancel')
    d.select_entry('entry-1')
    assert d.instantiate_selected() is None
    assert d.name.text() == '已修改待保存'
    assert d.blueprint.blueprint_id == original_id
    assert len(prompts) == 1
    monkeypatch.setattr(d, '_ask_unsaved', lambda: 'save')
    d.instantiate_selected()
    assert d.store.load(original_id).name == '已修改待保存'
    assert d.blueprint.id == 'entry-1'
    assert not d.is_dirty()


def test_dirty_invalid_save_cannot_close_or_replace(dialog, monkeypatch):
    d = dialog
    select_scope(d, 'quantum_demo')
    original = d._data['blueprint_id']
    d.layer_table.item(0, 2).setText('nan')
    monkeypatch.setattr(d, '_ask_unsaved', lambda: 'save')
    d.select_entry('entry-1')
    assert d.instantiate_selected() is None
    d.show()
    d.reject()
    assert d.isVisible()
    assert d._data['blueprint_id'] == original
    assert d.layer_table.item(0, 2).text() == 'nan'
    assert '保存' in d.status.text()
    assert not d.close()
    assert d.isVisible()


def test_dirty_discard_close_and_clean_navigation_do_not_repeat_prompt(dialog, monkeypatch):
    d = dialog
    select_scope(d, 'quantum_demo')
    prompts = []
    monkeypatch.setattr(d, '_ask_unsaved', lambda: prompts.append(1) or 'discard')
    d.select_entry('entry-2')
    d.instantiate_selected()
    assert not prompts
    d.name.setText('已修改')
    d.show()
    assert d.close()
    assert not d.isVisible()
    assert len(prompts) == 1


def test_dirty_load_import_cancel_and_manual_save_mark_clean(dialog, tmp_path, monkeypatch):
    d = dialog
    select_scope(d, 'quantum_demo')
    identifier = d.save_current()
    path = tmp_path / 'original.json'
    d.export_current(path)
    d.name.setText('保留编辑')
    monkeypatch.setattr(d, '_ask_unsaved', lambda: 'cancel')
    assert d.load_saved(identifier) is None
    assert d.import_file(path) is None
    assert d.name.text() == '保留编辑'
    d.save_current()
    assert not d.is_dirty()
    monkeypatch.setattr(d, '_ask_unsaved', lambda: pytest.fail('clean state prompted'))
    d.load_saved(identifier)
    d.import_file(path)
    assert not d.is_dirty()


def test_uncommitted_cell_editor_is_dirty_before_window_close(dialog, monkeypatch):
    d = dialog
    select_scope(d, 'quantum_demo')
    d.show()
    d.layer_table.setCurrentCell(0, 2)
    d.layer_table.editItem(d.layer_table.item(0, 2))
    app = W.QApplication.instance()
    app.processEvents()
    cell_editor = app.focusWidget()
    assert isinstance(cell_editor, W.QLineEdit)
    cell_editor.setText('19.87654321')
    prompts = []
    monkeypatch.setattr(d, '_ask_unsaved', lambda: prompts.append(1) or 'cancel')
    assert d.is_dirty()
    d.close()
    assert d.isVisible() and len(prompts) == 1
    assert d.build_blueprint().blocks[0].layers[0].thickness_nm == 19.87654321


def select_scope(d, scope):
    d.scope_filter.setCurrentIndex(d.scope_filter.findData(scope))
    assert d.entries.count()
    d.entries.setCurrentRow(0)
    return d.instantiate_selected()


def test_filter_and_one_click_catalog_instantiation(dialog):
    d = dialog
    assert d.entries.count() == 8
    bp = select_scope(d, 'structure_only')
    assert bp.model_scope == 'structure_only'
    assert d.layer_table.rowCount() == len(bp.blocks[0].layers)
    assert not d.generate_button.isEnabled()
    d.search.setText('no-such-structure-unique')
    assert d.entries.count() == 0
    assert '未找到' in d.details.toPlainText()
    d.search.clear()
    assert d.entries.count()


def test_native_save_reload_import_export_preserve_unknown_and_repeat(dialog, tmp_path):
    d = dialog
    bp = select_scope(d, 'structure_only')
    d.repeat.setValue(10000)
    d.layer_table.item(0, 2).setText('')
    d.layer_table.item(0, 3).setText('{"In": null}')
    d.layer_table.item(0, 4).setText('')
    d.layer_table.item(0, 5).setText('')
    d.layer_table.item(0, 6).setText('{"sheet_density_cm2": null, "grading_width_nm": null, "notes": "待填"}')
    count = d.layer_table.rowCount()
    saved = d.save_current()
    d.load_saved(saved)
    reopened = d.build_blueprint()
    layer = reopened.blocks[0].layers[0]
    assert reopened.blocks[0].repeat == 10000
    assert layer.thickness_nm is None and layer.donors_cm3 is None
    assert layer.composition['In'] is None
    assert layer.interface_after.sheet_density_cm2 is None
    assert d.layer_table.rowCount() == count
    path = tmp_path / 'blueprint.json'
    d.export_current(path, 'json')
    d.import_file(path)
    assert d.build_blueprint().model_dump() == reopened.model_dump()
    with pytest.raises(ValueError):
        d.export_current(tmp_path / 'large.csv', 'csv')
    d.repeat.setValue(1)
    d.export_current(tmp_path / 'layers.csv', 'csv')
    assert (tmp_path / 'layers.csv').read_bytes().startswith(b'\xef\xbb\xbf')


def test_invalid_number_and_unsupported_stay_in_editor(dialog):
    d = dialog
    select_scope(d, 'structure_only')
    with pytest.raises(ValueError):
        d.prepare_simulation()
    assert d.value is None
    d.layer_table.item(0, 2).setText('nan')
    with pytest.raises(ValueError):
        d.build_blueprint()
    d._safe(d.save_current)
    assert d.status.text()
    assert not d.generate_button.isEnabled()


def test_supported_draft_never_mutates_document(dialog):
    from backend.app.design.search import template
    from native_app.model import Document
    from types import SimpleNamespace
    d = dialog
    d.window = SimpleNamespace(doc=Document(template()))
    before = d.window.doc.project.model_dump()
    bp = select_scope(d, 'quantum_demo')
    assert d.generate_button.isEnabled()
    compiled = d.prepare_simulation()
    assert compiled.candidate.structure.layers
    assert d.window.doc.project.model_dump() == before
    assert d.value is compiled


def test_add_remove_blocks_layers_and_block_switch_keep_edits(dialog):
    d = dialog
    select_scope(d, 'structure_only')
    d.layer_table.item(0, 7).setText('人工核对备注')
    d.add_block()
    d.add_layer()
    assert d.layer_table.rowCount() == 2
    d.remove_layer()
    assert d.layer_table.rowCount() == 1
    d.blocks.setCurrentRow(0)
    assert d.layer_table.item(0, 7).text() == '人工核对备注'
    d.blocks.setCurrentRow(1)
    d.remove_block()
    assert d.blocks.count() == len(d.build_blueprint().blocks)


def test_family_device_scope_filters_and_all_six_demo_drafts(dialog):
    from backend.app.design.search import template
    from native_app.model import Document
    from types import SimpleNamespace
    d = dialog
    d.family_filter.setCurrentIndex(d.family_filter.findData('InP'))
    assert d.entries.count() == 2
    d.device_filter.setCurrentIndex(d.device_filter.findData('量子阱'))
    assert d.entries.count() == 0
    d.window = SimpleNamespace(doc=Document(template()))
    for index in range(6):
        d.select_entry(f'entry-{index}')
        d.instantiate_selected()
        compiled = d.prepare_simulation()
        assert compiled.apply_allowed and not compiled.questions
        assert len(compiled.candidate.structure.layers) == 3


def test_invalid_json_does_not_lose_edits_on_block_switch(dialog):
    d = dialog
    select_scope(d, 'structure_only')
    d.add_block()
    d.blocks.setCurrentRow(0)
    d.layer_table.item(0, 3).setText('{"Al": 0.2, "Al": 0.3}')
    d.blocks.setCurrentRow(1)
    assert d.blocks.currentRow() == 0
    assert '重复' in d.status.text()
    assert '0.2' in d.layer_table.item(0, 3).text()
    with pytest.raises(ValueError):
        d.build_blueprint()
    d.layer_table.item(0, 3).setText('{"Al": null}')
    d.blocks.setCurrentRow(1)
    assert d.blocks.currentRow() == 1


def test_interface_form_keeps_zero_and_unknown_distinct(dialog):
    from native_app.dialogs.structure_catalog import InterfaceEditor
    from PySide6.QtWidgets import QDialog
    form = InterfaceEditor(None, dialog)
    try:
        form.present.setChecked(True)
        form.sheet.setText('0')
        form.width.clear()
        form.notes.setPlainText('待核对的层后界面')
        form.accept()
        assert form.result() == QDialog.DialogCode.Accepted
        assert form.value['sheet_density_cm2'] == 0.
        assert form.value['grading_width_nm'] is None
        form.present.setChecked(False)
        form.accept()
        assert form.value is None
    finally:
        form.deleteLater()


def test_last_layer_and_block_cannot_be_removed_and_browsing_retains_provenance(dialog):
    d = dialog
    select_scope(d, 'structure_only')
    original_sources = d.current_sources.toPlainText()
    d.select_entry('entry-0')
    assert d.current_sources.toPlainText() == original_sources
    assert d.blueprint.model_scope == 'structure_only'
    with pytest.raises(ValueError):
        d.remove_block()
    d.layer_table.setCurrentCell(0, 0)
    d.remove_layer()
    d.remove_layer()
    with pytest.raises(ValueError):
        d.remove_layer()


def test_reordering_preserves_stable_ids_and_explicit_parameters(dialog):
    d = dialog
    select_scope(d, 'quantum_demo')
    first_id = d.blueprint.blocks[0].layers[0].id
    precise = '0.12345678912345678'
    d.layer_table.item(0, 2).setText(precise)
    d.layer_table.setCurrentCell(0, 0)
    d.move_layer(1)
    assert d.blueprint.blocks[0].layers[1].id == first_id
    assert d.blueprint.blocks[0].layers[1].thickness_nm == float(precise)
    d.add_block()
    added_id = d.blueprint.blocks[1].id
    d.move_block(-1)
    assert d.blueprint.blocks[0].id == added_id
    assert d.blueprint.blocks[1].layers[1].id == first_id


def test_enter_in_name_does_not_reinstantiate_or_accept_blueprint(dialog):
    from PySide6.QtTest import QTest
    d = dialog
    select_scope(d, 'quantum_demo')
    d.name.setText('人工命名，保留编辑')
    d.show()
    d.name.setFocus()
    W.QApplication.processEvents()
    QTest.keyClick(d.name, QtCore.Qt.Key.Key_Return)
    assert d.name.text() == '人工命名，保留编辑'
    assert d.value is None


def test_actual_sourced_catalog_all_six_demos_compile_in_native_editor(tmp_path):
    from backend.app.design.search import template
    from native_app.model import Document
    from types import SimpleNamespace
    app = W.QApplication.instance() or W.QApplication([])
    catalog = load_catalog()
    assert len(catalog.entries) >= 17
    assert all(s.url.startswith(('http://', 'https://')) for s in catalog.sources)
    demos = [entry for entry in catalog.entries if entry.model_scope == 'quantum_demo']
    assert len(demos) == 6
    d = StructureCatalogDialog(None, store=CatalogStore(tmp_path / 'actual.sqlite3'), catalog=catalog)
    d.window = SimpleNamespace(doc=Document(template()))
    try:
        for entry in demos:
            d.select_entry(entry.id)
            d.instantiate_selected()
            assert d.generate_button.isEnabled(), entry.id + ': ' + d.capability.text()
            assert d.prepare_simulation().apply_allowed
    finally:
        d.close()
        d.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        app.processEvents()
