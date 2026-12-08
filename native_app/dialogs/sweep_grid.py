"""A two-axis heat map linked to a single full band result at a time."""
from tempfile import TemporaryDirectory

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
import pyqtgraph as pg

from backend.app.band_data import band_curve
from backend.app.design.band_sweep import PARAMETER_CATALOG,SweepOptions
from backend.app.design.sweep_grid import SweepGrid
from native_app.workers import Work


class SweepGridDialog(W.QDialog):
    def __init__(self,owner,kind,value,x_axis):
        super().__init__(owner)
        self.owner=owner;self.kind=kind;self.value=value.model_copy(deep=True);self.x_axis=x_axis
        self.grid=None;self.directory=None;self._work=None;self._retired=[];self._closing=False
        self._pool=C.QThreadPool(self);self._pool.setMaxThreadCount(1)
        self.setWindowTitle('二维参数扫描');self.resize(1000,760)
        box=W.QVBoxLayout(self)
        self.x_points=W.QSpinBox();self.x_points.setRange(2,50);self.x_points.setValue(5)
        xmeta=PARAMETER_CATALOG[x_axis.parameter]
        self.x_label=W.QLabel(f'横轴　{xmeta["label"]}　{x_axis.start:g} 至 {x_axis.stop:g} {xmeta["unit"]}')
        row=W.QHBoxLayout();row.addWidget(self.x_label);row.addWidget(W.QLabel('横轴点数'));row.addWidget(self.x_points);row.addStretch();box.addLayout(row)
        self.axis=W.QComboBox()
        for key,meta in PARAMETER_CATALOG.items():
            if key!=x_axis.parameter and kind in meta['kinds'] and key!='composition_fraction':self.axis.addItem(meta['label'],key)
        self.low=W.QLineEdit();self.high=W.QLineEdit()
        self.y_points=W.QSpinBox();self.y_points.setRange(2,50);self.y_points.setValue(5)
        self.layer=W.QComboBox()
        layers=value.structure.layers if kind=='project' else value.layers
        for i,layer in enumerate(layers):self.layer.addItem(f'{i+1} · {layer.material}',i)
        self.config=W.QWidget();form=W.QFormLayout(self.config);form.setContentsMargins(0,0,0,0)
        row=W.QHBoxLayout()
        for label,widget in [('纵轴',self.axis),('层/界面左层',self.layer),('起点',self.low),('终点',self.high),('纵轴点数',self.y_points)]:
            row.addWidget(W.QLabel(label));row.addWidget(widget)
        form.addRow(row);box.addWidget(self.config)
        self.mode=W.QComboBox()
        for label,key in [('沿用源结构电势模型','keep'),('固定电荷Poisson','external_potential')]:
            self.mode.addItem(label,key)
        if kind=='project':self.mode.addItem('平衡电子自洽','equilibrium_sp')
        self.mode.setCurrentIndex(max(0,self.mode.findData(x_axis.electrostatic_mode)))
        self.start_button=W.QPushButton('新建并计算');self.start_button.clicked.connect(self.start)
        self.resume_button=W.QPushButton('续算与重跑失败点');self.resume_button.clicked.connect(self.resume)
        self.stop_button=W.QPushButton('停止');self.stop_button.clicked.connect(self.cancel)
        self.save_button=W.QPushButton('保存二维图集…');self.save_button.clicked.connect(self.save_dialog)
        row=W.QHBoxLayout()
        for widget in (self.mode,self.start_button,self.resume_button,self.stop_button,self.save_button):row.addWidget(widget)
        row.addStretch();box.addLayout(row)
        self.metric_selector=W.QComboBox()
        for label,key in [('电子基态（eV）','electron_ev'),('跃迁能量（eV）','transition_ev'),('候选跃迁波长（nm）','wavelength_nm')]:
            self.metric_selector.addItem(label,key)
        self.legend=W.QLabel('');row=W.QHBoxLayout();row.addWidget(self.metric_selector);row.addWidget(self.legend);row.addStretch();box.addLayout(row)
        split=W.QSplitter(C.Qt.Orientation.Vertical);box.addWidget(split,1)
        self.table=W.QTableWidget();self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);split.addWidget(self.table)
        self.plot=pg.PlotWidget(background='w');self.plot.setLabel('bottom','生长方向 z',units='nm');self.plot.setLabel('left','能量 E',units='eV');self.plot.addLegend()
        self.ec=self.plot.plot([],[],pen=pg.mkPen('#303030',width=1.6),name='Ec')
        self.ev=self.plot.plot([],[],pen=pg.mkPen('#a24d43',width=1.5),name='Ev');split.addWidget(self.plot)
        self.detail=W.QLabel();self.detail.setWordWrap(True);box.addWidget(self.detail)
        box.addWidget(W.QLabel('悬浮AI分析所选单元对应的结构与能带。'))
        self.status=W.QLabel('点击热图单元可读取该点的完整能带。缺失或无效指标用灰色标记。');self.status.setWordWrap(True);box.addWidget(self.status)
        self.axis.currentIndexChanged.connect(self.set_defaults);self.metric_selector.currentIndexChanged.connect(self.paint_map)
        self.table.currentCellChanged.connect(self.cell_changed);self.set_defaults();self.set_busy(False)
        owner.performance_windows.append(self)
        from uuid import uuid4
        self._analysis_identity=uuid4().hex
        if hasattr(owner,'floating_ai'):
            owner.floating_ai.regions.register_window(self,lambda region:self.selected_band_provider(),default='bands')

    def selected_band_provider(self):
        grid=self.grid;index=grid.selected if grid else None
        def revision():
            if not grid:raise ValueError('先生成二维图集，再选取有效单元分析')
            if self.grid is not grid or self._closed() or self.grid.selected!=index:
                raise ValueError('已切换二维扫描单元或关闭图集')
            return (self._analysis_identity,index,grid.records.get(str(index),{}).get('sha256'))
        def provide():
            revision()
            from backend.app.performance.device_prediction import context_payload
            from backend.app.performance.region_context import build_region_context
            from backend.app.design.sweep_grid import MODELS
            frame=grid.frame(index)
            if frame['status']!='succeeded':raise ValueError('请选择已有效计算的二维扫描单元')
            point=MODELS[grid.kind].model_validate(frame['input_snapshot'])
            base=context_payload(grid.kind,self._analysis_identity,point,frame['result'])
            return build_region_context(base,'bands',result=frame['result'])
        provide.revision=revision
        def local_materials():
            revision()
            from native_app.analysis_regions import snapshot_materials
            return snapshot_materials(grid.frame(index)['input_snapshot'])
        provide.local_materials=local_materials
        return provide

    def _closed(self):
        return self._closing or getattr(self,'_closed_plots',False)

    def set_defaults(self):
        meta=PARAMETER_CATALOG[self.axis.currentData()]
        self.low.setText(str(meta['default_start']));self.high.setText(str(meta['default_stop']))
        self.layer.setEnabled(meta['scope']!='boundary')

    def set_busy(self,busy):
        self.config.setEnabled(not busy);self.x_points.setEnabled(not busy);self.mode.setEnabled(not busy)
        self.start_button.setEnabled(not busy);self.resume_button.setEnabled(not busy and self.grid is not None)
        self.save_button.setEnabled(not busy and self.grid is not None);self.stop_button.setEnabled(busy)

    def start(self):
        if self._work:return
        try:
            mode=self.mode.currentData();x=self.x_axis.model_copy(update={'points':self.x_points.value(),'electrostatic_mode':mode})
            key=self.axis.currentData();layers=[] if PARAMETER_CATALOG[key]['scope']=='boundary' else [self.layer.currentData()]
            y=SweepOptions(parameter=key,start=float(self.low.text()),stop=float(self.high.text()),points=self.y_points.value(),layer_indices=layers,electrostatic_mode=mode)
            folder=TemporaryDirectory(prefix='epitaxy-grid-')
            grid=SweepGrid(folder.name,self.kind,self.value,x,y)
        except (OSError,ValueError) as error:self.status.setText(str(error));return
        self.grid=grid;self.directory=folder;self.configure_view();self.resume()

    def configure_view(self):
        grid=self.grid
        # The old table can emit selection changes during clear/resize.
        selected=grid.selected
        self.table.blockSignals(True)
        self.table.clear();self.table.setRowCount(len(grid.y));self.table.setColumnCount(len(grid.x))
        self.table.setHorizontalHeaderLabels([f'{v:.5g}' for v in grid.x]);self.table.setVerticalHeaderLabels([f'{v:.5g}' for v in grid.y])
        self.ec.setData([],[]);self.ev.setData([],[]);self.detail.clear()
        self.paint_map();r,c=divmod(selected,len(grid.x));self.table.setCurrentCell(r,c)
        self.table.blockSignals(False);self.cell_changed(r,c)

    def resume(self):
        if self._work or not self.grid:return
        grid=self.grid
        work=Work('二维扫描',lambda p,c:grid.compute(p,c),600)
        self._work=work;self.set_busy(True)
        work.signals.progress.connect(self.update_progress);work.signals.failed.connect(self.finish)
        work.signals.finished.connect(lambda *_:self.finish('completed','二维扫描结束'))
        self.status.setText('逐点计算并写入完整结果…');self.owner.task_center.observe_work('二维扫描',self.value.name,work)
        self._pool.start(work)

    def update_progress(self,n,total):
        self.status.setText(f'逐点计算　{n}/{total}')
        self.paint_map()

    def finish(self,state,message):
        self._retired.append(self._work);self._work=None;self.set_busy(False)
        self.paint_map();self.cell_changed(self.table.currentRow(),self.table.currentColumn())
        self.status.setText(message+f'　已保留{len(self.grid.records)}/{self.grid.total}点')
        if self._closing:C.QTimer.singleShot(0,self.close)

    def paint_map(self):
        if not self.grid:return
        grid=self.grid;metric=self.metric_selector.currentData()
        numbers=[r[metric] for r in grid.records.copy().values() if r['status']=='succeeded' and r[metric] is not None]
        lo=min(numbers,default=0);hi=max(numbers,default=0)
        xm,ym=[PARAMETER_CATALOG[a.parameter] for a in grid.axes]
        self.legend.setText(f'横轴 {xm["label"]}（{xm["unit"] or "分数"}）　纵轴 {ym["label"]}（{ym["unit"] or "分数"}）　浅→深 {lo:.4g}～{hi:.4g}')
        for i in range(grid.total):
            row,col=divmod(i,len(grid.x));r=grid.records.get(str(i));v=r[metric] if r and r['status']=='succeeded' else None
            if v is None:
                bg=G.QColor('#e7e6e2');text=('未算' if not r else {'failed':'失败','invalid':'诊断','succeeded':'缺项'}[r['status']])
            else:
                ratio=(v-lo)/(hi-lo) if hi!=lo else .5
                bg=G.QColor.fromRgbF(.93-.61*ratio,.95-.52*ratio,.88-.47*ratio);text=f'{v:.5g}'
            item=self.table.item(row,col)
            if item is None:item=W.QTableWidgetItem();self.table.setItem(row,col,item)
            item.setText(text);item.setBackground(bg);item.setForeground(G.QColor('white' if bg.lightnessF()<.52 else '#202020'))
            item.setToolTip(f'{grid.x[col]:g}, {grid.y[row]:g} · '+((r.get('error') or text) if r else text))

    def cell_changed(self,row,col,*_):
        grid=self.grid
        if not grid or row<0 or col<0:return
        i=row*len(grid.x)+col;grid.selected=i
        try:
            frame=grid.frame(i)
            if not frame['result']:raise ValueError(frame.get('error') or '此点无有效结果')
            self.ec.setData(*band_curve(frame['result'],'ec_ev'));self.ev.setData(*band_curve(frame['result'],'ev_ev'))
            self.detail.setText(f'横轴 {grid.x[col]:g}　纵轴 {grid.y[row]:g}　'+(frame['error'] or '有效能带'))
        except (ValueError,OSError) as error:self.ec.setData([],[]);self.ev.setData([],[]);self.detail.setText(str(error))

    def cancel(self):
        if self._work:self._work.cancelled.set()

    def save_dialog(self):
        if self._work or not self.grid:return
        path,_=W.QFileDialog.getSaveFileName(self,'保存二维图集','二维扫描.epigrid.zip','二维图集 (*.epigrid.zip)')
        if path:
            try:self.grid.save(path);self.status.setText('已保存 '+path)
            except (ValueError,OSError) as error:self.status.setText(str(error))

    @classmethod
    def from_archive(cls,owner,path):
        folder=TemporaryDirectory(prefix='epitaxy-grid-')
        grid=SweepGrid.load(path,folder.name);x,y=grid.axes
        dialog=cls(owner,grid.kind,grid.source,x);dialog.directory=folder;dialog.grid=grid
        dialog.x_points.setValue(x.points);dialog.y_points.setValue(y.points);dialog.axis.setCurrentIndex(dialog.axis.findData(y.parameter))
        dialog.low.setText(str(y.start));dialog.high.setText(str(y.stop));dialog.layer.setCurrentIndex(y.layer_indices[0] if y.layer_indices else 0)
        dialog.configure_view();dialog.set_busy(False);return dialog

    def closeEvent(self,event):
        if self._pool.activeThreadCount():
            self._closing=True;self.cancel();event.ignore();C.QTimer.singleShot(75,self.close);return
        if not getattr(self,'_closed_plots',False):
            from native_app.plot_cleanup import close_plot_widgets
            close_plot_widgets(self.plot);self._closed_plots=True
        if self.directory:self.directory.cleanup();self.directory=None
        super().closeEvent(event)

    def done(self,result):
        self.close()
