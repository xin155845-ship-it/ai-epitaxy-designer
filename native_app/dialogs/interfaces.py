"""Interface edits stay bound to adjacent stable layer IDs."""
from PySide6 import QtCore, QtWidgets as W
from backend.app.schemas import InterfaceParameters

class InterfacesDialog(W.QDialog):
    def __init__(self,project,parent=None):
        super().__init__(parent);self.setWindowTitle('相邻界面电荷与组分过渡');self.resize(850,420);self.records=[];self.original={}
        layout=W.QVBoxLayout(self);note=W.QLabel('固定界面电荷：σ=qNs，Ns可正可负；正方向为生长+z。FWHM为组分高斯过渡宽度（nm）。\n来源可记录文献或估算；数据保持绑定到相邻层ID。改变层序导致界面失配时将拒绝，请先移除该界面参数。');note.setWordWrap(True);layout.addWidget(note)
        self.table=W.QTableWidget(0,6);self.table.setHorizontalHeaderLabels(['相邻层（生长方向）','有符号Ns（cm⁻²）','FWHM（nm）','来源','备注','移除绑定']);self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);layout.addWidget(self.table)
        existing={(x.left_layer_id,x.right_layer_id):x for x in project.interfaces};layers=project.structure.layers;self.table.setRowCount(max(0,len(layers)-1))
        for i,(left,right) in enumerate(zip(layers,layers[1:])):
            pair=(left.id,right.id);record=existing.get(pair,InterfaceParameters(left_layer_id=left.id,right_layer_id=right.id));self.records.append(record);self.original[pair]=record if pair in existing else None
            for col,value in enumerate([f'{i+1}→{i+2} {left.material}/{right.material}',repr(record.sheet_density_cm2),repr(record.grading_width_nm),record.source,record.notes]):
                item=W.QTableWidgetItem(value)
                if col==0 or left.locked or right.locked:item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(i,col,item)
            remove=W.QTableWidgetItem();remove.setFlags(QtCore.Qt.ItemFlag.ItemIsSelectable|QtCore.Qt.ItemFlag.ItemIsUserCheckable|(QtCore.Qt.ItemFlag.NoItemFlags if left.locked or right.locked else QtCore.Qt.ItemFlag.ItemIsEnabled));remove.setCheckState(QtCore.Qt.CheckState.Unchecked);self.table.setItem(i,5,remove)
        self.error=W.QLabel();self.error.setWordWrap(True);self.error.setStyleSheet('color:#a33224');layout.addWidget(self.error)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
    def value(self):
        result=[]
        for i,record in enumerate(self.records):
            if self.table.item(i,5).checkState()==QtCore.Qt.CheckState.Checked:continue
            value=record.model_dump();value.update(sheet_density_cm2=float(self.table.item(i,1).text()),grading_width_nm=float(self.table.item(i,2).text()),source=self.table.item(i,3).text(),notes=self.table.item(i,4).text());parsed=InterfaceParameters.model_validate(value)
            # Untouched unconfigured rows stay absent. Existing zero-valued records
            # remain intact (including locked records) until explicitly removed.
            pair=(parsed.left_layer_id,parsed.right_layer_id)
            if self.original.get(pair) is not None or parsed.sheet_density_cm2 or parsed.grading_width_nm or parsed.notes or parsed.source not in ('','manual'):result.append(parsed)
        return result
    def accept(self):
        try:self.value()
        except ValueError as error:self.error.setText(str(error));return
        super().accept()
