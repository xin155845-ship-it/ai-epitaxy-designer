import time
from native_app.window import create_app
from native_app.task_manager import TaskManager
from backend.app.design.search import template


def test_nonconverged_task_emits_diagnostic_and_failed_not_success():
    app=create_app();manager=TaskManager();failed=[];done=[];diagnostics=[]
    manager.failed.connect(lambda *args:failed.append(args));manager.completed.connect(lambda *args:done.append(args))
    manager.diagnostic_ready.connect(lambda context,value:diagnostics.append(value))
    result={'electrostatics':{'mode':'equilibrium_sp','converged':False,'reason':'iteration limit'},'diagnostics':{'self_consistency':{'converged':False}}}
    tid=manager.submit('计算',template(),fn=lambda *_:result)
    until=time.monotonic()+5
    while manager.pending_count and time.monotonic()<until:app.processEvents();time.sleep(.01)
    assert manager.states[tid]=='failed' and len(failed)==1 and not done
    assert diagnostics==[result]
    manager.pool.waitForDone(5000)
