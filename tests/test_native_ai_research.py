import json
import pytest
from PySide6 import QtCore, QtWidgets
from backend.app.design.search import template
from native_app.model import Document


@pytest.fixture
def dialog():
    from native_app.dialogs.ai_research import AIResearchDialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    class Window(QtWidgets.QWidget):
        def refresh(self): pass
    window = Window()
    window.doc = Document(template(1))
    window.doc.project.config.refine_check = False
    window.doc.project.config.domain_check = False
    d = AIResearchDialog(window)
    yield app, window, d
    d.close()
    window.close()
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def finish(app, d):
    loop = QtCore.QEventLoop()
    timer = QtCore.QTimer(); timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    d.manager.completed.connect(loop.quit)
    d.manager.failed.connect(loop.quit)
    timer.start(20000)
    loop.exec()
    assert d.manager.pending_count == 0


def test_plan_preserves_typed_precision_and_csv(dialog, tmp_path):
    app, window, d = dialog
    d.variables.item(0, 2).setText('7.1234567890123')
    d.variables.item(0, 3).setText('9.9876543210987')
    p = d.build_plan()
    assert p.variables[0].lower == 7.1234567890123
    path = tmp_path/'observations.csv'
    path.write_text('metric,value,sigma,unit,conditions\ntotal_thickness_nm,48,0.1,nm,300K\n', encoding='utf-8')
    d.import_measurements(path)
    assert d.build_plan().observations[0].sigma == .1
    d.export_measurement_template(tmp_path/'template.csv')
    assert 'metric,value,sigma,unit,conditions' in (tmp_path/'template.csv').read_text(encoding='utf-8-sig')


def test_real_engine_async_final_adoption_and_history(dialog, tmp_path):
    app, window, d = dialog
    d.budget.setValue(3)
    before = window.doc.project.model_dump()
    d.run_plan()
    assert d.manager.pending_count == 1
    finish(app, d)
    assert d.result['solver_calls'] == 3
    assert d.result['final_candidate']['verified']
    assert window.doc.project.model_dump() == before
    d.apply_candidate()
    assert len(window.doc.past) == 1
    assert window.doc.project.config.model_dump() == before['config']
    path = tmp_path/'history.json'; d.export_history(path)
    assert json.loads(path.read_text(encoding='utf-8'))['solver_calls'] == 3
    window.doc.undo(); assert window.doc.project.model_dump() == before


def test_screening_and_stale_results_cannot_apply(dialog):
    app, window, d = dialog
    d.budget.setValue(1); d.run_plan(); finish(app,d)
    assert d.result['final_candidate'] is None
    with pytest.raises(ValueError): d.apply_candidate()
    d.budget.setValue(3); d.run_plan(); finish(app,d)
    window.doc.edit_layer(1,thickness_nm=10)
    with pytest.raises(ValueError): d.apply_candidate()


def test_cancel_drains_without_replacing_document(dialog):
    app, window, d = dialog
    before = window.doc.project.model_dump()
    d.run_plan(); d.cancel_run(); finish(app,d)
    assert window.doc.project.model_dump() == before
    assert d.result is None


def test_locked_variable_and_new_session_cannot_apply(dialog):
    app, window, d = dialog
    window.doc.edit_layer(1,locked=True)
    with pytest.raises(ValueError, match='locked|锁定'): d.build_plan()
    window.doc.edit_layer(1,locked=False)
    d.budget.setValue(3); d.run_plan(); finish(app,d)
    window.doc = Document(window.doc.project)
    with pytest.raises(ValueError): d.apply_candidate()


def test_modified_result_cannot_claim_verified_adoption(dialog):
    app, window, d = dialog
    d.budget.setValue(3); d.run_plan(); finish(app,d)
    d.result['final_candidate']['values']['v1'] = 8.123
    with pytest.raises(ValueError): d.apply_candidate()


