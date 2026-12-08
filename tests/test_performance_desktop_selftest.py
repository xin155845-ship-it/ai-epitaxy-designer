from native_app.window import create_app,MainWindow
from native_app.performance_selftest import run_performance_selftest
from backend.app.physics.core import simulate


def test_new_features_real_native_release_path(tmp_path):
    app=create_app();window=MainWindow(recovery_prompt=False);window.show();window.doc.result=simulate(window.doc.project)
    try:
        from tests.test_ai_quick_setup import Vault
        report=run_performance_selftest(app,window,tmp_path/'selftest.json',vault=Vault())
        assert report['success'] and report['stream_before_completion'] and report['figure_hash_preserved']
        assert report['cloud_credentials_verified'] is False and report['lasing_unavailable']
        assert len(report['steps'])>=6
    finally:
        window.force_close=True;window.close();app.processEvents()
