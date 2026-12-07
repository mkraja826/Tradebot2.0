import React from 'react';

type Quote={symbol:string;underlying:'BTC'|'ETH';option_type:'call_options'|'put_options';expiry_code:string;strike:number|null;bid:number|null;ask:number|null;mark_vol_raw:number|null;delta:number|null;gamma:number|null;theta:number|null;vega:number|null;oi:number|null;valid_quote:boolean};
type Source={contracts:number|null;valid_two_sided_quotes:number|null;received_at:number|null};
type Monitor={available:boolean;stale:boolean;execution_enabled:false;autonomous_ready?:false;account_suffix?:string;observed_at?:number;available_usd?:number;positions?:number;pending_orders?:number;lifecycle_events?:number;diagnostic_ready?:boolean;lifecycle_review?:boolean;closure_reconciled?:boolean;reason?:string};
type Stats={observations:number;settled:number;pending:number;overdue:number|null;hypothetical_win_rate:number|null;profit_factor:number|null;mean_hypothetical_pnl:number|null};
type Evidence={schema:1;execution_enabled:false;autonomous_ready:false;actual_profitability_verified:false;qa:null|{observed_at:number;diagnostic_ready:boolean;account_mapping_verified:boolean;margin_mode:string|null;margin_observed_at:number|null;blockers:Record<string,string>};performance:null|{observed_at:number;overall:Stats;by_strategy:Record<string,Stats>;calibrated:boolean};research:null|{observed_at:number;evaluated:number|null;eligible_quotes:number|null;volatility_expiry_groups:number|null;market:Record<string,{regime:string;forecast24:number|null;rv24:number|null;return24:number|null;vol_ratio:number|null}>}};
type Snapshot={evidence?:Evidence|null;monitor?:Monitor;schema:1;available:boolean;stale:boolean;execution_enabled:false;account_verified:false;completed_at?:number;chain_observed_at?:number;archive?:string;sources?:Record<string,Source>;chain?:Quote[]};
const num=(v:unknown,d=2)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const stamp=(v:unknown)=>typeof v==='number'&&Number.isFinite(v)?new Date(v*1000).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'} )+' IST':'Unavailable';
function decode(v:unknown):Snapshot{
 if(!v||typeof v!=='object')throw new Error('Invalid research snapshot');
 const s=v as Snapshot;
 if(s.schema!==1||s.execution_enabled!==false||s.account_verified!==false||typeof s.available!=='boolean'||typeof s.stale!=='boolean'||(s.chain!==undefined&&(!Array.isArray(s.chain)||s.chain.length>2000)))throw new Error('Invalid research snapshot');
 return s;
}
export function OptionsResearch(){
 const [data,D]=React.useState<Snapshot|null>(null),[error,E]=React.useState('');
 const [asset,A]=React.useState<'BTC'|'ETH'>('BTC'),[expiry,X]=React.useState('all'),[kind,K]=React.useState('all'),[valid,V]=React.useState(true),[page,P]=React.useState(0);
 React.useEffect(()=>{
  let active=true;let c:AbortController|null=null;
  async function refresh(){c?.abort();c=new AbortController();try{
   const r=await fetch('/api/options/research',{credentials:'same-origin',cache:'no-store',signal:c.signal});
   if(!r.ok)throw new Error('Research snapshot unavailable');
   const s=decode(await r.json());if(active){D(s);E('')}
  }catch(e){if(active&&!(e instanceof DOMException&&e.name==='AbortError')){E('Research snapshot unavailable');D(null)}}}
  void refresh();const id=setInterval(refresh,60000);return()=>{active=false;c?.abort();clearInterval(id)};
 },[]);
 const monitor=data?.monitor;
 const evidence=data?.evidence?.execution_enabled===false&&data.evidence.autonomous_ready===false&&data.evidence.actual_profitability_verified===false?data.evidence:null;
 const qa=evidence?.qa,perf=evidence?.performance,research=evidence?.research;
 const pct=(v:unknown)=>typeof v==='number'&&Number.isFinite(v)?num(v*100,1)+'%':'—';
 const rows=(data?.chain??[]).filter(r=>r&&r.underlying===asset);
 const expiries=Array.from(new Set(rows.map(r=>r.expiry_code))).sort((a,b)=>(a.slice(4)+a.slice(2,4)+a.slice(0,2)).localeCompare(b.slice(4)+b.slice(2,4)+b.slice(0,2)));
 const filtered=rows.filter(r=>(expiry==='all'||r.expiry_code===expiry)&&(kind==='all'||r.option_type===kind)&&(!valid||r.valid_quote)).sort((a,b)=>(a.strike??0)-(b.strike??0)||a.option_type.localeCompare(b.option_type));
 const pages=Math.max(1,Math.ceil(filtered.length/25)),idx=Math.min(page,pages-1);
 return <section aria-label="Options research">
  <article><h2>Options research</h2><p>Public market research and separate demo account diagnostics. Autonomous execution disabled. No validated profitability or trade signals.</p><p role="status">{error||(!data?'Loading scanner data…':!data.available?'Scanner snapshot unavailable':data.stale?'Scanner snapshot stale':'Scanner snapshot available')}</p><small>Last scan: {stamp(data?.completed_at)}</small></article>
  <article aria-label="Demo account monitoring"><h3>Options demo account</h3>
  {monitor?.available&&!monitor.stale&&monitor.execution_enabled===false&&monitor.autonomous_ready===false?
   <><p>Main account •{monitor.account_suffix} · Delta India Demo · Read-only</p>
   <div className="options-source-grid"><article><h4>Available balance</h4><p>${num(monitor.available_usd)}</p></article><article><h4>Open positions</h4><p>{num(monitor.positions,0)}</p></article><article><h4>Pending orders</h4><p>{num(monitor.pending_orders,0)}</p></article><article><h4>Lifecycle records</h4><p>{num(monitor.lifecycle_events,0)}</p></article></div>
   <p role="status">{monitor.diagnostic_ready?'Operational diagnostics passed':'Operational diagnostics require review'} · {monitor.lifecycle_review?'Lifecycle review required':'No lifecycle review flagged'}</p>
   <p>Commissioning closure: {monitor.closure_reconciled?'Reconciled':'Not verified'}. Automated trading: disabled.</p><small>Last account check: {stamp(monitor.observed_at)}</small></>:
   <p role="status">Account monitoring {monitor?.stale?'stale or unavailable':'unavailable'}. Balance and position counts withheld.</p>}
  </article>
  <article><h3>Portfolio margin & QA</h3>{qa?<><p>Margin mode: {qa.margin_mode??'Unverified'} · Account mapping: {qa.account_mapping_verified?'Verified':'Unverified'}</p><p>{qa.diagnostic_ready?'Diagnostics healthy':'Diagnostics require review'} · Multi-leg exchange margin remains unverified.</p><small>QA: {stamp(qa.observed_at)} · Margin observation: {stamp(qa.margin_observed_at)}</small><div style={{overflowX:'auto'}}><table><thead><tr><th>Requirement</th><th>Evidence status</th></tr></thead><tbody>{Object.entries(qa.blockers).map(([k,v])=><tr key={k}><td>{({B1:'Margin mode and requirements',B2:'Multi-leg collateral',B3:'Closing reliability',B4:'Market data integrity',B5:'Position recovery',B6:'Account isolation',B7:'Runtime commissioning'} as Record<string,string>)[k]??k}</td><td>{v}</td></tr>)}</tbody></table></div></>:<p>QA evidence stale or unavailable.</p>}</article>
  <article><h3>Prospective strategy research</h3><p>Hypothetical expiry outcomes, not executed trades. Overlapping observations are not independent portfolio positions. Fees and fill assumptions remain unverified.</p>{perf?<><div className="options-source-grid"><article><h4>Observations</h4><p>{num(perf.overall.observations,0)}</p></article><article><h4>Settled</h4><p>{num(perf.overall.settled,0)}</p></article><article><h4>Pending</h4><p>{num(perf.overall.pending,0)}</p></article><article><h4>Hypothetical win rate</h4><p>{pct(perf.overall.hypothetical_win_rate)}</p></article></div><div style={{overflowX:'auto'}}><table><thead><tr>{['Strategy','Observed','Settled','Pending','Hyp. win rate','Hyp. profit factor'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{Object.entries(perf.by_strategy).map(([k,v])=><tr key={k}><td>{k.replace(/_/g,' ')}</td><td>{num(v.observations,0)}</td><td>{num(v.settled,0)}</td><td>{num(v.pending,0)}</td><td>{pct(v.hypothetical_win_rate)}</td><td>{num(v.profit_factor)}</td></tr>)}</tbody></table></div><small>{stamp(perf.observed_at)} · Forecast calibration: {perf.calibrated?'Reported calibrated':'Unverified'}</small></>:<p>Performance evidence stale or unavailable.</p>}</article>
  <article><h3>Volatility & regime intelligence</h3><p>Research forecasts using historical spot data, not trade recommendations.</p>{research?<><div className="options-source-grid">{Object.entries(research.market).map(([k,m])=><article key={k}><h4>{k}</h4><p>Regime: {m.regime.replace(/_/g,' ')}</p><p>24h forecast (annualized): {pct(m.forecast24)}</p><p>24h realized volatility (annualized): {pct(m.rv24)}</p><p>24h return: {pct(m.return24)}</p></article>)}</div><p>Evaluated candidates: {num(research.evaluated,0)} · Volatility expiry groups: {num(research.volatility_expiry_groups,0)}</p><small>{stamp(research.observed_at)}</small></>:<p>Research evidence stale or unavailable.</p>}</article>
  {data?.available&&<><div className="options-source-grid">{['production_public','demo_public'].map(k=>{const s=data.sources?.[k];return <article key={k}><h3>{k==='production_public'?'Production public market':'Demo public market'}</h3><p>Contracts: {num(s?.contracts,0)}</p><p>Two-sided quotes: {num(s?.valid_two_sided_quotes,0)} / {num(s?.contracts,0)}</p><small>{stamp(s?.received_at)}</small></article>})}</div>
  <article><h3>Option chain — production archive</h3><p>Snapshot: {stamp(data.chain_observed_at)}. Hourly archive, not streaming quotes. Exchange timestamp freshness and pricing units are not verified.</p>
  <div className="filters"><select aria-label="Underlying" value={asset} onChange={e=>{A(e.target.value as 'BTC'|'ETH');X('all');P(0)}}><option>BTC</option><option>ETH</option></select>
  <select aria-label="Expiry" value={expiry} onChange={e=>{X(e.target.value);P(0)}}><option value="all">All expiries</option>{expiries.map(x=><option key={x} value={x}>{x.slice(0,2)}/{x.slice(2,4)}/20{x.slice(4)}</option>)}</select>
  <select aria-label="Option type" value={kind} onChange={e=>{K(e.target.value);P(0)}}><option value="all">Calls and puts</option><option value="call_options">Calls</option><option value="put_options">Puts</option></select><label><input type="checkbox" checked={valid} onChange={e=>{V(e.target.checked);P(0)}}/> Two-sided quotes only</label></div>
  <div style={{overflowX:'auto'}}><table><thead><tr>{['Contract','Strike','Bid','Ask','IV (raw)','Delta','Gamma','Theta','Vega','OI'].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>{filtered.slice(idx*25,idx*25+25).map(r=><tr key={r.symbol}><td>{r.symbol}</td>{[r.strike,r.bid,r.ask,r.mark_vol_raw,r.delta,r.gamma,r.theta,r.vega,r.oi].map((v,i)=><td key={i}>{num(v,i===5?6:4)}</td>)}</tr>)}</tbody></table></div>
  {!filtered.length&&<p>No matching archived contracts.</p>}<div className="filters"><button disabled={idx===0} onClick={()=>P(idx-1)}>Previous</button><small>Page {idx+1} of {pages} · {filtered.length} contracts</small><button disabled={idx+1>=pages} onClick={()=>P(idx+1)}>Next</button></div>
  </article><article><h3>Research evidence</h3><p>Volatility, strategy, probability, historical replay and exit modules exist in the independent research branch. Historical profitability, calibrated forecasts and actual multi-leg margin remain unverified.</p><p>Detailed volatility surfaces and portfolio-level return metrics are not available in the current research export. No fabricated analytics are displayed.</p></article></>}
 </section>;
}
