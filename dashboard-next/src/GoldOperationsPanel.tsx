import {Pause,Play,RotateCcw,RefreshCw,Wrench} from 'lucide-react';
import {freshAt} from './domain/botSummary';

type Props={
 service?:{status:string;restarts:number|null};
 execution?:{status?:string;position_count?:number|null;observed_at?:number}|null;
 now:number;
 refreshing:boolean;
 onRefresh:()=>void;
};

export function GoldOperationsPanel({service,execution,now,refreshing,onRefresh}:Props){
 const fresh=!!execution&&freshAt(execution.observed_at,110,now/1000);
 const state=fresh?execution?.status??'unknown':'unknown';
 const unresolved=/unattributed|unresolved|blocked|halt|error|unverified|unknown|unavailable/i.test(state);
 return <article className="storage-cleanup" aria-label="Gold engine controls">
  <div className="section-heading"><div><span className="eyebrow">GOLD · DEMO · OPERATOR CONTROL</span><h2>Engine operations</h2></div><Wrench size={20}/></div>
  <div className="health-readiness">
   <div><small>Service process</small><strong>{service?.status??'Unknown'}</strong></div>
   <div><small>Execution observation</small><strong>{fresh?state.replaceAll('_',' '):'Unavailable / stale'}</strong></div>
   <div><small>Observed positions</small><strong>{fresh?execution?.position_count??'Unknown':'Unknown'}</strong></div>
  </div>
  <p role="status">{unresolved?'Execution readiness is not established. Review the observation before recovery.':'Process and execution observations are not order authorization.'}</p>
  <div style={{display:'flex',flexWrap:'wrap',gap:'0.5rem'}}>
   <button className="storage-action" disabled title="Authenticated entry-pause endpoint not provisioned"><Pause size={16}/> Pause</button>
   <button className="storage-action" disabled title="Authenticated resume endpoint not provisioned"><Play size={16}/> Resume</button>
   <button className="storage-action" disabled title="Authenticated restart endpoint not provisioned"><RotateCcw size={16}/> Restart</button>
   <button className="storage-action" disabled={refreshing} onClick={onRefresh}><RefreshCw size={16}/> {refreshing?'Refreshing…':'Refresh diagnostics'}</button>
  </div>
  <p>Controls unavailable: no authenticated Gold operations backend is configured. Refresh diagnostics reads existing dashboard exports only.</p>
  <details><summary>Recovery and repair</summary>
   <p>Pause is intended to suspend new entries while preserving protection and reconciliation. Resume must preserve the execution safeguards. Restart is intended to restart only the selected service after a supported preflight, with a verified outcome.</p>
   <p>No journal reset, forced entry, or automatic acceptance of unattributed fills is available here.</p>
   <a href="https://github.com/mkraja826/Tradebot2.0/issues/146" target="_blank" rel="noopener noreferrer">Review reconciliation issue #146</a>
  </details>
 </article>;
}
