"""Reproducible cold/warm benchmark versus the protected v0.2.0 snapshot."""
import argparse,json,os,platform,statistics,subprocess,sys,time,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def worker(source,output):
    sys.path.insert(0,str(source))
    import numpy as np
    from backend.app.design.search import template
    from backend.app.physics.core import simulate
    try:
        from backend.app.cache import physics_cache
    except ImportError:physics_cache=None
    def project(width=8,inner=3,al=.3,count=1,index=0):
        p=template(count,width=width,barrier=inner,al=al);p.config.refine_check=False;p.id='benchmark-'+str(index)
        for i,l in enumerate(p.structure.layers):l.id=f'layer-{index}-{i}'
        return p
    cases={'single':[project()], 'double':[project(count=2,index=1)],'27_structures':[project(float(w),float(b),float(a),2,100+i) for i,(w,b,a) in enumerate((w,b,a) for w in [6,8,10] for b in [1,3,6] for a in [.2,.25,.3])],'50_scan':[project(float(w),index=200+i) for i,w in enumerate(np.linspace(4,16,50))]}
    reports={}
    for name,projects in cases.items():
        def run():
            for p in projects:simulate(p)
        run();cold=[]
        for _ in range(5):
            if physics_cache:physics_cache.clear()
            started=time.perf_counter();run();cold.append(time.perf_counter()-started)
        warm=[]
        for _ in range(5):
            started=time.perf_counter();run();warm.append(time.perf_counter()-started)
        reports[name]={'cold_median_seconds':statistics.median(cold),'warm_median_seconds':statistics.median(warm),'runs':5,'structures':len(projects),'cache_bytes':physics_cache.bytes_used if physics_cache else 0,'cache_hits':physics_cache.hits if physics_cache else 0}
    # A repeated full diagnostic solve is separately reported, not mixed with unique scans.
    p=project(index=900);p.config.refine_check=True
    if physics_cache:physics_cache.clear()
    t=time.perf_counter();simulate(p);cold=time.perf_counter()-t;times=[]
    for _ in range(5):
        t=time.perf_counter();simulate(p);times.append(time.perf_counter()-t)
    reports['repeated_full_check']={'cold_seconds':cold,'warm_median_seconds':statistics.median(times)}
    output.write_text(json.dumps({'source':str(source),'cases':reports,'python':sys.version,'platform':platform.platform(),'memory':process_memory()},indent=2),encoding='utf-8')

def process_memory():
    if sys.platform!='win32':return {'peak_working_set_bytes':None,'reason':'Windows memory counters unavailable'}
    import ctypes
    class Counters(ctypes.Structure):
        _fields_=[('cb',ctypes.c_ulong),('faults',ctypes.c_ulong)]+[(x,ctypes.c_size_t) for x in ['peak_working','working','quota_peak_paged','quota_paged','quota_peak_nonpaged','quota_nonpaged','pagefile','peak_pagefile']]
    value=Counters();value.cb=ctypes.sizeof(value)
    api=ctypes.WinDLL('psapi').GetProcessMemoryInfo;api.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_ulong]
    if not api(ctypes.c_void_p(-1),ctypes.byref(value),value.cb):raise OSError('GetProcessMemoryInfo failed')
    return {'peak_working_set_bytes':value.peak_working,'peak_pagefile_bytes':value.peak_pagefile,'scope':'whole worker process including libraries and all cases'}

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--worker',type=Path);args=p.parse_args();args.output.parent.mkdir(parents=True,exist_ok=True)
    if args.worker:worker(args.worker,args.output);return
    baseline=ROOT/'work/optimization/performance-baseline'
    baseline.mkdir(exist_ok=True)
    with zipfile.ZipFile(ROOT/'work/optimization/baseline-v020.zip') as z:z.extractall(baseline)
    values={}
    for name,source in [('baseline',baseline),('current',ROOT)]:
        dest=args.output.with_name(args.output.stem+'-'+name+'.json')
        subprocess.run([sys.executable,'-m','scripts.benchmark_performance','--worker',str(source),'--output',str(dest)],cwd=ROOT,check=True)
        values[name]=json.loads(dest.read_text(encoding='utf-8'))
    ratios={k:values['current']['cases'][k]['cold_median_seconds']/values['baseline']['cases'][k]['cold_median_seconds'] for k in ['single','double','27_structures','50_scan']}
    report={**values,'cold_ratios':ratios,'within_20_percent':all(v<=1.2 for v in ratios.values()),'notes':'Cold unique structures and warm reuse are reported separately. Additional numerical diagnostics and grid metadata carry measured costs.'}
    args.output.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps({'cold_ratios':ratios,'within_20_percent':report['within_20_percent']}))
if __name__=='__main__':main()
