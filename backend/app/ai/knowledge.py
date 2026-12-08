"""Local SQLite sources, project memory and quarantined parameter candidates.

Search returns SourceChunk instances with original citation identity. Candidates never
write to the material provider, even after human review. No outbound connections.
"""
from __future__ import annotations
from contextlib import contextmanager
import json
import math
from pathlib import Path
import re
import sqlite3
from uuid import uuid4
from backend.app.runtime import user_data_dir
from .sources import SourceChunk


def _json(value,limit=1_000_000):
    try:raw=json.dumps(value,ensure_ascii=False,allow_nan=False)
    except (ValueError,TypeError,RecursionError) as exc:raise ValueError('Value must be finite JSON data') from exc
    if len(raw)>limit:raise ValueError('Stored payload exceeds limit')
    return raw


def _label(value,allow_empty=False):
    if not isinstance(value,str) or len(value)>4096 or (not allow_empty and not value.strip()):raise ValueError('Invalid identifier')
    return value


class KnowledgeStore:
    def __init__(self,path=None):
        self.path=Path(path) if path is not None else user_data_dir()/'ai'/'knowledge.sqlite3'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS sources (
                    id TEXT NOT NULL, project_id TEXT NOT NULL, title TEXT NOT NULL,
                    source_path TEXT NOT NULL, page INTEGER, text TEXT NOT NULL,
                    digest TEXT NOT NULL, kind TEXT NOT NULL, metadata TEXT NOT NULL,
                    PRIMARY KEY(id,project_id));
                CREATE TABLE IF NOT EXISTS memory (
                    project_id TEXT NOT NULL,key TEXT NOT NULL,value TEXT NOT NULL,
                    PRIMARY KEY(project_id,key));
                CREATE TABLE IF NOT EXISTS parameters (
                    id TEXT PRIMARY KEY,record TEXT NOT NULL,status TEXT NOT NULL,notes TEXT NOT NULL);
            ''')

    @contextmanager
    def _connect(self):
        db=sqlite3.connect(self.path,timeout=5)
        db.row_factory=sqlite3.Row
        try:
            with db:yield db
        finally:db.close()

    def add(self,chunks,project_id=None):
        scope=_label(project_id) if project_id is not None else ''
        rows=[];total=0
        for c in chunks:
            if len(rows)>=1000:raise ValueError('Too many source chunks')
            if not isinstance(c,SourceChunk):raise ValueError('Expected SourceChunk')
            for value in (c.id,c.title,c.source_path,c.digest,c.kind):_label(value)
            if c.page is not None and (type(c.page) is not int or c.page<1):raise ValueError('Invalid source page')
            if not isinstance(c.text,str) or len(c.text)>16000:raise ValueError('Source chunk text exceeds limit')
            total+=len(c.text)
            if total>2_000_000:raise ValueError('Source text exceeds limit')
            rows.append((c.id,scope,c.title,c.source_path,c.page,c.text,c.digest,c.kind,_json(c.metadata,64000)))
        with self._connect() as db:db.executemany('INSERT OR REPLACE INTO sources VALUES (?,?,?,?,?,?,?,?,?)',rows)
        return len(rows)

    def search(self,query,project_id=None,limit=8):
        """Bounded literal lexical search supporting Chinese substrings.

        None searches all local sources; an explicit project searches only that
        project. Global sources are intentionally not silently shared with projects.
        SQL parameters and escaped LIKE metacharacters treat queries as text.
        """
        if not isinstance(query,str) or len(query)>4096:raise ValueError('Search query exceeds limit')
        if type(limit) is not int or not 1<=limit<=100:raise ValueError('Search limit must be 1..100')
        terms=list(dict.fromkeys(re.findall(r'[^\W_]+',query,flags=re.UNICODE)))[:12]
        if not terms:return []
        escape=lambda t:t.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        where=' OR '.join("(text LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\')" for _ in terms)
        params=[]
        for term in terms:params.extend(['%'+escape(term)+'%']*2)
        where='('+where+')'
        if project_id is not None:where+=' AND project_id=?';params.append(_label(project_id))
        with self._connect() as db:
            rows=db.execute('SELECT * FROM sources WHERE '+where+' ORDER BY id,project_id LIMIT 1000',params).fetchall()
        ranked=sorted(rows,key=lambda r:(-sum(r['text'].lower().count(t.lower())+2*r['title'].lower().count(t.lower()) for t in terms),r['id']))
        return [SourceChunk(r['id'],r['title'],r['source_path'],r['page'],r['text'],r['digest'],r['kind'],dict(json.loads(r['metadata']),project_id=r['project_id'] or None)) for r in ranked[:limit]]

    def delete(self,source_id_or_path,project_id=None):
        """Delete by exact chunk id or stored absolute source path; return rows removed."""
        _label(source_id_or_path)
        sql='DELETE FROM sources WHERE (id=? OR source_path=?)';args=[source_id_or_path]*2
        if project_id is not None:sql+=' AND project_id=?';args.append(_label(project_id))
        with self._connect() as db:return db.execute(sql,args).rowcount

    def put_memory(self,project_id,key,value):
        args=(_label(project_id),_label(key),_json(value))
        with self._connect() as db:db.execute('INSERT OR REPLACE INTO memory VALUES (?,?,?)',args)

    def get_memory(self,project_id):
        with self._connect() as db:rows=db.execute('SELECT key,value FROM memory WHERE project_id=? ORDER BY key',(_label(project_id),)).fetchall()
        return {r['key']:json.loads(r['value']) for r in rows}

    def delete_memory(self,project_id,key=None):
        args=[_label(project_id)];sql='DELETE FROM memory WHERE project_id=?'
        if key is not None:sql+=' AND key=?';args.append(_label(key))
        with self._connect() as db:return db.execute(sql,args).rowcount

    def add_parameter_candidate(self,record):
        """Quarantine finite numeric or explicit unknown values with provenance.

        Required: name, value (number or None), unit (unknown permitted), conditions
        (dict or explicit text), source_id and verification. Review does not activate
        or change the scientific material provider.
        """
        if not isinstance(record,dict):raise ValueError('Candidate must be an object')
        for key in ('name','unit','source_id','verification'):_label(record.get(key))
        if 'value' not in record or 'conditions' not in record:raise ValueError('Candidate needs value and conditions')
        value=record['value']
        try: valid=value is None or (type(value) in (int,float) and math.isfinite(value))
        except OverflowError: valid=False
        if not valid:raise ValueError('Candidate value must be finite or unknown (None)')
        if not isinstance(record['conditions'],(dict,str)) or record['conditions'] in ('',{}):raise ValueError('Specify conditions or explicit unknown')
        raw=_json(record,64000);id=str(uuid4())
        with self._connect() as db:db.execute('INSERT INTO parameters VALUES (?,?,?,?)',(id,raw,'pending',''))
        return id

    def list_parameter_candidates(self):
        with self._connect() as db:rows=db.execute('SELECT * FROM parameters ORDER BY rowid DESC LIMIT 1000').fetchall()
        return [dict(json.loads(r['record']),id=r['id'],status=r['status'],notes=r['notes']) for r in rows]

    def set_parameter_review(self,id,status,notes=''):
        if status not in ('pending','reviewed','rejected'):raise ValueError('Invalid candidate review status')
        _label(id);_label(notes,allow_empty=True)
        with self._connect() as db:
            if not db.execute('UPDATE parameters SET status=?,notes=? WHERE id=?',(status,notes,id)).rowcount:raise ValueError('Unknown parameter candidate')
