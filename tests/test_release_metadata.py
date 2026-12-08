from pathlib import Path
import json

def test_release_metadata_is_shared_by_runtime_and_packaging():
    from backend.app.release import INFO,VERSION
    expected=json.loads(Path('release.json').read_text(encoding='utf-8'))
    assert VERSION==INFO['version']==expected['version']
    assert f'v{VERSION}' in INFO['installer_filename'] and f'v{VERSION}' in INFO['source_filename']
    spec=Path('packaging/desktop.spec').read_text(encoding='utf-8')
    assert 'release.json' in spec
    iss=Path('packaging/installer.iss').read_text(encoding='utf-8-sig')
    assert '#include "release.iss"' in iss
