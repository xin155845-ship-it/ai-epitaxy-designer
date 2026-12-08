import copy,io,zipfile,json,csv
import numpy as np
import pytest
from backend.app.schemas import Project
from backend.app.physics.core import simulate

def entries():
    from backend.app.comparison import ComparisonEntry
    p=Project();p.config.refine_check=False;a=simulate(p);p.config.energy_shift_ev=.4;b=simulate(p)
    return [ComparisonEntry(p.id,1,'a','原始',a),ComparisonEntry(p.id,2,'b','平移',b)]

def test_comparison_does_not_mutate_original_results():
    from backend.app.comparison import compare_results
    e=entries();before=copy.deepcopy(e[0].result);r=compare_results(e,'material')
    assert e[0].result==before and len(r['curves'])==2

def test_energy_shift_is_not_hidden():
    from backend.app.comparison import compare_results
    e=entries();a=compare_results(e,'material');b=compare_results(e,'absolute')
    assert a['entries'][1]['energy_shift_removed_ev']==.4
    assert a['differences'][1]['electron_delta_ev']==pytest.approx(0,abs=1e-9)
    assert b['differences'][1]['electron_delta_ev']==pytest.approx(.4,abs=1e-9)

def test_missing_historical_result_is_not_substituted():
    from backend.app.comparison import compare_results,ComparisonEntry
    with pytest.raises(ValueError,match='结果'):compare_results([ComparisonEntry('x',1,'','无结果',None)],'material')

def test_comparison_zip_keeps_original_arrays():
    from backend.app.comparison import export_comparison
    e=entries();z=zipfile.ZipFile(io.BytesIO(export_comparison(e,'material')))
    child=zipfile.ZipFile(io.BytesIO(z.read('entry-1.zip')));r=json.loads(child.read('result.json'))
    assert r['ec_ev']==e[0].result['ec_ev']

def test_legacy_results_link_only_to_exact_old_snapshot():
    import json
    from pathlib import Path
    from backend.app.storage import store
    raw=json.loads(Path('examples/generated/single-result.json').read_text(encoding='utf-8'))
    p=raw['input_snapshot'];assert p['schema_version']=='1.0'
    # Simulate an existing v0.2 library, keeping original content and solver version.
    with store.connect() as c:
        c.execute('INSERT OR REPLACE INTO projects VALUES (?,?,?,?)',(p['id'],p['name'],p['updated_at'],json.dumps(p)))
        c.execute('INSERT OR REPLACE INTO versions VALUES (?,?,?,?)',(p['id'],777,p['updated_at'],json.dumps(p)))
        wrong=json.loads(json.dumps(p));wrong['structure']['layers'][1]['thickness_nm']+=1
        c.execute('INSERT OR REPLACE INTO versions VALUES (?,?,?,?)',(p['id'],778,p['updated_at'],json.dumps(wrong)))
    store.save_result('legacy-comparison-fixture',raw)
    records=store.comparison_records(limit=1000)
    exact=next(r for r in records if r['project_id']==p['id'] and r['version']==777)
    mismatch=next(r for r in records if r['project_id']==p['id'] and r['version']==778)
    assert exact['result_key']=='legacy-comparison-fixture' and mismatch['result_key'] is None
    assert store.load_result(exact['result_key'])['solver_version']==raw['solver_version']
