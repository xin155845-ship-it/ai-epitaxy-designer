import pytest
from native_app.window import create_app
from native_app.figure_window import FigureWindow
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column


def test_preview_preserves_physical_aspect_and_renderer_size_on_resize(tmp_path,monkeypatch):
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path));app=create_app()
    a=make_asset(name='fixture',source_kind='synthetic_test',columns=[Column(key='x',unit='nm'),Column(key='y',unit='eV')],values={'x':[0,1,2],'y':[1,3,2]},conditions={})
    w=FigureWindow(None,[a]);w.show();app.processEvents()
    try:
        for width,height in [(1300,750),(900,900),(1100,600)]:
            w.resize(width,height);app.processEvents();w.render(w.spec);app.processEvents()
            assert w.canvas.width()/w.canvas.height()==pytest.approx(w.spec.width_mm/w.spec.height_mm,rel=.008)
            px=w.canvas.figure.get_size_inches()*w.canvas.figure.dpi
            assert px[0]==pytest.approx(w.canvas.width()*w.canvas.device_pixel_ratio,abs=2)
            assert px[1]==pytest.approx(w.canvas.height()*w.canvas.device_pixel_ratio,abs=2)
        assert list(w.canvas.figure.axes[0].lines[0].get_ydata())==[1,3,2]
    finally:w.force_close=True;w.close();app.processEvents()
