import pytest
from PySide6 import QtCore as C,QtWidgets as W,QtTest
from native_app.window import create_app


def test_step_buttons_have_separate_clickable_regions_and_preserve_decimal_step():
    app=create_app();editor=W.QDoubleSpinBox();editor.setRange(0,3);editor.setDecimals(2);editor.setSingleStep(.25);editor.setValue(1.25);editor.resize(150,36);editor.show();app.processEvents()
    try:
        option=W.QStyleOptionSpinBox();editor.initStyleOption(option);style=editor.style()
        up=style.subControlRect(W.QStyle.ComplexControl.CC_SpinBox,option,W.QStyle.SubControl.SC_SpinBoxUp,editor)
        down=style.subControlRect(W.QStyle.ComplexControl.CC_SpinBox,option,W.QStyle.SubControl.SC_SpinBoxDown,editor)
        assert up.width()>=20 and down.width()>=20 and up.height()>=12 and down.height()>=12
        assert not up.intersects(down)
        QtTest.QTest.mouseClick(editor,C.Qt.MouseButton.LeftButton,pos=up.center());assert editor.value()==pytest.approx(1.5)
        QtTest.QTest.mouseClick(editor,C.Qt.MouseButton.LeftButton,pos=down.center());assert editor.value()==pytest.approx(1.25)
        editor.setValue(3);QtTest.QTest.mouseClick(editor,C.Qt.MouseButton.LeftButton,pos=up.center());assert editor.value()==3
        QtTest.QTest.mouseClick(editor,C.Qt.MouseButton.LeftButton,pos=down.center());assert editor.value()==pytest.approx(2.75)
    finally:editor.close();editor.deleteLater();app.processEvents()
