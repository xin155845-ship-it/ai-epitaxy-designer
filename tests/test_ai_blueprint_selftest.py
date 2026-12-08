def test_native_release_blueprint_workflow(tmp_path):
    from native_app.window import create_app
    from native_app.blueprint_selftest import run_blueprint_selftest
    for _ in range(2):
        report=run_blueprint_selftest(create_app(),tmp_path/'selftest.json')
        assert report['success'] and report['layers']==20 and report['repeat']==10
        assert report['cloud_credentials_verified'] is False and report['request_count']==1
