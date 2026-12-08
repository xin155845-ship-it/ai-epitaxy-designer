import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import zipfile
import pytest
from PySide6 import QtCore as C, QtWidgets as W
from backend.app.ai.knowledge import KnowledgeStore
_APP = None

def _close_owned_dialog(widget, app):
    """Delete only a dialog created by this test; other suites own their windows."""
    widget.close()
    widget.deleteLater()
    app.sendPostedEvents(widget, C.QEvent.DeferredDelete)
    app.processEvents()

@pytest.fixture
def dialog(tmp_path):
    global _APP
    from native_app.dialogs.ai_sources import AISourcesDialog
    app = _APP = W.QApplication.instance() or W.QApplication([])
    store = KnowledgeStore(tmp_path / 'knowledge.db')
    d = AISourcesDialog(project_id='p1', store=store)
    yield d, store, app
    _close_owned_dialog(d, app)

def test_explicit_files_keep_text_and_project_scope(dialog, tmp_path):
    d, store, app = dialog
    p = tmp_path / 'density.csv'
    p.write_text('density,unit\n1e12,cm⁻²', encoding='utf-8')
    chunks = d.add_file(p)
    assert 'cm⁻²' in chunks[0].text
    assert not d.selected_sources
    d.source_list.item(0).setCheckState(C.Qt.Checked)
    d.select_for_context()
    assert d.selected_sources[0].id == chunks[0].id
    assert store.search('density', project_id='other') == []
    d.delete_selected_sources()
    assert p.exists() and not store.search('density', project_id='p1')

def test_docx_and_pdf_selected_page(dialog, tmp_path):
    d, store, app = dialog
    docx = tmp_path / 'paper.docx'
    with zipfile.ZipFile(docx, 'w') as z:
        z.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>density cm</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>-2</w:t></w:r></w:p></w:body></w:document>')
    assert 'cm⁻²' in d.add_file(docx)[0].text
    import fitz
    pdf = tmp_path / 'paper.pdf'
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), 'Excluded first page')
        doc.new_page().insert_text((72, 72), 'Selected second page')
        doc.save(pdf)
    with pytest.raises(ValueError): d.add_file(pdf)
    chunks = d.add_file(pdf, pages=[2])
    assert len(chunks) == 1 and chunks[0].page == 2
    assert 'Selected second page' in chunks[0].text
    assert d.parse_pages('1,3-5') == [1, 3, 4, 5]
    with pytest.raises(ValueError): d.parse_pages('0,1-500')

def test_images_only_included_by_explicit_opt_in(dialog, tmp_path):
    from PIL import Image
    d, store, app = dialog
    p = tmp_path / 'figure.png'; Image.new('RGB', (20, 20), 'white').save(p)
    d.add_file(p)
    d.source_list.item(0).setCheckState(C.Qt.Checked)
    d.select_for_context()
    assert d.selected_images == []
    d.send_images_check.setChecked(True)
    d.select_for_context()
    assert d.selected_images[0].startswith('data:image/png;base64,')
    d.source_list.item(0).setCheckState(C.Qt.Unchecked)
    d.select_for_context()
    assert not d.selected_images

def test_memory_reserved_keys_and_candidate_review(dialog):
    d, store, app = dialog
    store.put_memory('p1', '_internal', {'x': 1})
    d.memory_key.setText('总厚度'); d.memory_value.setPlainText('≤200nm')
    assert d.save_memory()
    assert store.get_memory('p1')['总厚度'] == '≤200nm'
    assert store.get_memory('other') == {}
    d.refresh_memory()
    assert d.memory_list.count() == 1
    d.memory_list.setCurrentRow(0); d.delete_memory()
    assert '总厚度' not in store.get_memory('p1')
    d.parameter_name.setText('介电常数'); d.parameter_value.setText('12.9')
    d.parameter_unit.setText('1'); d.parameter_conditions.setText('300K')
    d.parameter_source.setText('manual-source')
    assert d.add_candidate()
    record = store.list_parameter_candidates()[0]
    assert record['status'] == 'pending' and record['project_id'] == 'p1'
    d.candidate_table.selectRow(0); d.review_notes.setPlainText('已对照原文')
    d.review_candidate('reviewed')
    assert store.list_parameter_candidates()[0]['notes'] == '已对照原文'
    d.review_candidate('rejected')
    assert store.list_parameter_candidates()[0]['status'] == 'rejected'

def test_extract_emits_only_checked_sources(dialog, tmp_path):
    d, store, app = dialog
    p = tmp_path/'a.txt'; p.write_text('source', encoding='utf8')
    chunks = d.add_file(p)
    received = []; d.parameter_extract_requested.connect(received.append)
    d.request_parameter_extraction()
    assert not received
    d.source_list.item(0).setCheckState(C.Qt.Checked)
    d.request_parameter_extraction()
    assert received == [chunks]
    assert d.selected_sources == chunks

def test_reload_search_and_xlsx_are_project_local(dialog, tmp_path):
    from native_app.dialogs.ai_sources import AISourcesDialog
    d, store, app = dialog
    path = tmp_path / 'values.xlsx'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="A1" t="inlineStr"><is><t>mobility cm²</t></is></c><c r="B1"><v>1200</v></c></row></sheetData></worksheet>')
    chunks = d.add_file(path)
    assert 'cm²' in chunks[0].text and 'B1=1200' in chunks[0].text
    reopened = AISourcesDialog(project_id='p1', store=store)
    other = AISourcesDialog(project_id='p2', store=store)
    assert reopened.source_list.count() == 1 and other.source_list.count() == 0
    assert reopened.search_sources('mobility')[0].id == chunks[0].id
    assert other.search_sources('mobility') == []
    _close_owned_dialog(reopened, app)
    _close_owned_dialog(other, app)

def test_pdf_images_obey_explicit_selected_page(dialog, tmp_path):
    import fitz
    d, store, app = dialog
    pdf = tmp_path / 'figure.pdf'
    with fitz.open() as doc:
        doc.new_page(width=100, height=100)
        doc.new_page(width=150, height=100)
        doc.save(pdf)
    d.add_file(pdf, pages=[2])
    d.source_list.item(0).setCheckState(C.Qt.Checked)
    d.preview_image()
    assert not d.image_preview.pixmap().isNull()
    d.select_for_context(); assert not d.selected_images
    d.send_images_check.setChecked(True); d.select_for_context()
    assert d.selected_sources[0].page == 2
    assert len(d.selected_images) == 1
    assert d.selected_images[0].startswith('data:image/png;base64,')

def test_owned_dialog_cleanup_preserves_unrelated_window(dialog):
    from shiboken6 import isValid
    d, store, app = dialog
    unrelated = W.QWidget()
    unrelated.setWindowTitle('Owned by another test')
    unrelated.show()
    owned = W.QDialog()
    owned.show()
    app.processEvents()
    try:
        _close_owned_dialog(owned, app)
        assert not isValid(owned)
        assert isValid(unrelated) and unrelated.isVisible()
        unrelated.setWindowTitle('Still usable')
        assert unrelated.windowTitle() == 'Still usable'
    finally:
        _close_owned_dialog(unrelated, app)
