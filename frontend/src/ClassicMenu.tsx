import type {Workspace,Section} from './useWorkspace';
import {download} from './api';
export function ClassicMenu({c}:{c:Workspace}){
 const close=()=>document.querySelectorAll('details.classic-menu[open]').forEach(e=>e.removeAttribute('open'));
 const section=(s:Section)=>{c.setHome(false);c.setSection(s);close()};
 const actions=[{name:'文件(F)',items:[{label:'首页',fn:()=>c.setHome(true)},{label:'打开 / 导入项目…',fn:()=>section('projects')},{label:'保存项目',key:'Ctrl+S',fn:()=>void c.save()},{label:'导出项目JSON…',fn:()=>{if(c.p)download('外延设计.json',JSON.stringify(c.p,null,2))}}]},
 {name:'编辑(E)',items:[{label:'撤销',fn:()=>c.undo('undo')},{label:'重做',fn:()=>c.undo('redo')},{label:'插入层',fn:()=>c.addLayer()},{label:'复制所选层',fn:()=>c.addLayer(true)}]},
 {name:'视图(V)',items:[{label:'层序编辑',fn:()=>section('layers')},{label:'草图与校准',fn:()=>section('sketch')},{label:c.white?'切换深色视图':'切换白底视图',fn:()=>c.setWhite(v=>!v)},{label:'显示 / 隐藏量子态',fn:()=>c.setShowStates(v=>!v)}]},
 {name:'计算(C)',items:[{label:'运行当前结构',fn:()=>{if(!c.active)void c.submit('simulate')}},{label:'反向设计…',fn:()=>{c.setHome(false);c.setBottom('search');c.setCollapsed(false)}},{label:'阱宽扫描…',fn:()=>{c.setHome(false);c.setBottom('scan');c.setCollapsed(false)}},{label:'求解设置…',fn:()=>section('settings')}]},
 {name:'帮助(H)',items:[{label:'材料参数与来源',fn:()=>section('materials')},{label:'模型限制与诊断',fn:()=>{c.setHome(false);c.setBottom('diagnostics');c.setCollapsed(false)}},{label:'打开单量子阱示例',fn:()=>void c.example('single')}]}];
 return <div className="classic-menubar" aria-label="应用菜单">{actions.map(m=><details className="classic-menu" key={m.name}><summary onClick={e=>{const me=e.currentTarget.parentElement;document.querySelectorAll('details.classic-menu[open]').forEach(el=>{if(el!==me)el.removeAttribute('open')})}}>{m.name}</summary><div className="menu-popup">{m.items.map(item=><button key={item.label} onClick={()=>{item.fn();close()}}>{item.label}</button>)}</div></details>)}<span className="menu-document">{c.home?'开始页':c.p?.name}</span></div>
}
