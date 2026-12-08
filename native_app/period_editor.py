"""Common editor for linked ordinary and exploratory layers."""
from PySide6 import QtWidgets as W

from backend.app.periods import block_rows, neighboring_interfaces, mark_repeated_layers


def label_period_rows(table,layers):
    for i,layer in enumerate(layers):
        tag=layer.period
        header=W.QTableWidgetItem(str(i+1) if tag is None else f'{i+1}  ·  {tag.cycle}.{tag.slot}')
        if tag:
            header.setToolTip(f'第{i+1}层 · 第{tag.cycle}周期 · 周期内第{tag.slot}层')
        table.setVerticalHeaderItem(i,header)


def bind_existing(document, start, width, cycles):
    ordinary = hasattr(document, 'project')
    layers = document.project.structure.layers if ordinary else document.value.layers
    end = start + width * cycles
    if start < 0 or width < 1 or cycles < 2 or end > len(layers):
        raise ValueError('周期范围超出当前层表')
    for offset,layer in enumerate(layers[start:end]):
        if layer.locked:
            raise ValueError('选中范围包含锁定层')
        if layer.period:
            raise ValueError('选中范围已包含周期成员')
        if layer.material != layers[start + offset % width].material:
            raise ValueError('每个周期的材料层序必须一致')
    if ordinary:
        document.change(lambda data: mark_repeated_layers(data['structure']['layers'],start,width,cycles))
    else:
        data=document.value.model_dump()
        mark_repeated_layers(data['layers'],start,width,cycles)
        document.replace(data)


def edit_period(parent, document, index, refresh):
    ordinary = hasattr(document,'project')
    layers = document.project.structure.layers if ordinary else document.value.layers
    if not 0 <= index < len(layers):
        raise ValueError('请先选中周期块中的一层')
    layer=layers[index]
    if not layer.period:
        width,ok=W.QInputDialog.getInt(parent,'登记已有周期层序',f'以第{index+1}层为起点，每个周期几层？',1,1,len(layers)-index)
        if not ok:return
        maximum=(len(layers)-index)//width
        if maximum<2:raise ValueError('选定起点之后不足两个完整周期')
        cycles,ok=W.QInputDialog.getInt(parent,'登记已有周期层序','连续周期数（保留已有厚度与界面）',maximum,2,maximum)
        if not ok:return
        bind_existing(document,index,width,cycles)
        refresh()
        layers=document.project.structure.layers if ordinary else document.value.layers
        layer=layers[index]
    candidates=block_rows(layers,index)
    dialog=W.QDialog(parent)
    dialog.setWindowTitle('编辑周期层')
    form=W.QFormLayout(dialog)
    form.addRow('当前选择',W.QLabel(f'第{layer.period.cycle}周期 · 周期内第{layer.period.slot}层 · {layer.material}'))
    scope=W.QComboBox()
    scope.addItem('仅当前周期','selected')
    scope.addItem(f'全部{len(candidates)}个周期的同位置层','all')
    form.addRow('修改范围',scope)
    fields=W.QComboBox()
    for key,label in [('thickness_nm','厚度（nm）'),('donors_cm3','施主浓度（cm⁻³）'),('acceptors_cm3','受主浓度（cm⁻³）')]:
        fields.addItem(label,key)
    if ordinary and layer.material=='AlGaAs':fields.addItem('Al组分','al_fraction')
    form.addRow('修改参数',fields)
    value=W.QLineEdit(str(layer.thickness_nm))
    fields.currentIndexChanged.connect(lambda:value.setText(str(getattr(layer,fields.currentData()))))
    form.addRow('新值',value)
    details=W.QPlainTextEdit();details.setReadOnly(True)
    form.addRow('涉及层和相邻界面',details)
    def preview():
        rows=candidates if scope.currentData()=='all' else [index]
        interfaces=neighboring_interfaces(rows,len(layers))
        details.setPlainText('当前值：'+'、'.join(f'第{i+1}层 {getattr(layers[i],fields.currentData()):g}' for i in rows)
            +'\n相邻界面：'+'、'.join(f'{a+1}/{b+1}' for a,b in interfaces))
    scope.currentIndexChanged.connect(preview)
    fields.currentIndexChanged.connect(preview)
    preview()
    buttons=W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok|W.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
    if dialog.exec()==W.QDialog.DialogCode.Accepted:
        document.edit_period(index,scope.currentData(),fields.currentData(),float(value.text()))
        refresh()
