"""Bounded, read-only output records. No callback can adopt an archived result."""
import json,re
from pathlib import Path
from uuid import uuid4
from backend.app.runtime import user_data_dir
from backend.app.storage.workspace_drafts import atomic_text


def scrub(value):
    if hasattr(value,'model_dump'):value=value.model_dump(mode='json')
    if isinstance(value,dict):
        return {str(k):scrub(v) for k,v in value.items() if not re.search(r'key|secret|token|authorization|password|credential|image_data',str(k),re.I)}
    if isinstance(value,(list,tuple)):return [scrub(v) for v in value]
    if isinstance(value,str):
        value=re.sub(r'(?i)Bearer\s+\S+','[redacted]',value)
        return re.sub(r'\bsk-[A-Za-z0-9_-]{8,}','[redacted]',value)
    if value is None or isinstance(value,(bool,int,float)):return value
    return '[unsupported metadata omitted]'


class StaleOutputArchive:
    def __init__(self,path=None,limit=12):self.path=Path(path or user_data_dir()/'stale-outputs');self.limit=limit

    def add(self,title,snapshot,output):
        from backend.app.schemas import now
        key=uuid4().hex
        raw={'id':key,'title':str(title)[:300],'created_at':now(),'read_only':True,'classification':'旧输入快照，不可采用到当前项目','input':scrub(snapshot),'output':scrub(output)}
        text=json.dumps(raw,ensure_ascii=False,allow_nan=False)
        if len(text.encode('utf-8'))>4_000_000:return None
        atomic_text(self.path/(key+'.json'),text)
        for entry in self.recent()[self.limit:]:self._file(entry['id']).unlink(missing_ok=True)
        return key

    def _file(self,key):
        if not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('Invalid archive identity')
        return self.path/(key+'.json')

    def read(self,key):
        path=self._file(key)
        if path.stat().st_size>4_000_000:raise ValueError('Archive record exceeds size limit')
        return json.loads(path.read_text(encoding='utf-8'))

    def recent(self):
        rows=[]
        for path in self.path.glob('*.json'):
            try:
                row=self.read(path.stem);rows.append({k:row[k] for k in ('id','title','created_at')})
            except (ValueError,KeyError,OSError):continue
        return sorted(rows,key=lambda r:r['created_at'],reverse=True)

    def try_add(self,title,snapshot,output):
        try:return self.add(title,snapshot,output)
        except (ValueError,OSError,TypeError):return None
