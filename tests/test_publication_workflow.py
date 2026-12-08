import pytest
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column,PlotSpec,PlotSeries
from backend.app.figures.render import render_figure


def asset():
    return make_asset(name='actual',source_kind='measured',columns=[Column(key='x',unit='nm'),Column(key='y',unit='eV')],values={'x':[0,1,2],'y':[1,2,3]},conditions={})


def test_physical_size_axes_and_full_arrays():
    a=asset()
    s=PlotSpec.model_validate(dict(series=[dict(data_id=a.id,x='x',y='y',linestyle='dashed')],width_mm=85,height_mm=65,dpi=600,axes=[dict(panel=0,x_label='Depth',y_label='Energy',x_min=0,x_max=3)]))
    f=render_figure(s,{a.id:a})
    assert f.get_size_inches()[0]*25.4==pytest.approx(85)
    assert f.axes[0].get_xlim()==(0,3)
    assert f.axes[0].get_xlabel()=='Depth (nm)'
    assert list(f.axes[0].lines[0].get_ydata())==[1,2,3]
    assert f.axes[0].lines[0].get_linestyle()=='--'


def test_figure_dirty_cancel_and_redo(tmp_path,monkeypatch):
    from native_app.window import create_app
    from native_app.figure_window import FigureWindow
    from PySide6 import QtWidgets as W
    app=create_app();a=asset();f=FigureWindow(None,[a]);f.show()
    try:
        f.save_project(tmp_path/'figure.epifig.zip')
        f.title.setText('Changed');assert f.draw_spec() and f.dirty
        monkeypatch.setattr(W.QMessageBox,'question',lambda *a,**k:W.QMessageBox.StandardButton.Cancel)
        assert not f.close() and f.isVisible()
        f.undo();assert not f.dirty
        f.redo();assert f.dirty and f.spec.title=='Changed'
        f.save_project(tmp_path/'figure.epifig.zip');assert not f.dirty
    finally:
        f.force_close=True;f.close();app.processEvents()


def test_appearance_ai_cannot_rebind_data():
    from backend.app.figures.assistant import appearance_only
    a=asset();old=PlotSpec(series=[PlotSeries(data_id=a.id,x='x',y='y')])
    changed=old.model_copy(deep=True);changed.series[0].y='x'
    with pytest.raises(ValueError):appearance_only(old,changed)


def test_pending_properties_are_saved_and_close_is_guarded(tmp_path,monkeypatch):
    from native_app.window import create_app
    from native_app.figure_window import FigureWindow
    from backend.app.figures.project_io import load_figure_project
    from PySide6 import QtWidgets as W
    app=create_app();f=FigureWindow(None,[asset()])
    try:
        f.title.setText('Pending title');f.width_mm.setValue(85)
        assert f.dirty
        monkeypatch.setattr(W.QMessageBox,'question',lambda *a,**k:W.QMessageBox.StandardButton.Cancel)
        assert not f.confirm_discard()
        path=tmp_path/'pending.epifig.zip';f.save_project(path)
        saved=load_figure_project(path);assert saved.spec.title=='Pending title' and saved.spec.width_mm==85
        assert not f.dirty
    finally:f.force_close=True;f.close();app.processEvents()


def test_remove_last_trace_of_panel_prunes_its_axes():
    from native_app.window import create_app
    from native_app.figure_window import FigureWindow
    from backend.app.figures.contracts import AxisSpec
    app=create_app();a=asset();f=FigureWindow(None,[a])
    try:
        f.apply_spec(PlotSpec(series=[PlotSeries(data_id=a.id,x='x',y='y',panel=i) for i in range(2)],axes=[AxisSpec(panel=1,x_min=0,x_max=1)]))
        f.curves.setCurrentRow(1);f.remove_series()
        assert len(f.spec.series)==1 and not f.spec.axes
    finally:f.force_close=True;f.close();app.processEvents()


def test_rejected_figure_load_keeps_current_document(tmp_path):
    from native_app.window import create_app
    from native_app.figure_window import FigureWindow
    from backend.app.figures.contracts import FigureProject
    import zipfile
    app=create_app();a=asset();f=FigureWindow(None,[a]);before=f.spec.model_dump()
    try:
        invalid=PlotSpec(series=[PlotSeries(data_id=a.id,x='x',y='y')],x_scale='log')
        path=tmp_path/'invalid.epifig.zip'
        with zipfile.ZipFile(path,'w') as z:z.writestr('figure.json',FigureProject(name='invalid',spec=invalid,assets=[a]).model_dump_json())
        with pytest.raises(ValueError):f.load_project(path)
        assert f.spec.model_dump()==before and not f.dirty
    finally:f.force_close=True;f.close();app.processEvents()


def test_appearance_panel_move_cannot_inherit_crop():
    from backend.app.figures.assistant import appearance_only
    from backend.app.figures.contracts import AxisSpec
    a=asset();old=PlotSpec(series=[PlotSeries(data_id=a.id,x='x',y='y',panel=i) for i in range(2)],axes=[AxisSpec(panel=0,x_min=0,x_max=1),AxisSpec(panel=1,x_min=1,x_max=2)])
    changed=old.model_copy(deep=True);changed.series[0].panel=1;changed.series[1].panel=0
    with pytest.raises(ValueError):appearance_only(old,changed)


def test_markers_annotations_linked_axes_preserve_source_arrays():
    a=asset();spec=PlotSpec.model_validate(dict(series=[dict(data_id=a.id,x='x',y='y',panel=i,marker='circle') for i in range(2)],share_x=True,annotations=[dict(panel=0,kind='hline',x=0,y=2,text='Reference')]))
    fig=render_figure(spec,{a.id:a})
    assert list(fig.axes[0].lines[0].get_ydata())==[1,2,3]
    assert fig.axes[0].lines[0].get_marker()=='o'
    assert fig.axes[0].get_shared_x_axes().joined(fig.axes[0],fig.axes[1])
    assert list(fig.axes[0].lines[-1].get_ydata())==[2,2]


def test_v1_figure_project_migrates_without_touching_source_file(tmp_path):
    import json,zipfile
    from backend.app.figures.contracts import FigureProject
    from backend.app.figures.project_io import load_figure_project
    a=asset();p=FigureProject(name='Legacy',spec=PlotSpec(series=[PlotSeries(data_id=a.id,x='x',y='y')]),assets=[a]);raw=p.model_dump(mode='json')
    raw['spec']['schema_version']=1
    for key in ('width_mm','height_mm','dpi','axes','share_x','share_y','annotations'):raw['spec'].pop(key)
    for s in raw['spec']['series']:
        for key in ('visible','linestyle','marker','marker_size'):s.pop(key)
    path=tmp_path/'legacy.epifig.zip'
    with zipfile.ZipFile(path,'w') as z:z.writestr('figure.json',json.dumps(raw))
    before=path.read_bytes();loaded=load_figure_project(path)
    assert loaded.assets[0].content_hash==a.content_hash and loaded.spec.width_mm==228.6
    assert path.read_bytes()==before
