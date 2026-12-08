"""Installed-EXE QA: real QtAgg, explicit local SSE and numeric data round trips."""
import json
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from uuid import uuid4


def run_performance_selftest(app,window,path,*,vault=None):
    from backend.app.ai.settings import AISettingsStore,ProviderConfig
    from backend.app.figures.assets import asset_from_result
    from backend.app.figures.contracts import PlotSpec,PlotSeries
    from backend.app.optics.transfer_matrix import reflectance_transmittance
    from backend.app.optics.cavity import fp_modes
    from native_app.dialogs.ai_quick_setup import AIQuickSetupDialog
    from native_app.dialogs.performance import PerformanceDialog
    from native_app.figure_window import FigureWindow
    folder=Path(path).parent;qa=folder/('upgrade-private-'+uuid4().hex);qa.mkdir(parents=True)
    panel=window.ai_panel;old_settings=panel.settings;old_profile=panel.profiles.currentData()
    report={'success':False,'steps':[],'cloud_credentials_verified':False}
    windows=[];release=threading.Event();request_seen=threading.Event();handler_started=threading.Event();requests=[];payloads=[];qa_errors=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            handler_started.set()
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));requests.append(body);request_seen.set()
            assert self.headers.get('Authorization') is None
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
            answer=json.dumps(payloads.pop(0),ensure_ascii=False);mid=len(answer)//2
            def send(part,reason=None):
                item={'choices':[{'index':0,'delta':{'content':part},'finish_reason':reason}]}
                self.wfile.write(('data: '+json.dumps(item,ensure_ascii=False)+'\n\n').encode());self.wfile.flush()
            send(answer[:mid])
            if not release.wait(60):return
            try:
                send(answer[mid:]);send('','stop');self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush()
            except (ConnectionResetError,BrokenPipeError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def wait(predicate,seconds=45):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.003)
        if not predicate():
            import faulthandler,sys
            with (folder/'controlled-qa-timeout-threads.txt').open('w',encoding='utf-8') as log:faulthandler.dump_traceback(file=log,all_threads=True)
            report['controlled_socket_frames']=[]
            for frame in sys._current_frames().values():
                while frame:
                    if frame.f_code.co_name=='create_connection' and frame.f_code.co_filename.endswith('socket.py'):
                        report['controlled_socket_frames'].append({key:repr(frame.f_locals.get(key)) for key in ('address','sa','timeout','source_address')})
                    frame=frame.f_back
            report['controlled_server_address']=repr(server.server_address)
        assert predicate(),'Upgrade UI self-test timeout'
    try:
        settings=AISettingsStore(qa/'settings.json',vault=vault)
        quick=AIQuickSetupDialog(window,settings);windows.append(quick);quick.show()
        quick.preset.setCurrentIndex(quick.preset.findData('deepseek-official'));quick.key.setText('release-qa-placeholder-not-a-real-key')
        assert quick.save_profile();assert settings.profiles[0].base_url=='https://api.deepseek.com/v1'
        assert not requests
        app.processEvents();assert quick.grab().save(str(folder/'api-quick-setup.png'));quick.close()
        report['steps'].append('native official preset + key-only protected save without inference')
        # Exercise the normal 60s production profile. Cold frozen Windows TCP
        # connects have been measured at ~14s on this machine; a 12s fixture
        # rejected them before the first SSE frame despite a healthy server.
        config=ProviderConfig(name='Upgrade local SSE QA',protocol='chat',base_url=f'http://127.0.0.1:{server.server_port}/v1',model='fixture',auth_kind='none',connect_timeout_seconds=30)
        report['request_timeout_seconds']=config.timeout_seconds
        settings.profiles=[config];settings.role_defaults={'plot':config.id,'structure':config.id};settings.budgets={'max_calls':1};settings.save()
        panel.settings=settings;panel.reload_profiles()
        assets=asset_from_result(window.doc.project,window.doc.result,['ec_ev','ev_ev'])
        figure=FigureWindow(window,assets);window.figure_windows.append(figure);windows.append(figure);figure.show()
        spec=PlotSpec(title='真实计算能带 / Real simulated bands',series=[PlotSeries(data_id=assets[0].id,x='z_nm',y=k,label=k,panel=i) for i,k in enumerate(['ec_ev','ev_ev'])])
        payloads.append(spec.model_dump(mode='json'));figure.prompt.setPlainText('将现有导带和价带画成上下两个子图，不改变数据。');figure.ai_plot()
        panel.show_run_monitor()
        from PySide6 import QtCore as C,QtWidgets as W
        review_timer=C.QTimer();review_timer.setInterval(30)
        def accept_review():
            for widget in app.topLevelWidgets():
                if isinstance(widget,W.QDialog) and widget.windowTitle()=='AI绘图预览 · 确认后采用':
                    report['plot_review_confirmed']=True;widget.accept();review_timer.stop()
        review_timer.timeout.connect(accept_review);review_timer.start()
        if figure._work:figure._work.signals.failed.connect(lambda state,error:qa_errors.append({'state':state,'error':error}))
        wait(request_seen.is_set)
        wait(lambda:panel.run_monitor is not None and bool(panel.run_monitor.text.toPlainText()))
        assert figure._work is not None and not release.is_set()
        report['stream_before_completion']=True
        assert panel.run_monitor.grab().save(str(folder/'ai-live-monitor.png'))
        release.set();wait(lambda:figure._work is None and not figure._pool.activeThreadCount())
        review_timer.stop();assert report.get('plot_review_confirmed')
        assert figure.spec.title==spec.title and len(figure.canvas.figure.axes)==2,figure.note.text()
        assert settings.attempt_totals['calls']==1 and settings.usage_totals['calls']==1
        assert settings.usage_history[-1]['input_tokens'] is None
        report['steps'].append('real loopback SSE appears in native monitor before final server release; one budget debit')
        project=folder/'verified.epifig.zip';figure.save_project(project);figure.load_project(project)
        assert figure.assets[assets[0].id].content_hash==assets[0].content_hash;report['figure_hash_preserved']=True
        for fmt in ('svg','pdf','png','tiff'):figure.export_to(folder/('scientific-figure.'+fmt))
        assert '<text' in (folder/'scientific-figure.svg').read_text(encoding='utf-8')
        import pymupdf
        with pymupdf.open(folder/'scientific-figure.pdf') as pdf:assert 'ec_ev' in pdf[0].get_text()
        app.processEvents();assert figure.grab().save(str(folder/'scientific-workbench.png'))
        report['steps'].append('AI PlotSpec uses selected real data; native QtAgg two-panel plot + undo-ready spec')
        report['steps'].append('exact data hash save/reopen; real SVG/PDF editable text + PNG/TIFF export')
        perf=PerformanceDialog(window);windows.append(perf);window.performance_windows.append(perf);perf.show()
        perf.formula.setCurrentIndex(perf.formula.findData('responsivity'));perf.fields['wavelength_nm'].setText('980');perf.calculate()
        assert perf.result.value is None
        perf.fields['quantum_efficiency'].setText('0.8');perf.calculate();assert abs(perf.result.value-.8*1.602176634e-19*980e-9/(6.62607015e-34*299792458))<1e-12
        scan=perf.sensitivity_asset('wavelength_nm',900,1100,5);assert len(scan.values['responsivity'])==5
        app.processEvents();assert perf.grab().save(str(folder/'performance-analysis.png'))
        perf.current_metric('lasing_wavelength');assert perf.result.value is None and perf.result.status=='unavailable';report['lasing_unavailable']=True
        report['steps'].append('analytic responsivity + missing efficiency gate + true 5-point sensitivity + lasing capability refusal')
        fp=fp_modes(length_m=.001,phase_index=3.5,group_index=3.6,wavelength_min_nm=970,wavelength_max_nm=990)
        r,t=reflectance_transmittance([3.5,3.0]*10,[1000/(4*n) for n in [3.5,3.0]*10],1000)
        assert len(fp['orders'])>10 and abs(r+t-1)<1e-12
        report['steps'].append('FP cavity mode and passive quarter-wave DBR analytical checks; no lasing claim')
        report.update(success=True,request_count=len(requests),figure_font=figure.canvas.figure.epitaxy_metadata,performance_value=.8*980/1239.8419843320026)
    finally:
        if 'review_timer' in locals():review_timer.stop()
        report['controlled_qa_errors']=qa_errors
        report['handler_started']=handler_started.is_set()
        report['request_received']=request_seen.is_set()
        if 'figure' in locals() and hasattr(figure,'_run'):
            report['controlled_run_events']=[event.model_dump(mode='json') for event in panel.run_controller.subscribe(figure._run) if event.kind!='text_delta']
        if not report['success']:
            report['controlled_qa_figure_note']=figure.note.text() if 'figure' in locals() else None
        release.set()
        for widget in windows:
            if getattr(widget,'_work',None):widget._work.cancelled.set()
        for widget in windows:
            if hasattr(widget,'_pool'):
                wait(lambda widget=widget:widget._pool.activeThreadCount()==0)
            if isinstance(widget,FigureWindow):widget.force_close=True
            widget.close()
        if panel.run_monitor:panel.run_monitor.hide()
        panel.settings=old_settings;panel.reload_profiles()
        index=panel.profiles.findData(old_profile)
        if index>=0:panel.profiles.setCurrentIndex(index)
        server.shutdown();server.server_close();thread.join(2)
        (folder/'performance-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report
