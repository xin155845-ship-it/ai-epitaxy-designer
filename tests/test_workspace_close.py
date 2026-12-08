"""Main-window close must preserve pages and cancel the intended worker."""
import threading
import time

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from native_app.window import MainWindow, create_app
from backend.app.ai.complete import fallback_generation


def test_running_generic_page_survives_cancelled_main_close(monkeypatch):
    app = create_app()
    window = MainWindow(recovery_prompt=False)
    window.show()
    release, entered = threading.Event(), threading.Event()
    page = window.show_exploration(fallback_generation('InAs/GaSb', 'review').exploration)
    page.layer_table.item(0, 1).setText('7')

    def slow(*args, **kwargs):
        entered.set()
        release.wait(5)
        raise ValueError('review worker ended')

    monkeypatch.setattr('native_app.dialogs.exploration.run_exploration', slow)
    monkeypatch.setattr(window, 'confirm_leave', lambda: False)
    try:
        page.start()
        assert entered.wait(3)
        window.close()
        assert page.work.cancelled.is_set()
        release.set()
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert window.isVisible()
        assert window.project_tabs.indexOf(page) == 1
        assert not getattr(page, '_plots_closed', False)
        assert page._dirty and page.read_value().layers[0].thickness_nm == 7
    finally:
        release.set()
        page._pool.waitForDone(5000)
        window.force_close = True
        window.close()
        app.processEvents()


def test_main_close_cancel_targets_normal_job_when_generic_tab_is_active(monkeypatch):
    app = create_app()
    window = MainWindow(recovery_prompt=False)
    window.show()
    release, entered = threading.Event(), threading.Event()

    def slow(*args, **kwargs):
        entered.set()
        release.wait(5)
        raise ValueError('review worker ended')

    monkeypatch.setattr('native_app.window.simulate', slow)
    monkeypatch.setattr(W.QMessageBox, 'exec', lambda self: 0)
    monkeypatch.setattr(W.QMessageBox, 'clickedButton', lambda self: next(b for b in self.buttons() if b.text() == '取消任务并关闭'))
    monkeypatch.setattr(window, 'confirm_leave', lambda: False)
    try:
        window.calculate()
        assert entered.wait(3)
        window.show_exploration(fallback_generation('InAs/GaSb', 'review').exploration)
        window.close()
        assert window.close_after_task
        assert window.job.cancelled.is_set()
    finally:
        if window.job:
            window.job.cancelled.set()
        release.set()
        window.pool.waitForDone(5000)
        app.processEvents()
        window.force_close = True
        window.close()
        app.processEvents()


def test_escape_keeps_current_embedded_workspace_visible():
    app = create_app()
    window = MainWindow(recovery_prompt=False)
    window.show()
    page = window.show_exploration(fallback_generation('InAs/GaSb', 'review').exploration)
    try:
        app.processEvents()
        assert page.isVisible()
        W.QApplication.sendEvent(page, G.QKeyEvent(C.QEvent.Type.KeyPress, C.Qt.Key.Key_Escape, C.Qt.KeyboardModifier.NoModifier))
        app.processEvents()
        assert window.project_tabs.currentWidget() is page
        assert page.isVisible() and page.layer_table.isVisible() and page.plot.isVisible()
    finally:
        window.force_close = True
        window.close()
        app.processEvents()
