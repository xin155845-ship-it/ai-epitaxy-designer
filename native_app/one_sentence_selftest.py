"""Exercise the end user's sentence-to-calculated-structure route in the installed GUI."""
import json
import math
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6 import QtCore, QtTest

from backend.app.ai.assistant import Assistant
from backend.app.ai.providers import AIClient
from backend.app.ai.settings import AISettingsStore, ProviderConfig
from native_app.window import MainWindow


def run_one_sentence_selftest(app, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    report = {'success': False, 'frozen': bool(getattr(sys, 'frozen', False)), 'cases': []}
    received = []

    class Unavailable(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            received.append(json.loads(body['messages'][-1]['content'][0]['text']))
            self.send_response(503)
            self.send_header('Content-Length', '0')
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Unavailable)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    window = MainWindow(recovery_prompt=False)
    window.show()
    window.resize(1480, 920)
    app.processEvents()
    panel = window.ai_panel
    default = window.doc.project.model_dump(mode='json')

    def wait(predicate, message, seconds=65):
        deadline = time.monotonic() + seconds
        while not predicate() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.005)
        assert predicate(), message + ' / ' + panel.output.toPlainText()[-400:]

    def enter_and_solve(prompt, name, *, dfb):
        previous_page = window.project_tabs.currentWidget()
        page_count = window.project_tabs.count()
        prior_calls = len(received)
        toolbar_button = window.tools.widgetForAction(window.sentence_action)
        assert toolbar_button is not None and toolbar_button.isEnabled()
        QtTest.QTest.mouseClick(toolbar_button, QtCore.Qt.MouseButton.LeftButton)
        wait(lambda: panel.sentence_dialog and panel.sentence_dialog.isVisible(), '未显示一句话输入窗口', 5)
        entry = panel.sentence_dialog
        entry.prompt.setPlainText(prompt)
        assert len(received) == prior_calls and not panel.work
        assert window.project_tabs.currentWidget() is previous_page
        assert entry.generate_button.isEnabled()
        QtTest.QTest.mouseClick(entry.generate_button, QtCore.Qt.MouseButton.LeftButton)
        app.processEvents()
        assert window.project_tabs.count() > page_count or panel.work is not None, entry.status.text()
        wait(lambda: window.project_tabs.count() == page_count + 1 and window.active_exploration(),
             '一次提交后没有在主窗口打开候选')
        page = window.active_exploration()
        wait(lambda: page.work is None, '等待当前层表的实际能带结果超时')
        assert page.result is not None, page.status.text()
        assert panel.work is None and window.project_tabs.currentWidget() is page
        assert page.adopted and prompt in page.generation_details and '本地' in page.generation_details
        value = page.read_value()
        result = page.result
        assert value.assumptions and result['input_snapshot'] == value.model_dump(mode='json')
        assert page.layer_table.rowCount() == len(value.layers)
        assert len(result['ec_ev']) == len(result['ev_ev']) == len(result['z_nm']) > 2
        assert all(math.isfinite(v) for key in ('ec_ev', 'ev_ev') for v in result[key])
        assert window.doc.project.model_dump(mode='json') == default
        materials = [layer.material for layer in value.layers]
        case = {'name': name, 'prompt': prompt, 'layers': len(materials), 'materials': list(dict.fromkeys(materials)),
                'grid_points': len(result['z_nm']), 'input_hash': result['input_hash'],
                'assumptions': len(value.assumptions), 'automatic_calculation': True, 'original_preserved': True}
        if dfb:
            assert '1310' in (value.name + ' '.join(value.assumptions)) and 'DFB' in value.name.upper()
            assert 'InP' in materials
            wells = [layer for layer in value.layers if '阱' in layer.notes and layer.material != 'InP']
            cladding = [layer for layer in value.layers if '包层' in layer.notes]
            grating = [layer for layer in value.layers if '光栅' in layer.notes]
            assert len(wells) >= 2 and len(cladding) >= 2 and grating
            assert any('目标' in assumption and ('1310' in assumption or '波长' in assumption)
                       for assumption in value.assumptions)
            case.update(well_layers=len(wells), cladding_layers=len(cladding), grating_layers=len(grating))
        else:
            assert materials == ['InAs', 'GaSb'] * 10
        assert window.grab().save(str(folder / (name + '.png')))
        report['cases'].append(case)
        return page

    try:
        with TemporaryDirectory(dir=folder) as settings_dir:
            store = AISettingsStore(Path(settings_dir) / 'settings.json')
            panel.settings = store
            panel.client = AIClient(store)
            panel.assistant = Assistant(panel.client)
            panel.reload_profiles()
            first = enter_and_solve('搭建10个周期的InAs/GaSb超晶格', 'superlattice-offline', dfb=False)
            first_hash = first.result['input_hash']
            dfb_prompt = '生成1310nm **DFB** 外延结构'
            second = enter_and_solve(dfb_prompt, 'dfb-offline', dfb=True)
            second_hash = second.result['input_hash']
            assert not received and store.attempt_totals['calls'] == 0
            store.profiles = [ProviderConfig(name='本机模拟服务中断', model='fixture', auth_kind='none',
                                             base_url=f'http://127.0.0.1:{server.server_port}/v1', max_retries=0)]
            panel.reload_profiles()
            enter_and_solve(dfb_prompt, 'dfb-http503', dfb=True)
            assert first.result['input_hash'] == first_hash and second.result['input_hash'] == second_hash
            assert len(received) == 1 and received[0]['request'] == dfb_prompt and store.attempt_totals['calls'] == 1
            assert not received[0].get('current_project') and not received[0].get('sources') and not received[0].get('memory')
            report.update(success=True, cloud_requests=0, loopback_requests=len(received), provider_status=503)
        return report
    finally:
        panel.cancel()
        panel.pool.waitForDone(65000)
        window.force_close = True
        window.close()
        app.processEvents()
        server.shutdown()
        server.server_close()
        thread.join(3)
        (folder / 'one-sentence-selftest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                                          encoding='utf-8')
