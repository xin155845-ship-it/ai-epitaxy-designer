import os, time
from pathlib import Path
import pytest
from PySide6 import QtCore
from native_app.window import create_app, MainWindow

@pytest.fixture
def window():
    app=create_app();w=MainWindow(recovery_prompt=False);w.show();app.processEvents()
    yield app,w
    w.force_close=True;w.close();w.pool.waitForDone(5000)

def wait(app,w):
    end=time.monotonic()+15
    while w.job and time.monotonic()<end:app.processEvents();time.sleep(.01)
    assert w.job is None

def test_native_widgets_calculate_and_target_invalidation(window):
    app,w=window
    w.layers.item(1,2).setText('9')
    assert w.doc.project.structure.layers[1].thickness_nm==9
    w.run_action.trigger();wait(app,w)
    assert w.current_result() and w.levels.rowCount()>0
    w.width.setValue(10)
    assert not w.current_result()
    with pytest.raises(ValueError):w.export_to('work/should-not-exist.zip')
    w.history(False);assert w.current_result()

def test_new_document_does_not_inherit_finished_result(window):
    app,w=window;w.calculate()
    # Switch document while old calculation is pending; its result must remain stale.
    from native_app.model import Document
    from backend.app.design.search import template
    w.doc=Document(template(2));w.refresh();wait(app,w)
    assert not w.current_result()
    assert w.doc.result is None
    assert w.levels.rowCount()==0
    assert '只读旧快照' in w.log.toPlainText()
    assert w.tasks.archive.recent()

def test_local_sketch_calibration(window):
    app,w=window
    from native_app.sketch import SketchDialog
    dialog=SketchDialog(w)
    dialog.data='test';dialog.anchors=[(0,0),(100,100)];dialog.trace=[(10,20),(90,80)]
    dialog.confirm.setChecked(True);dialog.apply()
    assert dialog.value['points'][0]==pytest.approx((4.8,.24))
    assert dialog.value['points'][1]==pytest.approx((43.2,.06))
    dialog.close()

def test_candidate_invalidation_and_lock_guard(window):
    app,w=window
    w.candidates=[{'project':w.doc.project.model_dump()}]
    w.doc.edit_layer(1,locked=True);w.refresh()
    assert not w.candidates
    with pytest.raises(ValueError):w.adopt()

def test_saved_result_restores_for_exact_input(window):
    app,w=window;w.calculate();wait(app,w);w.save()
    original=w.doc.result['input_hash'];w.doc.result=None;w.restore_result()
    assert w.current_result() and w.doc.result['input_hash']==original
    w.doc.edit_layer(1,thickness_nm=11);w.restore_result()
    assert w.doc.result is None

def test_refinement_failure_keeps_original_document(window,monkeypatch):
    app,w=window
    from backend.app.schemas import SearchOptionsV2
    from backend.app.design.search import search
    p=w.doc.project.model_copy(deep=True)
    w.start('搜索',lambda progress,cancel:search(p,SearchOptionsV2(samples_per_axis=2),progress,cancel));wait(app,w)
    before=w.doc.project.model_dump()
    def failure(*args,**kwargs):raise ValueError('refinement failed')
    monkeypatch.setattr('native_app.window.simulate',failure)
    w.adopt();wait(app,w)
    assert w.doc.project.model_dump()==before

def test_sorted_candidate_adopts_correct_id(window):
    app,w=window
    from backend.app.schemas import SearchOptionsV2
    from backend.app.design.search import search
    p=w.doc.project.model_copy(deep=True)
    w.start('搜索',lambda progress,cancel:search(p,SearchOptionsV2(samples_per_axis=2),progress,cancel));wait(app,w)
    w.candidate_table.setSortingEnabled(True);w.candidate_table.sortItems(0,QtCore.Qt.SortOrder.DescendingOrder);w.candidate_table.selectRow(0)
    cid=w.candidate_table.item(0,0).data(QtCore.Qt.ItemDataRole.UserRole)
    expected=next(c for c in w.candidates if c['candidate_id']==cid)['project']['id']
    w.adopt();wait(app,w)
    assert w.doc.project.id==expected and w.current_result()

