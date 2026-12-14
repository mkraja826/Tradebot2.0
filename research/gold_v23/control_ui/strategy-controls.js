"use strict";
const endpoint="/api/gold/v23/strategies";
const names={mark_trend_pullback:"Trend Pullback",mark_swing_continuation:"Swing Continuation",mark_structure_breakout:"Structure Breakout",mark_volatility_expansion:"Volatility Expansion",mark_vwap_mean_reversion:"VWAP Mean Reversion",mark_opening_range_breakout:"Opening Range Breakout"};
const $=id=>document.getElementById(id);
let policy=null,csrf=null,busy=false,before=null;
const status=s=>{$("status").textContent=s};
function node(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n}
function setBusy(v){busy=v;document.querySelectorAll("button,select,input").forEach(n=>n.disabled=v)}
async function request(path,options={}){
 const r=await fetch(endpoint+path,{credentials:"same-origin",cache:"no-store",...options});
 let data;try{data=await r.json()}catch{throw Error("Dashboard response unavailable; refresh or sign in again.")}
 if(r.status===409)return {conflict:true,...data};
 if(!r.ok)throw Error(r.status===403?"Existing dashboard login/PIN session required.":"Settings unavailable; no runtime change.");
 return data;
}
function render(){
 $("strategies").replaceChildren();
 for(const [family,name] of Object.entries(names)){
  const value=policy.settings[family];const card=node("article");card.append(node("h2",name),node("p","Saved mode: "+value.mode));
  const mode=node("select");mode.id=family+"-mode";for(const m of ["enabled","shadow","disabled"]){const opt=node("option",m);opt.value=m;mode.append(opt)}mode.value=value.mode;
  const ml=node("label","Mode");ml.htmlFor=mode.id;
  const risk=node("input");risk.type="number";risk.min="1";risk.max="100";risk.step="1";risk.value=value.risk_percent;risk.id=family+"-risk";
  const rl=node("label","Risk budget multiplier (%)");rl.htmlFor=risk.id;
  const save=node("button","Save settings");save.addEventListener("click",()=>update(family,mode.value,Number(risk.value)));
  card.append(ml,mode,rl,risk,save);$("strategies").append(card);
 }
}
async function history(append=false){
 const data=await request("/history"+(append&&before!==null?"?before="+encodeURIComponent(before):""));
 if(!append)$("audit").replaceChildren();
 for(const r of data.audit){
  $("audit").append(node("p","#"+r.revision+" · "+r.changed_at+" UTC · "+r.actor+" · "+(names[r.family]||r.family)+": "+r.old_mode+" ("+r.old_risk+"%) → "+r.new_mode+" ("+r.new_risk+"%)"));
 }
 before=data.audit.length?data.audit[data.audit.length-1].revision:null;
 $("older").hidden=data.audit.length<50;
}
async function refresh(){
 if(busy)return;setBusy(true);
 try{const data=await request("");policy=data.policy;csrf=data.csrf;render();await history();status("Saved revision "+policy.revision+" · V2.3 research only, not connected to execution.");}
 catch(e){policy=null;csrf=null;$("strategies").replaceChildren();$("audit").replaceChildren();status(e.message)}
 finally{setBusy(false)}
}
async function update(family,mode,risk_percent){
 if(busy||!policy||!csrf)return;
 if(!Number.isInteger(risk_percent)||risk_percent<1||risk_percent>100){status("Enter a whole-number risk multiplier from 1 to 100.");return}
 setBusy(true);
 try{const data=await request("/policy",{method:"POST",headers:{"Content-Type":"application/json","X-Nexus-Storage-CSRF":csrf},body:JSON.stringify({family,mode,risk_percent,expected_revision:policy.revision})});
 if(data.conflict){policy=data.policy;render();status("Settings changed elsewhere. Review the latest revision and save again.")}
 else if(data.confirmed){policy=data.policy;render();status("Saved revision "+policy.revision+" · no runtime change.")}
 else{throw Error("Save not confirmed; refresh before retrying.")}
 await history();
 }catch(e){policy=null;csrf=null;$("strategies").replaceChildren();status(e.message+" Refresh before retrying.")}
 finally{setBusy(false)}
}
$("refresh").addEventListener("click",refresh);
$("older").addEventListener("click",async()=>{if(busy)return;setBusy(true);try{await history(true)}catch(e){status(e.message)}finally{setBusy(false)}});
refresh();

