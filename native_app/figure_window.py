"""Native scientific workbench: immutable data, editable specs and local rendering."""
import csv
from pathlib import Path
from PySide6 import QtCore as C,QtWidgets as W
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg,NavigationToolbar2QT
from backend.app.figures.contracts import PlotSpec,PlotSeries,FigureProject
from backend.app.figures.render import render_figure,export_figure
from backend.app.figures.project_io import save_figure_project,load_figure_project
from backend.app.figures.assistant import propose_plot,validate_plot,asset_summary
from backend.app.ai.providers import AIClient
from native_app.workers import Work


class FigureWindow(W.QMainWindow):
    def __init__(self,window,assets,project=None):
        super().__init__(window);self.owner=window;self.assets={a.id:a for a in assets};self.spec=project.spec if project else None
        self._history=[];self._future=[];self.file_path=None;self._saved=None;self.force_close=False;self._pool=C.QThreadPool(self);self._pool.setMaxThreadCount(1);self._work=None;self._retired=[];self._closing=False
        self._syncing=True;self._curve_drafts={};self._axis_drafts={};self._editing_curve=None;self._editing_axis=None
        self._drain=C.QTimer(self);self._drain.setInterval(30);self._drain.timeout.connect(self._finish_close)
        from uuid import uuid4
        from backend.app.storage.workspace_drafts import directory
        self._draft_path=directory()/(uuid4().hex+'.epifig.zip')
        self._draft_timer=C.QTimer(self);self._draft_timer.setSingleShot(True);self._draft_timer.setInterval(1800);self._draft_timer.timeout.connect(self.save_draft)
        self.setWindowTitle('科学绘图工作台[*]');self.resize(1360,900)
        if hasattr(window,'floating_ai'):
            from native_app.analysis_regions import register_figure
            register_figure(window.floating_ai,self)
        body=W.QWidget();self.setCentralWidget(body);layout=W.QHBoxLayout(body)
        left=W.QWidget();form=W.QVBoxLayout(left);scroll=W.QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(left);scroll.setMinimumWidth(290);scroll.setMaximumWidth(350);layout.addWidget(scroll)
        form.addWidget(W.QLabel('图层 · 选择曲线后编辑属性'))
        self.curves=W.QListWidget();self.curves.setMaximumHeight(120);form.addWidget(self.curves)
        sections=W.QTabWidget();form.addWidget(sections,1)
        data_page=W.QWidget();data_form=W.QVBoxLayout(data_page);sections.addTab(data_page,'数据')
        self.data_list=W.QListWidget();self.data_list.setMaximumHeight(150);data_form.addWidget(self.data_list)
        xy=W.QFormLayout();self.x=W.QComboBox();self.y=W.QComboBox();self.y.setEditable(False)
        self.kind=W.QComboBox();self.kind.addItems(['line','scatter','errorbar','heatmap','band_diagram'])
        self.error=W.QComboBox();self.z=W.QComboBox();self.panel=W.QSpinBox();self.panel.setRange(1,9)
        for label,widget in [('横轴列',self.x),('纵轴列',self.y),('图形',self.kind),('误差列',self.error),('热图值列',self.z),('子图编号',self.panel)]:xy.addRow(label,widget)
        data_form.addLayout(xy)
        add=W.QPushButton('添加曲线到当前图');add.clicked.connect(self.add_series);data_form.addWidget(add);data_form.addStretch()
        style_page=W.QWidget();style_form=W.QVBoxLayout(style_page);sections.addTab(style_page,'属性')
        self.title=W.QLineEdit('能带结构');style_form.addWidget(W.QLabel('图表标题'));style_form.addWidget(self.title)
        self.columns=W.QSpinBox();self.columns.setRange(1,3);self.columns.setValue(1)
        self.xlog=W.QCheckBox('横轴对数');self.ylog=W.QCheckBox('纵轴对数');row=W.QHBoxLayout();row.addWidget(self.xlog);row.addWidget(self.ylog);style_form.addLayout(row)
        row=W.QHBoxLayout();row.addWidget(W.QLabel('子图列数'));row.addWidget(self.columns);style_form.addLayout(row)
        ai_page=W.QWidget();ai_form=W.QVBoxLayout(ai_page);sections.addTab(ai_page,'AI绘图')
        self.prompt=W.QPlainTextEdit();self.prompt.setPlaceholderText('例如：把所选能带数据画成上下两个子图，使用论文风格图例。');self.prompt.setMaximumHeight(150);ai_form.addWidget(self.prompt)
        self.ai=W.QPushButton('AI一键绘图');self.ai.setProperty('role','primary');self.ai.clicked.connect(self.ai_plot)
        self.appearance=W.QCheckBox('仅优化外观，保持数据与坐标范围');self.appearance.setChecked(True);ai_form.addWidget(self.appearance);ai_form.addWidget(self.ai)
        explanation=W.QLabel('AI只接收列名、单位与来源摘要。生成后先预览，确认才采用；坐标由本机真实数据提供。');explanation.setWordWrap(True);ai_form.addWidget(explanation);ai_form.addStretch()
        from native_app.figure_inspector import install_inspector
        install_inspector(self,style_form);style_form.addStretch();sections.setCurrentIndex(1)
        row=W.QHBoxLayout()
        for text,fn in [('应用设置',self.draw_spec),('删除曲线',self.remove_series),('撤销',self.undo),('重做',self.redo)]:
            b=W.QPushButton(text);b.clicked.connect(lambda checked=False,f=fn:self.safe(f));row.addWidget(b)
        form.addLayout(row)
        self.note=W.QLabel('所选数据为独立快照。图表工程可离线复现。');self.note.setWordWrap(True);form.addWidget(self.note)
        right=W.QWidget();rl=W.QVBoxLayout(right);layout.addWidget(right,1)
        from matplotlib.figure import Figure
        from native_app.figure_viewport import FigureViewport
        self.canvas=FigureCanvasQTAgg(Figure());self.toolbar=NavigationToolbar2QT(self.canvas,self);self.toolbar.setIconSize(C.QSize(18,18));rl.addWidget(self.toolbar);self.viewport=FigureViewport(self.canvas);rl.addWidget(self.viewport,1)
        self.canvas.mpl_connect('pick_event',self.pick_curve);self.canvas.mpl_connect('button_press_event',self.pick_axis)
        menu=self.menuBar().addMenu('图表工程')
        menu.addAction('导入CSV数值表…',self.import_csv)
        menu.addAction('加入当前计算结果快照',self.add_current_result)
        menu.addAction('恢复图表副本…',self.recover_dialog)
        menu.addAction('导出完整复现包…',self.repro_dialog)
        for text,fn in [('保存图表工程…',self.save_dialog),('打开图表工程…',self.open_dialog),('导出SVG/PDF/PNG/TIFF…',self.export_dialog),('导出原始数据CSV…',self.export_data_dialog)]:menu.addAction(text,fn)
        self.data_list.currentRowChanged.connect(self.select_data)
        self._reload_data()
        if self.spec:self._restore_controls();self.render(self.spec)
        elif assets:
            a=assets[0];fields=[c.key for c in a.columns]
            ys=[k for k in fields if k!='z_nm'] if 'z_nm' in fields else fields[1:2]
            self.spec=PlotSpec(title=self.title.text(),series=[PlotSeries(data_id=a.id,x=fields[0],y=k,label=k) for k in ys]);self._restore_controls();self.render(self.spec)
        self._saved=self.document_fingerprint()
        self._syncing=False
        for widget in [self.title,self.caption,self.series_label,*self.axis_fields.values()]:widget.textChanged.connect(self.controls_changed)
        for widget in [self.width_mm,self.height_mm,self.export_dpi,self.font_size,self.columns,self.series_width,self.marker_size]:widget.valueChanged.connect(self.controls_changed)
        for widget in [self.xlog,self.ylog,self.grid_check,self.legend_check,self.series_visible,self.share_x,self.share_y]:widget.toggled.connect(self.controls_changed)
        for widget in [self.font_family,self.series_color,self.series_style,self.series_marker]:widget.currentIndexChanged.connect(self.controls_changed)

    def pick_curve(self,event):
        index=getattr(event.artist,'_epitaxy_series_index',None)
        if index is not None:self.curves.setCurrentRow(index);self.inspector_tabs.setCurrentIndex(0)

    def pick_axis(self,event):
        panel=getattr(event.inaxes,'_epitaxy_panel',None)
        if event.dblclick and panel is not None:self.axis_panel.setValue(panel+1);self.inspector_tabs.setCurrentIndex(2)

    def add_annotation(self):
        if not self.spec:raise ValueError('请先添加曲线')
        data=self.pending_data();data['annotations'].append(dict(panel=self.annotation_panel.value()-1,kind=self.annotation_kind.currentData(),x=float(self.annotation_x.text()),y=float(self.annotation_y.text()),text=self.annotation_text.text()));self.apply_spec(PlotSpec.model_validate(data))

    def remove_annotation(self):
        index=self.annotation_list.currentRow()
        if index>=0 and self.spec:
            data=self.pending_data();data['annotations'].pop(index);self.apply_spec(PlotSpec.model_validate(data))

    def document_fingerprint(self):
        from backend.app.fingerprints import digest
        return digest({'spec':self.spec.model_dump(mode='json') if self.spec else None,'assets':sorted(self.assets)})

    @property
    def dirty(self):
        if self.document_fingerprint()!=self._saved:return True
        if self.spec and not self._syncing:
            try:return PlotSpec.model_validate(self.pending_data())!=self.spec
            except ValueError:return True
        return False

    def controls_changed(self,*args):
        if not self._syncing:self.update_dirty()

    def capture_controls(self):
        if self._syncing or not self.spec:return
        if self._editing_curve is not None and self._editing_curve<len(self.spec.series):
            self._curve_drafts[self._editing_curve]=dict(label=self.series_label.text(),color=self.series_color.currentData(),linestyle=self.series_style.currentData(),linewidth=self.series_width.value(),visible=self.series_visible.isChecked(),marker=self.series_marker.currentData(),marker_size=self.marker_size.value())
        if self._editing_axis is not None:self._axis_drafts[self._editing_axis]={k:w.text() for k,w in self.axis_fields.items()}

    def pending_data(self):
        self.capture_controls();data=self.spec.model_dump()
        data.update(title=self.title.text(),columns=self.columns.value(),x_scale='log' if self.xlog.isChecked() else 'linear',y_scale='log' if self.ylog.isChecked() else 'linear',width_mm=self.width_mm.value(),height_mm=self.height_mm.value(),dpi=self.export_dpi.value(),font=self.font_family.currentText(),font_size=self.font_size.value(),grid=self.grid_check.isChecked(),legend=self.legend_check.isChecked(),caption=self.caption.text())
        data.update(share_x=self.share_x.isChecked(),share_y=self.share_y.isChecked())
        for index,fields in self._curve_drafts.items():
            if index<len(data['series']):data['series'][index].update(fields)
        for panel,fields in self._axis_drafts.items():
            data['axes']=[a for a in data['axes'] if a['panel']!=panel]
            if any(value.strip() for value in fields.values()):
                axis={'panel':panel}
                for key,value in fields.items():axis[key]=value if key.endswith('label') else float(value) if value.strip() else None
                data['axes'].append(axis)
        return data

    def edit_fingerprint(self):
        from backend.app.fingerprints import digest
        try:pending=self.pending_data() if self.spec else None
        except ValueError:pending={'invalid_axis':self._axis_drafts,'curve':self._curve_drafts,'title':self.title.text()}
        return digest({'document':self.document_fingerprint(),'pending':pending})

    def commit_controls(self):
        if self.spec:
            pending=PlotSpec.model_validate(self.pending_data())
            if pending!=self.spec:self.apply_spec(pending)

    def update_dirty(self):
        self.setWindowModified(self.dirty)
        if self.dirty:self._draft_timer.start()

    def save_draft(self):
        if self.dirty and self.spec:
            try:
                self._draft_path.parent.mkdir(parents=True,exist_ok=True)
                pending=PlotSpec.model_validate(self.pending_data())
                save_figure_project(FigureProject(name=pending.title or '科学绘图',spec=pending,assets=list(self.assets.values())),self._draft_path)
            except (ValueError,OSError):self.note.setText('图表恢复副本写入失败，请手动保存工程。')

    def recover_dialog(self):
        from backend.app.storage.workspace_drafts import directory
        paths=sorted(directory().glob('*.epifig.zip'),key=lambda p:p.stat().st_mtime,reverse=True)
        if not paths:self.note.setText('尚无图表恢复副本');return
        labels=[p.stem+' · '+str(p.stat().st_size)+'B' for p in paths]
        label,ok=W.QInputDialog.getItem(self,'恢复图表副本','恢复为新工程，原件保持不变',labels,0,False)
        if ok and self.confirm_discard():
            def load():
                self.load_project(paths[labels.index(label)]);self.file_path=None;self._saved=None;self.update_dirty()
            self.safe(load)

    def repro_dialog(self):
        path,_=W.QFileDialog.getSaveFileName(self,'导出完整复现包','','复现包 (*.zip)')
        if not path:return
        def save():
            from backend.app.figures.reproducibility import export_reproduction
            if not self.spec:raise ValueError('请先添加图表')
            self.commit_controls()
            export_reproduction(FigureProject(name=self.spec.title or '科学绘图',spec=self.spec,assets=list(self.assets.values())),path)
            self.note.setText('已导出：完整数据CSV、图表规格、来源、单位、数据哈希及可重开的工程。')
        self.safe(save)

    def _reload_data(self):
        self.data_list.clear()
        for a in self.assets.values():
            item=W.QListWidgetItem(a.name);item.setData(C.Qt.ItemDataRole.UserRole,a.id);item.setCheckState(C.Qt.CheckState.Checked);self.data_list.addItem(item)
        if self.data_list.count():self.data_list.setCurrentRow(0)

    def selected_assets(self):
        return {self.data_list.item(i).data(C.Qt.ItemDataRole.UserRole):self.assets[self.data_list.item(i).data(C.Qt.ItemDataRole.UserRole)] for i in range(self.data_list.count()) if self.data_list.item(i).checkState()==C.Qt.CheckState.Checked}

    def import_csv(self):
        path,_=W.QFileDialog.getOpenFileName(self,'导入CSV数值表','','CSV (*.csv)')
        if not path:return
        def load():
            from backend.app.figures.assets import asset_from_table
            with Path(path).open(encoding='utf-8-sig',newline='') as stream:headers=next(csv.reader(stream),[])
            if not 2<=len(headers)<=64:raise ValueError('请选择2～64列的CSV数值表')
            dialog=W.QDialog(self);dialog.setWindowTitle('选择数据列及单位');layout=W.QVBoxLayout(dialog)
            layout.addWidget(W.QLabel('勾选需要导入的列；未知单位可选择1。空单元格保留为缺失值。'))
            form=W.QFormLayout();layout.addLayout(form);controls={}
            from backend.app.figures.contracts import Column
            for key in headers:
                check=W.QCheckBox(key);check.setChecked(True);combo=W.QComboBox();combo.addItems(Column.model_fields['unit'].annotation.__args__);combo.setCurrentText('1')
                role=W.QComboBox();role.addItem('普通数值',None)
                for other in headers:
                    if other!=key:role.addItem('作为 '+other+' 的误差',other)
                row=W.QHBoxLayout();row.addWidget(combo);row.addWidget(role);form.addRow(check,row);controls[key]=(check,combo,role)
            basis=W.QLineEdit();basis.setPlaceholderText('选误差列时必填：例如仪器标准不确定度；不要将普通数据列冒充误差');form.addRow('误差依据',basis)
            buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec()!=W.QDialog.DialogCode.Accepted:return
            mapping={k:{'unit':combo.currentText(),'role':'uncertainty' if role.currentData() else 'value','uncertainty_for':role.currentData(),'uncertainty_basis':basis.text().strip() or None} for k,(check,combo,role) in controls.items() if check.isChecked()}
            a=asset_from_table(path,mapping,{});self.add_asset(a)
        self.safe(load)

    def add_asset(self,a):
        if len(self.assets)>=32 and a.id not in self.assets:raise ValueError('一个图表工程最多32个数据快照')
        self.assets[a.id]=a;self._reload_data();self.data_list.setCurrentRow(list(self.assets).index(a.id))
        if not self.spec:
            fields=[c.key for c in a.columns];self.apply_spec(PlotSpec(title=a.name,series=[PlotSeries(data_id=a.id,x=fields[0],y=fields[1])]))
        self.update_dirty()

    def add_current_result(self):
        def load():
            if self.owner is None:raise ValueError('请先在主窗口完成有效计算')
            from native_app.workspace_context import figure_assets
            assets=figure_assets(self.owner)
            if not assets:raise ValueError('请先在当前项目完成有效计算')
            for a in assets:self.add_asset(a)
        self.safe(load)

    def select_data(self,*args):
        item=self.data_list.currentItem()
        if not item:return
        a=self.assets[item.data(C.Qt.ItemDataRole.UserRole)]
        for combo in (self.x,self.y,self.error,self.z):combo.clear()
        for c in a.columns:
            for combo in (self.x,self.y):combo.addItem(c.key+' ('+c.unit+')',c.key)
        for combo in (self.error,self.z):
            combo.addItem('未指定',None)
            for c in a.columns:combo.addItem(c.key+' ('+c.unit+')',c.key)
        if self.y.count()>1:self.y.setCurrentIndex(1)

    def render(self,spec,figure=None):
        figure=figure if figure is not None else render_figure(spec,self.assets)
        old=self.canvas.figure;old.clear();self.canvas.figure=figure;figure.set_canvas(self.canvas);self.viewport.fit(spec.width_mm,spec.height_mm);self.canvas.draw()
        self.toolbar.update()
        meta=figure.epitaxy_metadata
        self.note.setText(('字体替代：'+meta['resolved_font']+'。\n' if meta['font_substituted'] else '')+'图中每个点来自所选数据；缺失值保留为空。工程保存后可离线复现。')
        selected=self.curves.currentRow();blocked=self.curves.blockSignals(True);self.curves.clear()
        for s in spec.series:self.curves.addItem(f'子图{s.panel+1}：{s.label or s.y} · {s.kind}')
        self.curves.blockSignals(blocked);self.curves.setCurrentRow(max(0,min(selected,len(spec.series)-1)))

    def _restore_controls(self):
        self.title.setText(self.spec.title);self.xlog.setChecked(self.spec.x_scale=='log');self.ylog.setChecked(self.spec.y_scale=='log');self.columns.setValue(self.spec.columns)
        self.width_mm.setValue(self.spec.width_mm);self.height_mm.setValue(self.spec.height_mm);self.export_dpi.setValue(self.spec.dpi)
        self.font_family.setCurrentText(self.spec.font);self.font_size.setValue(self.spec.font_size);self.grid_check.setChecked(self.spec.grid);self.legend_check.setChecked(self.spec.legend);self.caption.setText(self.spec.caption)
        self.share_x.setChecked(self.spec.share_x);self.share_y.setChecked(self.spec.share_y)
        self.annotation_list.clear()
        for annotation in self.spec.annotations:self.annotation_list.addItem(f'子图{annotation.panel+1} · {annotation.kind} · {annotation.text}')
        self.select_axis()

    def apply_spec(self,spec):
        prepared=render_figure(spec,self.assets)
        self._syncing=True
        try:
            self.render(spec,prepared)
            if self.spec:self._history.append(self.spec.model_copy(deep=True));self._history=self._history[-30:]
            self._future.clear();self.spec=spec;self._curve_drafts.clear();self._axis_drafts.clear();self._restore_controls();self.select_curve(self.curves.currentRow())
        finally:self._syncing=False
        self.update_dirty()

    def draw_spec(self):
        try:
            if not self.spec:raise ValueError('请先添加数据曲线')
            spec=PlotSpec.model_validate(self.pending_data())
            self.apply_spec(spec);return True
        except Exception as error:self.note.setText(str(error));return False

    def add_series(self):
        try:
            item=self.data_list.currentItem()
            if not item:raise ValueError('请先选择数据')
            s=PlotSeries(data_id=item.data(C.Qt.ItemDataRole.UserRole),x=self.x.currentData(),y=self.y.currentData(),error=self.error.currentData(),z=self.z.currentData(),kind=self.kind.currentText(),panel=self.panel.value()-1)
            self.apply_spec(PlotSpec.model_validate((self.spec.model_dump() if self.spec else {})|{'series':([*self.spec.series,s] if self.spec else [s])}))
        except Exception as error:self.note.setText(str(error))

    def remove_series(self):
        if not self.spec or len(self.spec.series)<=1:return
        index=self.curves.currentRow()
        if index<0:return
        data=self.pending_data();data['series'].pop(index);panels={s['panel'] for s in data['series']};data['axes']=[a for a in data['axes'] if a['panel'] in panels];data['annotations']=[a for a in data['annotations'] if a['panel'] in panels]
        self.apply_spec(PlotSpec.model_validate(data))

    def undo(self):
        if not self.spec:return
        try:pending=PlotSpec.model_validate(self.pending_data())!=self.spec
        except ValueError:pending=True
        if pending:self.restore_view();return
        if self._history:self._future.append(self.spec);self.spec=self._history.pop();self.restore_view()

    def redo(self):
        if self._future:self._history.append(self.spec);self.spec=self._future.pop();self.restore_view()

    def restore_view(self):
        self._syncing=True
        try:self._curve_drafts.clear();self._axis_drafts.clear();self._restore_controls();self.render(self.spec);self.select_curve(self.curves.currentRow())
        finally:self._syncing=False
        self.update_dirty()

    def select_curve(self,index):
        self.capture_controls()
        if not self.spec or not 0<=index<len(self.spec.series):return
        self._editing_curve=index;fields=self.spec.series[index].model_dump()|self._curve_drafts.get(index,{})
        previous=self._syncing;self._syncing=True
        try:self.series_label.setText(fields['label']);self.series_color.setCurrentIndex(self.series_color.findData(fields['color']));self.series_style.setCurrentIndex(self.series_style.findData(fields['linestyle']));self.series_width.setValue(fields['linewidth']);self.series_visible.setChecked(fields['visible']);self.series_marker.setCurrentIndex(self.series_marker.findData(fields['marker']));self.marker_size.setValue(fields['marker_size'])
        finally:self._syncing=previous

    def edit_series(self):
        def apply():
            index=self.curves.currentRow()
            if not self.spec or index<0:raise ValueError('请先选择一条曲线')
            data=self.pending_data()
            self.apply_spec(PlotSpec.model_validate(data));self.curves.setCurrentRow(index)
        self.safe(apply)

    def select_axis(self,*args):
        self.capture_controls()
        if not self.spec:return
        self._editing_axis=self.axis_panel.value()-1;axis=next((a for a in self.spec.axes if a.panel==self._editing_axis),None);draft=self._axis_drafts.get(self._editing_axis)
        previous=self._syncing;self._syncing=True
        try:
            for key,edit in self.axis_fields.items():
                value=draft[key] if draft else getattr(axis,key,None);edit.setText('' if value is None else str(value))
        finally:self._syncing=previous

    def edit_axis(self):
        def apply():
            if not self.spec:raise ValueError('请先添加曲线')
            self.apply_spec(PlotSpec.model_validate(self.pending_data()))
        self.safe(apply)

    def save_project(self,path):
        if not self.spec:raise ValueError('没有图表')
        pending=PlotSpec.model_validate(self.pending_data())
        if pending!=self.spec:self.apply_spec(pending)
        save_figure_project(FigureProject(name=self.spec.title,spec=self.spec,assets=list(self.assets.values())),path)
        self.file_path=str(path);self._saved=self.document_fingerprint();self.update_dirty()
        self._draft_timer.stop();self._draft_path.unlink(missing_ok=True)
    def load_project(self,path):
        project=load_figure_project(path);assets={a.id:a for a in project.assets};prepared=render_figure(project.spec,assets)
        self._syncing=True
        try:
            self.assets=assets;self.spec=project.spec;self._history.clear();self._future.clear();self._curve_drafts.clear();self._axis_drafts.clear();self._editing_curve=None;self._editing_axis=None;self._reload_data();self._restore_controls();self.render(self.spec,prepared);self.select_curve(self.curves.currentRow())
        finally:self._syncing=False
        self.file_path=str(path);self._saved=self.document_fingerprint();self.update_dirty()
    def save_dialog(self):
        path,_=W.QFileDialog.getSaveFileName(self,'保存图表工程','','图表工程 (*.epifig.zip)')
        if path:self.safe(lambda:self.save_project(path if path.endswith('.epifig.zip') else path+'.epifig.zip'))
    def open_dialog(self):
        if not self.confirm_discard():return
        path,_=W.QFileDialog.getOpenFileName(self,'打开图表工程','','图表工程 (*.epifig.zip)')
        if path:self.safe(lambda:self.load_project(path))
    def export_to(self,path):
        if not self.spec:raise ValueError('请先添加曲线')
        self.commit_controls()
        figure=render_figure(self.spec,self.assets)
        try:export_figure(figure,Path(path).suffix.lower().lstrip('.'),path,dpi=self.spec.dpi,metadata={'spec':self.spec.model_dump(mode='json'),'data_hashes':{a.id:a.content_hash for a in self.assets.values()}})
        finally:figure.clear()
    def export_dialog(self):
        path,_=W.QFileDialog.getSaveFileName(self,'导出科学图','','SVG (*.svg);;PDF (*.pdf);;PNG (*.png);;TIFF (*.tiff)')
        if path:self.safe(lambda:self.export_to(path))
    def export_data_dialog(self):
        folder=W.QFileDialog.getExistingDirectory(self,'导出原始数据到目录')
        if not folder:return
        def save():
            for a in self.selected_assets().values():
                with (Path(folder)/(a.id[:16]+'.csv')).open('w',encoding='utf-8-sig',newline='') as stream:
                    writer=csv.writer(stream);writer.writerow([c.key for c in a.columns]);writer.writerows(zip(*(a.values[c.key] for c in a.columns)))
        self.safe(save)
    def safe(self,fn):
        try:fn()
        except Exception as error:self.note.setText('操作未完成：'+str(error))

    def ai_plot(self):
        if self._work:return
        try:
            self.commit_controls()
            if not self.owner:raise ValueError('请从主程序打开以使用AI连接')
            panel=self.owner.ai_panel;profile=panel.profile_for('plot')
            if not profile:raise ValueError('请先配置API连接')
            assets=self.selected_assets()
            if not assets:raise ValueError('请勾选至少一个数据源')
            prompt=self.prompt.toPlainText().strip()
            if not prompt:raise ValueError('请描述要绘制的图')
            self._ai_base=self.edit_fingerprint();self._ai_appearance=self.appearance.isChecked();self._ai_original=self.spec.model_copy(deep=True) if self.spec else None
            if self._ai_appearance and self.spec:prompt+='\n仅修改外观，保持系列顺序、数据字段、图形类型、可见性及坐标范围。当前规格：'+self.spec.model_dump_json()
            summaries=[asset_summary(a) for a in assets.values()];client=AIClient(panel.settings)
            self._work=Work('AI plot',lambda progress,cancel:propose_plot(client,profile,prompt,summaries,cancel=cancel),profile.timeout_seconds+1)
            self._run=panel.run_controller.begin('AI科学绘图',cancel=self._work.cancelled.set,model=profile.model,provider_id=profile.id)
            from backend.app.ai.relay import PublicEventRelay
            run=self._run;self._work.signals.event.connect(lambda e:panel.run_controller.receive(run,e));client.event_callback=PublicEventRelay(self._work.signals.event.emit)
            self._work.signals.finished.connect(lambda kind,spec:self._ai_done(spec,assets));self._work.signals.failed.connect(self._ai_failed)
            self.ai.setEnabled(False);self._pool.start(self._work);panel.observe_run()
        except Exception as error:self.note.setText(str(error))

    def _ai_done(self,spec,assets):
        work=self._work;self._retired.append(work);self._work=None;self.ai.setEnabled(True)
        if work.cancelled.is_set() or self._closing:
            self.owner.ai_panel.run_controller.finish(self._run,'cancelled');return
        try:
            validate_plot(spec,assets)
            if self._ai_base!=self.edit_fingerprint():raise ValueError('请求期间图表已经修改；原图保留，请重新生成')
            if self._ai_appearance and self._ai_original:
                from backend.app.figures.assistant import appearance_only
                appearance_only(self._ai_original,spec)
            dialog=W.QDialog(self);dialog.setWindowTitle('AI绘图预览 · 确认后采用');dialog.resize(980,740);layout=W.QVBoxLayout(dialog)
            from native_app.figure_viewport import FigureViewport
            preview=FigureCanvasQTAgg(render_figure(spec,assets));previewport=FigureViewport(preview);previewport.fit(spec.width_mm,spec.height_mm);layout.addWidget(previewport,1)
            old=self.spec.model_dump() if self.spec else {};changed=[k for k,v in spec.model_dump().items() if old.get(k)!=v]
            label=W.QLabel('变更：'+', '.join(changed)+'\n数据仍来自当前选择的真实数组。');label.setWordWrap(True);layout.addWidget(label)
            buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Apply|W.QDialogButtonBox.StandardButton.Cancel);buttons.button(W.QDialogButtonBox.StandardButton.Apply).setText('采用此图');buttons.button(W.QDialogButtonBox.StandardButton.Apply).clicked.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            accepted=dialog.exec()==W.QDialog.DialogCode.Accepted;preview.figure.clear()
            if accepted and self._ai_base==self.edit_fingerprint():self.apply_spec(spec)
            self.owner.ai_panel.run_controller.finish(self._run,'completed')
        except Exception as error:self.owner.ai_panel.run_controller.finish(self._run,'failed');self.note.setText('AI规格未通过本地绘图检查：'+str(error))

    def _ai_failed(self,state,error):
        work=self._work;self._retired.append(work);self._work=None;self.ai.setEnabled(True)
        controller=self.owner.ai_panel.run_controller;wire=controller.runs[self._run].get('wire_status')
        status='cancelled' if work and work.cancelled.is_set() else wire if wire in {'cancelled','timed_out'} else state
        controller.finish(self._run,status);self.note.setText('AI绘图未完成，保留原图。')

    def closeEvent(self,event):
        if not self._closing and not self.confirm_discard():event.ignore();return
        if self._pool.activeThreadCount():
            self._closing=True
            if self._work:self._work.cancelled.set()
            self._drain.start();event.ignore();return
        self.canvas.figure.clear();self._analysis_closed=True;event.accept()
        self._draft_timer.stop();self._draft_path.unlink(missing_ok=True)

    def confirm_discard(self):
        if self.force_close or getattr(self.owner,'force_close',False) or not self.dirty:return True
        answer=W.QMessageBox.question(self,'保存图表工程','图表有未保存的更改，是否保存？',W.QMessageBox.StandardButton.Save|W.QMessageBox.StandardButton.Discard|W.QMessageBox.StandardButton.Cancel)
        if answer==W.QMessageBox.StandardButton.Cancel:return False
        if answer==W.QMessageBox.StandardButton.Save:
            if self.file_path:self.safe(lambda:self.save_project(self.file_path))
            else:self.save_dialog()
            return not self.dirty
        return True
    def _finish_close(self):
        if not self._pool.activeThreadCount():self._drain.stop();self.close()
