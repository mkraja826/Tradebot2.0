"use strict";
const $=id=>document.getElementById(id), names={mark_trend_pullback:"Trend Pullback",mark_swing_continuation:"Swing Continuation",mark_structure_breakout:"Structure Breakout",mark_volatility_expansion:"Volatility Expansion",mark_vwap_mean_reversion:"VWAP Mean Reversion",mark_opening_range_breakout:"Opening Range Breakout"};
const epoch=Date.parse("2026-12-01T00:00:00+05:30")/1000, prefix="/api/gold/v23/strategies";
let policy=null,csrf=null,busy=false,lastRuntime=null;
const money=x=>typeof x==="number"&&Number.isFinite(x)?new Intl.NumberFormat("en-IN",{style:"currency",currency:"USD",maximumFractionDigits:2}).format(x):"Unavailable";
const numeric=x=>typeof x==="number"&&Number.isFinite(x)?x.toFixed(2):"Unavailable";
const pct=x=>typeof x==="number"&&Number.isFinite(x)?(x*100).toFixed(1)+"%":"Unavailable";
const date=x=>typeof x==="number"?new Date(x*1000).toLocaleString("en-IN",{timeZone:"Asia/Kolkata"}):"Unavailable";
function node(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=String(text);return n}
async function read(path,options={}){const r=await fetch(path,{credentials:"same-origin",cache:"no-store",...options});const d=await r.json();if(!r.ok){const e=Error(r.status===403?"Existing owner login and PIN are required.":r.status===409?"Policy changed elsewhere. Refresh and review the current revision.":"Service unavailable; trading configuration was not changed.");throw e}return d}
function controlsDisabled(v){busy=v;document.querySelectorAll("button,select,input").forEach(n=>n.disabled=v)}
function metric(label,value){const n=node("article");n.className="metric";n.append(node("span",label),node("strong",value));return n}
function table(id,headers,rows){const t=node("table"),head=node("thead"),hr=node("tr"),body=node("tbody");for(const s of headers){const n=node("th",s);n.scope="col";hr.append(n)}head.append(hr);t.append(head,body);for(const row of rows){const tr=node("tr");for(const s of row)tr.append(node("td",s));body.append(tr)}$(id).replaceChildren(t);if(!rows.length)$(id).append(node("p","No recorded observations in this window."))}
function windowRange(){const now=Math.floor(Date.now()/1000),today=new Date((now+19800)*1000).toISOString().slice(0,10),mid=Date.parse(today+"T00:00:00+05:30")/1000;let start;
 if($("period").value==="custom"){start=Date.parse($("from").value+"T00:00:00+05:30")/1000;const end=Date.parse($("through").value+"T00:00:00+05:30")/1000+86400;if(!Number.isFinite(start)||!Number.isFinite(end)||start>=end)throw Error("Choose a valid date range.");return [Math.max(epoch,start),Math.min(now+1,end)]}
 start=$("period").value==="today"?mid:mid-(Number($("period").value)-1)*86400;return [Math.max(epoch,start),now+1]}
