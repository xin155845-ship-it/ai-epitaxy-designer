from __future__ import annotations
import json, copy, hashlib
from pathlib import Path
import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets as W
import pyqtgraph as pg
from backend.app.schemas import Project, Layer, SearchOptions, ParameterScan, JobRecord
from backend.app.physics.core import simulate, input_hash, material
from backend.app.design.search import template, search, scan
from backend.app.storage import store,recovery
from backend.app.exports import export_bundle
from backend.app.runtime import resource_root, user_data_dir
from native_app.model import Document
from native_app.plots import draw_bands,draw_electrostatics,draw_iteration_history
from native_app.plot_cleanup import close_plot_widgets
from backend.app.release import VERSION
from backend.app.band_data import band_curve,domain
from native_app.task_manager import TaskManager
from native_app.dialogs.search import ScoreItem
from backend.app.fingerprints import TaskContext,design_key,result_matches

pg.setConfigOptions(background='w',foreground='#28323c',antialias=True)

class MainWindow(W.QMainWindow):
    def __init__(self,*,recovery_prompt=True):
        super().__init__(); self.doc=Document(template()); self.job=None; self.candidates=[];self.last_diagnostic=None;self.diagnostic_context=None
        self.tasks=TaskManager(self,current_context=lambda:(self.doc.project,self.doc.session_id));self.pool=self.tasks.pool
        self.tasks.completed.connect(self.task_finished);self.tasks.failed.connect(self.task_failed);self.tasks.progressed.connect(self.task_progress);self.tasks.state_changed.connect(self.record_task)
        if hasattr(self.tasks,'diagnostic_ready'):self.tasks.diagnostic_ready.connect(self.task_diagnostic)
        self.draft_timer=QtCore.QTimer(self);self.draft_timer.setSingleShot(True);self.draft_timer.timeout.connect(self.autosave)
        self.draft_max_timer=QtCore.QTimer(self);self.draft_max_timer.setSingleShot(True);self.draft_max_timer.timeout.connect(self.autosave)
        self.setWindowTitle('AI能带与外延结构设计平台 · 桌面版[*]'); self.resize(1500,940)
        icon=resource_root()/'assets/app_icon.ico'
        if icon.exists():self.setWindowIcon(QtGui.QIcon(str(icon)))
        self.setMinimumSize(1080,720); self.build(); self.refresh()
        from native_app.ai_panel import AIPanel
        self.ai_panel=AIPanel(self);self.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea,self.ai_panel)
        ai_menu=self.menuBar().addMenu('AI助手(&A)');ai_menu.addAction(self.ai_panel.toggleViewAction())
        self.tools.addSeparator()
        self.sentence_action=self.action(ai_menu,'一句话搭建结构…',self.ai_panel.open_sentence)
        self.sentence_action.setObjectName('sentenceStructureAction')
        self.action(ai_menu,'AI生成结构与参数（高级预览）',self.ai_panel.open_advanced_input)
        self.action(ai_menu,'仅补充当前结构参数',lambda:(self.ai_panel.show(),self.ai_panel.request('fill')))
        self.action(ai_menu,'打开探索项目…',lambda:self.ai_panel.safe(self.ai_panel.open_exploration_project))
        self.action(ai_menu,'商用API与自定义配置…',self.ai_panel.open_settings)
        self.action(ai_menu,'AI实时运行中心…',self.ai_panel.show_run_monitor)
        self.action(ai_menu,'资料、项目约束与材料候选…',self.ai_panel.sources_dialog)
        self.action(ai_menu,'扫描、优化与实验对照…',self.ai_panel.research_dialog)
        self.action(ai_menu,'批量变体与计算队列…',self.ai_panel.batch_dialog)
        self.action(ai_menu,'能带图辅助录入…',self.ai_panel.band_dialog)
        self.action(ai_menu,'保存版本的AI对比说明…',lambda:self.ai_panel.safe(self.ai_panel.compare_dialog))
        self.action(ai_menu,'结构模板与层块库…',lambda:self.ai_panel.safe(self.ai_panel.template_dialog))
        self.action(ai_menu,'可编辑报告与复现包…',self.ai_panel.export_report)
        catalog_menu=self.menuBar().addMenu('结构库(&S)')
        self.action(catalog_menu,'常见外延结构库…',self.structure_catalog_dialog,toolbar=True)
        self.ai_panel.hide()
        self.figure_windows=[]
        figure_menu=self.menuBar().addMenu('绘图与性能(&P)')
        self.action(figure_menu,'独立科学绘图工作台…',self.figure_dialog,toolbar=True)
        self.action(figure_menu,'器件性能分析与AI估算…',self.performance_dialog,toolbar=True)
        self.action(figure_menu,'FP腔模与DBR光学…',self.optics_dialog)
        self.action(figure_menu,'独立样品光谱对照…',self.validate_holdout)
        self.action(figure_menu,'导出当前结构矢量示意SVG…',self.structure_svg)
        self.performance_windows=[]
        self.exploration_windows=[]
        from native_app.shell import install
        install(self)
        from native_app.floating_ai import FloatingAIController
        from native_app.analysis_regions import register_main
        self.floating_ai=FloatingAIController(self);self.ai_performance_button=self.floating_ai.button
        register_main(self.floating_ai,self)
        self.action(ai_menu,'复位AI悬浮按钮',self.floating_ai.reset_position)
        if recovery_prompt:QtCore.QTimer.singleShot(500,self.offer_recovery)
        self.statusBar().showMessage('就绪 · 本地原生桌面 · NSM GaAs/AlGaAs · 300K')
    def action(self,menu,text,fn,shortcut=None,icon=None,toolbar=False):
        a=QtGui.QAction(text,self)
        from native_app.actions.registry import register
        register(a,fn)
        if shortcut:a.setShortcut(shortcut)
        if icon is not None:a.setIcon(self.style().standardIcon(icon))
        a.triggered.connect(lambda checked=False:self.safe(fn));menu.addAction(a)
        if toolbar:self.tools.addAction(a)
        return a

    def figure_dialog(self):
        from native_app.figure_window import FigureWindow
        from native_app.workspace_context import figure_assets
        assets=figure_assets(self)
        figure=FigureWindow(self,assets)
        from backend.app.fingerprints import digest
        page=self.active_exploration()
        figure.portable_origin=digest((page.read_value() if page else self.doc.project).model_dump(mode='json'))
        self.figure_windows.append(figure);figure.show();return figure

    def performance_dialog(self):
        from native_app.dialogs.performance import PerformanceDialog
        dialog=PerformanceDialog(self);self.performance_windows.append(dialog);dialog.show();return dialog

    def make_ai_performance_button(self):
        return self.floating_ai.button

    def performance_context(self):
        from backend.app.performance.device_prediction import context_payload
        from native_app.workspace_context import active_context
        context=active_context(self)
        return context_payload(context.kind,context.identity,context.value,context.result)

    def ai_performance_dialog(self,context_provider=None,autostart=False):
        from native_app.dialogs.device_prediction import DevicePredictionDialog
        dialog=DevicePredictionDialog(self,context_provider=context_provider)
        self.performance_windows.append(dialog);dialog.show()
        if autostart:QtCore.QTimer.singleShot(0,lambda:dialog.start() if dialog.isVisible() and not dialog._closing else None)
        return dialog

    def optics_dialog(self):
        from native_app.dialogs.optics import OpticsDialog
        dialog=OpticsDialog(self);self.performance_windows.append(dialog);dialog.show();return dialog

    def validate_holdout(self):
        from native_app.dialogs.holdout_validation import HoldoutValidationDialog
        self.safe(lambda: HoldoutValidationDialog(self).exec())

    def structure_svg(self):
        from backend.app.figures.structure_render import render_structure
        path,_=W.QFileDialog.getSaveFileName(self,'导出非比例结构示意','','SVG (*.svg)')
        if path:Path(path).write_text(render_structure(self.doc.project).svg,encoding='utf-8')

    def structure_catalog_dialog(self):
        from native_app.dialogs.structure_catalog import StructureCatalogDialog
        dialog=StructureCatalogDialog(self)
        if dialog.exec()==W.QDialog.DialogCode.Accepted:
            self.ai_panel.show();self.ai_panel.preview_compiled(dialog.value)
    def safe(self,fn):
        try:return fn()
        except Exception as e:
            self.log.appendPlainText('操作失败：'+str(e)); W.QMessageBox.warning(self,'操作未完成',str(e))
    def build(self):
        self.tools=self.addToolBar('常用操作');self.tools.setMovable(False)
        self.tools.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        f=self.menuBar().addMenu('文件(&F)'); e=self.menuBar().addMenu('编辑(&E)'); c=self.menuBar().addMenu('计算(&C)');v=self.menuBar().addMenu('视图(&V)');h=self.menuBar().addMenu('帮助(&H)')
        self.action(f,'新建单阱',lambda:self.new(1),'Ctrl+N',W.QStyle.StandardPixmap.SP_FileIcon,True)
        self.action(f,'新建双阱',lambda:self.new(2))
        self.action(f,'打开项目…',self.open_file,'Ctrl+O',W.QStyle.StandardPixmap.SP_DialogOpenButton,True)
        from native_app.portable_workspace import recent_menu
        recent=f.addMenu('最近文件')
        recent.aboutToShow.connect(lambda:recent_menu(self,recent))
        self.action(f,'项目库与版本…',self.library)
        self.action(f,'恢复未保存编辑…',self.offer_recovery)
        self.action(f,'搜索与扫描历史…',self.history_dialog)
        self.save_action=self.action(f,'保存项目',self.save,'Ctrl+S',W.QStyle.StandardPixmap.SP_DialogSaveButton,True)
        self.action(f,'保存便携项目包…',self.save_portable_dialog,'Ctrl+Shift+S')
        from native_app.portable_workspace import show_provenance
        self.action(f,'查看项目包内的来源记录…',lambda:show_provenance(self))
        self.action(f,'另存JSON…',self.save_json)
        self.action(f,'导入草图与手工校准…',self.import_sketch)
        self.action(f,'导出计算包…',self.export,'Ctrl+E')
        self.action(f,'导出未收敛诊断包…',self.export_diagnostic)
        self.action(f,'退出',self.close,'Alt+F4')
        self.undo_action=self.action(e,'撤销',lambda:self.history(False),'Ctrl+Z')
        self.redo_action=self.action(e,'重做',lambda:self.history(True),'Ctrl+Y')
        self.tools.addSeparator()
        self.run_action=self.action(c,'计算能带',self.calculate,'F5',W.QStyle.StandardPixmap.SP_MediaPlay,True)
        self.action(c,'候选搜索…',self.search_dialog)
        self.action(c,'参数扫描与动态能带图集…',self.scan_dialog)
        self.action(c,'电静力学设置…',self.electrostatics_dialog)
        self.action(e,'所选层施主/受主…',self.doping_dialog)
        self.action(e,'相邻界面参数…',self.interfaces_dialog)
        self.cancel_action=self.action(c,'取消任务',self.cancel,None,W.QStyle.StandardPixmap.SP_MediaStop,True);self.cancel_action.setEnabled(False)
        self.action(v,'适应绘图区',self.fit_plots,'Ctrl+0')
        self.action(v,'保存窗口截图…',self.screenshot)
        self.action(v,'多版本结果比较…',self.compare_dialog)
        self.action(h,'模型与材料来源',self.sources)
        self.action(h,'关于桌面版',lambda:W.QMessageBox.information(self,'关于','AI Epitaxy Designer '+VERSION+'\nQt原生桌面窗口，全部数值计算在本机完成。\n通用一维电静力学框架；已验证材料为NSM GaAs/AlGaAs、300K、(001)、无应变。\n电子自洽暂不含空穴、输运与实验校准。'))
        root=W.QSplitter()
        self.project_tabs=W.QTabWidget();self.project_tabs.setDocumentMode(True);self.project_tabs.addTab(root,'当前GaAs/AlGaAs项目')
        self.setCentralWidget(self.project_tabs);self.normal_workspace=root
        self.project_tabs.currentChanged.connect(self.workspace_changed)
        left=W.QWidget();ll=W.QVBoxLayout(left);ll.setContentsMargins(10,10,8,8)
        title=W.QLabel('外延结构');title.setObjectName('sectionTitle');ll.addWidget(title)
        self.name=W.QLineEdit();self.name.setPlaceholderText('项目名称');self.name.editingFinished.connect(self.rename);ll.addWidget(self.name)
        self.stack_note=W.QLabel('生长方向：从上到下   |   衬底：GaAs (001)');ll.addWidget(self.stack_note)
        self.layers=W.QTableWidget(0,5);self.layers.setHorizontalHeaderLabels(['材料','Al组分x','厚度（nm）','锁定','备注'])
        from native_app.layer_delegate import PrecisionDelegate
        self.layers.setItemDelegate(PrecisionDelegate(self.layers))
        self.layers.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        self.layers.setSelectionMode(W.QAbstractItemView.SelectionMode.ContiguousSelection)
        self.layers.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Interactive)
        for i,width in enumerate([86,80,90,48,130]):self.layers.setColumnWidth(i,width)
        self.layers.horizontalHeader().setStretchLastSection(True)
        self.layers.cellChanged.connect(self.layer_edit);self.layers.setMinimumHeight(185);ll.addWidget(self.layers,1)
        row=W.QHBoxLayout()
        for text,fn in [('添加',self.add_layer),('复制',self.copy_layer),('删除',self.delete_layer),('上移',lambda:self.move(-1)),('下移',lambda:self.move(1))]:
            b=W.QPushButton(text);b.clicked.connect(lambda checked=False,fn=fn:self.safe(fn));row.addWidget(b)
        ll.addLayout(row)
        repeat=W.QPushButton('选中层块 → 周期结构…');repeat.clicked.connect(lambda:self.safe(self.repeat_layers));ll.addWidget(repeat)
        edit_block=W.QPushButton('编辑周期层…')
        edit_block.clicked.connect(lambda:self.safe(self.edit_period))
        ll.addWidget(edit_block)
        self.summary=W.QLabel();ll.addWidget(self.summary)
        settings=W.QWidget();settings_layout=W.QVBoxLayout(settings);settings_layout.setContentsMargins(0,0,0,0)
        device=W.QGroupBox('电静力学与电荷');df=W.QVBoxLayout(device)
        self.device_mode=W.QLabel();self.device_mode.setWordWrap(True);df.addWidget(self.device_mode)
        for text,fn in [('计算模式、边界与自洽…',self.electrostatics_dialog),('所选层施主ND/受主NA…',self.doping_dialog),('相邻界面电荷与过渡…',self.interfaces_dialog)]:
            button=W.QPushButton(text);button.clicked.connect(lambda checked=False,fn=fn:self.safe(fn));df.addWidget(button)
        settings_layout.addWidget(device)
        params=W.QGroupBox('目标与计算设置');form=W.QFormLayout(params)
        self.width=self.spin(.2,40,8);self.barrier=self.spin(0,.5,.24,3);self.transition=self.spin(0,3,0,4)
        self.dz=self.spin(.02,.5,.1,3);self.states=W.QSpinBox();self.states.setRange(1,16)
        self.scheme=W.QComboBox();self.scheme.addItem('原均匀节点网格','legacy_uniform');self.scheme.addItem('界面对齐有限体积','aligned_fv')
        self.domain_check=W.QCheckBox('独立扩大计算域检查')
        self.calibrated=W.QCheckBox('目标已人工确认');self.refine=W.QCheckBox('网格加密检查');self.hh=W.QCheckBox('计算标量重空穴')
        for label,widget in [('目标阱宽（nm）',self.width),('目标带阶（eV）',self.barrier),('目标跃迁（eV；0关闭）',self.transition),('网格步长（nm）',self.dz),('请求能级数',self.states),('网格方案',self.scheme),('',self.domain_check),('',self.calibrated),('',self.refine),('',self.hh)]:form.addRow(label,widget)
        for widget in [self.width,self.barrier,self.transition,self.dz,self.states]:widget.valueChanged.connect(self.settings_changed)
        self.scheme.currentIndexChanged.connect(self.settings_changed)
        for widget in [self.calibrated,self.refine,self.hh,self.domain_check]:widget.toggled.connect(self.settings_changed)
        settings_layout.addWidget(params)
        model=W.QLabel('材料适配：NSM GaAs/AlGaAs，Al≤0.35，300K，(001)，无应变。\n通用一维平衡电子自洽；封闭有限域ψ=0，完全电离；暂不计算空穴、输运及陷阱。');model.setWordWrap(True);model.setObjectName('muted');settings_layout.addWidget(model)
        self.settings_scroll=W.QScrollArea();self.settings_scroll.setWidgetResizable(True);self.settings_scroll.setWidget(settings);self.settings_scroll.setMinimumHeight(160);ll.addWidget(self.settings_scroll,1)
        root.addWidget(left)
        right=W.QSplitter(QtCore.Qt.Orientation.Vertical);root.addWidget(right)
        graph=W.QWidget();gl=W.QVBoxLayout(graph);gl.setContentsMargins(8,10,10,3)
        top=W.QHBoxLayout();head=W.QLabel('能带与量子态');head.setObjectName('sectionTitle');top.addWidget(head)
        self.result_label=W.QLabel('尚未计算');self.result_label.setObjectName('resultState');top.addWidget(self.result_label);top.addStretch()
        self.show_holes=W.QCheckBox('显示Ev与空穴');self.show_holes.setChecked(True);self.show_holes.toggled.connect(self.draw)
        self.show_density=W.QCheckBox('概率密度');self.show_density.setChecked(True);self.show_density.toggled.connect(self.draw)
        self.state_mode=W.QComboBox();self.state_mode.addItem('|ψ|² 概率密度','density');self.state_mode.addItem('ψ 带符号波函数','psi');self.state_mode.currentIndexChanged.connect(self.draw)
        top.addWidget(self.show_holes);top.addWidget(self.show_density);top.addWidget(self.state_mode)
        gl.addLayout(top)
        self.status_indicators=W.QLabel('数值：待计算  |  模型：待核查  |  实验校准：未校准');self.status_indicators.setWordWrap(True);gl.addWidget(self.status_indicators)
        self.plot=pg.PlotWidget();self.plot.setLabel('bottom','生长方向 z',units='nm');self.plot.setLabel('left','能量 E',units='eV')
        self.plot.showGrid(x=True,y=True,alpha=.13);self.plot.addLegend(offset=(12,10))
        self.plot.scene().sigMouseMoved.connect(self.hover);gl.addWidget(self.plot,1)
        self.plot_note=W.QLabel('能量零点：GaAs价带顶。实线为计算带边；虚线为目标或量子能级。滚轮缩放，拖动平移。');self.plot_note.setObjectName('muted');self.plot_note.setWordWrap(True);gl.addWidget(self.plot_note)
        right.addWidget(graph)
        self.tabs=W.QTabWidget();right.addWidget(self.tabs)
        self.levels=W.QTableWidget(0,5);self.levels.setHorizontalHeaderLabels(['类型/序号','能量（eV）','边界概率','主要所在层','局域判定']);self.levels.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);self.levels.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);self.tabs.addTab(self.levels,'量子态')
        self.diagnostics=W.QPlainTextEdit();self.diagnostics.setReadOnly(True);self.tabs.addTab(self.diagnostics,'诊断与溯源')
        self.electrostatic_page=W.QWidget();el=W.QVBoxLayout(self.electrostatic_page)
        self.charge_note=W.QLabel('电势、电场与实际载流子体密度使用各自物理单位；空穴未计算。界面Ns为固定面电荷，见界面参数及溯源。');self.charge_note.setWordWrap(True);el.addWidget(self.charge_note)
        self.electrostatic_views=W.QTabWidget();el.addWidget(self.electrostatic_views,1)
        for attr,label,units in [('potential_plot','电势φ','V'),('field_plot','电场E','V/m'),('charge_plot','体密度','cm⁻³')]:
            plot=pg.PlotWidget();plot.setLabel('bottom','生长方向 z',units='nm');plot.setLabel('left',label,units=units);plot.showGrid(x=True,y=True,alpha=.13);plot.addLegend();setattr(self,attr,plot);self.electrostatic_views.addTab(plot,label+'（'+units+'）')
            plot.getAxis('left').enableAutoSIPrefix(False)
        self.tabs.addTab(self.electrostatic_page,'电势 / 电场 / 体密度')
        self.convergence_page=W.QWidget();cv=W.QVBoxLayout(self.convergence_page);self.convergence_note=W.QLabel('尚无电子自洽迭代；未收敛输出仅作诊断，不能作为当前有效结果。');self.convergence_note.setWordWrap(True);cv.addWidget(self.convergence_note)
        self.convergence_plot=pg.PlotWidget();self.convergence_plot.setLabel('bottom','迭代');self.convergence_plot.setLabel('left','残差（各曲线单位见图例）');self.convergence_plot.setLogMode(y=True);self.convergence_plot.addLegend();cv.addWidget(self.convergence_plot,1)
        self.convergence_plot.getAxis('left').enableAutoSIPrefix(False)
        self.convergence_table=W.QTableWidget(0,0);self.convergence_table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);cv.addWidget(self.convergence_table,1);self.tabs.addTab(self.convergence_page,'自洽收敛')
        candidate_page=W.QWidget();cl=W.QVBoxLayout(candidate_page);self.candidate_table=W.QTableWidget(0,4);self.candidate_table.setHorizontalHeaderLabels(['排序分数↓优','阱宽（nm）','Al组分','跃迁（eV）']);self.candidate_table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Stretch);self.candidate_table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers);self.candidate_table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows);cl.addWidget(self.candidate_table)
        apply=W.QPushButton('采用所选候选并重新计算');apply.clicked.connect(lambda:self.safe(self.adopt));cl.addWidget(apply);self.tabs.addTab(candidate_page,'候选设计')
        self.scan_plot=pg.PlotWidget();self.scan_plot.setLabel('bottom','所选层厚度',units='nm');self.scan_plot.setLabel('left','能量',units='eV');self.scan_plot.addLegend();self.tabs.addTab(self.scan_plot,'参数扫描')
        self.log=W.QPlainTextEdit();self.log.setReadOnly(True);self.tabs.addTab(self.log,'任务记录')
        self.sketch_page=W.QWidget();sl=W.QVBoxLayout(self.sketch_page);sl.addWidget(W.QLabel('目标曲线：输入z（nm）与相对GaAs导带底的能量（eV），每行一对；须人工确认尺度。'))
        self.target_points=W.QPlainTextEdit();self.target_points.setPlaceholderText('0, 0.237\n20, 0.237\n20.01, 0\n28, 0\n28.01, 0.237\n48, 0.237');sl.addWidget(self.target_points)
        btn=W.QPushButton('应用目标曲线');btn.clicked.connect(lambda:self.safe(self.apply_points));sl.addWidget(btn);self.tabs.addTab(self.sketch_page,'目标曲线')
        root.setSizes([460,1040]);right.setSizes([570,260])
        self.progress=W.QProgressBar();self.progress.setMaximumWidth(200);self.progress.setVisible(False);self.statusBar().addPermanentWidget(self.progress)
        self.coordinates=W.QLabel('z=—    E=—');self.coordinates.setMinimumWidth(230);self.statusBar().addPermanentWidget(self.coordinates)
    @staticmethod
    def spin(low,high,value,digits=2):
        s=W.QDoubleSpinBox();s.setRange(low,high);s.setDecimals(digits);s.setValue(value);s.setSingleStep(.1 if high<1 else 1);return s
    def refresh(self):
        self.loading=True
        context=(self.doc.session_id,design_key(self.doc.project))
        if getattr(self,'view_context',None)!=context:
            self.candidates=[];self.candidate_table.setRowCount(0);self.scan_plot.clear()
            self.last_diagnostic=None;self.diagnostic_context=None
        self.view_context=context
        if not self.current_result():
            self.levels.setRowCount(0);self.diagnostics.setPlainText('当前输入尚无有效结果，请重新计算。')
        p=self.doc.project;self.name.setText(p.name);self.layers.blockSignals(True);self.layers.setRowCount(len(p.structure.layers))
        for row,l in enumerate(p.structure.layers):
            for col,value in enumerate([l.material,f'{l.al_fraction:.4f}',f'{l.thickness_nm:g}','',l.notes]):
                item=W.QTableWidgetItem(value)
                if col in (1,2):item.setData(QtCore.Qt.ItemDataRole.UserRole,l.al_fraction if col==1 else l.thickness_nm)
                if col==3:item.setCheckState(QtCore.Qt.CheckState.Checked if l.locked else QtCore.Qt.CheckState.Unchecked);item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled|QtCore.Qt.ItemFlag.ItemIsSelectable|QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                elif l.locked:item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
                item.setBackground(QtGui.QColor('#f1f1ec' if l.material=='GaAs' else '#fafaf7'));self.layers.setItem(row,col,item)
        from native_app.period_editor import label_period_rows
        label_period_rows(self.layers,p.structure.layers)
        self.layers.blockSignals(False)
        self.width.setValue(p.target.width_nm or 8);self.barrier.setValue(p.target.barrier_ev or 0);self.transition.setValue(p.target.transition_ev or 0)
        self.scheme.setCurrentIndex(self.scheme.findData(p.config.grid_scheme));self.domain_check.setChecked(p.config.domain_check)
        self.dz.setValue(p.config.dz_nm);self.states.setValue(p.config.states);self.refine.setChecked(p.config.refine_check);self.hh.setChecked(p.config.heavy_holes);self.calibrated.setChecked(p.target.calibrated)
        mode=p.electrostatics.mode;sp=mode=='equilibrium_sp';names={'band_edges':'材料带阶','external_potential':'给定电荷/边界电势（未自洽）','equilibrium_sp':'平衡电子Schrödinger–Poisson'}
        self.device_mode.setText('当前：'+names[mode]+('\n'+('固定EF（绝对材料参考）' if p.electrostatics.fermi_mode=='fixed_fermi' else '固定电子面密度Ns') if sp else ''))
        self.hh.setEnabled(not sp);self.hh.setToolTip('电子自洽暂不计算空穴，也不生成e–hh跃迁。' if sp else '带阶模式的标量重空穴近似')
        self.show_holes.setText('显示Ev（无空穴态）' if sp else '显示Ev与空穴')
        self.scheme.setEnabled(mode=='band_edges');self.domain_check.setEnabled(mode=='band_edges')
        self.target_points.setPlainText('\n'.join(f'{x:g}, {y:g}' for x,y in p.target.points))
        total=sum(l.thickness_nm for l in p.structure.layers);self.summary.setText(f'{len(p.structure.layers)}层 · 总厚度{total:g}nm · 修订{p.revision}')
        self.undo_action.setEnabled(bool(self.doc.past));self.redo_action.setEnabled(bool(self.doc.future));self.loading=False
        self.setWindowModified(self.doc.dirty);self.draw()
        if self.current_result():self.fill_results()
        if self.doc.dirty:
            self.draft_timer.start(2000)
            if not self.draft_max_timer.isActive():self.draft_max_timer.start(10000)
        if hasattr(self,'ai_panel'):self.ai_panel.document_changed()
        self.workspace_changed()
    def selected(self):
        i=self.layers.currentRow()
        if i<0:raise ValueError('请先在层序表中选择一层')
        return i
    def active_exploration(self):
        from native_app.exploration_workspace import ExplorationWorkspace
        page=self.project_tabs.currentWidget() if hasattr(self,'project_tabs') else None
        return page if isinstance(page,ExplorationWorkspace) and not getattr(page,'_plots_closed',False) else None
    def show_exploration(self,value,*,candidate=False):
        from native_app.exploration_workspace import ExplorationWorkspace
        page=ExplorationWorkspace(self,value,candidate=candidate)
        self.exploration_windows.append(page);self.project_tabs.addTab(page,value.name)
        page.changed.connect(self.workspace_changed);self.project_tabs.setCurrentWidget(page);self.show()
        return page
    def workspace_changed(self,*args):
        if not hasattr(self,'run_action'):return
        page=self.active_exploration();running=bool(page.work) if page else bool(self.job)
        active_id=page.workspace_id if page else self.doc.session_id
        if getattr(self,'_active_workspace_id',None)!=active_id:
            self._active_workspace_id=active_id
            self.statusBar().showMessage('当前：通用材料一维探索 · 候选参数未校准' if page else '当前：GaAs/AlGaAs · NSM材料模型')
        self.run_action.setEnabled(not running);self.cancel_action.setEnabled(running)
        self.run_action.setText('确认采用并计算' if page and not page.adopted else '计算能带')
        mode = self.doc.project.electrostatics.mode
        hint = ('通用单带模型，固定电荷弯曲。请核对材料的带阶、质量和介电常数。' if page else
                {'band_edges':'材料带阶与量子态。掺杂与界面电荷的影响需选择静电模型。',
                 'equilibrium_sp':'平衡电子自洽弯曲与电子占据。跃迁估算还需空穴态。'}.get(mode,
                 '固定电荷产生能带弯曲。请核对端点电势、介电常数与界面面电荷。'))
        self.run_action.setToolTip(hint)
        self.run_action.setStatusTip(hint)
        self.setWindowTitle((page.project_name.text()+' · ' if page else '')+'AI能带与外延结构设计平台 · 桌面版[*]')
        self.setWindowModified(page._dirty if page else self.doc.dirty)
        if page:self.project_tabs.setTabText(self.project_tabs.indexOf(page),page.project_name.text()+(' *' if page._dirty else ''))
        from native_app.actions.registry import refresh as refresh_actions
        refresh_actions(self,page is not None)
        self.undo_action.setEnabled(bool(page.document.past) if page else bool(self.doc.past));self.redo_action.setEnabled(bool(page.document.future) if page else bool(self.doc.future))
        if hasattr(self,'ai_panel'):self.ai_panel.document_changed()
        binding=getattr(page or self.doc,'portable_binding',None)
        if binding:destination=str(binding.path)
        elif page:destination=page.file_path or '探索项目文件（首次保存时选择位置）'
        else:destination='本地项目库与版本'
        self.save_action.setText('保存项目 · '+('便携包' if binding else '探索文件' if page else '项目库'))
        self.save_action.setToolTip('Ctrl+S保存到'+destination)
    def confirm_workspace_close(self,page):
        if not page._dirty:return True
        answer=W.QMessageBox.question(self,'保存当前项目',page.project_name.text()+'有未保存的参数，是否保存？',W.QMessageBox.StandardButton.Save|W.QMessageBox.StandardButton.Discard|W.QMessageBox.StandardButton.Cancel)
        if answer==W.QMessageBox.StandardButton.Cancel:return False
        if answer==W.QMessageBox.StandardButton.Save:
            if getattr(page,'portable_binding',None):self._save_bound(page)
            else:page.choose_save()
            return not page._dirty
        return True
    def close_workspace(self,page):
        if self.confirm_workspace_close(page):page.close()
    def rename(self):
        if self.name.text()!=self.doc.project.name:self.safe(lambda:(self.doc.change(lambda p:p.update(name=self.name.text())),self.refresh()))
    def layer_edit(self,row,col):
        try:
            text=self.layers.item(row,col).text()
            if col==0:
                if text not in ('GaAs','AlGaAs'):raise ValueError('当前计算仅支持GaAs或AlGaAs')
                changes={'material':text}
                if text=='GaAs':changes['al_fraction']=0
            elif col==1:changes={'al_fraction':float(text)}
            elif col==2:changes={'thickness_nm':float(text)}
            elif col==3:changes={'locked':self.layers.item(row,col).checkState()==QtCore.Qt.CheckState.Checked}
            else:changes={'notes':text}
            self.doc.edit_layer(row,**changes)
        except Exception as error:W.QMessageBox.warning(self,'层参数未修改',str(error))
        self.refresh();self.layers.selectRow(row)
    def add_layer(self):
        i=self.layers.currentRow()+1;values=[l.model_dump() for l in self.doc.project.structure.layers];values.insert(i,Layer().model_dump());self.replace_layers(values);self.layers.selectRow(i)
    def copy_layer(self):
        i=self.selected();l=self.doc.project.structure.layers[i].model_dump();l['id']=Layer().id;l['locked']=False
        l.pop('period',None)
        values=[layer.model_dump() for layer in self.doc.project.structure.layers];values.insert(i+1,l);self.replace_layers(values);self.layers.selectRow(i+1)
    def delete_layer(self):
        i=self.selected()
        if self.doc.project.structure.layers[i].locked:raise ValueError('请先解除此层锁定')
        values=[layer.model_dump() for layer in self.doc.project.structure.layers];values.pop(i);self.replace_layers(values)
    def move(self,step):
        i=self.selected();j=i+step;ls=self.doc.project.structure.layers
        if not 0<=j<len(ls):return
        if ls[i].locked or ls[j].locked:raise ValueError('移动涉及锁定层，请先解锁')
        values=[layer.model_dump() for layer in ls];values[i],values[j]=values[j],values[i];self.replace_layers(values);self.layers.selectRow(j)

    def replace_layers(self,values):
        removed=self.doc.replace_layers(values);self.refresh()
        if removed:self.log.appendPlainText(f'层序改变，移除{removed}个不再相邻的界面记录；没有重新绑定，可撤销恢复。')

    def repeat_layers(self):
        rows=sorted({i.row() for i in self.layers.selectedIndexes()})
        if not rows:raise ValueError('请选中一个或多个连续层')
        count,ok=W.QInputDialog.getInt(self,'创建周期结构','选中层块的总周期数（普通模型最多81层）',2,2,40)
        if ok:
            removed=self.doc.repeat_layers(rows[0],rows[-1],count);self.refresh()
            self.log.appendPlainText(f'已创建周期层块；新界面采用默认值。移除{removed}个不再相邻的界面记录，可一次撤销。')
    def settings_changed(self):
        if getattr(self,'loading',True):return
        def change(p):
            p['target'].update(width_nm=self.width.value(),barrier_ev=self.barrier.value(),transition_ev=self.transition.value() or None,calibrated=self.calibrated.isChecked())
            p['config'].update(grid_scheme=self.scheme.currentData(),domain_check=self.domain_check.isChecked(),dz_nm=self.dz.value(),states=self.states.value(),refine_check=self.refine.isChecked(),heavy_holes=self.hh.isChecked())
        self.doc.change(change);self.refresh()
    def electrostatics_dialog(self):
        from native_app.dialogs.electrostatics import ElectrostaticsDialog
        dialog=ElectrostaticsDialog(self.doc.project.electrostatics,self)
        if dialog.exec():
            config=dialog.value()
            def change(p):
                p['electrostatics']=config.model_dump()
                if config.mode!='band_edges':
                    p['config'].update(grid_scheme='aligned_fv',domain_check=False);p['boundary']['ignore_doping']=False
                if config.mode=='equilibrium_sp':p['config']['heavy_holes']=False
            self.doc.change(change);self.refresh()
    def doping_dialog(self):
        from native_app.dialogs.doping import DopingDialog
        i=self.selected();dialog=DopingDialog(self.doc.project.structure.layers[i],self)
        if dialog.exec():self.doc.edit_layer(i,**dialog.value());self.refresh();self.layers.selectRow(i)
    def interfaces_dialog(self):
        from native_app.dialogs.interfaces import InterfacesDialog
        dialog=InterfacesDialog(self.doc.project,self)
        if dialog.exec():self.doc.set_interfaces(dialog.value());self.refresh()
    def history(self,redo):
        page=self.active_exploration()
        if page:page.history(redo);return
        self.doc.redo() if redo else self.doc.undo();self.refresh()
    def confirm_leave(self):
        if not self.doc.dirty:return True
        destination=str(self.doc.portable_binding.path) if getattr(self.doc,'portable_binding',None) else '本地项目库'
        answer=W.QMessageBox.question(self,'保存项目','当前项目有修改，是否保存到'+destination+'？',W.QMessageBox.StandardButton.Save|W.QMessageBox.StandardButton.Discard|W.QMessageBox.StandardButton.Cancel)
        if answer==W.QMessageBox.StandardButton.Save:
            if getattr(self.doc,'portable_binding',None):self._save_bound(self.doc)
            else:self.save_normal_project()
            return True
        if answer==W.QMessageBox.StandardButton.Discard:recovery.clear_draft(self.doc.session_id);return True
        return False
    def new(self,count):
        if self.confirm_leave():self.project_tabs.setCurrentIndex(0);self.doc=Document(template(count));self.refresh()
    def open_file(self):
        path,_=W.QFileDialog.getOpenFileName(self,'打开项目、扫描或图表','','支持的文件 (*.json *.zip);;便携项目包 (*.epiwork.zip);;项目JSON (*.json);;扫描与绘图 (*.zip)')
        if path:return self.open_project_path(path)
    def open_project_path(self,path):
        from native_app.portable_workspace import open_archive,remember
        if Path(path).suffix.lower()=='.zip':return open_archive(self,path)
        from backend.app.storage.project_files import read_project_file
        kind,value=read_project_file(path)
        if kind=='exploration':
            dialog=self.show_exploration(value)
            dialog.file_path=str(path)
            dialog.status.setText('已打开探索项目，结构与材料参数已恢复；点击“运行探索计算”重新计算。')
            dialog.show();self.statusBar().showMessage('已在主工作区打开探索项目：'+value.name,7000)
            remember(path)
            return dialog
        if self.confirm_leave():
            self.project_tabs.setCurrentIndex(0);self.doc=Document(value);self.restore_result();self.refresh();remember(path)
    def result_key(self):
        p=self.doc.project
        return hashlib.sha256((p.id+design_key(p)).encode()).hexdigest()
    def restore_result(self):
        self.doc.result=store.load_result(self.result_key())
    def save(self):
        page=self.active_exploration()
        if getattr(page or self.doc,'portable_binding',None):return self._save_bound(page or self.doc)
        if page:
            if page.file_path:return page.save_project(page.file_path)
            return page.choose_save()
        return self.save_normal_project()
    def save_portable_dialog(self):
        from native_app.portable_workspace import save_dialog
        return save_dialog(self)
    def edit_period(self):
        from native_app.period_editor import edit_period
        return edit_period(self,self.doc,self.layers.currentRow(),self.refresh)
    def _save_bound(self,doc):
        from native_app.portable_workspace import save_package
        # Closing may ask to save a background tab. Resolve that tab's own data.
        widget=self.normal_workspace if doc is self.doc else doc
        original=self.project_tabs.currentWidget()
        self.project_tabs.setCurrentWidget(widget)
        try:
            binding=doc.portable_binding
            return save_package(self,binding.path,binding.scan,binding.figure,prior=binding)
        finally:self.project_tabs.setCurrentWidget(original)
    def save_normal_project(self):
        store.save_bundle(self.doc.project,self.result_key() if self.current_result() else None,self.doc.result if self.current_result() else None)
        recovery.clear_draft(self.doc.session_id);self.draft_timer.stop();self.draft_max_timer.stop();self.doc.dirty=False;self.setWindowModified(False);self.statusBar().showMessage('已保存本地项目与版本快照：'+str(store.DB),7000)
    def save_json(self):
        page=self.active_exploration()
        if page:return page.choose_save()
        path,_=W.QFileDialog.getSaveFileName(self,'另存项目JSON',self.doc.project.name+'.json','项目JSON (*.json)')
        if path:Path(path).write_text(self.doc.project.model_dump_json(indent=2),encoding='utf-8')
    def library(self):
        rows=store.list_projects()
        if not rows:W.QMessageBox.information(self,'本地项目库','尚无项目，请先保存。');return
        labels=[r['name']+' · '+r['updated_at'][:19] for r in rows]
        label,ok=W.QInputDialog.getItem(self,'本地项目库','选择项目',labels,0,False)
        if not ok:return
        pid=rows[labels.index(label)]['id'];versions=store.versions(pid);labels=['最新']+[f"版本{r['version']} · {r['created_at'][:19]}" for r in versions]
        label,ok=W.QInputDialog.getItem(self,'版本快照','选择要打开的版本',labels,0,False)
        if ok and self.confirm_leave():
            self.project_tabs.setCurrentIndex(0);i=labels.index(label);self.doc=Document(store.load(pid,None if i==0 else versions[i-1]['version']));self.restore_result();self.refresh()
    def apply_points(self):
        points=[]
        for line in self.target_points.toPlainText().splitlines():
            if line.strip():
                values=line.replace('，',',').replace(',',' ').split()
                if len(values)!=2:raise ValueError('每行输入两个数字：位置与相对能量')
                points.append(tuple(map(float,values)))
        if any(x<0 for x,y in points):raise ValueError('z坐标不能小于0')
        if any(points[i][0]>=points[i+1][0] for i in range(len(points)-1)):raise ValueError('z坐标必须严格递增')
        self.doc.change(lambda p:p['target'].update(points=points));self.refresh()
    def start(self,kind,fn,options=None):
        if self.job:raise ValueError('已有任务运行，请等待或取消')
        self.job_options=options
        tid=self.tasks.submit(kind,self.doc.project,options=options,fn=fn,document_session_id=self.doc.session_id)
        self.job=self.tasks.jobs[tid];self.job_context=self.job.context
        self.run_action.setEnabled(False);self.cancel_action.setEnabled(True);self.progress.setVisible(True);self.progress.setRange(0,0)
        self.log.appendPlainText('开始：'+kind+'；使用独立输入快照');self.statusBar().showMessage('正在'+kind+'…')
    def calculate(self):
        page=self.active_exploration()
        if page:return page.start()
        p=self.doc.project.model_copy(deep=True)
        self.last_diagnostic=None;self.diagnostic_context=None
        self.start('计算',lambda progress,cancel:simulate(p,progress=progress,cancel=cancel))
    def cancel(self):
        page=self.active_exploration()
        if page:return page.cancel()
        if self.job:self.tasks.cancel(self.job.context.task_id);self.statusBar().showMessage('正在取消，等待当前数值步骤结束…')
    def task_finished(self,context,kind,value):
        if getattr(self,'_plots_closed',False):self.job=None;return
        if self.job and self.job.context.task_id==context.task_id:self.finished(kind,value)
    def task_failed(self,context,state,error):
        if self.job and self.job.context.task_id==context.task_id:self.failed(error)
    def task_progress(self,context,done,total):
        if self.job and self.job.context.task_id==context.task_id:self.update_progress(done,total)
    def task_diagnostic(self,context,value):
        if getattr(self,'_plots_closed',False):return
        if not context.matches(self.doc.project,self.doc.session_id):return
        if value.get('input_hash',context.physics_key)!=context.physics_key:return
        self.last_diagnostic=value;self.diagnostic_context=context
        self.show_device_results(value,diagnostic=True)
        self.result_label.setText('电子自洽未收敛 · 仅供诊断');self.result_label.setStyleSheet('color:#a33224;font-weight:600')
        self.log.appendPlainText('电子自洽未收敛：'+str((value.get('electrostatics') or {}).get('reason',''))+'；有效结果保持原状态。')
        self.statusBar().showMessage('电子自洽未收敛；仅供诊断，不能导出正式预测。');self.tabs.setCurrentWidget(self.convergence_page)
    def update_progress(self,done,total):self.progress.setRange(0,total);self.progress.setValue(done)
    def release_job(self):
        self.job=None;self.progress.setVisible(False);self.run_action.setEnabled(True);self.cancel_action.setEnabled(False)
        self.workspace_changed()
        if getattr(self,'close_after_task',False):QtCore.QTimer.singleShot(0,self.close)
    def failed(self,error):
        self.release_job();self.log.appendPlainText(error);self.statusBar().showMessage(error);self.tabs.setCurrentWidget(self.convergence_page if self.last_diagnostic else self.log)
    def finished(self,kind,value):
        context=self.job_context
        self.release_job()
        if not context.matches(self.doc.project,self.doc.session_id,require_design=True,options=getattr(self,'job_options',None)):
            self.log.appendPlainText(kind+'完成，但输入已改变；已丢弃旧任务输出。');self.statusBar().showMessage('输入已改变，请对当前项目重新计算。',6000);return
        self.log.appendPlainText(kind+'完成')
        if kind=='计算':
            self.doc.result=value;self.draw();self.fill_results();self.tabs.setCurrentWidget(self.levels)
        elif kind=='搜索':
            self.display_candidates(value)
        elif kind=='采用候选':
            self.doc.replace(value['project']);self.doc.result=value['result'];self.refresh();self.tabs.setCurrentWidget(self.levels)
        elif kind=='扫描':
            self.display_scan(value)
        self.statusBar().showMessage(kind+'完成',6000)
    def display_candidates(self,value):
        self.candidates=value['candidates'];self.candidate_table.setSortingEnabled(False);self.candidate_table.setRowCount(len(self.candidates))
        for i,c in enumerate(self.candidates):
            layers=c['project']['structure']['layers']
            vals=[f"{c['score']:.4f}",f"{layers[1]['thickness_nm']:.3f}",f"{layers[0]['al_fraction']:.3f}",f"{c['metrics']['transition_ev']:.5f}" if c['metrics']['transition_ev'] else '—']
            for j,x in enumerate(vals):
                item=ScoreItem(c['score']) if j==0 else W.QTableWidgetItem(x)
                if j==0:item.setData(QtCore.Qt.ItemDataRole.UserRole,c.get('candidate_id',str(i)));item.setToolTip(json.dumps({k:c.get(k) for k in ['contributions','active_weights','metrics','scoring']},ensure_ascii=False,indent=2))
                self.candidate_table.setItem(i,j,item)
        self.candidate_table.setSortingEnabled(True);self.candidate_table.sortItems(0,QtCore.Qt.SortOrder.AscendingOrder)
        self.log.appendPlainText(value['message']);self.tabs.setCurrentIndex(self.tabs.indexOf(self.candidate_table.parentWidget()))
        if self.candidates:self.candidate_table.selectRow(0)
    def display_scan(self,value):
        self.scan_result=value;self.scan_plot.clear()
        for key,color,name in [('electron_ev','#303030','电子E1'),('transition_ev','#a24d43','跃迁能量')]:
            points=[x for x in value['points'] if x.get(key) is not None]
            self.scan_plot.plot([x['width_nm'] for x in points],[x[key] for x in points],pen=pg.mkPen(color,width=2),symbol='o',symbolSize=5,name=name)
        self.tabs.setCurrentWidget(self.scan_plot)
    def search_dialog(self):
        p=self.doc.project
        if p.electrostatics.mode!='band_edges' or p.interfaces or any(l.donors_cm3 or l.acceptors_cm3 or l.doping_cm3 for l in p.structure.layers):raise ValueError('当前模板搜索尚不支持电静力学、掺杂或界面电荷输入。请使用计算或保留完整输入的所选层厚度扫描。')
        from native_app.dialogs.search import SearchDialog
        dialog=SearchDialog(self.doc.project,self)
        if dialog.exec():
            p=self.doc.project.model_copy(deep=True);o=dialog.options()
            self.start('搜索',lambda progress,cancel:search(p,o,progress,cancel),options=o.model_dump(mode='json'))
    def scan_dialog(self):
        from native_app.dialogs.band_sweep import BandSweepDialog
        dialog=BandSweepDialog(self);self.performance_windows.append(dialog);dialog.show();return dialog
    def adopt(self):
        if any(l.locked for l in self.doc.project.structure.layers):raise ValueError('采用候选会替换层序，请先解除层锁并重新搜索')
        i=self.candidate_table.currentRow()
        if i<0:raise ValueError('请先搜索并选择候选')
        item=self.candidate_table.item(i,0)
        cid=item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None
        candidate=next((c for j,c in enumerate(self.candidates) if c.get('candidate_id',str(j))==cid),None)
        if candidate is None:raise ValueError('候选已失效，请重新搜索')
        if candidate.get('source_design_key',design_key(self.doc.project))!=design_key(self.doc.project):raise ValueError('输入或目标已改变，请重新搜索')
        p=Project.model_validate(candidate['project'])
        def refine(progress,cancel):
            result=simulate(p,progress=progress,cancel=cancel)
            progress(1,1)
            return {'project':p.model_dump(mode='json'),'result':result}
        self.start('采用候选',refine)
    def current_result(self):
        return result_matches(self.doc.project,self.doc.result)

    def draw(self,*args):
        p=self.doc.project;r=self.doc.result;current=self.current_result()
        mode=self.state_mode.currentData()
        first=not getattr(self,'plot_initialized',False);ranges=self.plot.viewRange()
        draw_bands(self.plot,p,r,show_holes=self.show_holes.isChecked(),show_states=self.show_density.isChecked(),mode=mode,current=current)
        scale='E+0.35（eV·nm）×|ψ|²；|ψ|²单位nm⁻¹' if mode=='density' else 'E+0.1（eV·nm¹ᐟ²）×ψ；ψ单位nm⁻¹ᐟ²'
        self.plot_note.setText('GaAs价带顶为能量参考；'+scale+'，仅显示缩放。滚轮缩放，拖动平移。')
        if not r:self.result_label.setText('尚未计算')
        elif current:self.result_label.setText('当前结果 · 已计算')
        else:self.result_label.setText('结构或参数已修改 · 旧结果待重算')
        self.result_label.setStyleSheet('color:'+('#20733b' if current else '#9b5b0b')+';font-weight:600')
        if first:self.plot.autoRange();self.plot_initialized=True
        else:self.plot.setRange(xRange=ranges[0],yRange=ranges[1],padding=0)
        if self.last_diagnostic and self.diagnostic_context and self.diagnostic_context.matches(p,self.doc.session_id):
            self.result_label.setText('电子自洽未收敛 · 仅供诊断');self.result_label.setStyleSheet('color:#a33224;font-weight:600');self.show_device_results(self.last_diagnostic,diagnostic=True)
        else:self.show_device_results(r if current else None)
    def fit_plots(self):
        page=self.active_exploration()
        if page:return page.plot.autoRange()
        for plot in [self.plot,self.potential_plot,self.field_plot,self.charge_plot,self.convergence_plot]:plot.autoRange()
    def show_device_results(self,r,diagnostic=False):
        draw_electrostatics(self.potential_plot,self.field_plot,self.charge_plot,r)
        data=(r or {}).get('electrostatics') or {};history=data.get('iteration_history') or [];draw_iteration_history(self.convergence_plot,history)
        keys=list(dict.fromkeys(key for row in history for key in row))
        labels={'iteration':'迭代','potential_residual_v':'电势残差（V）','density_relative_change':'相对密度变化','density_residual':'相对密度残差','gauss_error_c_m2':'高斯残差（C/m²）','gauss_relative_error':'相对高斯残差','sheet_density_cm2':'电子Ns（cm⁻²）','fermi_level_ev':'EF（eV；显示参考）','states':'占据验证态数','occupancy_complete':'占据截断完整'}
        self.convergence_table.setColumnCount(len(keys));self.convergence_table.setHorizontalHeaderLabels([labels.get(k,k) for k in keys]);self.convergence_table.setRowCount(len(history))
        for i,row in enumerate(history):
            for j,key in enumerate(keys):
                value=row.get(key);text='—' if value is None else '是' if value is True else '否' if value is False else f'{value:.6g}' if isinstance(value,float) else str(value);self.convergence_table.setItem(i,j,W.QTableWidgetItem(text))
        self.convergence_table.resizeColumnsToContents()
        mode=data.get('mode');reason=data.get('reason','');self.convergence_note.setText(('未收敛 · 仅作诊断，不能作为有效结果。' if diagnostic else '电子自洽已收敛。' if data.get('converged') is True else '此模式无电子自洽迭代。')+str(reason))
        density=data.get('electron_density_cm3');ns=data.get('sheet_density_cm2');ef=data.get('fermi_level_ev')
        note='电子体密度为实际n（cm⁻³），与能级概率曲线不同；空穴未计算。' if density is not None else '此结果未计算载流子体密度；仅显示电势、电场与固定ND/NA。'
        if ns is not None:note+=f'  ∫n dz={ns:.6g}cm⁻²。'
        if ef is not None:note+=f'  共同EF={ef:.6g}eV（含显示平移）。'
        self.charge_note.setText(note+' 固定界面Ns见界面参数及诊断与溯源。')
        d=(r or {}).get('diagnostics') or {}
        numerical='未收敛' if diagnostic else '通过' if d.get('numerically_converged') else '未通过/待检查' if r else '待计算'
        model='适用' if d.get('model_applicable') else '待核查'
        calibration='已校准' if d.get('experimentally_calibrated') else '未校准'
        self.status_indicators.setText(f'数值：{numerical}  |  模型：{model}  |  实验校准：{calibration}')
    def fill_results(self):
        r=self.doc.result;rows=[('电子',s) for s in r['electrons']]+[('重空穴',s) for s in r['holes']];self.levels.setRowCount(len(rows))
        layer_ids=[l['id'] for l in r['layers']]
        for i,(kind,s) in enumerate(rows):
            probs=s['region_probabilities'];key=max(probs,key=probs.get) if probs else None
            location=f"第{layer_ids.index(key)+1}层：{probs[key]*100:.1f}%" if key in layer_ids else '—'
            for j,val in enumerate([kind+str(s['index']),f"{s['energy_ev']:.6f}",f"{s['boundary_probability']:.2e}",location,'局域' if s['numerically_localized'] else '边界影响']):self.levels.setItem(i,j,W.QTableWidgetItem(val))
        d=r['diagnostics'];t=r['transition'];text=f"{r['model']}\n{r['energy_reference']}\n网格点数：{d['grid_points']}；实际步长：{d['actual_dz_nm']:.5f}nm\n归一误差：{d['normalization_error']:.3e}\n加密能量差：{d['refinement_delta_ev']}eV\n启用载流子网格联合检查：{d['numerically_converged']}；模型适用：{d['model_applicable']}；实验校准：{d['experimentally_calibrated']}\n"
        if t:text+=f"e1–hh1跃迁：{t['energy_ev']:.6f}eV；波长：{t['wavelength_nm']:.2f}nm；重叠：{t['overlap']:.5f}\n"
        text+='\n警告与适用边界：\n'+'\n'.join(r['warnings'])+f"\n\n输入SHA256：{r['input_hash']}\n材料版本：{r['material_version']}\n求解器：{r['solver_version']}\n材料来源详见帮助→模型与材料来源。概率曲线为 E+0.35×|ψ|²（仅显示缩放）。"
        text+='\n\n独立数值诊断：\n'+json.dumps(d.get('checks',{}),ensure_ascii=False,indent=2)
        if r.get('electrostatics'):text+='\n\n电静力学与界面：\n'+json.dumps({k:v for k,v in r['electrostatics'].items() if k not in ('potential_v','field_v_m','electron_density_cm3','hole_density_cm3','donors_cm3','acceptors_cm3','iteration_history')},ensure_ascii=False,indent=2)
        self.diagnostics.setPlainText(text)
    def hover(self,pos):
        if self.plot.sceneBoundingRect().contains(pos):
            pt=self.plot.plotItem.vb.mapSceneToView(pos);self.coordinates.setText(f'z={pt.x():.3f}nm    E={pt.y():.5f}eV')
    def export_diagnostic_to(self,path):
        from backend.app.exports import export_diagnostic_bundle
        if not self.last_diagnostic or not self.diagnostic_context or not self.diagnostic_context.matches(self.doc.project,self.doc.session_id):raise ValueError('当前输入没有可导出的未收敛诊断')
        Path(path).write_bytes(export_diagnostic_bundle(self.last_diagnostic))
    def export_diagnostic(self):
        if not self.last_diagnostic or not self.diagnostic_context or not self.diagnostic_context.matches(self.doc.project,self.doc.session_id):raise ValueError('当前输入没有可导出的未收敛诊断')
        path,_=W.QFileDialog.getSaveFileName(self,'导出未收敛诊断（非预测）','未收敛诊断.zip','ZIP诊断包 (*.zip)')
        if path:self.export_diagnostic_to(path)
    def export_to(self,path):
        page=self.active_exploration()
        if page:return page.export_result(path)
        if not self.current_result():raise ValueError('当前结果缺失或已过期，请先重新计算')
        Path(path).write_bytes(export_bundle(self.doc.result))
    def export(self):
        page=self.active_exploration()
        if page:return page.choose_export()
        if not self.current_result():raise ValueError('当前结果缺失或已过期，请先重新计算')
        path,_=W.QFileDialog.getSaveFileName(self,'导出可复核计算包','外延设计计算包.zip','ZIP计算包 (*.zip)')
        if path:self.export_to(path)
    def screenshot(self):
        path,_=W.QFileDialog.getSaveFileName(self,'保存窗口截图','桌面工作台.png','PNG (*.png)')
        if path:self.grab().save(path)
    def import_sketch(self):
        from native_app.sketch import SketchDialog
        dialog=SketchDialog(self)
        if dialog.exec():
            value=dialog.value
            def change(p):
                p['target'].update(points=value['points'],calibrated=True)
                p['sketch'].update(image_data=value['image_data'],calibrated=True,input_type='band',relative_points=value['points'],calibration=value['calibration'])
            self.doc.change(change);self.refresh();self.tabs.setCurrentWidget(self.sketch_page)
    def autosave(self):
        self.draft_timer.stop();self.draft_max_timer.stop()
        if not self.doc.dirty:return
        try:
            recovery.save_draft(self.doc.session_id,self.doc.project);self.statusBar().showMessage('已保存恢复草稿；Ctrl+S保存正式版本',4000);return True
        except OSError as error:
            self.log.appendPlainText('恢复草稿写入失败，原草稿仍保留：'+str(error));self.statusBar().showMessage('恢复草稿写入失败，原草稿仍保留',7000);return False
    def offer_recovery(self):
        from backend.app.storage.workspace_drafts import list_explorations
        generic=list_explorations()
        if generic:
            labels=[d['value'].name+' · '+d['saved_at'][:19] for d in generic]
            label,ok=W.QInputDialog.getItem(self,'恢复通用项目副本','原文件保持不变；选择一个恢复副本',labels,0,False)
            if ok:
                page=self.show_exploration(generic[labels.index(label)]['value']);page._dirty=True;page.save_draft();self.workspace_changed()
        drafts=recovery.list_recoverable_drafts()
        if not drafts:return
        labels=[d['project'].name+' · '+d['saved_at'][:19]+' · '+d['session_id'][:8] for d in drafts]
        label,ok=W.QInputDialog.getItem(self,'恢复未保存编辑','选择草稿；取消会保留原项目与草稿',labels,0,False)
        if ok and self.confirm_leave():
            draft=drafts[labels.index(label)];self.doc=Document(draft['project']);self.doc.dirty=True;self.refresh()
            if self.autosave():recovery.clear_draft(draft['session_id'])
    def record_task(self,tid,state):
        work=self.tasks.jobs.get(tid)
        if work is None or work.snapshot is None:return
        try:
            record=JobRecord(id=tid,kind=work.kind,status=state,input_snapshot=work.snapshot,options=work.options or {},completed=work.progress_count[0],total=work.progress_count[1],created_at=work.created_at,result=work.result,error=work.error)
            store.save_job_record(record)
        except Exception as error:self.log.appendPlainText('任务历史写入失败：'+str(error))
    def open_history_record(self,record):
        self.project_tabs.setCurrentIndex(0)
        self.doc=Document(record.input_snapshot);self.restore_result();self.refresh()
        if record.status!='succeeded' or not record.result:
            if record.result and (record.result.get('electrostatics') or {}).get('converged') is False:
                self.task_diagnostic(TaskContext.create(self.doc.project,self.doc.session_id),record.result);return
            self.log.appendPlainText(f'{record.kind}：{record.status}，已完成{record.completed}/{record.total}；'+record.error);self.tabs.setCurrentWidget(self.log);return
        if record.kind=='搜索':self.display_candidates(record.result)
        elif record.kind=='扫描':self.display_scan(record.result)
        elif record.kind=='计算':self.doc.result=record.result;self.refresh()
        elif record.kind=='采用候选':self.doc=Document(Project.model_validate(record.result['project']));self.doc.result=record.result['result'];self.refresh()
    def history_dialog(self):
        store.import_legacy_scan()
        records=store.list_job_records(summaries=True)
        if not records:W.QMessageBox.information(self,'任务历史','暂无任务历史');return
        d=W.QDialog(self);d.setWindowTitle('搜索与扫描历史');d.resize(800,450);layout=W.QVBoxLayout(d);table=W.QListWidget();layout.addWidget(table)
        for r in records:table.addItem(f"{r['created_at'][:19]} · {r['kind']} · {r['status']} · {r['completed']}/{r['total']} · {r['name']}")
        table.setCurrentRow(0);bar=W.QHBoxLayout();layout.addLayout(bar)
        def selected():return store.load_job_record(records[table.currentRow()]['id']) if table.currentRow()>=0 else None
        def reopen():
            r=selected()
            if r and self.confirm_leave():self.open_history_record(r);d.accept()
        def export_record():
            r=selected()
            if not r:return
            path,_=W.QFileDialog.getSaveFileName(d,'导出任务完整快照',r.id+'.json','JSON (*.json)')
            if path:Path(path).write_text(r.model_dump_json(indent=2),encoding='utf-8')
        def remove():
            r=selected()
            if not r:return
            if W.QMessageBox.question(d,'清理任务记录','仅删除所选任务历史，保留项目与版本。是否继续？')==W.QMessageBox.StandardButton.Yes:
                store.delete_job_records([r.id]);records.pop(table.currentRow());table.takeItem(table.currentRow())
        for text,fn in [('打开快照',reopen),('导出完整JSON',export_record),('删除所选记录',remove)]:
            button=W.QPushButton(text);button.clicked.connect(lambda checked=False,fn=fn:self.safe(fn));bar.addWidget(button)
        d.exec()
    def compare_dialog(self):
        from native_app.dialogs.compare import CompareDialog
        CompareDialog(self).exec()
    def sources(self):
        d=W.QDialog(self);d.setWindowTitle('模型与材料来源');d.resize(850,650);layout=W.QVBoxLayout(d);text=W.QPlainTextEdit();text.setReadOnly(True);text.setPlainText((resource_root()/'docs/SOURCES.md').read_text(encoding='utf-8'));layout.addWidget(text);d.exec()
    def _close_plots(self):
        if getattr(self,'_plots_closed',False):return
        self._plots_closed=True
        if hasattr(self,'floating_ai'):self.floating_ai.dispose()
        self.plot.scene().sigMouseMoved.disconnect(self.hover)
        close_plot_widgets(self.plot,self.potential_plot,self.field_plot,self.charge_plot,self.convergence_plot,self.scan_plot)
    def closeEvent(self,event):
        children=[*getattr(self,'figure_windows',[]),*getattr(self,'performance_windows',[]),*getattr(self,'exploration_windows',[])]
        running=[child for child in children if child._pool.activeThreadCount()]
        if running:
            for child in running:
                work=getattr(child,'work',None) or getattr(child,'_work',None)
                if work:work.cancelled.set()
            event.ignore();QtCore.QTimer.singleShot(75,self.close);return
        if hasattr(self,'ai_panel') and self.ai_panel.pool.activeThreadCount():
            self.waiting_ai_close=True;self.ai_panel.cancel();event.ignore()
            self.ai_panel.context_note.setText('正在取消AI请求并等待网络读取安全结束，随后关闭窗口。')
            QtCore.QTimer.singleShot(75,self.close);return
        self.waiting_ai_close=False
        if getattr(self,'force_close',False):
            if self.job:self.job.cancelled.set()
            for child in children:child.close()
            self.draft_timer.stop();self.draft_max_timer.stop();self._close_plots()
            event.accept();return
        if self.job:
            dialog=W.QMessageBox(self);dialog.setWindowTitle('任务运行中');dialog.setText('选择任务结束后关闭，或取消任务后关闭。当前数值步骤会安全结束。')
            wait=dialog.addButton('等待完成后关闭',W.QMessageBox.ButtonRole.AcceptRole);cancel=dialog.addButton('取消任务并关闭',W.QMessageBox.ButtonRole.DestructiveRole);dialog.addButton('返回软件',W.QMessageBox.ButtonRole.RejectRole);dialog.exec()
            if dialog.clickedButton() in (wait,cancel):self.close_after_task=True
            if dialog.clickedButton()==cancel:self.tasks.cancel(self.job.context.task_id)
            event.ignore();return
        if not self.confirm_leave():event.ignore();return
        for child in list(getattr(self,'exploration_windows',[])):
            if not getattr(child,'_plots_closed',False) and not self.confirm_workspace_close(child):event.ignore();return
        for child in getattr(self,'figure_windows',[]):
            if child.isVisible() and not child.confirm_discard():event.ignore();return
        for child in getattr(self,'figure_windows',[]):child.force_close=True
        for child in children:child.close()
        self._close_plots();event.accept()

