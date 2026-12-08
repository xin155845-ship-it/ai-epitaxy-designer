from pathlib import Path
import json,struct


def test_v040_release_and_multisize_icon_are_packaged():
    root=Path(__file__).resolve().parents[1]
    info=json.loads((root/'release.json').read_text())
    from backend.app.schemas import Project
    assert tuple(map(int,info['version'].split('.'))) >= (0,4,0)
    assert info['schema_version']==Project().schema_version
    data=(root/'assets/app_icon.ico').read_bytes()
    assert struct.unpack('<HH',data[:4])==(0,1)
    count=struct.unpack('<H',data[4:6])[0]
    sizes={data[6+i*16] or 256 for i in range(count)}
    assert {16,24,32,48,64,128,256}<=sizes
    spec=(root/'packaging/desktop.spec').read_text()
    assert "ROOT/'assets'" in spec and "icon=str(ROOT/'assets/app_icon.ico')" in spec
    installer=(root/'packaging/installer.iss').read_text(encoding='utf-8-sig')
    assert 'SetupIconFile=..\\assets\\app_icon.ico' in installer
