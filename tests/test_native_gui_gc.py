"""Numerical worker allocations must not collect cyclic GUI objects."""
import gc
import threading
import weakref
from PySide6 import QtCore
from native_app.window import create_app
from native_app.gui_gc import ensure_gui_garbage_collector


def test_cycles_are_collected_by_gui_timer_and_gc_state_restores():
    app = create_app()
    collector = ensure_gui_garbage_collector(app)
    assert ensure_gui_garbage_collector(app) is collector
    assert collector._collector.timer.isActive()
    assert not gc.isenabled()
    gui_thread = threading.get_ident()
    finalized = []
    class Cycle:
        pass
    obj = Cycle()
    obj.self = obj
    ref = weakref.ref(obj, lambda _: finalized.append(threading.get_ident()))
    del obj
    def allocate():
        for _ in range(10000):
            cycle = []
            cycle.append(cycle)
    worker = threading.Thread(target=allocate)
    worker.start()
    worker.join()
    assert ref() is not None and finalized == []
    # Exercise the actual timeout slot without waiting thirty seconds.
    collector._ticks = 29
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(0, collector._periodic_full_collection)
    QtCore.QTimer.singleShot(1, loop.quit)
    loop.exec()
    assert ref() is None and finalized == [gui_thread]
    collector.stop()
    assert gc.isenabled() == collector._previously_enabled
    assert not collector._collector.timer.isActive()
    assert ensure_gui_garbage_collector(app) is collector
    assert collector._collector.timer.isActive() and not gc.isenabled()
