"""Portable reproduction packages containing full original numeric arrays."""
import csv,io,json,os,tempfile,zipfile
from pathlib import Path
from .contracts import FigureProject
from .assistant import validate_plot


def export_reproduction(project,path):
    project=FigureProject.model_validate(project.model_dump(mode='json'));validate_plot(project.spec,{a.id:a for a in project.assets})
    inner=io.BytesIO()
    with zipfile.ZipFile(inner,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('figure.json',project.model_dump_json())
    manifest={'format':'epitaxy-figure-reproduction-1','app_version':project.app_version,'plot_spec':project.spec.model_dump(mode='json'),'assets':[]}
    path=Path(path);fd,temp=tempfile.mkstemp(dir=path.parent,suffix='.tmp');os.close(fd)
    try:
        with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('figure.epifig.zip',inner.getvalue())
            for asset in project.assets:
                name='data/'+asset.id+'.csv';text=io.StringIO(newline='');writer=csv.writer(text);keys=[c.key for c in asset.columns]
                writer.writerow(keys);writer.writerows(zip(*(asset.values[k] for k in keys)));z.writestr(name,text.getvalue().encode('utf-8-sig'))
                manifest['assets'].append({'file':name,'hash':asset.content_hash,'name':asset.name,'source_kind':asset.source_kind,'columns':[c.model_dump(mode='json') for c in asset.columns],'conditions':asset.conditions.model_dump(mode='json'),'provenance':asset.provenance})
            z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False))
            z.writestr('使用说明.txt','用科学绘图工作台打开figure.epifig.zip；CSV为完整原始数组，空单元格表示缺失值。单位、来源和哈希见manifest.json。旧版本不保证支持新版样式。')
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)
