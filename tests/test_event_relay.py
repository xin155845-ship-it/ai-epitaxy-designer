from backend.app.ai.events import RunEvent
from backend.app.ai.relay import PublicEventRelay


def test_relay_batches_text_but_keeps_critical_terminal_and_usage():
    emitted=[];relay=PublicEventRelay(emitted.append);run='r'
    for i in range(1000):relay(RunEvent(run_id=run,task_id=run,seq=i+1,kind='text_delta',payload={'text':'字'}))
    relay(RunEvent(run_id=run,task_id=run,seq=1001,kind='usage',payload={'input_tokens':None,'output_tokens':1000}))
    relay(RunEvent(run_id=run,task_id=run,seq=1002,kind='terminal',payload={'status':'completed'}))
    assert ''.join(e.payload['text'] for e in emitted if e.kind=='text_delta')=='字'*1000
    assert sum(e.kind=='text_delta' for e in emitted)<50
    assert [e.kind for e in emitted][-2:]==['usage','terminal']
