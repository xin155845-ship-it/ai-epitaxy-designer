import time,threading


def test_optics_worker_keeps_gui_responsive_and_discards_cancel(monkeypatch):
    from native_app.window import create_app
    from native_app.dialogs.optics import OpticsDialog
    from PySide6 import QtCore as C
    app=create_app();w=OpticsDialog();entered=threading.Event();release=threading.Event();ticks=[]
    def slow(*args,**kwargs):
        entered.set();release.wait(3);raise ValueError('test stop')
    monkeypatch.setattr('backend.app.optics.workbench.calculate_optics',slow)
    for key,value in {'length_m':.001,'phase_index':3.5,'group_index':3.6,'min_nm':900,'max_nm':1000}.items():w.fields[key].setText(str(value))
    w.source.setText('explicit test assumption')
    timer=C.QTimer();timer.setInterval(5);timer.timeout.connect(lambda:ticks.append(1));timer.start()
    try:
        w.calculate();assert entered.wait(1)
        end=time.monotonic()+1
        while len(ticks)<3 and time.monotonic()<end:app.processEvents();time.sleep(.005)
        assert ticks and w._work
        w.cancel();release.set();w._pool.waitForDone(4000);app.processEvents()
        assert not w._figures
    finally:release.set();timer.stop();w.close();app.processEvents()
