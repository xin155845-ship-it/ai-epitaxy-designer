"""Reproducible UI latency samples; synthetic large curves are explicitly marked."""
import os,sys,time,json,platform,statistics,argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
parser=argparse.ArgumentParser();parser.add_argument('--output',default='work/ui-redesign-benchmark');parser.add_argument('--screenshots-only',action='store_true');args=parser.parse_args()
out=ROOT/args.output;out.mkdir(parents=True,exist_ok=True)
os.environ['EPITAXY_DATA_DIR']=str(out/'user-data');os.environ['MPLCONFIGDIR']=str(out/'mpl')
from native_app.window import create_app,MainWindow
from backend.app.ai.complete import fallback_generation
from backend.app.physics.exploration import run_exploration
app=create_app();w=MainWindow(recovery_prompt=False);w.show();app.processEvents()
report={'python':sys.version,'platform':platform.platform(),'cpu':platform.processor(),'device_pixel_ratio':w.devicePixelRatioF(),'window_logical_size':[w.size().width(),w.height()],'samples':{}}
def sample(name,fn,n=20):
    fn();values=[]
    for _ in range(n):
        t=time.perf_counter();fn();app.processEvents();values.append((time.perf_counter()-t)*1000)
    report['samples'][name]={'raw_ms':values,'median_ms':statistics.median(values),'p95_ms':sorted(values)[int(.95*(len(values)-1))]}
try:
    w.grab().save(str(out/'main.png'))
    w.ai_panel.show();app.processEvents();w.grab().save(str(out/'main-ai.png'));w.ai_panel.grab().save(str(out/'ai-panel.png'));w.ai_panel.hide()
    page=w.show_exploration(fallback_generation('InAs/GaSb25周期','QA benchmark').exploration);app.processEvents()
    if not args.screenshots_only:
        counter=[0]
        def edit():counter[0]+=1;page.layer_table.item(0,1).setText(str(5+(counter[0]%2)*.1))
        sample('50_layers_edit_preview',edit)
        w.project_tabs.setCurrentIndex(0);sample('ordinary_refresh',w.refresh)
        w.project_tabs.setCurrentWidget(page)
    page.result=run_exploration(page.read_value());figure=w.figure_dialog();app.processEvents();figure.grab().save(str(out/'figure.png'))
    w.grab().save(str(out/'generic.png'));figure.save_project(out/'actual-figure.epifig.zip')
    for fmt in ('svg','pdf','png'):figure.export_to(out/('actual-band.'+fmt))
    if not args.screenshots_only:
        import numpy as np
        from backend.app.figures.assets import make_asset
        from backend.app.figures.contracts import PlotSpec,PlotSeries,Column
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from backend.app.figures.render import render_figure
        x=np.linspace(0,100,200000);cols=[Column(key='x',unit='nm')]+[Column(key='y'+str(i),unit='eV') for i in range(8)]
        values={'x':x.tolist()}|{'y'+str(i):(np.sin(x/10+i)+i).tolist() for i in range(8)}
        a=make_asset(name='Synthetic performance fixture — not experimental data',source_kind='synthetic_test',columns=cols,values=values,conditions={})
        spec=PlotSpec(title='Synthetic performance fixture',series=[PlotSeries(data_id=a.id,x='x',y='y'+str(i)) for i in range(8)])
        def large():
            f=render_figure(spec,{a.id:a});canvas=FigureCanvasAgg(f);canvas.draw();f.clear()
        sample('200000_points_8_curves_full_render',large)
        report['synthetic_asset_hash']=a.content_hash
    report['success']=True
finally:
    w.force_close=True;w.close();app.processEvents()
    (out/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'success':report.get('success',False),'samples':{k:{a:b for a,b in v.items() if a!='raw_ms'} for k,v in report['samples'].items()},'dpi':report['device_pixel_ratio']},ensure_ascii=False))
