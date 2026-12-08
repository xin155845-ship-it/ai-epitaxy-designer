"""Crash recovery is separate from explicit saved versions; all replacements atomic."""
import json,os,re
from pathlib import Path
from uuid import uuid4
from backend.app.runtime import user_data_dir
from backend.app.schemas import Project,now
from backend.app.storage.migrations import migrate_project

def draft_directory():return user_data_dir()/'recovery'

def _path(session_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',session_id):raise ValueError('非法会话ID')
    return draft_directory()/(session_id+'.json')

def save_draft(session_id: str,project: Project) -> Path:
    project=Project.model_validate(project.model_dump());target=_path(session_id);target.parent.mkdir(parents=True,exist_ok=True)
    temp=target.with_suffix('.'+uuid4().hex+'.tmp')
    payload={'draft_version':'1','session_id':session_id,'saved_at':now(),'project':project.model_dump(mode='json')}
    try:
        with temp.open('w',encoding='utf-8') as f:json.dump(payload,f,ensure_ascii=False,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(temp,target)
    finally:
        if temp.exists():temp.unlink()
    return target

def list_recoverable_drafts():
    from backend.app.storage import store
    values=[]
    for path in draft_directory().glob('*.json'):
        try:
            if path.stat().st_size>16_000_000:continue
            raw=json.loads(path.read_text(encoding='utf-8'));p=migrate_project(raw['project'])
            if raw['draft_version']!='1' or not isinstance(raw['saved_at'],str):continue
            try:
                saved=store.load(p.id)
                if saved.updated_at>=raw['saved_at']:continue
            except KeyError:pass
            values.append({**raw,'project':p,'path':path})
        except (ValueError,KeyError,TypeError,OSError):continue
    return sorted(values,key=lambda r:r['saved_at'],reverse=True)

def clear_draft(session_id):
    path=_path(session_id)
    if path.exists():path.unlink()
