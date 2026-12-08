import os,json,sqlite3
from pathlib import Path
import pytest
from backend.app.schemas import Project

def test_interrupted_draft_write_keeps_last_valid_copy(monkeypatch):
    from backend.app.storage import recovery
    from backend.app.storage import store
    monkeypatch.setattr(recovery,'draft_directory',lambda:store.DB.parent/'drafts')
    p=Project();path=recovery.save_draft('session',p);old=path.read_bytes();p.name='new'
    def fail(*a):raise OSError('simulated power loss before replacement')
    monkeypatch.setattr(os,'replace',fail)
    with pytest.raises(OSError):recovery.save_draft('session',p)
    assert path.read_bytes()==old

def test_recovery_never_silently_overwrites_saved_project(monkeypatch):
    from backend.app.storage import recovery,store
    monkeypatch.setattr(recovery,'draft_directory',lambda:store.DB.parent/'drafts-recovery')
    p=Project();store.save(p);p.name='unsaved edit';recovery.save_draft('recover',p)
    drafts=recovery.list_recoverable_drafts()
    assert drafts and store.load(p.id).name!='unsaved edit'

def test_corrupt_draft_is_not_a_normal_project(monkeypatch):
    from backend.app.storage import recovery,store
    folder=store.DB.parent/'bad-drafts';folder.mkdir(exist_ok=True);(folder/'bad.json').write_text('{broken')
    monkeypatch.setattr(recovery,'draft_directory',lambda:folder)
    assert not recovery.list_recoverable_drafts()

def test_project_and_result_save_is_atomic():
    from backend.app.storage import store
    p=Project()
    with store.connect() as c:c.execute("CREATE TRIGGER fail_result BEFORE INSERT ON results BEGIN SELECT RAISE(ABORT,'test result failure'); END")
    try:
        with pytest.raises(sqlite3.DatabaseError):store.save_bundle(p,'atomic-key',{'ok':True})
        with store.connect() as c:assert c.execute('SELECT COUNT(*) FROM projects WHERE id=?',(p.id,)).fetchone()[0]==0
    finally:
        with store.connect() as c:c.execute('DROP TRIGGER fail_result')

def test_saved_version_result_snapshots_are_immutable():
    from backend.app.storage import store
    from backend.app.schemas import Project
    from backend.app.physics.core import simulate
    import uuid
    p=Project(name='version one');key=uuid.uuid4().hex;a=simulate(p);v1=store.save_bundle(p,key,a)
    with store.connect() as c:one=c.execute('SELECT result_key FROM result_links WHERE project_id=? AND version=?',(p.id,v1)).fetchone()[0]
    p.name='version two';b=simulate(p);v2=store.save_bundle(p,key,b)
    with store.connect() as c:two=c.execute('SELECT result_key FROM result_links WHERE project_id=? AND version=?',(p.id,v2)).fetchone()[0]
    assert one!=two
    assert store.load_result(one)['input_snapshot']['name']=='version one'
    assert store.load_result(two)['input_snapshot']['name']=='version two'
    assert store.load_result(key)['input_snapshot']['name']=='version two'
