from PySide6.QtCore import QObject, Signal, QRunnable
import threading,time
from backend.app.design.search import Cancelled

class Signals(QObject):
    finished=Signal(str,object)
    failed=Signal(str,str)
    progress=Signal(int,int)
    event=Signal(object)

class Work(QRunnable):
    def __init__(self,kind,fn,timeout=120):
        super().__init__();self.kind=kind;self.fn=fn;self.signals=Signals();self.cancelled=threading.Event();self.timeout=timeout;self.started=None
    def run(self):
        self.started=time.monotonic()
        def cancel():
            if self.cancelled.is_set():return True
            if time.monotonic()-self.started>self.timeout:raise TimeoutError('任务达到时间上限')
            return False
        try:
            if cancel():raise Cancelled()
            value=self.fn(self.signals.progress.emit,cancel)
            if cancel():raise Cancelled()
            self.signals.finished.emit(self.kind,value)
        except Cancelled:self.signals.failed.emit('cancelled','任务已取消')
        except TimeoutError:self.signals.failed.emit('timed_out','任务达到时间上限')
        except Exception as error:self.signals.failed.emit('failed',str(error))
