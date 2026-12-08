"""Analytical FP and passive DBR workshop. Refractive indices are explicit inputs."""
from PySide6 import QtCore as C,QtWidgets as W
import numpy as np
from backend.app.optics.cavity import fp_modes
from backend.app.optics.transfer_matrix import reflectance_transmittance
from backend.app.figures.assets import make_asset
from backend.app.figures.contracts import Column


class OpticsDialog(W.QDialog):
    def __init__(self,window=None):
        super().__init__(window);self.owner=window;self._figures=[];self.setWindowTitle('FP腔模与DBR光学分析');self.resize(700,650)
        self._pool=C.QThreadPool(self);self._pool.setMaxThreadCount(1);self._work=None;self._retired=[];self._closing=False
        layout=W.QVBoxLayout(self);note=W.QLabel('各向同性平面层、法向入射。折射率由用户明确提供；本窗口不从电子有效质量推算n、k，也不把腔共振当作激射波长。');note.setWordWrap(True);layout.addWidget(note)
        self.mode=W.QComboBox();self.mode.addItems(['FP纵模与模式间隔','四分之一波DBR反射/透射谱']);layout.addWidget(self.mode)
        self.form=W.QFormLayout();layout.addLayout(self.form);self.fields={};self.mode.currentIndexChanged.connect(self.update_fields)
        self.run_button=W.QPushButton('本机计算并打开科学绘图');self.run_button.setProperty('role','primary');self.run_button.clicked.connect(self.calculate);layout.addWidget(self.run_button)
        self.cancel_button=W.QPushButton('取消光学计算');self.cancel_button.setEnabled(False);self.cancel_button.clicked.connect(self.cancel);layout.addWidget(self.cancel_button)
        self.output=W.QPlainTextEdit();self.output.setReadOnly(True);layout.addWidget(self.output);self.update_fields()
    def update_fields(self):
        while self.form.rowCount():self.form.removeRow(0)
        self.fields={}
        items=[('length_m','腔长（m）'),('phase_index','相位折射率n'),('group_index','群折射率ng')] if self.mode.currentIndex()==0 else [('n_high','高折射率nH'),('n_low','低折射率nL'),('periods','周期数（1～128）'),('center_nm','设计中心波长（nm）'),('n_in','入射介质折射率'),('n_out','出射介质折射率')]
        items += [('min_nm','扫描起点（nm）'),('max_nm','扫描终点（nm）')]
        for key,label in items:
            edit=W.QLineEdit();edit.setPlaceholderText('请明确提供');self.fields[key]=edit;self.form.addRow(label,edit)
        self.source=W.QLineEdit();self.source.setPlaceholderText('例如：实测n，300K，指定波段；或标注为假设演示');self.form.addRow('参数来源与条件',self.source)
    def calculate(self):
        if self._work:return
        try:
            from backend.app.optics.workbench import calculate_optics
            from native_app.workers import Work
            x={k:float(w.text()) for k,w in self.fields.items()};source=self.source.text();mode=self.mode.currentIndex()
            self._mode_snapshot=mode
            self._work=Work('光学计算',lambda progress,cancel:calculate_optics(mode,x,source,progress,cancel),120)
            self._work.signals.finished.connect(self.completed);self._work.signals.failed.connect(self.failed)
            self._work.signals.progress.connect(lambda done,total:self.output.setPlainText(f'本机光学计算：{done}/{total}；可继续操作或取消。'))
            self.run_button.setEnabled(False);self.cancel_button.setEnabled(True);self.mode.setEnabled(False)
            for field in [*self.fields.values(),self.source]:field.setEnabled(False)
            self.output.setPlainText('正在本机计算；折射率假设及输入已冻结为独立快照。')
            if self.owner and hasattr(self.owner,'task_center'):self.owner.task_center.observe_work('FP/DBR光学','本机解析 / 传输矩阵',self._work)
            self._pool.start(self._work)
        except Exception as error:self.output.setPlainText('未计算：'+str(error))

    def retire(self):
        work=self._work;self._retired.append(work);self._work=None;self.run_button.setEnabled(True);self.cancel_button.setEnabled(False);self.mode.setEnabled(True)
        for field in [*self.fields.values(),self.source]:field.setEnabled(True)
        return work

    def completed(self,kind,value):
        work=self.retire()
        if self._closing or work.cancelled.is_set():self.output.setPlainText('已取消，未生成图表');return
        a,message=value;self.output.setPlainText(message)
        from native_app.figure_window import FigureWindow
        from backend.app.figures.contracts import PlotSpec,PlotSeries,FigureProject
        spec=PlotSpec(title=a.name,series=[PlotSeries(data_id=a.id,x='wavelength_nm',y=c.key,label=c.key,kind='scatter' if self._mode_snapshot==0 else 'line') for c in a.columns[1:]])
        win=FigureWindow(self.owner,[a],FigureProject(name=a.name,spec=spec,assets=[a]));self._figures.append(win)
        if self.owner:self.owner.figure_windows.append(win)
        win.show();self.asset=a

    def failed(self,state,error):
        self.retire();self.output.setPlainText('未完成：'+error)

    def cancel(self):
        if self._work:self._work.cancelled.set();self.output.setPlainText('正在取消；等待当前数值步骤安全结束。')

    def closeEvent(self,event):
        if self._pool.activeThreadCount():
            self._closing=True;self.cancel();event.ignore();C.QTimer.singleShot(75,self.close);return
        event.accept()

    def done(self,result):
        if self._pool.activeThreadCount():
            self._closing=True;self.cancel();C.QTimer.singleShot(75,lambda:self.done(result));return
        super().done(result)
