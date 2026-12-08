"""Shared colors and density for real Qt widgets, without changing numerical data."""
COLORS={'ink':'#242424','muted':'#6b6b68','primary':'#30302e','accent':'#555550','canvas':'#f7f7f5','border':'#deded9','surface':'#ffffff'}

STYLE='''
QMainWindow,QDialog{background:#f7f7f5;color:#242424;}
QWidget{font-family:"Microsoft YaHei UI";font-size:9pt;font-weight:400;}
QMenuBar{background:#ffffff;padding:4px;color:#363633;}
QMenuBar::item:selected,QMenu::item:selected{background:#eaeae6;color:#242424;}
QMenu{background:white;border:1px solid #deded9;padding:5px;}
QMenu::item{padding:7px 24px;}
QToolBar{background:#ffffff;border:0;border-bottom:1px solid #deded9;spacing:6px;padding:5px;}
QToolButton{border:1px solid transparent;border-radius:5px;padding:4px 8px;color:#363633;}
QToolButton:hover{background:#efefeb;border-color:#c9c9c2;}
QLabel#brand{color:#242424;font-size:10pt;font-weight:600;padding:0 12px;}
QLabel#sectionTitle{font-size:10pt;font-weight:600;color:#30302e;padding:4px 0;}
QLabel#muted,QLabel#contextStrip{color:#6b6b68;padding:4px;}
QLabel#resultState{color:#a96514;background:#fff5e5;border-radius:4px;padding:4px 8px;}
QPushButton{background:#ffffff;border:1px solid #d6d6d0;border-radius:5px;padding:4px 8px;color:#343432;}
QPushButton:hover{background:#efefeb;border-color:#a4a49c;}
QPushButton:pressed{background:#e3e3dc;}
QPushButton:disabled,QToolButton:disabled{color:#8c8c84;background:#f2f2ef;}
QPushButton[role="primary"]{background:#30302e;color:white;border-color:#30302e;font-weight:600;}
QPushButton[role="primary"]:hover{background:#151514;}
QPushButton[role="primary"]:disabled{background:#c2c2ba;border-color:#c2c2ba;color:#f8f8f5;}
QLineEdit,QPlainTextEdit,QTextEdit,QSpinBox,QDoubleSpinBox,QComboBox{background:#ffffff;color:#242424;border:1px solid #d6d6d0;border-radius:4px;padding:3px;selection-background-color:#deded7;selection-color:#242424;}
QLineEdit:focus,QPlainTextEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus,QPushButton:focus{border:1px solid #30302e;}
QTableView,QTreeView,QListView{background:white;alternate-background-color:#f8f8f5;color:#343432;border:1px solid #deded9;gridline-color:#e9e9e3;selection-background-color:#e7e7e0;selection-color:#242424;}
QTableView::item{padding:4px;}
QHeaderView::section{background:#f1f1ed;color:#4b4b46;border:0;border-bottom:1px solid #deded9;border-right:1px solid #e5e5df;padding:5px 5px;font-weight:600;}
QTabWidget::pane{background:white;border:1px solid #deded9;border-radius:4px;}
QTabBar::tab{background:#efefeb;border:0;padding:6px 10px;color:#686862;}
QTabBar::tab:selected{background:white;color:#242424;border-bottom:2px solid #30302e;}
QGroupBox{background:white;border:1px solid #deded9;border-radius:6px;margin-top:12px;padding:8px 6px 5px;}
QGroupBox::title{subcontrol-origin:margin;left:12px;color:#4b4b46;font-weight:600;}
QDockWidget::title{background:#efefeb;color:#343432;padding:8px;font-weight:600;}
QSplitter::handle{background:#e7e7e1;}
QSplitter::handle:horizontal{width:5px;}
QSplitter::handle:vertical{height:5px;}
QStatusBar{background:#efefeb;color:#686862;padding:3px;}
QScrollArea{border:0;background:transparent;}
QScrollBar:vertical{background:#f2f2ee;width:10px;margin:0;}
QScrollBar::handle:vertical{background:#c4c4bc;min-height:30px;border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}
QProgressBar{border:1px solid #deded9;border-radius:3px;background:#efefeb;text-align:center;color:#242424;}
QProgressBar::chunk{background:#b8b8ae;border-radius:2px;}
QSlider::groove:horizontal{height:4px;background:#d9d9d2;border-radius:2px;}
QSlider::sub-page:horizontal{background:#5b5b55;border-radius:2px;}
QSlider::handle:horizontal{width:12px;margin:-5px 0;background:#ffffff;border:1px solid #72726a;border-radius:6px;}
QToolTip{background:#30302e;color:white;border:0;padding:6px;}
'''


