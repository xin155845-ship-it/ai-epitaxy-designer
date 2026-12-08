import json
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import pytest
from backend.app.ai.settings import ProviderConfig
from native_app.window import MainWindow,create_app
from test_ai_blueprints import draft


def wait(app,predicate):
    end=time.monotonic()+8
    while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.002)
    assert predicate()


@pytest.mark.parametrize('state',['completed','cancelled','stale'])
def test_generic_one_click_local_http_preview_save_and_freshness(tmp_path,state):
    entered=threading.Event();release=threading.Event();requests=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            entered.set();release.wait(5)
            body=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(draft())}}]}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    app=create_app();window=MainWindow(recovery_prompt=False);window.show();panel=window.ai_panel
    try:
        profile=ProviderConfig(name='测试',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture',auth_kind='none',output_mode='json_object',timeout_seconds=6)
        panel.settings.profiles=[profile];panel.settings.path=tmp_path/'settings.json';panel.settings.save();panel.reload_profiles()
        before=window.doc.project.model_dump()
        panel.generation_target.setCurrentIndex(panel.generation_target.findData('blueprint'))
        panel.prompt.setPlainText('搭建10个周期的InAs/GaSb超晶格');panel.generate_structure.click()
        wait(app,entered.is_set)
        if state=='cancelled':panel.cancel()
        if state=='stale':window.doc.edit_layer(1,thickness_nm=9)
        release.set();wait(app,lambda:panel.work is None and panel.pool.activeThreadCount()==0)
        if state!='completed':
            assert panel.pending_blueprint is None and not panel.blueprint_button.isEnabled()
            return
        assert panel.pending_blueprint.blocks[0].repeat==10
        assert window.doc.project.model_dump()==before and panel.pending is None and not panel.adopt.isEnabled()
        assert panel.blueprint_button.isEnabled() and '20层' in panel.output.toPlainText()
        assert panel.diff.isHidden(), '通用蓝图无需保留空白的数值差异表'
        dialog=panel.make_blueprint_dialog()
        assert dialog.blueprint.blocks[0].repeat==10 and dialog.is_dirty()
        identifier=dialog.save_current()
        assert dialog.store.load(identifier)==dialog.blueprint and not dialog.is_dirty()
        dialog.layer_table.item(0,2).setText('9')
        dialog.save_current()
        dialog.close()
        reopened=panel.make_blueprint_dialog()
        assert reopened.blueprint.blocks[0].layers[0].thickness_nm==9
        assert not reopened.is_dirty()
        reopened.save_current()
        assert reopened.store.load(identifier).blocks[0].layers[0].thickness_nm==9
        reopened.close()
        assert len(requests)==1
        window.doc.edit_layer(1,thickness_nm=9);panel.document_changed()
        assert not panel.blueprint_button.isEnabled()
        with pytest.raises(ValueError,match='过期'):panel.make_blueprint_dialog()
    finally:
        release.set();panel.cancel();panel.pool.waitForDone(8000);window.force_close=True;window.close();app.processEvents()
        server.shutdown();server.server_close();thread.join()


def test_explicit_numeric_mode_stops_unsupported_request_before_network():
    app=create_app();window=MainWindow(recovery_prompt=False);panel=window.ai_panel
    try:
        profile=ProviderConfig(name='本地',base_url='http://127.0.0.1:9/v1',model='fixture',auth_kind='none')
        panel.settings.profiles=[profile];panel.reload_profiles()
        panel.generation_target.setCurrentIndex(panel.generation_target.findData('numerical'))
        panel.prompt.setPlainText('InAs/GaSb十周期');panel.generate_structure.click()
        assert panel.work is None and '通用材料蓝图' in panel.output.toPlainText()
    finally:window.force_close=True;window.close();app.processEvents()
