(function(){
'use strict';
const status=document.getElementById('currentExecutionStatus'), root=document.getElementById('currentExecutionMarkets'), note=document.getElementById('currentExecutionNote');
if(!root||!status)return;
function el(tag,value,parent){const n=document.createElement(tag);if(value!==undefined)n.textContent=String(value);if(parent)parent.appendChild(n);return n;}
function show(v){return v===null||v===undefined?'Unavailable':String(v);}
function date(v){return v?new Date(v*1000).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'Unavailable';}
function table(parent,heads,rows){const wrap=el('div',undefined,parent);wrap.className='current-table-wrap';const t=el('table',undefined,wrap);t.className='current-table';const h=el('tr',undefined,el('thead',undefined,t));heads.forEach(x=>el('th',x,h));const body=el('tbody',undefined,t);rows.forEach(row=>{const tr=el('tr',undefined,body);row.forEach(x=>el('td',show(x),tr));});}
function renderStrategy(d){
 const wrap=document.getElementById('strategyCurrentMarkets'),status=document.getElementById('strategyCurrentStatus');
 if(!wrap||!status)return;
 const open=new Set(Array.from(wrap.querySelectorAll('details[open]')).map(x=>x.dataset.key));
 wrap.replaceChildren();
 const v=x=>typeof x==='number'?String(Math.round(x*10000)/10000):x===null||x===undefined?'Unavailable':String(x);
 const age=t=>typeof t==='number'?Math.round(Date.now()/1000-t):null;
 const fresh=t=>{const a=age(t);return a!==null&&a>=-5&&a<=90;};
 const details=(r,key,title)=>{const e=el('details',undefined,r);e.dataset.key=key;e.open=open.has(key);el('summary',title,e);return e;};
 status.textContent=d.stale?'Reporting feed stale':'Read-only strategy feed';
 for(const m of d.markets||[]){
  const q=m.strategy_diagnostics||{},r=el('section',undefined,wrap);r.className='panel';
  el('h3',m.symbol+' — '+(q.engine||'Strategy diagnostics'),r);
  if(d.stale||q.status!=='observed'){el('p','Strategy observation unavailable or stale.',r);continue;}
  const f=fresh(q.updated_at);el('p',(f?'Current controller':'Stale controller')+' · '+date(q.updated_at)+' IST',r);
  el('p',q.basis,r);
  if(m.symbol==='BTCUSD'){
   table(r,['Engine state','Decision','Strategy','Coverage %','Bullish score','Bearish score'],[[v(q.engine_status),v(q.decision),v(q.strategy),v(q.weighted_coverage),v(q.bullish_score),v(q.bearish_score)]]);
   el('p','Failed conditions: '+((q.failed_conditions||[]).join(', ')||'None recorded'),r);
   el('p','Blockers: '+((q.blockers||[]).join(', ')||'None recorded')+' · Cooldown: '+v(q.cooldown_remaining),r);
   table(r,['Market data feature','Status','Reason'],(q.features||[]).map(x=>[x.feature,v(x.status),v(x.reason)]));
   el('p','Provider: '+v(q.market_data?.provider)+' · Stream active: '+v(q.market_data?.stream_active)+' · Exchange completeness verified: '+v(q.market_data?.exchange_completeness_verified),r);
  }else{
   const c=q.current_controller||{};table(r,['Controller','Execution','Management','Post-entry observation'],[[v(c.status),v(c.execution_status),v(c.management_status),v(c.post_entry_observation)]]);
   const s=q.scan;if(!s)continue;
   const scanAge=age(s.finished);el('p','Last recorded bar scan: '+date(s.finished)+' IST · '+(scanAge===null?'Unknown age':scanAge+' seconds old')+' · historical scan, not a live entry signal',r);
   const k=s.scoring||{};table(r,['Scan data','Eligible at scan','Direction','Reason','Long score','Short score'],[[v(s.data_status),v(k.eligible),v(k.selected_direction),v(k.reason),v(k.directions?.LONG?.score),v(k.directions?.SHORT?.score)]]);
   el('p','Candidates: '+((s.candidates||[]).map(x=>x.join(' / ')).join(', ')||'None recorded')+' · Data blockers: '+((s.data_blockers||[]).join(', ')||'None recorded'),r);
   table(r,['Frame','RSI','ADX','ATR','Structure'],(s.features||[]).map(x=>[x.seconds/60+'m',v(x.rsi14),v(x.adx),v(x.atr),v(x.structure)]));
   for(const rule of s.rules||[]){const x=details(r,rule.side+rule.strategy,rule.side+' · '+rule.strategy+' — '+rule.conditions.filter(c=>c.passed===true).length+'/'+rule.conditions.length+' passed');table(x,['Condition','Observed','Operator','Threshold','Result'],rule.conditions.map(c=>[c.name,v(c.value),v(c.operator),v(c.threshold),c.passed===true?'Pass':c.passed===false?'Fail':'Unknown']));}
  }
 }
}
function renderCurrentViews(d){
 const fresh=d.stale===false&&Date.now()/1000-d.generated<=90;
 const header=document.getElementById('currentHeaderStatus');if(header)header.textContent=fresh?'Current reporting feed':'Current reporting unavailable';
 const names=['Live','History','Performance','Health'];
 const val=x=>x===null||x===undefined?'Unavailable':typeof x==='number'?String(Math.round(x*10000)/10000):String(x);
 const money=x=>x==null?'Unavailable':Number(x).toFixed(2);
 for(const name of names){
  const root=document.getElementById('current'+name+'Markets');if(!root)continue;
  root.replaceChildren();
  if(!fresh){el('p','Current feed unavailable or stale. No current values asserted.',root);continue;}
  for(const m of d.markets||[]){
   const r=el('section',undefined,root);r.className='current-engine-card';
   el('h3',m.engine+' · '+m.symbol,r);
   if(!m.available){el('p','Source unavailable.',r);continue;}
   const observed=m.position_observed_at??m.observed_at,age=Date.now()/1000-observed;
   const positionFresh=Number.isFinite(observed)&&age>=-5&&age<=180&&Array.isArray(m.positions)&&m.positions.length===m.position_count;
   const w=m.wallet_report||{},p=m.performance||{};
   if(name==='Live'){
    el('p',positionFresh?'Observed '+date(observed)+' IST':'Position evidence unavailable or stale',r);
    if(positionFresh){el('p','Open positions: '+m.position_count+' · Active orders: '+val(m.open_order_count)+' · '+val(m.protection),r);
     if(m.positions.length)table(r,['Signed contracts','Entry','Mark','Unrealised P&L'],m.positions.map(x=>[x.quantity,x.entry_price,x.mark_price,x.unrealized_pnl]));
     if(m.legs?.length)table(r,['Protection leg','Trigger','Reduce only'],m.legs.map(x=>[x.type,x.trigger,x.reduce_only]));
    }
    if(w.status==='signed_wallet_and_postings_observed')table(r,['Equity USD','Available USD','Observed IST'],[[money(w.equity_usd),money(w.available_balance_usd),new Date(w.observed_at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})]]);
   }else if(name==='History'){
    el('p','Recorded December fills: '+m.fills.length+' · '+(m.history_complete?'Journal collection complete since cutoff':'Bounded journal evidence'),r);
    table(r,['Time IST','Type','Side','Contracts','Price','Fee USD'],m.fills.slice().reverse().map(x=>[date(x.time),x.kind,x.side,x.quantity,x.price,x.commission_usd]));
    el('h4','Matched closed positions',r);table(r,['Closed IST','Direction','Contracts','Net USD before funding','Carry-in'],(p.episodes||[]).slice().reverse().map(x=>[date(x.closed),x.direction,x.quantity,money(x.net_before_funding),x.carry_in?'Yes':'No']));
   }else if(name==='Performance'){
    table(r,['Closed','Wins','Losses','Win rate %','Net before funding USD','Profit factor','Closed P&L drawdown USD'],[[p.closed_count,p.wins,p.losses,money(p.win_rate_pct),money(p.net_before_funding),money(p.profit_factor),money(p.closed_pnl_drawdown)]]);
    table(r,['Close date IST','Closed','Net USD'],(p.daily||[]).map(x=>[x.date,x.trades,money(x.net)]));
    if(w.status==='signed_wallet_and_postings_observed'){
      el('p','Wallet posted cash flow since Dec 1 (not additive to closed-position profit): '+money(w.net_posted_trading_cashflow_usd)+' USD',r);
      table(r,['Posting type','USD','Count'],Object.entries(w.posting_totals_usd||{}).map(([k,v])=>[k,money(v),w.posting_counts[k]]));
    }else el('p','Wallet evidence unavailable.',r);
    el('p','Opening equity unverified. Closed-P&L drawdown is not equity drawdown.',r);
   }else{
    const q=m.strategy_diagnostics||{},qa=Date.now()/1000-q.updated_at,controllerFresh=Number.isFinite(q.updated_at)&&qa>=-5&&qa<=90;
    table(r,['Diagnostic','Observation'],[['Engine observation',controllerFresh?'Recent':'Unavailable or stale'],['Controller status',controllerFresh?val(q.engine_status??q.current_controller?.status):'Unavailable'],['Decision',controllerFresh?val(q.decision??q.current_controller?.execution_status):'Unavailable'],['Position evidence',positionFresh?'Recent':'Unavailable or stale'],['Wallet',w.status==='signed_wallet_and_postings_observed'?'Authenticated observation':'Unavailable or stale'],['Market data stream',val(q.market_data?.stream_active)],['Failed conditions',(q.failed_conditions||[]).join(', ')||'None recorded / unavailable'],['Source',m.source]]);
    el('p','Recent observations do not guarantee execution readiness.',r);
   }
  }
 }
}
async function refresh(){
 try{
 const r=await fetch('/api/current-execution',{cache:'no-store'});if(!r.ok)throw Error('Unavailable');const d=await r.json();renderStrategy(d);renderCurrentViews(d);root.replaceChildren();
 const stale=d.stale||Date.now()/1000-d.generated>90;status.textContent=stale?'STALE':'Current journal feed';
 note.textContent='Exported '+date(d.generated)+' IST. Separate demo subaccounts; fill counts are not completed trades. Closed-position results shown before funding; wallet ledger and account return remain unverified.';
 if(stale){el('p','Current feed stale; no current figures asserted.',root);return;}
 for(const m of d.markets){
 const section=el('section',undefined,root);section.className='current-engine-card';
 el('h3',m.engine+' · '+m.symbol,section);
 if(!m.available){el('p','Source unavailable — no current figures asserted.',section);continue;}
 const age=Date.now()/1000-(m.observed_at||0), fresh=!stale&&age>=-30&&age<=90;el('p',(fresh?'Current engine observation':'STALE ENGINE OBSERVATION')+' · '+date(m.observed_at)+' IST · '+m.source,section);
 el('p','Engine state: '+show(m.status)+' | Decision: '+show(m.decision)+' | Protection: '+show(m.protection),section);
 el('p','Recorded fills since Dec 1: '+m.fills.length+' | Positions: '+show(m.position_count)+' | Active orders: '+show(m.open_order_count),section);
 el('p','History: '+(m.history_complete?'journal reports complete collection since cutoff':'bounded observed evidence; completeness not established')+' · '+m.pnl_status,section);
 if(m.positions&&m.positions.length)table(section,['Signed contracts','Entry','Mark','Unrealised P&L'],m.positions.map(p=>[p.quantity,p.entry_price,p.mark_price,p.unrealized_pnl]));
 if(m.legs&&m.legs.length)table(section,['Protection leg','Trigger','Reduce only'],m.legs.map(l=>[l.type,l.trigger,l.reduce_only]));
 if(m.wallet_report){
 const w=m.wallet_report;
 el('h4','Authenticated wallet report · USD',section);
 if(w.status==='signed_wallet_and_postings_observed'){
 table(section,['Equity','Wallet balance','Available balance','December posted trading cash flow'],[[w.equity_usd,w.wallet_balance_usd,w.available_balance_usd,w.net_posted_trading_cashflow_usd]]);
 table(section,['Posting type','Total USD','Count'],Object.entries(w.posting_totals_usd).map(([k,v])=>[k,v,w.posting_counts[k]]));
 el('p','Wallet observed '+new Date(w.observed_at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})+' IST. Opening equity is not independently verified; posting totals are not account returns.',section);
 }else el('p','Wallet evidence unavailable or stale; no balance asserted.',section);
 }
 if(m.performance){
 const p=m.performance;const n=v=>v==null?'Unavailable':Number(v).toFixed(2);
 el('h4','December closed-position performance · USD',section);
 el('p',p.basis,section);
 table(section,['Closed','Wins','Losses','Win rate %','Gross','Fees','Net before funding','Profit factor','Closed P&L drawdown'],[[p.closed_count,p.wins,p.losses,n(p.win_rate_pct),n(p.gross_pnl),n(p.fees),n(p.net_before_funding),n(p.profit_factor),n(p.closed_pnl_drawdown)]]);
 const daily=el('details',undefined,section);el('summary','Daily closed results (IST)',daily);table(daily,['Date','Closed','Net USD'],p.daily.map(x=>[x.date,x.trades,n(x.net)]));
 const trades=el('details',undefined,section);el('summary','Matched closed positions',trades);table(trades,['Closed IST','Direction','Contracts','Net USD','Carry-in','Exit'],p.episodes.slice().reverse().map(x=>[date(x.closed),x.direction,x.quantity,n(x.net_before_funding),x.carry_in?'Yes':'No',x.exit_reason]));
 el('p','Authenticated wallet postings are reported separately; opening equity and equity drawdown not reconciled. Closed-P&L drawdown is not equity drawdown.',section);
 }
 const details=el('details',undefined,section);el('summary','Recorded fills ('+m.fills.length+')',details);
 table(details,['Time IST','Side','Price','Contracts','Fee USD'],m.fills.slice().reverse().map(f=>[date(f.time),f.side,f.price,f.quantity,f.commission_usd]));
 if(m.episodes){const q=el('details',undefined,section);el('summary','Execution episodes ('+m.episodes.length+')',q);table(q,['Signal time IST','Side','Latest observed status'],m.episodes.slice().reverse().map(e=>[date(e.time),e.side,e.status]));}
 }
 }catch(e){renderCurrentViews({stale:true,markets:[]});const sw=document.getElementById('strategyCurrentMarkets'),ss=document.getElementById('strategyCurrentStatus');if(sw)sw.replaceChildren();if(ss)ss.textContent='Unavailable';status.textContent='UNAVAILABLE';root.replaceChildren();note.textContent='Current journal connection unavailable. Legacy data below is historical, not current.';}
}
refresh();setInterval(refresh,15000);
})();
