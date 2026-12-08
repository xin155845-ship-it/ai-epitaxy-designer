"""Desktop open/save routes for structures with linked calculations and views."""
from dataclasses import dataclass
import json
from pathlib import Path
import zipfile

from PySide6 import QtWidgets as W

from backend.app.figures.contracts import FigureProject, PlotSpec
from backend.app.figures.project_io import load_figure_project
from backend.app.fingerprints import digest, normalized_physics_key
from backend.app.runtime import user_data_dir
from backend.app.schemas import Project
from backend.app.storage.portable_workspace import MissingWorkspaceMembers, PortableWorkspace, read_workspace, write_workspace
from backend.app.storage.workspace_drafts import atomic_text
from native_app.workspace_context import active_context


@dataclass
class Binding:
    path: Path
    scan: object
    figure: object
    saved: PortableWorkspace
    recovered_from: Path | None = None


def source_document(owner):
    return owner.active_exploration() or owner.doc


def recent_files():
    try:
        items=json.loads((user_data_dir()/'recent-documents.json').read_text(encoding='utf-8'))
        return [Path(p) for p in items if isinstance(p,str)][:12] if isinstance(items,list) else []
    except (ValueError,OSError):
        return []


def remember(path):
    path=Path(path).resolve()
    items=[path]+[p for p in recent_files() if p!=path]
    try:atomic_text(user_data_dir()/'recent-documents.json',json.dumps([str(p) for p in items[:12]],ensure_ascii=False))
    except OSError:pass  # Failure to save recent paths does not undo a successful document save.


def recent_menu(owner,menu):
    menu.clear()
    for path in recent_files():
        action=menu.addAction(str(path))
        action.triggered.connect(lambda checked=False,p=path:owner.safe(lambda:owner.open_project_path(p)))
    if menu.isEmpty():menu.addAction('尚未打开文件').setEnabled(False)


def figure_relation(value,spec,assets):
    """Classify the actual plotted series, including imported and mixed sources."""
    source_hash=digest(value.model_dump(mode='json'))
    input_hash=normalized_physics_key(value) if isinstance(value,Project) else source_hash
    matches=[]
    for key in {series.data_id for series in spec.series}:
        asset=assets[key]
        scan_sources=[p for p in asset.provenance if p.startswith('扫描源结构=')]
        matches.append(('扫描源结构='+source_hash in scan_sources) if scan_sources else
                       asset.source_kind=='simulation' and 'input_hash='+input_hash in asset.provenance)
    return '当前结构' if all(matches) else '混合来源' if any(matches) else '独立图表'


def provenance_text(owner):
    value=source_document(owner)
    binding=getattr(value,'portable_binding',None)
    if binding is None:
        return '当前结构尚未关联便携项目包。使用“文件→保存便携项目包”选择要随结构保存的扫描和图表。'
    saved=binding.saved
    source=saved.value.model_dump(mode='json')
    source_hash=digest(source)
    lines=[f'项目包　{binding.path}',f'包中结构　{source["name"]}',f'结构快照　{source_hash}']
    if binding.recovered_from:
        lines.append(f'已恢复的原包　{binding.recovered_from}；首次保存将写入独立副本')
    if isinstance(saved.value,Project):
        lines.append(f'结构修订　{saved.value.revision}')
    lines.append('主结果　'+(saved.result['input_hash'] if saved.result else '仅保存结构'))
    if saved.sweep:
        frame=saved.sweep['frames'][saved.frame]
        options=saved.sweep['options']
        lines+=['','扫描　'+saved.sweep['input_snapshot']['name'],
                '扫描源　'+saved.sweep['source_hash']+('（包中结构）' if saved.sweep['source_hash']==source_hash else '（独立快照）'),
                f'保存帧　{saved.frame+1}/{len(saved.sweep["frames"])}　{options["parameter"]} = {frame["value"]}',
                '帧输入　'+(frame.get('input_hash') or '无有效结果')]
    if saved.figure:
        assets={a.id:a for a in saved.figure.assets}
        relation=figure_relation(saved.value,saved.figure.spec,assets)
        lines+=['','图表　'+saved.figure.spec.title+'（'+relation+'）']
        refs={series.data_id for series in saved.figure.spec.series}
        for asset in saved.figure.assets:
            if asset.id in refs:
                lines+=['数据　'+asset.name,'校验值　'+asset.content_hash,*map(str,asset.provenance)]
    return '\n'.join(lines)


def show_provenance(owner):
    dialog=W.QDialog(owner);dialog.setWindowTitle('项目包内的来源记录');dialog.resize(720,490)
    area=W.QPlainTextEdit();area.setReadOnly(True);area.setPlainText(provenance_text(owner))
    layout=W.QVBoxLayout(dialog);layout.addWidget(area)
    buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Close)
    buttons.rejected.connect(dialog.reject);layout.addWidget(buttons);dialog.exec()


def live(window):
    return window is not None and not getattr(window,'_analysis_closed',False) and window.isVisible()


