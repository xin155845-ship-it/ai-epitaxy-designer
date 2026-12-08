"""Native electrostatic inputs with explicit references and boundary units."""
from PySide6 import QtWidgets as W
from backend.app.schemas import ElectrostaticConfig

def number(low,high,value,decimals=8):
    widget=W.QDoubleSpinBox();widget.setDecimals(decimals);widget.setRange(low,high);widget.setValue(value)
    widget.setKeyboardTracking(False);widget.setMinimumWidth(190)
    # Never relax a valid imported tolerance or round a boundary merely by
    # opening and accepting a dialog. The tooltip retains the exact original.
    widget._exact_original=float(value);widget._edited=False
    widget.setToolTip('完整输入值：'+repr(float(value))+'；未编辑时保留完整精度')
    widget.valueChanged.connect(lambda *_:setattr(widget,'_edited',True))
    return widget


def precise_value(widget):
    return widget.value() if widget._edited else widget._exact_original

class ElectrostaticsDialog(W.QDialog):
    def __init__(self,config,parent=None):
        super().__init__(parent);self.setWindowTitle('电静力学与电子自洽');self.resize(660,650);self.original=config.model_dump()
        layout=W.QVBoxLayout(self);basic=W.QGroupBox('基本设置');form=W.QFormLayout(basic);layout.addWidget(basic)
        self.mode=W.QComboBox()
        for text,key in [('材料带阶（不求解电荷反馈）','band_edges'),('给定电荷/边界电势（未自洽）','external_potential'),('平衡电子Schrödinger–Poisson','equilibrium_sp')]:self.mode.addItem(text,key)
        self.mode.setCurrentIndex(self.mode.findData(config.mode));form.addRow('计算模式',self.mode)
        for side,label in [('left','左端'),('right','右端')]:
            boundary=getattr(config,side+'_boundary');kind=W.QComboBox();kind.addItem('电势φ（V）','potential');kind.addItem('沿+z电位移D（C/m²）','displacement');kind.setCurrentIndex(kind.findData(boundary.kind))
            value=number(-1e9,1e9,boundary.value,10);setattr(self,side+'_kind',kind);setattr(self,side+'_value',value)
            row=W.QHBoxLayout();row.addWidget(kind);row.addWidget(value);form.addRow(label,row)
        self.fermi_mode=W.QComboBox();self.fermi_mode.addItem('固定费米能级EF','fixed_fermi');self.fermi_mode.addItem('固定电子面密度Ns','fixed_sheet_density');self.fermi_mode.setCurrentIndex(self.fermi_mode.findData(config.fermi_mode));form.addRow('电子占据控制',self.fermi_mode)
        self.fermi_level=number(-100,100,config.fermi_level_ev);self.sheet_density=number(0,1e21,config.sheet_density_cm2,2)
        form.addRow('EF（eV；绝对材料参考）',self.fermi_level);form.addRow('电子Ns（cm⁻²；非界面电荷）',self.sheet_density)
        hint=W.QLabel('EF以GaAs价带顶为零；全局能量平移仅改变显示，不改变这里的输入。\n边界电位移两端均沿生长+z取正，至少一端必须指定电势。\n电子自洽：全电离施主/受主、共同EF、封闭有限域ψ=0；空穴未计算。');hint.setWordWrap(True);layout.addWidget(hint)
        advanced=W.QGroupBox('高级收敛参数');af=W.QFormLayout(advanced);layout.addWidget(advanced)
        self.max_iterations=W.QSpinBox();self.max_iterations.setRange(10,1000);self.max_iterations.setValue(config.max_iterations)
        self.max_states=W.QSpinBox();self.max_states.setRange(16,512);self.max_states.setValue(config.max_states)
        self.potential_tolerance=number(1e-12,1,config.potential_tolerance_v,12);self.density_tolerance=number(1e-12,1,config.density_tolerance,12);self.mixing=number(.000001,1,config.mixing,6)
        for label,widget in [('最大迭代次数',self.max_iterations),('电势残差容差（V）',self.potential_tolerance),('相对密度残差容差',self.density_tolerance),('混合系数',self.mixing),('占据验证最大态数',self.max_states)]:af.addRow(label,widget)
        self.advanced=advanced;self.error=W.QLabel();self.error.setWordWrap(True);self.error.setStyleSheet('color:#a33224');layout.addWidget(self.error)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.mode.currentIndexChanged.connect(self.update_enabled);self.fermi_mode.currentIndexChanged.connect(self.update_enabled);self.update_enabled()
    def update_enabled(self):
        active=self.mode.currentData()!='band_edges';sp=self.mode.currentData()=='equilibrium_sp';fixed=self.fermi_mode.currentData()=='fixed_fermi'
        for widget in [self.left_kind,self.left_value,self.right_kind,self.right_value]:widget.setEnabled(active)
        self.fermi_mode.setEnabled(sp);self.fermi_level.setEnabled(sp and fixed);self.sheet_density.setEnabled(sp and not fixed);self.advanced.setEnabled(sp)
    def value(self):
        values=dict(self.original);values.update(mode=self.mode.currentData(),left_boundary={'kind':self.left_kind.currentData(),'value':precise_value(self.left_value)},right_boundary={'kind':self.right_kind.currentData(),'value':precise_value(self.right_value)},fermi_mode=self.fermi_mode.currentData(),fermi_level_ev=precise_value(self.fermi_level),sheet_density_cm2=precise_value(self.sheet_density),max_iterations=self.max_iterations.value(),potential_tolerance_v=precise_value(self.potential_tolerance),density_tolerance=precise_value(self.density_tolerance),mixing=precise_value(self.mixing),max_states=self.max_states.value())
        return ElectrostaticConfig.model_validate(values)
    def accept(self):
        try:self.value()
        except ValueError as error:self.error.setText(str(error));return
        super().accept()
