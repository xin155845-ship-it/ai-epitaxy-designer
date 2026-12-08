"""Native v1.2 controls and result isolation; no browser substitutes."""
import time
import pytest
from PySide6 import QtCore
from native_app.window import create_app, MainWindow

@pytest.fixture
def window():
    app=create_app(); w=MainWindow(recovery_prompt=False); w.show(); app.processEvents()
    yield app,w
    w.force_close=True; w.close(); w.pool.waitForDone(5000)

def test_native_mode_dialog_roundtrip(window):
    from native_app.dialogs.electrostatics import ElectrostaticsDialog
    app,w=window; d=ElectrostaticsDialog(w.doc.project.electrostatics,w)
    d.mode.setCurrentIndex(d.mode.findData('equilibrium_sp'))
    d.fermi_mode.setCurrentIndex(d.fermi_mode.findData('fixed_sheet_density'))
    d.sheet_density.setValue(2.3e11); d.right_kind.setCurrentIndex(d.right_kind.findData('displacement'))
    d.right_value.setValue(-.001); d.max_iterations.setValue(80)
    cfg=d.value()
    assert cfg.mode=='equilibrium_sp' and cfg.sheet_density_cm2==pytest.approx(2.3e11)
    assert cfg.right_boundary.kind=='displacement' and cfg.right_boundary.value==pytest.approx(-.001)
    assert not d.fermi_level.isEnabled() and d.sheet_density.isEnabled()
    assert cfg.max_iterations==80
    d.close()

def test_mode_constraints_and_interface_removal_are_explicit(window):
    from native_app.dialogs.electrostatics import ElectrostaticsDialog
    from native_app.dialogs.interfaces import InterfacesDialog
    app,w=window;d=ElectrostaticsDialog(w.doc.project.electrostatics,w)
    assert not d.left_value.isEnabled() and not d.fermi_mode.isEnabled()
    d.mode.setCurrentIndex(d.mode.findData('external_potential'))
    assert d.left_value.isEnabled() and not d.fermi_mode.isEnabled()
    d.left_kind.setCurrentIndex(d.left_kind.findData('displacement'));d.right_kind.setCurrentIndex(d.right_kind.findData('displacement'))
    with pytest.raises(ValueError,match='至少一端'):d.value()
    a,b=w.doc.project.structure.layers[:2]
    w.doc.set_interfaces([{'left_layer_id':a.id,'right_layer_id':b.id,'sheet_density_cm2':2e11,'source':'retained source'}])
    editor=InterfacesDialog(w.doc.project,w)
    editor.table.item(0,5).setCheckState(QtCore.Qt.CheckState.Checked)
    w.doc.set_interfaces(editor.value())
    assert not w.doc.project.interfaces
    d.close();editor.close()

def test_explicit_doping_dialog_and_locked_layers(window):
    from native_app.dialogs.doping import DopingDialog
    app,w=window; w.doc.edit_layer(1,doping_type='n',doping_cm3=3e15)
    d=DopingDialog(w.doc.project.structure.layers[1],w)
    assert d.donors.value()==pytest.approx(3e15)
    d.donors.setValue(2e16); d.acceptors.setValue(1e15)
    w.doc.edit_layer(1,**d.value())
    layer=w.doc.project.structure.layers[1]
    assert layer.donors_cm3==pytest.approx(2e16) and layer.doping_type=='none' and layer.doping_cm3 is None
    w.doc.edit_layer(1,locked=True); locked=DopingDialog(w.doc.project.structure.layers[1],w)
    assert not locked.donors.isEnabled()
    with pytest.raises(ValueError):w.doc.edit_layer(1,donors_cm3=0)
    d.close();locked.close()

