"""One movable, application-owned analysis entry; dragging never submits."""
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from shiboken6 import isValid
from native_app.analysis_regions import AnalysisRegions,AnalysisTarget,LABELS,main_context_provider


class FloatingAIButton(W.QPushButton):
    dragged=C.Signal(object)
    placed=C.Signal(object)

    def __init__(self,owner):
        super().__init__('AI',owner)
        self.setWindowFlags(C.Qt.WindowType.Tool|C.Qt.WindowType.FramelessWindowHint)
        self.setAttribute(C.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(C.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(44,44);self.setAccessibleName('AI结构与结果综合分析')
        self.setFocusPolicy(C.Qt.FocusPolicy.StrongFocus)
        self.setCursor(C.Qt.CursorShape.OpenHandCursor)
        self.setStyleSheet('QPushButton{border-radius:22px;background:#353532;color:white;font-size:13px;font-weight:600;border:2px solid #f4f1e9;padding:0;} QPushButton:hover{background:#50504a;} QPushButton:pressed{background:#20201e;} QPushButton:focus{border:2px solid #b59760;}')
        self._press=None;self._dragging=False

    def mousePressEvent(self,event):
        if event.button()==C.Qt.MouseButton.LeftButton:
            self._press=event.globalPosition().toPoint();self._origin=self.pos();self._dragging=False
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._press is not None:
            delta=event.globalPosition().toPoint()-self._press
            if delta.manhattanLength()>=W.QApplication.startDragDistance():self._dragging=True
            if self._dragging:
                self.setDown(False);self.setCursor(C.Qt.CursorShape.ClosedHandCursor)
                self.move(self._origin+delta);self.dragged.emit(event.globalPosition().toPoint());event.accept();return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        dragged=self._dragging;self._press=None;self._dragging=False;self.setCursor(C.Qt.CursorShape.OpenHandCursor)
        if dragged:
            self.setDown(False);self.placed.emit(event.globalPosition().toPoint());event.accept();return
        super().mouseReleaseEvent(event)


class FloatingAIController(C.QObject):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.host=owner;self.regions=AnalysisRegions(owner);self._disposed=False
        self.button=FloatingAIButton(owner);self._updating=False
        self.button.clicked.connect(self.activate);self.button.dragged.connect(self.preview);self.button.placed.connect(self.place)
        self.shortcut=G.QShortcut(G.QKeySequence('Ctrl+Alt+A'),owner)
        self.shortcut.setContext(C.Qt.ShortcutContext.ApplicationShortcut);self.shortcut.activated.connect(self.activate)
        self.button.setContextMenuPolicy(C.Qt.ContextMenuPolicy.CustomContextMenu)
        self.button.customContextMenuRequested.connect(self.menu)
        self.button.setToolTip('当前项目综合分析\n拖动选择区域，短按或Ctrl+Alt+A立即分析；右键可复位。')
        W.QApplication.instance().installEventFilter(self)
        self.reset_position()

    def dispose(self):
        """Release the application-wide filter only after owner close is accepted."""
        if self._disposed:return
        self._disposed=True
        app=W.QApplication.instance()
        if app is not None:app.removeEventFilter(self)
        self.shortcut.setEnabled(False)
        if isValid(self.button):self.button.setEnabled(False);self.button.close()
        self.regions.windows.clear();self.regions.widgets.clear()

    def menu(self,pos):
        if self._disposed:return
        menu=W.QMenu(self.button);menu.addAction('复位AI悬浮按钮',self.reset_position);menu.exec(self.button.mapToGlobal(pos))

    def adopt_window(self,window):
        if self._disposed:return
        if window is self.host:return
        point=self.button.pos();self.host=window
        self.button.setParent(window,C.Qt.WindowType.Tool|C.Qt.WindowType.FramelessWindowHint)
        self.button.move(point)
        if window.isVisible():self.button.show()

    def bounds(self):
        rect=C.QRect(self.host.mapToGlobal(C.QPoint(0,0)),self.host.size())
        screen=self.host.screen()
        if screen:rect=rect.intersected(screen.availableGeometry())
        return rect

    def clamp(self):
        if not isValid(self.host):self.host=self.owner
        rect=self.bounds();point=self.button.pos()
        point.setX(max(rect.left(),min(point.x(),rect.right()-self.button.width()+1)))
        point.setY(max(rect.top(),min(point.y(),rect.bottom()-self.button.height()+1)))
        self.button.move(point)

    def reset_position(self):
        if self._disposed:return
        self.adopt_window(self.owner);rect=self.bounds()
        self.button.move(rect.right()-self.button.width()-24,rect.top()+100);self.clamp()
        if self.owner.isVisible():self.button.show()

    def target(self):
        if self._disposed:return None
        return self.regions.resolve(self.button.geometry().center(),self.button)

    def preview(self,point=None):
        target=self.target()
        if target:
            self.button.setToolTip(target.label+'\n松开仅放置，短按或Ctrl+Alt+A开始分析；右键可复位。')
            self.button.setAccessibleDescription(target.label)
            W.QToolTip.showText(self.button.geometry().bottomLeft()+C.QPoint(0,8),target.label,self.button)
        return target

    def place(self,point):
        target=self.preview(point)
        if target:self.adopt_window(target.window)
        self.clamp();self.preview()

    def activate(self):
        if self._disposed:return
        def launch():
            target=self.target()
            if target is None and self.host.isVisible() and hasattr(self.host,'selected_band_provider'):
                target=AnalysisTarget('bands',LABELS['bands'],self.host,self.host.selected_band_provider())
            if target is None:
                # Hidden-window programmatic invocation still has a defined local
                # target. Never infer data from another application's geometry.
                target=AnalysisTarget('project',LABELS['project'],self.owner,main_context_provider(self.owner,'project'))
            self.button.setToolTip(target.label+'\n拖动选择区域，短按或Ctrl+Alt+A立即分析；右键可复位。')
            self.button.setAccessibleDescription(target.label)
            self.owner.ai_performance_dialog(context_provider=target.provider,autostart=True)
        self.owner.safe(launch)

    def eventFilter(self,obj,event):
        if self._disposed or self._updating or not isValid(self.button):return False
        kind=event.type()
        if kind==C.QEvent.Type.ApplicationDeactivate:self.button.hide()
        elif kind==C.QEvent.Type.ApplicationActivate:
            if self.host.isVisible():self.button.show()
        elif obj in self.regions.windows or obj is self.owner:
            self._updating=True
            try:
                if kind in (C.QEvent.Type.WindowActivate,C.QEvent.Type.Show) and not self.button._dragging:
                    self.adopt_window(obj);self.clamp();self.button.show()
                elif kind in (C.QEvent.Type.Resize,C.QEvent.Type.Move) and obj is self.host and not self.button._dragging:self.clamp()
                elif kind==C.QEvent.Type.Hide and obj is self.host:
                    self.button.hide()
                    if obj is not self.owner and self.owner.isVisible():self.reset_position()
            finally:self._updating=False
        return False
