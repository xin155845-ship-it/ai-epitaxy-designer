from pathlib import Path
import os
import json
import zipfile
import hashlib
import uuid
root=Path.cwd();release=json.loads((root/'release.json').read_text(encoding='utf-8'));dest=root/'outputs'/release['source_filename']
(root/'work').mkdir(exist_ok=True)
excluded={'node_modules','__pycache__','.pytest_cache','test-results','runtime','.git','work','outputs','.venv'}
files=[root/name for name in ['release.json','README.md','desktop.py','start.cmd','start.ps1','run.py','requirements.lock.txt','pytest.ini','.gitignore']]
files.append(root/'LICENSE')
files.append(root/'outputs'/('v'+release['version']+'_安装说明.txt'))
for name in ['native_app','backend','frontend','assets','data/materials','data/structures','data/ai','examples','tests','docs','scripts','packaging']:
    for directory,dirs,names in os.walk(root/name):
        dirs[:]=[d for d in dirs if d not in excluded]
        for filename in names:
            if filename.startswith('.env') or filename.endswith('.pyc'):continue
            files.append(Path(directory)/filename)
with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED,compresslevel=8) as z:
    for f in sorted(set(files)):z.write(f,f.relative_to(root).as_posix())
with zipfile.ZipFile(dest) as z:
    assert z.testzip() is None
    members=set(z.namelist())
    required={'LICENSE','start.cmd','start.ps1','run.py','requirements.lock.txt','frontend/src/main.tsx','frontend/package-lock.json','backend/app/physics/core.py','data/materials/gaas_algaas_300k.json','docs/SOURCES.md','docs/ACCEPTANCE.md','examples/single.json','examples/generated/double-coupling.csv'}
    required.update({'release.json','desktop.py','native_app/window.py','packaging/release.iss','outputs/v'+release['version']+'_安装说明.txt'})
    required.update({'assets/app_icon.ico','assets/app_icon.png'})
    assert required<=members,required-members
    assert not any('/node_modules/' in p or '/runtime/' in p or p.endswith('.env') for p in members)
    check=root/'work'/('package-check-'+str(uuid.uuid4())[:8]);check.mkdir();z.extractall(check)
sha=hashlib.sha256(dest.read_bytes()).hexdigest()
(root/('outputs/v'+release['version']+'_源码SHA256.txt')).write_text(sha+'  '+dest.name+'\n',encoding='ascii')
(root/'work/package-check-path.txt').write_text(str(check),encoding='utf-8')
print(json.dumps({'archive':str(dest),'files':len(files),'bytes':dest.stat().st_size,'sha256':sha,'verified_extract':str(check)},ensure_ascii=False))
