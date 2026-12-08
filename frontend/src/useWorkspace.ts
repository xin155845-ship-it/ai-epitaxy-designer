import {useEffect,useRef,useState} from 'react';
import type {Project,Layer} from './schema';
import {api} from './api';
import type {Result,Job,Study,Candidate} from './api';
import {editLayer,historyStep} from './state';
export type Section='layers'|'sketch'|'projects'|'materials'|'experiments'|'settings';
export function useWorkspace(){
 const [p,setP]=useState<Project|null>(null),[past,setPast]=useState<Project[]>([]),[future,setFuture]=useState<Project[]>([]),[home,setHome]=useState(true),[section,setSection]=useState<Section>('layers'),[selected,setSelected]=useState('');
 const [result,setResult]=useState<Result|null>(null),[stale,setStale]=useState(false),[job,setJob]=useState<Job|null>(null),[jobId,setJobId]=useState<string|null>(null),[resultJobId,setResultJobId]=useState<string|null>(null),[studyJobId,setStudyJobId]=useState<string|null>(null),[study,setStudy]=useState<Study|null>(null),[tab,setTab]=useState<'bands'|'candidates'|'scan'>('bands');
 const [white,setWhite]=useState(true),[showHoles,setShowHoles]=useState(true),[showStates,setShowStates]=useState(true),[showTarget,setShowTarget]=useState(true),[bottom,setBottom]=useState('states'),[collapsed,setCollapsed]=useState(false),[toast,setToast]=useState(''),[saveStatus,setSaveStatus]=useState('本地草稿');
 const [caps,setCaps]=useState<{vision_available:boolean;vision_model:string;systems:{name:string;status:string}[]}|null>(null);
 const [projects,setProjects]=useState<{id:string;name:string;updated_at:string}[]>([]),[versions,setVersions]=useState<{version:number;created_at:string}[]>([]),[materials,setMaterials]=useState<{formulas:Record<string,string>;source_urls:string[];rounding_note:string}|null>(null);
 const [scanBounds,setScanBounds]=useState({start:4,stop:16,points:13}),[searchBounds,setSearchBounds]=useState({w0:4,w1:14,b0:12,b1:30,a0:.15,a1:.35,samples:4}),[hardError,setHardError]=useState<number|null>(null),[command,setCommand]=useState(''),[proposal,setProposal]=useState<{summary:string;layer_id:string;after_nm:number}|null>(null),[record,setRecord]=useState({sample_id:'',measurement:'PL',value:'',unit:'eV',conditions:'300K',notes:''});
 const [logs,setLogs]=useState<string[]>([]),[showExport,setShowExport]=useState(false);
 const generation=useRef(0),projectRef=useRef<Project|null>(null),toastTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
 const notify=(s:string)=>{setToast(s);setLogs(l=>[new Date().toLocaleTimeString()+' '+s,...l].slice(0,100));if(toastTimer.current)clearTimeout(toastTimer.current);toastTimer.current=setTimeout(()=>setToast(''),6500)};
 const refreshProjects=()=>api<typeof projects>('/projects').then(setProjects).catch(()=>{});
 useEffect(()=>{void api<NonNullable<typeof caps>>('/capabilities').then(setCaps).catch(e=>notify('后端连接失败：'+e.message));void refreshProjects();void api<typeof materials>('/materials').then(setMaterials).catch(()=>{});
  const init=async()=>{let q:Project|null=null;try{const draft=localStorage.getItem('epitaxy-draft');if(draft){q=JSON.parse(draft);if(q?.schema_version!=='1.0')q=null}}catch{}if(!q)q=await api<Project>('/examples/single');setP(q);projectRef.current=q;setSelected(q.structure.layers[1]?.id||q.structure.layers[0].id)};void init().catch(e=>notify(e.message));
 },[]);
 useEffect(()=>{if(!p)return;projectRef.current=p;let current=true;try{localStorage.setItem('epitaxy-draft',JSON.stringify(p));setSaveStatus('草稿已保存')}catch{setSaveStatus('浏览器容量不足，请保存项目')}
  const t=setTimeout(()=>{void api<Project>('/projects',p).then(()=>{if(current){setSaveStatus('已自动保存');void refreshProjects()}}).catch(e=>{if(current){setSaveStatus('自动保存失败');notify(e.message)}})},1800);
  return()=>{current=false;clearTimeout(t)};
 },[p]);
 useEffect(()=>{if(section==='projects'&&p)void api<typeof versions>('/projects/'+p.id+'/versions').then(setVersions)},[section,p?.id,saveStatus]);
 const change=(source:Project)=>{const current=projectRef.current;if(!current)return;const q=structuredClone(source);q.revision=current.revision+1;setPast(h=>[...h,current].slice(-60));setFuture([]);setP(q);projectRef.current=q;generation.current++;setStale(true);setStudy(null);setProposal(null)};
 const update=(fn:(q:Project)=>void)=>{const current=projectRef.current;if(!current)return;const q=structuredClone(current);fn(q);change(q)};
 const patch=(id:string,values:Partial<Layer>)=>{const current=projectRef.current;if(!current)return;try{change(editLayer(current,id,values))}catch(e){notify((e as Error).message)}};
 const open=(q:Project)=>{generation.current++;setP(q);projectRef.current=q;setPast([]);setFuture([]);setResult(null);setStale(false);setStudy(null);setJobId(null);setResultJobId(null);setStudyJobId(null);setSelected(q.structure.layers[1]?.id||q.structure.layers[0]?.id);setHome(false);setTab('bands')};
 const example=async(id:string)=>{try{open(await api<Project>('/examples/'+id));setSection('layers');notify('示例已载入，点击“运行计算”生成真实结果')}catch(e){notify((e as Error).message)}};
 const undo=(way:'undo'|'redo')=>{if(!p)return;const h=historyStep({past,present:p,future},way);if(h.present===p)return;const q={...h.present,revision:p.revision+1};setP(q);projectRef.current=q;setPast(h.past);setFuture(h.future);generation.current++;setStale(true);setStudy(null)};
 const submit=async(kind:'simulate'|'search'|'scan',source?:Project)=>{
  const q=source||projectRef.current;if(!q)return;const token=generation.current;
  const payload={kind,project:q,...(kind==='scan'?{scan:{...scanBounds,layer_id:selected}}:{}),...(kind==='search'?{search:{width_range:[searchBounds.w0,searchBounds.w1],barrier_range:[searchBounds.b0,searchBounds.b1],al_range:[searchBounds.a0,searchBounds.a1],samples:searchBounds.samples,max_transition_error_ev:hardError}}:{})};
  try{let j=await api<Job>('/jobs',payload);setJob(j);setJobId(j.id);notify(kind==='simulate'?'计算任务已提交':kind==='search'?'开始有界候选搜索':'开始阱宽扫描');
   while(!['succeeded','failed','cancelled'].includes(j.status)){await new Promise(r=>setTimeout(r,180));j=await api<Job>('/jobs/'+j.id);setJob(j)}
   if(j.status==='failed'){notify(j.error||'任务失败，请检查输入');return}if(j.status==='cancelled'){notify('任务已取消，项目编辑已保留');return}
   if(token!==generation.current){notify('任务已完成，但输入已有修改。结果已作为历史任务保存，未覆盖当前设计');return}
   if(kind==='simulate'){setResultJobId(j.id);setResult(j.result as Result);setStale(false);setTab('bands');notify('计算完成：真实能带与束缚态已更新')}
   else{setStudyJobId(j.id);setStudy(j.result as Study);setTab(kind==='search'?'candidates':'scan');notify(kind==='search'?'候选搜索完成':'扫描完成，点击曲线点可打开对应结构')}
  }catch(e){setJob(j=>j?{...j,status:'failed'}:null);notify((e as Error).message)}
 };
 const save=async()=>{if(!p)return;try{await api('/projects',p);setSaveStatus('已保存');void refreshProjects();notify('项目与新版本已保存到本机')}catch(e){notify((e as Error).message)}};
 const importProject=async(file:File)=>{if(file.size>12_000_000){notify('项目文件超过12MB');return}try{open(await api<Project>('/projects',JSON.parse(await file.text())));notify('项目已校验并导入')}catch(e){notify('导入失败：'+(e as Error).message)}};
 const addLayer=(copy=false)=>{if(!p||p.structure.layers.length>=81)return;const i=p.structure.layers.findIndex(l=>l.id===selected),base=p.structure.layers[Math.max(0,i)],layer=structuredClone(base);layer.id=crypto.randomUUID();layer.locked=false;if(!copy){layer.material='GaAs';layer.al_fraction=0;layer.thickness_nm=8;layer.notes='';layer.doping_cm3=null;layer.doping_type='none';layer.source='manual'}update(q=>q.structure.layers.splice(i+1,0,layer));setSelected(layer.id)};
 const move=(dir:number)=>{if(!p)return;const i=p.structure.layers.findIndex(l=>l.id===selected);if(i+dir<0||i+dir>=p.structure.layers.length)return;if(p.structure.layers[i].locked||p.structure.layers[i+dir].locked){notify('锁定层不能重排');return}update(q=>{const [l]=q.structure.layers.splice(i,1);q.structure.layers.splice(i+dir,0,l)})};
 const boundary=(index:number,x:number)=>{const q=projectRef.current;if(!q)return;const a=q.structure.layers[index-1],b=q.structure.layers[index];if(!a||!b||a.locked||b.locked){notify('相邻层已锁定，不能拖动界面');return}const left=q.structure.layers.slice(0,index-1).reduce((s,l)=>s+l.thickness_nm,0),sum=a.thickness_nm+b.thickness_nm,thickness=Math.round((x-left)*100)/100;if(thickness<.2||sum-thickness<.2||thickness>200||sum-thickness>200){notify('拖动后的相邻层厚度必须在0.2–200nm内');return}const next=structuredClone(q);next.structure.layers[index-1].thickness_nm=thickness;next.structure.layers[index].thickness_nm=Math.round((sum-thickness)*100)/100;change(next)};
 const repeat=()=>{if(!p)return;if(p.structure.layers.length>77){notify('已达到层数上限');return}const w=p.structure.layers.find(l=>l.material==='GaAs'),b=p.structure.layers.find(l=>l.material==='AlGaAs');if(!w||!b){notify('需要GaAs阱和AlGaAs势垒');return}update(q=>{q.structure.layers.splice(-1,0,{...structuredClone(b),id:crypto.randomUUID(),thickness_nm:3,locked:false},{...structuredClone(w),id:crypto.randomUUID(),locked:false})})};
 const applyCandidate=(c:Candidate)=>{open(c.project);void submit('simulate',c.project)};
 const active=job!==null&&['queued','running'].includes(job.status),layer=p?.structure.layers.find(l=>l.id===selected)||p?.structure.layers[0],total=p?.structure.layers.reduce((s,l)=>s+l.thickness_nm,0)||0,isCurrent=!!result&&!stale;
 useEffect(()=>{
  const key=(e:KeyboardEvent)=>{if(!(e.ctrlKey||e.metaKey))return;const k=e.key.toLowerCase();if(k==='s'){e.preventDefault();void save()}else if(!['INPUT','TEXTAREA'].includes((e.target as HTMLElement)?.tagName)&&['z','y'].includes(k)){e.preventDefault();undo(k==='y'||e.shiftKey?'redo':'undo')}};
  window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key);
 },[p,past,future]);
 return {p,home,setHome,section,setSection,selected,setSelected,result,stale,job,jobId,resultJobId,studyJobId,study,tab,setTab,white,setWhite,showHoles,setShowHoles,showStates,setShowStates,showTarget,setShowTarget,bottom,setBottom,collapsed,setCollapsed,toast,setToast,saveStatus,caps,projects,versions,materials,scanBounds,setScanBounds,searchBounds,setSearchBounds,hardError,setHardError,command,setCommand,proposal,setProposal,record,setRecord,logs,showExport,setShowExport,notify,refreshProjects,change,update,patch,open,example,undo,submit,save,importProject,addLayer,move,boundary,repeat,applyCandidate,active,layer,total,isCurrent,past,future};
}
export type Workspace=ReturnType<typeof useWorkspace>;
