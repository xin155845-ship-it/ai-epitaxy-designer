from native_app.one_sentence_selftest import run_one_sentence_selftest
from native_app.window import create_app


def test_sentence_submission_solves_without_additional_confirmation(tmp_path):
    report = run_one_sentence_selftest(create_app(), tmp_path)
    assert report['success'] and report['cloud_requests'] == 0 and report['loopback_requests'] == 1
    assert [case['name'] for case in report['cases']] == ['superlattice-offline', 'dfb-offline', 'dfb-http503']
    assert all(case['automatic_calculation'] and case['original_preserved'] for case in report['cases'])
