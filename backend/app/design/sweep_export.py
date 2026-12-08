"""Exact sweep collections and headless rendering; no interpolation of failed frames."""
import csv
import io
import json
import math
import os
from pathlib import Path
import tempfile
import zipfile
from copy import deepcopy
from .band_sweep import MAX_SWEEP_BYTES,PARAMETER_CATALOG,SweepOptions
from .search import Cancelled
from backend.app.fingerprints import digest,physics_key
from backend.app.schemas import Project
from backend.app.physics.exploration import ExplorationInput
from backend.app.band_data import band_curve


def validate_sweep(bundle):
    if not isinstance(bundle,dict) or bundle.get('format')!='epitaxy-band-sweep-1':raise ValueError('不是能带扫描集合')
    kind=bundle.get('kind');model={'project':Project,'exploration':ExplorationInput}.get(kind)
    if not model:raise ValueError('未知扫描模型')
    source=model.model_validate(bundle['input_snapshot'])
    if bundle.get('source_hash')!=digest(source.model_dump(mode='json')):raise ValueError('扫描源快照校验失败')
    options=SweepOptions.model_validate(bundle['options']);frames=bundle.get('frames')
    if not isinstance(frames,list) or len(frames)>options.points:raise ValueError('扫描帧数无效')
    import numpy as np
    from .band_sweep import _prepare_point
    schedule=(np.geomspace if options.spacing=='log' else np.linspace)(options.start,options.stop,options.points)
    for i,frame in enumerate(frames):
        if frame.get('index')!=i or not math.isfinite(frame['value']):raise ValueError('扫描帧序号或参数无效')
        if not math.isclose(frame['value'],schedule[i],rel_tol=1e-12,abs_tol=1e-14):raise ValueError('扫描帧标签与参数序列不一致')
        if frame.get('status') not in ('failed','invalid','succeeded'):raise ValueError('未知扫描帧状态')
        result=frame.get('result')
        if result is None:
            if frame['status']=='succeeded':raise ValueError('成功帧缺少计算结果')
            continue
        point=model.model_validate(frame['input_snapshot']);expected=physics_key(point) if kind=='project' else digest(point.model_dump(mode='json'))
        planned=model.model_validate(_prepare_point(kind,source.model_dump(mode='json'),options,frame['value']))
        if point.model_dump(mode='json')!=planned.model_dump(mode='json'):raise ValueError('扫描帧输入与扫描设置不一致')
        if expected!=frame.get('input_hash') or expected!=result.get('input_hash'):raise ValueError('扫描帧输入与结果不一致')
        z=result.get('z_nm',[])
        if not 2<=len(z)<=12001:raise ValueError('扫描帧网格无效')
        for key in ('z_nm','ec_ev','ev_ev'):
            values=result.get(key,[])
            if len(values)!=len(z) or not all(isinstance(x,(int,float)) and math.isfinite(x) for x in values):raise ValueError('扫描曲线数据无效')
        if any(a>=b for a,b in zip(z,z[1:])):raise ValueError('扫描坐标必须递增')
    return bundle


def load_sweep(path):
    path=Path(path)
    if path.stat().st_size>MAX_SWEEP_BYTES:raise ValueError('扫描集合超过读取上限')
    try:
        if path.suffix.lower()=='.zip':
            with zipfile.ZipFile(path) as z:
                info=z.getinfo('sweep.json')
                if info.file_size>MAX_SWEEP_BYTES:raise ValueError('扫描数据超过读取上限')
                raw=z.read(info)
        else:raw=path.read_bytes()
        return validate_sweep(json.loads(raw))
    except (zipfile.BadZipFile,KeyError,TypeError,AttributeError,RuntimeError) as error:
        raise ValueError('扫描图集格式或数据不完整') from error


def plot_limits(frames):
    results=[f['result'] for f in frames if f.get('result')]
    if not results:return None
    xmin=min(r['z_nm'][0] for r in results);xmax=max((r.get('interfaces_nm') or r['z_nm'])[-1] for r in results)
    ymin=min(min(r[k]) for r in results for k in ('ec_ev','ev_ev'));ymax=max(max(r[k]) for r in results for k in ('ec_ev','ev_ev'))
    pad=max(.02,(ymax-ymin)*.06)
    return (min(0,xmin),xmax,ymin-pad,ymax+pad)


def frame_metrics(frame):
    r=frame.get('result') or {};e=r.get('electron_levels_ev') or [s['energy_ev'] for s in r.get('electrons',[])]
    t=r.get('transition') or {}
    return (e[0] if e else None,t.get('energy_ev'),t.get('vacuum_wavelength_nm') or t.get('wavelength_nm'))


