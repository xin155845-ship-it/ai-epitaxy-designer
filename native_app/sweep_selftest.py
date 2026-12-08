"""Installed EXE acceptance: scans, playback, export child and offline analysis."""
import json,time,zipfile
from pathlib import Path
from PySide6 import QtCore as C


def run_sweep_selftest(app,folder):
    from native_app.window import MainWindow
    from backend.app.ai.complete import fallback_generation
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);w=MainWindow(recovery_prompt=False);w.show();dialogs=[];report={'success':False,'cloud_credentials_verified':False}
    def wait(predicate,timeout=60):
        end=time.monotonic()+timeout
        while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.005)
        assert predicate(),'扫描/导出未在规定时间完成'
    def run(parameter,start,stop,indices):
        d=w.scan_dialog();dialogs.append(d);d.parameter.setCurrentIndex(d.parameter.findData(parameter));d.select_layers(indices);d.start_value.setText(str(start));d.stop_value.setText(str(stop));d.points.setValue(3);d.start()
        wait(lambda:d._work is None and not d._pool.activeThreadCount());assert len(d.frames)==3 and all(f['status']=='succeeded' for f in d.frames),d.status.text()
        return d
    try:
        original=w.doc.project.model_dump()
        for parameter,start,stop,indices in [('al_fraction',.1,.3,[0,2]),('thickness_nm',6,10,[1]),('donors_cm3',0,1e17,[1])]:
            d=run(parameter,start,stop,indices);(folder/(parameter+'-sweep.json')).write_text(json.dumps(d.bundle,ensure_ascii=False),encoding='utf-8')
            d.slider.setValue(0);d.toggle_play();assert d.play_timer.isActive();d.advance();assert d.slider.value()==1;d.toggle_play()
            app.processEvents();d.grab().save(str(folder/(parameter+'-sweep.png')))
            if parameter=='thickness_nm':
                d.pin_frame();d.slider.setValue(2);d.compare_mode.setCurrentIndex(2)
                figure=d.send_to_figure('difference')
                assert figure is not None and figure.sweep_source_hash==d.bundle['source_hash']
                assert 'dEc' in next(iter(figure.assets.values())).values
                figure.force_close=True;figure.close()
                grid=d.open_grid();dialogs.append(grid);grid.x_points.setValue(2);grid.y_points.setValue(2);grid.start()
                wait(lambda:grid._work is None and not grid._pool.activeThreadCount())
                assert len(grid.grid.records)==4 and all(r['status']=='succeeded' for r in grid.grid.records.values())
                grid.table.setCurrentCell(1,1);assert grid.grid.selected==3
                assert grid.selected_band_provider()()['analysis_region']['key']=='bands'
                grid_path=folder/'verified-grid.epigrid.zip';grid.grid.save(grid_path)
                from native_app.dialogs.sweep_grid import SweepGridDialog
                restored=SweepGridDialog.from_archive(w,grid_path);dialogs.append(restored);restored.show();app.processEvents()
                assert restored.grid.selected==3 and len(restored.ec.getData()[0])>1
                assert restored.grab().save(str(folder/'verified-grid.png'))
                restored.close();grid.close()
                report['scan_workspace_v013']={'succeeded':True,'grid_points':4,'selected':3,'difference_figure':True,'grid_reopened':True,'cloud_requests':0}
            d.close()
        assert w.doc.project.model_dump()==original
        value=fallback_generation('InAs/GaSb2周期','QA').exploration;page=w.show_exploration(value,candidate=True)
        d=run('thickness_nm',4,6,[0,2]);ticks=[0];timer=C.QTimer();timer.setInterval(10);timer.timeout.connect(lambda:ticks.__setitem__(0,ticks[0]+1));timer.start()
        destination=folder/'verified-band-collection.zip';d.export_to(destination);wait(lambda:d._work is None and not d._pool.activeThreadCount());timer.stop()
        assert destination.exists() and ticks[0]>3,d.status.text()
        with zipfile.ZipFile(destination) as z:assert 'animation.gif' in z.namelist() and len([n for n in z.namelist() if n.endswith('.png')])==3
        d.load_collection(destination);assert len(d.frames)==3;d.slider.setValue(1);app.processEvents();d.grab().save(str(folder/'dynamic-band-sweep.png'))
        # A cancelled cloud task remains cancelled; this tests successful analysis
        # without a cloud request, not a manufactured successful API response.
        w.ai_panel.profile_for=lambda role:None
        prediction=w.ai_performance_dialog();dialogs.append(prediction);assert prediction.report and prediction.export_button.isEnabled()
        prediction.start();assert prediction.report and prediction.analysis.source=='local'
        prediction.export_to(folder/'offline-unified-analysis.json');app.processEvents();prediction.grab().save(str(folder/'offline-unified-analysis.png'))
        assert page.read_value().model_dump()==value.model_dump()
        report.update(success=True,parameters=['al_fraction','thickness_nm','donors_cm3'],exploration_frames=3,playback=True,export_child=True,ui_timer_ticks_during_export=ticks[0],full_collection_reopened=True,source_unchanged=True,offline_report=True,ui_font_point_size=app.font().pointSizeF())
        return report
    finally:
        for d in dialogs:
            if getattr(d,'_work',None):d.cancel()
            wait(lambda d=d:not d._pool.activeThreadCount());d.close()
        w.force_close=True;w.close();app.processEvents();(folder/'sweep-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
