import pytest
from PySide6 import QtCore, QtWidgets as W
from backend.app.schemas import Project
from backend.app.ai.proposals import compile_proposal, apply_proposal
from native_app.model import Document

@pytest.fixture
def make_dialog():
    app = W.QApplication.instance() or W.QApplication([])
    windows=[]
    def make(payload=None, project=None):
        from native_app.dialogs.ai_proposal import AIProposalDialog
        window=W.QWidget();window.doc=Document(project or Project());windows.append(window)
        payload=payload or dict(title='核对',summary='',questions=[],assumptions=[],sources=[],operations=[dict(op='set_layer',layer_id=window.doc.project.structure.layers[1].id,changes=dict(thickness_nm=8.123456789012345))])
        compiled=compile_proposal(window.doc.project,payload,window.doc.session_id)
        d=AIProposalDialog(window,compiled);windows.append(d)
        return window,d
    yield make
    for w in reversed(windows):w.close()

def test_precise_noop_and_snapshot(make_dialog):
    w,d=make_dialog();before=w.doc.project.model_dump()
    assert d.layers.item(1,3).text()=='8.123456789012344'
    result=d.build_proposal()
    assert result.candidate.structure.layers[1].thickness_nm==8.123456789012345
    assert w.doc.project.model_dump()==before
    assert d.value is None
    w.doc.edit_layer(1,thickness_nm=10)
    with pytest.raises(ValueError,match='过期'):d.build_proposal()

def test_seven_layer_create_question_completion(make_dialog):
    payload=dict(title='七层',summary='',questions=['请核对掺杂'],assumptions=['300K'],sources=[dict(id='s',title='用户输入',location='当前输入')],operations=[dict(op='create_structure',layers=[dict(material='GaAs',thickness_nm=8.,donors_cm3=1e15) for _ in range(7)])])
    w,d=make_dialog(payload)
    assert d.layers.rowCount()==7
    d.layers.item(2,3).setText('9.1234567890123')
    d.questions_confirm.setChecked(True)
    with pytest.raises(ValueError,match='带边模式'):d.build_proposal()
    d.mode.setCurrentIndex(d.mode.findData('external_potential'))
    d.interfaces.table.item(0,1).setText('1e10')
    result=d.build_proposal()
    assert result.valid and result.candidate.structure.layers[2].thickness_nm==9.1234567890123
    assert result.candidate.interfaces[0].sheet_density_cm2==1e10
    assert result.payload['sources']==payload['sources']
    d.accept();assert d.value.valid
    assert not w.doc.past
    before=w.doc.project.model_dump()
    apply_proposal(w.doc,d.value)
    assert len(w.doc.past)==1 and len(w.doc.project.structure.layers)==7
    w.doc.undo();assert w.doc.project.model_dump()==before

def test_invalid_material_locked_and_complex_new_layer(make_dialog):
    w,d=make_dialog();d.layers.item(1,1).setText('InP')
    with pytest.raises(ValueError,match='材料参数'):d.build_proposal()
    p=Project();p.structure.layers[0].locked=True
    w,d=make_dialog(project=p)
    d.layers.item(0,3).setText('11')
    with pytest.raises(ValueError,match='锁定'):d.build_proposal()
    p=Project();payload=dict(title='插入',summary='',questions=[],assumptions=[],sources=[],operations=[dict(op='insert_layer',index=1,layer=dict(material='GaAs',thickness_nm=5.))])
    w,d=make_dialog(payload,p);d.layers.item(1,3).setText('6')
    with pytest.raises(ValueError,match='重新生成'):d.build_proposal()

def test_created_alias_stays_bound_after_move(make_dialog):
    payload=dict(title='调整层序',summary='',questions=[],assumptions=[],sources=[],operations=[dict(op='create_structure',layers=[dict(material='GaAs',thickness_nm=float(i)) for i in (5,6,7)]),dict(op='move_layer',layer_id='new:1',to_index=2)])
    w,d=make_dialog(payload)
    d.layers.item(2,3).setText('12.3456789012345')
    result=d.build_proposal()
    assert [l.thickness_nm for l in result.candidate.structure.layers]==[6.,7.,12.3456789012345]
    assert result.payload['operations'][-1]['layer_id']=='new:1'

def test_failed_accept_retains_values_and_does_not_accept(make_dialog):
    w,d=make_dialog();d.layers.item(1,3).setText('nan')
    d.accept()
    assert d.value is None and d.result()!=W.QDialog.DialogCode.Accepted
    assert d.error.text() and d.layers.item(1,3).text()=='nan'

def test_review_does_not_clear_physical_questions_without_mode_fix(make_dialog):
    p=Project();payload=dict(title='补全',summary='',questions=['请明确施主'],assumptions=[],sources=[],operations=[dict(op='set_layer',layer_id=p.structure.layers[1].id,changes=dict(donors_cm3=1e15))])
    w,d=make_dialog(payload,p)
    d.mode.setCurrentIndex(d.mode.findData('external_potential'))
    with pytest.raises(ValueError,match='请明确施主'):d.build_proposal()
    d.questions_confirm.setChecked(True)
    assert d.build_proposal().valid
