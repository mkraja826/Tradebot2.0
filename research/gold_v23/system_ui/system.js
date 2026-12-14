"use strict";
const endpoint="/api/gold/v23/system",$=id=>document.getElementById(id);
const num=v=>v==null?"—":String(v),pct=v=>v==null?"—":v.toFixed(1)+"%",mib=v=>v==null?"—":(v/1048576).toFixed(2)+" MiB",gib=v=>v==null?"—":(v/1073741824).toFixed(2)+" GiB",sec=v=>v==null?"—":v.toFixed(1)+" s",stamp=v=>v==null?"—":new Date(v*1000).toLocaleString("en-IN",{timeZone:"Asia/Kolkata"})+" IST";
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function cards(rows){const root=el("div",undefined,"cards");for(const [label,value] of rows){const c=el("div");c.append(el("span",label),el("strong",value));root.append(c)}return root}
function clear(){for(const id of ["warnings","resources","storage","databases","health"])$(id).replaceChildren()}
function render(d){clear();$("status").textContent=(d.status==="warnings"?"Monitoring warnings present":"Monitoring observations available")+" · "+stamp(d.as_of)+" · no execution effect";
for(const w of d.warnings)$("warnings").append(el("p",w.component+" · "+w.code.replaceAll("_"," ")+" · warning only","warning"));
const disk=d.disk||{},mem=d.memory||{},cpu=d.cpu||{},s=d.storage,h=d.health||{};
$("resources").append(cards([["Disk capacity",gib(disk.total_bytes)],["Disk used",gib(disk.used_bytes)],["Available disk",gib(disk.available_bytes)],["Reserved disk",gib(disk.reserved_bytes)],["Disk usage",pct(disk.used_percent)],["RAM capacity",gib(mem.total_bytes)],["RAM available",gib(mem.available_bytes)],["RAM used",pct(mem.used_percent)],["CPU usage",pct(cpu.used_percent)],["CPU interval",sec(cpu.interval_seconds)]]));
$("storage").append(cards([["Files observed",s.observed_files+" / "+s.configured_files],["Logical size",mib(s.logical_bytes)],["Allocated size",mib(s.allocated_bytes)],["SQLite sidecars",mib(s.sidecar_bytes)]]));
const t=el("table"),head=el("thead"),hr=el("tr");for(const x of ["Database","Main","Sidecars","Allocated","Growth / hour","Sample interval","Samples"]){const n=el("th",x);n.scope="col";hr.append(n)}head.append(hr);t.append(head);const body=el("tbody");for(const r of d.databases){const tr=el("tr");for(const v of [r.name,mib(r.main_bytes),mib(r.sidecar_bytes),mib(r.allocated_bytes),mib(r.growth_bytes_per_hour),sec(r.growth_interval_seconds),num(r.sample_count)])tr.append(el("td",v));body.append(tr)}t.append(body);$("databases").append(t);
$("health").append(cards([["Service running",h.service_running==null?"Unknown":h.service_running?"Reported running":"Reported stopped"],["Restarts",num(h.service_restarts)],["Health observed",stamp(h.observed_at)],["Market-data age",sec(h.market_age_seconds)],["Scanner age",sec(h.scanner_age_seconds)],["Controller",num(h.controller_status)],["Execution readiness","Unconfirmed"]]));
}
let busy=false;
async function load(){if(busy)return;busy=true;$("refresh").disabled=true;$("status").textContent="Loading…";try{const r=await fetch(endpoint,{credentials:"same-origin",cache:"no-store"});if(!r.ok)throw Error(r.status===403?"Existing dashboard login/PIN session required.":"System evidence unavailable · warning only.");render(await r.json())}catch(e){clear();$("status").textContent=e.message}finally{busy=false;$("refresh").disabled=false}}
$("refresh").addEventListener("click",load);load();

