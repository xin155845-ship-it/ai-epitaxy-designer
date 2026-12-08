from PySide6 import QtWidgets as W
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column
from native_app.figure_window import FigureWindow


def test_native_canvas_edit_undo_and_file_roundtrip(tmp_path):
    from native_app.window import create_app
    app=create_app()
    a=make_asset(name='actual',source_kind='measured',columns=[Column(key='x',unit='nm'),Column(key='y',unit='eV')],values={'x':[0,1,2],'y':[1,None,2]},conditions={})
    win=FigureWindow(None,[a]);win.show();app.processEvents()
    assert win.canvas.figure.axes[0].lines
    win.title.setText('Edited');assert win.draw_spec()
    assert win.spec.title=='Edited'
    win.undo();assert win.spec.title!='Edited'
    path=tmp_path/'test.epifig.zip';win.save_project(path);win.load_project(path)
    assert win.assets[a.id].content_hash==a.content_hash
    win.export_to(tmp_path/'test.pdf');assert (tmp_path/'test.pdf').stat().st_size>1000
    win.close();app.processEvents()
