import pytest
from backend.app.schemas import Project

def test_mutating_returned_result_cannot_poison_cache():
    from backend.app.cache import ResultCache
    c=ResultCache();value={'z':[1.,2.],'nested':{'x':[3]}};c.put('key',value);value['z'][0]=99
    r=c.get('key');r['nested']['x'][0]=88
    assert c.get('key')=={'z':[1.,2.],'nested':{'x':[3]}}

def test_material_version_invalidates_cache(monkeypatch):
    from backend.app.fingerprints import physics_key
    from backend.app.physics import core
    p=Project();old=physics_key(p);monkeypatch.setattr(core,'MATERIAL_VERSION','other-version')
    assert physics_key(p)!=old

def test_cache_eviction_is_bounded():
    from backend.app.cache import ResultCache
    c=ResultCache(max_entries=2,max_bytes=2048)
    for i in range(10):c.put(str(i),{'numbers':[float(i)]*20})
    assert c.entry_count<=2 and c.bytes_used<=2048 and c.get('0') is None
    c.put('huge',{'x':'a'*5000});assert c.bytes_used<=2048 and c.get('huge') is None

def test_cached_physics_rebinds_current_project_snapshot():
    from backend.app.physics.core import simulate
    p=Project();a=simulate(p);p.target.width_nm=11;p.name='renamed';b=simulate(p)
    assert b['input_snapshot']['name']=='renamed' and b['input_snapshot']['target']['width_nm']==11
    assert b['diagnostics']['cache_hit']
    assert b['input_hash']==a['input_hash']
