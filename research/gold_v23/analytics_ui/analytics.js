"use strict";
const endpoint="/api/gold/v23/analytics";
const names={mark_trend_pullback:"Trend Pullback",mark_swing_continuation:"Swing Continuation",mark_structure_breakout:"Structure Breakout",mark_volatility_expansion:"Volatility Expansion",mark_vwap_mean_reversion:"VWAP Mean Reversion",mark_opening_range_breakout:"Opening Range Breakout"};
const $=id=>document.getElementById(id), usd=new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}), tz="Asia/Kolkata";
const money=v=>v==null?"—":usd.format(v), pct=v=>v==null?"—":(v*100).toFixed(1)+"%", num=v=>v==null?"—":v.toFixed(2);
function el(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n}
function dateString(epoch){return new Date(epoch*1000+19800000).toISOString().slice(0,10)}
function preset(days){const today=dateString(Date.now()/1000);$("end").value=today;$("start").value=dateString(Date.parse(today+"T00:00:00+05:30")/1000-(days-1)*86400)}
for(const [key,name] of Object.entries(names)){const opt=el("option",name);opt.value=key;$("family").append(opt)}
function color(n,v){if(v!=null&&v!==0)n.classList.add(v>0?"positive":"negative")}
function card(label,value,v){const n=el("article");n.append(el("span",label));const s=el("strong",value);color(s,v);n.append(s);return n}
function table(id,headers,rows){const t=el("table"),head=el("thead"),hr=el("tr");for(const h of headers){const th=el("th",h);th.scope="col";hr.append(th)}head.append(hr);t.append(head);const body=el("tbody");for(const values of rows){const r=el("tr");for(const v of values)r.append(el("td",String(v)));body.append(r)}t.append(body);$(id).replaceChildren(t);if(!rows.length)$(id).append(el("p","No recorded trades for this selection."))}
const pf=r=>r.profit_factor==null?(r.profit_factor_status==="no_losses"?"N/A (no losses)":"—"):num(r.profit_factor);
function plot(rows){const root=$("daily");root.replaceChildren();if(!rows.length){root.append(el("p","No recorded daily results."));return}
 const ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg");svg.setAttribute("viewBox","0 0 700 140");svg.setAttribute("role","img");svg.setAttribute("aria-label","Daily recorded net P&L bars");
 const extent=Math.max(1,...rows.map(r=>Math.abs(r.net_usd))), width=650/rows.length;
 function line(tag,attrs){const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));svg.append(n);return n}
 line("line",{x1:25,x2:675,y1:70,y2:70,stroke:"#888"});
 rows.forEach((r,i)=>{const h=Math.abs(r.net_usd)/extent*55;const bar=line("rect",{x:25+i*width,y:r.net_usd>=0?70-h:70,width:Math.max(.5,width*.8),height:Math.max(.5,h),fill:r.net_usd>=0?"#70dca0":"#f59494"});const title=document.createElementNS(ns,"title");title.textContent=dateString(r.day_start)+" "+money(r.net_usd);bar.append(title)});
 root.append(svg,el("p",dateString(rows[0].day_start)+" – "+dateString(rows[rows.length-1].day_start)+" · Recorded days only"));
}
function clear(){for(const id of ["warnings","totals","daily","strategies","retention","regimes"])$(id).replaceChildren()}
function render(d){clear();const t=d.totals;
 $("status").textContent=(d.status==="no_records"?"No recorded closed trades":d.status==="warnings"?"Analytics available with warnings":"Recorded closed-trade analytics")+" · "+new Date(d.as_of*1000).toLocaleString("en-IN",{timeZone:tz})+" IST";
 for(const w of d.warnings)$("warnings").append(el("p",w.code.replaceAll("_"," ")+" · "+w.count+" record(s) · warning only"));
 if(d.skipped_records)$("warnings").append(el("p",d.skipped_records+" invalid records excluded from this report."));
 $("totals").append(card("Closed trades",t.trades),card("Net P&L",money(t.net_usd),t.net_usd),card("Gross P&L",money(t.gross_usd),t.gross_usd),card("Trading fees",money(t.fees_usd)),card("Funding paid (signed)",money(t.funding_usd)),card("Win rate",pct(t.win_rate)),card("Profit factor",pf(t)),card("Profit capture",pct(t.capture_fraction)),card("Quote coverage",pct(t.quote_coverage)));
 plot(d.daily);
 table("strategies",["Strategy","Trades","W / L / BE","Win rate","Net P&L","Gross P&L","Entry fees","Exit fees","Funding","Profit factor"],d.strategies.map(r=>[names[r.family],r.trades,r.wins+" / "+r.losses+" / "+r.breakevens,pct(r.win_rate),money(r.net_usd),money(r.gross_usd),money(r.entry_fees_usd),money(r.exit_fees_usd),money(r.funding_usd),pf(r)]));
 table("retention",["Strategy","Avg MFE","Avg MAE","Avg net R","Positive peaks","Capture","Giveback","Quote coverage","Loss classifications"],d.strategies.map(r=>[names[r.family],money(r.mean_mfe_usd),money(r.mean_mae_usd),num(r.mean_net_r),r.positive_peak_trades,pct(r.capture_fraction),money(r.giveback_usd),pct(r.quote_coverage),Object.entries(r.loss_counts).map(([k,v])=>k.replaceAll("_"," ")+": "+v).join("; ")||"—"]));
 table("regimes",["Strategy","Entry regime","Trades","Win rate","Net P&L","Fees","Profit factor","Capture"],d.regimes.map(r=>[names[r.family],r.regime,r.trades,pct(r.win_rate),money(r.net_usd),money(r.fees_usd),pf(r),pct(r.capture_fraction)]));
}
let busy=false;
async function load(){if(busy)return;busy=true;document.querySelectorAll("form button,form input,form select").forEach(x=>x.disabled=true);clear();$("status").textContent="Loading…";
 try{const start=Date.parse($("start").value+"T00:00:00+05:30")/1000,end=Date.parse($("end").value+"T00:00:00+05:30")/1000+86400;
 if(!Number.isFinite(start)||!Number.isFinite(end)||start>=end||end-start>366*86400)throw Error("Choose a valid date range of up to 366 days.");
 const q=new URLSearchParams({start:String(start),end:String(end)});for(const k of ["family","regime"])if($(k).value)q.set(k,$(k).value);
 const response=await fetch(endpoint+"?"+q,{credentials:"same-origin",cache:"no-store"});
 if(!response.ok)throw Error(response.status===403?"Existing dashboard login/PIN session required.":response.status===400?"Invalid date or strategy filter.":"Analytics unavailable. Warning only; no trading change.");
 render(await response.json());
 }catch(e){clear();$("status").textContent=e.message}
 finally{busy=false;document.querySelectorAll("form button,form input,form select").forEach(x=>x.disabled=false)}
}
$("filters").addEventListener("submit",e=>{e.preventDefault();load()});$("week").addEventListener("click",()=>{preset(7);load()});$("month").addEventListener("click",()=>{preset(30);load()});preset(7);load();

