import React,{useEffect,useState} from 'react';
import {Evidence} from './Evidence';
import {createRoot} from 'react-dom/client';
import {LayoutDashboard,CandlestickChart,Brain,Cpu,ChartNoAxesCombined,Wallet,Settings,RefreshCw} from 'lucide-react';
import {readEndpoint} from './api';
import {readReport,type Report} from './report';
import {Policy} from './Policy';
import './styles.css';
import {AccountPanel,Terminal} from './Terminal';
import {Intelligence} from './Intelligence';
import {Finance} from './Finance';
import {Control} from './Control';
import {PinLogin} from './PinLogin';
import {Archive} from './Archive';
import {Scanner} from './Scanner';
export const pages=[
 {id:'overview',title:'Overview',icon:LayoutDashboard,sections:['Account equity','Available margin','Net P&L','Engine status'],feeds:['overview','execution','performance']},
 {id:'terminal',title:'Trading Terminal',icon:CandlestickChart,sections:['XAUTUSD chart','Open positions','Open orders','Protective orders'],feeds:['overview','execution']},
 {id:'strategies',title:'Strategies',icon:Brain,sections:['Strategy performance','Win rates','Entry intelligence','Strategy controls'],feeds:['overview','execution','performance','intelligence']},
 {id:'intelligence',title:'Engine Intelligence',icon:Cpu,sections:['Market scanner','Adaptive stop loss','Take profit','Decision history'],feeds:['overview','execution','intelligence']},
 {id:'analytics',title:'Analytics',icon:ChartNoAxesCombined,sections:['Equity curve','Drawdown','Trade journal','Performance breakdown'],feeds:['intelligence','overview','performance']},
 {id:'wallet',title:'Wallet',icon:Wallet,sections:['Wallet balance','Margin','Transactions','Funding and fees'],feeds:['overview','performance']},
 {id:'control',title:'Control Centre',icon:Settings,sections:['System health','Autonomous status','Account settings','Security'],feeds:['health','overview','execution','intelligence']}
] as const;
type Feed={state:'loading'|'received'|'unavailable';at?:string};
function App(){
 const [page,setPage]=useState<string>(()=>location.hash.slice(1)||'overview');
 const [feeds,setFeeds]=useState<Record<string,Feed>>({});
 const [refresh,setRefresh]=useState(0);
 const [data,setData]=useState<Record<string,unknown>>({});
 const active=pages.find(p=>p.id===page)||pages[0];
 useEffect(()=>{const fn=()=>setPage(location.hash.slice(1)||'overview');window.addEventListener('hashchange',fn);return()=>window.removeEventListener('hashchange',fn)},[]);
 useEffect(()=>{
  const c=new AbortController();let running=false;let expires:ReturnType<typeof setTimeout>;
  setData({});setFeeds({});
  const load=async()=>{
   if(running)return;running=true
   try{
    const [bundle,health]=await Promise.all([readReport(c.signal),active.id==='control'?readEndpoint('health',c.signal).catch(()=>null):null])
    if(!c.signal.aborted){
     clearTimeout(expires);expires=setTimeout(()=>{setData({});setFeeds({report:{state:'unavailable'}})},Math.max(0,(Math.min(bundle.report.as_of,bundle.report.observed_at??bundle.report.as_of)+60)*1000-Date.now()));setData({...bundle,health})
     setFeeds({report:{state:'received',at:bundle.report.as_of_utc},health:{state:health?'received':'unavailable'}})
    }
   }catch{if(!c.signal.aborted){setData({});setFeeds({report:{state:'unavailable'}})}}
   finally{running=false}
  }
  void load();const t=setInterval(load,15000)
  return ()=>{c.abort();clearInterval(t);clearTimeout(expires)}
 },[active.id,refresh])
 return <Page active={active} data={data} feeds={feeds} refresh={()=>setRefresh(x=>x+1)}/>
}
export function Page({active,data,feeds,refresh}:{active:typeof pages[number];data:Record<string,unknown>;feeds:Record<string,Feed>;refresh:()=>void}){
 const s=data.report as Report|undefined
 return <div className="shell"><aside><div className="brand"><b>R</b><span>RECOVER<small>GOLD TRADING</small></span></div><nav>{pages.map(p=><a key={p.id} href={'#'+p.id} aria-current={active.id===p.id?'page':undefined}><p.icon size={19}/><span>{p.title}</span></a>)}</nav></aside><main><header><div><small>RECOVER / XAUTUSD</small><h1>{active.title}</h1></div><div className="actions"><span className="demo">DEMO</span><button aria-label="Refresh data" onClick={refresh}><RefreshCw size={18}/></button></div></header><p className="notice" role="status">{s?<>
 {s.release.version??'Engine unverified'} · {s.controller??'No current observation'} · {s.position_state} · {s.performance.closed} closed · Net {s.performance.net_usd?.toFixed(2)??'—'} USD · Fees {s.performance.fees_usd?.toFixed(2)??'—'} USD · {s.pending} pending · {s.as_of_utc}
 </>:feeds.report?.state==='unavailable'?'Report unavailable or expired. Refresh or sign in again.':'Checking authenticated report…'}</p>
 {s&&active.id==='strategies'&&<Policy s={s}/>}
 {s&&active.id==='intelligence'&&<Evidence e={s.evidence}/>}
 {s&&active.id==='strategies'&&<section><h2>Historical shadow books · separate from executed trades</h2>
 <p>{s.shadow?'Last bar '+new Date(s.shadow.bar*1000).toISOString()+' · '+(s.shadow.active?'Active at observation':'Inactive'):'Unavailable'}</p>
 {Object.entries(s.shadow?.books??{}).map(([k,v])=><p key={k}>{k} · {(v as Report).closed} simulated closures · cash {(v as Report).cash}</p>)}</section>}{active.id==='terminal'?<Terminal data={data.overview}/>:active.id==='overview'?<AccountPanel data={data.overview}/>:active.id==='strategies'||active.id==='intelligence'?<><Intelligence data={data.overview} intelligence={data.intelligence} strategies={active.id==='strategies'}/><Scanner data={data.intelligence}/></>:active.id==='analytics'||active.id==='wallet'?<Finance data={data.overview} intelligence={data.intelligence} wallet={active.id==='wallet'}/>:active.id==='control'?<Control data={data.health} overview={data.overview} intelligence={data.intelligence}/>:null}{s&&['strategies','analytics'].includes(active.id)&&<Archive data={s.archive}/>}<section className="sources">{s&&<p>Snapshot {s.snapshot_id.slice(0,12)} · Execution journal since 1 Dec 2026 IST · Policy {s.policy_revision}</p>}<h2>Data connections</h2>{(active.id==='control'?['report','health']:['report']).map(f=><div className="feed" key={f}><span>{f}</span><span>{feeds[f]?.state||'loading'} {feeds[f]?.at||''}</span></div>)}</section></main></div>
}
function AuthenticatedDashboard(){
 const [state,setState]=useState<'loading'|'setup'|'login'|'ready'|'change'|'error'>('loading');
 const check=async()=>{try{const r=await fetch('/api/pin/status',{credentials:'same-origin',cache:'no-store'});if(!r.ok)throw Error();const d=await r.json();setState(d.authenticated?'ready':d.configured?'login':'setup')}catch{setState('error')}};
 useEffect(()=>{void check()},[]);
 useEffect(()=>{if(state!=='ready')return;const t=setInterval(check,30000);return()=>clearInterval(t)},[state]);
 if(state==='loading')return <div className="pin-screen">Checking secure session…</div>;
 if(state==='error')return <div className="pin-screen"><button onClick={check}>Authentication unavailable — retry</button></div>;
 if(state!=='ready')return <PinLogin key={state} mode={state} onSuccess={check}/>;
 return <><div className="security-actions"><button onClick={()=>setState('change')}>Change PIN</button><button onClick={async()=>{try{const r=await fetch('/api/pin/logout',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}'});if(!r.ok)throw Error();setState('login')}catch{setState('error')}}}>Lock dashboard</button></div><App/></>
}
if(typeof document!=='undefined')createRoot(document.getElementById('root')!).render(<AuthenticatedDashboard/>);
