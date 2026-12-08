"""Explicit asynchronous image reading followed by editable local calibration."""
import base64
from pathlib import Path
from PySide6 import QtCore, QtGui, QtWidgets as W
import pyqtgraph as pg
from backend.app.ai.band_import import BandDraft,extract_band,calibrate_band
from backend.app.ai.vision import validate_image
from backend.app.design.search import Cancelled
from backend.app.fingerprints import TaskContext
from native_app.task_manager import TaskManager


class AIBandDialog(W.QDialog):
    def __init__(self,window,client,profile):
        super().__init__(window)
        self.window=window; self.client=client; self.profile=profile; self.value=None
        self.image_data=None; self.draft=None; self.context=None; self._task_id=None
        self.setWindowTitle('AI能带目标读图 · 人工坐标校准'); self.resize(1050,820)
        layout=W.QVBoxLayout(self)
        note=W.QLabel('从原图近似读取设计目标；不是实验或求解数据，不能唯一反演结构。填写物理坐标后核对曲线。只有点击“请求AI读图”才发送原图和说明。');note.setWordWrap(True);layout.addWidget(note)
        row=W.QHBoxLayout(); layout.addLayout(row)
        self.load_button=W.QPushButton('选择原图'); self.load_button.clicked.connect(self._pick_image); row.addWidget(self.load_button)
        self.run_button=W.QPushButton('请求AI读图');self.run_button.clicked.connect(self._request_clicked);row.addWidget(self.run_button)
        self.cancel_button=W.QPushButton('取消请求');self.cancel_button.clicked.connect(self.cancel_run);self.cancel_button.setEnabled(False);row.addWidget(self.cancel_button)
        self.prompt=W.QLineEdit();self.prompt.setPlaceholderText('补充曲线选择、图号或来源；不会自动补齐缺失坐标');row.addWidget(self.prompt,1)
        split=W.QSplitter();layout.addWidget(split,1)
        self.scene=W.QGraphicsScene(self); self.view=W.QGraphicsView(self.scene);self.view.viewport().installEventFilter(self);self.view.setAccessibleName('原图与归一化曲线点预览');split.addWidget(self.view)
        self.plot=pg.PlotWidget(background='w');self.plot.setLabel('bottom','z',units='nm');self.plot.setLabel('left','目标能量',units='eV');self.plot.getAxis('left').enableAutoSIPrefix(False);self.plot.getAxis('bottom').enableAutoSIPrefix(False);split.addWidget(self.plot)
        from native_app.plots import compact_plot
        compact_plot(self.plot)
        fields=W.QGridLayout();layout.addLayout(fields);self.axis_fields=[];self.roi_fields=[]
        for i,label in enumerate(['左端z（nm）','右端z（nm）','上端能量（eV）','下端能量（eV）']):
            field=W.QLineEdit();field.setPlaceholderText('必须人工填写');self.axis_fields.append(field);fields.addWidget(W.QLabel(label),0,i);fields.addWidget(field,1,i);field.textChanged.connect(self._edited)
        for i,(label,value) in enumerate([('绘图区左x（0—1）','0'),('绘图区上y（0—1）','0'),('绘图区右x（0—1）','1'),('绘图区下y（0—1）','1')]):
            field=W.QLineEdit(value);self.roi_fields.append(field);fields.addWidget(W.QLabel(label),2,i);fields.addWidget(field,3,i);field.textChanged.connect(self._edited)
        self.table=W.QTableWidget(0,2);self.table.setHorizontalHeaderLabels(['整图x（0—1，向右）','整图y（0—1，向下）']);self.table.setMaximumHeight(150);self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);self.table.itemChanged.connect(self._edited);layout.addWidget(self.table)
        row=W.QHBoxLayout();layout.addLayout(row)
        add=W.QPushButton('添加点');add.clicked.connect(self._add_point);row.addWidget(add)
        remove=W.QPushButton('删除选中点');remove.clicked.connect(self._remove_points);row.addWidget(remove)
        self.details=W.QPlainTextEdit();self.details.setReadOnly(True);self.details.setMaximumHeight(95);layout.addWidget(self.details)
        self.resolved=W.QCheckBox('已逐项处理读图疑问，并人工填写/核对全部坐标锚点与能量参考');layout.addWidget(self.resolved)
        self.confirm=W.QCheckBox('目标曲线与坐标已核对');layout.addWidget(self.confirm)
        self.status=W.QLabel('尚未读图；物理坐标不会由AI推测。');self.status.setWordWrap(True);layout.addWidget(self.status)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self._apply);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.manager=TaskManager(self,current_context=lambda:(window.doc.project,window.doc.session_id));self.manager.completed.connect(self._completed);self.manager.failed.connect(self._failed)

    def eventFilter(self,obj,event):
        if obj is self.view.viewport() and event.type()==QtCore.QEvent.Type.Resize and self.image_data:
            self.view.fitInView(self.scene.sceneRect(),QtCore.Qt.AspectRatioMode.KeepAspectRatio)
        return super().eventFilter(obj,event)

    def set_image(self,data):
        if self.manager.pending_count:raise ValueError('请先取消或等待当前请求')
        validate_image(data);self.image_data=data;self.draft=None;self.value=None;self.context=None
        raw=base64.b64decode(data.split(',',1)[1]);self.pix=QtGui.QPixmap();self.pix.loadFromData(raw)
        self.table.setRowCount(0);self.plot.clear();self.details.clear();self.confirm.setChecked(False);self.resolved.setChecked(False)
        for field in self.axis_fields:field.clear()
        self._draw_source()

    def _pick_image(self):
        name,_=W.QFileDialog.getOpenFileName(self,'选择曲线原图','','图片 (*.png *.jpg *.jpeg *.webp)')
        if not name:return
        try:
            raw=Path(name).read_bytes()
            if len(raw)>5_900_000:raise ValueError('图片请压缩到5.9MB以内')
            mime='jpeg' if Path(name).suffix.lower() in ('.jpg','.jpeg') else Path(name).suffix[1:].lower()
            self.set_image('data:image/'+mime+';base64,'+base64.b64encode(raw).decode())
        except (ValueError,OSError) as e:self.status.setText(str(e))

    def request_read(self):
        if not self.image_data:raise ValueError('请先选择原图')
        if self.manager.pending_count:raise ValueError('已有读图请求运行中')
        self.draft=None;self.value=None;self.confirm.setChecked(False);self.resolved.setChecked(False)
        image=self.image_data;prompt=self.prompt.text();profile=self.profile.model_copy(deep=True)
        def read(progress,cancel):
            try:return extract_band(self.client,profile,image,prompt,cancel)
            except ValueError:
                if cancel():raise Cancelled()
                raise
        self._task_id=self.manager.submit('AI能带读图',self.window.doc.project,fn=read,document_session_id=self.window.doc.session_id,timeout=profile.timeout_seconds)
        self.load_button.setEnabled(False);self.run_button.setEnabled(False);self.cancel_button.setEnabled(True);self.status.setText('正在读取原图；可取消，结果仍需本地编辑和校准。')
        return self._task_id

    def _request_clicked(self):
        try:self.request_read()
        except ValueError as e:self.status.setText(str(e))

    def load_draft(self,draft,context=None):
        self.draft=BandDraft.model_validate(draft)
        if self.draft.image_data!=self.image_data:raise ValueError('读图结果不属于当前原图')
        self.context=context or TaskContext.create(self.window.doc.project,self.window.doc.session_id)
        self.table.blockSignals(True);self.table.setRowCount(len(self.draft.points))
        for r,p in enumerate(self.draft.points):
            for c,v in enumerate(p):self.table.setItem(r,c,W.QTableWidgetItem(str(v)))
        self.table.blockSignals(False)
        self.details.setPlainText('来源：'+self.draft.source+'\n方法：'+self.draft.method+'\n时间：'+self.draft.timestamp+'\n疑问：'+'；'.join(self.draft.questions)+'\n假设：'+'；'.join(self.draft.assumptions))
        self.confirm.setChecked(False);self.resolved.setChecked(False);self._draw_source();self._preview()

    def _completed(self,context,kind,value):
        self._finished_controls();self.load_draft(value,context);self.status.setText('读图完成；请修正点表、绘图区和nm/eV锚点，再逐项核对。')

    def _failed(self,context,state,error):
        self.draft=None;self.value=None;self._finished_controls();self.status.setText(state+'：'+error)

    def _finished_controls(self):
        self.load_button.setEnabled(True);self.run_button.setEnabled(True);self.cancel_button.setEnabled(False)

    def cancel_run(self):
        if self._task_id:self.manager.cancel(self._task_id)
        self.draft=None;self.value=None;self.confirm.setChecked(False)

    def _edited(self,*args):
        self.confirm.setChecked(False);self.resolved.setChecked(False);self.value=None;self._preview()

    def _table_draft(self):
        if self.draft is None:raise ValueError('尚无有效读图结果')
        if any(self.table.item(r,c) is None or not self.table.item(r,c).text().strip() for r in range(self.table.rowCount()) for c in range(2)):raise ValueError('请完整填写每个曲线点的x/y坐标')
        points=[tuple(float(self.table.item(r,c).text()) for c in range(2)) for r in range(self.table.rowCount())]
        return BandDraft.model_validate({**self.draft.model_dump(),'points':points})

    def _calibrated(self):
        return calibrate_band(self._table_draft(),*[float(f.text()) for f in self.axis_fields],plot_rect=tuple(float(f.text()) for f in self.roi_fields))

    def _preview(self):
        self.plot.clear()
        try:
            points=self._calibrated();self.plot.plot([p[0] for p in points],[p[1] for p in points],pen=pg.mkPen('#303030',width=1.5),symbol='o',symbolSize=5)
        except (ValueError,TypeError,AttributeError):pass
        self._draw_source()

    def _draw_source(self):
        self.scene.clear()
        if not self.image_data:return
        self.scene.addPixmap(self.pix)
        try:
            left,top,right,bottom=[float(f.text()) for f in self.roi_fields]
            self.scene.addRect(left*self.pix.width(),top*self.pix.height(),(right-left)*self.pix.width(),(bottom-top)*self.pix.height(),QtGui.QPen(QtGui.QColor('#c22b2b')))
            if self.draft:
                for x,y in self._table_draft().points:self.scene.addEllipse(x*self.pix.width()-2,y*self.pix.height()-2,4,4,QtGui.QPen(QtGui.QColor('#1561b1')))
        except (ValueError,TypeError,AttributeError):pass
        self.scene.setSceneRect(0,0,self.pix.width(),self.pix.height());self.view.fitInView(self.scene.sceneRect(),QtCore.Qt.AspectRatioMode.KeepAspectRatio)

    def _add_point(self):
        if self.table.rowCount()>=500:return
        self.table.insertRow(self.table.rowCount());self._edited()

    def _remove_points(self):
        for row in sorted({i.row() for i in self.table.selectedIndexes()},reverse=True):self.table.removeRow(row)
        self._edited()

    def prepare_value(self):
        if self.manager.pending_count:raise ValueError('请等待请求结束')
        if not self.context or not self.context.matches(self.window.doc.project,self.window.doc.session_id):raise ValueError('文档或输入已改变，读图结果已过期')
        points=self._calibrated();draft=self._table_draft()
        if draft.questions and not self.resolved.isChecked():raise ValueError('请逐项解决读图疑问并确认坐标依据')
        if not self.confirm.isChecked():raise ValueError('请勾选“目标曲线与坐标已核对”')
        axes=dict(zip(['z_min_nm','z_max_nm','energy_top_ev','energy_bottom_ev'],[float(f.text()) for f in self.axis_fields]))
        roi=dict(zip(['x_left','y_top','x_right','y_bottom'],[float(f.text()) for f in self.roi_fields]));calibration={**axes,**roi}
        sketch=dict(input_type='band',calibrated=True,image_data=self.image_data,relative_points=draft.points,calibration=calibration,fields=[dict(role='target_curve',raw_text=draft.source,method=draft.method+'; '+draft.timestamp,confidence_description='近似读图，经人工校准；设计目标，不是实验数据',confirmed=True)],alternatives=(draft.questions+draft.assumptions)[:20])
        self._preview()
        return dict(points=points,image_data=self.image_data,calibration=calibration,sketch=sketch)

    def _apply(self):
        try:self.value=self.prepare_value();self.accept()
        except ValueError as e:self.status.setText(str(e))

    def done(self,code):
        if self.manager.pending_count:self.cancel_run()
        if code!=W.QDialog.DialogCode.Accepted:self.value=None
        loop=QtCore.QEventLoop();timer=QtCore.QTimer();timer.setInterval(20)
        timer.timeout.connect(lambda:loop.quit() if not self.manager.pending_count else None)
        if self.manager.pending_count:timer.start();loop.exec();timer.stop()
        self.manager.pool.waitForDone()
        from native_app.plot_cleanup import close_plot_widgets
        close_plot_widgets(self.plot)
        super().done(code)
