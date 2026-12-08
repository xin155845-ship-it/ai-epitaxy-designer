"""Preserve native application lifetime and pytest's actual failure status."""
import subprocess
import sys
from pathlib import Path


def test_runner_keeps_application_alive_through_terminal_summary(tmp_path):
    marker=tmp_path/'phase.txt'
    (tmp_path/'conftest.py').write_text('''from PySide6.QtWidgets import QApplication
def pytest_terminal_summary(terminalreporter,exitstatus,config):
    from pathlib import Path
    Path('''+repr(str(marker))+''').write_text('alive' if QApplication.instance() is not None else 'shutdown')
''',encoding='utf-8')
    test=tmp_path/'test_small.py';test.write_text('def test_ok(): assert True\n',encoding='utf-8')
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run([sys.executable,str(root/'scripts/run_tests.py'),str(test),'-q'],cwd=root,capture_output=True,timeout=30)
    assert marker.read_text()=='alive'
    assert result.returncode==0,result.stdout.decode(errors='replace')+result.stderr.decode(errors='replace')


def test_runner_preserves_pytest_failure_exit_status(tmp_path):
    test=tmp_path/'test_failure.py';test.write_text('def test_failed(): assert False\n',encoding='utf-8')
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run([sys.executable,str(root/'scripts/run_tests.py'),str(test),'-q'],cwd=root,capture_output=True,timeout=30)
    assert result.returncode==1
    assert b'1 failed' in result.stdout


