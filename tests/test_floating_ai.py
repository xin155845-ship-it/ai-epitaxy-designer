"""Floating entry must select local data without treating a drag as submission."""
import pytest
from PySide6 import QtCore as C, QtWidgets as W, QtTest
from native_app.window import create_app


def test_drag_never_clicks_and_keyboard_activates():
    from native_app.floating_ai import FloatingAIButton
    app=create_app();host=W.QWidget();host.resize(600,400);host.show()
    button=FloatingAIButton(host);button.show();calls=[];button.clicked.connect(lambda:calls.append(1))
    try:
        QtTest.QTest.mousePress(button,C.Qt.MouseButton.LeftButton,pos=C.QPoint(10,10))
        QtTest.QTest.mouseMove(button,C.QPoint(90,30))
        QtTest.QTest.mouseRelease(button,C.Qt.MouseButton.LeftButton,pos=C.QPoint(90,30))
        assert calls==[]
        QtTest.QTest.mouseClick(button,C.Qt.MouseButton.LeftButton,pos=button.rect().center())
        assert calls==[1]
        QtTest.QTest.keyClick(button,C.Qt.Key.Key_Space)
        assert calls==[1,1]
    finally:button.close();host.close();app.processEvents()


def test_regions_resolve_child_and_unknown_fallback_only_owned_windows():
    from native_app.analysis_regions import AnalysisRegions
    app=create_app();host=W.QWidget();child=W.QWidget(host);nested=W.QLabel('plot',child)
    host.resize(500,400);child.setGeometry(100,100,200,150);nested.setGeometry(5,5,80,30);host.show()
    other=W.QWidget();other.resize(100,100);other.move(700,100);other.show()
    registry=AnalysisRegions(host);registry.register_window(host,lambda region:lambda:{'region':region})
    registry.register(child,'bands');app.processEvents()
    try:
        assert registry.resolve(nested.mapToGlobal(C.QPoint(4,4))).region=='bands'
        fallback=registry.resolve(host.mapToGlobal(C.QPoint(10,10)))
        assert fallback.region=='project' and '综合分析' in fallback.label
        assert registry.resolve(other.mapToGlobal(C.QPoint(20,20))) is None
        assert registry.resolve(C.QPoint(-20000,-20000)) is None
    finally:host.close();other.close();app.processEvents()


def test_button_clamps_and_controller_can_switch_owned_windows():
    from native_app.floating_ai import FloatingAIController
    app=create_app();host=W.QWidget();host.resize(500,400);host.show()
    host.safe=lambda fn:fn();host.ai_performance_dialog=lambda **kw:None
    controller=FloatingAIController(host);second=W.QDialog(host);second.resize(320,240);second.move(600,100)
    controller.regions.register_window(second,lambda region:lambda:{'region':region});second.show();app.processEvents()
    try:
        controller.adopt_window(second);controller.button.move(-10000,-10000);controller.clamp()
        assert second.frameGeometry().contains(controller.button.geometry())
        second.resize(180,130);app.processEvents();controller.clamp()
        assert second.frameGeometry().contains(controller.button.geometry())
        second.close();app.processEvents();controller.reset_position()
        assert controller.host is host
        assert not controller.button.windowFlags() & C.Qt.WindowType.WindowStaysOnTopHint
    finally:controller.dispose();host.close();app.processEvents()


def test_main_provider_binds_region_and_rejects_workspace_switch():
    from native_app.analysis_regions import main_context_provider
    from native_app.window import MainWindow
    from backend.app.ai.complete import fallback_generation
    app=create_app();host=MainWindow(recovery_prompt=False)
    try:
        provider=main_context_provider(host,'bands');context=provider()
        assert context['analysis_region']['key']=='bands'
        host.show_exploration(fallback_generation('InAs/GaSb','QA').exploration)
        with pytest.raises(ValueError):provider()
    finally:host.force_close=True;host.close();app.processEvents()


def test_sweep_provider_uses_saved_collection_instead_of_main_project(monkeypatch):
    from native_app.analysis_regions import sweep_context_provider
    from native_app.window import MainWindow
    from native_app.dialogs.band_sweep import BandSweepDialog
    from backend.app.design.search import template
    from backend.app.fingerprints import digest
    app=create_app();host=MainWindow(recovery_prompt=False);sweep=BandSweepDialog(host)
    value=template();value.name='保存的扫描源'
    sweep.bundle={'kind':'project','input_snapshot':value.model_dump(mode='json'),'source_hash':digest(value.model_dump(mode='json')),'options':{},'frames':[]}
    try:
        provider=sweep_context_provider(sweep,'sweep');context=provider()
        assert context['input']['name']=='保存的扫描源'
        host.doc.project.name='无关主项目'
        assert provider()['fingerprint']==context['fingerprint']
        sweep.close()
        with pytest.raises(ValueError):provider()
    finally:host.force_close=True;host.close();app.processEvents()


