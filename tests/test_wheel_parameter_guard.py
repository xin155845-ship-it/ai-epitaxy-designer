import pytest
from PySide6 import QtCore as C,QtGui as G,QtWidgets as W
from native_app.window import create_app


def wheel(widget):
    pos=C.QPointF(widget.rect().center());global_pos=C.QPointF(widget.mapToGlobal(widget.rect().center()))
    event=G.QWheelEvent(pos,global_pos,C.QPoint(),C.QPoint(0,-120),C.Qt.MouseButton.NoButton,C.Qt.KeyboardModifier.NoModifier,C.Qt.ScrollPhase.NoScrollPhase,False)
    W.QApplication.sendEvent(widget,event)


@pytest.mark.parametrize('control',['spin','double','combo','slider'])
def test_wheel_never_changes_parameter_even_when_focused_and_scrolls_page(control):
    app=create_app();scroll=W.QScrollArea();scroll.resize(380,240);body=W.QWidget();layout=W.QVBoxLayout(body)
    if control=='spin':editor=W.QSpinBox();editor.setValue(12);read=editor.value
    elif control=='double':editor=W.QDoubleSpinBox();editor.setValue(12.5);read=editor.value
    elif control=='combo':editor=W.QComboBox();editor.addItems(['GaAs','AlGaAs','InAs']);editor.setCurrentIndex(1);read=editor.currentIndex
    else:editor=W.QSlider(C.Qt.Orientation.Horizontal);editor.setValue(30);read=editor.value
    layout.addWidget(editor);space=W.QWidget();space.setMinimumHeight(900);layout.addWidget(space);scroll.setWidget(body);scroll.setWidgetResizable(True);scroll.show();app.processEvents();editor.setFocus()
    try:
        before=read();wheel(editor);app.processEvents()
        assert read()==before
        assert scroll.verticalScrollBar().value()>0
        if control=='spin':editor.stepUp();assert editor.value()==before+1
        elif control=='combo':editor.setCurrentIndex(2);assert editor.currentIndex()==2
    finally:scroll.close();scroll.deleteLater();app.processEvents()
