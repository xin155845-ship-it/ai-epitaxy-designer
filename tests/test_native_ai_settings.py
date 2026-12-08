"""Native AI settings: real Qt controls and protected-store transactions."""
import importlib
import base64
import io
import json
import threading
import time

import httpx
import pytest
from PySide6 import QtCore as C, QtWidgets as W

from backend.app.ai.settings import AISettingsStore, ProviderConfig
from backend.app.ai.providers import AIClient
from PIL import Image


class Vault:
    fail = False

    def protect(self, value):
        if self.fail:
            raise ValueError('secret diagnostic must never appear')
        return 'protected:' + value.encode().hex()

    def unprotect(self, value):
        return bytes.fromhex(value.removeprefix('protected:')).decode()


@pytest.fixture(scope='module')
def app():
    return W.QApplication.instance() or W.QApplication([])


@pytest.fixture
def dialog(app, tmp_path):
    try:
        module = importlib.import_module('native_app.dialogs.ai_settings')
    except ModuleNotFoundError:
        pytest.fail('Native AI settings dialog is not implemented')
    store = AISettingsStore(tmp_path/'settings.json', vault=Vault())
    cfg = ProviderConfig(name='Original', base_url='https://example.test/v1', model='model',
                         timeout_seconds=13.123456789, input_token_price=0.000001234567891,
                         extra_headers={'X-Private':'private-header'})
    store.profiles = [cfg]
    store.set_secret(cfg.id, 'private-key')
    store.save()
    instance = module.AISettingsDialog(store=store)
    yield instance
    instance.reject()
    instance._pool.waitForDone(3000)
    app.processEvents()
    instance.deleteLater()
    C.QCoreApplication.sendPostedEvents(None, C.QEvent.Type.DeferredDelete)


def test_save_keeps_secret_and_exact_unedited_numbers(dialog):
    dialog.name_edit.setText('Renamed')
    assert dialog.save_profile()
    cfg = dialog.store.profiles[0]
    assert cfg.name == 'Renamed'
    assert cfg.timeout_seconds == 13.123456789
    assert cfg.input_token_price == 0.000001234567891
    assert dialog.store.get_secret(cfg.id) == 'private-key'
    assert dialog.key_edit.echoMode() == W.QLineEdit.EchoMode.Password
    fresh = AISettingsStore(dialog.store.path, vault=Vault())
    assert fresh.profiles[0].extra_headers == {'X-Private':'private-header'}


def test_validation_and_vault_failures_restore_working_profile_and_file(dialog):
    before = dialog.store.path.read_bytes()
    dialog.base_url_edit.setText('http://unsafe.test')
    assert not dialog.save_profile()
    assert dialog.store.path.read_bytes() == before
    dialog.base_url_edit.setText('https://example.test/v1')
    dialog.key_edit.setText('new-private-key')
    dialog.store.vault.fail = True
    assert not dialog.save_profile()
    assert dialog.store.path.read_bytes() == before
    assert dialog.store.get_secret(dialog.store.profiles[0].id) == 'private-key'
    assert 'secret diagnostic' not in dialog.status_label.text()


def test_url_change_requires_new_credentials_and_headers_not_reused(dialog):
    dialog.base_url_edit.setText('https://other.test/v1')
    assert not dialog.save_profile()
    dialog.key_edit.setText('other-host-key')
    dialog.headers_edit.setPlainText('{}')
    assert dialog.save_profile()
    assert dialog.store.profiles[0].extra_headers == {}
    assert dialog.store.get_secret(dialog.store.profiles[0].id) == 'other-host-key'


def test_roles_prices_budgets_and_portable_roundtrip_exclude_secrets(dialog, tmp_path):
    dialog.input_price_edit.setText('2.5')
    dialog.output_price_edit.setText('')
    dialog.max_calls_edit.setText('17')
    dialog.max_cost_edit.setText('3.2')
    dialog.role_combos['structure'].setCurrentIndex(1)
    assert dialog.save_profile()
    cfg = dialog.store.profiles[0]
    assert cfg.input_token_price == 0.0000025 and cfg.output_token_price is None
    assert dialog.store.budgets == {'max_calls':17, 'max_estimated_cost':3.2}
    assert dialog.store.role_defaults['structure'] == cfg.id
    path = tmp_path/'portable.json'
    assert dialog.export_config(path)
    text = path.read_text(encoding='utf-8')
    assert all(s not in text for s in ['private-key','private-header','protected:'])
    dialog.add_profile('Gemini')
    assert dialog.save_profile()
    assert len(dialog.store.profiles) == 2
    assert dialog.import_config(path)
    assert len(dialog.store.profiles) == 1
    assert dialog.store.get_secret(cfg.id) == ''


