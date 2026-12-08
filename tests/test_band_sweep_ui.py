import time
import pytest
from PySide6 import QtCore as C
from native_app.window import create_app,MainWindow


@pytest.fixture
def window(tmp_path,monkeypatch):
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path));app=create_app();w=MainWindow(recovery_prompt=False)
    yield app,w
    w.force_close=True;w.close();app.processEvents()


def wait(app,condition):
    end=time.monotonic()+25
    while not condition() and time.monotonic()<end:app.processEvents();time.sleep(.005)
    assert condition()


def test_scan_entry_streams_full_bands_and_playback_preserves_source(window):
    app,w=window;before=w.doc.project.model_dump();d=w.scan_dialog();d.show()
    d.parameter.setCurrentIndex(d.parameter.findData('thickness_nm'));d.select_layers([1]);d.start_value.setText('6');d.stop_value.setText('10');d.points.setValue(3)
    d.start();wait(app,lambda:d._work is None and not d._pool.activeThreadCount())
    assert len(d.bundle['frames'])==3 and all(f['result'] for f in d.bundle['frames'])
    assert d.slider.maximum()==2 and w.doc.project.model_dump()==before
    d.slider.setValue(0);a=list(d.ec_curve.getData()[1]);d.slider.setValue(2)
    assert d.frame_label.text() and list(d.ec_curve.getData()[1])!=a
    d.slider.setValue(0);d.toggle_play();assert d.play_timer.isActive();d.advance();assert d.slider.value()==1
    d.toggle_play();assert not d.play_timer.isActive();d.close()


def test_generic_scan_enabled_and_cancel_preserves_completed_frames(window,monkeypatch):
    from backend.app.ai.complete import fallback_generation
    from backend.app.design.band_sweep import run_band_sweep as real
    import native_app.dialogs.band_sweep as module
    app,w=window;page=w.show_exploration(fallback_generation('InAs/GaSb2周期','test').exploration)
    d=w.scan_dialog();assert d.context.kind=='exploration'
    d.select_layers([0]);d.points.setValue(5);d.start_value.setText('4');d.stop_value.setText('6')
    def slow(*args,**kw):
        cb=kw['on_frame']
        def delivered(frame):
            cb(frame)
            while not kw['cancel']():time.sleep(.005)
        kw['on_frame']=delivered;return real(*args,**kw)
    monkeypatch.setattr(module,'run_band_sweep',slow)
    d.start();wait(app,lambda:len(d.frames)==1);d.cancel();wait(app,lambda:d._work is None and not d._pool.activeThreadCount())
    assert d.bundle['cancelled'] and len(d.frames)==1 and d.export_button.isEnabled()
    assert page.read_value().layers[0].thickness_nm==5
    d.close()


def test_invalid_scan_settings_keep_previous_collection(window):
    app,w=window;d=w.scan_dialog();d.start_value.setText('6');d.stop_value.setText('7');d.points.setValue(2);d.select_layers([1]);d.start()
    wait(app,lambda:d._work is None and not d._pool.activeThreadCount());old=d.bundle
    d.start_value.setText('not a number');d.start()
    assert d.bundle is old and len(d.frames)==2 and d.export_button.isEnabled();d.close()


def test_opening_zero_frame_cancelled_collection_clears_old_graph(window,tmp_path):
    import json
    app,w=window;d=w.scan_dialog();d.select_layers([1]);d.points.setValue(2);d.start();wait(app,lambda:d._work is None and not d._pool.activeThreadCount())
    assert len(d.ec_curve.getData()[0])>0
    empty=dict(d.bundle,frames=[],cancelled=True);path=tmp_path/'empty.json';path.write_text(json.dumps(empty),encoding='utf-8');d.load_collection(path)
    assert d.ec_curve.getData()[0] is None or len(d.ec_curve.getData()[0])==0
    assert not d.frames and d.slider.maximum()==0 and '无' in d.frame_label.text();d.close()
