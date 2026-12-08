"""Acceptance of the actual installer in an isolated workspace installation."""
import argparse
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
import winreg

ROOT=Path(__file__).resolve().parents[1]
RELEASE=json.loads((ROOT/'release.json').read_text(encoding='utf-8'))
QA=ROOT/('work/installer-v'+RELEASE['version'].replace('.',''))
INSTALL=QA/'安装验证'/'AI Epitaxy Designer'
DATA=QA/'user-data'
KEY=r'Software\Microsoft\Windows\CurrentVersion\Uninstall\{B7D11620-F216-46E4-8BE8-F538BCAD1205}_is1'
PRODUCTION_KEY=KEY
ISOLATED=False
GROUP=Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs/AI Epitaxy Designer'
SETUP=ROOT/'outputs'/RELEASE['installer_filename']
APP=INSTALL/'AI Epitaxy Designer.exe'

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verify_embedded_icon():
    """Check PE group-icon sizes when the existing build tool dependency exists."""
    try:
        import pefile
    except ImportError:
        return {'verified':False,'reason':'optional pefile build dependency unavailable'}
    source=(ROOT/'assets/app_icon.ico').read_bytes()
    reserved,kind,count=struct.unpack_from('<HHH',source)
    assert reserved==0 and kind==1 and count>0
    expected={(source[6+16*i] or 256,source[7+16*i] or 256) for i in range(count)}
    assert {(size,size) for size in (16,24,32,48,64,128,256)}<=expected
    with pefile.PE(str(APP),fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
        sizes=set()
        for resource in pe.DIRECTORY_ENTRY_RESOURCE.entries:
            if resource.id!=14: # RT_GROUP_ICON
                continue
            for group in resource.directory.entries:
                for language in group.directory.entries:
                    entry=language.data.struct
                    data=pe.get_data(entry.OffsetToData,entry.Size)
                    group_reserved,group_kind,group_count=struct.unpack_from('<HHH',data)
                    assert group_reserved==0 and group_kind==1
                    assert len(data)>=6+14*group_count
                    sizes.update((data[6+14*i] or 256,data[7+14*i] or 256) for i in range(group_count))
        assert expected<=sizes,'EXE is missing expected embedded icon sizes'
    return {'verified':True,'sizes':[list(size) for size in sorted(sizes)]}

def verify_selftest(result):
    assert all(result[key] is True for key in ('success','frozen','resources_ok','window_visible','icon_ok'))
    assert result['version']==RELEASE['version']
    assert result['ui']=='Qt Widgets' and result['browser_modules']==[]
    assert Path(result['data_dir']).resolve()==DATA.resolve()
    assert len(result['steps'])>=16 and all(isinstance(step,str) and step for step in result['steps'])
    ai=result['ai']
    assert ai['success'] is True and ai['cloud_credentials_verified'] is False
    assert ai['layers']==7 and ai['total_thickness_nm']==70 and ai['request_count']==4
    assert all(ai[k] is True for k in ('fill_success','cancel_discarded','stale_discarded','budget_blocked'))
    assert ai['pdf_pages']==[1,2] and 0<ai['research_solver_calls']<=8 and len(ai['steps'])>=6
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,6,0):
        catalog=result['catalog']
        assert catalog['success'] and catalog['entry_count']>=17 and catalog['quantum_demo_count']>=6
        assert catalog['public_sources']
        assert all(catalog[k] is True for k in ('unknown_preserved','unsupported_blocked','one_undo'))
        assert (QA/'structure-catalog.png').is_file()
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,7,0):
        upgrade=result['performance_upgrade']
        assert upgrade['success'] and upgrade['cloud_credentials_verified'] is False
        assert all(upgrade[k] is True for k in ('stream_before_completion','figure_hash_preserved','lasing_unavailable'))
        assert upgrade['request_count']==1 and len(upgrade['steps'])>=6
        for filename in ('scientific-workbench.png','api-quick-setup.png','ai-live-monitor.png','performance-analysis.png','scientific-figure.svg','scientific-figure.pdf','scientific-figure.png','scientific-figure.tiff','verified.epifig.zip'):
            assert (QA/filename).is_file(),filename
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,7,1):
        assert result['qt_version']=='6.11.3'
        generic=result['ai_generic']
        assert generic['success'] and generic['cloud_credentials_verified'] is False
        assert generic['repeat']==10 and generic['layers']==20 and generic['request_count']==1
        assert generic['unknown_values_preserved'] and generic['numerical_project_unchanged']
        for filename in ('ai-generic-blueprint.json','ai-generic-blueprint.png','ai-generic-preview.png','ai-generic-selftest.json'):
            assert (QA/filename).is_file(),filename
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,8,0):
        complete=result['ai_complete']
        assert complete['success'] and not complete['cloud_credentials_verified']
        assert complete['layers']==20 and complete['repeat']==10 and complete['request_count']==1
        assert all(complete[k] for k in ('explicit_values_preserved','missing_parameters_completed','editing_invalidates_result','material_save_reopen','numerical_project_unchanged'))
        for filename in ('ai-complete-preview.png','ai-complete-result.png','complete.epiexplore.json','complete-result.json','complete-result.csv','complete-result.png','complete-result.svg','ai-complete-selftest.json'):
            assert (QA/filename).is_file(),filename
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,8,1):
        assert result['ai_complete']['ordinary_file_open'] and result['ai_complete']['opened_project_recalculated']
        assert (QA/'opened-exploration.png').is_file()
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,9,0):
        prediction=result['device_prediction']
        assert prediction['success'] and prediction['request_count']==1 and not prediction['cloud_credentials_verified']
        assert all(prediction[k] for k in ('stream_before_completion','visible_project_context','stale_export_blocked','original_project_preserved'))
        assert prediction['main_workspace_layers']==20
        for filename in ('main-structure-ai-button.png','prediction-live-monitor.png','ai-device-prediction.json','ai-device-prediction.png','prediction-selftest.json'):
            assert (QA/filename).is_file(),filename
    import zipfile
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,11,0):
        sweep=result['sweep_upgrade']
        assert sweep['success'] and all(sweep[k] for k in ('playback','export_child','full_collection_reopened','source_unchanged','offline_report'))
        assert sweep['ui_font_point_size']==9 and sweep['ui_timer_ticks_during_export']>3
        with zipfile.ZipFile(QA/'sweep-upgrade/verified-band-collection.zip') as z:
            assert 'animation.gif' in z.namelist() and len([n for n in z.namelist() if n.endswith('.png')])==3
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,12,0):
        floating=result['floating_analysis']
        assert floating['success'] and floating['cloud_credentials_verified'] is False and floating['request_count']==0
        assert all(floating[key] is True for key in ('drag_without_submit','no_runtime_confirmation','readonly_request','bound_context','source_unchanged','cleanup'))
        assert [region['key'] for region in floating['regions']]==['structure','bands','sweep','figure']
        assert all(region['snapshot_bound'] and region['autostart'] and region['readonly_request'] for region in floating['regions'])
        assert not floating['message_boxes']
        folder=QA/'floating-analysis'
        assert json.loads((folder/'floating-selftest.json').read_text(encoding='utf-8'))['success']
        for region in ('structure','bands','sweep','figure'):
            for suffix in ('.png','-analysis.png'):
                assert (folder/('floating-'+region+suffix)).read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
            exported=json.loads((folder/('floating-'+region+'-analysis.json')).read_text(encoding='utf-8'))
            assert exported['context']['analysis_region']['key']==region and exported['sent_request']['system_prompt']
        for filename in ('floating-request-data.png','floating-request-prompt.png'):
            assert (folder/filename).read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    if tuple(map(int, RELEASE['version'].split('.'))) >= (0, 13, 0):
        grid = result['sweep_upgrade']['scan_workspace_v013']
        assert grid['succeeded'] and grid['difference_figure'] and grid['grid_reopened']
        assert grid['selected'] == 3 and grid['grid_points'] == 4 and grid['cloud_requests'] == 0
        portable = result['portable_workspace_v013']
        assert portable['success'] and portable['cloud_requests'] == 0
        for key, layers in (('project', 3), ('exploration', 20)):
            case = portable[key]
            assert case['layers'] == layers and case['reopened'] and case['recomputed']
    if tuple(map(int, RELEASE['version'].split('.'))) >= (0, 13, 1):
        quick = result['one_sentence']
        assert quick['success'] and quick['frozen'] and quick['loopback_requests'] == 1
        assert quick['cloud_requests'] == 0 and quick['provider_status'] == 503
        cases = {case['name']: case for case in quick['cases']}
        assert cases['superlattice-offline']['layers'] == 20
        for name in ('dfb-offline', 'dfb-http503'):
            case = cases[name]
            assert case['automatic_calculation'] and case['original_preserved']
            assert case['well_layers'] == 8 and case['layers'] == 22 and case['grating_layers'] >= 1
    with zipfile.ZipFile(QA/'ai-report.zip') as archive:
        assert {'report.docx','electrostatics.csv','subbands.csv','research.json','sources.json','history.json'}<=set(archive.namelist())
    sp=result['self_consistent']
    assert sp['converged'] is True and sp['numerically_verified'] is True and sp['iterations']>0
    assert math.isfinite(sp['sheet_density_cm2']) and sp['sheet_density_cm2']>0
    assert math.isfinite(sp['gauss_error_c_m2'])
    installed_icon=INSTALL/'_internal/assets/app_icon.ico'
    assert installed_icon.is_file() and (INSTALL/'_internal/assets/app_icon.png').is_file()
    assert result['icon_sha256']==sha256(installed_icon)==sha256(ROOT/'assets/app_icon.ico')
    for filename in ('installed-selftest.png','comparison.png','self-consistent-density.png','self-consistent-field.png','self-consistent-potential.png','self-consistent-convergence.png','ai-structure.png','ai-pdf-sources.png','ai-research.png'):
        path=QA/filename
        assert path.is_file() and path.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'),filename

