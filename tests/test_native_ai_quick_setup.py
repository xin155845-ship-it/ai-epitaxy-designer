from PySide6 import QtWidgets as W
from backend.app.ai.settings import AISettingsStore
from native_app.dialogs.ai_quick_setup import AIQuickSetupDialog


class Vault:
    def protect(self,s):return s.encode().hex()
    def unprotect(self,s):return bytes.fromhex(s).decode()


def test_native_key_only_save(tmp_path):
    # Explicit standalone fixture keeps this dialog independent from main-window state.
    from native_app.window import create_app
    app=create_app()
    store=AISettingsStore(tmp_path/'settings.json',vault=Vault())
    dialog=AIQuickSetupDialog(store=store)
    dialog.preset.setCurrentIndex(dialog.preset.findData('deepseek-official'))
    assert dialog.model.currentText()=='deepseek-chat'
    assert not store.profiles
    dialog.key.setText('test-only-key')
    assert dialog.save_profile()
    assert dialog.value.id==store.profiles[0].id
    assert dialog.key.echoMode()==W.QLineEdit.EchoMode.Password
    dialog.close()
