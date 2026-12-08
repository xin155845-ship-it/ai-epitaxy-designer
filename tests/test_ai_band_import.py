import base64
import importlib.util
import json
from io import BytesIO
import threading
import httpx
import pytest
from PIL import Image
from backend.app.ai.providers import AIClient, AIError
from backend.app.ai.settings import ProviderConfig


def api():
    assert importlib.util.find_spec('backend.app.ai.band_import'), 'bounded image band reader missing'
    from backend.app.ai.band_import import extract_band, calibrate_band, BandDraft
    return extract_band, calibrate_band, BandDraft


def image():
    stream=BytesIO(); Image.new('RGB',(40,40),'white').save(stream,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode()


def payload(**changes):
    data=dict(points=[dict(x=.25,y=.25),dict(x=.75,y=.75)],questions=[],assumptions=['approximate image reading'],source='Figure 1 visible curve')
    data.update(changes); return data


def client_for(data):
    calls=[]
    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(data)}}]})
    return AIClient(transport=httpx.MockTransport(respond)), calls


def profile(**kw):
    return ProviderConfig(name='test',model='test-vision',base_url='https://example.invalid/v1',vision=True,**kw)


def test_real_adapter_image_schema_and_exact_calibration():
    extract,calibrate,_=api(); client,calls=client_for(payload()); im=image()
    draft=extract(client,profile(),im)
    assert len(calls)==1 and calls[0]['messages'][1]['content'][1]['image_url']['url']==im
    schema=calls[0]['response_format']['json_schema']['schema']
    assert schema['additionalProperties'] is False and set(schema['required'])==set(schema['properties'])
    assert schema['properties']['points']['maxItems']==500
    assert draft.image_data==im and draft.not_experiment and draft.method and draft.timestamp
    assert all(a==pytest.approx(b) for a,b in zip(calibrate(draft,0,20,.4,0),[(5,.3),(15,.1)]))


@pytest.mark.parametrize('changes',[{'points':[dict(x=.2,y=.1),dict(x=.2,y=.2)]},{'points':[dict(x=.8,y=.1),dict(x=.2,y=.2)]},{'points':[dict(x=-.1,y=.1),dict(x=.2,y=.2)]},{'points':[dict(x=.1,y=float('nan')),dict(x=.2,y=.2)]},{'points':[dict(x=.1,y=.1)]},{'extra':'injected'}])
def test_untrusted_json_object_local_validation(changes):
    extract,_,_=api(); client,_=client_for(payload(**changes))
    with pytest.raises(ValueError):extract(client,profile(output_mode='json_object'),image())


def test_vision_cancel_and_calibration_require_valid_anchors():
    extract,calibrate,Draft=api(); client,calls=client_for(payload())
    with pytest.raises(ValueError):extract(client,profile().model_copy(update={'vision':False}),image())
    cancel=threading.Event(); cancel.set()
    with pytest.raises(ValueError):extract(client,profile(),image(),cancel=cancel)
    assert not calls
    d=Draft(points=[(.25,.25),(.75,.75)],questions=[],assumptions=[],source='test')
    for args in [(None,20,.4,0),(0,0,.4,0),(0,20,.4,.4),(-1,20,.4,0),(0,20,float('inf'),0)]:
        with pytest.raises(ValueError):calibrate(d,*args)
    with pytest.raises(ValueError):calibrate(d,0,20,.4,0,plot_rect=(.3,0,1,1))
    assert calibrate(d,0,20,.4,0,plot_rect=(.25,.25,.75,.75))==[(0,.4),(20,0)]


def test_dialog_requires_review_manual_anchors_and_retains_source_without_mutation():
    api()
    from PySide6 import QtWidgets as W
    from native_app.dialogs.ai_band import AIBandDialog
    from native_app.model import Document
    from backend.app.schemas import Project,SketchInterpretation
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget(); window.doc=Document(Project())
    before=window.doc.project.model_dump()
    client,calls=client_for(payload(questions=['axis label unreadable']))
    dialog=AIBandDialog(window,client,profile())
    assert not calls
    extract,_,_=api(); dialog.set_image(image()); dialog.load_draft(extract(client,profile(),image()))
    with pytest.raises(ValueError):dialog.prepare_value()
    for field,value in zip(dialog.axis_fields,['0','20','.4','0']):field.setText(value)
    dialog.confirm.setChecked(True)
    with pytest.raises(ValueError):dialog.prepare_value()
    dialog.resolved.setChecked(True)
    value=dialog.prepare_value()
    assert all(a==pytest.approx(b) for a,b in zip(value['points'],[(5,.3),(15,.1)]))
    assert SketchInterpretation.model_validate(value['sketch']).image_data==image()
    assert window.doc.project.model_dump()==before
    x,y=dialog.plot.listDataItems()[0].getData()
    assert list(x)==[5,15] and list(y)==pytest.approx([.3,.1])
    window.doc.session_id='changed'
    with pytest.raises(ValueError):dialog.prepare_value()
    dialog.reject(); window.close()


