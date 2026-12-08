"""Coalesce text in the worker before crossing the Qt queued-signal boundary."""
import time


class PublicEventRelay:
    def __init__(self,emit):self.emit=emit;self.pending=[];self.last_event=None;self.last_flush=0
    def flush(self):
        if self.pending:
            event=self.last_event.model_copy(update={'payload':{'text':''.join(self.pending)}})
            self.pending=[];self.emit(event);self.last_flush=time.monotonic()
    def __call__(self,event):
        if event.kind=='text_delta':
            self.pending.append(event.payload['text']);self.last_event=event
            if time.monotonic()-self.last_flush>=1/30:self.flush()
        else:self.flush();self.emit(event)
