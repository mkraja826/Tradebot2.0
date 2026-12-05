import {inRange,type DateRange} from './dateRange';
export type Account='BTC'|'GOLD';
export type Trade={account:Account;time:number;direction:string;net:number|null;status:string};
export type Ledger={trades:Trade[];coverage:DateRange|null;stale:boolean};
const obj=(v:unknown):Record<string,unknown>=>v!==null&&typeof v==='object'?v as Record<string,unknown>:{};
function numeric(v:unknown):number|null{if(typeof v!=='number'&&typeof v!=='string')return null;if(typeof v==='string'&&!v.trim())return null;const n=Number(v);return Number.isFinite(n)?n:null}
export function decodePerformance(raw:unknown):Ledger{
 const r=obj(raw);if(r.mode!=='read_only'||r.source!=='isolated_signed_broker_performance')throw new Error('Unexpected data source');
 const accounts=obj(r.accounts);const trades:Trade[]=[];
 for(const account of ['BTC','GOLD'] as const){const a=obj(accounts[account]);if(a.status!=='complete_broker_window')continue;
 for(const item of Array.isArray(a.trade_rows)?a.trade_rows:[]){const t=obj(item);const time=typeof t.time==='string'?Date.parse(t.time):NaN;if(!Number.isFinite(time))continue;
 const status=String(t.reconciliation_status??'unknown');trades.push({account,time,direction:String(t.direction??'unknown'),status,net:status==='broker_reconciled'&&t.is_net_realized_pnl===true?numeric(t.net_realized_pnl_usd):null});}}
 // Existing endpoint does not establish exact complete trade-row coverage.
 return {trades,coverage:null,stale:r.stale!==false};
}
export function summarize(ledger:Ledger,range:DateRange,account:Account|'Portfolio'){
 const rows=ledger.trades.filter(t=>(account==='Portfolio'||t.account===account)&&inRange(t.time,range));
 const verified=rows.filter((t):t is Trade&{net:number}=>t.net!==null);
 const wins=verified.filter(t=>t.net>0),losses=verified.filter(t=>t.net<0);
 const sum=(xs:typeof verified)=>xs.reduce((s,t)=>s+t.net,0);
 const complete=!ledger.stale&&ledger.coverage!==null&&ledger.coverage.start<=range.start&&ledger.coverage.endExclusive>=range.endExclusive;
 return {rows,verifiedCount:verified.length,unverifiedCount:rows.length-verified.length,complete,subsetNet:verified.length?sum(verified):null,subsetWinRate:verified.length?wins.length/verified.length*100:null,subsetProfitFactor:losses.length?sum(wins)/-sum(losses):null};
}
