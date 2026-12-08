from __future__ import annotations
import os
import re
import threading
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Literal
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import Field
from backend.app.schemas import Schema, Project, ParameterScan, SearchOptions, uid
from backend.app.physics.core import simulate, input_hash, material, MATERIAL_VERSION
from backend.app.design.search import search, scan, template, Cancelled
from backend.app.storage import store
from backend.app.exports import export_bundle
from backend.app.ai.vision import interpret, VisionError

app=FastAPI(title='AI Epitaxy Designer',version='0.1.0',docs_url='/api/docs',openapi_url='/api/openapi.json')
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost','testserver'])
ALLOWED={'http://127.0.0.1:8765','http://localhost:8765','http://127.0.0.1:5173','http://localhost:5173'}
class LocalBoundary:
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http': return await self.app(scope,receive,send)
        h=dict(scope['headers']); method=scope['method']; origin=h.get(b'origin',b'').decode()
        error=None; status=403
        if origin and origin not in ALLOWED: error='拒绝外部来源；请从本地启动地址访问'
        elif h.get(b'sec-fetch-site')==b'cross-site': error='拒绝跨站访问'
        elif method in ('POST','PUT','PATCH') and (h.get(b'content-length',b'0')!=b'0' or b'transfer-encoding' in h) and not h.get(b'content-type',b'').startswith(b'application/json'): error='仅接受application/json'; status=415
        if error: return await JSONResponse({'detail':error},status)(scope,receive,send)
        size=0
        async def bounded_receive():
            nonlocal size
            msg=await receive()
            size+=len(msg.get('body',b''))
            if size>14_000_000: raise HTTPException(413,'请求过大，请缩小图片或项目')
            return msg
        await self.app(scope,bounded_receive,send)
app.add_middleware(LocalBoundary)

class JobRequest(Schema):
    kind: Literal['simulate','search','scan']
    project: Project
    scan: ParameterScan | None=None
    search: SearchOptions=Field(default_factory=SearchOptions)
class VisionRequest(Schema):
    image_data: str=Field(max_length=11_000_000)
    input_type: Literal['band','layers','unknown']='unknown'
    consent: bool=False
class CommandRequest(Schema):
    text: str=Field(max_length=200)
    project: Project
    layer_id: str

executor=ThreadPoolExecutor(max_workers=2,thread_name_prefix='epitaxy')
lock=threading.RLock(); jobs={}; events={}

def run_job(jid,req):
    deadline=time.perf_counter()+req.project.config.timeout_seconds
    def stop_requested():
        if events[jid].is_set(): return True
        if time.perf_counter()>deadline: raise ValueError('任务超过配置的时间上限，请减少采样点、缩小计算域或增加超时上限')
        return False
    with lock:
        if events[jid].is_set(): return
        jobs[jid]['status']='running'
    def progress(done,total):
        with lock: jobs[jid].update(completed=done,total=total)
    try:
        p=req.project
        if req.kind=='simulate': result=simulate(p); progress(1,1)
        elif req.kind=='search': result=search(p,req.search,progress,stop_requested)
        else:
            if req.scan is None: raise ValueError('缺少扫描参数')
            result=scan(p,req.scan,progress,stop_requested)
        if stop_requested(): raise Cancelled()
        with lock:
            if events[jid].is_set(): jobs[jid]['status']='cancelled'
            else: jobs[jid].update(status='succeeded',result=result)
            store.save_result(jid,jobs[jid])
    except Cancelled:
        with lock: jobs[jid]['status']='cancelled'; store.save_result(jid,jobs[jid])
    except Exception as ex:
        # Never expose HTTP credential exceptions, raw upstream bodies, or stack traces.
        msg=str(ex) if isinstance(ex,ValueError) else '计算失败：内部数值或存储异常，请检查输入并重试'
        with lock:
            if not events[jid].is_set(): jobs[jid].update(status='failed',error=msg)
            store.save_result(jid,jobs[jid])

@app.get('/api/capabilities')
def capabilities():
    return {'app_id':'ai-epitaxy-designer','version':'0.1.0','vision_available':bool(os.environ.get('OPENAI_API_KEY')),'vision_provider':'OpenAI',
            'vision_model':os.environ.get('OPENAI_VISION_MODEL','gpt-4.1-mini'),
            'systems':[{'name':'GaAs / AlGaAs','status':'电子数值基准已验证；材料未实验校准'},{'name':'重空穴标量近似','status':'实验性'},{'name':'InP / InGaAs / InAlAs','status':'仅结构编辑'},{'name':'GaN / AlGaN','status':'仅结构编辑'},{'name':'自洽 / 极化 / 偏压','status':'未支持'}]}
@app.get('/api/materials')
def materials():
    return {'version':MATERIAL_VERSION,'source_id':'NSM-AlGaAs','source_urls':['https://www.ioffe.ru/SVA/NSM/Semicond/AlGaAs/bandstr.html','https://www.ioffe.ru/SVA/NSM/Semicond/AlGaAs/basic.html'],
            'temperature_k':300,'al_range':[0,.35],'formulas':{'gap_ev':'1.424 + 1.247*x','ec_ev':'1.424 + 0.79*x','ev_ev':'ec_ev-gap_ev','electron_mass_m0':'0.063 + 0.083*x','hh_mass_m0':'0.51 + 0.25*x（实验性标量近似）','lattice_angstrom':'5.6533 + 0.0078*x'},
            'rounding_note':'NSM ΔEv=-0.46x与带隙斜率/ΔEc之间存在0.003x eV舍入差。本实现采用ΔEv=-0.457x严格保持Ec-Ev=Eg。',
            'examples':[{**material(x),'al_fraction':x} for x in (0,.2,.3,.35)]}
