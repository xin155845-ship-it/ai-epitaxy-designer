import threading
import time
import pytest
from PySide6 import QtWidgets as W
from backend.app.schemas import Project
from native_app.model import Document


def drain(app, dialog):
    end=time.monotonic()+15
    while dialog.manager.pending_count and time.monotonic()<end:
        app.processEvents(); time.sleep(.003)
    app.processEvents()
    assert dialog.manager.pending_count==0

@pytest.fixture
def batch():
    app=W.QApplication.instance() or W.QApplication([])
    from native_app.dialogs.ai_batch import AIBatchDialog
    window=W.QWidget();window.doc=Document(Project());dialog=AIBatchDialog(window)
    yield app,window,dialog
    dialog.close();window.close();app.processEvents()


def test_pause_resume_and_cancel_are_finite(batch):
    app,w,d=batch
    d.pause_queue()
    tids=d.queue_variants(w.doc.project.structure.layers[1].id,'thickness_nm',[7.,9.])
    assert all(d.manager.states[t]=='queued' for t in tids)
    d.queue_table.selectRow(1);d.cancel_selected()
    assert d.manager.states[tids[1]]=='cancelled'
    d.resume_queue();drain(app,d)
    assert d.manager.states[tids[0]]=='succeeded'


def test_two_real_variants_preserve_input_and_apply_one_undo(batch,tmp_path):
    app,w,d=batch;base=w.doc.project.model_dump()
    tids=d.queue_variants(base['structure']['layers'][1]['id'],'thickness_nm',[7.,9.])
    drain(app,d)
    assert all(d.manager.states[t]=='succeeded' for t in tids)
    assert w.doc.project.model_dump()==base
    records=w.ai_batch_results
    assert len(records)==2 and records[0]['result']['input_snapshot']['structure']['layers'][1]['thickness_nm']==7
    assert records[1]['result']['input_snapshot']['structure']['layers'][1]['thickness_nm']==9
    assert records[0]['candidate']['electrostatics']==base['electrostatics']
    d.queue_table.selectRow(0);d.apply_selected()
    assert w.doc.project.structure.layers[1].thickness_nm==7 and len(w.doc.past)==1
    assert w.doc.result is not None
    import json
    path=tmp_path/'history.json';d.export_history(path)
    assert json.loads(path.read_text(encoding='utf-8'))['tasks'][0]['result']['input_hash']
    w.doc.undo();assert w.doc.project.model_dump()==base


def test_snapshot_switch_and_edit_cannot_adopt(batch):
    app,w,d=batch
    d.pause_queue();t=d.queue_variants(w.doc.project.structure.layers[1].id,'thickness_nm',[7.])[0]
    w.doc.edit_layer(0,thickness_nm=31.)
    d.resume_queue();drain(app,d)
    assert d.manager.states[t]=='stale'
    d.queue_table.selectRow(0)
    with pytest.raises(ValueError):d.apply_selected()
    t=d.queue_variants(w.doc.project.structure.layers[1].id,'thickness_nm',[8.])[0]
    drain(app,d);w.doc=Document(w.doc.project)
    d.queue_table.selectRow(1)
    with pytest.raises(ValueError,match='过期'):d.apply_selected()


def test_invalid_locked_and_oversized_batch_atomic(batch):
    app,w,d=batch;lid=w.doc.project.structure.layers[1].id
    for values in ([7.,float('nan')],[-1.],list(range(33))):
        with pytest.raises(ValueError):d.queue_variants(lid,'thickness_nm',values)
    w.doc.edit_layer(1,locked=True)
    with pytest.raises(ValueError,match='锁定'):d.queue_variants(lid,'thickness_nm',[7.])
    assert not d.manager.jobs


def test_pausing_running_job_only_blocks_later_job(batch):
    app,w,d=batch;started=threading.Event();release=threading.Event();later=threading.Event()
    a=d.manager.submit('barrier',w.doc.project,fn=lambda *_:(started.set(),release.wait(3)),document_session_id=w.doc.session_id)
    assert started.wait(2)
    d.pause_queue()
    b=d.manager.submit('later',w.doc.project,fn=lambda *_:later.set(),document_session_id=w.doc.session_id)
    release.set()
    end=time.monotonic()+3
    while d.manager.states[a]!='succeeded' and time.monotonic()<end:app.processEvents();time.sleep(.003)
    assert d.manager.states[a]=='succeeded' and d.manager.states[b]=='queued' and not later.is_set()
    d.resume_queue();drain(app,d);assert later.is_set()

def test_completed_result_cannot_apply_after_candidate_tamper(batch):
    app,w,d=batch
    d.queue_variants(w.doc.project.structure.layers[1].id,'thickness_nm',[7.]);drain(app,d);d.queue_table.selectRow(0)
    before=w.doc.project.model_dump()
    w.ai_batch_results[0]['candidate']['electrostatics']['fermi_level_ev']=.123
    with pytest.raises(ValueError):d.apply_selected()
    assert w.doc.project.model_dump()==before and not w.doc.past


def test_preview_budget_and_explicit_confirmation(batch):
    app,w,d=batch
    d.layer_combo.setCurrentIndex(1);d.preview_variants()
    assert '3' in d.preview.toPlainText() and not d.manager.jobs
    w.doc.edit_layer(0,thickness_nm=31.)
    with pytest.raises(ValueError,match='过期'):d.enqueue_preview()
    assert not d.manager.jobs


def test_close_cancels_and_drains_owned_workers(batch):
    app,w,d=batch
    started=threading.Event()
    def work(progress,cancel):
        started.set()
        while not cancel():threading.Event().wait(.001)
        return None
    tid=d.manager.submit('close',w.doc.project,fn=work,document_session_id=w.doc.session_id)
    assert started.wait(2)
    d.close();drain(app,d)
    assert d.manager.states[tid]=='cancelled'
    end=time.monotonic()+2
    while d.manager.pool.activeThreadCount() and time.monotonic()<end:app.processEvents();time.sleep(.001)
    app.processEvents()
    assert not d.manager.pool.activeThreadCount()

def test_finished_variant_target_edit_refuses_adoption(batch):
    app,w,d=batch
    d.queue_variants(w.doc.project.structure.layers[1].id,'thickness_nm',[7.]);drain(app,d)
    w.doc.change(lambda data:data['target'].update(width_nm=11.))
    d.queue_table.selectRow(0)
    with pytest.raises(ValueError,match='过期'):d.apply_selected()
    assert len(w.doc.past)==1 and w.doc.result is None
