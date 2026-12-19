import {obj,fmt} from './Terminal'
export function Scanner({data}:{data:unknown}){
 const d=obj(data),decisions=Array.isArray(d.scan)?d.scan.map(obj):[],management=obj(d.management)
 return <section><h2>Runtime scanner</h2><p>{d.scan_fresh?String(d.scan_utc):'No current entry scan. Management and QA observations are separate.'}</p>
 {Boolean(management.status)&&<p>{String(management.status)} · {String(management.reason??'No reason recorded')}</p>}
 {decisions.map(r=><p key={String(r.family)}>{String(r.family).replace(/^mark_/,'').replace(/_/g,' ')} · {String(r.mode)} · {String(r.reason??r.status)} · candidates {fmt(r.candidates)}</p>)}</section>
}