def env():
    e=os.environ.copy();e['EPITAXY_DATA_DIR']=str(DATA)
    e.pop('EPITAXY_DB',None);e.pop('PYTHONHOME',None);e.pop('PYTHONPATH',None)
    e['PATH']=str(Path(os.environ['WINDIR'])/'System32')+';'+os.environ['WINDIR']
    return e

def run(command,**kw):
    kw.setdefault('timeout', 150)
    return subprocess.run([str(x) for x in command],cwd=QA,env=env(),creationflags=subprocess.CREATE_NO_WINDOW,check=True,**kw)

def key_exists():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,KEY):return True
    except FileNotFoundError:return False

def production_installation():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,PRODUCTION_KEY) as k:
            values={}
            for i in range(winreg.QueryInfoKey(k)[1]):
                name,value,kind=winreg.EnumValue(k,i);values[name]=[value,kind]
        location=Path(values['InstallLocation'][0])
        values['executable_sha256']=sha256(location/'AI Epitaxy Designer.exe')
        return values
    except FileNotFoundError:return None

def native_window_for(pid):
    """Only accept a visible native window owned by the newly launched EXE."""
    user32=ctypes.WinDLL('user32')
    callback_type=ctypes.WINFUNCTYPE(ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p)
    user32.EnumWindows.argtypes=[callback_type,ctypes.c_void_p]
    user32.GetWindowThreadProcessId.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)]
    user32.IsWindowVisible.argtypes=[ctypes.c_void_p]
    user32.GetWindowTextW.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_int]
    found=False
    @callback_type
    def visit(hwnd,_):
        nonlocal found
        owner=ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value==pid and user32.IsWindowVisible(hwnd):
            title=ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd,title,len(title))
            if title.value=='AI能带与外延结构设计平台 · 桌面版':
                found=True
                return 0
        return 1
    user32.EnumWindows(visit,None)
    return found

