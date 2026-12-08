import json,time,threading
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
import pytest
from native_app.window import MainWindow,create_app
from native_app.workers import Work
from backend.app.ai.settings import ProviderConfig

def wait(app,predicate,seconds=8):
    end=time.monotonic()+seconds
    while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.002)
    assert predicate()

def test_real_local_api_one_click_generation_and_filling(tmp_path):
    requests=[];responses=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            data=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(responses.pop(0))}}]}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    app=create_app();w=MainWindow(recovery_prompt=False);w.show();panel=w.ai_panel;panel.show()
    try:
        profile=ProviderConfig(name='受控本地测试服务',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture',auth_kind='none',output_mode='json_object',timeout_seconds=5)
        panel.settings.profiles=[profile];panel.settings.path=tmp_path/'settings.json';panel.settings.save();panel.reload_profiles()
        layers=[{'material':'AlGaAs','al_fraction':.3,'thickness_nm':20}]
        for i in range(3):
            layers.append({'material':'GaAs','thickness_nm':8})
            if i<2:layers.append({'material':'AlGaAs','al_fraction':.3,'thickness_nm':3})
        layers.append({'material':'AlGaAs','al_fraction':.3,'thickness_nm':20})
        responses.append({'title':'三阱','summary':'7层70nm','operations':[{'op':'create_structure','layers':layers}],'questions':[],'assumptions':[],'sources':[]})
        panel.generation_target.setCurrentIndex(panel.generation_target.findData('numerical'))
        panel.prompt.setPlainText('3个8nm量子阱，阱间3nm，两端20nm，Al组分0.3');panel.generate_structure.click()
        wait(app,lambda:panel.work is None and panel.pool.activeThreadCount()==0)
        assert panel.pending and len(panel.pending.candidate.structure.layers)==7
        assert len(w.doc.project.structure.layers)==3
        panel.apply_pending();assert sum(l.thickness_nm for l in w.doc.project.structure.layers)==70
        identifier=w.doc.project.structure.layers[3].id
        responses.append({'title':'填写第二阱','summary':'集中填写参数','operations':[{'op':'set_layer','layer_id':identifier,'changes':{'thickness_nm':9,'donors_cm3':1e16}},
           {'op':'set_electrostatics','changes':{'mode':'external_potential'}},{'op':'set_simulation','changes':{'grid_scheme':'aligned_fv'}}],'questions':[],'assumptions':['仅固定电荷，不计算自由电子反馈'],'sources':[]})
        panel.prompt.setPlainText('第二阱改为9nm且ND为1e16cm^-3，用固定电荷模式');panel.fill_parameters.click()
        wait(app,lambda:panel.work is None and panel.pool.activeThreadCount()==0)
        assert panel.pending.apply_allowed
        panel.apply_pending();assert w.doc.project.structure.layers[3].donors_cm3==1e16
        assert len(w.doc.project.structure.layers)==7 and w.doc.project.electrostatics.mode=='external_potential'
        w.history(False);assert w.doc.project.structure.layers[3].thickness_nm==8
        assert len(requests)==2 and panel.settings.attempt_totals['calls']==2
    finally:
        panel.cancel();panel.pool.waitForDone(6000);w.force_close=True;w.close();app.processEvents();server.shutdown();server.server_close();thread.join()

def test_close_waits_for_owned_ai_worker_without_destroying_active_pool():
    app=create_app();w=MainWindow(recovery_prompt=False);w.show();panel=w.ai_panel
    entered=threading.Event();release=threading.Event()
    def blocking(progress,cancel):entered.set();release.wait(3);return 'done'
    work=Work('AI close',blocking,5);panel.work=work;panel.pool.start(work)
    assert entered.wait(2)
    try:
        w.force_close=True;w.close();app.processEvents()
        assert getattr(w,'waiting_ai_close',False),'窗口关闭必须等待自有AI工作线程安全退出'
    finally:
        release.set();panel.pool.waitForDone(5000);app.processEvents();w.force_close=True;w.close();app.processEvents()