def save_package(owner,path,scan=None,figure=None,*,prior=None):
    if prior and prior.recovered_from and Path(path).resolve()==prior.recovered_from.resolve():
        raise ValueError('请选择新的包名，以保留原始项目包。')
    context=active_context(owner)
    value=context.value
    saved=PortableWorkspace(value,context.result)
    if live(scan):
        if scan._work is not None:raise ValueError('请等待扫描完成或取消后再保存当前图集。')
        saved.sweep=scan.bundle
        saved.frame=scan.slider.value()
    elif prior and scan is prior.scan:
        saved.sweep,saved.frame=prior.saved.sweep,prior.saved.frame
    if live(figure):
        spec=PlotSpec.model_validate(figure.pending_data())
        saved.figure=FigureProject(name=spec.title,spec=spec,assets=list(figure.assets.values()))
        if figure_relation(value,spec,figure.assets)=='当前结构':
            saved.figure_origin=digest(value.model_dump(mode='json'))
    elif prior and figure is prior.figure:
        saved.figure,saved.figure_origin=prior.saved.figure,prior.saved.figure_origin
    write_workspace(path,saved)
    doc=source_document(owner)
    doc.portable_binding=Binding(Path(path),scan,figure,saved)
    if owner.active_exploration():
        doc._dirty=False
        doc.clear_draft()
    else:
        from backend.app.storage.recovery import clear_draft
        doc.dirty=False
        clear_draft(doc.session_id)
    owner.workspace_changed()
    remember(path)
    owner.statusBar().showMessage('已保存便携项目包：'+str(path),7000)
    return saved


def save_dialog(owner):
    context=active_context(owner)
    prior=getattr(source_document(owner),'portable_binding',None)
    dialog=W.QDialog(owner);dialog.setWindowTitle('保存便携项目包')
    form=W.QFormLayout(dialog)
    form.addRow('当前结构',W.QLabel(context.value.name))
    form.addRow('当前计算',W.QLabel('含完整有效结果' if context.result else '仅保存输入'))
    default_hash=digest(context.value.model_dump(mode='json'))
    scanbox=W.QComboBox();scanbox.addItem('不附加扫描',None)
    for scan in owner.performance_windows:
        bundle=getattr(scan,'bundle',None)
        if not live(scan) or not bundle or not bundle.get('frames') or scan._work:continue
        same=bundle['source_hash']==default_hash
        name=bundle['input_snapshot'].get('name','扫描')
        scanbox.addItem(f'{name} · 第{scan.slider.value()+1}帧 · '+('当前结构' if same else '其他结构快照'),scan)
        if same:scanbox.setCurrentIndex(scanbox.count()-1)
    figurebox=W.QComboBox();figurebox.addItem('不附加图表',None)
    for figure in owner.figure_windows:
        if not live(figure) or not figure.spec:continue
        relation=figure_relation(context.value,figure.spec,figure.assets)
        figurebox.addItem(figure.spec.title+' · '+relation,figure)
        if relation=='当前结构':figurebox.setCurrentIndex(figurebox.count()-1)
    # A saved attachment remains selectable even after its window is closed.
    for box,window,stored in ((scanbox,prior.scan,prior.saved.sweep),(figurebox,prior.figure,prior.saved.figure)) if prior else ():
        if stored is not None:
            i=box.findData(window) if live(window) else -1
            if i<0:
                box.addItem('保留包中上次保存的副本','saved')
                i=box.count()-1
            box.setCurrentIndex(i)
    form.addRow('扫描及当前帧',scanbox);form.addRow('图表及图内数据',figurebox)
    buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Save|W.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
    if not dialog.exec():return
    path,_=W.QFileDialog.getSaveFileName(owner,'保存便携项目包',str(prior.path) if prior else context.value.name+'.epiwork.zip','便携项目包 (*.epiwork.zip)')
    if not path:return
    if not path.lower().endswith('.epiwork.zip'):path+='.epiwork.zip'
    scan=scanbox.currentData();figure=figurebox.currentData()
    return save_package(owner,path,prior.scan if scan=='saved' else scan,prior.figure if figure=='saved' else figure,prior=prior)


def open_figure(owner,project):
    from native_app.figure_window import FigureWindow
    figure=FigureWindow(owner,project.assets,project)
    owner.figure_windows.append(figure);figure.show()
    return figure


def choose_replacements(owner,names):
    message=W.QMessageBox(owner)
    message.setWindowTitle('重新定位项目包文件')
    message.setText('项目包缺少以下文件：\n'+'\n'.join(names))
    message.setInformativeText('选择原始同名文件或包含这些文件的备份包。软件会逐项核对原清单的SHA-256。')
    files=message.addButton('选择同名文件…',W.QMessageBox.ButtonRole.ActionRole)
    backup=message.addButton('选择备份包…',W.QMessageBox.ButtonRole.ActionRole)
    message.addButton(W.QMessageBox.StandardButton.Cancel)
    message.exec()
    if message.clickedButton() is backup:
        path,_=W.QFileDialog.getOpenFileName(owner,'选择有效的备份项目包','','项目包 (*.zip)')
        return {name:path for name in names} if path else None
    if message.clickedButton() is not files:return None
    choices={}
    for name in names:
        path,_=W.QFileDialog.getOpenFileName(owner,'重新定位 '+name,'',f'原始文件 ({name})')
        if not path:return None
        choices[name]=path
    return choices


