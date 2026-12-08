"""Frozen-executable acceptance of the default unified AI workflow."""
import json
import threading
import time
from uuid import uuid4
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from backend.app.ai.settings import AISettingsStore,ProviderConfig
from backend.app.ai.providers import AIClient
from backend.app.ai.assistant import Assistant
from native_app.window import MainWindow


def run_complete_selftest(app,path):
    folder=Path(path).parent;requests=[]
    # Deliberately incomplete but meaningful response: completion must keep the
    # explicit 10 periods and 4.5nm InAs while adding labeled default values.
    payload=dict(name='QA InAs/GaSb',blocks=[dict(repeat=10,layers=[dict(material='InAs',thickness_nm=4.5),dict(material='GaSb')])])
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            assert 'Authorization' not in self.headers
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            data=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(payload)}}]}).encode()
            self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    w=MainWindow(recovery_prompt=False);w.resize(1500,980);w.show();panel=w.ai_panel;dialog=None;reopened=None
    def wait(predicate,seconds=65):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.003)
        assert predicate(),panel.output.toPlainText()
    try:
        settings=AISettingsStore(folder/('complete-private-'+uuid4().hex)/'settings.json')
        settings.profiles=[ProviderConfig(name='QA unified loopback',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture',auth_kind='none',output_mode='json_object',timeout_seconds=60,connect_timeout_seconds=30)]
        settings.budgets={'max_calls':1};settings.save();panel.settings=settings;panel.client=AIClient(settings);panel.assistant=Assistant(panel.client);panel.reload_profiles();panel.show()
        before=w.doc.project.model_dump();panel.prompt.setPlainText('生成InAs/GaSb，10个周期');panel.generate_structure.click()
        wait(lambda:panel.work is None and panel.pool.activeThreadCount()==0)
        assert panel.pending_generation and panel.run_candidate.isEnabled()
        assert panel.pending_generation.exploration.layers[0].thickness_nm==4.5
        assert panel.grab().save(str(folder/'ai-complete-preview.png'))
        panel.run_candidate.click();dialog=w.exploration_windows[-1]
        wait(lambda:dialog.work is None and dialog._pool.activeThreadCount()==0)
        assert dialog.result and len(dialog.value.layers)==20
        target=folder/'complete.epiexplore.json';dialog.save_project(target);dialog.export_result(folder/'complete-result.json')
        assert dialog.grab().save(str(folder/'ai-complete-result.png'))
        dialog.material_table.item(0,1).setText('-4.8');assert dialog.result is None
        dialog.save_project(target)
        # Exercise the ordinary File/Open handler, not only the dedicated
        # exploration loader. The native chooser's selection is supplied by QA.
        from PySide6 import QtWidgets as W
        original_chooser=W.QFileDialog.getOpenFileName
        W.QFileDialog.getOpenFileName=lambda *a,**k:(str(target),'')
        try:reopened=w.open_file()
        finally:W.QFileDialog.getOpenFileName=original_chooser
        assert reopened.value.materials[0].ec_ev==-4.8
        assert reopened.read_value()==dialog.read_value()
        reopened.start();wait(lambda:reopened.work is None and reopened._pool.activeThreadCount()==0)
        assert reopened.result and reopened.result['input_snapshot']==reopened.read_value().model_dump(mode='json')
        assert reopened.grab().save(str(folder/'opened-exploration.png'))
        assert w.doc.project.model_dump()==before and len(requests)==1
        report=dict(success=True,cloud_credentials_verified=False,layers=20,repeat=10,request_count=1,
            explicit_values_preserved=True,missing_parameters_completed=True,editing_invalidates_result=True,
            material_save_reopen=True,numerical_project_unchanged=True,ordinary_file_open=True,opened_project_recalculated=True,
            steps=['unified native AI button: incomplete response completed with labeled assumptions',
                   'confirm-import-run generic candidate: actual local scalar and fixed-charge solve',
                   'material editing invalidates old results; full exploration save/reopen and JSON/CSV/PNG/SVG export',
                   'ordinary File/Open recognizes saved exploration, preserves parameters, recalculates in native window'])
        (folder/'ai-complete-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        return report
    finally:
        for d in (reopened,dialog):
            if d:d.close();d._pool.waitForDone(65000)
        panel.cancel();panel.pool.waitForDone(65000);w.force_close=True;w.close();app.processEvents()
        server.shutdown();server.server_close();thread.join()
