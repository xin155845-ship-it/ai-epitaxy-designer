import sqlite3
import json
import os
from uuid import uuid4
from pathlib import Path
from backend.app.schemas import Project, JobRecord, now
from backend.app.runtime import resource_root, user_data_dir
from backend.app.storage.migrations import migrate_project, backup_before_legacy_write

ROOT=resource_root()
DB=Path(os.environ.get('EPITAXY_DB',str(user_data_dir()/'projects.sqlite3')))

def connect():
    DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB,timeout=15); c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT, updated TEXT, content TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS versions (project_id TEXT, version INTEGER, created TEXT, content TEXT, PRIMARY KEY(project_id, version))')
    c.execute('CREATE TABLE IF NOT EXISTS results (id TEXT PRIMARY KEY, content TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS job_records (id TEXT PRIMARY KEY, kind TEXT, created TEXT, content TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS result_links (project_id TEXT, version INTEGER, result_key TEXT, PRIMARY KEY(project_id,version))')
    c.execute('CREATE TABLE IF NOT EXISTS result_latest (lookup_key TEXT PRIMARY KEY,snapshot_key TEXT)')
    return c

def save(p:Project):
    backup_before_legacy_write(DB)
    p.updated_at=now(); content=p.model_dump_json()
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        version=c.execute('SELECT COALESCE(MAX(version),0)+1 FROM versions WHERE project_id=?',(p.id,)).fetchone()[0]
        c.execute('INSERT INTO versions VALUES (?,?,?,?)',(p.id,version,p.updated_at,content))
        c.execute('INSERT OR REPLACE INTO projects VALUES (?,?,?,?)',(p.id,p.name,p.updated_at,content))
    return p

def list_projects():
    with connect() as c: return [dict(zip(('id','name','updated_at'),row)) for row in c.execute('SELECT id,name,updated FROM projects ORDER BY updated DESC LIMIT 100')]
def load(pid,version=None):
    with connect() as c:
        r=c.execute('SELECT content FROM projects WHERE id=?',(pid,)).fetchone() if version is None else c.execute('SELECT content FROM versions WHERE project_id=? AND version=?',(pid,version)).fetchone()
    if not r: raise KeyError('项目或版本不存在')
    return migrate_project(json.loads(r[0]))
def versions(pid):
    with connect() as c: return [dict(zip(('version','created_at'),row)) for row in c.execute('SELECT version,created FROM versions WHERE project_id=? ORDER BY version DESC LIMIT 100',(pid,))]
def save_result(jid,result):
    with connect() as c: c.execute('INSERT OR REPLACE INTO results VALUES (?,?)',(jid,json.dumps(result,allow_nan=False)))
def load_result(jid):
    with connect() as c:
        pointer=c.execute('SELECT snapshot_key FROM result_latest WHERE lookup_key=?',(jid,)).fetchone()
        r=c.execute('SELECT content FROM results WHERE id=?',(pointer[0] if pointer else jid,)).fetchone()
    return json.loads(r[0]) if r else None


def save_bundle(p:Project,result_key: str | None=None,result: dict | None=None):
    backup_before_legacy_write(DB)
    # Serialize/validate before opening a transaction, without mutating the caller on failure.
    q=Project.model_validate(p.model_dump());q.updated_at=now();content=q.model_dump_json()
    result_json=json.dumps(result,allow_nan=False) if result is not None else None
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        version=c.execute('SELECT COALESCE(MAX(version),0)+1 FROM versions WHERE project_id=?',(q.id,)).fetchone()[0]
        c.execute('INSERT INTO versions VALUES (?,?,?,?)',(q.id,version,q.updated_at,content))
        c.execute('INSERT OR REPLACE INTO projects VALUES (?,?,?,?)',(q.id,q.name,q.updated_at,content))
        if result_json is not None and result_key:
            snapshot_key=result_key+'@'+uuid4().hex
            c.execute('INSERT INTO results VALUES (?,?)',(snapshot_key,result_json))
            c.execute('INSERT OR REPLACE INTO result_latest VALUES (?,?)',(result_key,snapshot_key))
            c.execute('INSERT INTO result_links VALUES (?,?,?)',(q.id,version,snapshot_key))
    p.updated_at=q.updated_at
    return version

