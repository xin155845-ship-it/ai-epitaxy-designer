"""Finite native task queue, one terminal event per immutable task context."""
from collections import deque
import time
from PySide6 import QtCore
from backend.app.fingerprints import TaskContext
from backend.app.schemas import Project,now
from native_app.workers import Work

TERMINAL={'succeeded','failed','cancelled','timed_out','stale'}
class TaskManager(QtCore.QObject):
    completed=QtCore.Signal(object,str,object)
    failed=QtCore.Signal(object,str,str)
    progressed=QtCore.Signal(object,int,int)
    state_changed=QtCore.Signal(str,str)
    diagnostic_ready=QtCore.Signal(object,object)
    def __init__(self,parent=None,max_queue=8,current_context=None):
        super().__init__(parent);self.pool=QtCore.QThreadPool(self);self.pool.setMaxThreadCount(1);self.max_queue=max_queue;self.current_context=current_context
        self.queue=deque();self.jobs={};self.states={};self.active=None;self.paused=False
        from native_app.stale_archive import StaleOutputArchive
        self.archive=StaleOutputArchive()
    @property
    def pending_count(self):return sum(s not in TERMINAL for s in self.states.values())
    def _state(self,work,state):
        tid=work.context.task_id
        if self.states.get(tid) in TERMINAL:return False
        self.states[tid]=state;self.state_changed.emit(tid,state);return True
    def submit(self,kind,snapshot,options=None,*,fn=None,document_session_id='',timeout=None):
        if len(self.queue)>=self.max_queue and self.active is not None:raise ValueError('任务队列已满')
        snapshot=Project.model_validate(snapshot.model_dump())
        context=TaskContext.create(snapshot,document_session_id,options)
        if fn is None:raise ValueError('任务缺少计算函数')
        work=Work(kind,fn,snapshot.config.timeout_seconds if timeout is None else timeout);work.context=context;work.snapshot=snapshot;work.options=options;work.created_at=now();work.progress_count=(0,0);work.result=None;work.error=''
        tid=context.task_id;self.jobs[tid]=work;self._state(work,'queued')
        work.signals.finished.connect(lambda kind,value,w=work:self._success(w,value))
        work.signals.failed.connect(lambda state,error,w=work:self._failure(w,state,error))
        work.signals.progress.connect(lambda done,total,w=work:self._progress(w,done,total))
        self.queue.append(work);self._next();return tid
    def pause(self):
        self.paused=True
    def resume(self):
        self.paused=False;self._next()
    def _next(self):
        if self.paused or self.active is not None:return
        while self.queue:
            work=self.queue.popleft()
            if self.states[work.context.task_id] in TERMINAL:continue
            self.active=work;self._state(work,'running');self.pool.start(work);break
    def cancel(self,task_id):
        work=self.jobs.get(task_id)
        if work is None or self.states[task_id] in TERMINAL:return
        work.cancelled.set()
        if work is self.active:self._state(work,'cancelling')
        else:self._failure(work,'cancelled','排队任务已取消')
    def _valid(self,work):
        if self.current_context is None:return True
        p,session=self.current_context()
        return work.context.matches(p,session,require_design=True,options=work.options)
    def _progress(self,work,done,total):
        work.progress_count=(done,total)
        if self.states[work.context.task_id] not in TERMINAL and not work.cancelled.is_set() and self._valid(work):self.progressed.emit(work.context,done,total)
    def _success(self,work,value):
        if work.cancelled.is_set():return self._failure(work,'cancelled','任务已取消')
        if work.started is not None and time.monotonic()-work.started>work.timeout:return self._failure(work,'timed_out','任务达到时间上限')
        if not self._valid(work):
            saved=self.archive.try_add(work.kind,work.snapshot,value)
            return self._failure(work,'stale',work.kind+'完成，但输入已改变；'+('输出已存入只读旧快照。' if saved else '未采用旧任务输出。'))
        work.result=value
        prediction=value.get('result',value) if isinstance(value,dict) else None
        if isinstance(prediction,dict) and (prediction.get('electrostatics') or {}).get('mode')=='equilibrium_sp':
            from backend.app.results import is_predictive_result
            if not is_predictive_result(prediction):
                self.diagnostic_ready.emit(work.context,prediction)
                return self._failure(work,'failed','自洽未收敛：'+str(prediction['electrostatics'].get('reason','占据或残差检查未通过')))
        if self._state(work,'succeeded'):self.completed.emit(work.context,work.kind,value)
        self._end(work)
    def _failure(self,work,state,error):
        work.error=error
        if self._state(work,state):self.failed.emit(work.context,state,error)
        self._end(work)
    def _end(self,work):
        if self.active is work:self.active=None
        # Finished Work closures can retain large snapshots/results; keep bounded summaries.
        work.fn=None;work.result=None;work.snapshot=None
        if len(self.jobs)>64:
            for key in list(self.jobs):
                if key!=work.context.task_id and self.states[key] in TERMINAL:del self.jobs[key]
                if len(self.jobs)<=64:break
        self._next()
