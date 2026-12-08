import pytest
from backend.app.ai.events import RunEvent, RunEventStore


def event(seq,kind='text_delta',**payload):
    return RunEvent(run_id='r',task_id='t',seq=seq,kind=kind,stage='request',payload=payload)


def test_reopen_order_terminal_and_pagination(tmp_path):
    path=tmp_path/'runs.sqlite3'; store=RunEventStore(path)
    store.append(event(1,text='实时'))
    store.append(event(2,'terminal',status='completed'))
    assert [x.seq for x in RunEventStore(path).list('r',after_seq=1)] == [2]
    for item in (event(2,'terminal',status='failed'),event(3,text='too late')):
        with pytest.raises(ValueError): store.append(item)
    with pytest.raises(ValueError): RunEvent(run_id='r',task_id='t',seq=1,kind='terminal',payload={})