def test_installer_shutdown_preserves_changed_document(window):
    from desktop import shutdown_window
    from backend.app.storage import store
    app,w=window;w.doc.edit_layer(1,thickness_nm=12)
    assert shutdown_window(w)
    assert store.load(w.doc.project.id).structure.layers[1].thickness_nm==12

def test_autosave_is_separate_from_saved_versions(window):
    from backend.app.storage import recovery,store
    app,w=window;w.save();versions=len(store.versions(w.doc.project.id))
    w.layers.item(1,2).setText('11');w.draft_timer.start(20)
    deadline=time.monotonic()+2
    while not list(recovery.draft_directory().glob(w.doc.session_id+'.json')) and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    assert list(recovery.draft_directory().glob(w.doc.session_id+'.json'))
    assert len(store.versions(w.doc.project.id))==versions
    assert store.load(w.doc.project.id).structure.layers[1].thickness_nm==8
    w.save();assert not list(recovery.draft_directory().glob(w.doc.session_id+'.json'))

def test_native_comparison_renders_saved_results(window):
    from native_app.dialogs.compare import CompareDialog
    from backend.app.comparison import ComparisonEntry
    from backend.app.storage import store
    app,w=window;w.calculate();wait(app,w);w.save();r=w.doc.result
    assert any(x['result_key'] for x in store.comparison_records())
    d=CompareDialog(w);d.set_entries([ComparisonEntry(w.doc.project.id,1,w.result_key(),'基准',r)]);d.show();app.processEvents()
    assert d.table.rowCount()==1 and d.report['curves']
    d.close()

def test_candidates_initially_select_best_score(window):
    app,w=window
    from backend.app.schemas import SearchOptionsV2
    from backend.app.design.search import search
    p=w.doc.project.model_copy(deep=True)
    w.start('搜索',lambda progress,cancel:search(p,SearchOptionsV2(samples_per_axis=2),progress,cancel));wait(app,w)
    cid=w.candidate_table.item(0,0).data(QtCore.Qt.ItemDataRole.UserRole)
    assert next(c['score'] for c in w.candidates if c['candidate_id']==cid)==min(c['score'] for c in w.candidates)

def test_recovery_write_failure_preserves_original_draft(window,monkeypatch):
    from backend.app.storage import recovery
    from backend.app.schemas import Project
    from PySide6 import QtWidgets as W
    app,w=window;cleared=[];p=Project(name='恢复副本')
    monkeypatch.setattr(recovery,'list_recoverable_drafts',lambda:[{'project':p,'saved_at':'2026-10-28T00:00:00','session_id':'prior-crash'}])
    monkeypatch.setattr(W.QInputDialog,'getItem',lambda *args,**kw:(args[3][0],True))
    monkeypatch.setattr(recovery,'clear_draft',lambda session:cleared.append(session))
    def full(*args):raise OSError('disk full')
    monkeypatch.setattr(recovery,'save_draft',full)
    w.offer_recovery()
    assert 'prior-crash' not in cleared

def test_history_menu_executes_real_dialog(window,monkeypatch):
    from PySide6 import QtWidgets as W
    app,w=window;w.calculate();wait(app,w);opened=[]
    monkeypatch.setattr(W.QDialog,'exec',lambda dialog:opened.append(dialog.windowTitle()) or 0)
    w.history_dialog()
    assert '搜索与扫描历史' in opened

def test_candidate_sort_is_numeric_across_ten(window):
    from backend.app.schemas import SearchOptionsV2
    from backend.app.design.search import search
    app,w=window;w.doc.project.target.width_nm=.2;p=w.doc.project.model_copy(deep=True)
    w.start('搜索',lambda progress,cancel:search(p,SearchOptionsV2(well_width_range_nm=(8,14),samples_per_axis=3,weights={'width':1}),progress,cancel));wait(app,w)
    displayed=[float(w.candidate_table.item(i,0).text()) for i in range(w.candidate_table.rowCount())]
    assert displayed==sorted(displayed)
