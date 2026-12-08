"""Keep one QApplication alive through pytest and normal interpreter shutdown.

Qt/graphics libraries still hold native resources during reporting and atexit.
Use a strong application reference, as pytest-qt's session qapp fixture does;
do not force QApplication.shutdown() or native deletion before library cleanup.
The exact pytest result is returned, including failures, errors and skips.
"""
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

if __name__=='__main__':
    (ROOT/'work').mkdir(parents=True,exist_ok=True)
    from native_app.window import create_app
    gui_app=create_app()
    import pytest
    result=pytest.main(sys.argv[1:])
    raise SystemExit(int(result))
