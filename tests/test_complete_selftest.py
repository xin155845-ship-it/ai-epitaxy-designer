from native_app.window import create_app


def test_actual_native_complete_release_flow(tmp_path):
    from native_app.complete_selftest import run_complete_selftest
    report=run_complete_selftest(create_app(),tmp_path/'selftest.json')
    assert report['success'] and report['layers']==20
    assert report['editing_invalidates_result'] and report['material_save_reopen']
