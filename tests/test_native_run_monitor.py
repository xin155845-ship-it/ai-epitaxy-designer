from PySide6 import QtWidgets as W
from backend.app.ai.events import RunEvent,RunEventStore
from native_app.run_controller import RunController
from native_app.run_monitor import RunMonitorWindow


def test_close_and_reopen_preserves_run_and_terminal_blocks_late_text(tmp_path):
    from native_app.window import create_app
    app=create_app()
    controller=RunController(RunEventStore(tmp_path/'runs.sqlite3'))
    cancelled=[];run=controller.begin('结构建议',cancel=lambda:cancelled.append(True))
    monitor=RunMonitorWindow(controller=controller);monitor.bind(run);monitor.show()
    controller.receive(run,RunEvent(run_id='wire',task_id='wire',seq=1,kind='text_delta',payload={'text':'实时文本'}))
    app.processEvents();monitor.flush()
    assert '实时文本' in monitor.text.toPlainText()
    monitor.close();assert not cancelled
    controller.finish(run,'completed');monitor.bind(run);monitor.show();monitor.flush()
    assert 'completed' in monitor.state.text()
    controller.receive(run,RunEvent(run_id='wire',task_id='wire',seq=2,kind='text_delta',payload={'text':'late'}))
    monitor.flush();assert 'late' not in monitor.text.toPlainText()
    assert '实时文本' in monitor.text.toPlainText();monitor.close()


def test_plot_and_performance_keep_wire_cancellation_and_timeout(tmp_path):
    from native_app.window import create_app,MainWindow
    from native_app.figure_window import FigureWindow
    from native_app.dialogs.performance import PerformanceDialog
    from native_app.workers import Work
    app=create_app();window=MainWindow(recovery_prompt=False)
    try:
        for cls in (FigureWindow,PerformanceDialog):
            for state in ('cancelled','timed_out'):
                widget=cls(window,[]) if cls is FigureWindow else cls(window)
                run=window.ai_panel.run_controller.begin('controlled lifecycle')
                window.ai_panel.run_controller.receive(run,RunEvent(run_id='wire',task_id='wire',seq=1,kind='terminal',payload={'status':state}))
                widget._run=run;widget._work=Work('fixture',lambda *_:None)
                widget._ai_failed('failed','generic stream failure')
                events=window.ai_panel.run_controller.subscribe(run)
                assert events[-1].payload['status']==state
                assert sum(e.kind=='terminal' for e in events)==1
                widget.close()
    finally:window.force_close=True;window.close();app.processEvents()


def test_corrupt_optional_run_log_does_not_block_editor(tmp_path,monkeypatch):
    from native_app.window import create_app,MainWindow
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path/'user'))
    path=tmp_path/'user/ai/runs.sqlite3';path.parent.mkdir(parents=True);path.write_bytes(b'broken run log')
    app=create_app();window=MainWindow(recovery_prompt=False)
    try:
        assert window.doc.project.structure.layers
        assert path.read_bytes()==b'broken run log'
        assert any('runs.sqlite3' in note for note in window.ai_panel.startup_warnings)
        assert window.ai_panel.run_controller.store.path!=path
    finally:window.force_close=True;window.close();app.processEvents()
