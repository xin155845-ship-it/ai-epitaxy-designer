"""Local accepted-operation history. Reproduction replays saved operations, not model calls."""
import json
import sqlite3
from pathlib import Path
from backend.app.runtime import user_data_dir
from backend.app.schemas import Project
from backend.app.fingerprints import digest
from .proposals import compile_proposal


class AuditStore:
    def __init__(self,path=None):
        self.path=Path(path) if path else user_data_dir()/'ai'/'audit.sqlite3'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(self.path)
        try:
            with db:db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY,project_id TEXT NOT NULL,record TEXT NOT NULL)')
        finally:db.close()
    def append(self,project_id,record):
        allowed={'event','time','task','provider_id','model','base_snapshot_key','candidate_key','adopted_key','payload','input_snapshot','source_ids','input_hash'}
        clean={k:v for k,v in record.items() if k in allowed}
        encoded=json.dumps(clean,ensure_ascii=False,allow_nan=False)
        if not isinstance(project_id,str) or not project_id or len(encoded)>2_000_000:raise ValueError('历史记录无效或过大')
        db=sqlite3.connect(self.path)
        try:
            with db:db.execute('INSERT INTO events(project_id,record) VALUES (?,?)',(project_id,encoded))
        finally:db.close()
    def list(self,project_id,limit=100):
        if type(limit) is not int or not 1<=limit<=1000:raise ValueError('历史数量超出范围')
        db=sqlite3.connect(self.path)
        try:rows=db.execute('SELECT record FROM events WHERE project_id=? ORDER BY id DESC LIMIT ?',(project_id,limit)).fetchall()
        finally:db.close()
        return [json.loads(row[0]) for row in reversed(rows)]


def _physical_view(project):
    data=project.model_dump(mode='json')
    for key in ('revision','updated_at'):data.pop(key,None)
    layer_ids=[l['id'] for l in data['structure']['layers']]
    for l in data['structure']['layers']:l.pop('id')
    for interface in data['interfaces']:
        interface['left_layer_id']=layer_ids.index(interface['left_layer_id'])
        interface['right_layer_id']=layer_ids.index(interface['right_layer_id'])
    return data


def replay_history(base_project,entries):
    # Preserve the supplied snapshot bytes' numeric representation for its hash.
    # The compiler validates/normalizes it before interpreting any saved operation.
    current=base_project.model_copy(deep=True)
    for row in entries:
        if row.get('event')!='adopt':continue
        if row.get('base_snapshot_key')!=digest(current.model_dump()):raise ValueError('历史链起点或输入快照不匹配')
        expected=Project.model_validate(row['input_snapshot'])
        if row.get('adopted_key') and row['adopted_key']!=digest(expected.model_dump()):raise ValueError('历史快照已改变')
        compiled=compile_proposal(current,row['payload'],'replay')
        if not compiled.apply_allowed or _physical_view(compiled.candidate)!=_physical_view(expected):raise ValueError('历史操作与采纳后的快照不一致')
        current=expected
    return current