def test_interface_editor_stable_pair_and_lock(window):
    from native_app.dialogs.interfaces import InterfacesDialog
    app,w=window; p=w.doc.project; d=InterfacesDialog(p,w)
    d.table.item(0,1).setText('-2e11');d.table.item(0,2).setText('0.7');d.table.item(0,3).setText('manual estimate')
    records=d.value()
    assert records[0].left_layer_id==p.structure.layers[0].id
    assert records[0].right_layer_id==p.structure.layers[1].id
    assert records[0].sheet_density_cm2==-2e11 and records[0].grading_width_nm==.7
    w.doc.set_interfaces(records); w.doc.edit_layer(0,locked=True)
    locked=InterfacesDialog(w.doc.project,w)
    assert not locked.table.item(0,1).flags() & QtCore.Qt.ItemFlag.ItemIsEditable
    records[0].sheet_density_cm2=1e11
    with pytest.raises(ValueError):w.doc.set_interfaces(records)
    before=w.doc.project.model_dump()
    with pytest.raises(ValueError):w.doc.change(lambda p:p['structure']['layers'].pop(1))
    assert w.doc.project.model_dump()==before
    d.close();locked.close()

def test_locked_interface_roundtrip_preserves_full_precision(window):
    from native_app.dialogs.interfaces import InterfacesDialog
    app,w=window;a,b=w.doc.project.structure.layers[:2]
    w.doc.set_interfaces([{'left_layer_id':a.id,'right_layer_id':b.id,'sheet_density_cm2':1.2345678912345e11,'grading_width_nm':.12345678912345}]);w.doc.edit_layer(0,locked=True)
    editor=InterfacesDialog(w.doc.project,w)
    original=w.doc.project.interfaces[0].model_dump()
    assert editor.value()[0].model_dump()==original
    w.doc.set_interfaces(editor.value())
    assert w.doc.project.interfaces[0].model_dump()==original
    editor.close()

def test_zoom_and_error_are_preserved_on_hover_and_toggles(window):
    app,w=window;w.plot.setXRange(12,22,padding=0);w.plot.setYRange(.2,.6,padding=0)
    before=w.plot.viewRange();w.show_density.toggle();app.processEvents()
    assert w.plot.viewRange()[0]==pytest.approx(before[0])
    assert w.plot.viewRange()[1]==pytest.approx(before[1])
    w.statusBar().showMessage('自洽未收敛，不能导出')
    w.hover(w.plot.sceneBoundingRect().center())
    assert w.statusBar().currentMessage()=='自洽未收敛，不能导出'
    assert 'z=' in w.coordinates.text()
    assert w.settings_scroll.widgetResizable()

def test_failed_diagnostic_never_becomes_current_result(window):
    from backend.app.fingerprints import TaskContext
    app,w=window; before=w.doc.result
    context=TaskContext.create(w.doc.project,w.doc.session_id)
    value={'electrostatics':{'converged':False,'reason':'达到最大迭代次数','iteration_history':[{'iteration':1,'potential_residual_v':.02,'density_residual':.1}]},'z_nm':[]}
    w.task_diagnostic(context,value)
    assert w.doc.result is before and not w.current_result()
    assert w.last_diagnostic is value and '未收敛' in w.result_label.text()
    assert w.convergence_table.rowCount()==1
    with pytest.raises(ValueError):w.export_to('work/should-not-exist-diagnostic.zip')

def test_external_potential_real_solver_and_charge_views(window):
    from backend.app.physics.core import simulate
    app,w=window
    def edit(p):
        p['electrostatics'].update(mode='external_potential',right_boundary={'kind':'potential','value':.05})
        p['config'].update(grid_scheme='aligned_fv',refine_check=False,heavy_holes=False)
    w.doc.change(edit);w.doc.result=simulate(w.doc.project);w.refresh()
    assert w.current_result()
    assert w.potential_plot.listDataItems() and w.field_plot.listDataItems()
    assert w.charge_plot.getAxis('left').labelText=='体密度'
    assert not w.charge_plot.getAxis('left').autoSIPrefix
    assert not w.convergence_plot.getAxis('left').autoSIPrefix
    assert 'holes' not in [item.name() for item in w.charge_plot.listDataItems()]
    assert '模型' in w.status_indicators.text() and '校准' in w.status_indicators.text()

def wait_job(app,w):
    deadline=time.monotonic()+40
    while w.job and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    assert w.job is None

