import {useEffect,useRef,useState} from 'react';
import type {Project,SketchInterpretation} from './schema';
import {api} from './api';
import {Upload,Trash2,ScanLine,Pencil,Ruler} from 'lucide-react';
export function SketchPanel({p,change,notice,vision}:{p:Project;change:(q:Project)=>void;notice:(s:string)=>void;vision:boolean}){
 const file=useRef<HTMLInputElement>(null),[mode,setMode]=useState<'draw'|'calibrate'>('draw'),[corners,setCorners]=useState<[number,number][]>([]),[scale,setScale]=useState({z0:0,z1:40,e0:0,e1:.3}),[consent,setConsent]=useState(false),[busy,setBusy]=useState(false);
 const current=useRef(p);current.current=p;const mounted=useRef(true);useEffect(()=>{mounted.current=true;return()=>{mounted.current=false}},[]);
 const edit=(fn:(q:Project)=>void)=>{if(!mounted.current)return;const q=structuredClone(current.current);fn(q);change(q)};
 const load=async(f:File)=>{if(!['image/png','image/jpeg','image/webp'].includes(f.type)||f.size>8_000_000){notice('请选择8MB以内的PNG/JPG/WebP图片');return}const reader=new FileReader();reader.onload=()=>edit(q=>{q.sketch.image_data=String(reader.result);q.sketch.fields=[];q.sketch.relative_points=[];q.sketch.calibrated=false;q.target.calibrated=false});reader.readAsDataURL(f)};
 const recognize=async()=>{if(!p.sketch.image_data)return;const sourceImage=p.sketch.image_data,sourceId=p.id;setBusy(true);try{const r=await api<SketchInterpretation>('/vision',{image_data:p.sketch.image_data,consent,input_type:p.sketch.input_type});if(!mounted.current||current.current.id!==sourceId||current.current.sketch.image_data!==sourceImage){notice('原图或项目已更改，未覆盖当前标注');return}edit(q=>{q.sketch={...r,image_data:sourceImage,relative_points:q.sketch.relative_points,calibration:q.sketch.calibration}});notice('识别结果已返回，字段仍待人工确认；未生成物理计算结果')}catch(e){notice((e as Error).message)}finally{setBusy(false)}};
 const calibrate=()=>{
  if(corners.length!==2||Math.abs(corners[1][0]-corners[0][0])<.02||Math.abs(corners[1][1]-corners[0][1])<.02){notice('请先点选两个横纵坐标均不同的校准点');return}
  if(!p.sketch.relative_points.length){notice('先绘制或逐点描出目标曲线，再应用校准');return}
  if(!Object.values(scale).every(Number.isFinite)||scale.z0===scale.z1||scale.e0===scale.e1){notice('请填写有效且不同的坐标值');return}
  const [[x0,y0],[x1,y1]]=corners;
  const points=p.sketch.relative_points.map(([x,y])=>[scale.z0+(x-x0)/(x1-x0)*(scale.z1-scale.z0),scale.e0+(y-y0)/(y1-y0)*(scale.e1-scale.e0)] as [number,number]).sort((a,b)=>a[0]-b[0]);
  if(points.some(([z,e])=>!Number.isFinite(z)||z<0||z>500||!Number.isFinite(e)||Math.abs(e)>5)){notice('校准后的曲线超出0–500nm或±5eV，请检查坐标点');return}
  edit(q=>{q.sketch.calibrated=true;q.sketch.calibration={x0,y0,x1,y1,...scale};q.target.calibrated=true;q.target.points=points;q.target.notes='用户两点校准与逐点描线；相对GaAs导带底能量'});notice('已生成独立目标曲线；尚未进行材料反演或物理计算');
 };
 return <div className="sketch-panel" onPaste={e=>{const f=e.clipboardData.files[0];if(f){e.preventDefault();void load(f)}}} tabIndex={0}>
  <div className="section-head"><h3>草图数字化</h3><span className="badge">人工校准</span></div>
  <p className="muted">上传原图后逐点描线，或直接绘制折线。未校准图只保留相对关系。</p>
  <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={e=>{if(e.target.files?.[0])void load(e.target.files[0])}}/>
  <button className="wide" onClick={()=>file.current?.click()}><Upload size={15}/> 上传图片 / 此处可粘贴</button>
  <label>输入图类型<select value={p.sketch.input_type} onChange={e=>edit(q=>{q.sketch.input_type=e.target.value as SketchInterpretation['input_type']})}><option value="unknown">待确定</option><option value="band">能带草图</option><option value="layers">层结构示意图</option></select></label>
  <div className="tool-row"><button title="绘制无刻度矩形势阱" onClick={()=>edit(q=>{q.sketch.relative_points=[[.15,.2],[.3,.2],[.3,.8],[.7,.8],[.7,.2],[.85,.2]];q.target.calibrated=false;q.sketch.calibrated=false})}>矩形阱</button><button className={mode==='draw'?'active':''} onClick={()=>setMode('draw')}><Pencil size={14}/> 描线</button><button className={mode==='calibrate'?'active':''} onClick={()=>{setMode('calibrate');setCorners([])}}><Ruler size={14}/> 两点校准</button><button aria-label="清除描线" onClick={()=>edit(q=>{q.sketch.relative_points=[];q.target.points=[];q.target.calibrated=false;q.sketch.calibrated=false})}><Trash2 size={14}/></button></div>
  <svg viewBox="0 0 600 300" className="sketch-canvas" role="img" aria-label="草图描线和校准画布" onClick={e=>{const b=e.currentTarget.getBoundingClientRect();const point:[number,number]=[(e.clientX-b.left)/b.width,(e.clientY-b.top)/b.height];if(mode==='calibrate')setCorners(c=>c.length===2?[point]:[...c,point]);else if(p.sketch.relative_points.length<500)edit(q=>{q.sketch.relative_points.push(point);q.sketch.calibrated=false;q.target.calibrated=false})}}>
   <defs><pattern id="sketchgrid" width="30" height="30" patternUnits="userSpaceOnUse"><path d="M30 0H0V30" fill="none" stroke="#394858" strokeWidth=".6"/></pattern></defs><rect width="600" height="300" fill="url(#sketchgrid)"/>
   {p.sketch.image_data&&<image href={p.sketch.image_data} width="600" height="300" preserveAspectRatio="none" opacity=".8"/>}
   {p.sketch.fields.filter(f=>f.region).map((f,i)=>{const [x,y,w,h]=f.region!;return <rect key={i} x={x*600} y={y*300} width={w*600} height={h*300} fill="none" stroke={f.confirmed?'#69d4e8':'#e9bb72'} strokeWidth="2"/>})}
   <polyline points={p.sketch.relative_points.map(([x,y])=>`${x*600},${y*300}`).join(' ')} fill="none" stroke="#b59ae8" strokeWidth="3"/>
   {p.sketch.relative_points.map(([x,y],i)=><circle key={i} cx={x*600} cy={y*300} r="3" fill="#b59ae8"/>)}
   {corners.map(([x,y],i)=><g key={i}><circle cx={x*600} cy={y*300} r="7" fill="#e9bb72"/><text x={x*600+10} y={y*300} fill="#fff" fontSize="18">{i+1}</text></g>)}
   {!p.sketch.image_data&&!p.sketch.relative_points.length&&<text x="300" y="145" textAnchor="middle" fill="#9caebe" fontSize="19">点击绘制目标折线</text>}
  </svg>
  <p className="tiny">曲线坐标：z为nm，E为相对GaAs导带底的eV。两点校准后仍需工程师核对。</p>
  <div className="form-grid">{(['z0','e0','z1','e1'] as const).map((k,i)=><label key={k}>点{Math.floor(i/2)+1} {k[0]==='z'?'z（nm）':'E（eV）'}<input aria-label={'校准'+k} type="number" step="any" value={scale[k]} onChange={e=>setScale(s=>({...s,[k]:Number(e.target.value)}))}/></label>)}</div>
  <button className="wide" onClick={calibrate}><Ruler size={15}/> 确认尺度并生成目标曲线</button>
  <hr/><div className="section-head"><h3>自动识别</h3><span className={'badge '+(vision?'':'warn')}>{vision?'服务已配置':'自动识别不可用'}</span></div>
  <p className="tiny">{vision?'需授权后发送原图和图类型至OpenAI；字段均待人工确认。':'未配置API密钥。手动描线、校准和本地计算可照常使用。'}</p>
  <label className="check"><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>授权本次将原图发给OpenAI，可能产生费用</label>
  <button className="wide" disabled={!vision||!p.sketch.image_data||!consent||busy} onClick={()=>void recognize()}><ScanLine size={15}/>{busy?'正在识别…':'识别当前图片'}</button>
  {p.sketch.fields.map((f,i)=><div className="field-review" key={i}><strong>{f.role}</strong><span>{f.raw_text}</span><label>识别值<input type="number" step="any" value={f.value??''} onChange={e=>edit(q=>{q.sketch.fields[i].value=e.target.value===''?null:Number(e.target.value);q.sketch.fields[i].confirmed=false})}/></label><span className="tiny">{f.unit||'单位未知'} · {f.confidence_description}<br/>来源：{f.method}</span><label className="check"><input type="checkbox" checked={f.confirmed} onChange={e=>edit(q=>{q.sketch.fields[i].confirmed=e.target.checked})}/>我已核对原图</label></div>)}
  {p.sketch.fields.length>0&&<button className="wide" onClick={()=>{const width=p.sketch.fields.find(f=>f.confirmed&&['width','thickness','well_width'].includes(f.role)&&f.unit==='nm'&&f.value!==null);const height=p.sketch.fields.find(f=>f.confirmed&&['barrier','barrier_height'].includes(f.role)&&f.unit==='eV'&&f.value!==null);if(!width||!height){notice('需要已确认且单位明确的width/thickness（nm）和barrier/barrier_height（eV）字段');return}if(width.value!<.2||width.value!>40||height.value!<0||height.value!>.5){notice('识别字段超出首版目标范围，请修正');return}edit(q=>{q.target.width_nm=width.value;q.target.barrier_ev=height.value;q.target.points=[];q.target.calibrated=true})}}>用已确认字段建立矩形目标</button>}
  {p.sketch.alternatives.map((s,i)=><p className="warning" key={i}>{s}</p>)}
 </div>
}
