import {useEffect,useMemo,useState} from 'react';
import {ResponsiveContainer,BarChart,Bar,XAxis,YAxis,Tooltip,LineChart,Line,CartesianGrid} from 'recharts';
import {ObservedPerformance} from './ObservedPerformance';
import {AdvancedAnalytics} from './AdvancedAnalytics';
import {fetchLedger} from './domain/api';
import {summarize,type Ledger,type Account} from './domain/ledger';
import type {DateRange} from './domain/dateRange';
const money=(n:number|null)=>n===null?'—':(n<0?'−$':'+$')+Math.abs(n).toFixed(2);
function SignedPerformance({range,account,page}:{range:DateRange;account:Account|'Portfolio';page:string}){
 const [ledger,L]=useState<Ledger|null>(null),[error,E]=useState(''),[query,Q]=useState(''),[sort,S]=useState(false),[offset,O]=useState(0);
 useEffect(()=>{let active=true;let timer:ReturnType<typeof setTimeout>;const controller=new AbortController();async function poll(){try{const data=await fetchLedger(controller.signal);if(active){L(data);E('')}}catch{if(active)E('Broker connection unavailable')}finally{if(active)timer=setTimeout(poll,15000)}}void poll();return()=>{active=false;controller.abort();clearTimeout(timer)}},[]);
 useEffect(()=>O(0),[query,account,range.start,range.endExclusive,sort]);
 const stats=useMemo(()=>ledger?summarize(ledger,range,account):null,[ledger,range,account]);
 const rows=useMemo(()=>[...(stats?.rows??[])].filter(t=>(t.account+' '+t.direction+' '+t.status).toLowerCase().includes(query.toLowerCase())).sort((a,b)=>sort?a.time-b.time:b.time-a.time),[stats,query,sort]);
 const series=useMemo(()=>{const days=new Map<string,number>();for(const t of stats?.rows??[]){if(t.net===null)continue;const d=new Date(t.time+19800000).toISOString().slice(0,10);days.set(d,(days.get(d)??0)+t.net)}let total=0;return [...days].sort(([a],[b])=>a.localeCompare(b)).map(([day,net])=>({day,net,cumulative:total+=net}))},[stats]);
 function download(){const csv=['account,time,direction,status,verified_net_usd',...rows.map(t=>[t.account,new Date(t.time).toISOString(),t.direction,t.status,t.net??''].map(v=>'"'+String(v).replace(/"/g,'""').replace(/^[=+@-]/,"'$&")+'"').join(','))].join('\n');const url=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));const a=document.createElement('a');a.href=url;a.download='recover-verified-trades.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
 if(error)return <article role="alert">{error}. Financial values withheld.</article>;
 if(!ledger||!stats)return <article role="status">Loading signed broker history…</article>;
 if(ledger.stale)return <article role="status">Signed broker history is stale. Financial values withheld.</article>;
 return <section className="performance"><article><p>{stats.complete?'Complete range':'Partial or unverified historical coverage — verified subset only'}</p><div className="metrics">{[['Verified net P&L',money(stats.subsetNet)],['Verified win rate',stats.subsetWinRate===null?'—':stats.subsetWinRate.toFixed(1)+'%'],['Verified profit factor',stats.subsetProfitFactor?.toFixed(2)??'—'],['Verified trades',stats.verifiedCount],['Unverified rows',stats.unverifiedCount]].map(([k,v])=><article key={k}><small>{k}</small><h2>{v}</h2></article>)}</div></article>{page!=='Trade History'&&<div className="chart-grid">{['Daily verified P&L','Cumulative verified P&L (not equity)'].map((title,i)=><article key={title}><h3>{title}</h3>{series.length?<ResponsiveContainer width="100%" height={240}>{i===0?<BarChart data={series}><CartesianGrid stroke="#64748b33"/><XAxis dataKey="day"/><YAxis/><Tooltip/><Bar dataKey="net" fill="#3b82f6"/></BarChart>:<LineChart data={series}><CartesianGrid stroke="#64748b33"/><XAxis dataKey="day"/><YAxis/><Tooltip/><Line dataKey="cumulative" stroke="#8b5cf6" dot={false}/></LineChart>}</ResponsiveContainer>:<p>No verified results in range.</p>}</article>)}</div>}{page==='Analytics'&&<AdvancedAnalytics rows={stats.rows}/>}<article><h3>Trade history</h3><div className="filters"><input aria-label="Search trades" placeholder="Search trades" value={query} onChange={e=>Q(e.target.value)}/><button onClick={()=>S(!sort)}>{sort?'Oldest first':'Newest first'}</button><button onClick={download}>Export CSV</button></div>{rows.slice(offset,offset+20).map((t,i)=><details key={offset+i}><summary>{t.account} · {t.direction} · {new Date(t.time).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})} · {money(t.net)}</summary><p>{t.status}</p></details>)}{!rows.length&&<p>No matching records.</p>}<div className="filters"><button disabled={!offset} onClick={()=>O(Math.max(0,offset-20))}>Previous</button><span>{rows.length?offset+1:0}–{Math.min(offset+20,rows.length)} of {rows.length}</span><button disabled={offset+20>=rows.length} onClick={()=>O(offset+20)}>Next</button></div></article></section>
}

export function Performance(props:{range:DateRange;account:Account|'Portfolio';page:string}){
 return <ObservedPerformance {...props} fallback={<SignedPerformance {...props}/>}/>;
}