function render(d){lastRuntime=d.runtime;const r=d.runtime,a=r?.account,q=r?.quote;
 $("runtime").textContent=r?`${r.version} · ${r.execution_enabled?(r.account_lease_held?"Autonomous controller observing":"Execution enabled; lease unverified"):"Observation mode"} · ${r.status} · ${date(r.observed_at)}`:"V2.3 runtime not freshly observed. No activation is inferred.";
 $("health").replaceChildren(metric("Equity (last observed)",money(a?.equity_usd)),metric("Available margin",money(a?.available_margin_usd)),metric("Leverage (observed)",a?.leverage?`${a.leverage}x`:"Unavailable"),metric("Gold mark (observed)",money(q?.mark)));
 const pnl=d.trades.reduce((sum,x)=>sum+x.net_usd,0);
 $("health").append(metric("Verified net · window",money(d.trades.length?pnl:null)),
   metric("Unrealized gross · mark",money(a?.unrealized_gross_usd)),metric("Est. position margin",money(a?.estimated_position_margin_usd)),
   metric("Accounting pending",d.accounting_pending??"Unknown"),metric("Last market read",date(r?.market?.observed_at)),
   metric("Engine",r?.engine_version??"Unknown"));
 drawGold(d);
 const applied=r?.policy_revision;$("revision").textContent=`Saved revision ${policy.revision} · Runtime observed revision ${applied??"unavailable"}. Changes affect future entries only.`;
 $("strategies").replaceChildren();for(const [family,name]of Object.entries(names)){const saved=policy.settings[family],s=d.strategies.find(x=>x.family===family),evaluation=r?.family_evaluations?.find(x=>x.family===family),c=node("article");c.dataset.family=family;c.append(node("h3",name),node("p",`Saved: ${saved.mode} · ${evaluation?.reason??evaluation?.status??"Evaluation unavailable"}`));const stats=node("div");stats.className="stats";for(const [k,v]of [["Net P&L",money(s?.net_usd)],["Win rate",pct(s?.win_rate)],["Recorded trades",s?.trades??"Unavailable"],["Profit factor",numeric(s?.profit_factor)]]){const n=node("p",k);n.append(node("b",v));stats.append(n)}c.append(stats);
 for(const item of evaluation?.directions??[]){
   const detail=node("details"),side=item.side===1?"Long":"Short";
   detail.append(node("summary",side+" · "+(item.reason??("Rank score "+(item.score??"unknown")))));
   for(const [key,value] of Object.entries(item.margins))detail.append(node("p",key.replaceAll("_"," ")+" · "+(item.failed.includes(key)?"failed":"passed")+" · margin "+numeric(value)));
   c.append(detail);
 }
 const label=node("label","Future entry mode"),sel=node("select");sel.id=family+"-mode";label.htmlFor=sel.id;for(const v of ["enabled","shadow","disabled"]){const o=node("option",v);o.value=v;sel.append(o)}sel.value=saved.mode;const save=node("button","Save mode");save.addEventListener("click",()=>saveMode(family,sel.value));c.append(label,sel,save);$("strategies").append(c)}
 const p=d.position;$("position").replaceChildren(node("p",p?`${names[p.family]} · ${p.side===1?"LONG":"SHORT"} · ${p.contracts} contracts · entry ${money(p.entry_fill)} · SL ${money(p.stop)} · TP ${money(p.target)} · last observed ${date(p.last_observed_at)}`:"No V2.3 owned position recorded. Current broker exposure must be checked independently."));
 if(p?.retention)$("position").append(node("p",`Retention samples: ${p.retention.samples} · sampled MFE ${money(p.retention.mfe_usd)} · sampled MAE ${money(p.retention.mae_usd)} · estimated exit net ${money(p.retention.estimated_exit_net_usd)}. Exit fees are estimated.`));
 table("movements",["Observed at","Strategy","Decision","State","Proposed SL","Proposed TP"],d.movements.map(x=>[date(x.at),names[x.family],x.action+(x.reason?": "+x.reason:""),x.exchange_observed?"Exchange observed":x.status,money(x.proposed_stop),money(x.proposed_target)]));
 const m=r?.market,macro=r?.macro_context;$("intelligence").replaceChildren(node("p",`Market: ${m?.bars??"unavailable"} completed bars; ${m?.tape_bars??"unavailable"} with reconciled trade tape. Regime: ${r?.regime?.primary??"unavailable"}.`),node("p",`Macro coverage: ${pct(macro?.coverage)}; direction: ${numeric(macro?.direction)}. Unavailable inputs remain unknown.`),node("p",`Controller decision: ${r?.status??"unavailable"}. Recovery uses recorded local strategy reviews; no martingale or synthetic performance.`));
 const life=r?.lifecycle_analytics,sel=r?.selection,macroData=macro?.published;
 const delays=d.closure_latency_seconds??[];
 $("intelligence").append(node("p","Last closure recognition (seconds) "+numeric(delays.at(-1))+
   " · Evaluation "+numeric(life?.reentry_evaluation_seconds)+" · Submission "+numeric(life?.submission?.dispatch_seconds)),
   node("p","Rejections · "+(Object.entries(life?.rejection_counts??{}).map(([k,v])=>k+" "+v).join(" · ")||"No counts available")),
   node("p",sel?names[sel.family]+" · "+sel.contracts+" contracts · planned loss "+money(sel.planned_loss_usd)+" · net reward "+money(sel.net_reward_usd)+" · notional "+money(sel.notional_usd):"No new allocation observed"),
   node("p","Management · "+(r?.management?.reason??r?.management?.status??"Unavailable")));
 if(macroData)for(const [key,name] of Object.entries({DTWEXBGS:"Broad dollar",DGS2:"US 2Y",DGS10:"US 10Y",DFII10:"US 10Y real"})){
   const v=macroData[key];$("intelligence").append(node("p",name+" · "+(v?numeric(v.value)+" · daily "+v.observation_date+" · retrieved "+date(v.available_at):"Unavailable")));
 }
 if(macroData){
   const bias=macro?.daily_bias;
   $("intelligence").append(node("p","Daily context · "+(bias===1?"Gold supportive":bias===-1?"Gold adverse":bias===0?"Neutral":"Mixed or unavailable")+" · ranking ties only"));
   for(const [key,label] of Object.entries({fomc_release:"FOMC",cpi_release:"CPI",nfp_release:"Employment",pce_release:"PCE"})){
     const item=macroData[key];
     $("intelligence").append(node("p",label+" · "+(item?(item.release_time_verified?"Published ":"Feed timestamp ")+date(item.feed_timestamp):"Unavailable")));
   }
 }
 table("trades",["Closed (IST)","Time source","Strategy","Side","Contracts","Entry","Exit","Gross","Fees","Funding","Net","Leverage","Est. margin","Held (min)","SL initial / final","TP initial / final","Exit reason"],
 d.trades.map(x=>[date(x.closed_at),x.time_source??"exchange",names[x.family],x.side===1?"LONG":"SHORT",x.contracts??"Unknown",money(x.entry_price),money(x.exit_price),money(x.gross_usd),money(x.fees_usd),money(x.funding_usd),money(x.net_usd),numeric(x.leverage),money(x.estimated_margin_usd),
 x.entry_at&&x.time_source!=="journal"?numeric((x.closed_at-x.entry_at)/60):"Unknown",money(x.initial_stop)+" / "+money(x.final_stop),money(x.initial_target)+" / "+money(x.final_target),x.exit_reason]));
 table("pending",["Recognized (IST)","Strategy","Status","Gross"],(d.pending??[]).map(x=>[date(x.recognized_at),names[x.family],x.status,money(x.gross_usd)]));
 $("warnings").replaceChildren();const warnings=[...d.warnings,...(r?.warnings??[])];for(const w of warnings)$("warnings").append(node("p",w.code));if(!warnings.length)$("warnings").append(node("p","No reported operational warnings."));
}
function drawGold(d){
 const canvas=$("price"),c=canvas.getContext("2d"),w=canvas.clientWidth,h=canvas.clientHeight,dpr=window.devicePixelRatio||1;
 canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);c.scale(dpr,dpr);
 const points=d.runtime?.market?.closes??[],pos=d.position;
 if(points.length<2){$("legend").textContent="Fresh chart observations unavailable.";return}
 const start=points[0][0],end=points.at(-1)[0],levels=[["Entry",pos?.entry_fill,"#abc6ea"],["SL",pos?.stop,"#ef897a"],["TP",pos?.target,"#84d4b1"]].filter(a=>Number.isFinite(a[1]));
 const dots=[];
 function mark(t,v,color){if(Number.isFinite(t)&&Number.isFinite(v)&&t>=start&&t<=end)dots.push([t,v,color])}
 for(const t of d.trades){mark(t.entry_at,t.entry_price,"#abc6ea");if(t.time_source!=="journal")mark(t.closed_at,t.exit_price,"#eed08e")}
 for(const m of d.movements)if(m.exchange_observed&&m.action.startsWith("update_"))mark(m.at,m.action==="update_stop"?m.proposed_stop:m.proposed_target,m.action==="update_stop"?"#ef897a":"#84d4b1");
 const vals=[...points,...levels,...dots].map(x=>x[1]),lo=Math.min(...vals),hi=Math.max(...vals);
 const X=t=>6+(w-78)*(t-start)/(end-start),Y=v=>16+(h-46)*(hi-v)/(hi-lo||1);
 function line(a,b,y,z,color){c.strokeStyle=color;c.beginPath();c.moveTo(a,b);c.lineTo(y,z);c.stroke()}
 c.font="12px system-ui";c.fillStyle="#c6bda9";
 for(let i=0;i<5;i++){const v=lo+(hi-lo)*i/4;line(6,Y(v),w-72,Y(v),"#36352e");c.fillText(numeric(v),w-66,Y(v)+4)}
 for(const [,v,color] of levels)line(6,Y(v),w-72,Y(v),color);
 c.lineWidth=2;
 for(let i=1;i<points.length;i++){const [t,v]=points[i],[u,b]=points[i-1];if(t-u===300)line(X(u),Y(b),X(t),Y(v),"#e4ba64")}
 for(const [t,v,color] of dots){c.fillStyle=color;c.beginPath();c.arc(X(t),Y(v),4,0,2*Math.PI);c.fill()}
 $("legend").textContent=date(start)+" — "+date(end)+" IST · Blue entry · Gold exit · Coral stop · Green target · "+levels.map(([k,v])=>k+" "+numeric(v)).join(" · ");
}
async function history(){const h=await read(prefix+"/history");$("audit").replaceChildren();for(const x of h.audit)$("audit").append(node("p",`#${x.revision} · ${x.changed_at} UTC · ${names[x.family]} · ${x.old_mode} → ${x.new_mode}`))}
async function refresh(){if(busy)return;controlsDisabled(true);try{const [start,end]=windowRange();if(start>=end)throw Error("The selected dates contain no elapsed reporting interval.");const [p,d]=await Promise.all([read(prefix),read(`/api/gold/v23/operational?start=${start}&end=${end}`)]);policy=p.policy;csrf=p.csrf;render(d);await history();$("status").textContent="Authenticated observations refreshed. Missing performance remains unavailable."}catch(e){policy=null;csrf=null;$("status").textContent=e.message;$("runtime").textContent="Refresh failed; displayed observations may be stale. No trading mode was changed.";$("strategies").replaceChildren()}finally{controlsDisabled(false)}}
async function saveMode(family,mode){if(busy||!policy||!csrf)return;controlsDisabled(true);try{const expected=policy.revision,risk=policy.settings[family].risk_percent;const saved=await read(prefix+"/policy",{method:"POST",headers:{"Content-Type":"application/json","X-Nexus-Storage-CSRF":csrf},body:JSON.stringify({family,mode,risk_percent:risk,expected_revision:expected})});if(!saved.confirmed)throw Error("Save was not confirmed. Refresh before retrying.");const checked=await read(prefix);if(checked.policy.revision!==saved.policy.revision||checked.policy.settings[family].mode!==mode||checked.policy.settings[family].risk_percent!==risk)throw Error("Readback changed. Refresh and review the policy.");policy=checked.policy;csrf=checked.csrf;$("status").textContent=`Confirmed revision ${policy.revision}; ${names[family]} is ${mode}. Runtime adoption is shown separately.`;$("revision").textContent=`Saved revision ${policy.revision} · Runtime observed revision ${lastRuntime?.policy_revision??"unavailable"}. Future entries only.`;await history()}catch(e){policy=null;csrf=null;$("status").textContent=e.message}finally{controlsDisabled(false)}}
$("refresh").addEventListener("click",refresh);$("period").addEventListener("change",refresh);refresh();setInterval(()=>{if(!busy)refresh()},15000);
