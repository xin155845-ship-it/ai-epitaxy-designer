import copy,json,threading,time
import httpx,pytest
from backend.app.schemas import Project
from backend.app.physics.core import simulate
from backend.app.comparison import ComparisonEntry
from backend.app.ai.providers import AIClient
from backend.app.ai.settings import ProviderConfig

@pytest.fixture(scope='module')
def saved_entries():
    p=Project();p.config.refine_check=False
    a=simulate(p);p.config.energy_shift_ev=.4;b=simulate(p)
    return [ComparisonEntry(p.id,1,'saved-a','原始 v1',a),ComparisonEntry(p.id,2,'saved-b','平移 v2',b)]

def api():
    from backend.app.ai.compare_assistant import comparison_context,explain_comparison
    return comparison_context,explain_comparison

def profile():return ProviderConfig(name='test',model='test',base_url='https://example.invalid/v1',output_mode='text')

def client_for(handler=None):
    calls=[]
    def respond(request):
        calls.append(json.loads(request.content))
        if handler:handler()
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'能量参考变化；材料参考下能级未变。相关性不能证明因果。'}}]})
    return AIClient(transport=httpx.MockTransport(respond)),calls

def test_actual_comparison_wire_contains_hashes_aligned_metrics_and_input_diff(saved_entries):
    context,explain=api();client,calls=client_for()
    answer=explain(client,profile(),saved_entries,'解释平移')
    assert '不能证明因果' in answer
    data=json.loads(calls[0]['messages'][1]['content'][0]['text'])
    assert [e['input_hash'] for e in data['entries']]==[e.result['input_hash'] for e in saved_entries]
    assert data['differences'][1]['electron_delta_ev']==pytest.approx(0,abs=1e-9)
    assert data['input_differences'][1]['changes'][0]['path']=='config.energy_shift_ev'
    assert data['reference_mode']=='material' and data['entries'][1]['result_key']=='saved-b'
    absolute=context(saved_entries,'absolute')
    assert absolute['differences'][1]['electron_delta_ev']==pytest.approx(.4,abs=1e-9)
    assert 'wavefunction' not in json.dumps(data) and 'images' not in data

def test_stale_failed_sp_missing_duplicate_and_invalid_reference_rejected_before_wire(saved_entries):
    context,explain=api();client,calls=client_for()
    for change in ['hash','sp','missing','project']:
        entries=copy.deepcopy(saved_entries);r=entries[1].result
        if change=='hash':r['input_hash']='stale'
        if change=='sp':r['electrostatics']={'mode':'equilibrium_sp','converged':False}
        if change=='missing':entries[1]=ComparisonEntry(entries[1].project_id,2,'b','缺失',None)
        if change=='project':entries[1]=ComparisonEntry('wrong',2,'b','错误',r)
        with pytest.raises(ValueError):explain(client,profile(),entries)
    for entries in [saved_entries[:1],[saved_entries[0]]*2,saved_entries*4]:
        with pytest.raises(ValueError):context(entries)
    with pytest.raises(ValueError):context(saved_entries,'unknown')
    assert not calls

def test_six_selected_versions_and_private_snapshot_metadata(saved_entries):
    context,_=api();entries=[]
    for i in range(6):
        r=copy.deepcopy(saved_entries[i%2].result)
        r['input_snapshot']['sketch']={'image_data':'data:image/png;base64,UFJJVkFURV9JTUFHRQ=='}
        r['private_history']='PRIVATE_HISTORY';r['electrons'][0]['private']='PRIVATE_WAVE'
        entries.append(ComparisonEntry(saved_entries[0].project_id,i+1,'key'+str(i),'v'+str(i),r))
    data=context(entries);encoded=json.dumps(data)
    assert len(data['entries'])==6
    assert all(v not in encoded for v in ['PRIVATE_IMAGE','PRIVATE_HISTORY','PRIVATE_WAVE'])

