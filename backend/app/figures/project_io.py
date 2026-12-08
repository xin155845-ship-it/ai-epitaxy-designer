import json
import os
from pathlib import Path
import tempfile
import zipfile
from .contracts import FigureProject


def save_figure_project(project,path):
    from .assistant import validate_plot
    project=FigureProject.model_validate(project.model_dump(mode='json'));validate_plot(project.spec,{a.id:a for a in project.assets})
    path=Path(path)
    if not path.name.endswith('.epifig.zip'):raise ValueError('图表工程扩展名必须是.epifig.zip')
    body=project.model_dump_json().encode('utf-8')
    if len(body)>32_000_000:raise ValueError('Figure project size limit exceeded')
    fd,name=tempfile.mkstemp(dir=path.parent,suffix='.tmp');os.close(fd)
    try:
        with zipfile.ZipFile(name,'w',compression=zipfile.ZIP_DEFLATED) as archive:archive.writestr('figure.json',body)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def load_figure_project(path):
    from .assistant import validate_plot
    path=Path(path)
    if not path.name.endswith('.epifig.zip') or path.stat().st_size>32_000_000:raise ValueError('请选择有效图表工程')
    try:
        with zipfile.ZipFile(path) as archive:
            entries=archive.infolist()
            if len(entries)!=1 or entries[0].filename!='figure.json' or entries[0].file_size>32_000_000:raise ValueError('Invalid figure archive members')
            raw=json.loads(archive.read('figure.json'))
            if isinstance(raw,dict) and isinstance(raw.get('spec'),dict):
                spec=raw['spec'];version=spec.get('schema_version',1)
                if version==1:
                    spec['schema_version']=2
                    # v1 rendered a 9×6 inch canvas; preserve that physical size.
                    spec.setdefault('width_mm',228.6);spec.setdefault('height_mm',152.4)
                elif version=='2':spec['schema_version']=2
            project=FigureProject.model_validate(raw)
        validate_plot(project.spec,{a.id:a for a in project.assets});return project
    except (zipfile.BadZipFile,KeyError,RuntimeError):raise ValueError('图表工程文件无效') from None
