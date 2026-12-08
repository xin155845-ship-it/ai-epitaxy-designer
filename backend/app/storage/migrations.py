"""Explicit non-destructive project migrations and SQLite online backup."""
from __future__ import annotations
import copy,json,sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

def normalize_project_payload(raw):
    if not isinstance(raw,dict):return raw
    value=copy.deepcopy(raw)
    version=value.get('schema_version','1.0')
    if version not in ('1.0','1.1','1.2'):raise ValueError('不支持的项目版本：'+str(version))
    if version=='1.0':
        value['schema_version']='1.1'
        config=value.setdefault('config',{})
        if isinstance(config,dict):config.setdefault('grid_scheme','legacy_uniform')
    if version in ('1.0','1.1'):
        value['schema_version']='1.2'
        value.setdefault('material_set_id','nsm-300k-1.0')
        value.setdefault('interfaces',[])
        value.setdefault('electrostatics',{})
        structure=value.get('structure',{})
        if isinstance(structure,dict):
            for layer in structure.get('layers',[]):
                if isinstance(layer,dict):
                    layer.setdefault('donors_cm3',0)
                    layer.setdefault('acceptors_cm3',0)
    return value

def migrate_project(raw: dict):
    from backend.app.schemas import Project
    return Project.model_validate(normalize_project_payload(raw))

def backup_database(path: Path, destination: Path | None=None) -> Path:
    path=Path(path)
    if not path.exists():raise FileNotFoundError(path)
    target=Path(destination) if destination else path.parent/'backups'/(path.stem+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'-'+uuid4().hex[:8]+'.sqlite3')
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():raise FileExistsError('备份目标已存在，拒绝覆盖')
    with sqlite3.connect(path) as src,sqlite3.connect(target) as dst:src.backup(dst)
    return target

def backup_before_legacy_write(path: Path):
    """One online backup for this upgrade, including pre-existing 1.1 stores.

    The original payloads and historical results remain untouched. A previous
    1.1 upgrade marker does not stand in for the separate 1.2 upgrade backup.
    """
    path=Path(path)
    if not path.exists():return
    with sqlite3.connect(path) as c:
        marker=c.execute("SELECT 1 FROM sqlite_master WHERE name='_migration_state'").fetchone()
        if marker:
            row=c.execute("SELECT value FROM _migration_state WHERE key='project-1.2-backup'").fetchone()
            if row and Path(row[0]).is_file():return
        exists=c.execute("SELECT 1 FROM sqlite_master WHERE name='projects'").fetchone()
        legacy=exists and any(json.loads(row[0]).get('schema_version','1.0') in ('1.0','1.1') for row in c.execute('SELECT content FROM projects'))
    if not legacy:return
    backup=backup_database(path)
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE IF NOT EXISTS _migration_state (key TEXT PRIMARY KEY,value TEXT)')
        c.execute('INSERT OR REPLACE INTO _migration_state VALUES (?,?)',('project-1.2-backup',str(backup.resolve())))
