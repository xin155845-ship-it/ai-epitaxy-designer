"""Native local sketch digitizer. Scale is explicitly calibrated by the engineer."""
import base64
from pathlib import Path
from PySide6 import QtCore, QtGui, QtWidgets as W

class ImageView(W.QGraphicsView):
    clicked=QtCore.Signal(float,float)
    def mousePressEvent(self,event):
        if event.button()==QtCore.Qt.MouseButton.LeftButton:
            p=self.mapToScene(event.position().toPoint());self.clicked.emit(p.x(),p.y())
        super().mousePressEvent(event)

class SketchDialog(W.QDialog):
    def __init__(self,parent=None):
        super().__init__(parent);self.setWindowTitle('草图导入与手工校准');self.resize(1000,760)
        self.data=None;self.anchors=[];self.trace=[];self.value=None
        layout=W.QVBoxLayout(self);layout.addWidget(W.QLabel('先导入图片，依次点击两个已知坐标点并填写其z/E，再点击曲线采样；坐标可随时重新校准。能量相对GaAs导带底。'))
        bar=W.QHBoxLayout();load=W.QPushButton('导入PNG / JPG / WebP');load.clicked.connect(self.load);bar.addWidget(load)
        reset=W.QPushButton('重选标定点与曲线');reset.clicked.connect(self.reset);bar.addWidget(reset);bar.addStretch();layout.addLayout(bar)
        self.view=ImageView();self.scene=W.QGraphicsScene(self);self.view.setScene(self.scene);self.view.clicked.connect(self.click);layout.addWidget(self.view,1)
        form=W.QHBoxLayout();self.coords=[]
        for label,value in [('标定点1 z（nm）',0),('E（eV）',.3),('标定点2 z（nm）',48),('E（eV）',0)]:
            form.addWidget(W.QLabel(label));box=W.QDoubleSpinBox();box.setDecimals(4);box.setRange(-1000,1000);box.setValue(value);self.coords.append(box);form.addWidget(box)
        layout.addLayout(form)
        self.status=W.QLabel('未导入图片');layout.addWidget(self.status)
        self.confirm=W.QCheckBox('我已核对标定点、坐标单位和能量参考；采样点作为设计目标，不是实验或求解数据。');layout.addWidget(self.confirm)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self.apply);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
    def load(self):
        name,_=W.QFileDialog.getOpenFileName(self,'导入本地草图','','图片 (*.png *.jpg *.jpeg *.webp)')
        if not name:return
        raw=Path(name).read_bytes()
        if len(raw)>8_000_000:W.QMessageBox.warning(self,'图片过大','请选择8MB以内的图片。');return
        pix=QtGui.QPixmap(name)
        if pix.isNull() or pix.width()*pix.height()>25_000_000:W.QMessageBox.warning(self,'无法读取','图片无效或像素超过2500万。');return
        ext=Path(name).suffix.lower();mime='jpeg' if ext in ('.jpg','.jpeg') else ext[1:]
        self.data='data:image/'+mime+';base64,'+base64.b64encode(raw).decode();self.pix=pix;self.reset()
    def reset(self):
        self.anchors=[];self.trace=[];self.scene.clear()
        if self.data:
            self.scene.addPixmap(self.pix);self.scene.setSceneRect(0,0,self.pix.width(),self.pix.height());self.view.fitInView(self.scene.sceneRect(),QtCore.Qt.AspectRatioMode.KeepAspectRatio);self.status.setText('请点击标定点1，然后标定点2。')
    def click(self,x,y):
        if not self.data or not (0<=x<=self.pix.width() and 0<=y<=self.pix.height()):return
        if len(self.anchors)<2:
            self.anchors.append((x,y));color='#c22b2b'
            self.status.setText('请点击标定点2。' if len(self.anchors)==1 else '填写两个标定点的真实坐标，然后沿目标曲线点击采样。')
        else:
            if len(self.trace)>=500:return
            self.trace.append((x,y));color='#1561b1';self.status.setText(f'已采样{len(self.trace)}点；按z坐标排序后应用目标。')
        radius=max(self.pix.width(),self.pix.height())/200
        self.scene.addEllipse(x-radius,y-radius,2*radius,2*radius,QtGui.QPen(QtGui.QColor(color)),QtGui.QBrush(QtGui.QColor(color)))
    def apply(self):
        try:
            if len(self.anchors)!=2 or len(self.trace)<2:raise ValueError('需要两个标定点和至少两个曲线采样点。')
            if not self.confirm.isChecked():raise ValueError('请先人工核对并勾选尺度确认。')
            (x1,y1),(x2,y2)=self.anchors;z1,e1,z2,e2=[w.value() for w in self.coords]
            if abs(x2-x1)<1 or abs(y2-y1)<1 or z1==z2 or e1==e2:raise ValueError('两个标定点须在横、纵坐标方向均不同。')
            points=sorted((z1+(x-x1)*(z2-z1)/(x2-x1),e1+(y-y1)*(e2-e1)/(y2-y1)) for x,y in self.trace)
            if any(z<0 for z,e in points):raise ValueError('采样z坐标不能为负，请核对标定。')
            if any(abs(points[i][0]-points[i+1][0])<1e-8 for i in range(len(points)-1)):raise ValueError('存在同一z的重复采样，请重选曲线点。')
            self.value={'points':points,'image_data':self.data,'calibration':dict(x1=x1,y1=y1,x2=x2,y2=y2,z1=z1,e1=e1,z2=z2,e2=e2)};self.accept()
        except ValueError as error:W.QMessageBox.warning(self,'校准尚未完成',str(error))
