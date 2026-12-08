"""Accepted window shutdown must dispose graphics scenes before cyclic GC."""
from PySide6 import QtCore, QtWidgets
import pytest
import pyqtgraph as pg
from native_app.window import MainWindow, create_app


def make_dialog(kind, window):
    if kind == 'compare':
        from native_app.dialogs.compare import CompareDialog
        return CompareDialog(window)
    if kind == 'research':
        from native_app.dialogs.ai_research import AIResearchDialog
        return AIResearchDialog(window)
    from native_app.dialogs.ai_band import AIBandDialog
    from backend.app.ai.providers import AIClient
    from backend.app.ai.settings import ProviderConfig
    return AIBandDialog(window, AIClient(), ProviderConfig(name='local fixture', model='fixture', base_url='https://example.invalid/v1'))


@pytest.mark.parametrize('force', [False, True])
def test_accepted_close_disposes_only_owned_graphics_scenes(force):
    app = create_app()
    window = MainWindow(recovery_prompt=False)
    other = pg.PlotWidget()
    other.plot([0, 1], [1, 2])
    plots = window.findChildren(pg.PlotWidget)
    assert len(plots) == 6
    window.show()
    other.show()
    app.processEvents()
    try:
        window.force_close = force
        assert window.close()
        # Parent QWidget.close() merely hides children. PlotWidget.close() is
        # required to dismantle its axes/scene safely before Python cyclic GC.
        assert all(plot.plotItem is None for plot in plots)
        assert other.plotItem is not None and other.isVisible()
        other.plot([0, 1], [2, 3])
        assert window.close()  # repeated final shutdown is harmless
    finally:
        window.force_close = True
        window.close()
        other.close()
        other.deleteLater()
        window.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.mark.parametrize('kind', ['compare', 'research', 'band'])
@pytest.mark.parametrize('code', [QtWidgets.QDialog.DialogCode.Accepted, QtWidgets.QDialog.DialogCode.Rejected])
def test_final_dialog_done_disposes_owned_plot(kind, code):
    from native_app.model import Document
    from backend.app.schemas import Project
    from shiboken6 import isValid
    app = create_app()
    window = QtWidgets.QWidget()
    window.doc = Document(Project())
    dialog = make_dialog(kind, window)
    plot = dialog.plot
    dialog.done(code)
    assert plot.plotItem is None
    dialog.done(code)
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert not isValid(plot)
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.mark.parametrize('kind', ['research', 'band'])
def test_worker_drains_before_dialog_disposes_graphics(kind):
    import threading
    from native_app.model import Document
    from backend.app.schemas import Project
    app = create_app()
    window = QtWidgets.QWidget()
    window.doc = Document(Project())
    dialog = make_dialog(kind, window)
    release = threading.Event()
    entered = threading.Event()
    def running(progress, cancel):
        entered.set()
        release.wait(3)
        return {}
    tid = dialog.manager.submit('cleanup guard', window.doc.project, fn=running,
                                document_session_id=window.doc.session_id)
    dialog._task_id = tid
    assert entered.wait(2)
    alive_while_running = []
    def release_worker():
        alive_while_running.append(dialog.plot.plotItem is not None)
        release.set()
    QtCore.QTimer.singleShot(10, release_worker)
    try:
        dialog.reject()
        assert alive_while_running == [True]
        assert dialog.manager.pending_count == 0
        assert dialog.manager.states[tid] == 'cancelled'
        assert dialog.plot.plotItem is None
    finally:
        release.set()
        dialog.manager.pool.waitForDone(4000)
        window.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_rejected_close_keeps_owned_graphics_operational(monkeypatch):
    app = create_app()
    window = MainWindow(recovery_prompt=False)
    monkeypatch.setattr(window, 'confirm_leave', lambda: False)
    window.show()
    app.processEvents()
    plots = window.findChildren(pg.PlotWidget)
    try:
        assert not window.close()
        assert all(plot.plotItem is not None for plot in plots)
        window.plot.plot([0, 1], [1, 2])
        assert window.isVisible()
    finally:
        window.force_close = True
        window.close()
        window.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_late_task_callbacks_do_not_draw_after_final_close(monkeypatch):
    from types import SimpleNamespace
    app = create_app()
    window = MainWindow(recovery_prompt=False)
    window.force_close = True
    window.close()
    context = SimpleNamespace(task_id='late completion')
    window.job = SimpleNamespace(context=context)
    def unexpected_draw(*args):
        raise AssertionError('Closed graphics must not receive late task output')
    monkeypatch.setattr(window, 'finished', unexpected_draw)
    monkeypatch.setattr(window, 'show_device_results', unexpected_draw)
    window.task_finished(context, 'late result', {})
    window.task_diagnostic(context, {})
    assert window.job is None
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
