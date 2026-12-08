import time,threading
import pytest
from PySide6 import QtCore
from native_app.window import create_app
from backend.app.schemas import Project

def manager(**kw):
    from native_app.task_manager import TaskManager
    app=create_app();return app,TaskManager(**kw)

def wait_all(app,m,seconds=4):
    end=time.monotonic()+seconds
    while m.pending_count and time.monotonic()<end:app.processEvents();time.sleep(.005)
    app.processEvents();assert m.pending_count==0

def test_cancel_cannot_become_success():
    app,m=manager();events=[];m.completed.connect(lambda *x:events.append(x))
    started=threading.Event()
    def work(progress,cancel):
        started.set()
        while not cancel():time.sleep(.002)
        return 'must not succeed'
    tid=m.submit('test',Project(),fn=work);assert started.wait(2);m.cancel(tid);wait_all(app,m)
    assert m.states[tid]=='cancelled' and not events

def test_timeout_has_distinct_state():
    app,m=manager()
    tid=m.submit('test',Project(),fn=lambda *_:time.sleep(.04),timeout=.01)
    wait_all(app,m);assert m.states[tid]=='timed_out'

def test_queue_is_bounded():
    app,m=manager(max_queue=1);gate=threading.Event()
    a=m.submit('one',Project(),fn=lambda *_:gate.wait(2));b=m.submit('two',Project(),fn=lambda *_:None)
    with pytest.raises(ValueError,match='队列'):m.submit('three',Project(),fn=lambda *_:None)
    m.cancel(b);gate.set();wait_all(app,m);assert m.states[b]=='cancelled'

def test_stale_completion_does_not_hide_new_task_progress():
    p=Project();session=['one'];app,m=manager(current_context=lambda:(p,session[0]))
    gate=threading.Event();events=[];m.completed.connect(lambda *x:events.append(x))
    tid=m.submit('test',p,fn=lambda *_:gate.wait(2),document_session_id='one')
    session[0]='two';gate.set();wait_all(app,m)
    assert m.states[tid]=='stale' and not events

def test_ui_remains_responsive_during_worker():
    app,m=manager();ticks=[];gate=threading.Event();started=threading.Event()
    timer=QtCore.QTimer();timer.setInterval(5);timer.timeout.connect(lambda:ticks.append(1));timer.start()
    def work(*_):
        started.set();gate.wait(5)
    m.submit('test',Project(),fn=work)
    try:
        assert started.wait(2)
        end=time.monotonic()+3
        while len(ticks)<4 and time.monotonic()<end:app.processEvents();time.sleep(.005)
        assert len(ticks)>=4 and m.pending_count==1
    finally:
        gate.set();wait_all(app,m);timer.stop()
