"""Real parameter frames, manual playback and cancellable isolated export."""
import json
import threading
import time
from copy import deepcopy
from pathlib import Path
from PySide6 import QtCore as C,QtWidgets as W
import pyqtgraph as pg
from backend.app.design.band_sweep import SweepOptions,PARAMETER_CATALOG,CHARGE_PARAMETERS,run_band_sweep
from backend.app.design.sweep_export import plot_limits,frame_metrics,load_sweep
from backend.app.band_data import band_curve
from backend.app.fingerprints import digest
from native_app.workspace_context import active_context
from native_app.workers import Signals,Work


class SweepWork(C.QRunnable):
    def __init__(self,kind,value,options,resume=None):
        super().__init__();self.signals=Signals();self.cancelled=threading.Event();self.kind=kind;self.value=value;self.options=options;self.result_state='running'
        self.resume=resume
    def run(self):
        began=time.monotonic()
        def cancel():
            if time.monotonic()-began>600:raise TimeoutError('扫描达到10分钟上限，已完成帧保留')
            return self.cancelled.is_set()
        try:
            result=run_band_sweep(self.kind,self.value,self.options,progress=self.signals.progress.emit,cancel=cancel,on_frame=self.signals.event.emit,resume=self.resume)
            self.result_state='cancelled' if result['cancelled'] else 'failed' if result['truncated'] else 'succeeded'
            self.signals.finished.emit('能带参数扫描',result)
        except Exception as error:
            self.result_state='timed_out' if isinstance(error,TimeoutError) else 'failed';self.signals.failed.emit(self.result_state,str(error))


