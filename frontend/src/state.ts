import type {Layer,Project} from './schema';
export function validResult(p:Project,r:{project_revision:number}|null){return r!==null && r.project_revision===p.revision}
export function editLayer(p:Project,id:string,patch:Partial<Layer>):Project {
 const layer=p.structure.layers.find(l=>l.id===id); if(!layer)throw new Error('层不存在');
 if(layer.locked && patch.locked!==false)throw new Error('该层已锁定');
 const q=structuredClone(p);q.revision++;
 Object.assign(q.structure.layers.find(l=>l.id===id)!,patch);return q;
}
export type History={past:Project[];present:Project;future:Project[]};
export function historyStep(h:History,way:'undo'|'redo'):History{
 if(way==='undo'&&h.past.length)return {past:h.past.slice(0,-1),present:h.past.at(-1)!,future:[h.present,...h.future]};
 if(way==='redo'&&h.future.length)return {past:[...h.past,h.present],present:h.future[0],future:h.future.slice(1)};return h;
}