def install(resume=False,reinstall=False):
    QA.mkdir(parents=True,exist_ok=True)
    original=production_installation() if ISOLATED else None
    if ISOLATED:(QA/'production-before.json').write_text(json.dumps(original,ensure_ascii=False,indent=2),encoding='utf-8')
    if resume or reinstall:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,KEY) as k:
            location=Path(winreg.QueryValueEx(k,'InstallLocation')[0])
        assert location.resolve()==INSTALL.resolve(),'Refusing to touch an unrelated installation'
        assert 'Installation process succeeded' in (QA/'install.log').read_text(encoding='utf-8-sig')
    else:
        assert not key_exists(),'Existing real installation found; acceptance will not overwrite it'
        assert not APP.exists(),'Acceptance target already contains an app'
    if not resume or reinstall:
        run([SETUP,'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/CURRENTUSER','/DIR='+str(INSTALL),'/LOG='+str(QA/'install.log')]+(['/ISOLATEDQA=1'] if ISOLATED else []))
    assert APP.is_file() and (INSTALL/'unins000.exe').is_file()
    assert key_exists();assert len(list(GROUP.glob('*.lnk')))>=2
    assert (INSTALL/'THIRD_PARTY_NOTICES.txt').is_file()
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,6,0):
        assert (INSTALL/'_internal/data/structures/catalog.json').is_file()
    if tuple(map(int,RELEASE['version'].split('.'))) >= (0,7,0):
        assert (INSTALL/'_internal/data/ai/provider-presets.json').is_file()
    assert not (INSTALL/'_internal/frontend').exists() and not (INSTALL/'_internal/icuuc.dll').exists()
    assert not list((INSTALL/'_internal').rglob('*WebEngine*'))
    embedded_icon=verify_embedded_icon()
    # A resumed verification must not mistake an old self-test for this run.
    for filename in ('installed-selftest.json','installed.json','uninstalled.json'):
        (QA/filename).unlink(missing_ok=True)
    # This run exercises all desktop workflows, including rendering and child exports.
    run([APP,'--self-test',QA/'installed-selftest.json'], timeout=420)
    result=json.loads((QA/'installed-selftest.json').read_text(encoding='utf-8'))
    verify_selftest(result)
    gui=subprocess.Popen([str(APP)],cwd=QA,env=env(),creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    native=False
    for _ in range(100):
        if native_window_for(gui.pid):native=True;break
        time.sleep(.1)
    assert native,'Full native desktop window was not created'
    run([APP,'--stop']);gui.wait(timeout=25);assert gui.returncode==0
    (DATA/'preserve-on-uninstall.txt').write_text('acceptance data must survive uninstall',encoding='utf-8')
    state={'ok':True,'installation_verified':True,'version':RELEASE['version'],'installer_sha256':sha256(SETUP),'installation':str(INSTALL),'data':str(DATA),'native_window_verified':native,'installed_icon_verified':True,'icon_sha256':result['icon_sha256'],'embedded_icon':embedded_icon,'selftest':result,'shortcuts':len(list(GROUP.glob('*.lnk')))}
    if ISOLATED:assert production_installation()==original,'Existing installation changed'
    state['isolated_identity']=ISOLATED;state['existing_installation_unchanged']=ISOLATED
    (QA/'installed.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Actual EXE installer: install, registry, shortcuts, frozen calculation, full native desktop and no browser modules verified.')

def uninstall():
    state=json.loads((QA/'installed.json').read_text(encoding='utf-8'))
    assert Path(state['installation']).resolve()==INSTALL.resolve()
    assert state['ok'] is True and state['installation_verified'] is True and state['version']==RELEASE['version']
    assert INSTALL.resolve().is_relative_to((ROOT/'work').resolve())
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,KEY) as k:
        assert Path(winreg.QueryValueEx(k,'InstallLocation')[0]).resolve()==INSTALL.resolve(),'Refusing to uninstall an unrelated installation'
    run([APP,'--stop'])
    run([INSTALL/'unins000.exe','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/LOG='+str(QA/'uninstall.log')])
    for _ in range(100):
        if not APP.exists():break
        time.sleep(.1)
    assert not APP.exists() and not key_exists() and not GROUP.exists()
    assert (DATA/'preserve-on-uninstall.txt').exists() and (DATA/'projects.sqlite3').exists()
    with __import__('sqlite3').connect(DATA/'projects.sqlite3') as db:
        saved=db.execute('SELECT COUNT(*) FROM projects').fetchone()[0]
    assert saved>0
    if ISOLATED:assert production_installation()==json.loads((QA/'production-before.json').read_text(encoding='utf-8'))
    (QA/'uninstalled.json').write_text(json.dumps({'ok':True,'version':RELEASE['version'],'installation':str(INSTALL),'application_removed':True,'registry_removed':True,'shortcuts_removed':True,'user_data_preserved':True,'projects_preserved':saved},ensure_ascii=False,indent=2),encoding='utf-8')
    print('Actual EXE uninstaller: application/registry/shortcuts removed; user projects retained:',saved)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['install','uninstall']);p.add_argument('--isolated',action='store_true',help='Use the QA registry identity and shortcut group, preserving the real installation');p.add_argument('--resume',action='store_true');p.add_argument('--reinstall',action='store_true',help='Reinstall only the registry-verified isolated QA location');p.add_argument('--setup',type=Path);p.add_argument('--qa-dir',type=Path);a=p.parse_args()
    if a.isolated:
        ISOLATED=True;KEY=r'Software\Microsoft\Windows\CurrentVersion\Uninstall\{0D1597BD-3219-4AA8-9373-BFC788BA77C0}_is1';GROUP=GROUP.with_name('AI Epitaxy Designer QA')
    if a.setup:SETUP=a.setup.resolve()
    if a.qa_dir:QA=a.qa_dir.resolve()
    if not QA.resolve().is_relative_to((ROOT/'work').resolve()):raise SystemExit('验收目录必须位于本工作区work内')
    INSTALL=QA/'安装验证'/'AI Epitaxy Designer';DATA=QA/'user-data';APP=INSTALL/'AI Epitaxy Designer.exe'
    install(a.resume,a.reinstall) if a.action=='install' else uninstall()
