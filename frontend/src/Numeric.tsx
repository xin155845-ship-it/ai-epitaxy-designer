import {useEffect,useState} from 'react';
export function Numeric({label,value,min,max,step=1,onChange,disabled=false}:{label:string;value:number;min:number;max:number;step?:number;onChange:(n:number)=>void;disabled?:boolean}){
 const [s,set]=useState(String(value));const [bad,setBad]=useState(false);useEffect(()=>set(String(value)),[value]);
 return <label>{label}<input aria-label={label} type="number" min={min} max={max} step={step} value={s} disabled={disabled} aria-invalid={bad} onChange={e=>{set(e.target.value);setBad(false)}} onBlur={()=>{const n=Number(s);if(!s||!Number.isFinite(n)||n<min||n>max){setBad(true);return}if(n!==value)onChange(n)}} onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur()}}/>{bad&&<span className="field-error">范围：{min}–{max}</span>}</label>
}
