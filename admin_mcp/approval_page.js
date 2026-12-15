// Proposed API contract; do not mount until server verification is implemented.
const $ = id => document.getElementById(id);
const hex = (s,n) => typeof s === "string" && s.length === n && /^[0-9a-f]+$/.test(s);
const decode = s => {
    if (typeof s !== "string" || !/^[A-Za-z0-9_-]+$/.test(s) || s.length > 4096) throw Error("encoding");
    return Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/").padEnd(Math.ceil(s.length/4)*4,"=")), c=>c.charCodeAt(0));
};
const encode = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
async function post(action, body) {
    if (!["review","options","complete"].includes(action)) throw Error("action");
    const r = await fetch("/admin/approve/"+action,{method:"POST",credentials:"same-origin",cache:"no-store",redirect:"error",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    if (!r.ok) throw Error("request");
    return r.json();
}
async function main() {
    if (!isSecureContext || location.origin !== "https://tradingbot.micirql.com" || !window.PublicKeyCredential) throw Error("context");
    const rid = new URLSearchParams(location.search).get("request");
    if (!hex(rid,64)) throw Error("request id");
    const {intent,fingerprint} = await post("review",{request_id:rid});
    if (intent.environment === "recover-admin-operations") {
        const p = intent.parameters;
        const fields = {apply_patch:["patch"],git_commit:["message"],run_tests:[],sync_source:["commit_sha"],
            restart_service:["service"],database_backup:["relative"],create_snapshot:["label"],
            disk_cleanup:["profile"],install_dependency:["package","version"],
            shell_run:["script","cwd","identity","timeout_seconds","output_limit_bytes"],shell_cancel:["job_id"],
            host_service:["service","action"],host_configure:["resource","patch_json"],
            host_database_backup:["resource"],host_cleanup:["profile"],
            switch_source_branch:["branch","commit_sha"],run_test_profile:["profile"]};
        if (intent.version !== 2 || intent.repository !== "mkraja826/Tradebot2.0" || intent.mode !== "execute" ||
            intent.action !== "admin_operation" || intent.request_id !== rid || !hex(fingerprint,64) ||
            typeof intent.operator !== "string" || !Number.isSafeInteger(intent.expires) || intent.expires <= Date.now()/1000 ||
            !p || Object.keys(p).sort().join(",") !== "arguments,operation,plan_digest" || !hex(p.plan_digest,64) ||
            !Object.hasOwn(fields,p.operation) || !p.arguments || typeof p.arguments !== "object" || Array.isArray(p.arguments) ||
            Object.keys(p.arguments).sort().join(",") !== fields[p.operation].slice().sort().join(",") ||
            Object.values(p.arguments).some(v=>typeof v !== "string" || v.includes("\0")) ||
            JSON.stringify(p.arguments).length > 125000) throw Error("administrative transaction");
        $("operation-details").textContent=JSON.stringify(p,null,2);
    } else if (intent.environment === "recover-admin-vm") {
        const p = intent.parameters;
        const initial = intent.action === "initialize_admin";
        if (intent.version !== 2 || intent.repository !== "mkraja826/Tradebot2.0" ||
            intent.mode !== "activation" || !["initialize_admin","upgrade_admin","rollback_version"].includes(intent.action) ||
            intent.request_id !== rid || !hex(fingerprint,64) || typeof intent.operator !== "string" ||
            !Number.isSafeInteger(intent.expires) || intent.expires <= Date.now()/1000 ||
            Object.keys(p).sort().join(",") !== (initial ? "commit_sha,root" : "commit_sha,from_commit,root") ||
            p.root !== "/var/lib/recover-admin-v2/control" ||
            (!initial && (!hex(p.from_commit,40) || p.from_commit === p.commit_sha)) ||
            !hex(p.commit_sha,40)) throw Error("VM transaction");
    } else {
    if (intent.version !== 2 || intent.repository !== "mkraja826/Tradebot2.0" || intent.environment !== "isolated-test" || intent.mode !== (["activate_isolated","upgrade_isolated"].includes(intent.action)?"activation":"dry-run") || intent.request_id !== rid || !["deploy_version","rollback_version","activate_isolated","upgrade_isolated"].includes(intent.action) || !hex(intent.parameters.commit_sha,40) || !hex(fingerprint,64) || typeof intent.operator !== "string" || !Number.isSafeInteger(intent.expires) || intent.expires <= Date.now()/1000) throw Error("intent");
    if (["rollback_version","upgrade_isolated"].includes(intent.action) && (!hex(intent.parameters.from_commit,40) || intent.parameters.from_commit===intent.parameters.commit_sha || typeof intent.parameters.root!=="string" || !/^\/tmp\/[A-Za-z0-9_-]+$/.test(intent.parameters.root))) throw Error("rollback target");
    if (intent.action==="activate_isolated" && (Object.keys(intent.parameters).sort().join(",")!=="commit_sha,root" || typeof intent.parameters.root!=="string" || !/^\/tmp\/[A-Za-z0-9_-]+$/.test(intent.parameters.root))) throw Error("activation target");
    }
    $("source").textContent=intent.parameters.from_commit || "Not applicable";
    $("root").textContent=intent.action!=="deploy_version"?intent.parameters.root:"Not applicable";
    for (const [id,value] of Object.entries({request:rid,operator:intent.operator,action:intent.action,repository:intent.repository,environment:intent.environment,mode:intent.mode,commit:intent.parameters.commit_sha || "Not applicable",fingerprint,expiry:new Date(intent.expires*1000).toISOString()})) $(id).textContent=value;
    $("status").textContent="Review the request before approving.";
    $("approve").disabled=false;
    $("approve").addEventListener("click",async()=>{
        $("approve").disabled=true;
        try {
            if (intent.expires <= Date.now()/1000) throw Error("expired");
            const binding={request_id:rid,fingerprint};
            const opts=await post("options",binding);
            if (opts.fingerprint!==fingerprint || opts.rpId!=="tradingbot.micirql.com" || !Array.isArray(opts.allowCredentials) || !opts.allowCredentials.length) throw Error("binding");
            const credential=await navigator.credentials.get({publicKey:{challenge:decode(opts.challenge),rpId:opts.rpId,userVerification:"required",timeout:60000,allowCredentials:opts.allowCredentials.map(c=>({type:"public-key",id:decode(c.id)}))}});
            if (!credential) throw Error("cancelled");
            const r=credential.response;
            const result=await post("complete",{...binding,challenge:opts.challenge,response:{id:credential.id,rawId:encode(credential.rawId),type:credential.type,response:{clientDataJSON:encode(r.clientDataJSON),authenticatorData:encode(r.authenticatorData),signature:encode(r.signature),userHandle:r.userHandle?encode(r.userHandle):null}}});
            if (result.status!=="approved" || result.fingerprint!==fingerprint) throw Error("unconfirmed");
            $("status").textContent="Approval recorded. Execution is not confirmed.";
        } catch { $("status").textContent="Approval not confirmed. Reload to review a fresh request."; }
    },{once:true});
}
main().catch(()=>{$("status").textContent="Request unavailable or expired.";});


