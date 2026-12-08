"""Keep cyclic Qt/Python object finalization on the GUI thread."""
import gc
from PySide6 import QtCore
from pyqtgraph.util.garbage_collector import GarbageCollector


class GuiGarbageCollector(QtCore.QObject):
    def __init__(self, app):
        super().__init__(app)
        self._previously_enabled = gc.isenabled()
        self._collector = GarbageCollector(interval=1.0)
        self._collector.timer.setParent(self)
        self._collector.timer.timeout.connect(self._periodic_full_collection)
        self._ticks = 0
        app.aboutToQuit.connect(self.stop)

    def start(self):
        gc.disable()
        self._collector.timer.start(1000)

    def _periodic_full_collection(self):
        # pyqtgraph checks normal generation thresholds each second. Bound full
        # collection too, including Python versions with different GC policies.
        self._ticks += 1
        if self._ticks >= 30:
            self._ticks = 0
            gc.collect()

    @QtCore.Slot()
    def stop(self):
        self._collector.timer.stop()
        gc.collect()
        if self._previously_enabled:
            gc.enable()


def ensure_gui_garbage_collector(app):
    collector = getattr(app, '_epitaxy_gui_gc', None)
    if collector is None:
        collector = GuiGarbageCollector(app)
        app._epitaxy_gui_gc = collector
    elif not collector._collector.timer.isActive():
        collector.start()
    return collector
