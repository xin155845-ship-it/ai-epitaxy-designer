import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from uuid import UUID
from backend.app.schemas import Project, InterfaceParameters
from backend.app.ai.proposals import compile_proposal, apply_proposal
from native_app.model import Document


def store_at(tmp_path):
    from backend.app.ai.templates import TemplateStore
    return TemplateStore(tmp_path/'templates.sqlite3')


def charged_project():
    p=Project(); a,b=p.structure.layers[:2]
    p.interfaces=[InterfaceParameters(left_layer_id=a.id,right_layer_id=b.id,sheet_density_cm2=-1e11,notes='定向界面')]
    p.electrostatics.mode='external_potential'
    return p


def test_saved_snapshot_roundtrip_slots_names_and_delete_isolation(tmp_path):
    store=store_at(tmp_path); p=charged_project(); original=p.model_dump()
    first=store.save('../同名',p); second=store.save('../同名',p)
    assert first!=second and first!=p.id
    UUID(first)
    record=store.load(first)
    assert record['scope']=='whole' and record['boundary']==p.boundary.model_dump()
    assert record['config']==p.config.model_dump() and record['electrostatics']==p.electrostatics.model_dump()
    assert len({x['slot_id'] for x in record['layers']})==3
    assert all('id' not in x['layer'] and 'locked' not in x['layer'] for x in record['layers'])
    assert record['interfaces'][0]['left_position']==1 and record['interfaces'][0]['right_position']==2
    assert len(store.list())==2 and p.model_dump()==original
    record['layers'][0]['layer']['thickness_nm']=99
    assert store.load(first)['layers'][0]['layer']['thickness_nm']==20
    store.delete(first)
    assert [x['id'] for x in store.list()]==[second]
    with pytest.raises(ValueError):store.load(first)


def test_proposal_clears_old_pairs_then_rebinds_new_ids_and_atomic_undo(tmp_path):
    from backend.app.ai.templates import template_proposal
    store=store_at(tmp_path); saved=charged_project(); tid=store.save('界面模板',saved)
    d=Document(charged_project()); original=d.project.model_dump()
    payload=template_proposal(d.project,store.load(tid),include_global_settings=True)
    assert payload['operations'][0]['op']=='remove_interface'
    c=compile_proposal(d.project,payload,d.session_id)
    assert c.apply_allowed and c.candidate.interfaces[0].sheet_density_cm2==-1e11
    assert c.candidate.interfaces[0].left_layer_id==c.candidate.structure.layers[0].id
    assert not {l.id for l in saved.structure.layers}&{l.id for l in c.candidate.structure.layers}
    assert payload['sources'][0]['id']==tid
    apply_proposal(d,c); assert len(d.past)==1
    d.undo(); assert d.project.model_dump()==original


def test_partial_blocks_exclude_external_pairs_and_require_review(tmp_path):
    from backend.app.ai.templates import template_proposal
    store=store_at(tmp_path); p=charged_project(); ids=[l.id for l in p.structure.layers]
    tid=store.save('块',p,ids[1:]); r=store.load(tid)
    assert r['scope']=='selected_block' and r['interfaces']==[]
    assert r['excluded_interface_count']==1
    c=compile_proposal(Project(),template_proposal(Project(),r),'s')
    assert not c.apply_allowed and any('接触' in q for q in c.questions)
    with pytest.raises(ValueError):store.save('不连续',p,[ids[0],ids[2]])
    with pytest.raises(ValueError):store.save('重复',p,[ids[0],ids[0]])
    with pytest.raises(ValueError):store.save('空',p,[])
    tid=store.save('含内部界面块',p,ids[:2]); r=store.load(tid)
    assert r['interfaces'][0]['left_position']==1
    c=compile_proposal(p,template_proposal(p,r,include_global_settings=True),'s')
    assert c.candidate.interfaces[0].sheet_density_cm2==-1e11


def test_global_settings_opt_in_boundary_question_and_locked_protection(tmp_path):
    from backend.app.ai.templates import template_proposal
    store=store_at(tmp_path); p=Project(); p.config.states=2; p.boundary.bias_v=.1
    r=store.load(store.save('全局',p)); target=Project()
    payload=template_proposal(target,r)
    assert not any(op['op']=='set_simulation' for op in payload['operations'])
    c=compile_proposal(target,payload,'s')
    assert c.candidate.config.states==6 and c.candidate.boundary.bias_v==0 and c.questions
    c=compile_proposal(target,template_proposal(target,r,include_global_settings=True),'s')
    assert c.candidate.config.states==2 and c.candidate.boundary.bias_v==0
    target.structure.layers[1].locked=True
    with pytest.raises(ValueError):compile_proposal(target,payload,'s')


