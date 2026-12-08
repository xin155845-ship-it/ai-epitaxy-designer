import json
import time
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import pytest
from native_app.window import MainWindow,create_app
from backend.app.ai.settings import ProviderConfig
from backend.app.fingerprints import TaskContext
from test_ai_blueprints import draft


def wait(app,predicate,seconds=12):
    end=time.monotonic()+seconds
    while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.003)
    assert predicate()


def test_native_combined_button_http_estimates_confirm_run_edit_save_reopen(tmp_path):
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            data=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(draft())}}]}).encode()
            self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    app=create_app();w=MainWindow(recovery_prompt=False);panel=w.ai_panel;dialog=None
    try:
        profile=ProviderConfig(name='受控测试',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture',auth_kind='none',timeout_seconds=8,output_mode='json_object')
        panel.settings.profiles=[profile];panel.settings.path=tmp_path/'settings.json';panel.settings.save();panel.reload_profiles()
        before=w.doc.project.model_dump()
        panel.prompt.setPlainText('生成InAs/GaSb十周期');panel.generate_structure.click()
        wait(app,lambda:panel.work is None and panel.pool.activeThreadCount()==0)
        assert '结构与参数' in panel.generate_structure.text()
        assert panel.pending_generation is not None and panel.run_candidate.isEnabled(),panel.output.toPlainText()
        assert '估算' in panel.output.toPlainText()
        assert len(requests)==1 and w.doc.project.model_dump()==before
        panel.run_candidate.click()
        dialog=w.exploration_windows[-1]
        wait(app,lambda:dialog.work is None and dialog._pool.activeThreadCount()==0)
        assert dialog.result and dialog.result['grid_points']>20
        assert len(dialog.value.layers)==20 and w.doc.project.model_dump()==before
        path=tmp_path/'candidate.epiexplore.json';dialog.save_project(path)
        assert 'InAs' in path.read_text(encoding='utf-8')
        dialog.material_table.item(0,1).setText('-4.8')
        assert dialog.result is None and not dialog.export_result_button.isEnabled()
        assert dialog.read_value().materials[0].ec_ev==-4.8
        dialog.save_project(path)
        from native_app.dialogs.exploration import ExplorationDialog
        reopened=ExplorationDialog.from_path(w,path)
        assert reopened.value.materials[0].ec_ev==-4.8
        reopened.close();app.processEvents()
    finally:
        if dialog:dialog.close();dialog._pool.waitForDone(12000)
        panel.cancel();panel.pool.waitForDone(12000);w.force_close=True;w.close();app.processEvents()
        server.shutdown();server.server_close();thread.join()


def test_local_vague_candidate_adopts_runs_and_one_undo(monkeypatch):
    app=create_app();w=MainWindow(recovery_prompt=False);panel=w.ai_panel
    try:
        before=w.doc.project.model_dump()
        panel.prompt.setPlainText('做一个量子阱');panel.local_candidate()
        assert panel.pending and panel.run_candidate.isEnabled()
        called=[];monkeypatch.setattr(w,'calculate',lambda:called.append(True))
        panel.run_candidate.click()
        assert called==[True] and w.doc.project.assumptions
        w.history(False)
        assert w.doc.project.structure.model_dump()==before['structure']
        panel.local_candidate();w.doc.edit_layer(0,thickness_nm=19);panel.document_changed()
        assert not panel.run_candidate.isEnabled()
    finally:w.force_close=True;w.close();app.processEvents()


def test_no_api_still_provides_labelled_local_candidate():
    app=create_app();w=MainWindow(recovery_prompt=False);panel=w.ai_panel
    try:
        panel.settings.profiles=[];panel.reload_profiles();panel.prompt.setPlainText('InAs/GaSb，10个周期')
        panel.generate_structure.click()
        assert panel.work is None and panel.pending_generation
        assert '未完成AI调研' in panel.output.toPlainText()
        assert panel.run_candidate.isEnabled()
    finally:w.force_close=True;w.close();app.processEvents()


def test_oversized_candidate_remains_editable_and_savable(monkeypatch):
    from backend.app.ai.complete import complete_generation
    app=create_app();w=MainWindow(recovery_prompt=False);panel=w.ai_panel
    try:
        value=draft();value['blocks'][0]['repeat']=10000
        panel._request_context=TaskContext.create(w.doc.project,w.doc.session_id)
        panel.preview_generation(complete_generation(value,'10000周期'))
        assert not panel.run_candidate.isEnabled()
        assert panel.blueprint_button.isEnabled()
        opened=[];monkeypatch.setattr(panel,'open_blueprint',lambda:opened.append(True))
        panel.edit_pending();assert opened==[True]
        dialog=panel.make_blueprint_dialog();dialog.save_current()
        assert dialog.store.load(dialog.blueprint.blueprint_id).blocks[0].repeat==10000
        dialog.close()
    finally:w.force_close=True;w.close();app.processEvents()


def test_editing_complete_candidate_cannot_adopt_original_numeric_parameters():
    app=create_app();w=MainWindow(recovery_prompt=False);panel=w.ai_panel;dialog=None
    try:
        panel.prompt.setPlainText('做一个量子阱');panel.local_candidate()
        assert panel.pending and panel.adopt.isEnabled()
        dialog=panel.open_generation_editor()
        assert not panel.adopt.isEnabled()
        dialog.layer_table.item(1,1).setText('9')
        dialog.close();app.processEvents()
        reopened=panel.make_exploration_dialog()
        assert reopened.value.layers[1].thickness_nm==9
        reopened.close()
        assert w.doc.project.structure.layers[1].thickness_nm==8
    finally:
        if dialog:dialog.close()
        w.force_close=True;w.close();app.processEvents()


@pytest.mark.parametrize('state',['cancelled','stale','failed'])
def test_complete_cancel_and_stale_discard_but_failure_offers_local_candidate(tmp_path,monkeypatch,state):
    from backend.app.ai.complete import complete_generation
    app=create_app();w=MainWindow(recovery_prompt=False);panel=w.ai_panel
    entered=threading.Event();release=threading.Event()
    def generate(*args,**kwargs):
        entered.set();release.wait(5)
        if state=='failed':raise ValueError('synthetic provider failure')
        return complete_generation(draft(),'InAs/GaSb')
    try:
        profile=ProviderConfig(name='test',base_url='http://127.0.0.1:9/v1',model='fixture',auth_kind='none')
        panel.settings.profiles=[profile];panel.settings.path=tmp_path/'settings.json';panel.settings.save();panel.reload_profiles()
        monkeypatch.setattr(panel.assistant,'generate_complete',generate)
        panel.prompt.setPlainText('InAs/GaSb十周期');panel.generate_structure.click();wait(app,entered.is_set)
        if state=='cancelled':panel.cancel()
        if state=='stale':w.doc.edit_layer(1,thickness_nm=9)
        release.set();wait(app,lambda:panel.work is None and panel.pool.activeThreadCount()==0)
        if state=='failed':
            assert panel.pending_generation and panel.run_candidate.isEnabled()
            assert '未完成AI调研' in panel.output.toPlainText()
        else:
            assert panel.pending_generation is None and not panel.run_candidate.isEnabled()
    finally:
        release.set();panel.cancel();panel.pool.waitForDone(8000);w.force_close=True;w.close();app.processEvents()
