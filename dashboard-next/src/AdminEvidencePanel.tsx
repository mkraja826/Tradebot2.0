import {adminHealth} from './domain/adminHealth';
export function AdminEvidencePanel({health, now}:{health:unknown;now:number}) {
  const data = adminHealth(health, now);
  return <article aria-label="Recover Admin release evidence">
    <div className="section-heading"><div><span className="eyebrow">RECOVER ADMIN · READ ONLY</span><h2>Release and service evidence</h2></div></div>
    <p role="status">{data.fresh && data.observedAt !== null ? `VM observation: ${new Date(data.observedAt * 1000).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})} IST` : 'Health snapshot unavailable or stale. No service or resource state is inferred.'}</p>
    <div className="freshness-grid">{data.services.map(s=><div key={s.unit}><strong>{s.label}</strong><span className={'health-pill '+(s.state==='running'?'good':s.state==='failed'?'bad':'warn')}>{s.state==='unknown'?'Not observed':s.state}</span></div>)}</div>
    <p>Disk used: {data.disk===null?'Unknown':data.disk.toFixed(1)+'%'} · RAM used: {data.memory===null?'Unknown':data.memory.toFixed(1)+'%'}</p>
    <p>Artifact provenance: Not verified · Backup evidence: Not verified · Deployment authorization: Not evaluated.</p>
    <small>Process state does not establish strategy readiness. This panel has no service actions, network calls or deployment controls.</small>
  </article>;
}
