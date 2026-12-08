"""Native release QA for generic AI creation, using an explicit loopback fixture."""
import json
from pathlib import Path
from uuid import uuid4
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from backend.app.ai.settings import ProviderConfig
from backend.app.catalog.service import import_json,conversion_issues
from native_app.window import MainWindow


def run_blueprint_selftest(app,path):
    folder=Path(path).parent;requests=[]
    layer=lambda material:dict(role='period layer',material=material,thickness_nm=None,composition=[],donors_cm3=None,acceptors_cm3=None,interface_after=None,notes='Synthetic QA fixture; no material constants')
    payload=dict(name='InAs/GaSb QA 10 periods',family='antimonides',device='superlattice',substrate='待填',description='Synthetic QA +z structure',
                 blocks=[dict(label='InAs/GaSb period',repeat=10,layers=[layer('InAs'),layer('GaSb')])],questions=['层厚和掺杂待填'],assumptions=[],source_ids=[])
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            assert 'Authorization' not in self.headers
            body=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(payload)}}]}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    window=MainWindow(recovery_prompt=False);window.resize(1480,960);window.show();panel=window.ai_panel;dialog=None
    try:
        profile=ProviderConfig(name='QA loopback',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture',auth_kind='none',output_mode='json_object',timeout_seconds=60,connect_timeout_seconds=30)
        # Fresh settings path; no user provider secrets are copied or consulted.
        from backend.app.ai.settings import AISettingsStore
        from backend.app.ai.providers import AIClient
        from backend.app.ai.assistant import Assistant
        settings=AISettingsStore(folder/('blueprint-private-'+uuid4().hex)/'settings.json');settings.profiles=[profile];settings.budgets={'max_calls':1};settings.save()
        panel.settings=settings;panel.client=AIClient(settings);panel.assistant=Assistant(panel.client);panel.reload_profiles();panel.show()
        before=window.doc.project.model_dump()
        panel.generation_target.setCurrentIndex(panel.generation_target.findData('blueprint'))
        panel.prompt.setPlainText('搭建10个周期的InAs/GaSb超晶格');panel.generate_structure.click()
        end=time.monotonic()+65
        while (panel.work is not None or panel.pool.activeThreadCount()) and time.monotonic()<end:app.processEvents();time.sleep(.003)
        assert panel.work is None and panel.pending_blueprint is not None,panel.output.toPlainText()
        assert not panel.adopt.isEnabled() and panel.blueprint_button.isEnabled()
        bp=panel.pending_blueprint
        assert bp.blocks[0].repeat==10 and sum(b.repeat*len(b.layers) for b in bp.blocks)==20
        assert all(l.thickness_nm is None and l.donors_cm3 is None and l.acceptors_cm3 is None for b in bp.blocks for l in b.layers)
        assert conversion_issues(bp) and window.doc.project.model_dump()==before
        dialog=panel.make_blueprint_dialog();dialog.show();app.processEvents()
        identifier=dialog.save_current();dialog.load_saved(identifier)
        assert dialog.blueprint==bp
        target=folder/'ai-generic-blueprint.json';dialog.export_current(target,'json')
        assert import_json(target.read_bytes())==bp
        assert dialog.grab().save(str(folder/'ai-generic-blueprint.png'))
        assert panel.grab().save(str(folder/'ai-generic-preview.png'))
        assert len(requests)==1
        report=dict(success=True,layers=20,repeat=10,unknown_values_preserved=True,numerical_project_unchanged=True,
                    cloud_credentials_verified=False,request_count=1,saved_blueprint=str(target),
                    steps=['native AI generic creation via loopback HTTP with 10 periods and 20 layers',
                           'native blueprint preview/edit/save/reopen/export; unknown values preserved; numerical project unchanged'])
        (folder/'ai-generic-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        return report
    finally:
        if dialog:dialog.close();dialog.deleteLater()
        panel.cancel();panel.pool.waitForDone(65000);app.processEvents();window.force_close=True;window.close();window.deleteLater();app.processEvents()
        server.shutdown();server.server_close();thread.join()
