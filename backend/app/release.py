import json
from backend.app.runtime import resource_root
INFO=json.loads((resource_root()/'release.json').read_text(encoding='utf-8'))
VERSION=INFO['version']