def test_closed_bounded_finite_records_and_unsupported_models(tmp_path):
    from backend.app.ai.templates import template_proposal
    store=store_at(tmp_path); p=Project(); r=store.load(store.save('可用',p))
    for mutate in [lambda x:x.update(unrecognized=1),lambda x:x['layers'][0]['layer'].update(growth_temperature=700),lambda x:x['layers'][0]['layer'].update(thickness_nm=float('nan')),lambda x:x['layers'].extend(x['layers']*28),lambda x:x['layers'][0]['layer'].update(material='GaN')]:
        from copy import deepcopy
        bad=deepcopy(r); mutate(bad)
        with pytest.raises(ValueError):template_proposal(p,bad)
    with pytest.raises(ValueError):store.save('x'*151,p)
    p.config.temperature_k=400
    with pytest.raises(ValueError):store.save('不支持',p)


def test_qt_save_load_generate_does_not_apply_and_delete_only_selected(tmp_path):
    from PySide6 import QtWidgets as W, QtCore
    from native_app.dialogs.ai_templates import AITemplatesDialog
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget(); window.doc=Document(Project())
    window.layers=W.QTableWidget(3,1);window.layers.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
    window.layers.selectRow(1)
    dialog=AITemplatesDialog(window,store_at(tmp_path)); before=window.doc.project.model_dump()
    first=dialog.save_current('用户甲'); second=dialog.save_current('用户乙')
    assert not dialog.include_globals.isChecked()
    for row in range(dialog.catalog.count()):
        item=dialog.catalog.item(row)
        if item.data(QtCore.Qt.ItemDataRole.UserRole).get('id')==first:dialog.catalog.setCurrentRow(row);break
    dialog.instantiate_selected()
    assert dialog.result()==W.QDialog.DialogCode.Accepted and dialog.value
    assert window.doc.project.model_dump()==before and not window.doc.past
    c=compile_proposal(window.doc.project,dialog.value,window.doc.session_id)
    apply_proposal(window.doc,c);window.doc.undo();assert window.doc.project.model_dump()==before
    dialog=AITemplatesDialog(window,dialog.store)
    for row in range(dialog.catalog.count()):
        item=dialog.catalog.item(row)
        if item.data(QtCore.Qt.ItemDataRole.UserRole).get('id')==first:dialog.catalog.setCurrentRow(row);break
    dialog.delete_selected()
    assert [r['id'] for r in dialog.store.list()]==[second]
    block=dialog.save_current('所选',selected_only=True)
    assert len(dialog.store.load(block)['layers'])==1
    dialog.close();window.close();app.processEvents()


def test_builtin_catalog_explicit_three_well_count_and_total():
    from backend.app.ai.templates import builtin_catalog, template_proposal
    p=Project(); rows=builtin_catalog(); assert len(rows)==3
    row=next(r for r in rows if r['kind']=='multiple_well')
    payload=template_proposal(p,row)
    c=compile_proposal(p,payload,'s')
    assert len(c.candidate.structure.layers)==7
    assert sum(l.thickness_nm for l in c.candidate.structure.layers)==70
    assert payload['assumptions'] and not c.questions


def test_native_buttons_save_generate_and_builtin_delete_guard(tmp_path):
    from PySide6 import QtWidgets as W, QtCore, QtTest
    from native_app.dialogs.ai_templates import AITemplatesDialog
    app=W.QApplication.instance() or W.QApplication([])
    window=W.QWidget();window.doc=Document(Project());window.layers=W.QTableWidget(3,1)
    d=AITemplatesDialog(window,store_at(tmp_path));d.show();app.processEvents()
    assert not d.delete_button.isEnabled()
    with pytest.raises(ValueError):d.delete_selected()
    d.name.setText('按键保存')
    save=next(b for b in d.findChildren(W.QPushButton) if b.text()=='保存当前结构')
    QtTest.QTest.mouseClick(save,QtCore.Qt.MouseButton.LeftButton);app.processEvents()
    assert d.selected_record()['name']=='按键保存' and len(d.store.list())==1
    QtTest.QTest.mouseClick(d.generate_button,QtCore.Qt.MouseButton.LeftButton)
    assert d.value and d.result()==W.QDialog.DialogCode.Accepted and not window.doc.past
    window.close();app.processEvents()


def test_storage_size_tamper_and_locked_interface_are_rejected(tmp_path):
    import sqlite3
    from copy import deepcopy
    from backend.app.ai.templates import template_proposal
    store=store_at(tmp_path);p=charged_project();id=store.save('有界面',p);r=store.load(id)
    for bad in [dict(r,id=p.id,origin='experimental'),dict(r,name='x'*250_001)]:
        with pytest.raises(ValueError):template_proposal(p,bad)
    bad=deepcopy(r);bad['interfaces'][0]['left_position']=2
    with pytest.raises(ValueError):template_proposal(p,bad)
    p.structure.layers[0].locked=True
    with pytest.raises(ValueError):compile_proposal(p,template_proposal(p,r),'s')
    with sqlite3.connect(store.path) as db:db.execute('UPDATE templates SET record=? WHERE id=?',('{"bad":NaN}',id))
    with pytest.raises(ValueError):store.load(id)
