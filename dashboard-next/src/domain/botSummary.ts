import {openPnl,summarizeObserved,type Episode} from './observedResults';
import type {DateRange} from './dateRange';
type Execution={status?:string;observed_at?:number;position_count?:number|null;open_order_count?:number|null;positions?:{unrealized_pnl?:number|null}[]};
export type OverviewReport={source:string;mode:string;is_mock:boolean;wallet_generated_at?:number;accounts?:Record<string,{execution?:Execution|null;wallet?:{equity_usd?:number|null}|null;observed_history?:{basis:string;observed_at?:number;history_complete_reported?:boolean;episodes:Episode[]}|null}>};
export type HealthReport={source:string;available:boolean;stale:boolean;generated?:number;services?:{unit:string;status:string}[]};
export function freshAt(time:unknown,limit:number,now:number):boolean{return typeof time==='number'&&Number.isFinite(time)&&now-time<=limit&&now-time>=-30}
export function botSummary(report:OverviewReport|null,health:HealthReport|null,key:string,range:DateRange,now:number){
 const trusted=report?.source==='existing_dashboard_exports'&&report.mode==='read_only'&&report.is_mock===false;
 const a=trusted?report.accounts?.[key]:null;
 const execution=a?.execution&&freshAt(a.execution.observed_at,110,now)?a.execution:null;
 const h=a?.observed_history;
 const history=h&&h.basis==='observed_open_time_episodes_not_official_fire_cohorts'&&freshAt(h.observed_at,420,now)&&Array.isArray(h.episodes)?h:null;
 const stats=history?summarizeObserved(history.episodes,range):null;
 const healthValid=health?.source==='sanitized_vm_health'&&health.available===true&&health.stale===false&&freshAt(health.generated,130,now);
 const unit=key==='BTC'?'recover-btc-v3-demo.service':'recover-gold-v2-mark-demo.service';
 const process=healthValid?health.services?.find(s=>s.unit===unit)?.status:null;
 const blocked=!!execution?.status&&/unavailable|blocked|halt|error|failed/i.test(execution.status);
 const status=execution?.status;
 const readiness=!execution?'Unknown · fresh observation unavailable':blocked?'Needs attention':status==='entry_conditions'?'Checking entry conditions':'Readiness unconfirmed';
 const number=(v:unknown)=>typeof v==='number'&&Number.isFinite(v)?v:null;
 const count=(v:unknown)=>number(v)!==null&&Number.isInteger(v)&&Number(v)>=0?Number(v):null;
 return {stats,coverage:history?history.history_complete_reported===true?'Reported complete':'Partial history':'History unavailable',
  net:stats?.net??null,open:openPnl(execution),positions:count(execution?.position_count),orders:count(execution?.open_order_count),
  equity:trusted&&freshAt(report.wallet_generated_at,420,now)?number(a?.wallet?.equity_usd):null,
  observedAt:execution?.observed_at,readiness,blocked,status:status?.replaceAll('_',' ')??'Unavailable',
  process:process==='running'?'Running':process==='failed'?'Failed':process==='inactive'?'Stopped':'Unknown'};
}