@app.get('/api/examples')
def examples(): return [{'id':'single','name':'单量子阱','description':'8nm GaAs阱 / Al₀.₃Ga₀.₇As势垒'},{'id':'double','name':'对称双量子阱','description':'8nm双阱 / 3nm耦合势垒'},{'id':'target','name':'目标矩形阱','description':'有限材料与参数范围内的反向搜索'}]
@app.get('/api/examples/{eid}')
def example(eid:str):
    if eid not in ('single','double','target'): raise HTTPException(404,'示例不存在')
    p=template(2 if eid=='double' else 1)
    if eid=='target': p.name='目标矩形阱反向设计'; p.target.barrier_ev=.22; p.target.width_nm=10
    return p
@app.get('/api/projects')
def projects(): return store.list_projects()
@app.post('/api/projects')
def save_project(p:Project): return store.save(p)
@app.get('/api/projects/{pid}')
def load_project(pid:str):
    try: return store.load(pid)
    except KeyError: raise HTTPException(404,'项目不存在')
@app.get('/api/projects/{pid}/versions')
def versions(pid:str): return store.versions(pid)
@app.get('/api/projects/{pid}/versions/{version}')
def load_version(pid:str,version:int):
    try: return store.load(pid,version)
    except KeyError: raise HTTPException(404,'版本不存在')
@app.post('/api/jobs')
def submit(req:JobRequest):
    p=Project.model_validate(req.project.model_dump())
    with lock:
        if sum(j['status'] in ('queued','running') for j in jobs.values())>=16: raise HTTPException(429,'任务队列已满，请取消或等待现有任务')
        if len(jobs)>100:
            for old in list(jobs):
                if jobs[old]['status'] not in ('queued','running'): jobs.pop(old); events.pop(old)
                if len(jobs)<=80: break
        jid=uid(); events[jid]=threading.Event()
        total=1 if req.kind=='simulate' else req.search.samples**3 if req.kind=='search' else req.scan.points if req.scan else 0
        jobs[jid]={'id':jid,'kind':req.kind,'status':'queued','completed':0,'total':total,'input_hash':input_hash(p),'project_revision':p.revision,'result':None,'error':None}
        executor.submit(run_job,jid,req.model_copy(deep=True))
        return {k:v for k,v in jobs[jid].items() if k!='result'}
@app.get('/api/jobs/{jid}')
def get_job(jid:str):
    with lock:
        if jid in jobs: return dict(jobs[jid])
    r=store.load_result(jid)
    if r is None: raise HTTPException(404,'任务不存在，可能服务重启前尚未完成；请重新提交')
    return r
@app.post('/api/jobs/{jid}/cancel')
def cancel(jid:str):
    with lock:
        if jid not in jobs: raise HTTPException(404,'任务不存在')
        if jobs[jid]['status'] in ('queued','running'):
            events[jid].set(); jobs[jid]['status']='cancelled'; store.save_result(jid,jobs[jid])
        return {'status':jobs[jid]['status']}
@app.get('/api/jobs/{jid}/export')
def export(jid:str):
    j=get_job(jid)
    if j['status']!='succeeded': raise HTTPException(409,'计算未成功，不能导出正式结果')
    if j['kind']=='simulate': return Response(export_bundle(j['result']),media_type='application/zip',headers={'Content-Disposition':'attachment; filename=epitaxy-design.zip'})
    return Response(__import__('json').dumps(j['result'],ensure_ascii=False),media_type='application/json',headers={'Content-Disposition':'attachment; filename=design-study.json'})
@app.post('/api/vision')
def vision(req:VisionRequest):
    try: return interpret(req.image_data,req.input_type,req.consent)
    except PermissionError as ex: raise HTTPException(403,str(ex))
    except VisionError as ex: raise HTTPException(503,str(ex))
@app.post('/api/commands/preview')
def command(req:CommandRequest):
    match=re.fullmatch(r'把?阱宽(增加|减少)\s*(\d+(?:\.\d+)?)\s*(?:nm|纳米)[。.]?',req.text.strip())
    if not match: raise HTTPException(422,'本地助手支持“把阱宽增加1nm”或“阱宽减少1nm”。复杂意图请使用层序、搜索和扫描面板。')
    layer=next((l for l in req.project.structure.layers if l.id==req.layer_id),None)
    if layer is None or layer.material!='GaAs': raise HTTPException(422,'请先选择GaAs量子阱层')
    if layer.locked: raise HTTPException(422,'该层已锁定，请先解锁')
    value=layer.thickness_nm+float(match[2])*(1 if match[1]=='增加' else -1)
    if not .2<=value<=200: raise HTTPException(422,'修改后的厚度超出0.2–200nm范围')
    return {'operation':'set_thickness','layer_id':layer.id,'before_nm':layer.thickness_nm,'after_nm':value,'summary':f'将所选阱厚从{layer.thickness_nm:g}nm改为{value:g}nm；现有计算将过期，应用后需重新计算。'}

DIST=Path(__file__).resolve().parents[2]/'frontend/dist'
if DIST.exists(): app.mount('/',StaticFiles(directory=DIST,html=True),name='workbench')