def export_in_child(bundle,path,progress,cancel):
    import os,sys,subprocess,tempfile
    from backend.app.runtime import user_data_dir
    from backend.app.design.search import Cancelled
    root=user_data_dir()/'sweep-export';root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as folder:
        folder=Path(folder);source=folder/'sweep.json';target=folder/'result.zip'
        source.write_text(json.dumps(bundle,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        command=[sys.executable] if getattr(sys,'frozen',False) else [sys.executable,str(Path(__file__).resolve().parents[2]/'desktop.py')]
        command+=['--sweep-export',str(source),str(target)]
        with (folder/'export.log').open('w',encoding='utf-8') as log:
            child=subprocess.Popen(command,cwd=folder,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                while child.poll() is None:
                    if cancel():raise Cancelled()
                    time.sleep(.08)
                if cancel():raise Cancelled()
                if child.returncode:
                    error=Path(str(target)+'.error.txt');raise ValueError(error.read_text(encoding='utf-8') if error.exists() else '图集导出未完成，请查看扫描参数')
                # Copy to a temporary sibling, then atomically replace the chosen destination.
                import shutil
                fd,tmp=tempfile.mkstemp(dir=Path(path).parent,suffix='.tmp');os.close(fd)
                try:
                    shutil.copyfile(target,tmp)
                    if cancel():raise Cancelled()
                    os.replace(tmp,path)
                finally:
                    if os.path.exists(tmp):os.unlink(tmp)
                progress(len(bundle['frames']),len(bundle['frames']));return str(path)
            finally:
                if child.poll() is None:child.terminate();child.wait(timeout=15)


class BandSweepDialog(W.QDialog):
    def __init__(self,owner,*,context=None):
        super().__init__(owner);self.owner=owner;self.context=context or active_context(owner);self.frames=[];self.bundle=None
        self._pool=C.QThreadPool(self);self._pool.setMaxThreadCount(1);self._work=None;self._retired=[];self._closing=False;self._closed_plots=False
        self.setWindowTitle('参数扫描 · 连续能带图集');self.resize(1180,740)
        layout=W.QVBoxLayout(self);self.context_label=W.QLabel();self.context_label.setWordWrap(True);layout.addWidget(self.context_label)
        split=W.QSplitter();layout.addWidget(split,1)
        config=W.QWidget();config_layout=W.QVBoxLayout(config);scroll=W.QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(config);scroll.setMinimumWidth(260);scroll.setMaximumWidth(340);split.addWidget(scroll)
        self.config_widget=config;form=W.QFormLayout();config_layout.addLayout(form)
        self.parameter=W.QComboBox()
        for key in ('thickness_nm','al_fraction','composition_fraction','donors_cm3','acceptors_cm3','sheet_density_cm2','grading_width_nm','left_potential_v','right_potential_v'):
            if self.context.kind in PARAMETER_CATALOG[key]['kinds']:self.parameter.addItem(PARAMETER_CATALOG[key]['label'],key)
        form.addRow('扫描参数',self.parameter)
        self.start_value=W.QLineEdit();self.stop_value=W.QLineEdit();form.addRow('起点',self.start_value);form.addRow('终点',self.stop_value)
        self.points=W.QSpinBox();self.points.setRange(2,101);self.points.setValue(11);form.addRow('计算点数',self.points)
        self.spacing=W.QComboBox();self.spacing.addItem('线性等间隔','linear');self.spacing.addItem('对数等间隔','log');form.addRow('采样方式',self.spacing)
        self.mode=W.QComboBox();self.mode.addItem('沿用项目模式','keep');self.mode.addItem('固定电荷Poisson电势','external_potential')
        if self.context.kind=='project':self.mode.addItem('电子平衡自洽','equilibrium_sp')
        form.addRow('电势模式',self.mode)
        self.endpoint_a=W.QComboBox();self.endpoint_b=W.QComboBox();self.mix_widget=W.QWidget();mix=W.QFormLayout(self.mix_widget);mix.setContentsMargins(0,0,0,0);mix.addRow('组分0端点',self.endpoint_a);mix.addRow('组分1端点',self.endpoint_b);config_layout.addWidget(self.mix_widget)
        self.layer_list=W.QListWidget();self.layer_list.setSelectionMode(W.QAbstractItemView.SelectionMode.ExtendedSelection);config_layout.addWidget(W.QLabel('扫描层（可多选；界面取所选层→下一层）'));config_layout.addWidget(self.layer_list,1)
        same=W.QPushButton('选中相同材料的所有层');same.clicked.connect(self.select_material);config_layout.addWidget(same)
        self.parameter_note=W.QLabel();self.parameter_note.setWordWrap(True);config_layout.addWidget(self.parameter_note)
        self.start_button=W.QPushButton('开始扫描并生成能带图集');self.start_button.setProperty('role','primary');self.start_button.clicked.connect(self.start);config_layout.addWidget(self.start_button)
        self.refresh_button=W.QPushButton('重新读取主界面结构');self.refresh_button.clicked.connect(self.refresh_context);config_layout.addWidget(self.refresh_button)
        self.resume_button=W.QPushButton('按图集原设置续算 / 重跑失败点');self.resume_button.clicked.connect(lambda:self.start(resume=True));config_layout.addWidget(self.resume_button)
        grid_button=W.QPushButton('二维参数热图…');grid_button.clicked.connect(self.open_grid);config_layout.addWidget(grid_button)
        self.grid_windows=[]
        right=W.QWidget();view=W.QVBoxLayout(right);split.addWidget(right);split.setSizes([290,850])
        self.frame_label=W.QLabel('尚未扫描 · 设置范围后开始');self.frame_label.setWordWrap(True);view.addWidget(self.frame_label)
        self.plot=pg.PlotWidget(background='w');self.plot.setLabel('bottom','生长方向 z',units='nm');self.plot.setLabel('left','能量 E',units='eV');self.plot.addLegend();self.plot.showGrid(x=True,y=True,alpha=.12);view.addWidget(self.plot,3)
        from native_app.plots import compact_plot
        compact_plot(self.plot)
        self.ec_curve=self.plot.plot([],[],pen=pg.mkPen('#303030',width=1.6),name='Ec');self.ev_curve=self.plot.plot([],[],pen=pg.mkPen('#a24d43',width=1.5),name='Ev');self.level_lines=[]
        self.baseline=None;self._bounds=[];self._fixed_limits=None;self.frame_revision=0
        self._last_compare='current'
        self.reference_curves=[self.plot.plot([],[],pen=pg.mkPen(c,width=1.3,style=C.Qt.PenStyle.DashLine)) for c in ('#323232','#aa5849')]
        comparison=W.QHBoxLayout();pin=W.QPushButton('锁定当前帧为基准');pin.clicked.connect(self.pin_frame);comparison.addWidget(pin)
        self.compare_mode=W.QComboBox()
        for label,value in [('当前帧','current'),('叠加基准帧','overlay'),('当前减基准','difference')]:self.compare_mode.addItem(label,value)
        comparison.addWidget(self.compare_mode);self.anchor=W.QComboBox()
        for label,value in [('左端对齐','left'),('中心对齐','center'),('右端对齐','right')]:self.anchor.addItem(label,value)
        comparison.addWidget(self.anchor);figures=W.QPushButton('送入论文绘图');menu=W.QMenu(figures)
        for label,value in [('当前帧能带','frame'),('相对基准的差值','difference'),('电子基态随参数变化','trend')]:
            menu.addAction(label,lambda checked=False,k=value:self.send_to_figure(k))
        figures.setMenu(menu);comparison.addWidget(figures);view.addLayout(comparison)
        for widget in (self.compare_mode,self.anchor):widget.currentIndexChanged.connect(lambda *_:self.show_frame(self.slider.value()))
        controls=W.QHBoxLayout();self.play=W.QPushButton('播放');self.play.clicked.connect(self.toggle_play);controls.addWidget(self.play)
        self.slider=W.QSlider(C.Qt.Orientation.Horizontal);self.slider.setRange(0,0);self.slider.setAccessibleName('能带扫描帧');self.slider.valueChanged.connect(self.show_frame);controls.addWidget(self.slider,1)
        self.speed=W.QSpinBox();self.speed.setRange(1,12);self.speed.setValue(3);self.speed.setSuffix('帧/秒');controls.addWidget(self.speed);view.addLayout(controls)
        checks=W.QHBoxLayout();self.fixed_axes=W.QCheckBox('统一坐标范围');self.fixed_axes.setChecked(True);self.follow=W.QCheckBox('计算时跟随最新帧');self.follow.setChecked(True);self.levels=W.QCheckBox('显示前三个能级')
        for widget in (self.fixed_axes,self.follow,self.levels):checks.addWidget(widget)
        view.addLayout(checks);self.fixed_axes.toggled.connect(lambda *_:self.show_frame(self.slider.value()));self.levels.toggled.connect(lambda *_:self.show_frame(self.slider.value()))
        self.table=W.QTableWidget(0,4);self.table.setHorizontalHeaderLabels(['帧 / 参数值','状态','电子基态（eV）','模型跃迁（eV）']);self.table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows);self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);self.table.setMaximumHeight(165);self.table.cellClicked.connect(lambda row,col:self.slider.setValue(row));view.addWidget(self.table,1)
        bar=W.QHBoxLayout();self.cancel_button=W.QPushButton('取消任务（保留已算帧）');self.cancel_button.setEnabled(False);self.cancel_button.clicked.connect(self.cancel);bar.addWidget(self.cancel_button)
        self.export_button=W.QPushButton('导出图集 / 动画 / 完整数据…');self.export_button.setEnabled(False);self.export_button.clicked.connect(self.export_dialog);bar.addWidget(self.export_button)
        self.open_button=W.QPushButton('打开已保存图集…');self.open_button.clicked.connect(self.open_collection);bar.addWidget(self.open_button);bar.addStretch();layout.addLayout(bar)
        self.progress=W.QProgressBar();self.progress.setRange(0,100);layout.addWidget(self.progress);self.status=W.QLabel('逐点真实计算，原结构不变。图集包含PNG、GIF、CSV和可重开的完整扫描数据。');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.play_timer=C.QTimer(self);self.play_timer.timeout.connect(self.advance);self.speed.valueChanged.connect(lambda v:self.play_timer.setInterval(round(1000/v)))
        self.parameter.currentIndexChanged.connect(self.update_parameter);self.fill_context();self.update_parameter()
        if hasattr(owner,'floating_ai'):
            from native_app.analysis_regions import register_sweep
            register_sweep(owner.floating_ai,self)

    def fill_context(self):
        value=self.context.value;layers=value.structure.layers if self.context.kind=='project' else value.layers
        self.context_label.setText(f'扫描源：{value.name} · {len(layers)}层 · 独立快照，主界面后续编辑不会改写本图集')
        self.layer_list.clear()
        for i,l in enumerate(layers):
            item=W.QListWidgetItem(f'{i+1} · {l.material} · {l.thickness_nm:g}nm'+(' · 已锁定' if l.locked else ''));item.setData(C.Qt.ItemDataRole.UserRole,i);self.layer_list.addItem(item)
        page=self.owner.active_exploration()
        selected=-1
        if self.context.kind=='project' and self.context.identity==self.owner.doc.session_id:
            selected=self.owner.layers.currentRow()
        elif page and self.context.identity==page.workspace_id:
            selected=page.layer_table.currentRow()
        self.select_layers([selected if selected>=0 else 0]);self.endpoint_a.clear();self.endpoint_b.clear()
        if self.context.kind=='exploration':
            for m in value.materials:
                self.endpoint_a.addItem(m.material,m.model_dump(mode='json'));self.endpoint_b.addItem(m.material,m.model_dump(mode='json'))
            self.endpoint_b.setCurrentIndex(min(1,self.endpoint_b.count()-1))

    def select_layers(self,indices):
        for i in range(self.layer_list.count()):self.layer_list.item(i).setSelected(i in indices)

    def select_material(self):
        selected=self.layer_list.selectedItems()
        if not selected:return
        layers=self.context.value.structure.layers if self.context.kind=='project' else self.context.value.layers
        material=layers[selected[0].data(C.Qt.ItemDataRole.UserRole)].material
        self.select_layers([i for i,l in enumerate(layers) if l.material==material and not l.locked])

    def update_parameter(self):
        key=self.parameter.currentData();meta=PARAMETER_CATALOG[key];self.start_value.setText(f"{meta['default_start']:g}");self.stop_value.setText(f"{meta['default_stop']:g}")
        self.mix_widget.setVisible(key=='composition_fraction');self.layer_list.setEnabled(meta['scope']!='boundary')
        self.mode.setCurrentIndex(self.mode.findData('external_potential' if key in CHARGE_PARAMETERS else 'keep'))
        text=f"单位：{meta['unit'] or '无量纲'}。范围按当前模型校验，失败点保留说明。"
        if key in CHARGE_PARAMETERS:text+=' 电荷扫描默认计算固定电荷电势，未包含载流子自洽屏蔽。'
        if key=='composition_fraction':text+=' 端点来自当前材料表，逐项线性混合；不含真实合金弯曲、应变或极化修正。'
        if key=='al_fraction':text+=' 使用300K、Al组分0～0.35材料关系；选中GaAs层会转为AlGaAs。'
        self.parameter_note.setText(text)

    def options(self):
        data=dict(parameter=self.parameter.currentData(),layer_indices=[i.data(C.Qt.ItemDataRole.UserRole) for i in self.layer_list.selectedItems()],start=float(self.start_value.text()),stop=float(self.stop_value.text()),points=self.points.value(),spacing=self.spacing.currentData(),electrostatic_mode=self.mode.currentData())
        if data['parameter']=='composition_fraction':data.update(composition_start=self.endpoint_a.currentData(),composition_stop=self.endpoint_b.currentData())
        return SweepOptions.model_validate(data)

    def refresh_context(self):
        if self._work:return
        try:
            new=active_context(self.owner)
            if new.kind!=self.context.kind:raise ValueError('项目类型已切换，请重新打开参数扫描窗口')
            self.context=new;self.fill_context();self.status.setText('已读取新快照；现有图集仍对应其保存的输入。再次开始将生成新图集。')
        except ValueError as error:self.status.setText(str(error))

    def set_busy(self,busy):
        self.config_widget.setEnabled(not busy);self.cancel_button.setEnabled(busy);self.open_button.setEnabled(not busy);self.export_button.setEnabled(not busy and bool(self.frames))

    def start(self,checked=False,*,resume=False):
        if self._work or self._pool.activeThreadCount():return
        try:
            previous=self.bundle if resume else None
            if resume and not previous:raise ValueError('请先计算或打开图集')
            if previous:
                from backend.app.schemas import Project
                from backend.app.physics.exploration import ExplorationInput
                kind=previous['kind'];source=(Project if kind=='project' else ExplorationInput).model_validate(previous['input_snapshot'])
                options=SweepOptions.model_validate(previous['options'])
                if len(self.frames)==options.points and all(f['status']=='succeeded' for f in self.frames):
                    self.status.setText('全部点已完成，无需续算');return
            else:
                kind=self.context.kind;source=self.context.value;options=self.options()
            from backend.app.design.band_sweep import _preflight
            _preflight(kind,source,options)
            self.play_timer.stop();self.play.setText('播放')
            if not resume:
                self.frames=[];self.table.setRowCount(0);self.clear_view()
                snapshot=source.model_dump(mode='json');self.bundle=dict(format='epitaxy-band-sweep-1',kind=kind,input_snapshot=snapshot,source_hash=digest(snapshot),options=options.model_dump(mode='json'),frames=self.frames,cancelled=False,truncated=False,warnings=[])
            # Detach the container so queued GUI deliveries cannot change the
            # immutable list being validated by the worker.
            prior=dict(previous,frames=list(previous['frames'])) if previous else None
            work=SweepWork(kind,source.model_copy(deep=True),options,prior);self._work=work;self._operation='scan';work.signals.event.connect(self.receive_frame);work.signals.progress.connect(self.on_progress);work.signals.finished.connect(self.completed);work.signals.failed.connect(self.failed)
            self.progress.setRange(0,options.points);self.progress.setValue(0);self.status.setText('正在逐点计算；每个完成的能带帧会立即显示。');self.set_busy(True)
            self.owner.task_center.observe_work('参数扫描图集',self.context.value.name,work);self._pool.start(work)
        except (ValueError,TypeError) as error:self.status.setText('请检查扫描设置：'+str(error))

    def on_progress(self,done,total):self.progress.setRange(0,total);self.progress.setValue(done)

    def receive_frame(self,frame,display=True):
        self.frame_revision+=1
        row=frame['index'];bound=plot_limits([frame])
        if row<len(self.frames):self.frames[row]=frame;self._bounds[row]=bound
        else:self.frames.append(frame);self.table.insertRow(row);self._bounds.append(bound)
        bounds=[b for b in self._bounds if b]
        self._fixed_limits=(min(b[0] for b in bounds),max(b[1] for b in bounds),min(b[2] for b in bounds),max(b[3] for b in bounds)) if bounds else None
        e,t,_=frame_metrics(frame)
        values=[f"{row+1} · {frame['value']:.6g}",{'succeeded':'已计算','failed':'无曲线','invalid':'仅诊断'}[frame['status']],f'{e:.6g}' if e is not None else '—',f'{t:.6g}' if t is not None else '—']
        for col,text in enumerate(values):item=W.QTableWidgetItem(text);item.setToolTip(frame.get('error') or text);self.table.setItem(row,col,item)
        self.slider.setMaximum(len(self.frames)-1)
        if display:
            if self.follow.isChecked() and self.slider.value()!=row:self.slider.setValue(row)
            else:self.show_frame(self.slider.value())

    def show_frame(self,index):
        if not self.frames:return
        index=max(0,min(index,len(self.frames)-1));frame=self.frames[index];result=frame.get('result');meta=PARAMETER_CATALOG[self.bundle['options']['parameter']]
        for line in self.level_lines:self.plot.removeItem(line)
        self.level_lines=[]
        self.ec_curve.setData(*(band_curve(result,'ec_ev') if result else ([],[])));self.ev_curve.setData(*(band_curve(result,'ev_ev') if result else ([],[])))
        self.frame_label.setText(f"第{index+1}/{len(self.frames)}帧 · {meta['label']}={frame['value']:.6g}{meta['unit']} · "+('已计算' if frame['status']=='succeeded' else str(frame.get('error') or '未生成曲线')))
        compare=self.compare_mode.currentData();anchor=self.anchor.currentData()
        if self._last_compare!=compare:
            self.plot.setLabel('left','能量差 ΔE' if compare=='difference' else '能量 E',units='eV')
            if self._last_compare=='overlay':
                for curve in self.reference_curves:curve.setData([],[])
            self._last_compare=compare
        ranges=self._fixed_limits if self.fixed_axes.isChecked() else self._bounds[index]
        if compare!='current' or anchor!='left':
            from backend.app.design.sweep_compare import compare_bands,aligned_bands
            try:
                z,ec,ev=aligned_bands(frame,anchor)
                if compare!='current':
                    if self.baseline is None:raise ValueError('请先锁定基准帧')
                    base=self.frames[self.baseline]
                    if compare=='difference':z,ec,ev=compare_bands(frame,base,anchor)
                    else:
                        if (base.get('result') or {}).get('energy_reference')!=result.get('energy_reference'):raise ValueError('能量参考不同，无法叠加')
                        rz,rec,rev=aligned_bands(base,anchor)
                        self.reference_curves[0].setData(rz,rec);self.reference_curves[1].setData(rz,rev)
                    self.frame_label.setText(self.frame_label.text()+f' · 基准第{self.baseline+1}帧 · '+self.anchor.currentText())
                self.ec_curve.setData(z,ec);self.ev_curve.setData(z,ev)
                if self.fixed_axes.isChecked() and self._fixed_limits:
                    left,right,low,high=self._fixed_limits
                    extent=right-left
                    if anchor=='center':left,right=-extent/2,extent/2
                    elif anchor=='right':left,right=-extent,0
                    if compare=='difference':low,high=-(high-low),high-low
                    ranges=(left,right,low,high)
                else:self.plot.enableAutoRange();ranges=None
            except ValueError as error:
                self.ec_curve.setData([],[]);self.ev_curve.setData([],[]);ranges=None
                for curve in self.reference_curves:curve.setData([],[])
                self.frame_label.setText(self.frame_label.text()+' · '+str(error))
        if result and self.levels.isChecked() and compare!='difference':
            electrons=result.get('electron_levels_ev') or [s['energy_ev'] for s in result.get('electrons',[])]
            holes=result.get('hole_valence_levels_ev') or [s['energy_ev'] for s in result.get('holes',[])]
            for energies,color in [(electrons,'#68766e'),(holes,'#a27f74')]:
                for energy in energies[:3]:
                    line=pg.InfiniteLine(pos=energy,angle=0,pen=pg.mkPen(color,style=C.Qt.PenStyle.DashLine));self.plot.addItem(line);self.level_lines.append(line)
        limits=ranges
        if limits:self.plot.setRange(xRange=limits[:2],yRange=limits[2:],padding=0)
        self.table.selectRow(index)

    def clear_view(self):
        self.baseline=None;self._bounds=[];self._fixed_limits=None
        for curve in self.reference_curves:curve.setData([],[])
        self.ec_curve.setData([],[]);self.ev_curve.setData([],[])
        for line in self.level_lines:self.plot.removeItem(line)
        self.level_lines=[];self.slider.setRange(0,0);self.frame_label.setText('无已完成的能带帧');self.progress.setValue(0)

    def toggle_play(self):
        if self.play_timer.isActive():self.play_timer.stop();self.play.setText('播放')
        elif len(self.frames)>1:self.follow.setChecked(False);self.play_timer.start(round(1000/self.speed.value()));self.play.setText('暂停')

    def advance(self):
        if self.frames:self.slider.setValue((self.slider.value()+1)%len(self.frames))

    def retire(self):
        work=self._work;self._retired.append(work);self._work=None;self.set_busy(False)
        if self._closing:C.QTimer.singleShot(0,self.close)
        return work

    def completed(self,kind,value):
        operation=self._operation;work=self.retire()
        if operation=='export':self.status.setText('图集已导出：'+value);return
        self.bundle=value;self.frames=value['frames'];good=sum(f['status']=='succeeded' for f in self.frames)
        self.status.setText(('已取消，保留' if value['cancelled'] else '扫描结束，保留')+f'{len(self.frames)}帧，其中{good}帧正常计算。'+('；'.join(value['warnings'])))
        self.export_button.setEnabled(bool(self.frames));self.show_frame(self.slider.value())

    def failed(self,state,error):
        self.retire()
        if self.bundle and self._operation=='scan':self.bundle['cancelled']=state=='cancelled';self.bundle['warnings'].append(error)
        self.status.setText(f'任务{state}：{error}；已完成的扫描帧保留。')

    def cancel(self):
        if self._work:self._work.cancelled.set();self.status.setText('正在取消；等待当前数值步骤退出，已完成帧保留。')

    def export_to(self,path):
        if self._work or not self.bundle:return
        self.play_timer.stop();self.play.setText('播放');snapshot=deepcopy(self.bundle)
        work=Work('扫描图集导出',lambda progress,cancel:export_in_child(snapshot,path,progress,cancel),600);self._work=work;self._operation='export'
        work.signals.finished.connect(self.completed);work.signals.failed.connect(self.failed);work.signals.progress.connect(self.on_progress)
        self.set_busy(True);self.status.setText('正在独立绘图进程生成PNG集合、GIF和完整数据，可取消；原目标文件在全部完成前不变。');self.owner.task_center.observe_work('扫描图集导出',str(path),work);self._pool.start(work)

    def export_dialog(self):
        path,_=W.QFileDialog.getSaveFileName(self,'导出完整能带图集','能带参数扫描.zip','能带图集 (*.zip)')
        if path:self.export_to(path)

    def load_collection(self,path):
        if str(path).lower().endswith('.epigrid.zip'):
            from native_app.dialogs.sweep_grid import SweepGridDialog
            dialog=SweepGridDialog.from_archive(self.owner,path);self.grid_windows.append(dialog);dialog.show();return
        self.restore_bundle(load_sweep(path))

    def restore_bundle(self,bundle,index=0):
        if self._work:raise ValueError('请等待当前任务完成')
        self.play_timer.stop();self.play.setText('播放');self.bundle=bundle;self.frames=[];self.table.setRowCount(0)
        self.clear_view()
        for frame in bundle['frames']:self.receive_frame(frame,False)
        self.slider.setValue(index);self.show_frame(index)
        self.context_label.setText('已打开图集：'+bundle['input_snapshot']['name']+' · 独立保存快照；再次开始扫描使用左侧设置所对应的结构')
        self.export_button.setEnabled(bool(self.frames));self.status.setText('已打开独立图集；图集的结构与参数见保存数据，不修改主项目。')

    def pin_frame(self):
        if not self.frames:return
        if self.frames[self.slider.value()]['status']!='succeeded':self.status.setText('请选有效帧作为基准');return
        self.baseline=self.slider.value();self.compare_mode.setCurrentIndex(1);self.show_frame(self.baseline)

    def send_to_figure(self,kind):
        if not self.frames:return
        from backend.app.design.sweep_compare import publication_asset
        from native_app.figure_window import FigureWindow
        from backend.app.figures.contracts import PlotSpec,PlotSeries,FigureProject
        try:
            asset=publication_asset(self.bundle,self.slider.value(),kind,self.baseline,self.anchor.currentData())
            cols=asset.columns;spec=PlotSpec(title=asset.name,series=[PlotSeries(data_id=asset.id,x=cols[0].key,y=c.key,label=c.label or c.key) for c in cols[1:]])
            project=FigureProject(name=asset.name,spec=spec,assets=[asset])
            figure=FigureWindow(self.owner,[asset],project);figure.sweep_source_hash=self.bundle['source_hash']
            self.owner.figure_windows.append(figure);figure.show();return figure
        except ValueError as error:self.status.setText(str(error))

    def open_grid(self):
        from native_app.dialogs.sweep_grid import SweepGridDialog
        try:
            dialog=SweepGridDialog(self.owner,self.context.kind,self.context.value,self.options())
            self.grid_windows.append(dialog);dialog.show();return dialog
        except ValueError as error:self.status.setText(str(error))

    def open_collection(self):
        path,_=W.QFileDialog.getOpenFileName(self,'打开扫描图集','','能带图集 (*.zip *.json)')
        if path:
            try:self.load_collection(path)
            except (ValueError,KeyError,OSError) as error:self.status.setText('未打开：'+str(error))

    def closeEvent(self,event):
        self.play_timer.stop()
        if self._pool.activeThreadCount():self._closing=True;self.cancel();event.ignore();C.QTimer.singleShot(75,self.close);return
        if not self._closed_plots:
            from native_app.plot_cleanup import close_plot_widgets
            close_plot_widgets(self.plot);self._closed_plots=True
        self._analysis_closed=True;event.accept()

    def done(self,result):
        if self._pool.activeThreadCount():self._closing=True;self.cancel();C.QTimer.singleShot(75,lambda:self.done(result));return
        self.close();super().done(result)
