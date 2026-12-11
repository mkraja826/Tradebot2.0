import {useEffect,useState,type ReactNode} from 'react';
import {ResponsiveContainer,BarChart,Bar,Cell,XAxis,YAxis,Tooltip,LineChart,Line,PieChart,Pie,CartesianGrid,ReferenceLine} from 'recharts';
import {motion,useReducedMotion} from 'framer-motion';
import type {DateRange} from './domain/dateRange';
import type {Account} from './domain/ledger';
import {money,outcome,openPnl,summarizeObserved,type Episode} from './domain/observedResults';

type History={basis:string;history_complete_reported:boolean;observed_at?:number;duplicates_excluded?:number;conflicting_records?:number;episodes:Episode[]};
type Execution={observed_at?:number;position_count?:number|null;positions?:{unrealized_pnl?:number|null}[]}|null;
type Report={mode:string;source:string;is_mock:boolean;stale:boolean;accounts:Record<string,{observed_history?:History|null;execution?:Execution}>};
const localTime=(t:number)=>new Date(t*1000).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'});
const held=(t:Episode)=>{const s=Math.round(t.closed-t.opened);return s>=3600?Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m':s>=60?Math.floor(s/60)+'m '+s%60+'s':s+'s'};
const tones:Record<string,string>={Win:'positive',Loss:'negative','Break-even':'neutral','Unverified':'uncertain'};
const costLabel=(t:Episode)=>t.pnl_check==='inconsistent'?'Amount withheld: gross − fees does not match net':t.pnl_check==='conflicting_duplicate'?'Amount withheld: conflicting source records':t.gross_pnl!=null&&t.fees!=null&&t.net_before_funding!=null?'Gross − fees matches reported net':'Fee breakdown unavailable; reported net only';
const precise=(v:number|null|undefined)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('en-US',{minimumFractionDigits:6,maximumFractionDigits:8})+' USD':'Unavailable';
function Amount({value,signed=false}:{value:number|null|undefined;signed?:boolean}){return <span className="precise-amount" tabIndex={0} title={precise(value)} aria-label={money(value,signed)+'; additional precision '+precise(value)}>{money(value,signed)}</span>}
const historyFresh=(h:History|null|undefined):h is History=>!!h&&h.basis==='observed_open_time_episodes_not_official_fire_cohorts'&&Array.isArray(h.episodes)&&typeof h.observed_at==='number'&&Number.isFinite(h.observed_at)&&Date.now()/1000-h.observed_at<=420&&Date.now()/1000-h.observed_at>=-30;
const tip={background:'var(--panel)',border:'1px solid var(--border)',borderRadius:12,color:'var(--text)'};

export function ObservedPerformance({range,account,page,fallback}:{range:DateRange;account:Account|'Portfolio';page:string;fallback:ReactNode}){
 const reduced=useReducedMotion();
 const [detail,Detail]=useState('BTC');
 const [report,R]=useState<Report|null>(null),[state,S]=useState('loading'),[query,Q]=useState(''),[oldest,O]=useState(false),[filter,Filter]=useState('All outcomes');
 useEffect(()=>{
  let active=true;let timer:ReturnType<typeof setTimeout>;const ctl=new AbortController();
  async function poll(){try{
   const res=await fetch('/api/isolated/overview',{cache:'no-store',credentials:'same-origin',signal:ctl.signal});
   if(!res.ok)throw Error();const r=await res.json() as Report;if(!active)return;
   if(r.source==='isolated_child_accounts'&&r.mode==='read_only'){S('fallback');return}
   if(r.source!=='existing_dashboard_exports'||r.mode!=='read_only'||r.is_mock!==false)throw Error();
   // Each source is independently freshness-gated by the server. A stale wallet
   // must not erase fresh history, and stale history is never supplied.
   R(r);S('ready');
  }catch{if(active){R(null);S('error')}}finally{if(active)timer=setTimeout(poll,15000)}}
  void poll();return()=>{active=false;ctl.abort();clearTimeout(timer)};
 },[]);
 if(state==='fallback')return <>{fallback}</>;
 if(state!=='ready'||!report)return <article role="status">{state==='loading'?'Loading closed-trade results…':'Trade results unavailable. Profit and outcomes are unknown.'}</article>;
 const keys=account==='Portfolio'?[detail]:[account];
 return <section className="performance">{account==='Portfolio'&&<div className="account-comparison" aria-label="Account comparison">{['BTC','GOLD'].map(k=>{const h=report.accounts?.[k]?.observed_history,s=historyFresh(h)?summarizeObserved(h.episodes,range):null;return <button key={k} className={detail===k?'selected':''} aria-pressed={detail===k} onClick={()=>Detail(k)}><span>{k==='BTC'?'Bitcoin':'Gold'} · net closed P&amp;L</span><strong className={s?.net==null?'':s.net<0?'negative':'positive'}>{money(s?.net,true)}</strong><small>{s?s.wins+(s.wins===1?' win · ':' wins · ')+s.losses+(s.losses===1?' loss · ':' losses · ')+s.unknown+' unverified':'Fresh history unavailable'}</small><small>{historyFresh(h)?h.history_complete_reported?'Journal reports complete history':'Partial history · observed subset':'Coverage unavailable'}</small><b>{detail===k?'Viewing details':'View details →'}</b></button>})}</div>}{keys.map(k=>{
  const h=report.accounts?.[k]?.observed_history;
  if(!historyFresh(h))return <article key={k}><h3>{k==='BTC'?'Bitcoin':'Gold'} closed-trade results</h3><p>Fresh trade history is unavailable. This does not mean profit is zero or that no trades occurred.</p></article>;
  const s=summarizeObserved(h.episodes,range);
  const execution=report.accounts?.[k]?.execution;
  const live=typeof execution?.observed_at==='number'&&Date.now()/1000-execution.observed_at<=110&&Date.now()/1000-execution.observed_at>=-30?openPnl(execution):null;
  const outcomes=[{name:'Win',value:s.wins,color:'#34d399'},{name:'Loss',value:s.losses,color:'#fb7185'},{name:'Break-even',value:s.even,color:'#60a5fa'},{name:'Unverified',value:s.unknown,color:'#94a3b8'}];
  const shown=s.rows.filter(t=>t.direction.toLowerCase().includes(query.toLowerCase())&&(filter==='All outcomes'||outcome(t)===filter)).sort((a,b)=>oldest?a.closed-b.closed:b.closed-a.closed);
  const days=s.series.filter(d=>d.net!==null);
  function download(){
   const csv=['account,opened_utc,closed_utc,direction,gross_usd,fees_signed_cost_usd,net_before_funding_usd,outcome,cost_check',...shown.map(t=>[k,new Date(t.opened*1000).toISOString(),new Date(t.closed*1000).toISOString(),t.direction,t.gross_pnl??'',t.fees??'',t.net_before_funding??'',outcome(t),t.pnl_check??'cost_details_unavailable'].join(','))].join('\n');
   const url=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));const a=document.createElement('a');a.href=url;a.download=k+'-observed-closed-results.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <motion.article key={k} className="results-panel" initial={{opacity:0,y:12}} animate={{opacity:1,y:0}} transition={{duration:reduced?0:.3}}>
   <div className="section-heading"><div><span className="eyebrow">{k==='BTC'?'BITCOIN · BTCUSD':'GOLD · XAUTUSD'} · USD</span><h2>Closed-trade profit & outcomes</h2></div><span className={'coverage-badge '+(!h.history_complete_reported?'partial':'')}>{h.history_complete_reported?'Journal reports complete history':'Partial history · observed subset'}</span></div>
   <p className="period-basis"><b>Closed in the selected dates</b> · IST · Entries before December 1 are excluded.</p>
   <div className="profit-equation" aria-label="Closed profit breakdown">
    <div><small>Gross closed P&amp;L</small><strong><Amount value={s.gross} signed/></strong><span>Known groups · before fees</span></div><b className="equation-sign">+</b>
    <div><small>Fee / rebate impact</small><strong><Amount value={s.fees===null?null:-s.fees} signed/></strong><span>Already included in net</span></div><b className="equation-sign">=</b>
    <div className={'net-result '+(s.net===null?'uncertain':s.net<0?'negative':s.net>0?'positive':'neutral')}><small>Net closed P&amp;L</small><strong><Amount value={s.net} signed/></strong><span>Before funding · known results only</span></div>
   </div>
   <p className="rounding-note">Display amounts are rounded independently. Hover or focus an amount for more precision; trade details include the higher-precision breakdown.</p><div className="result-context"><span>{s.completeCosts?'Gross − fees matches net for all '+s.known.length+' known groups.':s.costCount+' of '+s.known.length+' known groups have a full cost breakdown; incomplete breakdown withheld.'}</span><span>Funding not reconciled · not official strategy profit</span></div>
   <div className="stat-grid result-stats">
    {[{label:'Closed trade groups',value:String(s.rows.length),note:s.known.length+' known · '+s.unknown+' unverified'},
      {label:'Win rate',value:s.winRate===null?'—':s.winRate.toFixed(1)+'%',note:s.wins+' winning / '+s.known.length+' known outcomes'},
      {label:'Average closed result',value:money(s.average,true),note:'Known net results only'},
      {label:'Open P&L right now',value:money(live,true),note:'Current snapshot · excluded from closed profit'}].map(v=><div className="stat-card" key={v.label}><small>{v.label}</small><strong>{v.value}</strong><p>{v.note}</p></div>)}
   </div>
   {s.unknown>0&&<div className="result-caution">{s.unknown} unverified {s.unknown===1?'group is':'groups are'} excluded from profit and win rate. Missing results are not counted as zero.</div>}
   {(h.duplicates_excluded??0)>0&&<p className="result-caution">{h.duplicates_excluded} duplicate source records excluded. Conflicting amounts, if any, are withheld.</p>}
   {page!=='Trade History'&&<>
    <div className="visual-grid">
     <div className="chart-tile"><h3>Trade outcomes</h3><p>Counts of grouped closed trades. Win rate excludes unverified outcomes.</p>
      {s.rows.length?<><div className="donut-wrap" role="img" aria-label={outcomes.map(o=>o.value+' '+o.name).join(', ')}><ResponsiveContainer width="100%" height={230}><PieChart><Pie data={outcomes.filter(o=>o.value>0)} dataKey="value" nameKey="name" innerRadius={72} outerRadius={96} paddingAngle={3} stroke="none" isAnimationActive={!reduced} animationDuration={650}>{outcomes.filter(o=>o.value>0).map(o=><Cell key={o.name} fill={o.color}/>)}</Pie><Tooltip contentStyle={tip}/></PieChart></ResponsiveContainer><div className="donut-center"><strong>{s.winRate===null?'—':s.winRate.toFixed(1)+'%'}</strong><small>of known outcomes</small></div></div><div className="chart-legend">{outcomes.map(o=><div key={o.name}><i style={{background:o.color}}/><span>{o.name}</span><strong>{o.value}</strong></div>)}</div></>:<p>No observed groups closed in these dates. This is not proof of no trading activity.</p>}
     </div>
     <div className="chart-tile"><h3>Winning vs losing P&amp;L</h3><p>Sum of known net gains and losses, before funding.</p><div className="gain-loss-summary"><div><small>Winning groups</small><strong className="positive">{s.known.length?money(s.gain,true):'—'}</strong></div><div><small>Losing groups</small><strong className="negative">{s.known.length?money(s.loss,true):'—'}</strong></div></div>
      {s.known.length>0&&<ResponsiveContainer width="100%" height={150}><BarChart layout="vertical" data={[{name:'Gains',amount:s.gain},{name:'Losses',amount:s.loss}]} margin={{left:0,right:12}}><XAxis type="number" tickFormatter={v=>money(Number(v))} stroke="var(--muted)" fontSize={11}/><YAxis dataKey="name" type="category" width={48} stroke="var(--muted)" fontSize={11}/><Tooltip contentStyle={tip} formatter={v=>money(typeof v==='number'?v:null,true)}/><Bar dataKey="amount" name="Net result" radius={[0,5,5,0]} isAnimationActive={!reduced}><Cell fill="#34d399"/><Cell fill="#fb7185"/></Bar></BarChart></ResponsiveContainer>}
      <div className="insight-row"><span>Best closed group <b>{money(s.best,true)}</b></span><span>Worst closed group <b>{money(s.worst,true)}</b></span></div>
     </div>
    </div>
    <div className="visual-grid profit-history">
     <div className="chart-tile"><h3>Daily net closed P&amp;L</h3><p>By closing date in IST. Missing results are not filled with zero.</p>{days.length?<ResponsiveContainer width="100%" height={230}><BarChart data={s.series}><CartesianGrid vertical={false} stroke="var(--border)"/><XAxis dataKey="day" tickFormatter={d=>d.slice(5)} stroke="var(--muted)" fontSize={11}/><YAxis stroke="var(--muted)" width={48} fontSize={11}/><ReferenceLine y={0} stroke="var(--muted)"/><Tooltip contentStyle={tip} formatter={v=>[money(typeof v==='number'?v:null,true),'Net before funding']}/><Bar dataKey="net" radius={[4,4,0,0]} isAnimationActive={!reduced}>{s.series.map(d=><Cell key={d.day} fill={d.net===null?'#94a3b8':d.net<0?'#fb7185':d.net>0?'#34d399':'#60a5fa'}/>)}</Bar></BarChart></ResponsiveContainer>:<p>No known closed results to plot.</p>}</div>
     <div className="chart-tile"><h3>Cumulative closed result</h3><p>Known results inside this selection. This is not account equity.</p>{days.length?<ResponsiveContainer width="100%" height={230}><LineChart data={s.series}><CartesianGrid vertical={false} stroke="var(--border)"/><XAxis dataKey="day" tickFormatter={d=>d.slice(5)} stroke="var(--muted)" fontSize={11}/><YAxis stroke="var(--muted)" width={48} fontSize={11}/><ReferenceLine y={0} stroke="var(--muted)"/><Tooltip contentStyle={tip} formatter={v=>[money(typeof v==='number'?v:null,true),'Known cumulative net']}/><Line type="stepAfter" dataKey="cumulative" stroke="#818cf8" strokeWidth={3} dot={{r:4}} connectNulls={false} isAnimationActive={!reduced}/></LineChart></ResponsiveContainer>:<p>No known closed results to plot.</p>}</div>
    </div>
    {s.rows.length>0&&<><h3>Latest outcomes in this selection</h3><div className="outcome-ribbon">{[...s.rows].reverse().slice(0,6).map((t,i)=><div className={'outcome-tile '+tones[outcome(t)]} key={i}><span className="outcome-pill">{outcome(t)}</span><strong>{money(t.net_before_funding,true)}</strong><small>{t.direction} · {localTime(t.closed)}</small></div>)}</div></>}
   </>}
   <details className="method-note"><summary>How profit is calculated</summary><p>Net closed P&amp;L is the sum of the available source-reported net results, already including trading fees. Gross minus fees is checked when all three amounts are available; inconsistent or conflicting results are withheld. Fees are never deducted twice. Account-wide fee/funding postings can include open positions and are not added again. Funding, opening equity and full wallet reconciliation remain unavailable. Missing values are not zero. Amounts are rounded only for display, with extra precision for sub-cent values.</p><p>Win rate = wins ÷ (wins + losses + break-even groups). Unverified outcomes are excluded. Period selection uses closing time. Only groups entered from December 1, 2026, 00:00 IST are eligible; earlier experimental/carry-in positions are excluded. A group can contain multiple matched fills and is not a count of individual orders. History observed: {h.observed_at?localTime(h.observed_at)+' IST':'Unavailable'}. Profit numbers update immediately; animations do not count through intermediate amounts.</p></details>
   <details className="trade-list" open={page==='Trade History'}><summary>Explore {s.rows.length} closed trade groups</summary><p>These filters affect the list and CSV only; summary statistics cover the full selected period.</p><div className="filters"><select aria-label="Trade outcome" value={filter} onChange={e=>Filter(e.target.value)}>{['All outcomes','Win','Loss','Break-even','Unverified'].map(o=><option key={o}>{o}</option>)}</select><input aria-label="Search direction" value={query} onChange={e=>Q(e.target.value)} placeholder="Long or short"/><button onClick={()=>O(!oldest)}>{oldest?'Oldest first':'Newest first'}</button><button onClick={download}>Export visible results CSV</button></div>
    {shown.map((t,i)=><details key={i} className="closed-trade"><summary className="trade-row"><span className={'outcome-pill '+tones[outcome(t)]}>{outcome(t)}</span><span><small>Direction</small>{t.direction}<small className="mobile-trade-date">{new Date(t.closed*1000).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'})} IST</small></span><span><small>Closed · IST</small>{localTime(t.closed)}</span><span><small>Held</small>{held(t)}</span><span><small>Entry</small>{money(t.entry_price)}</span><span><small>Fee / rebate</small>{money(t.fees===null?null:-t.fees,true)}</span><strong className={tones[outcome(t)]}><small>Net · before funding</small>{money(t.net_before_funding,true)}</strong></summary><div className="trade-amounts"><span>Gross <b><Amount value={t.gross_pnl} signed/></b></span><span>Fee / rebate impact <b><Amount value={t.fees===null?null:-t.fees} signed/></b></span><span>Net before funding <b><Amount value={t.net_before_funding} signed/></b></span></div><p>{costLabel(t)} · amounts above are rounded for display.</p><details className="precision-details"><summary>Higher-precision amounts · USD</summary><dl><div><dt>Gross</dt><dd>{precise(t.gross_pnl)}</dd></div><div><dt>Fee / rebate impact</dt><dd>{precise(t.fees===null?null:-t.fees)}</dd></div><div><dt>Net before funding</dt><dd>{precise(t.net_before_funding)}</dd></div></dl></details><p>Opened: {localTime(t.opened)} IST · Closed: {localTime(t.closed)} IST · Held {held(t)}</p><p>Entry price: {money(t.entry_price)} · Exit price: unavailable from this export · Reported quantity: {t.quantity??'Unavailable'} (source units; no base-asset conversion assumed)</p></details>)}
    {!shown.length&&<p>No matching groups. Unknown profit is never substituted with zero.</p>}
   </details>
  </motion.article>;
 })}</section>;
}
