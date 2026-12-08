"""Native workbench shell. Menus retain every existing specialist tool."""
from PySide6 import QtCore as C,QtGui as G,QtWidgets as W


def install(window):
    w=window
    from native_app.task_center import TaskCenter
    w.task_center=TaskCenter(w);w.addDockWidget(C.Qt.DockWidgetArea.BottomDockWidgetArea,w.task_center);w.resizeDocks([w.task_center],[165],C.Qt.Orientation.Vertical)
    w.task_center.hide()
    tasks=W.QPushButton('任务中心');tasks.clicked.connect(lambda:w.task_center.setVisible(not w.task_center.isVisible()));w.statusBar().addPermanentWidget(tasks)
    # A scrollable viewport keeps every native control reachable on small/high-DPI screens.
    central=w.takeCentralWidget();viewport=W.QScrollArea();viewport.setWidgetResizable(True);viewport.setWidget(central);w.setCentralWidget(viewport);w.setMinimumSize(850,480)
    w.setDockOptions(W.QMainWindow.DockOption.AllowNestedDocks|W.QMainWindow.DockOption.AllowTabbedDocks)
    w.tools.setObjectName('workbenchCommands');w.tools.clear()
    brand=W.QLabel('EPITAXY');brand.setObjectName('brand');w.tools.addWidget(brand)
    for title,callback in [('结构设计',lambda:w.project_tabs.setFocus()),('计算与结果',lambda:w.fit_plots()),('参数扫描',lambda:w.safe(w.scan_dialog)),('科学绘图',lambda:w.safe(w.figure_dialog))]:
        action=w.tools.addAction(title,callback)
    spacer=W.QWidget();spacer.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Preferred);w.tools.addWidget(spacer)
    w.tools.addAction(w.run_action)
    w.tools.addAction(w.sentence_action)
    for title,callback in [('保存',w.save),('全部功能',lambda:command_palette(w))]:
        w.tools.addAction(title,lambda checked=False,fn=callback:w.safe(fn))
    w.ai_panel.generate_structure.setProperty('role','primary');w.ai_panel.run_candidate.setProperty('role','primary')
    w.ai_panel.setWindowTitle('AI助手 · 生成、审阅与运行')
    compact_ai(w.ai_panel)
    # Scrolling keeps all controls reachable on smaller and scaled displays.
    content=w.ai_panel.widget();scroll=W.QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(content);w.ai_panel.setWidget(scroll)
    content.setMinimumWidth(340);w.ai_panel.setMinimumWidth(355)
    def adapt_ai(visible):
        screen=w.screen().availableGeometry()
        if visible and (w.size().width()<1200 or screen.width()<1200) and not w.ai_panel.isFloating():
            w.ai_panel.setFloating(True);w.ai_panel.resize(min(440,screen.width()),min(820,screen.height()-40));w.ai_panel.move(screen.center()-w.ai_panel.rect().center())
    w.ai_panel.visibilityChanged.connect(adapt_ai)
    view=next(a.menu() for a in w.menuBar().actions() if a.text().startswith('视图'))
    view.addAction(w.task_center.toggleViewAction());layouts=view.addMenu('工作区布局')
    for name,ai,task in [('专注结构',False,False),('AI协同',True,True),('计算审阅',False,True)]:
        layouts.addAction(name,lambda checked=False,a=ai,t=task:(w.ai_panel.setVisible(a),w.task_center.setVisible(t)))
    settings=C.QSettings('EpitaxyDesigner','NativeWorkbench')
    layouts.addAction('保存当前布局',lambda:settings.setValue('layout/v1',w.saveState(1)))
    def restore():
        value=settings.value('layout/v1')
        if value:w.restoreState(value,1)
        for dock in w.findChildren(W.QDockWidget):
            if dock.isFloating() and not any(s.availableGeometry().intersects(dock.frameGeometry()) for s in W.QApplication.screens()):dock.setFloating(False)
    layouts.addAction('恢复已保存布局',restore)
    layouts.addAction('重置默认布局',lambda:(w.ai_panel.setFloating(False),w.addDockWidget(C.Qt.DockWidgetArea.RightDockWidgetArea,w.ai_panel),w.ai_panel.hide(),w.task_center.setFloating(False),w.addDockWidget(C.Qt.DockWidgetArea.BottomDockWidgetArea,w.task_center),w.task_center.show()))
    action=G.QAction('查找功能…',w);action.setShortcut('Ctrl+K');action.triggered.connect(lambda:command_palette(w));view.addAction(action)
    from native_app.design.tokens import polish_table
    for table in w.findChildren(W.QTableWidget):polish_table(table)
    w.normal_workspace.setSizes([400,1050])
    from native_app.plots import compact_plot
    import pyqtgraph as pg
    for plot in w.findChildren(pg.PlotWidget):compact_plot(plot)


def compact_ai(panel):
    layout=panel.widget().layout()
    advanced=W.QWidget();form=W.QFormLayout(advanced)
    for label,widget in [('输入范围',panel.scope),('工作方式',panel.level),('结构类型',panel.generation_target)]:
        layout.removeWidget(widget);form.addRow(label,widget)
    toggle=W.QToolButton();toggle.setText('生成选项与范围');toggle.setCheckable(True);toggle.setToolButtonStyle(C.Qt.ToolButtonStyle.ToolButtonTextBesideIcon);toggle.setArrowType(C.Qt.ArrowType.RightArrow)
    toggle.toggled.connect(lambda checked:(advanced.setVisible(checked),toggle.setArrowType(C.Qt.ArrowType.DownArrow if checked else C.Qt.ArrowType.RightArrow)))
    layout.insertWidget(1,toggle);layout.insertWidget(2,advanced);advanced.hide()
    index=layout.indexOf(panel.output);layout.removeWidget(panel.output);layout.removeWidget(panel.diff)
    review=W.QTabWidget();review.addTab(panel.output,'候选说明与依据');review.addTab(panel.diff,'参数差异');panel.diff.setMaximumHeight(16777215);layout.insertWidget(index,review,1)
    panel.prompt.setPlaceholderText('描述器件、材料或目标即可。\n例如：10个周期的InAs/GaSb超晶格。\n未确定参数会给出可编辑候选和假设。')


def command_palette(window):
    dialog=W.QDialog(window);dialog.setWindowTitle('全部功能 · Ctrl+K');dialog.resize(650,520);layout=W.QVBoxLayout(dialog)
    search=W.QLineEdit();search.setPlaceholderText('输入功能名称，例如：扫描、API、导出、恢复');layout.addWidget(search)
    items=W.QListWidget();layout.addWidget(items,1)
    actions=[];seen=set()
    for action in window.findChildren(G.QAction):
        text=action.text().replace('&','')
        if not text or text in seen or action.menu() or action.isSeparator():continue
        seen.add(text);actions.append(action)
    def populate():
        items.clear()
        for action in actions:
            if search.text().casefold() not in action.text().casefold():continue
            item=W.QListWidgetItem(action.text().replace('&','')+('  · '+action.toolTip() if not action.isEnabled() else ''))
            item.setData(C.Qt.ItemDataRole.UserRole,action);items.addItem(item)
            if not action.isEnabled():item.setFlags(item.flags() & ~C.Qt.ItemFlag.ItemIsEnabled)
    def activate(item):
        action=item.data(C.Qt.ItemDataRole.UserRole)
        if action and action.isEnabled():dialog.accept();action.trigger()
    search.textChanged.connect(populate);items.itemActivated.connect(activate);populate();search.setFocus();dialog.exec()
