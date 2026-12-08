"""Actual native catalog acceptance without changing the user's open document."""
from pathlib import Path
import json
from PySide6 import QtCore,QtWidgets as W
from backend.app.catalog.service import load_catalog,CatalogStore,import_json,conversion_issues
from backend.app.design.search import template
from backend.app.ai.proposals import apply_proposal
from backend.app.physics.core import simulate
from backend.app.results import is_predictive_result
from native_app.model import Document
from native_app.dialogs.structure_catalog import StructureCatalogDialog


def run_catalog_selftest(app,window,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    catalog=load_catalog();demos=[e for e in catalog.entries if e.model_scope=='quantum_demo']
    coverage=all(s.url.startswith(('http://','https://')) for s in catalog.sources)
    assert coverage and len(catalog.entries)>=17 and len(demos)>=6
    owner=W.QWidget(window);owner.doc=Document(template())
    store=CatalogStore(path.parent/'catalog-selftest.sqlite3')
    dialog=StructureCatalogDialog(owner,store=store,catalog=catalog)
    try:
        dialog.show();dialog.select_entry(demos[0].id);dialog.instantiate_selected();app.processEvents()
        before=owner.doc.project.model_dump()
        compiled=dialog.prepare_simulation()
        assert compiled.apply_allowed
        apply_proposal(owner.doc,compiled)
        assert len(owner.doc.past)==1
        result=simulate(owner.doc.project);assert is_predictive_result(result)
        owner.doc.undo();assert owner.doc.project.model_dump()==before
        # Instantiate an unsupported material system. Blank source parameters must
        # survive the actual editor, save/reopen, and portable JSON unchanged.
        unsupported=next(e for e in catalog.entries if e.id=='inp_qcl')
        dialog.show();dialog.select_entry(unsupported.id);dialog.instantiate_selected();app.processEvents()
        original=dialog.build_blueprint()
        assert any(l.thickness_nm is None for b in original.blocks for l in b.layers)
        identifier=dialog.save_current();dialog.load_saved(identifier)
        loaded=dialog.build_blueprint();assert loaded.model_dump()==original.model_dump()
        json_path=path.parent/'catalog-blueprint.json';csv_path=path.parent/'catalog-blueprint.csv'
        dialog.export_current(json_path,'json');dialog.export_current(csv_path,'csv')
        assert import_json(json_path.read_bytes()).model_dump()==original.model_dump()
        assert conversion_issues(loaded)
        try:dialog.prepare_simulation()
        except ValueError:pass
        else:raise AssertionError('Unsupported blueprint entered numerical model')
        screenshot=path.parent/'structure-catalog.png';app.processEvents()
        assert dialog.grab().save(str(screenshot))
        report={'success':True,'entry_count':len(catalog.entries),'public_sources':coverage,
                'quantum_demo_count':len(demos),'quantum_demo_tested':demos[0].id,
                'actual_ground_energy_ev':result['electrons'][0]['energy_ev'] if result['electrons'] else None,
                'unknown_preserved':True,'unsupported_blocked':True,'one_undo':True,
                'screenshot':str(screenshot),'saved_blueprint':str(json_path),
                'steps':['native catalog filter/select and instantiate','supported template real simulation and atomic undo',
                         'unsupported blueprint edit/save/reopen/JSON/CSV with unknown parameters preserved']}
        (path.parent/'catalog-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        return report
    finally:
        dialog.close();dialog.deleteLater();owner.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete)