def test_actual_sp_persist_reopen_and_diagnostic_export(window,tmp_path):
    import json,zipfile
    from native_app.model import Document
    from backend.app.schemas import Project
    app,w=window
    def configure(p):
        p['electrostatics'].update(mode='equilibrium_sp',fermi_mode='fixed_sheet_density',sheet_density_cm2=1e10)
        p['config'].update(grid_scheme='aligned_fv',refine_check=False,heavy_holes=False,dz_nm=.3)
    w.doc.change(configure);w.refresh();w.calculate();wait_job(app,w)
    assert w.current_result(),w.log.toPlainText()
    assert w.doc.result['electrostatics']['converged'] is True
    assert not w.doc.result['holes'] and w.doc.result['transition'] is None
    assert w.charge_plot.listDataItems() and w.convergence_table.rowCount()>0
    w.doc.set_interfaces([{'left_layer_id':w.doc.project.structure.layers[0].id,'right_layer_id':w.doc.project.structure.layers[1].id,'sheet_density_cm2':-1e9,'grading_width_nm':.4,'source':'manual estimate'}]);w.refresh()
    w.calculate();wait_job(app,w);assert w.current_result(),w.log.toPlainText()
    w.save();snapshot=w.doc.project.model_dump_json()
    w.doc=Document(Project.model_validate_json(snapshot));w.restore_result();w.refresh()
    assert w.current_result() and w.doc.project.interfaces[0].sheet_density_cm2==-1e9
    w.export_to(tmp_path/'prediction.zip');assert zipfile.is_zipfile(tmp_path/'prediction.zip')
    previous=w.doc.result
    w.doc.change(lambda p:p['electrostatics'].update(sheet_density_cm2=1e12,max_iterations=10,potential_tolerance_v=1e-14,density_tolerance=1e-14))
    w.refresh();w.calculate();tid=w.job.context.task_id;wait_job(app,w)
    assert w.tasks.states[tid]=='failed' and w.doc.result is previous and not w.current_result()
    assert w.last_diagnostic and w.convergence_table.rowCount()>0
    w.export_diagnostic_to(tmp_path/'diagnostic.zip');assert zipfile.is_zipfile(tmp_path/'diagnostic.zip')
    with pytest.raises(ValueError):w.export_to(tmp_path/'forbidden.zip')
    w.doc.edit_layer(1,thickness_nm=9);w.refresh()
    with pytest.raises(ValueError):w.export_diagnostic_to(tmp_path/'stale.zip')

def test_actual_sp_cancel_and_stale_outputs_never_adopted(window):
    app,w=window
    def configure(p):
        p['electrostatics'].update(mode='equilibrium_sp',fermi_mode='fixed_sheet_density',sheet_density_cm2=1e12)
        p['config'].update(grid_scheme='aligned_fv',refine_check=False,heavy_holes=False)
    w.doc.change(configure);w.refresh();w.calculate();tid=w.job.context.task_id;w.cancel();wait_job(app,w)
    assert w.tasks.states[tid]=='cancelled' and w.doc.result is None
    w.calculate();tid=w.job.context.task_id;w.doc.edit_layer(1,thickness_nm=9);w.refresh();wait_job(app,w)
    assert w.tasks.states[tid]=='stale' and w.doc.result is None and not w.current_result()


def test_parameter_dialog_noop_preserves_full_precision(window):
    from native_app.dialogs.electrostatics import ElectrostaticsDialog
    app,w=window;c=w.doc.project.electrostatics
    c.left_boundary.value=1.234567891e-11;c.fermi_level_ev=1.2345678912345
    c.sheet_density_cm2=.00123456789;c.potential_tolerance_v=1e-14
    dialog=ElectrostaticsDialog(c,w)
    assert dialog.value().model_dump()==c.model_dump()
    dialog.close()


def test_diagnostic_with_wrong_physics_hash_is_not_displayed(window):
    from backend.app.fingerprints import TaskContext
    app,w=window;context=TaskContext.create(w.doc.project,w.doc.session_id)
    w.task_diagnostic(context,{'input_hash':'wrong-physics','electrostatics':{'converged':False,'iteration_history':[]}})
    assert w.last_diagnostic is None


def test_target_change_during_calculation_keeps_old_output_stale(window):
    app,w=window;w.calculate();tid=w.job.context.task_id
    w.width.setValue(10);wait_job(app,w)
    assert w.tasks.states[tid]=='stale'
    assert not w.current_result() and w.levels.rowCount()==0
