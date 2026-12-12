import type {DateRange} from './dateRange';
export type Episode={opened:number;closed:number;direction:string;net_before_funding:number|null;gross_pnl?:number|null;fees:number|null;quantity:number|null;entry_price:number|null;pnl_check?:string};
export const INCEPTION=1796063400000;
const numeric=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
export function preciseSum(values:number[]):number{let sum=0,correction=0;for(const x of values){const next=sum+x;correction+=Math.abs(sum)>=Math.abs(x)?(sum-next)+x:(x-next)+sum;sum=next}return sum+correction}
export function money(value:number|null|undefined,signed=false):string{
 if(!numeric(value))return '—';
 if(value!==0&&Math.abs(value)<.0001)return (value<0?'−':signed?'+':'')+'<$0.0001';
 const result=Math.abs(value).toLocaleString('en-US',{style:'currency',currency:'USD',minimumFractionDigits:2,maximumFractionDigits:value!==0&&Math.abs(value)<.01?4:2});
 return (value<0?'−':signed&&value>0?'+':'')+result;
}
export function outcome(t:Episode):'Win'|'Loss'|'Break-even'|'Unverified'{const n=t.net_before_funding;return !numeric(n)?'Unverified':n>0?'Win':n<0?'Loss':'Break-even'}
export function summarizeObserved(episodes:Episode[],range:DateRange){
 const rows=episodes.filter(t=>numeric(t.opened)&&numeric(t.closed)&&t.opened*1000>=INCEPTION&&t.closed>=t.opened&&t.closed*1000>=range.start&&t.closed*1000<range.endExclusive).map(t=>{
  if(t.pnl_check==='inconsistent'||t.pnl_check==='conflicting_duplicate')return {...t,net_before_funding:null};
  if(numeric(t.gross_pnl)&&numeric(t.fees)&&numeric(t.net_before_funding)&&Math.abs(t.gross_pnl-t.fees-t.net_before_funding)>Math.max(1e-8,Number.EPSILON*8*Math.max(1,Math.abs(t.gross_pnl),Math.abs(t.fees),Math.abs(t.net_before_funding))))return {...t,net_before_funding:null,pnl_check:'inconsistent'};
  return t;
 }).sort((a,b)=>a.closed-b.closed);
 const known=rows.filter(t=>numeric(t.net_before_funding));
 const wins=known.filter(t=>t.net_before_funding!>0),losses=known.filter(t=>t.net_before_funding!<0),even=known.length-wins.length-losses.length;
 const costRows=known.filter(t=>numeric(t.gross_pnl)&&numeric(t.fees));
 const completeCosts=known.length>0&&costRows.length===known.length;
 const net=known.length?preciseSum(known.map(t=>t.net_before_funding!)):null;
 const gain=wins.length?preciseSum(wins.map(t=>t.net_before_funding!)):0,loss=losses.length?preciseSum(losses.map(t=>t.net_before_funding!)):0;
 const daily=new Map<string,Episode[]>();for(const t of rows){const day=new Date(t.closed*1000+19800000).toISOString().slice(0,10);daily.set(day,[...(daily.get(day)??[]),t])}
 const accumulated:number[]=[];const series=[...daily].sort(([a],[b])=>a.localeCompare(b)).map(([day,all])=>{const valid=all.filter(t=>numeric(t.net_before_funding));const value=valid.length?preciseSum(valid.map(t=>t.net_before_funding!)):null;accumulated.push(...valid.map(t=>t.net_before_funding!));return {day,net:value,cumulative:value===null?null:preciseSum(accumulated),known:valid.length,unknown:all.length-valid.length}});
 return {rows,known,wins:wins.length,losses:losses.length,even,unknown:rows.length-known.length,net,gain,loss,
  winRate:known.length?wins.length/known.length*100:null,average:net===null?null:net/known.length,
  gross:completeCosts?preciseSum(costRows.map(t=>t.gross_pnl!)):null,fees:completeCosts?preciseSum(costRows.map(t=>t.fees!)):null,
  completeCosts,costCount:costRows.length,best:known.length?Math.max(...known.map(t=>t.net_before_funding!)):null,worst:known.length?Math.min(...known.map(t=>t.net_before_funding!)):null,
  profitFactor:losses.length?gain/-loss:null,series};
}
export function openPnl(execution:{position_count?:number|null;positions?:{unrealized_pnl?:number|null}[]}|null|undefined):number|null{
 if(execution?.position_count===0)return !execution.positions?.length?0:null;
 if(!numeric(execution?.position_count)||!Number.isInteger(execution.position_count)||execution.position_count<=0||execution.positions?.length!==execution.position_count||!execution.positions.every(p=>numeric(p.unrealized_pnl)))return null;
 return preciseSum(execution.positions.map(p=>p.unrealized_pnl!));
}
