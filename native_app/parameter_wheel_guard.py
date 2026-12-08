"""Wheel gestures scroll containers, never mutate parameter editors."""
from PySide6 import QtCore as C,QtGui as G,QtWidgets as W


class ParameterWheelGuard(C.QObject):
    def eventFilter(self,target,event):
        if event.type()!=C.QEvent.Type.Wheel or not isinstance(target,W.QWidget):return False
        control=target
        while control is not None and not isinstance(control,(W.QAbstractSpinBox,W.QComboBox,W.QSlider)):
            # A combo popup's item view must retain ordinary list scrolling.
            if isinstance(control,W.QAbstractScrollArea):return False
            control=control.parentWidget()
        if control is None:return False
        parent=control.parentWidget()
        while parent is not None:
            if isinstance(parent,W.QAbstractScrollArea):
                horizontal=abs(event.angleDelta().x())>abs(event.angleDelta().y())
                bar=parent.horizontalScrollBar() if horizontal else parent.verticalScrollBar()
                if bar.maximum()>bar.minimum():
                    viewport=parent.viewport();pos=C.QPointF(viewport.mapFromGlobal(event.globalPosition().toPoint()))
                    forwarded=G.QWheelEvent(pos,event.globalPosition(),event.pixelDelta(),event.angleDelta(),event.buttons(),event.modifiers(),event.phase(),event.inverted())
                    W.QApplication.sendEvent(viewport,forwarded);event.accept();return True
            parent=parent.parentWidget()
        event.accept();return True


def install(app):
    if not hasattr(app,'_epitaxy_wheel_guard'):
        app._epitaxy_wheel_guard=ParameterWheelGuard(app);app.installEventFilter(app._epitaxy_wheel_guard)
