import React,{useEffect,useRef,useState} from 'react';
import {StrategyControlCentre,presetRange,type Policy,type Report,type Range,type ModeRequest} from './StrategyControlCentre';
import {loadPolicy,saveMode,loadReport,loadAudit,type Audit} from './domain/strategyApi';

export function StrategyWorkspace(){
 const [policy,P]=useState<Policy|null>(null),[fresh,F]=useState(false),[csrf,C]=useState('');
 const [range,R]=useState<Range>(()=>presetRange(1,Date.now()/1000));
 const [mode,M]=useState<'executed'|'shadow'>('executed');
 const [report,S]=useState<Report|null>(null),[loading,L]=useState(false),[failed,E]=useState(false);
 const [audit,A]=useState<Audit[]>([]),[auditError,AE]=useState(false),[nonce,N]=useState(0);
 const revision=useRef(-1),sequence=useRef(0);
 useEffect(()=>{
  const abort=new AbortController();let active=true;
  async function refresh(){
   try{const r=await loadPolicy(abort.signal);if(!active||r.policy.revision<revision.current)return;
    revision.current=r.policy.revision;P(r.policy);C(r.csrf);F(!r.read_only);
   }catch{if(active)F(false);}
   try{const rows=await loadAudit(abort.signal);if(active){A(rows);AE(false);}}catch{if(active)AE(true);}
  }
  void refresh();const timer=setInterval(()=>void refresh(),20000);
  return()=>{active=false;abort.abort();clearInterval(timer);};
 },[nonce]);
 useEffect(()=>{
  const abort=new AbortController(),id=++sequence.current;L(true);E(false);S(null);
  loadReport(range,mode,abort.signal).then(r=>{if(id===sequence.current)S(r);}).catch(()=>{if(id===sequence.current)E(true);}).finally(()=>{if(id===sequence.current)L(false);});
  return()=>{++sequence.current;abort.abort();};
 },[range.start,range.end,mode,nonce]);
 async function change(value:ModeRequest){
  try{const r=await saveMode(value,csrf);if(r.policy.revision<revision.current)throw Error('Stale policy');
   revision.current=r.policy.revision;P(r.policy);C(r.csrf);F(!r.read_only);
  }catch(e){F(false);throw e;}finally{N(n=>n+1);}
 }
 return <div className="strategy-workspace">
  <div className="mb-4 flex flex-wrap items-center gap-3">
   <label className="text-sm">Performance <select aria-label="Strategy performance type" value={mode} onChange={e=>M(e.target.value as typeof mode)} className="ml-2 rounded border border-slate-700 bg-slate-900 px-3 py-2"><option value="executed">Executed trades</option><option value="shadow">Shadow only</option></select></label>
   <button type="button" onClick={()=>N(n=>n+1)} className="rounded border border-slate-700 px-3 py-2 text-sm">Refresh strategies</button>
  </div>
  <StrategyControlCentre policy={policy} policyFresh={fresh} report={report} range={range} now={Date.now()/1000}
   onRange={R} performanceMode={mode} analyticsLoading={loading} analyticsError={failed} onModeRequest={change}/>
  <details className="mt-4 rounded border border-slate-800 p-4"><summary>Confirmed strategy change history</summary>
   {auditError?<p role="status">Audit history unavailable. Engine configuration is unchanged.</p>:audit.length===0?<p>No recorded changes.</p>:
    <ol className="mt-3 grid gap-3 text-sm">{audit.map(a=><li key={a.revision} className="break-words border-b border-slate-800 pb-2">Revision {a.revision}: {a.family.replace('mark_','').replaceAll('_',' ')} · {a.previous} → {a.current}<br/><small>{a.changed_at} UTC · {a.actor}</small></li>)}</ol>}
  </details>
 </div>;
}
