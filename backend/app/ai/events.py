"""Ordered durable public events. Never store prompts, credentials or private thoughts."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from pydantic import Field, model_validator
from backend.app.performance.contracts import Contract


class RunEvent(Contract):
    run_id: str = Field(min_length=1,max_length=100)
    task_id: str = Field(min_length=1,max_length=100)
    seq: int = Field(ge=1)
    timestamp_utc: datetime = Field(default_factory=lambda:datetime.now(timezone.utc))
    monotonic_elapsed_s: float = Field(default=0,ge=0)
    kind: Literal['queued','stage_started','text_delta','tool_started','tool_progress','metric_sample','artifact_ready','usage','warning','terminal']
    stage: str = Field(default='',max_length=200)
    payload: dict = Field(default_factory=dict)

    @model_validator(mode='after')
    def bounded(self):
        if self.timestamp_utc.tzinfo is None: raise ValueError('UTC timestamp required')
        raw=json.dumps(self.payload,ensure_ascii=False,allow_nan=False)
        if len(raw.encode('utf-8'))>2_000_000: raise ValueError('Event payload limit exceeded')
        if self.kind=='terminal' and self.payload.get('status') not in {'completed','failed','cancelled','timed_out','stale'}:
            raise ValueError('Terminal status required')
        return self


class RunEventStore:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS events(run_id TEXT, seq INTEGER, terminal INTEGER, body TEXT, PRIMARY KEY(run_id,seq))')

    @contextmanager
    def _connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        try:
            with db:yield db
        finally:db.close()

    def append(self,event):
        event=RunEvent.model_validate(event)
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            last=db.execute('SELECT seq,terminal FROM events WHERE run_id=? ORDER BY seq DESC LIMIT 1',(event.run_id,)).fetchone()
            if (last and (last[1] or event.seq<=last[0])) or (not last and event.seq!=1):
                raise ValueError('Events must be ordered and cannot follow a terminal event')
            body=event.model_dump_json()
            total=db.execute('SELECT COALESCE(SUM(length(CAST(body AS BLOB))),0) FROM events').fetchone()[0]
            if total+len(body.encode('utf-8'))>10*1024*1024:
                # Rotate complete older runs as units, never silently discard an active terminal.
                old=db.execute('SELECT run_id FROM events WHERE terminal=1 AND run_id<>? ORDER BY rowid',(event.run_id,)).fetchall()
                for (run,) in old:
                    db.execute('DELETE FROM events WHERE run_id=?',(run,))
                    total=db.execute('SELECT COALESCE(SUM(length(CAST(body AS BLOB))),0) FROM events').fetchone()[0]
                    if total+len(body.encode('utf-8'))<=10*1024*1024:break
                if total+len(body.encode('utf-8'))>10*1024*1024:raise ValueError('Active run log limit exceeded')
            db.execute('INSERT INTO events VALUES (?,?,?,?)',(event.run_id,event.seq,int(event.kind=='terminal'),body))

    def recent_runs(self):
        with self._connect() as db:
            rows=db.execute('SELECT run_id,MAX(rowid) AS last FROM events GROUP BY run_id ORDER BY last DESC LIMIT 30').fetchall()
        return [r[0] for r in rows]

    def list(self,run_id,after_seq=0):
        with self._connect() as db:
            rows=db.execute('SELECT body FROM events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 10000',(run_id,after_seq)).fetchall()
        return [RunEvent.model_validate_json(row[0]) for row in rows]
