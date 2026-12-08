import threading
import time
import zipfile
from pathlib import Path


def test_ai_release_selftest_runs_real_http_and_restores_document(tmp_path):
    from native_app.window import create_app, MainWindow
    from native_app.ai_selftest import run_ai_selftest
    app=create_app(); window=MainWindow(recovery_prompt=False); window.show()
    original=window.doc; settings=window.ai_panel.settings
    try:
        report=run_ai_selftest(app,window,tmp_path/'selftest.json')
        assert report['success'],report
        assert report['request_count']>=4
        assert report['layers']==7 and report['total_thickness_nm']==70
        assert report['fill_success'] and report['cancel_discarded'] and report['stale_discarded']
        assert report['pdf_pages']==[1,2]
        assert report['research_solver_calls']>0
        assert len(report['steps'])>=6
        with zipfile.ZipFile(report['report_zip']) as archive:
            assert {'report.docx','electrostatics.csv','subbands.csv','project.json'}<=set(archive.namelist())
        assert window.doc is original and window.ai_panel.settings is settings
        assert window.ai_panel.pool.activeThreadCount()==0
    finally:
        window.force_close=True; window.close();app.processEvents()


def test_shutdown_waits_for_actual_ai_worker_return(tmp_path):
    from native_app.window import create_app, MainWindow
    from native_app.workers import Work
    from desktop import shutdown_window
    app=create_app(); window=MainWindow(recovery_prompt=False); window.show()
    entered=threading.Event(); release=threading.Event()
    work=Work('close guard',lambda *_:(entered.set(),release.wait(5)),10)
    window.ai_panel.pool.start(work)
    assert entered.wait(2)
    try:
        assert shutdown_window(window) is False
        assert window.isVisible()
    finally:
        release.set();window.ai_panel.pool.waitForDone(5000);app.processEvents()
        assert shutdown_window(window) is True
