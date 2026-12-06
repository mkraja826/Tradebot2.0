import React from 'react';

type Quote={symbol:string;underlying:'BTC'|'ETH';option_type:'call_options'|'put_options';expiry_code:string;strike:number|null;bid:number|null;ask:number|null;mark_vol_raw:number|null;delta:number|null;gamma:number|null;theta:number|null;vega:number|null;oi:number|null;valid_quote:boolean};
type Source={contracts:number|null;valid_two_sided_quotes:number|null;received_at:number|null};
type Snapshot={schema:1;available:boolean;stale:boolean;execution_enabled:false;account_verified:false;completed_at?:number;chain_observed_at?:number;archive?:string;sources?:Record<string,Source>;chain?:Quote[]};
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
 const rows=(data?.chain??[]).filter(r=>r&&r.underlying===asset);
 const expiries=Array.from(new Set(rows.map(r=>r.expiry_code))).sort((a,b)=>(a.slice(4)+a.slice(2,4)+a.slice(0,2)).localeCompare(b.slice(4)+b.slice(2,4)+b.slice(0,2)));
 const filtered=rows.filter(r=>(expiry==='all'||r.expiry_code===expiry)&&(kind==='all'||r.option_type===kind)&&(!valid||r.valid_quote)).sort((a,b)=>(a.strike??0)-(b.strike??0)||a.option_type.localeCompare(b.option_type));
 const pages=Math.max(1,Math.ceil(filtered.length/25)),idx=Math.min(page,pages-1);
 return <section aria-label="Options research">
  <article><h2>Options research</h2><p>Public market data only. Account not verified. Execution disabled. No validated profitability or trade signals.</p><p role="status">{error||(!data?'Loading scanner data…':!data.available?'Scanner snapshot unavailable':data.stale?'Scanner snapshot stale':'Scanner snapshot available')}</p><small>Last scan: {stamp(data?.completed_at)}</small></article>
  {data?.available&&<><div className="options-source-grid">{['production_public','demo_public'].map(k=>{const s=data.sources?.[k];return <article key={k}><h3>{k==='production_public'?'Production public market':'Demo public market'}</h3><p>Contracts: {num(s?.contracts,0)}</p><p>Two-sided quotes: {num(s?.valid_two_sided_quotes,0)} / {num(s?.contracts,0)}</p><small>{stamp(s?.received_at)}</small></article>})}</div>
  <article><h3>Option chain — production archive</h3><p>Snapshot: {stamp(data.chain_observed_at)}. Hourly archive, not streaming quotes. Exchange timestamp freshness and pricing units are not verified.</p>
  <div className="filters"><select aria-label="Underlying" value={asset} onChange={e=>{A(e.target.value as 'BTC'|'ETH');X('all');P(0)}}><option>BTC</option><option>ETH</option></select>
  <select aria-label="Expiry" value={expiry} onChange={e=>{X(e.target.value);P(0)}}><option value="all">All expiries</option>{expiries.map(x=><option key={x} value={x}>{x.slice(0,2)}/{x.slice(2,4)}/20{x.slice(4)}</option>)}</select>
  <select aria-label="Option type" value={kind} onChange={e=>{K(e.target.value);P(0)}}><option value="all">Calls and puts</option><option value="call_options">Calls</option><option value="put_options">Puts</option></select><label><input type="checkbox" checked={valid} onChange={e=>{V(e.target.checked);P(0)}}/> Two-sided quotes only</label></div>
  <div style={{overflowX:'auto'}}><table><thead><tr>{['Contract','Strike','Bid','Ask','IV (raw)','Delta','Gamma','Theta','Vega','OI'].map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>{filtered.slice(idx*25,idx*25+25).map(r=><tr key={r.symbol}><td>{r.symbol}</td>{[r.strike,r.bid,r.ask,r.mark_vol_raw,r.delta,r.gamma,r.theta,r.vega,r.oi].map((v,i)=><td key={i}>{num(v,i===5?6:4)}</td>)}</tr>)}</tbody></table></div>
  {!filtered.length&&<p>No matching archived contracts.</p>}<div className="filters"><button disabled={idx===0} onClick={()=>P(idx-1)}>Previous</button><small>Page {idx+1} of {pages} · {filtered.length} contracts</small><button disabled={idx+1>=pages} onClick={()=>P(idx+1)}>Next</button></div>
  </article><article><h3>Research evidence</h3><p>Volatility, strategy, probability, historical replay and exit modules exist in the independent research branch. Historical profitability, calibrated forecasts and account margin remain unverified.</p><p>Volatility surface and strategy-performance charts require validated research exports; no fabricated analytics are displayed.</p></article></>}
 </section>;
}
