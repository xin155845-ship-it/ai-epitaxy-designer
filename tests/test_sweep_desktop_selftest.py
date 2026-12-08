def test_complete_sweep_desktop_workflow(tmp_path,monkeypatch):
    monkeypatch.setenv('EPITAXY_DATA_DIR',str(tmp_path/'data'));monkeypatch.setenv('MPLCONFIGDIR',str(tmp_path/'mpl'))
    from native_app.window import create_app
    from native_app.sweep_selftest import run_sweep_selftest
    result=run_sweep_selftest(create_app(),tmp_path/'acceptance')
    assert result['success'] and result['export_child'] and result['offline_report']
