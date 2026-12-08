"""Native Qt Widgets entry. No web server, WebView or browser launcher."""
import argparse, ctypes, hashlib, json, os, sys, time
from pathlib import Path
from backend.app.runtime import user_data_dir
from backend.app.release import VERSION

def event_name():
    key=hashlib.sha256(str(user_data_dir()).lower().encode()).hexdigest()[:16]
    return 'Local\\AI_Epitaxy_Native_'+key

def kernel():
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.CreateEventW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_wchar_p];k.CreateEventW.restype=ctypes.c_void_p
    k.OpenEventW.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_wchar_p];k.OpenEventW.restype=ctypes.c_void_p
    k.SetEvent.argtypes=[ctypes.c_void_p];k.CloseHandle.argtypes=[ctypes.c_void_p];k.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
    return k

def self_test(app,w,path):
    """Exercise real desktop widgets and worker signals; also usable in frozen EXE."""
    from PySide6 import QtCore, QtWidgets as W
    from backend.app.storage import store
    from backend.app.schemas import ParameterScan, SearchOptionsV2
    from backend.app.design.search import scan, search
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    report={'version':VERSION,'frozen':bool(getattr(sys,'frozen',False)),'resources_ok':(Path(__file__).resolve().parent/'data/materials/gaas_algaas_300k.json').exists(),'ui':'Qt Widgets','steps':[],'success':False}
    report['qt_version']=QtCore.qVersion()
    def wait_job():
        deadline=time.monotonic()+100
        while w.job and time.monotonic()<deadline:app.processEvents();time.sleep(.01)
        assert w.job is None,'background job timeout'
    try:
        w.run_action.trigger();wait_job();assert w.current_result(),'fresh default input mismatch'
        report['steps'].append('fresh default document calculation')
        w.scheme.setCurrentIndex(w.scheme.findData('aligned_fv'));w.domain_check.setChecked(True)
        w.run_action.trigger();wait_job();assert w.current_result() and w.doc.result['grid_scheme']=='aligned_fv'
        assert w.doc.result['diagnostics']['checks']['domain']['status']=='passed'
        report['steps'].append('aligned finite-volume grid + separate grid/domain diagnostics')
        w.layers.selectRow(1);w.layers.item(1,2).setText('9')
        assert w.doc.project.structure.layers[1].thickness_nm==9
        w.history(False);assert w.doc.project.structure.layers[1].thickness_nm==8
        w.history(True);assert w.doc.project.structure.layers[1].thickness_nm==9
        report['steps'].append('native table edit + undo/redo')
        w.run_action.trigger();wait_job();assert w.current_result()
        assert w.doc.result['electrons'];assert w.levels.rowCount()>0
        report['steps'].append('native toolbar + real physics + in-window plot')
        w.save();assert store.load(w.doc.project.id).structure.layers[1].thickness_nm==9
        w.doc.result=None;w.restore_result();assert w.current_result()
        w.export_to(path.with_suffix('.zip'));report['steps'].append('SQLite version save + ZIP export')
        w.layers.item(1,2).setText('10');assert not w.current_result()
        try:w.export_to(path.with_name('invalid.zip'));raise AssertionError('stale export allowed')
        except ValueError:pass
        w.history(False);assert w.current_result();report['steps'].append('stale result export blocked')
        p=w.doc.project.model_copy(deep=True);o=SearchOptionsV2(samples_per_axis=2)
        w.start('搜索',lambda progress,cancel:search(p,o,progress,cancel),options=o.model_dump(mode='json'));wait_job();assert w.candidates
        assert all(c['project']['structure']['layers'][0]['thickness_nm']==20 for c in w.candidates)
        w.adopt();wait_job();assert w.current_result();report['steps'].append('background search + adopt + recalculate')
        p=w.doc.project.model_copy(deep=True);o=ParameterScan(start=6,stop=10,points=3,layer_id=p.structure.layers[1].id)
        w.start('扫描',lambda progress,cancel:scan(p,o,progress,cancel));wait_job();assert len(w.scan_result['points'])==3
        report['steps'].append('background layer thickness scan')
        w.save()
        previous=store.load(w.doc.project.id);w.doc.edit_layer(1,thickness_nm=w.doc.project.structure.layers[1].thickness_nm+.2);w.refresh();w.autosave()
        from backend.app.storage import recovery
        assert any(d['project'].id==w.doc.project.id for d in recovery.list_recoverable_drafts())
        w.history(False);w.save();report['steps'].append('atomic recovery draft separate from saved version')
        from native_app.dialogs.compare import CompareDialog
        from backend.app.comparison import ComparisonEntry,export_comparison
        comparison=CompareDialog(w)
        records=[record for record in comparison.records if record['result_key']][:2]
        assert len(records)==2,'two saved numerical versions required'
        comparison.set_entries([ComparisonEntry(record['project_id'],record['version'],record['result_key'],record['name']+' · v'+str(record['version']),store.load_result(record['result_key'])) for record in records])
        comparison.show();app.processEvents();assert comparison.table.rowCount()==2
        path.with_name('comparison.zip').write_bytes(export_comparison(comparison.entries,'material'))
        assert comparison.grab().save(str(path.with_name('comparison.png')));comparison.close();report['steps'].append('native version comparison + source-preserving comparison ZIP')
        assert any(record.kind=='扫描' and record.status=='succeeded' for record in store.list_job_records())
        history_seen=[]
        def close_history():
            for dialog in app.topLevelWidgets():
                if isinstance(dialog,W.QDialog) and dialog.isVisible():
                    history_seen.append(dialog.windowTitle());dialog.accept()
        QtCore.QTimer.singleShot(150,close_history);w.history_dialog();assert history_seen
        report['steps'].append('persisted scan/search history with immutable input snapshots')
        def wait_cancel(progress,cancel):
            while not cancel():time.sleep(.005)
            return {}
        w.start('取消验证',wait_cancel);tid=w.job.context.task_id;w.cancel();wait_job();assert w.tasks.states[tid]=='cancelled'
        w.start('过期验证',lambda *_:{'test':True});tid=w.job.context.task_id
        w.doc.edit_layer(1,thickness_nm=w.doc.project.structure.layers[1].thickness_nm+.3);w.refresh();wait_job();assert w.tasks.states[tid]=='stale'
        w.history(False);assert w.current_result();report['steps'].append('cancel and stale task outputs cannot become current results')
        w.state_mode.setCurrentIndex(1);w.state_mode.setCurrentIndex(0)
        def configure_device(raw):
            raw['electrostatics'].update(mode='equilibrium_sp',fermi_mode='fixed_sheet_density',sheet_density_cm2=1e11)
            raw['config'].update(grid_scheme='aligned_fv',heavy_holes=False,refine_check=True,domain_check=False,dz_nm=.2)
            raw['boundary']['ignore_doping']=False
            raw['structure']['layers'][0].update(donors_cm3=1e17,doping_type='none',doping_cm3=None)
            ls=raw['structure']['layers']
            raw['interfaces']=[{'left_layer_id':ls[0]['id'],'right_layer_id':ls[1]['id'],'sheet_density_cm2':1e10,'grading_width_nm':.5,'source':'self-test assumption, not measured'}]
        w.doc.change(configure_device);w.refresh();w.calculate();wait_job()
        assert w.current_result() and w.doc.result['electrostatics']['converged']
        assert w.doc.result['diagnostics']['numerically_converged']
        assert abs(w.doc.result['electrostatics']['sheet_density_cm2']/1e11-1)<1e-8
        assert not w.doc.result['holes'] and w.doc.result['electrostatics']['hole_density_cm3'] is None
        report['self_consistent']={'converged':True,'iterations':w.doc.result['diagnostics']['self_consistency']['iterations'],'sheet_density_cm2':w.doc.result['electrostatics']['sheet_density_cm2'],'gauss_error_c_m2':w.doc.result['electrostatics']['gauss_error_c_m2'],'numerically_verified':True}
        report['steps'].append('actual equilibrium electron SP + sheet charge + graded interface + independent grid/charge checks')
        w.save();w.doc.result=None;w.restore_result();w.refresh();assert w.current_result()
        w.export_to(path.with_name('self-consistent.zip'))
        import zipfile
        with zipfile.ZipFile(path.with_name('self-consistent.zip')) as exported:assert {'electrostatics.csv','subbands.csv','convergence.csv','interfaces.csv'}<=set(exported.namelist())
        report['steps'].append('SP project/result save and reopen + original electrostatic/occupation/convergence CSV export')
        w.tabs.setCurrentWidget(w.electrostatic_page)
        for widget,name in [(w.charge_plot,'density'),(w.field_plot,'field'),(w.potential_plot,'potential')]:
            w.electrostatic_views.setCurrentWidget(widget);w.fit_plots();app.processEvents();assert w.grab().save(str(path.with_name('self-consistent-'+name+'.png')))
        w.tabs.setCurrentWidget(w.convergence_page);app.processEvents();assert w.grab().save(str(path.with_name('self-consistent-convergence.png')))
        # A separately calculated charge-off reference at the same geometry
        # makes the self-consistent bend visible in the native comparison.
        from uuid import uuid4
        from backend.app.physics.core import simulate
        reference=w.doc.project.model_copy(deep=True);reference.id=uuid4().hex;reference.name='同一层序的未自洽参考'
        reference.electrostatics.mode='band_edges';reference.boundary.ignore_doping=True
        for interface in reference.interfaces:interface.sheet_density_cm2=0
        reference_result=simulate(reference);key='self-test-reference-'+reference.id
        store.save_bundle(reference,key,reference_result)
        comparison=CompareDialog(w)
        comparison.set_entries([ComparisonEntry(w.doc.project.id,1,w.result_key(),'电子自洽',w.doc.result),ComparisonEntry(reference.id,1,key,'同层序未自洽参考',reference_result)])
        comparison.show();app.processEvents();assert comparison.table.rowCount()==2
        assert comparison.grab().save(str(path.with_name('comparison.png')))
        path.with_name('comparison.zip').write_bytes(export_comparison(comparison.entries,'material'));comparison.close()
        report['steps'].append('native comparison of self-consistent bend and independently solved charge-off reference')
        w.doc.change(lambda raw:raw['electrostatics'].update(max_iterations=10,mixing=.001,sheet_density_cm2=1e13));w.refresh();w.calculate();tid=w.job.context.task_id;wait_job()
        assert w.tasks.states[tid]=='failed' and w.last_diagnostic and not w.current_result()
        w.export_diagnostic_to(path.with_name('failed-diagnostic.zip'))
        try:w.export_to(path.with_name('invalid-sp.zip'));raise AssertionError('unconverged prediction export allowed')
        except ValueError:pass
        report['steps'].append('actual SP iteration failure -> failed task + diagnostic ZIP only + prediction export blocked')
        w.history(False);assert w.current_result()
        from native_app.ai_selftest import run_ai_selftest
        report['ai']=run_ai_selftest(app,w,path)
        assert report['ai']['success'],report['ai']
        report['steps'].extend(report['ai']['steps'])
        from native_app.catalog_selftest import run_catalog_selftest
        report['catalog']=run_catalog_selftest(app,w,path)
        assert report['catalog']['success']
        report['steps'].extend(report['catalog']['steps'])
        from native_app.performance_selftest import run_performance_selftest
        report['performance_upgrade']=run_performance_selftest(app,w,path)
        assert report['performance_upgrade']['success']
        report['steps'].extend(report['performance_upgrade']['steps'])
        from native_app.blueprint_selftest import run_blueprint_selftest
        report['ai_generic']=run_blueprint_selftest(app,path)
        assert report['ai_generic']['success']
        report['steps'].extend(report['ai_generic']['steps'])
        from native_app.complete_selftest import run_complete_selftest
        report['ai_complete']=run_complete_selftest(app,path)
        assert report['ai_complete']['success']
        report['steps'].extend(report['ai_complete']['steps'])
        from native_app.one_sentence_selftest import run_one_sentence_selftest
        report['one_sentence']=run_one_sentence_selftest(app,path.parent/'one-sentence')
        assert report['one_sentence']['success']
        report['steps'].append('one toolbar submission calculates public multilayer examples with offline defaults and HTTP 503 fallback')
        from native_app.prediction_selftest import run_prediction_selftest
        report['device_prediction']=run_prediction_selftest(app,path)
        assert report['device_prediction']['success']
        report['steps'].extend(report['device_prediction']['steps'])
        from native_app.sweep_selftest import run_sweep_selftest
        report['sweep_upgrade']=run_sweep_selftest(app,path.parent/'sweep-upgrade')
        assert report['sweep_upgrade']['success']
        report['steps'].append('parameter scans, dynamic playback, isolated PNG/GIF/data export and offline unified analysis')
        from native_app.portable_selftest import run_portable_selftest
        report['portable_workspace_v013']=run_portable_selftest(app,path.parent/'portable-workspace')
        assert report['portable_workspace_v013']['success']
        report['steps'].append('moved 3-layer and 20-layer portable projects reopened and recomputed through native calculation actions')
        from native_app.floating_selftest import run_floating_selftest
        report['floating_analysis']=run_floating_selftest(app,path.parent/'floating-analysis')
        assert report['floating_analysis']['success']
        report['steps'].extend(report['floating_analysis']['steps'])
        assert not w.windowIcon().isNull();report['icon_ok']=True
        icon_path=Path(__file__).resolve().parent/'assets/app_icon.ico';report['icon_sha256']=hashlib.sha256(icon_path.read_bytes()).hexdigest()
        w.tabs.setCurrentWidget(w.levels);w.plot.autoRange();app.processEvents()
        assert w.grab().save(str(path.with_suffix('.png')))
        forbidden=[m for m in sys.modules if m.startswith(('uvicorn','fastapi','PySide6.QtWebEngine','PySide6.QtWebView','webbrowser'))]
        assert not forbidden,forbidden
        assert len(w.findChildren(W.QTableWidget))>=3
        report.update(success=True,browser_modules=forbidden,grid_points=w.doc.result['diagnostics']['grid_points'],electron_ev=w.doc.result['electrons'][0]['energy_ev'],window_visible=w.isVisible(),screenshot=str(path.with_suffix('.png')),data_dir=str(user_data_dir()))
        w.save()
    except Exception:
        import traceback;report['error']=traceback.format_exc()
    finally:
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');w.force_close=True;w.close();app.quit()
    return 0 if report['success'] else 1

