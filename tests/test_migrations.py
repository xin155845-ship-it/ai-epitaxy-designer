import copy,json,sqlite3
from pathlib import Path
import pytest
from backend.app.schemas import Project

def test_v1_migration_preserves_all_user_fields():
    from backend.app.storage.migrations import migrate_project
    raw=Project().model_dump(mode='json');raw['schema_version']='1.0'
    raw['structure']['layers'][1].update(locked=True,notes='测试保留')
    original=copy.deepcopy(raw);p=migrate_project(raw)
    assert p.schema_version=='1.2' and p.config.grid_scheme=='legacy_uniform'
    assert p.structure.layers[1].locked and p.structure.layers[1].notes=='测试保留'
    assert raw==original

def test_unknown_future_version_is_rejected_without_write():
    from backend.app.storage.migrations import migrate_project
    raw=Project().model_dump();raw['schema_version']='9.0';original=copy.deepcopy(raw)
    with pytest.raises(ValueError):migrate_project(raw)
    assert raw==original

def test_wal_backup_restores_consistent_database():
    from backend.app.storage.migrations import backup_database
    from backend.app.storage import store
    p=Project();store.save(p);backup=backup_database(store.DB)
    with sqlite3.connect(backup) as c:
        assert c.execute('SELECT COUNT(*) FROM versions WHERE project_id=?',(p.id,)).fetchone()[0]==1

def test_failed_migration_keeps_original_database():
    from backend.app.storage import store
    p=Project();store.save(p)
    with store.connect() as c:c.execute('UPDATE projects SET content=? WHERE id=?',(json.dumps({'schema_version':'9.0'}),p.id))
    with pytest.raises(ValueError):store.load(p.id)
    with store.connect() as c:assert json.loads(c.execute('SELECT content FROM projects WHERE id=?',(p.id,)).fetchone()[0])['schema_version']=='9.0'

def test_legacy_backup_is_not_repeated_for_each_new_save():
    from backend.app.storage import store
    import json
    from pathlib import Path
    from backend.app.storage.migrations import backup_before_legacy_write
    raw=json.loads(Path('tests/fixtures/projects/v1-single.json').read_text(encoding='utf-8'))
    with store.connect() as c:c.execute('INSERT OR REPLACE INTO projects VALUES (?,?,?,?)',(raw['id'],raw['name'],raw['updated_at'],json.dumps(raw)))
    backup_before_legacy_write(store.DB)
    count=len(list((store.DB.parent/'backups').glob('*.sqlite3')))
    backup_before_legacy_write(store.DB)
    assert len(list((store.DB.parent/'backups').glob('*.sqlite3')))==count
