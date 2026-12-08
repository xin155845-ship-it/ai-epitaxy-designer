"""GUI-thread observation of existing workers; this does not create a numerical queue."""
import time
from uuid import uuid4
from PySide6 import QtCore as C
from backend.app.ai.events import RunEvent


class RunController(C.QObject):
    changed=C.Signal(str)
    def __init__(self,store,parent=None):
        super().__init__(parent);self.store=store;self.runs={};self.latest=next(iter(store.recent_runs()),None)

    def begin(self,title,*,cancel=None,context=None,model='',provider_id=''):
        run=uuid4().hex;self.latest=run
        self.runs[run]={'seq':0,'terminal':False,'cancel':cancel,'start':time.monotonic(),'context':context,'wire_status':None}
        self._append(run,'queued',{'title':title,'model':model,'provider_id':provider_id})
        return run

    def _append(self,run,kind,payload,stage=''):
        row=self.runs[run]
        if row['terminal']:return
        row['seq']+=1
        event=RunEvent(run_id=run,task_id=run,seq=row['seq'],kind=kind,stage=stage,payload=payload,monotonic_elapsed_s=time.monotonic()-row['start'])
        self.store.append(event)
        if kind=='terminal':row['terminal']=True;row['cancel']=None
        self.changed.emit(run)

    def receive(self,run,event):
        if run not in self.runs or self.runs[run]['terminal']:return
        if event.kind=='terminal':
            # Wire completion precedes local schema/compiler/freshness checks.
            self.runs[run]['wire_status']=event.payload['status']
            detail={k:event.payload[k] for k in ('error_code','http_status','message') if k in event.payload}
            self.runs[run]['wire_error']=detail
            self._append(run,'stage_started',{'message':'服务返回结束，正在本地校验' if event.payload['status']=='completed' else detail.get('message','服务请求未完成'),**{k:v for k,v in detail.items() if k!='message'}},'validation')
        elif event.kind!='queued':self._append(run,event.kind,event.payload,event.stage)

    def finish(self,run,status,**payload):
        if run in self.runs:self._append(run,'terminal',dict(payload,status=status),'finished')

    def cancel(self,run):
        row=self.runs.get(run)
        if row and not row['terminal'] and row['cancel']:
            row['cancel']();self._append(run,'warning',{'message':'已请求取消，等待执行器安全停止'})

    def subscribe(self,run,after_seq=0):return self.store.list(run,after_seq)
