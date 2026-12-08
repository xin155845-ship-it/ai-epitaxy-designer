"""Frozen-compatible native floating entry acceptance; no cloud provider is used."""
import json
import time
import traceback
from pathlib import Path
from uuid import uuid4


def run_floating_selftest(app,folder):
    from PySide6 import QtCore as C,QtGui as G,QtWidgets as W,QtTest
    from backend.app.ai.settings import AISettingsStore
    from native_app.window import MainWindow
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    report={'success':False,'cloud_credentials_verified':False,'request_count':0,
            'platform':app.platformName(),'regions':[],'steps':[],'message_boxes':[]}
    dialogs=[];aux=[];w=MainWindow(recovery_prompt=False);w.resize(1440,940)
    settings=AISettingsStore(folder/('private-'+uuid4().hex)/'settings.json');settings.profiles=[]
    w.ai_panel.settings=settings;w.ai_panel.reload_profiles()
    # An explicit offline profile selector makes the executable acceptance safe
    # even when the user's normal profile settings exist on the machine.
    w.ai_panel.profile_for=lambda role:None

    class ConfirmationGuard(C.QObject):
        def eventFilter(self,obj,event):
            if event.type()==C.QEvent.Type.Show and isinstance(obj,W.QMessageBox):
                report['message_boxes'].append(obj.windowTitle()+'：'+obj.text())
                C.QTimer.singleShot(0,obj.reject)
            return False
    guard=ConfirmationGuard();app.installEventFilter(guard)

    def wait(predicate,seconds=30):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.005)
        assert predicate(),'悬浮AI原生验收超时'

    def shot(host,name,with_float=False):
        # QWidget.grab records only our own UI. The Tool is a separate native
        # window, so add its actual rendered pixels at its exact window position.
        pixmap=host.grab()
        button=w.ai_performance_button
        if with_float and button.isVisible():
            painter=G.QPainter(pixmap)
            painter.drawPixmap(host.mapFromGlobal(button.pos()),button.grab());painter.end()
        assert pixmap.save(str(folder/name)),name

    def locate(host,widget,region):
        host.show();host.raise_();host.activateWindow();QtTest.QTest.qWait(70)
        button=w.ai_performance_button;point=widget.mapToGlobal(widget.rect().center())
        w.floating_ai.adopt_window(host);button.move(point-button.rect().center());button.show();QtTest.QTest.qWait(40)
        target=w.floating_ai.target()
        if target is None or target.region!=region:
            def describe(item):
                return None if item is None else {'type':type(item).__name__,'window':item.window().windowTitle()}
            visible=button.isVisible();normal=describe(W.QApplication.widgetAt(point));button.hide()
            uncovered=describe(W.QApplication.widgetAt(point))
            if visible:button.show()
            report['hit_diagnostic']={'expected':region,'point':[point.x(),point.y()],
                'button_geometry':list(button.geometry().getRect()),'host_geometry':list(host.geometry().getRect()),
                'host_visible':host.isVisible(),'button_visible':visible,'active_window':describe(app.activeWindow()),
                'application_state':str(app.applicationState()),'widget_at':normal,'without_button':uncovered,
                'screen':list(host.screen().geometry().getRect()),'device_pixel_ratio':host.devicePixelRatioF()}
            shot(host,'floating-hit-failure.png',True)
        assert target is not None and target.region==region,(region,target)
        return button

    def analyze(host,widget,region):
        button=locate(host,widget,region);shot(host,'floating-'+region+'.png',True)
        before=len(w.performance_windows)
        QtTest.QTest.mouseClick(button,C.Qt.MouseButton.LeftButton,pos=button.rect().center())
        wait(lambda:len(w.performance_windows)==before+1)
        dialog=w.performance_windows[-1];dialogs.append(dialog)
        wait(lambda:dialog.sent_request is not None)
        assert dialog.context['analysis_region']['key']==region
        assert dialog.analysis.source=='local' and dialog.analysis.reason=='unconfigured'
        assert dialog._work is None and dialog._run is None
        assert not dialog.isModal() and not report['message_boxes']
        assert dialog.data.isReadOnly() and dialog.instructions.isReadOnly()
        assert json.loads(dialog.data.toPlainText())==dialog.sent_request['payload']
        assert dialog.sent_request['system_prompt'] in dialog.instructions.toPlainText()
        before_fingerprint=dialog.context['fingerprint'];button.move(button.pos()+C.QPoint(-30,20))
        rebound=dialog._context_provider()
        assert rebound['analysis_region']['key']==region and rebound['fingerprint']==before_fingerprint
        dialog.export_to(folder/('floating-'+region+'-analysis.json'))
        dialog.tabs.setCurrentWidget(dialog.output);app.processEvents();shot(dialog,'floating-'+region+'-analysis.png')
        if region=='bands':
            dialog.tabs.setCurrentWidget(dialog.data);app.processEvents();shot(dialog,'floating-request-data.png')
            dialog.tabs.setCurrentWidget(dialog.instructions);app.processEvents();shot(dialog,'floating-request-prompt.png')
        report['regions'].append({'key':region,'kind':dialog.context['kind'],'snapshot_bound':True,
                                  'readonly_request':True,'autostart':True,'source':'local','cloud_status':'unconfigured'})
        dialog.close();app.processEvents()
        return dialog.context

    try:
        w.show();w.run_action.trigger();wait(lambda:w.job is None);assert w.current_result()
        original=w.doc.project.model_dump(mode='json')
        button=locate(w,w.plot,'bands');before=button.pos();count=len(w.performance_windows)
        QtTest.QTest.mousePress(button,C.Qt.MouseButton.LeftButton,pos=button.rect().center())
        QtTest.QTest.mouseMove(button,button.rect().center()+C.QPoint(75,24),delay=20)
        QtTest.QTest.mouseRelease(button,C.Qt.MouseButton.LeftButton,pos=button.rect().center())
        app.processEvents();assert button.pos()!=before and len(w.performance_windows)==count
        report['drag_without_submit']=True
        analyze(w,w.layers,'structure');analyze(w,w.plot,'bands')
        scan=w.scan_dialog();aux.append(scan);scan.select_layers([1]);scan.points.setValue(3)
        scan.start_value.setText('6');scan.stop_value.setText('10');scan.start()
        wait(lambda:scan._work is None and not scan._pool.activeThreadCount())
        assert len(scan.frames)==3 and all(frame['status']=='succeeded' for frame in scan.frames)
        scan.slider.setValue(2);context=analyze(scan,scan.plot,'sweep')
        assert context['analysis_region']['frame_index']==2
        assert context['input']['structure']['layers'][1]['thickness_nm']==10
        assert context['simulation']['input_hash']==scan.frames[2]['result']['input_hash']
        assert context['region_data']['source_input']['structure']['layers'][1]['thickness_nm']==8
        scan.close()
        figure=w.figure_dialog();aux.append(figure);context=analyze(figure,figure.canvas,'figure')
        assert context['kind']=='figure' and not context['input'].get('structure')
        assert w.doc.project.model_dump(mode='json')==original
        figure.force_close=True;figure.close()
        assert all(dialog.sent_request is not None for dialog in dialogs)
        report.update(no_runtime_confirmation=True,readonly_request=True,bound_context=True,source_unchanged=True,
                      screenshot_method='本软件窗口与悬浮控件原生像素按实际位置合成；不捕获其他程序')
        report['steps']=['原生悬浮按钮拖动松手不提交，短按直接打开并自动分析',
                         '结构、能带、扫描当前帧及科学绘图分别绑定对应快照',
                         '离线验收无云端请求、无逐次确认弹窗，发送数据与提示词只读可导出',
                         '主窗口关闭后注销事件过滤器、禁用快捷键并释放区域引用']
        w.force_close=True;w.close();app.processEvents()
        report['cleanup']=w.floating_ai._disposed and not w.ai_performance_button.isVisible() and not w.floating_ai.shortcut.isEnabled() and not w.floating_ai.regions.windows
        assert report['cleanup'];report['success']=True
        return report
    except Exception:
        report['error']=traceback.format_exc();raise
    finally:
        for dialog in dialogs:
            dialog.cancel();dialog._pool.waitForDone(5000);dialog.close()
        for child in aux:child.force_close=True;child.close()
        w.force_close=True;w.close();app.processEvents();app.removeEventFilter(guard)
        (folder/'floating-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
