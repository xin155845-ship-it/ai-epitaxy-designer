from PySide6 import QtWidgets as W
from native_app.dialogs.electrostatics import number

class DopingDialog(W.QDialog):
    def __init__(self,layer,parent=None):
        super().__init__(parent);self.setWindowTitle('所选层施主与受主');form=W.QFormLayout(self)
        nd=layer.donors_cm3;na=layer.acceptors_cm3
        if not nd and not na:
            if layer.doping_type=='n':nd=layer.doping_cm3 or 0
            if layer.doping_type=='p':na=layer.doping_cm3 or 0
        self.donors=number(0,1e21,nd,2);self.acceptors=number(0,1e21,na,2)
        self.donors.setEnabled(not layer.locked);self.acceptors.setEnabled(not layer.locked)
        form.addRow('施主ND（cm⁻³）',self.donors);form.addRow('受主NA（cm⁻³）',self.acceptors)
        note=W.QLabel('电子自洽按完全电离计算固定体电荷q（ND−NA）。\n确认后转为显式ND/NA并清除旧版单通道掺杂。'+('\n此层已锁定，请先在层序表中解锁。' if layer.locked else ''));note.setWordWrap(True);form.addRow(note)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);buttons.button(W.QDialogButtonBox.StandardButton.Ok).setEnabled(not layer.locked);buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);form.addRow(buttons)
    def value(self):return {'donors_cm3':self.donors.value(),'acceptors_cm3':self.acceptors.value(),'doping_type':'none','doping_cm3':None}
