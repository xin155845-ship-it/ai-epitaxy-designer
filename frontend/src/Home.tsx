import {Atom,ScanLine,Layers3,Target,BookOpen,ArrowRight,FolderOpen,ChevronRight} from 'lucide-react';
import type {Workspace} from './useWorkspace';
import type {Project} from './schema';
import {api} from './api';
export function Home({c}:{c:Workspace}){return <main className="home">
 <div className="home-heading"><span className="home-kicker"><Atom size={17}/> 一维异质结构 · 本地科学计算</span><h1>从一个能带构想，<br/>到可复核的外延结构。</h1><p>把设计目标、材料参数与数值求解放在同一张工作台。<br/>每一条计算曲线，都能回到它的层序、来源和模型假设。</p></div>
 <div className="home-structure" aria-label="量子阱结构示意"><span>AlGaAs 势垒</span><div className="schematic"><div/><div className="well"/><div/></div><span className="home-well">GaAs 量子阱</span><div className="schematic-label">结构示意 · 不代表计算结果</div></div>
 <div className="entry-grid">{[{title:'从草图开始',desc:'上传、描线与人工校准',icon:<ScanLine/>,action:()=>{c.setHome(false);c.setSection('sketch')}},{title:'从外延结构开始',desc:'编辑材料、组分与层厚',icon:<Layers3/>,action:()=>{c.setHome(false);c.setSection('layers')}},{title:'从目标开始',desc:'限定范围，搜索可行候选',icon:<Target/>,action:()=>{c.setHome(false);c.setSection('layers');c.setBottom('search')}},{title:'打开示例',desc:'单阱、双阱与目标矩形阱',icon:<BookOpen/>,action:()=>{c.setHome(false);c.setSection('projects')}}].map(e=><button key={e.title} className="entry" onClick={e.action}>{e.icon}<strong>{e.title}</strong><span>{e.desc}</span><ArrowRight size={18}/></button>)}</div>
 <div className="home-lower"><section><h3>最近项目 <span>自动保存在此电脑</span></h3>{c.projects.length?c.projects.slice(0,4).map(q=><button className="recent" key={q.id} onClick={()=>void api<Project>('/projects/'+q.id).then(c.open).catch(e=>c.notify(e.message))}><FolderOpen size={17}/><span>{q.name}</span><time>{new Date(q.updated_at).toLocaleDateString()}</time><ChevronRight size={15}/></button>):<p className="muted">保存后的项目会出现在这里。</p>}</section><section><h3>当前计算能力</h3>{c.caps?.systems.map(s=><div className="capability" key={s.name}><span>{s.name}</span><span className="tiny">{s.status}</span></div>)}</section></div>
 <p className="home-foot">默认300K；GaAs/AlₓGa₁₋ₓAs，0≤x≤0.35。首版采用未自洽有效质量模型，数值验证与实验校准分别记录。</p>
 </main>}
