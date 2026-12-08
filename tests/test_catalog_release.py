import json
from pathlib import Path


def test_shipped_catalog_covers_public_sources_and_runs_every_quantum_demo():
    from backend.app.catalog.service import load_catalog,instantiate,compile_supported
    from backend.app.physics.core import simulate
    from backend.app.results import is_predictive_result
    from backend.app.design.search import template
    catalog=load_catalog()
    assert len(catalog.entries)>=17
    assert all(s.url.startswith(('http://', 'https://')) for s in catalog.sources)
    sources={s.id:s for s in catalog.sources};entry_ids={e.id for e in catalog.entries}
    for source in sources.values():assert set(source.supports)<=entry_ids
    for entry in catalog.entries:
        assert all(entry.id in sources[sid].supports for sid in entry.source_ids)
        if entry.attachment_index is not None:assert entry.model_scope=='structure_only'
    demos=[e for e in catalog.entries if e.model_scope=='quantum_demo']
    assert len(demos)>=6
    for entry in demos:
        compiled=compile_supported(template(),instantiate(entry),'release-test')
        assert compiled.apply_allowed
        result=simulate(compiled.candidate)
        assert is_predictive_result(result),entry.id


def test_actual_native_catalog_release_selftest_preserves_document(tmp_path):
    from native_app.window import MainWindow,create_app
    from native_app.catalog_selftest import run_catalog_selftest
    app=create_app();window=MainWindow(recovery_prompt=False);window.show()
    original=window.doc
    try:
        report=run_catalog_selftest(app,window,tmp_path/'selftest.json')
        assert report['success'],report
        assert report['public_sources']
        assert report['entry_count']>=17 and report['quantum_demo_count']>=6
        assert report['unknown_preserved'] and report['unsupported_blocked'] and report['one_undo']
        assert Path(report['screenshot']).is_file()
        assert window.doc is original
    finally:
        window.force_close=True;window.close();app.processEvents()
