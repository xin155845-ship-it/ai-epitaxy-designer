from backend.app.ai.complete import fallback_generation
from native_app.window import create_app, MainWindow


def test_generic_layer_commands_are_atomic_and_precision_survives(tmp_path):
    app=create_app(); w=MainWindow(recovery_prompt=False)
    try:
        p=w.show_exploration(fallback_generation('InAs/GaSb2周期','QA').exploration)
        before=p.read_value().model_dump()
        p.layer_command('duplicate',0)
        assert len(p.read_value().layers)==5
        w.history(False)
        assert p.read_value().model_dump()==before
        w.history(True)
        assert len(p.read_value().layers)==5
        p.layer_table.item(0,1).setText('5.1234567890123')
        path=tmp_path/'精度.epiexplore.json';p.save_project(path)
        from backend.app.storage.project_files import read_project_file
        assert read_project_file(path)[1]==p.read_value()
        p.layer_table.item(0,1).setText('6')
        w.history(False)
        assert p.read_value().layers[0].thickness_nm==5.1234567890123
        p.layer_command('repeat',0,end=1,count=3)
        assert len(p.read_value().layers)==9
        w.history(False)
        assert len(p.read_value().layers)==5
    finally:w.force_close=True;w.close();app.processEvents()


def test_generic_result_enters_figure_without_hidden_project():
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        from backend.app.physics.exploration import run_exploration
        p=w.show_exploration(fallback_generation('InAs/GaSb2周期','QA').exploration)
        p.result=run_exploration(p.read_value())
        fig=w.figure_dialog()
        asset=next(iter(fig.assets.values()))
        assert list(asset.values['ec_ev'])==p.result['ec_ev']
        assert any('uncalibrated' in s for s in asset.provenance)
        p.layer_table.item(0,1).setText('8')
        fig.add_current_result()
        assert len(fig.assets)==1 and '当前' in fig.note.text()
        fig.close()
    finally:w.force_close=True;w.close();app.processEvents()


def test_invalid_generic_edit_undo_restores_last_valid_value():
    app=create_app();w=MainWindow(recovery_prompt=False)
    try:
        p=w.show_exploration(fallback_generation('InAs/GaSb','QA').exploration)
        p.layer_table.item(0,1).setText('7');p.layer_table.item(0,1).setText('invalid')
        p.history();assert p.read_value().layers[0].thickness_nm==7
        p.history();assert p.read_value().layers[0].thickness_nm==5
    finally:w.force_close=True;w.close();app.processEvents()


def test_stale_generic_task_is_labeled_stale(monkeypatch):
    import threading,time
    from backend.app.physics.exploration import run_exploration
    app=create_app();w=MainWindow(recovery_prompt=False);release=threading.Event();entered=threading.Event()
    def gated(value,**kwargs):entered.set();release.wait(3);return run_exploration(value)
    monkeypatch.setattr('native_app.dialogs.exploration.run_exploration',gated)
    try:
        p=w.show_exploration(fallback_generation('InAs/GaSb','QA').exploration);p.start();assert entered.wait(1)
        p.layer_table.item(0,1).setText('7');release.set();p._pool.waitForDone(4000);app.processEvents()
        assert p.result is None
        assert w.task_center.table.topLevelItem(0).text(2)=='旧快照'
    finally:release.set();w.force_close=True;w.close();app.processEvents()
