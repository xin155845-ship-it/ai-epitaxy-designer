# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
ROOT=Path(SPECPATH).parent
resources=[(str(ROOT/'release.json'),'.'),(str(ROOT/'assets'),'assets'),(str(ROOT/'data/materials'),'data/materials'),(str(ROOT/'data/structures'),'data/structures'),(str(ROOT/'data/ai'),'data/ai'),(str(ROOT/'docs/SOURCES.md'),'docs'),(str(ROOT/'docs/STRUCTURE_CATALOG_SOURCES.md'),'docs'),(str(ROOT/'examples'),'examples')]
a=Analysis([str(ROOT/'desktop.py')],pathex=[str(ROOT)],binaries=[],datas=resources,
           hiddenimports=['PySide6.QtSvg','matplotlib.backends.backend_qtagg','matplotlib.backends.backend_svg','matplotlib.backends.backend_pdf'],
           hookspath=[],hooksconfig={'matplotlib':{'backends':['QtAgg','Agg','svg','pdf']}},runtime_hooks=[],excludes=['pytest','IPython','pandas','fastapi','uvicorn','webbrowser','tkinter','PySide6.QtWebEngineCore','PySide6.QtWebEngineWidgets','PySide6.QtWebView','PySide6.QtQml','PySide6.QtQuick'],noarchive=False)
# Qt uses Windows ICU; do not bundle unrelated Poppler ICU found on the host PATH.
a.binaries=[entry for entry in a.binaries if Path(entry[0]).name.lower() not in {'icuuc.dll','icudt78.dll'}]
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='AI Epitaxy Designer',icon=str(ROOT/'assets/app_icon.ico'),debug=False,bootloader_ignore_signals=False,strip=False,upx=False,console=False,disable_windowed_traceback=False)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='AI Epitaxy Designer')
