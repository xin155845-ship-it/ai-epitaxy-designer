import csv
import io
import json
import math
import time

import pytest

from backend.app.design.search import template
from backend.app.performance.holdout import COLUMNS, HC_EV_NM, evaluate, export_report, parse_cases, template_csv
from backend.app.physics.core import simulate


def edited_csv(*changes):
    rows=list(csv.DictReader(io.StringIO(template_csv())))
    for index,patch in changes:
        rows[index].update(patch)
    output=io.StringIO(newline='')
    writer=csv.DictWriter(output,COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


@pytest.mark.parametrize('change,match',[
    ({'group_id':'synth-1'},'跨训练'),
    ({'sample_id':'demo-1'},'跨训练'),
    ({'sample_id':'DEMO-3'},'同一样品'),
    ({'unit':'m'},'单位'),
    ({'value':'nan'},'有限数'),
    ({'value':'1e308'},'范围'),
    ({'source':''},'缺少'),
])
def test_csv_requires_independent_identified_finite_comparisons(change,match):
    with pytest.raises(ValueError,match=match):
        parse_cases(edited_csv((1,change)))


def test_synthetic_fixture_against_real_solver_and_atomic_exports(tmp_path):
    project=template()
    original=project.model_dump()
    text=edited_csv((1,{'unit':'meV','value':'1500','source':'=Demo lab'}))
    progress=[]
    report=evaluate(project,text,progress=lambda i,total:progress.append((i,total)))
    assert original==project.model_dump()
    assert 'predicted_ev' not in report['rows'][0] and report['rows'][0]['status']=='training_record'
    assert progress==[(1,3),(2,3),(3,3)]
    errors=[]
    for i in (1,2):
        row=report['rows'][i]
        point=project.model_copy(deep=True)
        point.structure.layers[1].thickness_nm=row['thickness_nm']
        expected=simulate(point)
        energy=expected['transition']['energy_ev']
        assert row['status']=='compared' and row['predicted_ev']==pytest.approx(energy)
        assert row['input_hash']==expected['input_hash']
        errors.append((energy-row['reference_ev'])*1000)
        assert errors[-1]==pytest.approx(row['residual_mev'])
    summary,=report['summary']
    assert summary['source_kind']=='synthetic'
    assert summary['count']==summary['independent_groups']==2
    assert summary['mae_mev']==pytest.approx(sum(abs(x) for x in errors)/2)
    assert summary['rmse_mev']==pytest.approx(math.hypot(*errors)/math.sqrt(2))
    export_report(tmp_path/'report.json',report)
    assert json.loads((tmp_path/'report.json').read_text('utf-8'))==report
    export_report(tmp_path/'report.csv',report)
    rows=list(csv.DictReader(io.StringIO((tmp_path/'report.csv').read_text('utf-8-sig'))))
    assert rows[1]['source']=="'=Demo lab" and float(rows[1]['predicted_ev'])==report['rows'][1]['predicted_ev']


def test_peak_wavelength_is_compared_separately_and_temperature_is_not_extrapolated():
    peak={'unit':'nm','value':'820','observable':'spectral_peak','source_kind':'reference'}
    p=template()
    result=evaluate(p,edited_csv((1,peak)))
    assert len(result['summary'])==2
    assert result['rows'][1]['reference_ev']==pytest.approx(HC_EV_NM/820)
    unavailable=evaluate(p,edited_csv((1,{'temperature_K':'77'})))
    assert unavailable['rows'][1]['status']=='unavailable'
    assert '300K' in unavailable['rows'][1]['reason']
    assert unavailable['summary'][0]['count']==1


def test_desktop_synthetic_demo_runs_and_can_export(monkeypatch,tmp_path):
    from PySide6 import QtCore as C
    from native_app.window import MainWindow,create_app
    from native_app.dialogs.holdout_validation import HoldoutValidationDialog
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path))
    app=create_app()
    main=MainWindow(recovery_prompt=False)
    dialog=HoldoutValidationDialog(main)
    try:
        dialog.demo_button.click()
        assert dialog.table.rowCount()==3 and dialog.run_button.isEnabled()
        dialog.run_button.click()
        deadline=time.monotonic()+30
        while dialog._worker and time.monotonic()<deadline:
            app.processEvents(C.QEventLoop.ProcessEventsFlag.AllEvents,30)
            time.sleep(.01)
        assert dialog.report and dialog.export_button.isEnabled(),dialog.status.text()
        assert '合成' in dialog.summary.text() and dialog.table.item(0,7).text()=='训练留档'
        assert len(dialog.plot.listDataItems())==1
    finally:
        dialog.reject()
        main.force_close=True
        main.close()
        app.processEvents()
