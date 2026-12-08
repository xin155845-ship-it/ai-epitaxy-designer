"""Display rounded numbers; editors receive their full stored precision."""
from PySide6 import QtCore as C,QtWidgets as W


class PrecisionDelegate(W.QStyledItemDelegate):
    def setEditorData(self,editor,index):
        raw=index.data(C.Qt.ItemDataRole.UserRole)
        if isinstance(editor,W.QLineEdit) and isinstance(raw,(int,float)):
            editor.setText(repr(raw));editor.selectAll()
        else:super().setEditorData(editor,index)


class MaterialDelegate(W.QStyledItemDelegate):
    def __init__(self,materials,parent=None):super().__init__(parent);self.materials=materials
    def createEditor(self,parent,option,index):
        editor=W.QComboBox(parent);editor.addItems(self.materials());return editor
    def setEditorData(self,editor,index):editor.setCurrentText(index.data())
    def setModelData(self,editor,model,index):model.setData(index,editor.currentText())
