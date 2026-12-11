import {STRATEGIES,type Policy,type Report,type ModeRequest,type Range} from '../StrategyControlCentre';

const ids=STRATEGIES.map(([id])=>id);
const modes=['enabled','shadow','paused'];
const decimal=(x:unknown)=>x===null||(typeof x==='string'&&x.length<=80&&/^-?(?:\d+(?:\.\d+)?)(?:[eE][+-]?\d+)?$/.test(x)&&Number.isFinite(Number(x)));
export function policyValue(x:unknown):Policy{
 const p=x as Policy;
 if(!p||p.version!=='gold-v22-policy.1'||!Number.isSafeInteger(p.revision)||p.revision<0||!p.modes||
    Object.keys(p.modes).sort().join()!==[...ids].sort().join()||ids.some(id=>!modes.includes(p.modes[id])))throw Error('Invalid policy');
 return p;
}
export function reportValue(x:unknown,range:Range,mode:'executed'|'shadow'):Report{
 const r=x as Report;
 if(!r||r.symbol!=='XAUTUSD'||r.environment!=='demo'||r.currency!=='USD'||r.mode!==mode||
    r.start!==range.start||r.end!==range.end||r.execution_effect!=='none'||!Array.isArray(r.warnings)||
    !r.warnings.every(w=>typeof w==='string')||!['warning','none'].includes(r.severity)||!decimal(r.verified_net_pnl)||!r.strategies)throw Error('Invalid report');
 for(const id of [...ids,'historical_or_unknown'] as const){
  const m=r.strategies[id];
  if(!m||[m.closed_episodes,m.verified,m.unknown,m.wins,m.losses,m.breakeven].some(n=>!Number.isSafeInteger(n)||n<0)||
     m.verified+m.unknown!==m.closed_episodes||m.wins+m.losses+m.breakeven!==m.verified||
     [m.verified_net_pnl,m.win_rate,m.gross_pnl,m.fees,m.funding,m.profit_factor,m.expectancy,m.maximum_drawdown].some(n=>!decimal(n))||
     (m.win_rate!==null&&(Number(m.win_rate)<0||Number(m.win_rate)>1)))throw Error('Invalid metrics');
 }
 return r;
}
async function request(path:string,init?:RequestInit){
 const r=await fetch('/api/gold/strategies'+path,{...init,credentials:'same-origin',cache:'no-store'});
 const value=await r.json();
 if(!r.ok)throw Error(value.error??'Strategy API unavailable');
 return value;
}
export async function loadPolicy(signal?:AbortSignal){
 const r=await request('',{signal});
 if(r.symbol!=='XAUTUSD'||r.environment!=='demo'||typeof r.csrf!=='string'||!/^[a-f0-9]{64}$/.test(r.csrf)||
    !Number.isSafeInteger(r.observed_at)||Math.abs(Date.now()/1000-r.observed_at)>30)throw Error('Unverified policy response');
 return {...r,policy:policyValue(r.policy)} as {policy:Policy;csrf:string;observed_at:number;read_only:boolean};
}
export async function saveMode(change:ModeRequest,csrf:string){
 const r=await request('/policy',{method:'POST',headers:{'Content-Type':'application/json','X-Nexus-Storage-CSRF':csrf},body:JSON.stringify(change)});
 const p=policyValue(r.policy);
 if(r.confirmed!==true||p.modes[change.family]!==change.mode||p.revision<change.expected_revision)throw Error('Update not confirmed');
 const readback=await loadPolicy();
 if(readback.policy.revision!==p.revision||readback.policy.modes[change.family]!==change.mode)throw Error('Policy changed; refresh');
 return readback;
}
export async function loadReport(range:Range,mode:'executed'|'shadow',signal?:AbortSignal){
 return reportValue(await request('/analytics?'+new URLSearchParams({start:String(range.start),end:String(range.end),mode}),{signal}),range,mode);
}
export type Audit={revision:number;actor:string;family:string;previous:string;current:string;changed_at:string};
export async function loadAudit(signal?:AbortSignal):Promise<Audit[]>{
 const r=await request('/history',{signal});
 if(!Array.isArray(r.audit)||r.audit.length>100||r.audit.some((a:Audit)=>!Number.isSafeInteger(a.revision)||typeof a.actor!=='string'||!ids.includes(a.family as typeof ids[number])||!modes.includes(a.current)))throw Error('Audit unavailable');
 return r.audit;
}
