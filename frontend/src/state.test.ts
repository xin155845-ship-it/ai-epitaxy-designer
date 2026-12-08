import {describe,it,expect} from 'vitest';
import {validResult, editLayer, historyStep} from './state';
import type {Project} from './schema';
const p={revision:1,structure:{layers:[{id:'a',material:'GaAs',thickness_nm:8,locked:false}]}} as Project;
describe('project safety',()=>{
 it('invalidates old result after an edit',()=>{const q=editLayer(p,'a',{thickness_nm:9});expect(q.revision).toBe(2);expect(validResult(q,{project_revision:1})).toBe(false);expect(p.structure.layers[0].thickness_nm).toBe(8)});
 it('honors layer lock',()=>{const q=structuredClone(p);q.structure.layers[0].locked=true;expect(()=>editLayer(q,'a',{thickness_nm:9})).toThrow('锁定')});
 it('supports undo and redo',()=>{let h={past:[p],present:editLayer(p,'a',{thickness_nm:9}),future:[] as Project[]};h=historyStep(h,'undo');expect(h.present.structure.layers[0].thickness_nm).toBe(8);h=historyStep(h,'redo');expect(h.present.structure.layers[0].thickness_nm).toBe(9)});
});
