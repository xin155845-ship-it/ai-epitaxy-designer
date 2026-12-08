"""Frozen desktop acceptance for portable projects with independently recomputed results."""
import json
import socket
import time
from pathlib import Path
from unittest.mock import patch

from backend.app.ai.complete import fallback_generation
from native_app.portable_workspace import save_package
from native_app.window import MainWindow


def run_portable_selftest(app,folder):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    moved=folder/'移入目录'
    moved.mkdir(exist_ok=True)
    window=MainWindow(recovery_prompt=False)
    window.show()
    report={'success':False,'cloud_requests':0}
    attempted=[]

    def deny_connection(*args,**kwargs):
        attempted.append(True)
        raise AssertionError('便携自检不允许发起网络连接')

    def calculate(page):
        window.calculate()
        assert (page.work if page else window.job) is not None
        deadline=time.monotonic()+60
        while (page.work if page else window.job) is not None and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.005)
        assert (page.work if page else window.job) is None,'本机计算超时'
        result=page.result if page else window.doc.result
        assert result and not (result.get('diagnostics') or {}).get('cache_hit')
        return result

    def roundtrip(kind,page,expected_layers):
        before=calculate(page)
        path=folder/(kind+'.epiwork.zip')
        saved=save_package(window,path)
        destination=moved/path.name
        path.replace(destination)
        assert destination.exists() and not path.exists()
        opened=window.open_project_path(destination)
        assert opened is not None and opened.portable_binding.path==destination
        table=opened.layer_table if page else window.layers
        assert table.rowCount()==expected_layers
        assert opened.result['input_hash']==before['input_hash']
        assert opened.portable_binding.saved.value==saved.value
        assert opened.result['ec_ev']==before['ec_ev'] and opened.result['ev_ev']==before['ev_ev']
        after=calculate(opened if page else None)
        assert after['input_hash']==before['input_hash'] and after['z_nm']==before['z_nm']
        delta=max(abs(a-b) for key in ('ec_ev','ev_ev') for a,b in zip(after[key],before[key],strict=True))
        def ground(result):
            return result['electron_levels_ev'][0] if page else result['electrons'][0]['energy_ev']
        assert delta<=1e-9 and abs(ground(before)-ground(after))<=1e-9
        report[kind]={'layers':expected_layers,'grid_points':len(after['z_nm']),'input_hash':after['input_hash'],
                      'electron_ground_ev':ground(after),'max_band_delta_ev':delta,'reopened':True,'recomputed':True,
                      'moved_file':str(destination.relative_to(folder))}

    try:
        with patch.object(socket.socket,'connect',deny_connection),patch.object(socket.socket,'connect_ex',deny_connection):
            # Disable the solver's refinement cache so both toolbar actions really solve the input.
            window.doc.change(lambda value:value['config'].update(refine_check=False,domain_check=False))
            window.refresh()
            roundtrip('project',None,3)
            prediction=window.ai_performance_dialog()
            try:
                panel=prediction.evidence
                prediction.tabs.setCurrentWidget(panel)
                app.processEvents()
                assert panel.isVisible() and panel.data['analysis_source']=='local' and panel.data['local_quantities']
                assert '本机可复算指标' in panel.text.toPlainText()
                report['prediction_evidence']={'opened':True,'source':'local','local_metrics':len(panel.data['local_quantities'])}
            finally:
                prediction.close()
            from native_app.dialogs.holdout_validation import HoldoutValidationDialog
            dialog=HoldoutValidationDialog(window)
            try:
                dialog.show()
                dialog.load(dialog.example())
                app.processEvents()
                assert dialog.isVisible() and dialog.table.rowCount()>=2
                report['holdout_dialog']={'opened':True,'example_rows':dialog.table.rowCount()}
            finally:
                dialog.close()
            example=fallback_generation('生成InAs/GaSb，10个周期','便携项目包自检').exploration
            roundtrip('exploration',window.show_exploration(example),20)
            assert not attempted
            report['success']=True
        return report
    finally:
        report['network_connect_attempts']=len(attempted)
        (folder/'portable-selftest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        window.force_close=True
        window.close()
        app.processEvents()
