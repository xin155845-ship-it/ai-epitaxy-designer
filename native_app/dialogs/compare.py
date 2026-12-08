from PySide6 import QtCore,QtWidgets as W
import pyqtgraph as pg
from native_app.plot_cleanup import close_plot_widgets
from pathlib import Path
import json
from backend.app.storage import store
from backend.app.comparison import ComparisonEntry,compare_results,export_comparison

class CompareDialog(W.QDialog):
    def __init__(self,parent=None):
        super().__init__(parent);self.setWindowTitle('多版本结果比较');self.resize(1200,780);self.entries=[];self.report=None
        layout=W.QHBoxLayout(self);left=W.QVBoxLayout();layout.addLayout(left,1);right=W.QVBoxLayout();layout.addLayout(right,3)
        left.addWidget(W.QLabel('选择1—4个保存版本；缺少结果时需先计算保存'))
        self.items=W.QListWidget();self.items.setSelectionMode(W.QAbstractItemView.SelectionMode.ExtendedSelection);left.addWidget(self.items,1)
        self.records=store.comparison_records()
        for r in self.records:self.items.addItem(f"{r['name']} · 版本{r['version']}\n{r['created_at'][:19]} · {'有计算结果' if r['result_key'] else '无计算结果'}")
        button=W.QPushButton('比较所选版本');button.clicked.connect(self.load_selected);left.addWidget(button)
        self.reference=W.QComboBox();self.reference.addItem('材料参考（显式移除各自全局平移）','material');self.reference.addItem('原始能量（保留各自全局平移）','absolute');right.addWidget(self.reference)
        self.coordinate=W.QComboBox();self.coordinate.addItem('原生长坐标z','growth');self.coordinate.addItem('以第一有源区界面配准','active_interface');right.addWidget(self.coordinate)
        self.reference.currentIndexChanged.connect(self.redraw);self.coordinate.currentIndexChanged.connect(self.redraw)
        self.plot=pg.PlotWidget(background='w');self.plot.addLegend();self.plot.setLabel('bottom','位置',units='nm');self.plot.setLabel('left','能量',units='eV');right.addWidget(self.plot,3)
        from native_app.plots import compact_plot
        compact_plot(self.plot)
        self.table=W.QTableWidget(0,7);self.table.setHorizontalHeaderLabels(['版本','电子E1（eV）','跃迁（eV）','ΔE1（eV）','Δ跃迁（eV）','片密度（cm⁻²）','max|Δφ|（V）']);self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);right.addWidget(self.table,1)
        self.details=W.QPlainTextEdit();self.details.setReadOnly(True);right.addWidget(self.details,1)
        export=W.QPushButton('导出比较ZIP（原始结果＋差异表＋SVG）');export.clicked.connect(self.export);right.addWidget(export)
    def load_selected(self):
        try:
            entries=[]
            for item in self.items.selectedItems():
                r=self.records[self.items.row(item)];result=store.load_result(r['result_key']) if r['result_key'] else None
                entries.append(ComparisonEntry(r['project_id'],r['version'],r['result_key'] or '',r['name']+' · v'+str(r['version']),result))
            compare_results(entries,self.reference.currentData(),self.coordinate.currentData())
            self.set_entries(entries)
        except ValueError as error:W.QMessageBox.warning(self,'无法比较',str(error))
    def set_entries(self,entries):self.entries=list(entries);self.redraw()
    def redraw(self,*args):
        if not self.entries:return
        self.report=compare_results(self.entries,self.reference.currentData(),self.coordinate.currentData());self.plot.clear()
        for curve,color in zip(self.report['curves'],['#303030','#a24d43','#796089','#426e60']):
            self.plot.plot(curve['z_nm'],curve['ec_ev'],pen=pg.mkPen(color,width=1.5),name=curve['label']+' Ec')
            self.plot.plot(curve['z_nm'],curve['ev_ev'],pen=pg.mkPen(color,width=1.5,style=QtCore.Qt.PenStyle.DashLine),name=curve['label']+' Ev')
        rows=self.report['differences'];self.table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,key in enumerate(['label','electron_ev','transition_ev','electron_delta_ev','transition_delta_ev','sheet_density_cm2','potential_delta_max_v']):
                v=row[key];self.table.setItem(i,j,W.QTableWidgetItem((f'{v:.4e}' if key=='sheet_density_cm2' else f'{v:.7f}') if isinstance(v,(float,int)) else str(v) if v is not None else '—'))
        self.details.setPlainText(json.dumps({k:self.report[k] for k in ['reference_mode','coordinate_mode','warnings','entries','layer_differences']},ensure_ascii=False,indent=2));self.plot.autoRange()
    def export(self):
        if not self.entries:return
        path,_=W.QFileDialog.getSaveFileName(self,'导出比较','多版本比较.zip','ZIP (*.zip)')
        if path:Path(path).write_bytes(export_comparison(self.entries,self.reference.currentData(),self.coordinate.currentData()))
    def done(self,code):
        close_plot_widgets(self.plot)
        super().done(code)
