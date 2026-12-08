from PySide6 import QtWidgets as W
from backend.app.schemas import SearchOptionsV2

class ScoreItem(W.QTableWidgetItem):
    def __init__(self,value):
        super().__init__(f'{value:.4f}');self.value=float(value)
    def __lt__(self,other):
        return self.value<other.value if isinstance(other,ScoreItem) else super().__lt__(other)

class SearchDialog(W.QDialog):
    def __init__(self,project,parent=None):
        super().__init__(parent);self.setWindowTitle('候选设计搜索');self.project=project;layout=W.QFormLayout(self);self.ranges={}
        for label,key,lo,hi,default in [('阱宽（nm）','well_width_range_nm',.2,40,(4,14)),('阱间势垒（nm）','inner_barrier_range_nm',.2,40,(1,8)),('Al组分','al_fraction_range',0,.35,(.15,.35))]:
            row=W.QHBoxLayout();boxes=[]
            for val in default:
                box=W.QDoubleSpinBox();box.setDecimals(3);box.setRange(lo,hi);box.setValue(val);row.addWidget(box);box.valueChanged.connect(self.estimate);boxes.append(box)
            self.ranges[key]=boxes;layout.addRow(label,row)
            if key=='inner_barrier_range_nm' and project.target.well_count==1:
                for box in boxes:box.setEnabled(False)
        self.outer=W.QDoubleSpinBox();self.outer.setRange(.2,200);self.outer.setValue(20);layout.addRow('左右外侧势垒各（nm）',self.outer)
        self.samples=W.QSpinBox();self.samples.setRange(2,6);self.samples.setValue(3);self.samples.valueChanged.connect(self.estimate);layout.addRow('每个启用维度采样数',self.samples)
        self.budget=W.QSpinBox();self.budget.setRange(1,5000);self.budget.setValue(500);self.budget.valueChanged.connect(self.estimate);layout.addRow('最多计算次数',self.budget)
        self.weights={}
        for key,label in [('width','阱宽权重'),('barrier','带阶权重'),('transition','跃迁权重'),('curve_rmse','曲线误差权重')]:
            box=W.QDoubleSpinBox();box.setRange(0,100);box.setValue(1);self.weights[key]=box;layout.addRow(label,box)
        self.hard=W.QCheckBox('启用跃迁硬容差');self.hard.setEnabled(project.target.calibrated and project.target.transition_ev is not None);self.tolerance=W.QDoubleSpinBox();self.tolerance.setRange(0,2);self.tolerance.setDecimals(4);self.tolerance.setValue(.01);layout.addRow(self.hard,self.tolerance)
        self.expected=W.QLabel();layout.addRow(self.expected)
        note=W.QLabel('GaAs/AlGaAs · 300K · 零偏压\n外侧势垒固定；阱间势垒独立搜索。采用候选前将按完整设置复算。\n分数越小越接近启用目标，未校准时只比较拓扑。');note.setWordWrap(True);layout.addRow(note)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self.check_accept);buttons.rejected.connect(self.reject);layout.addRow(buttons);self.estimate()
    def options(self):
        return SearchOptionsV2(**{k:tuple(x.value() for x in boxes) for k,boxes in self.ranges.items()},outer_barrier_nm=self.outer.value(),samples_per_axis=self.samples.value(),weights={k:v.value() for k,v in self.weights.items()},max_evaluations=self.budget.value(),max_transition_error_ev=self.tolerance.value() if self.hard.isChecked() else None)
    def estimate(self,*args):
        if not hasattr(self,'expected'):return
        total=1
        for key,boxes in self.ranges.items():
            if key=='inner_barrier_range_nm' and self.project.target.well_count==1:continue
            total*=1 if boxes[0].value()==boxes[1].value() else self.samples.value()
        self.expected.setText(f'预计计算{total}次；预算{self.budget.value()}次')
    def check_accept(self):
        try:
            options=self.options();total=1
            for key,boxes in self.ranges.items():
                if key=='inner_barrier_range_nm' and self.project.target.well_count==1:continue
                total*=1 if boxes[0].value()==boxes[1].value() else options.samples_per_axis
            if total>options.max_evaluations:raise ValueError('计算次数超过预算')
            self.accept()
        except ValueError as e:W.QMessageBox.warning(self,'搜索设置未通过',str(e))
