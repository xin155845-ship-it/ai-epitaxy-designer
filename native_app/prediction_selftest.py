"""Real native controls and loopback SSE acceptance, also used in the EXE."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4


def run_prediction_selftest(app,path):
    from backend.app.ai.settings import AISettingsStore,ProviderConfig
    from backend.app.ai.complete import fallback_generation
    from native_app.window import MainWindow
    folder=Path(path).parent;folder.mkdir(parents=True,exist_ok=True)
    report={'success':False,'cloud_credentials_verified':False};requests=[];release=threading.Event()
    # This is a labelled, qualitative fixture, never a fabricated solver result.
    answer={'summary':'InAs/GaSb跨带结构需要多带模型验证；当前为初步性能分析。','device_type':'通用异质结/候选探测结构',
        'metrics':[{'name':'候选光谱范围','value':None,'unit':'nm','lower':None,'upper':None,'basis':'当前标量模型不支持可靠的跨带光谱','assumptions':['材料参数待核验']}],
        'missing_inputs':['多带耦合和电荷转移模型'],'next_steps':['核验界面、带阶和温度后使用多带求解器']}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            assert 'Authorization' not in self.headers
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
            data=json.dumps(answer,ensure_ascii=False);mid=len(data)//2
            def send(part,reason=None):
                frame={'choices':[{'index':0,'delta':{'content':part},'finish_reason':reason}]}
                self.wfile.write(('data: '+json.dumps(frame,ensure_ascii=False)+'\n\n').encode());self.wfile.flush()
            send(data[:mid])
            if not release.wait(60):return
            try:send(data[mid:]);send('','stop');self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush()
            except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    w=MainWindow(recovery_prompt=False);w.resize(1500,980);w.show();dialog=None
    def wait(predicate,seconds=65):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.003)
        assert predicate(),'AI预测原生验收超时：'+(dialog.status.text() if dialog else '')
    try:
        panel=w.ai_panel;settings=AISettingsStore(folder/('prediction-private-'+uuid4().hex)/'settings.json')
        settings.profiles=[ProviderConfig(name='Prediction loopback QA',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture',auth_kind='none',timeout_seconds=60,connect_timeout_seconds=30)]
        settings.budgets={'max_calls':1};settings.save();panel.settings=settings;panel.reload_profiles()
        original=w.doc.project.model_dump();value=fallback_generation('InAs/GaSb10周期','QA').exploration
        page=w.show_exploration(value,candidate=True);assert not page.isWindow() and page.layer_table.rowCount()==20
        assert page.layer_table.isVisible() and page.plot.isVisible() and page.ai_performance_button.isVisible()
        assert [m.material for m in value.materials]==['InAs','GaSb']
        w.run_action.trigger();wait(lambda:page.work is None and not page._pool.activeThreadCount())
        assert page.result;page.save_project(folder/'prediction-structure.epiexplore.json')
        app.processEvents();assert w.grab().save(str(folder/'main-structure-ai-button.png'))
        page.ai_performance_button.click();dialog=w.performance_windows[-1];dialog.device.setCurrentIndex(dialog.device.findData('detector'))
        assert dialog.context['kind']=='exploration' and len(dialog.context['input']['layers'])==20
        assert 'AlGaAs' not in str(dialog.context) and dialog.context['simulation']['ec_ev']
        dialog.start_button.click();wait(lambda:bool(dialog.live.toPlainText()))
        panel.show_run_monitor()
        assert dialog._work is not None and not release.is_set()
        assert panel.run_monitor.isVisible();panel.run_monitor.flush()
        assert panel.run_monitor.text.toPlainText()
        assert panel.run_monitor.grab().save(str(folder/'prediction-live-monitor.png'))
        release.set();wait(lambda:dialog._work is None and not dialog._pool.activeThreadCount())
        assert dialog.report and 'AI候选' in dialog.output.toPlainText(),dialog.status.text()
        dialog.export_to(folder/'ai-device-prediction.json')
        assert dialog.grab().save(str(folder/'ai-device-prediction.png'))
        content=requests[0]['messages'][-1]['content']
        if isinstance(content,list):content=''.join(item.get('text','') for item in content if item.get('type')=='text')
        content=json.loads(content)
        assert content['context']['input']['layers'][0]['material']=='InAs'
        assert len(content['context']['input']['layers'])==20 and content['device_type']=='detector'
        page.layer_table.item(0,1).setText('6');dialog.check_freshness()
        assert not dialog.is_current() and not dialog.export_button.isEnabled()
        assert w.performance_context()['simulation'] is None and w.doc.project.model_dump()==original
        report.update(success=True,request_count=len(requests),stream_before_completion=True,visible_project_context=True,
            main_workspace_layers=20,stale_export_blocked=True,original_project_preserved=True,
            steps=['主工作区显示20层InAs/GaSb与真实能带，圆形AI按钮可点击',
                '预测发送当前页层表、材料/仿真参数、有效曲线，未发送隐藏GaAs结构',
                '受控SSE在服务结束前实时出现在预测页和独立AI运行窗口',
                '本地合同校验后显示候选预测并导出输入与依据，编辑后旧预测失效'])
        return report
    finally:
        release.set()
        if dialog:
            dialog.cancel();wait(lambda:not dialog._pool.activeThreadCount());app.processEvents();dialog.close()
        w.force_close=True;w.close();app.processEvents()
        server.shutdown();server.server_close();thread.join(2)
        (folder/'prediction-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
