import React from 'react'
import type {Report} from './report'

const pretty=(v:string)=>v.replace(/^mark_/,'').replaceAll('_',' ')
const utc=(n:number)=>Number.isFinite(n)?new Date(n*1000).toISOString().slice(0,19).replace('T',' ')+' UTC':'unknown'
function Values({row}:{row?:Report}){
 if(!row || !Object.keys(row).length)return <>No observation</>
 return <>{Object.entries(row).map(([k,v])=><span key={k} style={{display:'inline-block',marginRight:14}}>
  {pretty(k)} <b>{typeof v==='object'?<Values row={v}/>:typeof v==='number'&&(/_at$/.test(k)||['at','start','boundary','newest','oldest'].includes(k))?utc(v):String(v)}</b>
 </span>)}</>
}
export function Evidence({e}:{e?:Report}){
 const c=e?.continuity
 return <section style={{overflowWrap:'anywhere'}}>
  <h2>Decision evidence · Latest scan at publication · {e?.status??'unavailable'}</h2>
  <p>{e?.scans??'—'} scans · {utc(e?.oldest)} to {utc(e?.newest)}</p>
  <p>Published {utc(e?.published_at)} · {e?.incomplete_scans??'—'} incomplete scans · {e?.reason??''}</p>
  {Object.entries(e?.sections??{}).map(([k,v])=><p key={k}>{pretty(k)} · <Values row={v as Report}/></p>)}
  <p>Historical samples below retain their own timestamps. Ages are measured at publication.</p>
  <p>Writer · <Values row={e?.writer}/></p><p>Storage · <Values row={e?.storage}/></p>
  <h3>Planner declines</h3>
  <p>Unique counts each strategy, side and completed candle once. Expand for the latest decline per side.</p>
  {Object.entries(e?.families??{}).map(([k,v])=>{
    const t=v as Report
    return <details key={k}><summary>{pretty(k)} · {t.declines} declines · {t.unique} unique · {t.no_setup} scans without setup · {t.missing} missing features · {t.outside_window} outside window · {t.in_session_missing} in-session gaps</summary>
    {Object.entries(t.latest).map(([side,d])=><p key={side}>{side==='1'?'Long':'Short'} · <Values row={d as Report}/></p>)}</details>
  })}
  <h3>Tape continuity</h3><p><Values row={c && Object.fromEntries(Object.entries(c).filter(([k])=>!['sources','last_gaps'].includes(k)))}/></p>
  {c?.last_gaps?.map((n:number)=><p key={n}>Missing tape · {utc(n)}</p>)}
  {Object.entries(c?.sources??{}).map(([k,v])=><details key={k}><summary>{k} samples</summary>{(v as Report[]).map((r,i)=><p key={i}><Values row={r}/></p>)}</details>)}
  <h3>Candle flags · {e?.anomaly_status??'unknown'}</h3>
  <p>Flags describe observations. They do not establish corruption.</p>
  {e?.anomalies?.map(({flags,...a}:Report)=><p key={a.start}>{flags.join(', ')} · <Values row={a}/></p>)}
  <h3>Trading costs</h3><p><Values row={e?.quote}/></p>
  <p>Decision reference · <Values row={e?.reference}/></p>
  <p>Fill differences include intervening price moves. Missing measurements remain unknown.</p>
  {e?.closures?.map((r:Report,i:number)=><p key={i}><Values row={r}/></p>)}
  <h3>Stop and target history</h3>
  {[...(e?.management??[]),...(e?.commands??[])].map((r,i)=><p key={i}><Values row={r}/></p>)}
  {!e?.management?.length&&!e?.commands?.length&&<p>No management evidence in this sample</p>}
 </section>
}
