import {useEffect,useRef} from 'react';
import Plotly from 'plotly.js-dist-min';
import type {Data,Layout,PlotlyHTMLElement} from 'plotly.js';
import type {Project} from './schema';
import type {Result,ScanPoint} from './api';

function safeResize(el:HTMLDivElement){if(!el.isConnected||!el.offsetWidth||!el.offsetHeight)return;try{void Promise.resolve(Plotly.Plots.resize(el)).catch(()=>{/* div may unmount during Plotly delayed resize */})}catch{/* detached plot */}}
export function BandPlot({project,result,stale,white,showHoles,showStates,showTarget,onSelect,onBoundary}:{project:Project;result:Result|null;stale:boolean;white:boolean;showHoles:boolean;showStates:boolean;showTarget:boolean;onSelect:(id:string)=>void;onBoundary:(index:number,x:number)=>void}){
 const ref=useRef<HTMLDivElement>(null);
 useEffect(()=>{
  const el=ref.current;if(!el)return;
  let disposed=false;
  const p=project,r=result,edges=[0];p.structure.layers.forEach(l=>edges.push(edges.at(-1)!+l.thickness_nm));
  const total=Math.max(edges.at(-1)!,r?.z_nm.at(-1)||0),shift=1.424+p.config.energy_shift_ev;
  const data:Data[]=[];
  const fg=white?'#334455':'#bcccdc',grid=white?'#e2e8ed':'#2a3b4a';
  if(r){
   const materials=r.z_nm.map(z=>{const i=Math.min(r.input_snapshot.structure.layers.length-1,Math.max(0,r.interfaces_nm.findIndex(a=>a>z)-1));const l=r.input_snapshot.structure.layers[i];return `${l.material} / ${l.thickness_nm}nm`});
   data.push({x:r.z_nm,y:r.ec_ev,type:'scatter',mode:'lines',name:stale?'历史Ec（已过期）':'计算Ec',line:{color:stale?'#7c8b97':white?'#007c97':'#69d4e8',width:2.8,dash:stale?'dot':'solid'},customdata:materials,hovertemplate:'z=%{x:.3f}nm<br>Ec=%{y:.5f}eV<br>%{customdata}<extra></extra>'});
   if(showHoles)data.push({x:r.z_nm,y:r.ev_ev,type:'scatter',mode:'lines',name:stale?'历史Ev（已过期）':'计算Ev',line:{color:stale?'#7c8b97':white?'#a46a15':'#e9bb72',width:2.6,dash:stale?'dot':'solid'},hovertemplate:'z=%{x:.3f}nm<br>Ev=%{y:.5f}eV<extra></extra>'});
   if(showStates){
    [...r.electrons.map(s=>({s,color:white?'#007c97':'#69d4e8',tag:'e'})),...(showHoles?r.holes.map(s=>({s,color:white?'#a46a15':'#e9bb72',tag:'hh'})):[])].slice(0,10).forEach(({s,color,tag})=>{
     data.push({x:[0,r.z_nm.at(-1)!],y:[s.energy_ev,s.energy_ev],mode:'lines',type:'scatter',name:`${tag}${s.index} ${s.energy_ev.toFixed(4)}eV`,showlegend:false,line:{color:stale?'#7c8b97':color,width:.8,dash:'dot'},hovertemplate:`${tag}${s.index} = ${s.energy_ev.toFixed(6)}eV<extra></extra>`});
     const max=Math.max(...s.density_per_nm);
     data.push({x:r.z_nm,y:s.density_per_nm.map(v=>s.energy_ev+.065*v/max),mode:'lines',type:'scatter',name:`${tag}${s.index} 概率密度（显示缩放）`,showlegend:s.index===1,line:{color:stale?'#7c8b97':color,width:1.3},hovertemplate:'z=%{x:.3f}nm<br>概率密度叠加：峰值显示为0.065eV<extra></extra>'});
    });
   }
  }
  if(showTarget&&p.target.calibrated){
   let x:number[]=[],y:number[]=[];
   if(p.target.points.length){x=p.target.points.map(a=>a[0]);y=p.target.points.map(a=>a[1]+shift)}
   else if(p.target.width_nm!==null&&p.target.barrier_ev!==null){
    const w=p.target.width_nm,n=p.target.well_count,b=p.target.barrier_ev,span=n*w+(n-1)*3,start=(total-span)/2;
    x=[0];y=[b+shift];for(let i=0;i<n;i++){const a=start+i*(w+3);x.push(a,a,a+w,a+w);y.push(b+shift,shift,shift,b+shift)}x.push(total);y.push(b+shift);
   }
   if(x.length)data.push({x,y,mode:'lines',type:'scatter',name:'目标Ec（设计约束）',line:{color:white?'#8554ad':'#b59ae8',width:2,dash:'dash'},hovertemplate:'目标z=%{x:.3f}nm<br>目标Ec=%{y:.4f}eV<extra></extra>'});
  }
  const shapes:(Partial<Plotly.Shape> & {editable?:boolean})[]=[];
  p.structure.layers.forEach((l,i)=>shapes.push({type:'rect',xref:'x',yref:'paper',x0:edges[i],x1:edges[i+1],y0:0,y1:1,fillcolor:l.material==='GaAs'?(white?'#ccecf0':'#244b59'):(white?'#e8edf4':'#1c2b3b'),opacity:.24,line:{width:0},layer:'below',editable:false}));
  edges.slice(1,-1).forEach(x=>shapes.push({type:'line',xref:'x',yref:'paper',x0:x,x1:x,y0:0,y1:1,line:{color:grid,width:1,dash:'dash'},editable:true}));
  const layout:Partial<Layout>={autosize:true,paper_bgcolor:'transparent',plot_bgcolor:'transparent',font:{family:'Microsoft YaHei, sans-serif',size:12,color:fg},margin:{l:62,r:24,t:70,b:65},title:{text:'未自洽带边模型 · '+(stale?'历史结果已过期':r?(r.diagnostics.numerically_converged?'半步长数值收敛（＜1meV）':'收敛未确认 / 需细化'):'目标约束，尚未计算'),font:{size:11,color:fg},x:.07,y:.99},
   xaxis:{title:{text:'生长方向 z（nm）',standoff:16},range:[0,total],gridcolor:grid,zeroline:false},yaxis:{title:{text:'能量（eV）',standoff:10},gridcolor:grid,zeroline:false},
   legend:{orientation:'h',x:0,y:-.22,font:{size:11}},hovermode:'closest',shapes,
   annotations:p.structure.layers.length<=11?p.structure.layers.map((l,i)=>({x:(edges[i]+edges[i+1])/2,y:1.07,xref:'x',yref:'paper',text:l.material==='GaAs'?'GaAs':`AlGaAs<br>x=${l.al_fraction.toFixed(2)}`,showarrow:false,font:{size:10,color:fg}})):[],
   uirevision:p.id+String(showHoles)};
  Plotly.react(el,data,layout,{responsive:true,displaylogo:false,scrollZoom:true,editable:false,edits:{shapePosition:true},modeBarButtonsToRemove:['lasso2d','select2d'],toImageButtonOptions:{format:'png',filename:'能带_未自洽_目标为虚线',width:1400,height:850,scale:2}}).then(()=>{
   if(disposed)return;const chart=el as unknown as PlotlyHTMLElement;
   chart.removeAllListeners?.('plotly_click');chart.removeAllListeners?.('plotly_relayout');
   chart.on('plotly_click',(e)=>{const z=Number(e.points[0]?.x);const i=edges.findIndex(v=>v>z)-1;if(i>=0&&i<p.structure.layers.length)onSelect(p.structure.layers[i].id)});
   chart.on('plotly_relayout',(event)=>{for(const [key,value] of Object.entries(event)){const m=key.match(/^shapes\[(\d+)\]\.x0$/);if(m){const i=Number(m[1])-p.structure.layers.length;if(i>=0&&i<edges.length-2)onBoundary(i+1,Number(value))}}});
  });
  const observer=new ResizeObserver(()=>{if(!disposed)safeResize(el)});observer.observe(el);
  return()=>{disposed=true;observer.disconnect()};
 },[project,result,stale,white,showHoles,showStates,showTarget]);
 return <div className="plot" ref={ref} role="img" aria-label="目标及计算能带图"/>;
}
export function ScanPlot({points,white,onOpen}:{points:ScanPoint[];white:boolean;onOpen:(p:Project)=>void}){
 const ref=useRef<HTMLDivElement>(null);
 useEffect(()=>{if(!ref.current)return;const el=ref.current;const good=points.filter(p=>p.status==='succeeded');
 Plotly.react(el,[{x:good.map(p=>p.width_nm),y:good.map(p=>p.electron_ev??null),type:'scatter',mode:'lines+markers',name:'电子基态',line:{color:'#69d4e8'}},{x:good.map(p=>p.width_nm),y:good.map(p=>p.transition_ev??null),type:'scatter',mode:'lines+markers',name:'e1–hh1（实验性）',line:{color:'#e9bb72'},yaxis:'y2'}],{paper_bgcolor:'transparent',plot_bgcolor:'transparent',font:{color:white?'#334455':'#b6c8da'},margin:{t:30,l:65,r:65,b:80},xaxis:{title:{text:'阱宽（nm）'},gridcolor:'#344150'},yaxis:{title:{text:'电子能量（eV）'},gridcolor:'#344150'},yaxis2:{title:{text:'跃迁能量（eV）'},overlaying:'y',side:'right'},legend:{orientation:'h',y:-.22}},{responsive:true,displaylogo:false}).then(()=>{(el as unknown as PlotlyHTMLElement).removeAllListeners?.('plotly_click');(el as unknown as PlotlyHTMLElement).on('plotly_click',e=>{const i=e.points[0].pointIndex;if(i!==undefined)onOpen(good[i].project)})});
 const observer=new ResizeObserver(()=>safeResize(el));observer.observe(el);return()=>observer.disconnect();},[points,white]);
 return <div className="plot" ref={ref} role="img" aria-label="阱宽扫描曲线"/>;
}
