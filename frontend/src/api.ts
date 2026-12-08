import type {Project} from './schema';
import type {SimulationResult} from './schema';
export type Result=SimulationResult;
export interface Candidate {project:Project;result:Result;score:number;contributions:Record<string,number>;metrics:{electron_ev:number;transition_ev:number|null;barrier_ev:number};scoring:string;unmet:string[]}
export interface ScanPoint {width_nm:number;electron_ev?:number;transition_ev?:number;project:Project;status:string;error?:string}
export interface Study {candidates?:Candidate[];points?:ScanPoint[];message?:string;scoring_mode?:string;evaluated?:number;rejected?:number}
export interface Job {id:string;kind:string;status:string;completed:number;total:number;input_hash:string;project_revision:number;result:Result|Study|null;error:string|null}
export async function api<T>(path:string,body?:unknown):Promise<T>{
 const res=await fetch('/api'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(!res.ok){let msg='服务请求失败';try{const e=await res.json();msg=typeof e.detail==='string'?e.detail:e.detail?.map((x:{loc:string[];msg:string})=>x.loc.join('.')+'：'+x.msg).join('；')||msg}catch{}throw new Error(msg)}
 return res.json();
}
export function download(name:string,value:string,type='application/json'){const url=URL.createObjectURL(new Blob([value],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)}