def test_add_presets_delete_and_explicit_clear_key(dialog):
    dialog.clear_key_check.setChecked(True)
    assert dialog.save_profile()
    assert dialog.store.get_secret(dialog.store.profiles[0].id) == ''
    dialog.add_profile('Claude')
    assert dialog.protocol_combo.currentText() == 'anthropic'
    dialog.model_edit.setText('custom-model')
    assert dialog.save_profile()
    assert len(dialog.store.profiles) == 2
    assert dialog.delete_profile()
    assert len(dialog.store.profiles) == 1
    assert dialog.load_profile(0)
    assert dialog.name_edit.text() == 'Original'


def test_probe_runs_actual_generate_off_gui_thread_and_reports_usage(dialog, app):
    main_thread = threading.get_ident()
    threads = []
    def endpoint(request):
        threads.append(threading.get_ident())
        assert json.loads(request.content)['messages']
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}],
                                         'usage':{'prompt_tokens':3,'completion_tokens':2}})
    dialog.client_factory = lambda store: AIClient(store, transport=httpx.MockTransport(endpoint))
    assert dialog.test_connection()
    deadline = time.monotonic()+4
    while dialog.testing and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.01)
    assert not dialog.testing
    assert threads and all(t != main_thread for t in threads)
    assert 'model' in dialog.status_label.text()
    assert '3' in dialog.status_label.text() and '2' in dialog.status_label.text()
    assert '未知' in dialog.status_label.text()
    assert len(dialog.store.usage_history) == 1


def test_cancelled_probe_never_reports_success_and_close_waits_safely(dialog, app):
    started = threading.Event()
    release = threading.Event()
    def endpoint(request):
        started.set()
        release.wait(2)
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}]})
    dialog.client_factory = lambda store: AIClient(store, transport=httpx.MockTransport(endpoint))
    assert dialog.test_connection()
    assert started.wait(1)
    dialog.reject()
    assert dialog.testing
    assert '等待' in dialog.status_label.text()
    release.set()
    deadline = time.monotonic()+3
    while dialog.testing and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.01)
    assert not dialog.testing
    assert dialog.result() == W.QDialog.DialogCode.Rejected
    assert all(row.get('status') != 'success' for row in dialog.store.usage_history)


def test_probe_does_not_claim_schema_success_for_number_in_boolean_field(dialog, app):
    def endpoint(request):
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop','message':{'content':'{"ok":1}'}}]})
    dialog.client_factory = lambda store: AIClient(store, transport=httpx.MockTransport(endpoint))
    assert dialog.test_connection()
    deadline = time.monotonic()+3
    while dialog.testing and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.01)
    assert not dialog.testing
    assert '未通过' in dialog.status_label.text()


def finish_probe(dialog, app):
    deadline = time.monotonic()+3
    while dialog.testing and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.01)
    assert not dialog.testing


def test_selecting_image_probe_requires_vision_and_only_sends_synthetic_image(dialog, app):
    requests = []
    def endpoint(request):
        body = json.loads(request.content)
        requests.append(body)
        assert body['messages'][0]['content'].lower().find('red') == -1
        parts = body['messages'][1]['content']
        assert parts[0] == {'type':'text','text':'{}'}
        assert len(parts) == 2 and parts[1]['type'] == 'image_url'
        image_url = parts[1]['image_url']['url']
        assert image_url.startswith('data:image/png;base64,')
        image = Image.open(io.BytesIO(base64.b64decode(image_url.split(',',1)[1])))
        assert image.size == (64,64) and image.getpixel((32,32)) == (255,0,0)
        assert image.getextrema() == ((255,255),(0,0),(0,0))
        assert 'private' not in request.content.decode()
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'{"color":"red"}'}}],
                                       'usage':{'prompt_tokens':7,'completion_tokens':4}})
    dialog.client_factory = lambda store: AIClient(store,transport=httpx.MockTransport(endpoint))
    dialog.probe_mode_combo.setCurrentIndex(dialog.probe_mode_combo.findData('image'))
    assert not dialog.test_button.isEnabled()
    assert not dialog.test_connection()
    assert not requests
    dialog.vision_check.setChecked(True)
    assert dialog.test_button.isEnabled()
    assert dialog.test_connection()
    finish_probe(dialog,app)
    assert len(requests) == 1
    assert '图片识别测试通过' in dialog.status_label.text()
    assert '7' in dialog.status_label.text() and '4' in dialog.status_label.text()
    assert '工具能力未验证' in dialog.status_label.text()