def open_package(owner,path):
    from native_app.model import Document
    from native_app.dialogs.band_sweep import BandSweepDialog
    from native_app.exploration_workspace import ExplorationWorkspace
    from native_app.figure_window import FigureWindow
    from native_app.workspace_context import ActiveWorkspaceContext
    recovered=False
    try:
        saved=read_workspace(path)
    except MissingWorkspaceMembers as error:
        choices=choose_replacements(owner,error.names)
        if choices is None:return
        saved=read_workspace(path,replacements=choices)
        recovered=True
    project=isinstance(saved.value,Project)
    scan=figure=None
    prior_children=set(owner.children())
    previous_doc=owner.doc
    previous_tab=owner.project_tabs.currentWidget()
    doc=None
    committed=False
    try:
        if project:
            doc=Document(saved.value)
            doc.result=saved.result
            identity=doc.session_id
        else:
            doc=ExplorationWorkspace(owner,saved.value)
            identity=doc.workspace_id
            if saved.result:
                doc.display_saved_result(saved.result)
                doc.tabs.setCurrentIndex(0)
                doc.plot.setTitle('能带与量子态 · 已保存的探索结果（未校准）',size='10pt')
        if saved.sweep:
            context=ActiveWorkspaceContext('project' if project else 'exploration',identity,saved.value,None)
            scan=BandSweepDialog(owner,context=context)
            scan.restore_bundle(saved.sweep,index=saved.frame)
        if saved.figure:
            figure=FigureWindow(owner,saved.figure.assets,saved.figure)
            figure.portable_origin=saved.figure_origin
        # A failed plot or scan must never discard the open document or its draft.
        if project:
            if not owner.confirm_leave():return
            owner.project_tabs.setCurrentIndex(0)
            owner.doc=doc
            owner.refresh()
        else:
            owner.exploration_windows.append(doc)
            owner.project_tabs.addTab(doc,saved.value.name)
            doc.changed.connect(owner.workspace_changed)
            owner.project_tabs.setCurrentWidget(doc)
            owner.show()
        if scan:
            owner.performance_windows.append(scan)
            scan.show()
        if figure:
            owner.figure_windows.append(figure)
            figure.show()
        destination=Path(path)
        if recovered:
            from uuid import uuid4
            destination=destination.with_name('已恢复-'+uuid4().hex[:12]+'.epiwork.zip')
        doc.portable_binding=Binding(destination,scan,figure,saved,Path(path) if recovered else None)
        committed=True
    finally:
        if not committed:
            if owner.doc is not previous_doc:
                owner.doc=previous_doc
                owner.refresh()
            if not project and doc in owner.exploration_windows:
                owner.project_tabs.removeTab(owner.project_tabs.indexOf(doc))
                owner.exploration_windows.remove(doc)
                doc.deleteLater()
            for window,collection in ((scan,owner.performance_windows),(figure,owner.figure_windows)):
                if window in collection:collection.remove(window)
            for child in set(owner.children())-prior_children:
                if isinstance(child,(BandSweepDialog,FigureWindow,ExplorationWorkspace)):
                    regions=owner.floating_ai.regions
                    regions.windows.pop(child,None)
                    for widget in child.findChildren(W.QWidget):
                        regions.widgets.pop(widget,None)
                    child.hide()
                    child.deleteLater()
            owner.project_tabs.setCurrentWidget(previous_tab)
    remember(path);owner.workspace_changed()
    status='已恢复便携项目包；Ctrl+S将写入独立副本：' if recovered else '已打开便携项目包：'
    owner.statusBar().showMessage(status+str(destination),7000)
    return doc


def open_archive(owner,path):
    path=Path(path)
    if path.name.lower().endswith('.epiwork.zip'):return open_package(owner,path)
    if path.name.lower().endswith('.epigrid.zip'):
        from native_app.dialogs.sweep_grid import SweepGridDialog
        dialog=SweepGridDialog.from_archive(owner,path)
        dialog.show()
    else:
        with zipfile.ZipFile(path) as archive:
            names=set(archive.namelist())
        if 'manifest.json' in names:return open_package(owner,path)
        if 'sweep.json' in names:
            from backend.app.design.sweep_export import load_sweep
            bundle=load_sweep(path)
            dialog=owner.scan_dialog();dialog.restore_bundle(bundle)
        elif names=={'figure.json'}:
            dialog=open_figure(owner,load_figure_project(path));dialog.file_path=str(path)
        else:raise ValueError('请选择便携项目包、能带扫描图集或科学绘图工程。')
    remember(path)
    return dialog