def create_app():
    app=W.QApplication.instance() or W.QApplication([])
    if getattr(app,'_epitaxy_initialized',False):return app
    from native_app.gui_gc import ensure_gui_garbage_collector
    ensure_gui_garbage_collector(app)
    app.setApplicationName('AI Epitaxy Designer');app.setOrganizationName('AI Epitaxy Designer');app.setStyle('Fusion')
    app.setFont(QtGui.QFont('Microsoft YaHei UI',9))
    icon=resource_root()/'assets/app_icon.ico'
    if icon.exists():app.setWindowIcon(QtGui.QIcon(str(icon)))
    app.setStyleSheet('''QMainWindow,QDialog{background:#f2f2f2;} QMenuBar,QToolBar{background:#ededed;} QToolBar{border-bottom:1px solid #b8b8b8;spacing:8px;padding:5px;} QTableWidget,QPlainTextEdit,QLineEdit{background:white;border:1px solid #b9bdc3;selection-background-color:#d7e8fa;selection-color:#142f4b;} QHeaderView::section{background:#eee;border:0;border-right:1px solid #c8c8c8;border-bottom:1px solid #b8b8b8;padding:6px;} QPushButton{padding:5px 9px;} QGroupBox{border:1px solid #c2c2c2;margin-top:10px;padding-top:10px;} QGroupBox::title{subcontrol-origin:margin;left:8px;} QLabel#sectionTitle{font-size:16px;font-weight:600;color:#253847;} QLabel#muted{color:#555f68;} QTabWidget::pane{border:1px solid #b8b8b8;} QStatusBar{background:#e7e7e7;}''')
    from native_app.design.tokens import apply
    apply(app)
    from native_app.parameter_wheel_guard import install
    install(app)
    app._epitaxy_initialized=True
    return app