@pytest.mark.parametrize('reply',['{"color":"blue"}','{"color":"red","extra":1}','{"color":1}'])
def test_image_probe_rejects_wrong_color_or_malformed_schema(dialog, app, reply):
    dialog.vision_check.setChecked(True)
    dialog.probe_mode_combo.setCurrentIndex(dialog.probe_mode_combo.findData('image'))
    dialog.client_factory = lambda store: AIClient(store,transport=httpx.MockTransport(lambda request:
        httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':reply}}]})))
    assert dialog.test_connection()
    finish_probe(dialog,app)
    assert '未通过' in dialog.status_label.text()


@pytest.mark.parametrize('usage,counts',[
    ({'prompt_tokens':5,'completion_tokens':3},'输入5、输出3token'),
    ({},'输入未知、输出未知token'),
    ({'prompt_tokens':5},'输入5、输出未知token'),
])
def test_tool_probe_uses_actual_tool_wire_and_reports_only_tested_capability(dialog, app, usage, counts):
    requests = []
    def endpoint(request):
        body = json.loads(request.content)
        requests.append(body)
        assert body['tools'][0]['type'] == 'function'
        assert 'private' not in request.content.decode()
        name = body['tools'][0]['function']['name']
        return httpx.Response(200,json={'choices':[{'finish_reason':'tool_calls','message':{
            'tool_calls':[{'id':'probe-call','type':'function','function':{'name':name,'arguments':'{"ok":true}'}}]}}],
            'usage':usage})
    dialog.client_factory = lambda store: AIClient(store,transport=httpx.MockTransport(endpoint))
    dialog.probe_mode_combo.setCurrentIndex(dialog.probe_mode_combo.findData('tool'))
    assert dialog.test_connection()
    finish_probe(dialog,app)
    assert len(requests) == 1
    assert '工具调用测试通过' in dialog.status_label.text()
    assert counts in dialog.status_label.text()
    assert '图片能力未验证' in dialog.status_label.text()


@pytest.mark.parametrize('usage,expected_counts,expected_cost',[
    ({},'输入未知、输出未知token','估算费用未知'),
    ({'prompt_tokens':7},'输入7、输出未知token','估算费用未知'),
    ({'prompt_tokens':0,'completion_tokens':0},'输入0、输出0token','估算费用0'),
])
def test_probe_distinguishes_missing_usage_from_reported_zero(dialog, app, usage, expected_counts, expected_cost):
    dialog.input_price_edit.setText('1')
    dialog.output_price_edit.setText('2')
    dialog.client_factory = lambda store: AIClient(store,transport=httpx.MockTransport(lambda request:
        httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}], 'usage':usage})))
    assert dialog.test_connection()
    finish_probe(dialog,app)
    assert expected_counts in dialog.status_label.text()
    assert expected_cost in dialog.status_label.text()


def test_tool_probe_rejects_number_as_native_boolean_argument(dialog, app):
    def endpoint(request):
        name = json.loads(request.content)['tools'][0]['function']['name']
        return httpx.Response(200,json={'choices':[{'finish_reason':'tool_calls','message':{
            'tool_calls':[{'id':'probe-call','type':'function','function':{'name':name,'arguments':'{"ok":1}'}}]}}]})
    dialog.client_factory = lambda store: AIClient(store,transport=httpx.MockTransport(endpoint))
    dialog.probe_mode_combo.setCurrentIndex(dialog.probe_mode_combo.findData('tool'))
    assert dialog.test_connection()
    finish_probe(dialog,app)
    assert '未通过' in dialog.status_label.text()
