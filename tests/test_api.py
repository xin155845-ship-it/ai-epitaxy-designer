import time
import pytest
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.schemas import Project

@pytest.fixture
def client():
    with TestClient(app,base_url='http://127.0.0.1:8765') as c: yield c

def wait(c,jid):
    for _ in range(300):
        r=c.get('/api/jobs/'+jid).json()
        if r['status'] in ('succeeded','failed','cancelled'): return r
        time.sleep(.01)
    raise AssertionError('任务超时')

def test_manual_workflow_save_reopen_export(client):
    p=Project().model_dump()
    saved=client.post('/api/projects',json=p)
    assert saved.status_code==200
    assert client.get('/api/projects/'+p['id']).json()['structure']==p['structure']
    jid=client.post('/api/jobs',json={'kind':'simulate','project':p}).json()['id']
    j=wait(client,jid)
    assert j['status']=='succeeded',j
    assert len(j['result']['electrons'])>0
    assert client.get('/api/jobs/'+jid+'/export').status_code==200
    assert 'input_hash' in j['result']

def test_invalid_import_and_origin(client):
    p=Project().model_dump(); p['api_key']='secret'
    assert client.post('/api/projects',json=p).status_code==422
    p.pop('api_key'); p['schema_version']='0.2'
    assert client.post('/api/projects',json=p).status_code==422
    assert client.post('/api/projects',json=Project().model_dump(),headers={'Origin':'https://evil.example'}).status_code==403

def test_model_failure_search_and_scan(client):
    p=Project().model_dump(); p['boundary']['bias_v']=2
    j=wait(client,client.post('/api/jobs',json={'kind':'simulate','project':p}).json()['id'])
    assert j['status']=='failed' and '偏压' in j['error']
    p=Project().model_dump()
    j=wait(client,client.post('/api/jobs',json={'kind':'search','project':p,'search':{'samples':2}}).json()['id'])
    assert j['status']=='succeeded' and len(j['result']['candidates'])>0
    assert j['completed']==j['total']
    scan={'start':6,'stop':10,'points':3,'layer_id':p['structure']['layers'][1]['id']}
    j=wait(client,client.post('/api/jobs',json={'kind':'scan','project':p,'scan':scan}).json()['id'])
    assert j['status']=='succeeded' and len(j['result']['points'])==3
    points=j['result']['points']
    assert points[0]['electron_ev']>points[-1]['electron_ev']

def test_cancel_and_no_feasible(client):
    p=Project().model_dump()
    jid=client.post('/api/jobs',json={'kind':'search','project':p,'search':{'samples':6}}).json()['id']
    assert client.post('/api/jobs/'+jid+'/cancel').status_code==200
    assert wait(client,jid)['status']=='cancelled'
    p['target']['transition_ev']=2.9
    jid=client.post('/api/jobs',json={'kind':'search','project':p,'search':{'samples':2,'max_transition_error_ev':.001}}).json()['id']
    j=wait(client,jid)
    assert j['result']['candidates']==[]
    assert '本次' in j['result']['message']

def test_vision_disabled_and_unscaled(client,monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY',raising=False)
    assert client.get('/api/capabilities').json()['vision_available'] is False
    assert client.post('/api/vision',json={'image_data':'data:image/png;base64,YQ==','consent':False,'input_type':'band'}).status_code==403
    p=Project().model_dump(); p['target']['calibrated']=False
    jid=client.post('/api/jobs',json={'kind':'search','project':p,'search':{'samples':2}}).json()['id']
    j=wait(client,jid)
    assert j['result']['scoring_mode']=='relative_topology'
    assert all(x['contributions'].get('barrier',0)==0 for x in j['result']['candidates'])

def test_versions(client):
    p=Project().model_dump(); client.post('/api/projects',json=p)
    p['name']='第二版本'; p['revision']+=1
    client.post('/api/projects',json=p)
    versions=client.get('/api/projects/'+p['id']+'/versions').json()
    assert len(versions)>=2
    assert client.get('/api/projects/'+p['id']+'/versions/'+str(versions[-1]['version'])).json()['name']!='第二版本'


def test_remote_sketch_urls_rejected(client):
    p=Project().model_dump();p['sketch']['image_data']='https://external.invalid/tracker.png'
    assert client.post('/api/projects',json=p).status_code==422


def test_task_timeout_preserves_project(client,monkeypatch):
    import backend.app.main as m
    original=m.simulate
    def slow(p):
        time.sleep(1.05)
        return original(p)
    monkeypatch.setattr(m,'simulate',slow)
    p=Project().model_dump();p['config']['timeout_seconds']=1
    jid=client.post('/api/jobs',json={'kind':'simulate','project':p}).json()['id']
    j=wait(client,jid)
    assert j['status']=='failed' and '时间上限' in j['error']
    assert client.post('/api/projects',json=p).status_code==200