STEP_STYLE='''
QSpinBox,QDoubleSpinBox{padding-right:25px;min-height:22px;}
QSpinBox::up-button,QDoubleSpinBox::up-button{subcontrol-origin:border;subcontrol-position:top right;width:22px;border-left:1px solid #d6d6d0;border-bottom:1px solid #deded8;border-top-right-radius:3px;background:#f3f3ef;margin:1px 1px 0 0;}
QSpinBox::down-button,QDoubleSpinBox::down-button{subcontrol-origin:border;subcontrol-position:bottom right;width:22px;border-left:1px solid #d6d6d0;border-bottom-right-radius:3px;background:#f3f3ef;margin:0 1px 1px 0;}
QSpinBox::up-button:hover,QSpinBox::down-button:hover,QDoubleSpinBox::up-button:hover,QDoubleSpinBox::down-button:hover{background:#e7e7df;}
QSpinBox::up-button:pressed,QSpinBox::down-button:pressed,QDoubleSpinBox::up-button:pressed,QDoubleSpinBox::down-button:pressed{background:#d4d4ca;}
QSpinBox::up-button:disabled,QSpinBox::down-button:disabled,QDoubleSpinBox::up-button:disabled,QDoubleSpinBox::down-button:disabled{background:#f5f5f1;}
QSpinBox::up-arrow,QDoubleSpinBox::up-arrow{image:url("@ASSET@/step-up.svg");width:12px;height:8px;}
QSpinBox::down-arrow,QDoubleSpinBox::down-arrow{image:url("@ASSET@/step-down.svg");width:12px;height:8px;}
QSpinBox::up-arrow:disabled,QSpinBox::up-arrow:off,QDoubleSpinBox::up-arrow:disabled,QDoubleSpinBox::up-arrow:off{image:url("@ASSET@/step-up-disabled.svg");}
QSpinBox::down-arrow:disabled,QSpinBox::down-arrow:off,QDoubleSpinBox::down-arrow:disabled,QDoubleSpinBox::down-arrow:off{image:url("@ASSET@/step-down-disabled.svg");}
QComboBox{padding-right:24px;}
QComboBox::drop-down{subcontrol-origin:border;subcontrol-position:top right;width:22px;border-left:1px solid #deded9;border-top-right-radius:3px;border-bottom-right-radius:3px;background:#f3f3ef;margin:1px;}
QComboBox::down-arrow{image:url("@ASSET@/step-down.svg");width:12px;height:8px;}
QComboBox::down-arrow:disabled{image:url("@ASSET@/step-down-disabled.svg");}
'''


def apply(app):
    import os
    from PySide6.QtGui import QFont,QPalette,QColor
    font=QFont('Microsoft YaHei UI',9);font.setFamilies(['Microsoft YaHei UI','Segoe UI']);app.setFont(font)
    palette=app.palette()
    for role,color in [(QPalette.ColorRole.Window,'#f7f7f5'),(QPalette.ColorRole.WindowText,'#242424'),(QPalette.ColorRole.Base,'#ffffff'),(QPalette.ColorRole.Text,'#242424'),(QPalette.ColorRole.Button,'#f3f3ef'),(QPalette.ColorRole.ButtonText,'#242424'),(QPalette.ColorRole.Highlight,'#d6d6ce'),(QPalette.ColorRole.HighlightedText,'#202020'),(QPalette.ColorRole.Link,'#454540')]:palette.setColor(role,QColor(color))
    app.setPalette(palette)
    from backend.app.runtime import resource_root
    if os.environ.get('EPITAXY_CLASSIC_UI')!='1':app.setStyleSheet(STYLE+STEP_STYLE.replace('@ASSET@',(resource_root()/'assets/controls').as_posix()))
    if not hasattr(app,'_epitaxy_window_placement'):
        from PySide6 import QtCore as C,QtWidgets as W
        class WindowPlacement(C.QObject):
            def eventFilter(self,widget,event):
                if event.type()==C.QEvent.Type.Show and isinstance(widget,(W.QMainWindow,W.QDialog)) and widget.isWindow() and not widget.property('initialPlacementDone'):
                    widget.setProperty('initialPlacementDone',True)
                    available=widget.screen().availableGeometry()
                    W.QWidget.resize(widget,min(widget.size().width(),available.width()-16),min(widget.size().height(),available.height()-40))
                    frame=widget.frameGeometry();frame.moveCenter(available.center());W.QWidget.move(widget,frame.topLeft())
                return False
        app._epitaxy_window_placement=WindowPlacement(app);app.installEventFilter(app._epitaxy_window_placement)


def polish_table(table):
    table.setAlternatingRowColors(True);table.verticalHeader().setDefaultSectionSize(28)
    table.verticalHeader().setMinimumSectionSize(24)
    metrics=table.horizontalHeader().fontMetrics()
    for column in range(table.columnCount()):
        item=table.horizontalHeaderItem(column)
        if item:
            item.setToolTip(item.text());table.setColumnWidth(column,max(table.columnWidth(column),metrics.horizontalAdvance(item.text())+20))