def export_sweep(bundle,path,*,animated=True,fps=3,cancel=None,progress=None):
    """Run in a dedicated process from the desktop; atomic ZIP with full arrays."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from PIL import Image
    import matplotlib as mpl
    validate_sweep(bundle)
    if not 1<=fps<=12:raise ValueError('播放速度须在1～12帧/秒')
    path=Path(path)
    if path.suffix.lower()!='.zip':raise ValueError('扫描图集请选择ZIP文件')
    fd,tmp=tempfile.mkstemp(dir=path.parent,suffix='.tmp');os.close(fd)
    frames=bundle['frames'];limits=plot_limits(frames);meta=PARAMETER_CATALOG[bundle['options']['parameter']];gif=[]
    def checkpoint():
        if cancel and cancel():raise Cancelled()
    def csv_text(rows):
        buffer=io.StringIO();csv.writer(buffer).writerows(rows);return '\ufeff'+buffer.getvalue()
    try:
        checkpoint()
        with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as z:
            body=json.dumps(bundle,ensure_ascii=False,allow_nan=False).encode('utf-8')
            if len(body)>MAX_SWEEP_BYTES:raise ValueError('扫描完整数据超过128MiB上限')
            z.writestr('sweep.json',body)
            z.writestr('README.txt','各帧为独立数值计算；失败点不补造曲线。横纵轴范围统一，未平滑能带。扫描参数、输入、完整结果及模型限制见sweep.json。GIF仅用于可视化，精确数组见data/*.csv。PNG为960×600像素，画幅203.2×127mm，120DPI。')
            summary=[['frame','parameter','value','unit','status','electron_eV','transition_eV','wavelength_nm','error']]
            for frame in frames:
                checkpoint();index=frame['index'];result=frame.get('result');e,t,w=frame_metrics(frame)
                summary.append([index+1,meta['label'],frame['value'],meta['unit'],frame['status'],e,t,w,frame.get('error') or ''])
                from backend.app.figures.publication import PALETTE,font_families,style_axes
                with mpl.rc_context({'font.family':font_families(),'font.size':9,'axes.unicode_minus':False}):
                    fig=Figure(figsize=(8,5),dpi=120,layout='constrained');canvas=FigureCanvasAgg(fig);ax=fig.add_subplot(111)
                    fig.suptitle(f"{index+1}/{len(frames)}  {meta['label']} = {frame['value']:.6g}{meta['unit']}",fontsize=10)
                    if result:
                        for key,label,color in [('ec_ev','Ec',PALETTE['black']),('ev_ev','Ev',PALETTE['red'])]:ax.plot(*band_curve(result,key),label=label,color=color,lw=1.3)
                        phi=result.get('phi_v') or (result.get('electrostatics') or {}).get('potential_v') or [None]*len(result['z_nm'])
                        z.writestr(f'data/frame-{index+1:04d}.csv',csv_text([['z_nm','Ec_eV','Ev_eV','phi_V'],*zip(result['z_nm'],result['ec_ev'],result['ev_ev'],phi)]))
                        ax.legend(loc='best',frameon=False)
                    else:ax.text(.5,.5,'此参数点未生成有效曲线\n'+str(frame.get('error') or '')[:110],ha='center',va='center',wrap=True,transform=ax.transAxes)
                    if limits:ax.set(xlim=limits[:2],ylim=limits[2:])
                    ax.set(xlabel='生长方向 z（nm）',ylabel='能量 E（eV）');style_axes(ax)
                    fig.supxlabel('诊断帧：未收敛，不作为性能预测' if frame['status']=='invalid' else ('通用候选材料 · 固定电荷一维近似，未校准' if bundle['kind']=='exploration' else '本机数值计算 · 适用范围及假设见原始结果'),fontsize=8)
                    data=io.BytesIO();canvas.print_png(data);png=data.getvalue();z.writestr(f'images/frame-{index+1:04d}.png',png)
                    if animated:
                        with Image.open(io.BytesIO(png)) as img:gif.append(img.convert('RGB').quantize(colors=128))
                    fig.clear()
                if progress:progress(index+1,len(frames))
            z.writestr('summary.csv',csv_text(summary));checkpoint()
            if gif:
                stream=io.BytesIO();gif[0].save(stream,format='GIF',save_all=True,append_images=gif[1:],duration=round(1000/fps),loop=0,optimize=False,disposal=2);z.writestr('animation.gif',stream.getvalue())
        checkpoint();os.replace(tmp,path)
        return {'frames':len(frames),'path':str(path),'animated':bool(gif)}
    finally:
        for frame in gif:frame.close()
        if os.path.exists(tmp):os.unlink(tmp)


def cli(source,destination):
    """No Qt initialization in export child; exact source JSON is the only input."""
    try:export_sweep(load_sweep(source),destination);return 0
    except Exception as error:
        Path(str(destination)+'.error.txt').write_text(str(error)[:1500],encoding='utf-8');return 1