def save_job_record(record:JobRecord):
    record=JobRecord.model_validate(record.model_dump());record.updated_at=now()
    with connect() as c:c.execute('INSERT OR REPLACE INTO job_records VALUES (?,?,?,?)',(record.id,record.kind,record.created_at,record.model_dump_json()))
    return record.id

def list_job_records(limit=100,summaries=False):
    if summaries:
        with connect() as c:
            rows=c.execute("SELECT id,kind,created,json_extract(content,'$.status'),json_extract(content,'$.completed'),json_extract(content,'$.total'),json_extract(content,'$.input_snapshot.name') FROM job_records ORDER BY created DESC LIMIT ?",(min(max(int(limit),1),1000),)).fetchall()
        return [dict(zip(('id','kind','created_at','status','completed','total','name'),r)) for r in rows]
    with connect() as c:
        rows=c.execute('SELECT content FROM job_records ORDER BY created DESC LIMIT ?',(min(max(int(limit),1),1000),)).fetchall()
    return [JobRecord.model_validate_json(r[0]) for r in rows]

def load_job_record(jid):
    with connect() as c:row=c.execute('SELECT content FROM job_records WHERE id=?',(jid,)).fetchone()
    if not row:raise KeyError('任务记录不存在')
    return JobRecord.model_validate_json(row[0])

def delete_job_records(ids):
    with connect() as c:c.executemany('DELETE FROM job_records WHERE id=?',[(str(i),) for i in ids])


def import_legacy_scan():
    path=user_data_dir()/'last-scan.json'
    if not path.exists() or path.stat().st_size>32_000_000:return
    with connect() as c:
        if c.execute('SELECT 1 FROM job_records WHERE id=?',('legacy-last-scan',)).fetchone():return
    raw=json.loads(path.read_text(encoding='utf-8'))
    points=raw.get('points',[])
    if not points or 'input_snapshot' not in raw:return
    r=JobRecord(id='legacy-last-scan',kind='扫描',status='succeeded',input_snapshot=migrate_project(raw['input_snapshot']),result=raw,options=raw.get('scan',{}),completed=len(points),total=len(points))
    save_job_record(r)


def comparison_records(limit=100):
    link_legacy_results()
    with connect() as c:
        rows=c.execute("SELECT v.project_id,v.version,v.created,json_extract(v.content,'$.name'),l.result_key FROM versions v LEFT JOIN result_links l ON v.project_id=l.project_id AND v.version=l.version ORDER BY v.created DESC LIMIT ?",(min(max(int(limit),1),1000),)).fetchall()
    return [dict(zip(('project_id','version','created_at','name','result_key'),r)) for r in rows]


def link_legacy_results():
    """Link only actual schema1.0 versions to exact saved computational snapshots."""
    with connect() as c:
        old=c.execute("SELECT v.project_id,v.version,v.content FROM versions v LEFT JOIN result_links l ON v.project_id=l.project_id AND v.version=l.version WHERE l.result_key IS NULL AND json_extract(v.content,'$.schema_version')='1.0' LIMIT 1000").fetchall()
        found={};links=[]
        for pid,version,content in old:
            if pid not in found:
                found[pid]=[]
                for key,blob in c.execute("SELECT id,content FROM results WHERE json_extract(content,'$.schema_version')='1.0' AND json_extract(content,'$.input_snapshot.id')=?",(pid,)).fetchall():
                    try:
                        r=json.loads(blob);snapshot=migrate_project(r['input_snapshot']);fields=snapshot.model_dump(include={'structure','config','target','boundary'})
                        found[pid].append((key,fields))
                    except (ValueError,KeyError):continue
            p=migrate_project(json.loads(content));fields=p.model_dump(include={'structure','config','target','boundary'})
            match=next((key for key,value in found[pid] if value==fields),None)
            if match:links.append((pid,version,match))
    if links:
        backup_before_legacy_write(DB)
        with connect() as c:c.executemany('INSERT OR IGNORE INTO result_links VALUES (?,?,?)',links)
