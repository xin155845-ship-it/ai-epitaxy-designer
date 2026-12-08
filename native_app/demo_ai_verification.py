"""Opt-in Windows release acceptance with a new public example and one request."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import time


class VerificationError(Exception):
    pass


@contextmanager
def demo_store(folder, live):
    from backend.app.ai.settings import AISettingsStore, ProviderConfig
    if live:
        settings_path=Path(os.environ['LOCALAPPDATA'])/'AI Epitaxy Designer/ai/settings.json'
        if not settings_path.is_file():
            raise VerificationError('当前Windows账户没有已保存的API配置')
        yield AISettingsStore(settings_path)
        return
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from threading import Thread
    class LocalSSE(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
            for content,reason in [('本机受控接口返回量子阱示例首段。',None),('该演示仅验证软件流程。',None),('', 'stop')]:
                data={'choices':[{'index':0,'delta':{'content':content},'finish_reason':reason}]}
                self.wfile.write(('data: '+json.dumps(data)+'\n\n').encode());self.wfile.flush();time.sleep(.12)
            self.wfile.write(b'data: [DONE]\n\n')
    server=ThreadingHTTPServer(('127.0.0.1',0),LocalSSE)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        store=AISettingsStore(folder/'fixture/settings.json')
        p=ProviderConfig(name='本机受控接口',model='demo',base_url=f'http://127.0.0.1:{server.server_port}/v1',auth_kind='none')
        store.profiles=[p];store.role_defaults={'performance':p.id}
        yield store
    finally:
        server.shutdown();server.server_close();thread.join(2)


def run_demo(output, *, live):
    from PySide6 import QtCore as C, QtGui as G, QtWidgets as W, QtTest
    from backend.app.release import VERSION
    from backend.app.fingerprints import digest
    from urllib.parse import urlsplit
    folder=Path(output).resolve()
    if folder.exists() and any(folder.iterdir()):return 2
    folder.mkdir(parents=True,exist_ok=True)
    os.environ['EPITAXY_DATA_DIR']=str(folder/'demo-data')
    os.environ.pop('EPITAXY_DB',None)
    os.environ['MPLCONFIGDIR']=str(folder/'mpl')
    from native_app.window import create_app, MainWindow
    report=dict(success=False,demo='built-in GaAs/AlGaAs single well',version=VERSION,
                frozen=bool(getattr(sys,'frozen',False)),endpoint='official DeepSeek' if live else 'loopback',
                mouse='Windows mouse events',region=None,request_count=0)
    app=create_app();w=MainWindow(recovery_prompt=False);dialog=None
    def require(ok,message):
        if not ok:raise VerificationError(message)
    def wait(predicate,seconds,message):
        deadline=time.monotonic()+seconds
        while not predicate() and time.monotonic()<deadline:
            app.processEvents();time.sleep(.006)
        require(predicate(),message)
    # Move and click only on windows owned by this process. Do not photograph
    # the full desktop or send input to another program covering the demo.
    api=ctypes.WinDLL('user32',use_last_error=True)
    api.WindowFromPoint.argtypes=[wintypes.POINT];api.WindowFromPoint.restype=wintypes.HWND
    api.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    api.SetForegroundWindow.argtypes=[wintypes.HWND]
    api.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
    api.mouse_event.argtypes=[wintypes.DWORD,wintypes.DWORD,wintypes.DWORD,wintypes.DWORD,ctypes.c_size_t]
    app.setQuitOnLastWindowClosed(False)
    old_pos=G.QCursor.pos()
    def move(point):
        G.QCursor.setPos(point);QtTest.QTest.qWait(65)
    def under_pointer():
        point=wintypes.POINT();api.GetCursorPos(ctypes.byref(point))
        hwnd=api.WindowFromPoint(point);pid=wintypes.DWORD()
        api.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        return hwnd,pid.value
    def press_on(button):
        hwnd,pid=under_pointer()
        pt=wintypes.POINT();ok=api.GetCursorPos(ctypes.byref(pt))
        native=wintypes.RECT();api.GetWindowRect(wintypes.HWND(int(button.winId())),ctypes.byref(native))
        report['pointer_check']=dict(visible=button.isVisible(),owned=pid==os.getpid(),hwnd_matches=hwnd==int(button.winId()),
            cursor_pos_valid=bool(ok),qt_cursor=[G.QCursor.pos().x(),G.QCursor.pos().y()],win_cursor=[pt.x,pt.y],
            qt_button=list(button.geometry().getRect()),win_button=[native.left,native.top,native.right,native.bottom],
            app_state=str(app.applicationState()),platform=app.platformName())
        require(pid==os.getpid() and hwnd==int(button.winId()),'悬浮按钮未处于当前鼠标下方，已停止点击')
        api.mouse_event(2,0,0,0,0);QtTest.QTest.qWait(55)
    def release():
        api.mouse_event(4,0,0,0,0);QtTest.QTest.qWait(75)
    try:
        with demo_store(folder,live) as store:
            w.ai_panel.settings=store;w.ai_panel.reload_profiles()
            profile=w.ai_panel.profile_for('performance')
            require(profile is not None,'性能分析没有默认配置')
            if live:
                url=urlsplit(profile.base_url)
                require(url.scheme=='https' and url.hostname=='api.deepseek.com' and url.port in (None,443)
                        and url.path.rstrip('/') in ('','/v1') and not url.query and not url.fragment and not url.username and not url.password,
                        '性能分析默认配置没有指向DeepSeek官方端点')
                require(bool(store.get_secret(profile.id)),'当前Windows账户无法读取已配置的DeepSeek凭据')
            report['model']=profile.model
            before_calls=store.attempt_totals['calls']
            # Use this session's selected configuration without altering saved retry settings.
            selected=profile.model_copy(update={'max_retries':0})
            w.setWindowFlag(C.Qt.WindowType.WindowStaysOnTopHint,True)
            w.showMaximized();w.raise_();w.activateWindow();api.SetForegroundWindow(int(w.winId()));QtTest.QTest.qWait(300)
            require(app.platformName()=='windows','请在Windows交互式桌面运行')
            initial=w.doc.project.model_dump(mode='json')
            require([(l.material,l.thickness_nm) for l in w.doc.project.structure.layers]==[('AlGaAs',20.),('GaAs',8.),('AlGaAs',20.)],'内置示例结构与验收输入不符')
            w.run_action.trigger();wait(lambda:w.job is None,35,'本地能带计算超时')
            require(w.current_result(),'未得到与内置结构相符的有效结果')
            from native_app.analysis_regions import main_context_provider
            expected=main_context_provider(w,'bands')()
            def checked_profile(role):
                win=w.performance_windows[-1]
                require(role=='performance' and win.context==expected and win.context['input']==expected['input']
                        and w.doc.project.model_dump(mode='json')==initial and not win.prompt.toPlainText().strip(),
                        '验收请求与公开示例不符')
                return selected
            w.ai_panel.profile_for=checked_profile
            button=w.ai_performance_button
            target=w.plot.mapToGlobal(w.plot.rect().center())
            button.move(target-C.QPoint(120,65)-button.rect().center())
            button.show();button.raise_()
            api.SetWindowPos(int(button.winId()),wintypes.HWND(-1),0,0,0,0,0x0013)
            move(button.geometry().center())
            origin=button.geometry().center()
            target=w.plot.mapToGlobal(w.plot.rect().center())
            before=len(w.performance_windows)
            press_on(button)
            try:
                for step in range(1,9):
                    move(origin+(target-origin)* (step/8))
            finally:release()
            W.QToolTip.hideText();QtTest.QTest.qWait(230)
            detected=w.floating_ai.target()
            report.update(drag_without_submit=len(w.performance_windows)==before,
                          region=detected.region if detected else None,
                          distance_to_chart_center=(button.geometry().center()-target).manhattanLength())
            require(report['drag_without_submit'] and report['region']=='bands','鼠标拖放未命中能带区域')
            move(button.geometry().center());start=time.monotonic()
            press_on(button);release()
            wait(lambda:len(w.performance_windows)==before+1,8,'点击后未打开分析窗口')
            dialog=w.performance_windows[-1]
            wait(lambda:dialog._run is not None or dialog.sent_request is not None,8,'未启动区域分析')
            first=None
            deadline=start+min(profile.timeout_seconds+15,615)
            while dialog._work is not None and time.monotonic()<deadline:
                app.processEvents()
                if first is None and dialog.live.toPlainText().strip():first=time.monotonic()-start
                time.sleep(.006)
            if first is None and dialog.live.toPlainText().strip():first=time.monotonic()-start
            report.update(request_count=store.attempt_totals['calls']-before_calls,first_text_s=first,
                          elapsed_s=round(time.monotonic()-start,3),source=dialog.analysis.source)
            require(dialog._work is None and first is not None,'未收到完整公开正文')
            require(report['request_count']==1 and dialog.analysis.source in ('cloud_text','cloud_structured'),'云端未完成单次演示分析')
            require(json.loads(dialog.data.toPlainText())==dialog.sent_request['payload'],'实际发送数据与预览不一致')
            dialog.export_to(folder/'public-demo-report.json')
            exported=json.loads((folder/'public-demo-report.json').read_text(encoding='utf-8'))
            require(exported['sent_request']==dialog.sent_request and exported['context']['analysis_region']['key']=='bands','导出记录未匹配实际请求')
            report.update(success=True,payload_sha256=digest(exported['sent_request']['payload']),report_file='public-demo-report.json')
            dialog.grab().save(str(folder/'public-demo-report.png'))
    except VerificationError as error:report['error']=str(error)
    except Exception as error:report['error']='演示流程未完成：'+type(error).__name__
    finally:
        if dialog:
            dialog.cancel();dialog._pool.waitForDone(10000);dialog.close()
        G.QCursor.setPos(old_pos);w.force_close=True;w.close();app.processEvents()
        (folder/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return 0 if report['success'] else 1
