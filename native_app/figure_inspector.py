"""Reusable native inspectors for validated plot specifications."""
from PySide6 import QtWidgets as W


def install_inspector(window,layout):
    w=window;tabs=W.QTabWidget();tabs.setAccessibleName('图表属性检查器')
    def page(title):
        body=W.QWidget();form=W.QFormLayout(body);tabs.addTab(body,title);return form
    def number(low,high,value,decimals=1):
        widget=W.QDoubleSpinBox();widget.setRange(low,high);widget.setDecimals(decimals);widget.setValue(value);return widget
    form=page('曲线')
    w.series_label=W.QLineEdit();w.series_color=W.QComboBox();w.series_style=W.QComboBox()
    for label,key in [('自动','auto'),('蓝','blue'),('橙','orange'),('绿','green'),('红','red'),('紫','purple'),('黑','black')]:w.series_color.addItem(label,key)
    for label,key in [('实线','solid'),('虚线','dashed'),('点线','dotted'),('点划线','dashdot')]:w.series_style.addItem(label,key)
    w.series_width=number(.1,6,1.6);w.series_visible=W.QCheckBox('显示此曲线');w.series_visible.setChecked(True)
    w.series_marker=W.QComboBox()
    for label,key in [('无','none'),('圆','circle'),('方','square'),('三角','triangle'),('叉','cross'),('点','point')]:w.series_marker.addItem(label,key)
    w.marker_size=number(1,16,4)
    for label,field in [('图例名称',w.series_label),('颜色',w.series_color),('线型',w.series_style),('线宽（pt）',w.series_width),('',w.series_visible)]:form.addRow(label,field)
    form.addRow('标记',w.series_marker);form.addRow('标记大小',w.marker_size)
    button=W.QPushButton('应用到选中曲线');button.clicked.connect(w.edit_series);form.addRow(button)
    form=page('版式')
    w.preset=W.QComboBox();w.preset.addItems(['自定义','论文单栏 · 85mm','论文双栏 · 180mm','报告 · 160mm'])
    w.width_mm=number(50,500,180);w.height_mm=number(40,500,120);w.export_dpi=W.QSpinBox();w.export_dpi.setRange(72,1200);w.export_dpi.setValue(300)
    w.font_family=W.QComboBox();w.font_family.addItems(['Arial','Times New Roman','Microsoft YaHei','SimSun','DejaVu Sans'])
    w.font_size=W.QSpinBox();w.font_size.setRange(7,24);w.font_size.setValue(10)
    w.grid_check=W.QCheckBox('网格');w.legend_check=W.QCheckBox('图例');w.grid_check.setChecked(False);w.legend_check.setChecked(True)
    w.caption=W.QLineEdit();w.caption.setPlaceholderText('来源、测量条件或图注')
    for label,field in [('模板',w.preset),('宽（mm）',w.width_mm),('高（mm）',w.height_mm),('位图DPI',w.export_dpi),('字体',w.font_family),('字号（pt）',w.font_size),('',w.grid_check),('',w.legend_check),('图注',w.caption)]:form.addRow(label,field)
    def preset(index):
        values={1:(85,65,8),2:(180,115,10),3:(160,100,11)}
        if index in values:
            width,height,size=values[index];w.width_mm.setValue(width);w.height_mm.setValue(height);w.font_size.setValue(size)
    w.preset.currentIndexChanged.connect(preset)
    form=page('坐标')
    w.axis_panel=W.QSpinBox();w.axis_panel.setRange(1,9);w.axis_fields={}
    w.share_x=W.QCheckBox('关联横轴');w.share_y=W.QCheckBox('关联纵轴');form.addRow(w.share_x,w.share_y)
    form.addRow('子图',w.axis_panel)
    for key,label in [('x_label','横轴名称'),('y_label','纵轴名称'),('x_min','横轴最小值'),('x_max','横轴最大值'),('y_min','纵轴最小值'),('y_max','纵轴最大值')]:
        edit=W.QLineEdit();edit.setPlaceholderText('自动；单位始终来自数据');form.addRow(label,edit);w.axis_fields[key]=edit
    w.axis_panel.valueChanged.connect(w.select_axis)
    button=W.QPushButton('应用坐标');button.clicked.connect(w.edit_axis);form.addRow(button)
    form=page('标注')
    w.annotation_list=W.QListWidget();w.annotation_list.setMaximumHeight(110);form.addRow(w.annotation_list)
    w.annotation_kind=W.QComboBox();w.annotation_kind.addItem('文字','text');w.annotation_kind.addItem('水平参考线','hline');w.annotation_kind.addItem('垂直参考线','vline')
    w.annotation_panel=W.QSpinBox();w.annotation_panel.setRange(1,9)
    w.annotation_x=W.QLineEdit('0');w.annotation_y=W.QLineEdit('0');w.annotation_text=W.QLineEdit()
    for label,field in [('类型',w.annotation_kind),('子图',w.annotation_panel),('x（当前轴单位）',w.annotation_x),('y（当前轴单位）',w.annotation_y),('文字',w.annotation_text)]:form.addRow(label,field)
    add=W.QPushButton('添加参考标注');add.clicked.connect(lambda:w.safe(w.add_annotation));form.addRow(add)
    remove=W.QPushButton('删除选中标注');remove.clicked.connect(lambda:w.safe(w.remove_annotation));form.addRow(remove)
    layout.insertWidget(layout.indexOf(w.prompt),tabs)
    w.inspector_tabs=tabs
    w.curves.currentRowChanged.connect(w.select_curve)
