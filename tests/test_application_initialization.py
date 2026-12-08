from PySide6 import QtCore, QtWidgets
from native_app.window import create_app


def test_getting_existing_application_does_not_restyle_open_editors():
    app=create_app()
    class Editor(QtWidgets.QLineEdit):
        style_changes=0
        def changeEvent(self,event):
            if event.type()==QtCore.QEvent.Type.StyleChange:self.style_changes+=1
            super().changeEvent(event)
    editor=Editor('unsaved edit');editor.show();app.processEvents()
    try:
        editor.style_changes=0
        assert create_app() is app
        app.processEvents()
        assert editor.text()=='unsaved edit'
        assert editor.style_changes==0
    finally:editor.close();editor.deleteLater();app.processEvents()