def test_figure_provider_never_includes_unrelated_main_structure():
    from native_app.analysis_regions import figure_context_provider
    from native_app.window import MainWindow
    from native_app.figure_window import FigureWindow
    app=create_app();host=MainWindow(recovery_prompt=False);figure=FigureWindow(host,[])
    try:
        context=figure_context_provider(figure,'figure')()
        assert context['kind']=='figure'
        assert not context['input'].get('structure')
        assert host.doc.project.name not in str(context)
    finally:figure.force_close=True;figure.close();host.force_close=True;host.close();app.processEvents()


def test_floating_hit_skips_itself_and_keeps_target_after_moving(monkeypatch):
    from native_app.window import MainWindow
    app=create_app();host=MainWindow(recovery_prompt=False);host.show();host.raise_();host.activateWindow();app.processEvents()
    calls=[];monkeypatch.setattr(host,'ai_performance_dialog',lambda **kw:calls.append(kw))
    try:
        button=host.floating_ai.button
        button.move(host.plot.mapToGlobal(host.plot.rect().center())-button.rect().center());button.show();app.processEvents()
        target=host.floating_ai.target()
        assert target is not None and target.region=='bands'
        button.click()
        assert len(calls)==1 and calls[0]['autostart'] is True
        button.move(host.layers.mapToGlobal(host.layers.rect().center())-button.rect().center())
        assert calls[0]['context_provider']()['analysis_region']['key']=='bands'
        host.activateWindow();host.setFocus();app.processEvents()
        QtTest.QTest.keyClick(host,C.Qt.Key.Key_A,C.Qt.KeyboardModifier.ControlModifier|C.Qt.KeyboardModifier.AltModifier)
        assert len(calls)==2
    finally:host.force_close=True;host.close();app.processEvents()


def test_process_provider_passes_only_matching_diagnostics(monkeypatch):
    from native_app.analysis_regions import main_context_provider
    from native_app.window import MainWindow
    from backend.app.fingerprints import TaskContext,physics_key
    from backend.app.performance import region_context
    app=create_app();host=MainWindow(recovery_prompt=False);captured=[]
    monkeypatch.setattr(region_context,'build_region_context',lambda base,region,**kw:captured.append((base,kw)) or base)
    try:
        diagnostic={'input_hash':physics_key(host.doc.project),'z_nm':[0,1],'electrostatics':{'converged':False,'potential_v':[0,.1]}}
        host.last_diagnostic=diagnostic;host.diagnostic_context=TaskContext.create(host.doc.project,host.doc.session_id)
        provider=main_context_provider(host,'potential');provider()
        assert captured[-1][0]['result_is_diagnostic'] is True
        assert captured[-1][1]['result']==diagnostic
        host.doc.project.structure.layers[0].thickness_nm+=1;provider()
        assert captured[-1][1]['result'] is None
    finally:host.force_close=True;host.close();app.processEvents()


def test_main_legacy_scan_uses_its_snapshot_and_is_invalidated_on_edit(monkeypatch):
    from native_app.analysis_regions import main_context_provider
    from native_app.window import MainWindow
    from backend.app.performance import region_context
    app=create_app();host=MainWindow(recovery_prompt=False);captured=[]
    monkeypatch.setattr(region_context,'build_region_context',lambda base,region,**kw:captured.append((base,kw)) or base)
    try:
        host.scan_result={'input_snapshot':host.doc.project.model_dump(mode='json'),'points':[],'scan':{}}
        provider=main_context_provider(host,'sweep');provider()
        assert captured[-1][1]['sweep']==host.scan_result
        host.doc.project.structure.layers[0].thickness_nm+=1
        with pytest.raises(ValueError):provider()
    finally:host.force_close=True;host.close();app.processEvents()


def test_closed_dialog_does_not_start_queued_request(monkeypatch):
    from native_app.window import MainWindow
    from native_app.dialogs.device_prediction import DevicePredictionDialog
    app=create_app();host=MainWindow(recovery_prompt=False);calls=[]
    monkeypatch.setattr(DevicePredictionDialog,'start',lambda self:calls.append(self))
    try:
        dialog=host.ai_performance_dialog(autostart=True);dialog.close();app.processEvents()
        assert calls==[]
        visible=host.ai_performance_dialog(autostart=True);app.processEvents()
        assert calls==[visible]
    finally:host.force_close=True;host.close();app.processEvents()