def test_dialog_accept_returns_proposal_and_external_apply_is_one_undo():
    extract,_,_=api()
    from PySide6 import QtWidgets as W
    from native_app.dialogs.ai_band import AIBandDialog
    from native_app.model import Document
    from backend.app.schemas import Project
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget();window.doc=Document(Project());before=window.doc.project.model_dump()
    client,_=client_for(payload());dialog=AIBandDialog(window,client,profile())
    dialog.set_image(image());dialog.load_draft(extract(client,profile(),image()))
    for field,value in zip(dialog.axis_fields,['0','20','.4','0']):field.setText(value)
    dialog.confirm.setChecked(True);dialog._apply()
    assert dialog.result()==W.QDialog.DialogCode.Accepted
    assert dialog.value is not None and window.doc.project.model_dump()==before
    value=dialog.value
    def apply(p):
        p['target'].update(points=value['points'],calibrated=True)
        p['sketch']=value['sketch']
    window.doc.change(apply)
    assert len(window.doc.past)==1 and window.doc.project.sketch.calibrated
    window.doc.undo();assert window.doc.project.model_dump()==before
    window.close()

@pytest.mark.parametrize('action',['cancel','stale','complete'])
def test_background_image_request_rejects_cancelled_or_stale_output(action):
    api()
    import time
    from PySide6 import QtWidgets as W,QtCore
    from native_app.dialogs.ai_band import AIBandDialog
    from native_app.model import Document
    from backend.app.schemas import Project
    app=W.QApplication.instance() or W.QApplication([])
    entered=threading.Event();release=threading.Event();worker_threads=[]
    def respond(request):
        worker_threads.append(threading.get_ident());entered.set();release.wait(3)
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(payload())}}]})
    window=W.QWidget();window.doc=Document(Project());before=window.doc.project.model_dump()
    client=AIClient(transport=httpx.MockTransport(respond));dialog=AIBandDialog(window,client,profile())
    dialog.set_image(image());tid=dialog.request_read()
    deadline=time.monotonic()+3
    while not entered.is_set() and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    assert entered.is_set() and worker_threads[0]!=threading.get_ident()
    tick=[];QtCore.QTimer.singleShot(0,lambda:tick.append(True));app.processEvents();assert tick
    if action=='cancel':dialog.cancel_run()
    if action=='stale':window.doc.change(lambda p:p['target'].update(notes='changed input'))
    release.set()
    deadline=time.monotonic()+3
    while dialog.manager.pending_count and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    app.processEvents()
    assert not dialog.manager.pending_count
    assert dialog.manager.states[tid]=={'cancel':'cancelled','stale':'stale','complete':'succeeded'}[action]
    if action=='complete':
        assert dialog.draft and dialog.table.rowCount()==2
        assert window.doc.project.model_dump()==before
    else:assert dialog.draft is None and dialog.value is None
    dialog.reject();window.close()


def test_incomplete_point_row_is_user_validation_error():
    extract,_,_=api()
    from PySide6 import QtWidgets as W
    from native_app.dialogs.ai_band import AIBandDialog
    from native_app.model import Document
    from backend.app.schemas import Project
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget();window.doc=Document(Project())
    client,_=client_for(payload());dialog=AIBandDialog(window,client,profile())
    dialog.set_image(image());dialog.load_draft(extract(client,profile(),image()))
    for field,value in zip(dialog.axis_fields,['0','20','.4','0']):field.setText(value)
    dialog._add_point();dialog.confirm.setChecked(True)
    with pytest.raises(ValueError):dialog.prepare_value()
    dialog.reject();window.close()


def test_source_preview_fits_after_dialog_resize_and_energy_stays_ev():
    api()
    from PySide6 import QtWidgets as W,QtCore
    from native_app.dialogs.ai_band import AIBandDialog
    from native_app.model import Document
    from backend.app.schemas import Project
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget();window.doc=Document(Project());client,_=client_for(payload())
    dialog=AIBandDialog(window,client,profile());dialog.set_image(image());dialog.show();app.processEvents()
    dialog.resize(1200,900);app.processEvents()
    rect=dialog.view.mapFromScene(dialog.scene.sceneRect()).boundingRect()
    assert rect.width()<=dialog.view.viewport().width() and rect.height()<=dialog.view.viewport().height()
    assert dialog.plot.getAxis('left').autoSIPrefix is False
    dialog.reject();window.close()