@pytest.mark.parametrize('action',['complete','cancel','stale','selection'])
def test_dialog_async_selected_versions_discard_cancel_stale_or_reselection(saved_entries,action):
    api()
    from PySide6 import QtWidgets as W,QtCore
    from native_app.dialogs.ai_compare import AICompareDialog
    from native_app.model import Document
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget();window.doc=Document(Project());before=window.doc.project.model_dump()
    entered=threading.Event();release=threading.Event();threads=[]
    def pause():threads.append(threading.get_ident());entered.set();release.wait(3)
    client,calls=client_for(pause);dialog=AICompareDialog(window,client,profile())
    assert not calls
    with pytest.raises(ValueError):dialog.set_entries(saved_entries[:1])
    dialog.set_entries(copy.deepcopy(saved_entries));tid=dialog.request_explanation()
    end=time.monotonic()+3
    while not entered.is_set() and time.monotonic()<end:app.processEvents();time.sleep(.005)
    assert entered.is_set() and threads[0]!=threading.get_ident()
    tick=[];QtCore.QTimer.singleShot(0,lambda:tick.append(True));app.processEvents();assert tick
    if action=='cancel':dialog.cancel_run()
    if action=='stale':window.doc.session_id='new-session'
    if action=='selection':dialog.reference.setCurrentIndex(1)
    release.set();end=time.monotonic()+3
    while dialog.manager.pending_count and time.monotonic()<end:app.processEvents();time.sleep(.005)
    app.processEvents()
    if action=='complete':
        assert dialog.explanation and dialog.context and len(dialog.entries)==2
        assert dialog.table.rowCount()==2
    else:assert not dialog.explanation
    assert window.doc.project.model_dump()==before
    dialog.reject();window.close()


def test_dialog_export_preserves_actual_arrays_and_separate_explanation_on_close(saved_entries):
    import io,zipfile
    from PySide6 import QtWidgets as W
    from native_app.dialogs.ai_compare import AICompareDialog
    from native_app.model import Document
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget();window.doc=Document(Project())
    client,calls=client_for();dialog=AICompareDialog(window,client,profile())
    dialog.set_entries(saved_entries);dialog.request_explanation()
    end=time.monotonic()+3
    while dialog.manager.pending_count and time.monotonic()<end:app.processEvents();time.sleep(.005)
    app.processEvents()
    bundle=zipfile.ZipFile(io.BytesIO(dialog.export_bytes()))
    assert 'ai-explanation.txt' in bundle.namelist() and 'ai-provenance.json' in bundle.namelist()
    actual=zipfile.ZipFile(io.BytesIO(bundle.read('actual-comparison.zip')))
    original=zipfile.ZipFile(io.BytesIO(actual.read('entry-1.zip')))
    assert json.loads(original.read('result.json'))['ec_ev']==saved_entries[0].result['ec_ev']
    dialog.accept()
    assert dialog.explanation and dialog.context
    window.close()

def test_saved_picker_and_replaced_stored_result_discard_response(saved_entries,monkeypatch,tmp_path):
    from PySide6 import QtWidgets as W
    from backend.app.storage import store
    from native_app.dialogs.ai_compare import AICompareDialog
    from native_app.model import Document
    monkeypatch.setattr(store,'DB',tmp_path/'saved.sqlite3')
    for entry in saved_entries:
        p=Project.model_validate(entry.result['input_snapshot'])
        store.save_bundle(p,entry.result_key,entry.result)
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget();window.doc=Document(Project())
    entered=threading.Event();release=threading.Event()
    def pause():entered.set();release.wait(3)
    client,calls=client_for(pause);dialog=AICompareDialog(window,client,profile())
    assert dialog.items.count()==2
    for i in range(dialog.items.count()):dialog.items.item(i).setSelected(True)
    dialog.load_selected()
    assert len(dialog.entries)==2 and dialog.entries[0].project_id!=window.doc.project.id
    dialog.request_explanation();end=time.monotonic()+3
    while not entered.is_set() and time.monotonic()<end:app.processEvents();time.sleep(.005)
    assert entered.is_set()
    changed=copy.deepcopy(dialog.entries[0].result);changed['input_hash']='changed'
    store.save_result(dialog.entries[0].result_key,changed)
    release.set();end=time.monotonic()+3
    while dialog.manager.pending_count and time.monotonic()<end:app.processEvents();time.sleep(.005)
    app.processEvents()
    assert not dialog.explanation and '改变' in dialog.status.text()
    dialog.reject();window.close()