def test_native_transparent_tool_fallback_hides_only_overlay_and_restores(monkeypatch):
    from native_app.window import MainWindow
    app=create_app();host=MainWindow(recovery_prompt=False);host.show();host.raise_();host.activateWindow();app.processEvents()
    button=host.ai_performance_button;button.move(host.plot.mapToGlobal(host.plot.rect().center())-button.rect().center());button.show();app.processEvents()
    widget_at=W.QApplication.widgetAt;calls=[]
    def native_hit(point):
        calls.append(button.isVisible())
        # Windows may keep a native Tool HWND in the hit chain after Qt sets
        # WA_TransparentForMouseEvents, then return no underlying widget.
        return None if button.isVisible() else widget_at(point)
    monkeypatch.setattr(W.QApplication,'widgetAt',native_hit)
    try:
        target=host.floating_ai.target()
        assert target is not None and target.region=='bands'
        assert calls==[True,False] and button.isVisible()
        assert button.parentWidget() is host
    finally:host.force_close=True;host.close();app.processEvents()


def test_new_sweep_provider_keeps_source_and_unrun_options():
    from native_app.analysis_regions import sweep_context_provider
    from native_app.window import MainWindow
    from native_app.dialogs.band_sweep import BandSweepDialog
    app=create_app();host=MainWindow(recovery_prompt=False);sweep=BandSweepDialog(host)
    try:
        context=sweep_context_provider(sweep)()
        assert len(context['input']['structure']['layers'])==3
        assert context['region_data']['options']==sweep.options().model_dump(mode='json')
        assert context['simulation'] is None
        assert context['region_data']['frames']==[] and context['region_data']['points']==[]
        assert any('尚未开始扫描' in note for note in context['region_data']['warnings'])
        sweep.start_value.setText('invalid input')
        with pytest.raises(ValueError,match='扫描设置'):sweep_context_provider(sweep)()
    finally:sweep.close();host.force_close=True;host.close();app.processEvents()


def test_empty_main_scan_plot_keeps_current_source_without_results():
    from native_app.analysis_regions import main_context_provider
    from native_app.window import MainWindow
    app=create_app();host=MainWindow(recovery_prompt=False)
    try:
        context=main_context_provider(host,'sweep')()
        assert len(context['input']['structure']['layers'])==3
        assert context['simulation'] is None and context['region_data']['frames']==[]
        assert context['region_data']['options']=={}
    finally:host.force_close=True;host.close();app.processEvents()


def test_closed_owner_disposes_filter_and_cannot_reactivate_float(monkeypatch):
    from native_app.window import MainWindow
    app=create_app();first=MainWindow(recovery_prompt=False);second=MainWindow(recovery_prompt=False)
    first.show();second.show();app.processEvents();controller=first.floating_ai;seen=[]
    original=controller.eventFilter
    def observe(obj,event):
        seen.append(event.type());return original(obj,event)
    monkeypatch.setattr(controller,'eventFilter',observe)
    try:
        first.force_close=True;first.close();app.processEvents();seen.clear()
        second.activateWindow();second.resize(second.size().width()+5,second.height());app.processEvents()
        app.sendEvent(app,C.QEvent(C.QEvent.Type.ApplicationActivate));app.processEvents()
        assert not controller.button.isVisible()
        assert not controller.shortcut.isEnabled()
        assert not controller.regions.windows and not controller.regions.widgets
        assert seen==[]
        controller.dispose();controller.reset_position()
        assert not controller.button.isVisible()
    finally:
        first.force_close=True;second.force_close=True;first.close();second.close();app.processEvents()


def test_cancelled_main_close_keeps_floating_controller_active(monkeypatch):
    from native_app.window import MainWindow
    app=create_app();host=MainWindow(recovery_prompt=False);host.show();app.processEvents()
    monkeypatch.setattr(host,'confirm_leave',lambda:False)
    try:
        host.close();app.processEvents()
        assert host.isVisible() and not host.floating_ai._disposed
        assert host.floating_ai.shortcut.isEnabled() and host in host.floating_ai.regions.windows
    finally:host.force_close=True;host.close();app.processEvents()


def test_floating_native_render_has_transparent_corners():
    from native_app.floating_ai import FloatingAIButton
    app=create_app();host=W.QWidget();button=FloatingAIButton(host);host.show();button.show();app.processEvents()
    try:
        pixels=button.grab().toImage()
        for x,y in ((0,0),(pixels.width()-1,0),(0,pixels.height()-1),(pixels.width()-1,pixels.height()-1)):
            assert pixels.pixelColor(x,y).alpha()==0
        assert pixels.pixelColor(pixels.width()//2,pixels.height()//2).alpha()==255
    finally:button.close();host.close();app.processEvents()
