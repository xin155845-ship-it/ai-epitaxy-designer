from backend.app.schemas import Project

def test_multiple_scans_remain_reopenable():
    from backend.app.storage import store
    from backend.app.schemas import JobRecord
    ids=[]
    for width in [6,9]:
        record=JobRecord(kind='扫描',status='succeeded',input_snapshot=Project(),result={'points':[{'width_nm':width}]},completed=1,total=1)
        ids.append(store.save_job_record(record))
    assert ids[0]!=ids[1]
    assert store.load_job_record(ids[0]).result['points'][0]['width_nm']==6
    assert store.load_job_record(ids[1]).result['points'][0]['width_nm']==9

def test_partial_job_is_not_presented_as_complete():
    from backend.app.storage import store
    from backend.app.schemas import JobRecord
    r=JobRecord(kind='扫描',status='cancelled',input_snapshot=Project(),completed=3,total=10)
    store.save_job_record(r);loaded=store.load_job_record(r.id)
    assert loaded.status=='cancelled' and loaded.completed==3 and loaded.total==10
