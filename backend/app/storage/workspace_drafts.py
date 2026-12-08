"""Crash copies of native documents. Never writes over their original files."""
import json,os,tempfile
from pathlib import Path
from backend.app.runtime import user_data_dir


def atomic_text(path,text):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            stream.write(text);stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def directory():return user_data_dir()/'workspace-recovery'


def save_exploration(identity,value,original=None):
    import re
    if not re.fullmatch('[a-f0-9]{32}',identity):raise ValueError('Invalid workspace identity')
    from backend.app.schemas import now
    path=directory()/(identity+'.exploration.json')
    atomic_text(path,json.dumps({'kind':'exploration','saved_at':now(),'original':str(original or ''),'input':value.model_dump(mode='json')},ensure_ascii=False,allow_nan=False))
    return path


def list_explorations():
    from backend.app.physics.exploration import ExplorationInput
    drafts=[]
    for path in directory().glob('*.exploration.json'):
        try:
            if path.stat().st_size>32_000_000:continue
            raw=json.loads(path.read_text(encoding='utf-8'));value=ExplorationInput.model_validate(raw['input'])
            drafts.append(dict(path=path,value=value,saved_at=raw['saved_at'],original=raw.get('original','')))
        except (ValueError,KeyError,OSError):continue
    return sorted(drafts,key=lambda x:x['saved_at'],reverse=True)