def shutdown_window(window):
    if window.doc.dirty:window.save()
    if window.job:
        window.cancel();return False
    if hasattr(window,'ai_panel') and not window.ai_panel.shutdown():
        return False
    window.force_close=True;window.close();return True

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--stop',action='store_true');parser.add_argument('--self-test');parser.add_argument('--sweep-export',nargs=2,metavar=('SOURCE','ZIP'));parser.add_argument('--version',action='version',version=VERSION)
    demo=parser.add_mutually_exclusive_group()
    demo.add_argument('--verify-demo-ai',metavar='NEW_FOLDER',help='一次公开量子阱的原生鼠标及真实DeepSeek验证')
    demo.add_argument('--verify-demo-ai-loopback',metavar='NEW_FOLDER',help='公开量子阱的原生鼠标及本机受控接口验证')
    args=parser.parse_args()
    if args.verify_demo_ai or args.verify_demo_ai_loopback:
        from native_app.demo_ai_verification import run_demo
        return run_demo(args.verify_demo_ai or args.verify_demo_ai_loopback,live=bool(args.verify_demo_ai))
    if args.sweep_export:
        from backend.app.design.sweep_export import cli
        return cli(*args.sweep_export)
    k=kernel()
    if args.stop:
        handle=k.OpenEventW(2,False,event_name())
        if handle:
            k.SetEvent(handle);k.CloseHandle(handle)
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                probe=k.OpenEventW(2,False,event_name())
                if not probe:return 0
                k.CloseHandle(probe);time.sleep(.1)
            return 2
        return 0
    from PySide6 import QtCore
    from native_app.window import create_app, MainWindow
    app=create_app();w=MainWindow(recovery_prompt=not bool(args.self_test));handle=k.CreateEventW(None,True,False,event_name())
    timer=QtCore.QTimer();timer.setInterval(200)
    def stop_check():
        if handle and k.WaitForSingleObject(handle,0)==0:
            # Preserve any changed document before installer-driven shutdown.
            shutdown_window(w)
    timer.timeout.connect(stop_check);timer.start();w.show()
    if args.self_test:
        result=[]
        QtCore.QTimer.singleShot(300,lambda:result.append(self_test(app,w,args.self_test)))
        app.exec();code=result[0] if result else 1
    else:code=app.exec()
    w.pool.waitForDone(5000)
    if handle:k.CloseHandle(handle)
    return code

if __name__=='__main__':
    try:sys.exit(main())
    except Exception:
        import traceback
        folder=user_data_dir();folder.mkdir(parents=True,exist_ok=True);log=folder/'desktop-error.log';log.write_text(traceback.format_exc(),encoding='utf-8')
        ctypes.windll.user32.MessageBoxW(None,'软件启动失败，详情已保存：'+str(log),'AI Epitaxy Designer',16)
        sys.exit(1)
