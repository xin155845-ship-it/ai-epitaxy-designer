import importlib
import pytest


def api(): return importlib.import_module('backend.app.ai.knowledge')
def chunk(text='电子密度20cm⁻²',id='s1',path='source.txt',page=3):
    cls=importlib.import_module('backend.app.ai.sources').SourceChunk
    return cls(id=id,title='原始资料',source_path=path,page=page,text=text,digest='a'*64)


def test_persistent_search_with_chinese_citations_and_deletion(tmp_path):
    p=tmp_path/'kb.sqlite3';store=api().KnowledgeStore(p)
    assert store.add([chunk()],project_id='one')==1
    found=api().KnowledgeStore(p).search('密度',project_id='one')
    assert len(found)==1 and found[0].page==3 and found[0].id=='s1'
    assert not store.search('密度',project_id='two')
    assert not store.search("%' OR 1=1 --",project_id='one')
    assert store.delete('source.txt',project_id='two')==0
    assert store.delete('s1',project_id='one')==1
    assert not store.search('密度')


def test_project_memory_isolation_and_local_delete(tmp_path):
    store=api().KnowledgeStore(tmp_path/'kb.sqlite3')
    store.put_memory('p1','conditions',{'temperature':300,'unit':'K'})
    store.put_memory('p2','conditions','unknown')
    assert store.get_memory('p1')=={'conditions':{'temperature':300,'unit':'K'}}
    assert store.get_memory('p2')=={'conditions':'unknown'}
    store.delete_memory('p1','conditions')
    assert store.get_memory('p1')=={} and store.get_memory('p2')


def test_parameter_candidates_keep_provenance_and_require_review(tmp_path):
    store=api().KnowledgeStore(tmp_path/'kb.sqlite3')
    record={'name':'effective_mass','value':0.067,'unit':'m0','conditions':{'temperature':'unknown'},'source_id':'s1','verification':'unverified'}
    id=store.add_parameter_candidate(record)
    found=store.list_parameter_candidates()[0]
    assert found['id']==id and found['status']=='pending'
    assert found['source_id']=='s1' and found['value']==0.067
    store.set_parameter_review(id,'reviewed','核对原始表格')
    assert store.list_parameter_candidates()[0]['notes']=='核对原始表格'
    assert store.list_parameter_candidates()[0]['status']=='reviewed'
    with pytest.raises(ValueError):store.set_parameter_review(id,'active','')
    with pytest.raises(ValueError):store.add_parameter_candidate(dict(record,value=float('nan')))
    with pytest.raises(ValueError):store.add_parameter_candidate(dict(record,unit=''))
    unknown=store.add_parameter_candidate(dict(record,value=None,unit='unknown'))
    assert unknown


def test_bounded_queries_and_memory_payloads(tmp_path):
    store=api().KnowledgeStore(tmp_path/'kb.sqlite3')
    with pytest.raises(ValueError):store.search('x'*5000)
    with pytest.raises(ValueError):store.search('x',limit=10000)
    with pytest.raises(ValueError):store.put_memory('p','huge','x'*1_000_001)

def test_parameter_huge_numeric_value_is_clean_validation_error(tmp_path):
    store=api().KnowledgeStore(tmp_path/'kb.sqlite3')
    record={'name':'mass','value':10**1000,'unit':'m0','conditions':'unknown','source_id':'s1','verification':'unverified'}
    with pytest.raises(ValueError):store.add_parameter_candidate(record)
