// The statement period and policy belong to one immutable account observation.
const families = ['mark_trend_pullback','mark_swing_continuation','mark_structure_breakout',
 'mark_volatility_expansion','mark_vwap_mean_reversion','mark_opening_range_breakout']
export type Report = Record<string,any>
export function decode(s:Report,now=Date.now()/1000){
 if(s?.schema!=='recover.gold.reporting.2'||s.symbol!=='XAUTUSD'||s.environment!=='delta_india_demo'
  ||s.execution_effect!=='none'||s.release?.commit!=='942cf713d4eee8f834127dde661b970022a0006a'
  ||s.release?.manifest!=='f6ddd5eb582c4bfe96a18d3ec6f313c52ca6ab19f5e07bebb2c40342cbfa87b0'||!Number.isSafeInteger(s.as_of)
  ||now-s.as_of>60||s.as_of>now+5||!Array.isArray(s.trades)||!Array.isArray(s.decisions)
  ||!Number.isSafeInteger(s.policy_revision)||!s.modes||Object.keys(s.modes).length!==6
  ||!families.every(k=>['enabled','disabled','shadow'].includes(s.modes[k]))
  ||!s.snapshot_id?.match(/^[a-f0-9]{64}$/)||s.performance?.closed!==s.trades.length
  ||(s.runtime_fresh&&(!s.release.verified||!Number.isFinite(s.observed_at)||now-s.observed_at>60||s.observed_at>now+5)))
   throw Error('Invalid or stale reporting snapshot')
 const episodes=s.trades.map((t:Report)=>{
   if(!families.includes(t.family)||t.accounting!=='verified_as_observed'||
     ![t.closed_at,t.net_usd,t.gross_usd,t.fees_usd,t.funding_usd].every(Number.isFinite)
     ||Math.abs(t.gross_usd-t.fees_usd-t.funding_usd-t.net_usd)>1e-7)throw Error('Unverified exit')
   return {closed:t.closed_at,opened:t.entry_at,entry_price:t.entry_price,strategy:t.family,
    direction:t.side===1?'Long':t.side===-1?'Short':null,quantity:t.contracts,gross_pnl:t.gross_usd,
    fees:t.fees_usd,funding:t.funding_usd,net_usd:t.net_usd,pnl_check:t.accounting,time_source:t.time_source??'exchange'}
 })
 const strategies=families.map(strategy=>{
   const stats=s.strategies[strategy],results=episodes.filter((t:Report)=>t.strategy===strategy)
   const scanner=s.decisions.find((e:Report)=>e.family===strategy)
   let equity=0,peak=0,loss=0,profit=0,dd=0
   for(const row of results){const n=row.net_usd;equity+=n;peak=Math.max(peak,equity);dd=Math.max(dd,peak-equity);loss+=Math.max(-n,0);profit+=Math.max(n,0)}
   return {strategy,policy_mode:s.modes[strategy],scanner_fresh:s.scanner_fresh,scanner_observed:!!scanner,
    scanner_reason:scanner?.reason??scanner?.status,closed_trades:stats.closed,wins:stats.wins,
    win_rate_pct:stats.closed?stats.wins*100/stats.closed:null,net_pnl:stats.net_usd,fees:stats.fees_usd,
    profit_factor:loss?profit/loss:null,drawdown:results.length?dd:null}
 })
 const a=s.account,p=s.position,q=s.signed_contracts,w=s.wallet
 const positions=q===null?null:q===0?[]:[{quantity:q,entry_price:p?.entry_fill,mark_price:s.quote?.mark,unrealized_pnl:a.unrealized_gross_usd}]
 const execution={observed_at:a.observed_at,status:s.controller,positions,position_count:positions?.length,
  open_order_count:s.orders.count,protective_orders:s.orders.legs,protection_reported:s.orders.status}
 const wallet=w?{...w,observed_at:typeof w.observed_at==='string'?Date.parse(w.observed_at)/1000:w.observed_at,
  commission_postings_usd:w.posting_totals_usd?.commission,funding_postings_usd:w.posting_totals_usd?.funding}:null
 const overview={accounts:{GOLD:{symbol:s.symbol,status:a.observed_at?'connected':'unknown',broker_checked_at:a.observed_at?new Date(a.observed_at*1000).toISOString():null,
  net_equity:a.equity_usd,execution,wallet,observed_history:{episodes}}}}
 const intelligence={available:s.runtime_fresh,scan_fresh:s.scanner_fresh,scan:s.decisions,scan_utc:s.scan_utc,
  runtime:{execution_enabled:s.execution_enabled,controller:{status:s.controller}},management:s.management,
  strategy_performance:{policy_revision:s.policy_revision,trades:episodes,strategies,warnings:s.warnings},
  adaptive_history:{basis:'execution journal',events:s.movements.map((m:Report)=>({...m,created:new Date(m.at*1000).toISOString(),
    requested_trigger:m.proposed_stop??m.proposed_target}))}}
 return {overview,intelligence,report:s}
}
export async function readReport(signal:AbortSignal){
 const r=await fetch('/api/gold/v23/reporting',{credentials:'same-origin',cache:'no-store',signal})
 if(!r.ok) throw Error('Reporting HTTP '+r.status)
 return decode(await r.json())
}