def test_interface_and_electrostatic_selectors_bind_stable_objects(dialog):
    from backend.app.schemas import InterfaceParameters
    app, window, d = dialog
    p=window.doc.project
    a,b=p.structure.layers[:2]
    p.interfaces=[InterfaceParameters(left_layer_id=a.id,right_layer_id=b.id)]
    p.config.grid_scheme='aligned_fv'
    d.variables.setRowCount(0)
    d.add_variable(len(p.structure.layers))
    v=d.build_plan().variables[0]
    assert (v.scope,v.left_layer_id,v.right_layer_id)==('interface',a.id,b.id)
    d.variables.setRowCount(0)
    p.electrostatics.mode='equilibrium_sp'
    p.electrostatics.fermi_mode='fixed_sheet_density'
    d.add_variable(len(p.structure.layers)+1)
    assert d.build_plan().variables[0].scope=='electrostatics'


@pytest.mark.parametrize('mode',['sensitivity','uncertainty','fit','next_point'])
def test_each_research_mode_uses_real_engine(dialog,mode):
    app, window, d=dialog
    d.mode.setCurrentIndex(d.mode.findData(mode)); d.budget.setValue(4)
    if mode=='fit':
        d.add_measurement()
        d.measurements.item(0,1).setText('48')
        d.measurements.item(0,2).setText('0.1')
    if mode=='uncertainty':
        d.variables.cellWidget(0,5).setCurrentText('uniform')
        d.variables.item(0,6).setText('specified tolerance')
    d.run_plan(); finish(app,d)
    assert d.result['status']=='completed'
    assert d.result['plan']['mode']==mode
    assert d.result['solver_calls']==4
    assert d.result['evaluations'][0]['metrics']['total_thickness_nm']>0


def test_load_plan_lossless_roundtrip_without_execution(dialog):
    from backend.app.schemas import InterfaceParameters
    from backend.app.ai.research_types import ResearchPlan
    app, window, d=dialog
    p=window.doc.project
    a,b=p.structure.layers[:2]
    p.interfaces=[InterfaceParameters(left_layer_id=a.id,right_layer_id=b.id)]
    p.config.grid_scheme='aligned_fv'
    p.electrostatics.mode='equilibrium_sp'
    p.electrostatics.fermi_mode='fixed_sheet_density'
    plan=ResearchPlan(mode='fit',variables=[
        dict(key='precise-layer',scope='layer',layer_id=b.id,field='thickness_nm',lower=7.123456789012345,upper=9.987654321098765,unit='nm',distribution='normal',mean=8.123456789012345,sigma=.0123456789012345,distribution_source='measured layer tolerance'),
        dict(key='interface-charge',scope='interface',left_layer_id=a.id,right_layer_id=b.id,field='sheet_density_cm2',lower=-1.123456789e10,upper=1.987654321e10,unit='cm^-2',distribution='uniform',distribution_source='specified bound'),
        dict(key='global-ns',scope='electrostatics',field='sheet_density_cm2',lower=1.23456789e10,upper=2.34567891e10,unit='cm^-2')],
        objectives=[dict(metric='electron_energy_ev',target=.123456789012345,scale=.00123456789012345,weight=2.123456789012345),dict(metric='total_thickness_nm',target=48.123456789012345,scale=1.23456789012345,weight=.987654321098765)],
        observations=[dict(metric='electron_energy_ev',value=.234567890123456,sigma=.000123456789012345,unit='eV',conditions='300K; measured reference')],
        max_evaluations=23,seed=4294967295,sampling='random',timeout_seconds=123.456789012345,correlation_source='independence assumption recorded')
    d.load_plan(plan)
    assert d.build_plan().model_dump()==plan.model_dump()
    assert not d.manager.jobs and d.result is None
    snapshot=d.build_plan().model_dump()
    invalid=plan.model_dump(); invalid['max_evaluations']=129
    with pytest.raises(ValueError):d.load_plan(invalid)
    assert d.build_plan().model_dump()==snapshot
