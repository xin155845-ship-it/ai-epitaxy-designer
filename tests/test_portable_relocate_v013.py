from hashlib import sha256
import json
import zipfile

import pytest

from backend.app.design.search import template
from backend.app.physics.core import simulate
from backend.app.storage.portable_workspace import MissingWorkspaceMembers, PortableWorkspace, read_workspace, write_workspace


def parts(path):
    with zipfile.ZipFile(path) as archive:
        return {name:archive.read(name) for name in archive.namelist()}


def pack(path,members):
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,raw in members.items():
            archive.writestr(name,raw)


@pytest.fixture
def missing(tmp_path):
    backup=tmp_path/'valid.epiwork.zip'
    original=tmp_path/'missing.zip'
    p=template()
    write_workspace(backup,PortableWorkspace(p,simulate(p)))
    members=parts(backup)
    pack(original,{'manifest.json':members['manifest.json']})
    return original,backup,members


def test_recover_exact_originals_or_an_entire_valid_backup(missing,tmp_path):
    original,backup,members=missing
    old=original.read_bytes()
    with pytest.raises(MissingWorkspaceMembers) as error:
        read_workspace(original)
    assert error.value.names==('input.json','result.json')
    choices={name:tmp_path/name for name in error.value.names}
    for name,path in choices.items():path.write_bytes(members[name])
    expected=read_workspace(backup)
    assert read_workspace(original,replacements=choices)==expected
    assert read_workspace(original,replacements={n:backup for n in choices})==expected
    assert old==original.read_bytes()
    # Reserializing even equivalent JSON does not match the original hash.
    choices['input.json'].write_bytes(members['input.json']+b' ')
    with pytest.raises(ValueError,match='校验失败.*input.json'):
        read_workspace(original,replacements=choices)


def test_recovery_uses_original_hash_and_validates_backup_and_model(missing,tmp_path):
    original,backup,members=missing
    manifest=json.loads(members['manifest.json'])
    raw=b'{"invalid":"model"}'
    manifest['members']['input.json']=sha256(raw).hexdigest()
    members['manifest.json']=json.dumps(manifest).encode()
    bad_backup=tmp_path/'bad.zip'
    pack(bad_backup,dict(members,**{'input.json':raw}))
    with pytest.raises(ValueError):
        read_workspace(original,replacements={'result.json':bad_backup,'input.json':backup})
    # Correct hashes alone cannot make an invalid project model acceptable.
    pack(original,{'manifest.json':members['manifest.json'],'result.json':members['result.json']})
    input_file=tmp_path/'input.json';input_file.write_bytes(raw)
    with pytest.raises(ValueError):read_workspace(original,replacements={'input.json':input_file})
    wrong=tmp_path/'other.json';wrong.write_bytes(raw)
    with pytest.raises(ValueError,match='同名'):
        read_workspace(original,replacements={'input.json':wrong})


def test_desktop_cancel_preserves_work_and_success_saves_independent_copy(missing,tmp_path,monkeypatch):
    from native_app import portable_workspace as ui
    from native_app.window import MainWindow,create_app
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path/'ui'))
    app=create_app();owner=MainWindow(recovery_prompt=False)
    path,backup,_=missing;old=path.read_bytes()
    try:
        source=owner.doc
        source.edit_layer(1,thickness_nm=9)
        owner.refresh()
        visits=[]
        def cancel(_,names):
            visits.append(names)
            return None
        monkeypatch.setattr(ui,'choose_replacements',cancel)
        monkeypatch.setattr(owner,'confirm_leave',lambda:pytest.fail('未完成恢复不能触碰当前文档'))
        assert owner.open_project_path(path) is None
        assert visits==[('input.json','result.json')]
        assert owner.doc is source and source.dirty and source.past and path.read_bytes()==old
        monkeypatch.setattr(ui,'choose_replacements',lambda _,names:{n:backup for n in names})
        monkeypatch.setattr(owner,'confirm_leave',lambda:True)
        owner.open_project_path(path)
        binding=owner.doc.portable_binding
        assert binding.recovered_from==path and owner.current_result()
        assert not binding.path.exists() and path.read_bytes()==old
        owner.save()
        assert read_workspace(binding.path).result==read_workspace(backup).result
        assert path.read_bytes()==old
    finally:
        owner.force_close=True;owner.close();app.processEvents()
